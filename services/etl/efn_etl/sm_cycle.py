"""G47 (docs/04 §28.13.8): job khusus mart supermarket yang tidak cocok dengan runner incremental umum.

I/O diinjeksi lewat protokol (diuji dengan fake di tests/test_sm.py). Setiap job menghasilkan satu heartbeat
(`etl_job_run`, dibaca `v_sm_freshness`); kegagalan satu job tidak menghentikan job lain (pola __main__).

- `sm_dims_kpi`           : salin penuh efn_insight_sm_kpi (tabel kecil) + nonaktifkan baris yang dihapus di Odoo.
- `sm_replenishment_bias` : log bias append-only -> MergeTree; cursor (create_date, id) + overlap; log_id yang sudah ada
                            di ClickHouse dilewati (dedup) -> re-run idempoten.
- `sm_dc_fill_rate`       : hitung ulang jendela delivery_date >= hari ini - ETL_SM_FILL_RECALC_DAYS; hanya baris
                            berubah yang ditulis.
- `sm_stock_agg`          : INSERT ... SELECT per hari snapshot baru (butuh ETL_ENABLE_STOCK); watermark = snapshot_ts.
- `sm_stock_reconstruct`  : G51 B6, stok harian historis dari stock_move (ETL_SM_STOCK_RECONSTRUCT_DAYS > 0;
                            efn_etl/sm_stock_hist.py), sekali per hari WIB.
- `sm_expiry_agg`         : INSERT ... SELECT hari ini WIB (ETL_ENABLE_SM_EXPIRY).
- `sm_campaign`           : kampanye berubah + kampanye dalam jendela atribusi -> fact_campaign_result +
                            fact_sm_segment_run (ETL_ENABLE_SM_CAMPAIGN). Sumber: Odoo + PG platform v_campaign_stats.
- `sm_wms_dims`           : G64 dimensi lokasi/zona, storage category, berat produk, kapasitas (ETL_ENABLE_SM_WMS;
                            efn_etl/sm_wms.py).
- `sm_wms_picking`        : G64 wave x zona -> fact_sm_wms_picking, hitung ulang jendela 7 hari (ETL_ENABLE_SM_WMS).
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from efn_etl import sm, sm_stock_hist, sm_wms
from efn_etl.heartbeat import Heartbeat, JobRun
from efn_etl.runner import run_job
from efn_etl.watermark import Cursor, cursor_after, initial_cursor, next_watermark, to_utc

log = logging.getLogger(__name__)

STOCK_AGG_MAX_DAYS_PER_CYCLE = 14
MAX_CAMPAIGN_IDS = 5000


class PgQuery(Protocol):
    def fetch(self, sql: str, cursor: Cursor, limit: int) -> list[dict[str, Any]]: ...

    def query(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]: ...


class ChStore(Protocol):
    def rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[tuple[Any, ...]]: ...

    def execute(self, sql: str, parameters: dict[str, Any]) -> None: ...


class Sink(Protocol):
    def insert(self, table: str, columns: Sequence[str], rows: list[list[Any]]) -> None: ...


class WatermarkStore(Protocol):
    def get(self, job: str) -> datetime | None: ...

    def set(self, job: str, watermark: datetime, rows_loaded: int) -> None: ...


# ---------------------------------------------------------------- sm_dims_kpi
def run_sm_kpi_sync(odoo: PgQuery, ch: ChStore, sink: Sink, codes: Sequence[str], now: datetime) -> sm.KpiSync:
    odoo_rows = odoo.query(sm.sql_kpi_all(codes), {"limit": 10_000})
    existing = {(int(c), str(k)): (int(a), to_utc(w)) for c, k, a, w in ch.rows(sm.SQL_KPI_EXISTING)}
    result = sm.kpi_sync_rows(odoo_rows, existing, now)
    sink.insert("dim_sm_kpi_config", sm.KPI_COLUMNS, result.rows)
    if result.unknown_keys or result.invalid_values:
        log.warning(
            "job=%s kunci tak dikenal=%d nilai tidak sah=%d (nilai tidak sah -> default)",
            sm.JOB_DIMS_KPI,
            result.unknown_keys,
            result.invalid_values,
        )
    return result


# ---------------------------------------------------------------- sm_replenishment_bias
@dataclass(frozen=True)
class PagedResult:
    rows: int
    pages: int
    watermark: datetime | None


def run_sm_bias(
    odoo: PgQuery,
    ch: ChStore,
    sink: Sink,
    store: WatermarkStore,
    codes: Sequence[str],
    overlap: timedelta,
    batch_size: int,
    max_pages: int,
) -> PagedResult:
    sql = sm.sql_bias(codes)
    watermark = store.get(sm.JOB_BIAS)
    cursor = initial_cursor(watermark, overlap)
    written = pages = 0
    while pages < max_pages:
        rows = odoo.fetch(sql, cursor, batch_size)
        if not rows:
            break
        ids = [int(r["log_id"]) for r in rows]
        existing = [int(r[0]) for r in ch.rows(sm.SQL_BIAS_EXISTING, {"ids": ids})]
        new_rows = sm.new_bias_rows(rows, existing)
        sink.insert("fact_replenishment_bias", sm.BIAS_COLUMNS, new_rows)
        new_wm = next_watermark(watermark, rows)
        if new_wm is not None:
            store.set(sm.JOB_BIAS, new_wm, len(rows))
            watermark = new_wm
        cursor = cursor_after(rows)
        written += len(new_rows)
        pages += 1
        if len(rows) < batch_size:
            break
    return PagedResult(written, pages, watermark)


# ---------------------------------------------------------------- sm_dims_online_outlet (opsional)
def run_sm_online_outlets(
    odoo: PgQuery,
    sink: Sink,
    store: WatermarkStore,
    codes: Sequence[str],
    overlap: timedelta,
    batch_size: int,
    max_pages: int,
) -> PagedResult | None:
    """Pemetaan outlet kanal online (L-190) hanya bila efn_online_order terpasang + di-grant; None = dilewati."""
    rows = odoo.query(sm.SQL_ONLINE_OUTLET_VISIBLE, {})
    if not rows or int(rows[0]["n"]) < 2:
        return None
    res = run_job(sm.sm_online_outlet_job(codes), odoo, sink, store, overlap, batch_size, max_pages)
    return PagedResult(res.rows, res.pages, res.watermark)


# ---------------------------------------------------------------- sm_scraps (fit-gap C-6)
def run_sm_scraps(
    odoo: PgQuery,
    sink: Sink,
    store: WatermarkStore,
    codes: Sequence[str],
    overlap: timedelta,
    batch_size: int,
    max_pages: int,
) -> PagedResult:
    """Deteksi kolom efn_* tiap siklus (murah) lalu jalankan job incremental umum (cursor write_date, RMT)."""
    run_job(sm.sm_scrap_reason_job(), odoo, sink, store, overlap, batch_size, max_pages)  # nama alasan (dim kecil)
    cols = {str(r["column_name"]) for r in odoo.query(sm.SQL_SCRAP_EFN_COLUMNS, {})}
    job = sm.sm_scrap_job(codes, "efn_warehouse_id" in cols, "efn_waste_value" in cols)
    res = run_job(job, odoo, sink, store, overlap, batch_size, max_pages)
    return PagedResult(res.rows, res.pages, res.watermark)


# ---------------------------------------------------------------- sm_dc_fill_rate
def run_sm_fill_rate(
    odoo: PgQuery,
    ch: ChStore,
    sink: Sink,
    codes: Sequence[str],
    now: datetime,
    recalc_days: int,
    batch_size: int,
    max_pages: int,
) -> PagedResult:
    since = sm.wib_date(now) - timedelta(days=recalc_days)
    lines: list[sm.FillLine] = []
    after = pages = 0
    sql_lines = sm.sql_fill_lines(codes)
    while True:
        if pages >= max_pages:
            # Jendela tidak lengkap = angka fill rate salah; gagal jelas (heartbeat error), bukan sebagian.
            raise RuntimeError("sm_dc_fill_rate: batas halaman tercapai")
        rows = odoo.query(sql_lines, {"since": since, "after_id": after, "limit": batch_size})
        if not rows:
            break
        lines.extend(sm.fill_line(r) for r in rows)
        after = int(rows[-1]["line_id"])
        pages += 1
        if len(rows) < batch_size:
            break
    pickings = sorted({ln.picking_id for ln in lines if ln.picking_id})
    moves: list[dict[str, Any]] = []
    for i in range(0, len(pickings), 500):
        moves.extend(odoo.query(sm.SQL_FILL_MOVES, {"pickings": pickings[i : i + 500]}))
    rows_out = sm.fill_rate_rows(lines, moves, now)
    existing = {int(r[0]): tuple(r[1:]) for r in ch.rows(sm.SQL_FILL_EXISTING, {"since": since})}
    changed = sm.changed_fill_rows(rows_out, existing)
    sink.insert("fact_dc_fill_rate", sm.FILL_COLUMNS, changed)
    return PagedResult(len(changed), pages, None)


# ---------------------------------------------------------------- sm_stock_agg / sm_expiry_agg
def run_sm_stock_agg(
    ch: ChStore,
    store: WatermarkStore,
    now: datetime,
    backfill_days: int,
    max_days: int = STOCK_AGG_MAX_DAYS_PER_CYCLE,
) -> list[date]:
    watermark = store.get(sm.JOB_STOCK_AGG)
    since = sm.stock_since(watermark, now, backfill_days)
    runs = [
        (d if isinstance(d, date) else date.fromisoformat(str(d)), ts)
        for d, ts in ch.rows(sm.SQL_STOCK_RUNS, {"since": since})
    ]
    done: list[date] = []
    for day, ts in sm.stock_days_pending(runs, watermark, max_days):
        ch.execute(sm.SQL_STOCK_AGG, {"day": day})
        store.set(sm.JOB_STOCK_AGG, ts, 1)
        done.append(day)
    return done


def run_sm_expiry_agg(ch: ChStore, now: datetime) -> date:
    day = sm.wib_date(now)
    ch.execute(sm.SQL_EXPIRY_AGG, {"day": day})
    return day


# ---------------------------------------------------------------- sm_campaign
@dataclass(frozen=True)
class CampaignResult:
    campaigns: int
    segments: int
    online: bool
    watermark: datetime | None


def run_sm_campaign(
    odoo: PgQuery,
    platform: PgQuery,
    sink: Sink,
    store: WatermarkStore,
    codes: Sequence[str],
    now: datetime,
    overlap: timedelta,
    attr_days: int,
    batch_size: int,
) -> CampaignResult:
    watermark = store.get(sm.JOB_CAMPAIGN)
    since_ts, attr_since = sm.campaign_window(watermark, now, overlap, attr_days)
    campaigns: list[dict[str, Any]] = []
    after = 0
    sql = sm.sql_campaigns(codes)
    while len(campaigns) < MAX_CAMPAIGN_IDS:
        params = {"since_ts": since_ts, "attr_since": attr_since, "after_id": after, "limit": batch_size}
        page = odoo.query(sql, params)
        if not page:
            break
        campaigns.extend(page)
        after = int(page[-1]["campaign_id"])
        if len(page) < batch_size:
            break
    if not campaigns:
        return CampaignResult(0, 0, False, watermark)
    ids = [int(c["campaign_id"]) for c in campaigns]
    online = bool(odoo.query(sm.SQL_ONLINE_COUPON_VISIBLE, {})[0]["n"] >= 2)
    cards = odoo.query(sm.SQL_CAMPAIGN_CARDS, {"ids": ids})
    issued = {int(r["campaign_id"]): int(r["vouchers_issued"]) for r in cards}
    usage = {int(r["campaign_id"]): r for r in odoo.query(sm.sql_campaign_usage(online), {"ids": ids})}
    stats = sm.merge_campaign_stats(platform.query(sm.SQL_CAMPAIGN_STATS, {"codes": list(codes), "ids": ids}))
    sink.insert("fact_campaign_result", sm.CAMPAIGN_COLUMNS, sm.campaign_rows(campaigns, issued, usage, stats, now))
    segments = sm.segment_rows(campaigns)
    sink.insert("fact_sm_segment_run", sm.SEGMENT_COLUMNS, segments)
    versions = [to_utc(c["write_date"]) for c in campaigns if isinstance(c.get("write_date"), datetime)]
    new_wm = max([*versions, *([to_utc(watermark)] if watermark else [])], default=None)
    if new_wm is not None:
        store.set(sm.JOB_CAMPAIGN, new_wm, len(campaigns))
    return CampaignResult(len(campaigns), len(segments), online, new_wm)


# ---------------------------------------------------------------- G64 gudang (sm_wms_dims / sm_wms_picking)
def run_sm_wms_capacity(odoo: PgQuery, ch: ChStore, sink: Sink, codes: Sequence[str], now: datetime) -> int:
    odoo_rows = odoo.query(sm_wms.sql_capacity(codes), {"limit": sm_wms.MAX_CAPACITY_ROWS})
    if len(odoo_rows) >= sm_wms.MAX_CAPACITY_ROWS:
        # Salinan tidak lengkap akan menonaktifkan baris yang sebenarnya ada -> gagal jelas.
        raise RuntimeError("sm_wms_dims: kapasitas storage category melebihi batas salin penuh")
    existing = {int(r[0]): tuple(r[1:]) for r in ch.rows(sm_wms.SQL_CAPACITY_EXISTING)}
    rows = sm_wms.capacity_sync_rows(odoo_rows, existing, now)
    sink.insert("dim_sm_storage_capacity", sm_wms.CAPACITY_COLUMNS, rows)
    return len(rows)


def run_sm_wms_dims(
    odoo: PgQuery,
    ch: ChStore,
    sink: Sink,
    store: WatermarkStore,
    codes: Sequence[str],
    now: datetime,
    overlap: timedelta,
    batch_size: int,
    max_pages: int,
) -> PagedResult:
    rows = pages = 0
    for job in sm_wms.wms_dim_jobs(codes):
        res = run_job(job, odoo, sink, store, overlap, batch_size, max_pages)
        rows += res.rows
        pages += res.pages
    rows += run_sm_wms_capacity(odoo, ch, sink, codes, now)
    return PagedResult(rows, pages + 1, None)


def run_sm_wms_picking(
    odoo: PgQuery,
    ch: ChStore,
    sink: Sink,
    codes: Sequence[str],
    now: datetime,
    batch_size: int,
    max_pages: int,
) -> PagedResult:
    visible = odoo.query(sm_wms.SQL_WMS_VISIBLE, {})
    if not visible or int(visible[0]["n"]) < 2:
        raise RuntimeError("sm_wms_picking: stock_picking_batch/batch_id tidak terlihat (modul atau grant G64)")
    since, open_since = sm_wms.picking_window(now)
    sql = sm_wms.sql_wms_pickings(codes)
    headers: list[sm_wms.WmsPicking] = []
    after = pages = 0
    while True:
        if pages >= max_pages:
            # Jendela tidak lengkap = agregat wave salah; gagal jelas (heartbeat error), bukan sebagian.
            raise RuntimeError("sm_wms_picking: batas halaman tercapai")
        page = odoo.query(sql, {"since": since, "open_since": open_since, "after_id": after, "limit": batch_size})
        if not page:
            break
        headers.extend(sm_wms.wms_picking(r) for r in page)
        after = int(page[-1]["picking_id"])
        pages += 1
        if len(page) < batch_size:
            break
    since_day = sm_wms.min_group_day(headers)
    if since_day is None:
        return PagedResult(0, pages, None)
    cols = {str(r["column_name"]) for r in odoo.query(sm_wms.SQL_WMS_EFN_MOVE_COLUMNS, {})}
    sql_lines = sm_wms.sql_wms_lines({"efn_delivery_date", "efn_cutoff_at"} <= cols)
    live = sorted(p.picking_id for p in headers if p.state != "cancel")
    lines: list[dict[str, Any]] = []
    for i in range(0, len(live), sm_wms.LINES_CHUNK):
        lines.extend(odoo.query(sql_lines, {"pickings": live[i : i + sm_wms.LINES_CHUNK]}))
    rows = sm_wms.wms_picking_rows(headers, lines, now)
    existing = ch.rows(sm_wms.SQL_WMS_EXISTING, {"since": since_day})
    changed = sm_wms.wms_changes(rows, existing, headers, now)
    sink.insert("fact_sm_wms_picking", sm_wms.WMS_PICKING_COLUMNS, changed)
    return PagedResult(len(changed), pages, None)


# ---------------------------------------------------------------- orkestrasi siklus
@dataclass(frozen=True)
class SmCycleConfig:
    codes: tuple[str, ...]
    stock: bool
    expiry: bool
    campaign: bool
    fill_recalc_days: int
    campaign_attr_days: int
    stock_backfill_days: int
    overlap: timedelta
    batch_size: int
    max_pages: int
    # G51 B6: ETL_SM_STOCK_RECONSTRUCT_DAYS (0 = mati). Sekali per hari WIB (sm_stock_hist.recon_due).
    stock_reconstruct_days: int = 0
    # G64 (docs/04 §28.17.2): ETL_ENABLE_SM_WMS.
    wms: bool = False


def _guard(job: str, heartbeat: Heartbeat, action: Callable[[], tuple[int, int, datetime | None]]) -> bool:
    started = time.monotonic()
    try:
        rows, pages, watermark = action()
    except Exception as exc:
        # Tanpa pesan exception mentah (bisa memuat potongan SQL/nilai): hanya nama tipe.
        log.error("job=%s gagal: %s", job, type(exc).__name__)
        elapsed = int((time.monotonic() - started) * 1000)
        heartbeat(JobRun(job, datetime.now(UTC), "error", duration_ms=elapsed))
        return False
    elapsed = int((time.monotonic() - started) * 1000)
    heartbeat(JobRun(job, datetime.now(UTC), "ok", rows=rows, pages=pages, duration_ms=elapsed, watermark=watermark))
    return True


def run_sm_cycle(
    cfg: SmCycleConfig,
    odoo: PgQuery,
    platform: PgQuery,
    ch: ChStore,
    sink: Sink,
    store: WatermarkStore,
    heartbeat: Heartbeat,
    now: datetime | None = None,
) -> dict[str, bool]:
    """Satu putaran job khusus G47 (dipanggil __main__ setelah job incremental + snapshot stok)."""
    current = now or datetime.now(UTC)
    status: dict[str, bool] = {}

    def kpi() -> tuple[int, int, datetime | None]:
        res = run_sm_kpi_sync(odoo, ch, sink, cfg.codes, current)
        return len(res.rows), 1, None

    def bias() -> tuple[int, int, datetime | None]:
        res = run_sm_bias(odoo, ch, sink, store, cfg.codes, cfg.overlap, cfg.batch_size, cfg.max_pages)
        return res.rows, res.pages, res.watermark

    def fill() -> tuple[int, int, datetime | None]:
        res = run_sm_fill_rate(odoo, ch, sink, cfg.codes, current, cfg.fill_recalc_days, cfg.batch_size, cfg.max_pages)
        return res.rows, res.pages, None

    def scraps() -> tuple[int, int, datetime | None]:
        res = run_sm_scraps(odoo, sink, store, cfg.codes, cfg.overlap, cfg.batch_size, cfg.max_pages)
        return res.rows, res.pages, res.watermark

    status[sm.JOB_DIMS_KPI] = _guard(sm.JOB_DIMS_KPI, heartbeat, kpi)

    def outlets() -> tuple[int, int, datetime | None]:
        res = run_sm_online_outlets(odoo, sink, store, cfg.codes, cfg.overlap, cfg.batch_size, cfg.max_pages)
        return (0, 0, None) if res is None else (res.rows, res.pages, res.watermark)

    status[sm.JOB_DIMS_OUTLET] = _guard(sm.JOB_DIMS_OUTLET, heartbeat, outlets)
    status[sm.JOB_SCRAPS] = _guard(sm.JOB_SCRAPS, heartbeat, scraps)
    status[sm.JOB_BIAS] = _guard(sm.JOB_BIAS, heartbeat, bias)
    status[sm.JOB_FILL] = _guard(sm.JOB_FILL, heartbeat, fill)
    if cfg.stock:

        def stock() -> tuple[int, int, datetime | None]:
            days = run_sm_stock_agg(ch, store, current, cfg.stock_backfill_days)
            return len(days), len(days), store.get(sm.JOB_STOCK_AGG)

        status[sm.JOB_STOCK_AGG] = _guard(sm.JOB_STOCK_AGG, heartbeat, stock)
    if cfg.stock_reconstruct_days > 0:

        def reconstruct() -> tuple[int, int, datetime | None]:
            # Setelah sm_stock_agg: hari yang baru saja punya snapshot nyata dilewati (dan baris nyata selalu menang).
            res = sm_stock_hist.run_sm_stock_reconstruct(
                odoo, ch, sink, store, cfg.codes, current, cfg.stock_reconstruct_days
            )
            if res.negative:
                log.warning("job=%s %d produk-hari stok negatif ditulis 0", recon_job, res.negative)
            return res.rows, res.days, None

        recon_job = sm_stock_hist.JOB_STOCK_RECONSTRUCT
        status[recon_job] = _guard(recon_job, heartbeat, reconstruct)
    if cfg.expiry:

        def expiry() -> tuple[int, int, datetime | None]:
            run_sm_expiry_agg(ch, current)
            return 1, 1, None

        status[sm.JOB_EXPIRY_AGG] = _guard(sm.JOB_EXPIRY_AGG, heartbeat, expiry)
    if cfg.campaign:

        def campaign() -> tuple[int, int, datetime | None]:
            res = run_sm_campaign(
                odoo, platform, sink, store, cfg.codes, current, cfg.overlap, cfg.campaign_attr_days, cfg.batch_size
            )
            return res.campaigns + res.segments, 1, res.watermark

        status[sm.JOB_CAMPAIGN] = _guard(sm.JOB_CAMPAIGN, heartbeat, campaign)
    if cfg.wms:

        def wms_dims() -> tuple[int, int, datetime | None]:
            res = run_sm_wms_dims(odoo, ch, sink, store, cfg.codes, current, cfg.overlap, cfg.batch_size, cfg.max_pages)
            return res.rows, res.pages, None

        def wms_picking() -> tuple[int, int, datetime | None]:
            res = run_sm_wms_picking(odoo, ch, sink, cfg.codes, current, cfg.batch_size, cfg.max_pages)
            return res.rows, res.pages, None

        status[sm_wms.JOB_WMS_DIMS] = _guard(sm_wms.JOB_WMS_DIMS, heartbeat, wms_dims)
        status[sm_wms.JOB_WMS_PICKING] = _guard(sm_wms.JOB_WMS_PICKING, heartbeat, wms_picking)
    return status
