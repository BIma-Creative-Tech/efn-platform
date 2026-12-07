"""Konfigurasi ETL dari env non-rahasia dan Docker secret (`<NAME>_FILE`). Lihat README.

docs/04 §7: semua koneksi TLS terverifikasi (PostgreSQL verify-full, ClickHouse HTTPS 8443 + CA internal);
validasi di `Settings.from_env` sehingga ETL gagal start bila TLS tidak terkonfigurasi. User PostgreSQL `efn_etl`
(read-only, grant level kolom). ETL TIDAK lagi membaca `otp_pepper` (SEC-16): hash sudah dihitung BFF.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from efn_etl.sink import load_key
from efn_etl.sm import parse_sm_companies
from efn_etl.tls import (
    TlsConfigError,
    ca_file,
    is_production,
    pg_ssl_settings,
    plaintext_allowed,
    require_readable_file,
)

_TRUE = {"1", "true", "yes", "on"}


def read_secret(name: str, env: Mapping[str, str] | None = None, default: str = "") -> str:
    """Baca secret dari file `<name>_FILE` bila di-set (wajib ada), jika tidak dari env `<name>`."""
    source = os.environ if env is None else env
    path = source.get(f"{name}_FILE")
    if path:
        file = Path(path)
        if not file.is_file():
            raise RuntimeError(f"{name}_FILE di-set tetapi file tidak ditemukan")
        return file.read_text(encoding="utf-8").strip()
    return source.get(name, default)


def _str(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name)
    return value if value not in (None, "") else default


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    return int(_str(env, name, str(default)))


def _int_range(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    value = _int(env, name, default)
    if not low <= value <= high:
        raise RuntimeError(f"{name} di luar rentang {low}..{high}")
    return value


def _points_mode(env: Mapping[str, str]) -> str:
    value = _str(env, "ETL_LOYALTY_POINTS_MODE", "payment").strip().lower()
    if value not in ("product", "payment"):
        raise RuntimeError("ETL_LOYALTY_POINTS_MODE harus product|payment")
    # SEC-114 (L-25b): mode `product` (redeem = baris produk, pra-E-30) hanya untuk data historis; Odoo G18 menolak
    # produk poin. Ditolak di production (fail closed, selaras deploy-validate).
    if value == "product" and is_production(env):
        raise RuntimeError("ETL_LOYALTY_POINTS_MODE=product ditolak di production (SEC-114); gunakan payment")
    return value


def _epoch_auto(env: Mapping[str, str]) -> bool:
    value = _bool(env, "ETL_AUDIT_EPOCH_AUTO", False)
    # Fail closed: di production epoch baru HANYA lewat penanda `efn_audit.chain_epoch` dari runbook restore.
    if value and is_production(env):
        raise RuntimeError("ETL_AUDIT_EPOCH_AUTO=true ditolak di production; ubah penanda efn_audit.chain_epoch")
    return value


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    return _str(env, name, "true" if default else "false").strip().lower() in _TRUE


def _datetime(env: Mapping[str, str], name: str) -> datetime | None:
    """ISO 8601; tanpa zona = UTC. Kosong = None."""
    raw = _str(env, name, "")
    if not raw:
        return None
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass(frozen=True)
class PgTarget:
    host: str
    port: int
    user: str
    password: str = field(repr=False)
    dbname: str
    sslmode: str = "verify-full"
    sslrootcert: str | None = None


@dataclass(frozen=True)
class Settings:
    platform_pg: PgTarget
    odoo_pg: PgTarget
    odoo_enabled: bool = False
    ch_host: str = "clickhouse"
    ch_port: int = 8443
    ch_user: str = "efn_etl"
    ch_password: str = field(default="", repr=False)
    ch_database: str = "efn_dwh"
    ch_secure: bool = True
    ch_ca_file: str | None = None
    interval_seconds: int = 900
    overlap_seconds: int = 300
    batch_size: int = 5000
    max_pages_per_run: int = 200
    statement_timeout_ms: int = 300_000
    run_once: bool = False
    # Erasure ClickHouse (docs/04 §8.4): baca platform.dsar_request, hapus baris mart, publish
    # `privacy.erasure.completed` sebagai user RabbitMQ `efn-etl` (secret rabbitmq_password_etl).
    erasure_enabled: bool = True
    erasure_batch_size: int = 100
    erasure_mutation_timeout_seconds: int = 600
    amqp_url: str = "amqps://efn-etl@rabbitmq:5671"
    amqp_password: str = field(default="", repr=False)
    amqp_ca_file: str | None = None  # None = plaintext (hanya dev dengan EFN_ALLOW_PLAINTEXT)
    # Gelombang 12: mart GL (F-19) dan salinan audit tamper-evident. Default mati sampai grant Odoo diterapkan
    # (sql/odoo-readonly-grants.sql); keduanya membaca DB Odoo (ODOO_PG_*).
    gl_enabled: bool = False
    audit_copy_enabled: bool = False
    audit_settle_seconds: int = 600
    audit_late_window_seconds: int = 86_400
    audit_batch_size: int = 2000
    audit_recon_interval_seconds: int = 86_400
    audit_recon_content: bool = True
    # Chain epoch (restore DB Odoo, audit.decide_epoch): auto = epoch baru tanpa penanda (DITOLAK di production).
    audit_epoch_auto: bool = False
    audit_epoch_anchors: int = 20
    # Gelombang 13 (Fase 1): snapshot stok & kedaluwarsa (efn_etl/stock.py). Default = ETL_ENABLE_ODOO (grant sama).
    stock_enabled: bool = False
    stock_snapshot_interval_seconds: int = 3600
    # default_code produk "Poin EFN" (docs/04 §9.3) -> line_kind=points di fact_sales_line.
    points_product_codes: frozenset[str] = frozenset({"EFN-POINTS"})
    # Gelombang 14 (SEC-51/52): verifikasi sink audit Odoo + jangkar rantai lewat Loki (mTLS CN etl -> loki-tls).
    # Default aktif bila salinan audit aktif DAN LOKI_URL di-set; kunci/sertifikat wajib ada (gagal start bila tidak).
    audit_sink_enabled: bool = False
    loki_url: str = ""
    loki_ca_file: str | None = None
    loki_client_cert_file: str | None = None
    loki_client_key_file: str | None = None
    audit_sink_key: bytes = field(default=b"", repr=False)
    audit_sink_window_seconds: int = 90_000
    audit_anchor_lookback_seconds: int = 691_200
    # Gelombang 14 (sisa SEC-61): rekonsiliasi ledger poin BFF <-> pos.order Odoo (efn_etl/loyalty_recon.py).
    loyalty_recon_enabled: bool = False
    loyalty_recon_interval_seconds: int = 86_400
    loyalty_recon_lookback_hours: int = 72
    loyalty_recon_settle_hours: int = 6
    loyalty_recon_aged_hours: int = 24
    loyalty_recon_open_days: int = 30
    loyalty_recon_not_before: datetime | None = None
    # G18 (docs/04 §9.9 K-18-1/K-18-6, E-30; SEC-114): `payment` (default) | `product` (data historis, non-production).
    loyalty_points_mode: str = "payment"
    loyalty_points_tolerance_idr: int = 0
    # SEC-118: nilai 1 poin (Rp) — env SAMA dengan BFF `LOYALTY_POINT_VALUE_IDR`.
    loyalty_point_value_idr: int = 100
    # G18/W-19 (PDP v7 Q-P7/Q-P8): umur kolom pribadi saat dimuat (lapisan kedua TTL kolom ClickHouse). Env SAMA
    # dengan service clickhouse-init agar kedua lapisan konsisten.
    pseudonym_retention_years: int = 5
    geo_retention_days: int = 90
    # G21 (ADR-036 §0.7, docs/04 §13.2): wilayah kab/kota pembeli dari view Odoo efn_etl.partner_region + dim_region.
    # Default mati sampai efn_region terpasang dan grant G21 (sql/odoo-readonly-grants.sql) diterapkan.
    partner_region_enabled: bool = False
    # G22 (docs/04 §14.C.5): rekonsiliasi poin online (faktur SO) di dalam job loyalty_recon. Default mati sampai
    # E-28 (poin online Odoo) + view G22 sql/odoo-readonly-grants.sql diterapkan.
    loyalty_recon_online_enabled: bool = False
    # G22 (docs/04 §14.B, docs/08 §7.3 F-54): mart KPI dapur (efn_etl/kds.py). `kds_online_enabled` = baca kolom
    # efn_kds_ticket.efn_online_order_id (ada setelah efn_online_kds_bridge E-29a terpasang).
    kds_enabled: bool = False
    kds_online_enabled: bool = False
    # G32 (docs/04 §21, K25-08): mart waste & yield CK (efn_etl/waste.py). Default mati sampai efn_ck_production
    # terpasang dan grant G32 (sql/odoo-readonly-grants.sql) diterapkan.
    waste_enabled: bool = False
    # G44 (ADR-046, docs/04 §28.1): mart forecast (efn_etl/forecast.py) + akurasi mingguan. Default mati sampai model v2
    # efn_demand_forecast terpasang dan grant G44 (sql/odoo-readonly-grants.sql) diterapkan.
    forecast_enabled: bool = False
    # G46 (L-165, docs/04 §28.2a): histori penjualan ESB pra-cutover (efn_legacy_sales_daily) -> v_fc_sales_daily. Butuh
    # ETL_ENABLE_FORECAST + efn_legacy_history terpasang + grant G46.
    forecast_legacy_enabled: bool = False
    forecast_accuracy_weeks: int = 2
    forecast_accuracy_interval_seconds: int = 86_400
    # G50 (ADR-047, docs/04 §28.6/§28.7, L-153/L-154): event perilaku visitor (PG behavior.event_raw, DB platform) ->
    # fact_visitor_event + agg_visitor_*, erasure per subject_key. Default mati sampai tabel BFF + grant
    # sql/platform-behavior-grants.sql diterapkan; production OFF selama BEHAVIOR_TRACKING_ENABLED OFF (DPO).
    behavior_enabled: bool = False
    behavior_agg_days: int = 3
    behavior_agg_interval_seconds: int = 3600
    behavior_k_min: int = 10
    behavior_erasure_recheck_hours: int = 24
    behavior_erasure_batch_size: int = 500
    # G47 (docs/04 §28.13.8/§28.13.12): mart EFN Insight supermarket (efn_etl/sm.py, sm_cycle.py). Semua default mati.
    # ETL_ENABLE_SM butuh ETL_ENABLE_ODOO + grant G47; sm_stock_agg butuh juga ETL_ENABLE_STOCK. EXPIRY (#114) dan
    # CAMPAIGN (#117) butuh ETL_ENABLE_SM; CAMPAIGN ditolak di production selama PROMO_CAMPAIGN_ENABLED != true (L-180).
    sm_enabled: bool = False
    sm_companies: tuple[str, ...] = ("SMD",)
    sm_expiry_enabled: bool = False
    sm_campaign_enabled: bool = False
    sm_fill_recalc_days: int = 14
    sm_campaign_attr_days: int = 30
    sm_stock_backfill_days: int = 90
    # G51 B6 (spesifikasi lead §B6): rekonstruksi stok harian historis dari stock_move (efn_etl/sm_stock_hist.py).
    # 0 = mati (default, production); demo 90. Butuh ETL_ENABLE_SM.
    sm_stock_reconstruct_days: int = 0
    # G64 (docs/04 §28.17.2, ADR-052 Proposed): mart gudang (efn_etl/sm_wms.py). Default mati; butuh ETL_ENABLE_SM +
    # grant G64 (stock_picking_batch CE terpasang).
    sm_wms_enabled: bool = False

    @property
    def amqp_user(self) -> str:
        """Nama user RabbitMQ = properti AMQP `user_id` saat publish (SEC-08)."""
        return urlsplit(self.amqp_url).username or ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        e: Mapping[str, str] = os.environ if env is None else env
        allow_plain = plaintext_allowed(e)
        pg_host = _str(e, "PG_HOST", "postgres")
        pg_port = _int(e, "PG_PORT", 5432)
        pg_user = _str(e, "PG_USER", "efn_etl")
        pg_password = read_secret("PG_PASSWORD", e)
        pg_ssl = pg_ssl_settings(e, allow_plain)
        platform = PgTarget(
            host=pg_host,
            port=pg_port,
            user=pg_user,
            password=pg_password,
            dbname=_str(e, "PG_DB", _str(e, "PLATFORM_DB", "efn_platform")),
            sslmode=pg_ssl[0],
            sslrootcert=pg_ssl[1],
        )
        # Odoo dibaca dari read replica bila tersedia (R-O03); default ke host & TLS yang sama.
        odoo_ssl = pg_ssl_settings(e, allow_plain, prefix="ODOO_PG", fallback=pg_ssl)
        odoo = PgTarget(
            host=_str(e, "ODOO_PG_HOST", pg_host),
            port=_int(e, "ODOO_PG_PORT", pg_port),
            user=_str(e, "ODOO_PG_USER", pg_user),
            password=read_secret("ODOO_PG_PASSWORD", e) or pg_password,
            dbname=_str(e, "ODOO_DB", "efn_odoo"),
            sslmode=odoo_ssl[0],
            sslrootcert=odoo_ssl[1],
        )
        ch_secure = _bool(e, "CH_SECURE", True)
        if ch_secure:
            ch_ca: str | None = ca_file(e, "CH_CA_FILE")
        elif allow_plain:
            ch_ca = None
        else:
            raise TlsConfigError("CH_SECURE wajib true (ClickHouse HTTPS 8443)")

        erasure_enabled = _bool(e, "ETL_ERASURE_ENABLED", True)
        amqp_url = _str(e, "AMQP_URL", cls.amqp_url)
        amqp_ca: str | None = None
        if erasure_enabled:
            parts = urlsplit(amqp_url)
            if parts.scheme == "amqps":
                amqp_ca = ca_file(e, "AMQP_TLS_CA_FILE")
            elif not (parts.scheme == "amqp" and allow_plain):
                raise TlsConfigError("AMQP_URL wajib amqps:// (amqp:// hanya dengan EFN_ALLOW_PLAINTEXT)")
            if parts.password:
                raise TlsConfigError("AMQP_URL tidak boleh memuat password; gunakan RABBITMQ_PASSWORD_FILE")
            if not parts.username:
                raise TlsConfigError("AMQP_URL wajib memuat user (efn-etl)")
        odoo_enabled = _bool(e, "ETL_ENABLE_ODOO", False)
        audit_copy_enabled = _bool(e, "ETL_AUDIT_COPY_ENABLED", False)
        loki_url = _str(e, "LOKI_URL", "")
        sink_enabled = _bool(e, "ETL_AUDIT_SINK_ENABLED", audit_copy_enabled and bool(loki_url))
        loki_ca: str | None = None
        loki_cert: str | None = None
        loki_key: str | None = None
        sink_key = b""
        if sink_enabled:
            if not audit_copy_enabled:
                raise RuntimeError("ETL_AUDIT_SINK_ENABLED membutuhkan ETL_AUDIT_COPY_ENABLED=true")
            scheme = urlsplit(loki_url).scheme
            if scheme == "https":
                loki_ca = ca_file(e, "LOKI_CA_FILE")
                # loki-tls hanya menerima klien bersertifikat (allowlist CN) -> mTLS wajib.
                loki_cert = require_readable_file(_str(e, "LOKI_CLIENT_CERT_FILE", ""), "LOKI_CLIENT_CERT_FILE")
                loki_key = require_readable_file(_str(e, "LOKI_CLIENT_KEY_FILE", ""), "LOKI_CLIENT_KEY_FILE")
            elif not (scheme == "http" and allow_plain):
                raise TlsConfigError("LOKI_URL wajib https:// (http:// hanya dengan EFN_ALLOW_PLAINTEXT)")
            sink_key = load_key(read_secret("EFN_AUDIT_SINK_KEY", e).encode("utf-8"))
        points_codes = frozenset(
            code.strip() for code in _str(e, "ETL_POINTS_PRODUCT_CODES", "EFN-POINTS").split(",") if code.strip()
        )
        partner_region = _bool(e, "ETL_PARTNER_REGION_ENABLED", False)
        if partner_region and not odoo_enabled:
            raise RuntimeError("ETL_PARTNER_REGION_ENABLED membutuhkan ETL_ENABLE_ODOO=true")
        points_mode = _points_mode(e)
        loyalty_recon_enabled = _bool(e, "ETL_LOYALTY_RECON_ENABLED", odoo_enabled)
        recon_online = _bool(e, "ETL_LOYALTY_RECON_ONLINE_ENABLED", False)
        if recon_online and not (loyalty_recon_enabled and points_mode == "payment"):
            raise RuntimeError(
                "ETL_LOYALTY_RECON_ONLINE_ENABLED membutuhkan ETL_LOYALTY_RECON_ENABLED=true dan "
                "ETL_LOYALTY_POINTS_MODE=payment"
            )
        kds_enabled = _bool(e, "ETL_ENABLE_KDS", False)
        kds_online = _bool(e, "ETL_KDS_ONLINE_ENABLED", False)
        if kds_enabled and not odoo_enabled:
            raise RuntimeError("ETL_ENABLE_KDS membutuhkan ETL_ENABLE_ODOO=true")
        if kds_online and not kds_enabled:
            raise RuntimeError("ETL_KDS_ONLINE_ENABLED membutuhkan ETL_ENABLE_KDS=true")
        waste_enabled = _bool(e, "ETL_ENABLE_WASTE", False)
        if waste_enabled and not odoo_enabled:
            raise RuntimeError("ETL_ENABLE_WASTE membutuhkan ETL_ENABLE_ODOO=true")
        forecast_enabled = _bool(e, "ETL_ENABLE_FORECAST", False)
        if forecast_enabled and not odoo_enabled:
            raise RuntimeError("ETL_ENABLE_FORECAST membutuhkan ETL_ENABLE_ODOO=true")
        forecast_legacy = _bool(e, "ETL_ENABLE_FORECAST_LEGACY", False)
        if forecast_legacy and not forecast_enabled:
            raise RuntimeError("ETL_ENABLE_FORECAST_LEGACY membutuhkan ETL_ENABLE_FORECAST=true")
        sm_enabled = _bool(e, "ETL_ENABLE_SM", False)
        if sm_enabled and not odoo_enabled:
            raise RuntimeError("ETL_ENABLE_SM membutuhkan ETL_ENABLE_ODOO=true")
        try:
            sm_companies = parse_sm_companies(_str(e, "ETL_SM_COMPANIES", "SMD"))
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        sm_expiry = _bool(e, "ETL_ENABLE_SM_EXPIRY", False)
        if sm_expiry and not sm_enabled:
            raise RuntimeError("ETL_ENABLE_SM_EXPIRY membutuhkan ETL_ENABLE_SM=true")
        sm_campaign = _bool(e, "ETL_ENABLE_SM_CAMPAIGN", False)
        if sm_campaign and not sm_enabled:
            raise RuntimeError("ETL_ENABLE_SM_CAMPAIGN membutuhkan ETL_ENABLE_SM=true")
        if sm_campaign and is_production(e) and _str(e, "PROMO_CAMPAIGN_ENABLED", "false") != "true":
            # Pola L-180: hasil kampanye hanya dimuat bila kampanye promo memang aktif di production.
            raise RuntimeError("ETL_ENABLE_SM_CAMPAIGN ditolak di production selama PROMO_CAMPAIGN_ENABLED != true")
        sm_reconstruct_days = _int_range(e, "ETL_SM_STOCK_RECONSTRUCT_DAYS", 0, 0, 400)
        if sm_reconstruct_days and not sm_enabled:
            raise RuntimeError("ETL_SM_STOCK_RECONSTRUCT_DAYS > 0 membutuhkan ETL_ENABLE_SM=true")
        sm_wms = _bool(e, "ETL_ENABLE_SM_WMS", False)
        if sm_wms and not sm_enabled:
            raise RuntimeError("ETL_ENABLE_SM_WMS membutuhkan ETL_ENABLE_SM=true")
        return cls(
            platform_pg=platform,
            odoo_pg=odoo,
            odoo_enabled=odoo_enabled,
            ch_host=_str(e, "CH_HOST", "clickhouse"),
            ch_port=_int(e, "CH_PORT", 8443 if ch_secure else 8123),
            ch_user=_str(e, "CH_USER", "efn_etl"),
            ch_password=read_secret("CH_PASSWORD", e),
            ch_database=_str(e, "CH_DATABASE", "efn_dwh"),
            ch_secure=ch_secure,
            ch_ca_file=ch_ca,
            interval_seconds=_int(e, "ETL_INTERVAL_SECONDS", 900),
            overlap_seconds=_int(e, "ETL_OVERLAP_SECONDS", 300),
            batch_size=_int(e, "ETL_BATCH_SIZE", 5000),
            max_pages_per_run=_int(e, "ETL_MAX_PAGES_PER_RUN", 200),
            statement_timeout_ms=_int(e, "ETL_STATEMENT_TIMEOUT_MS", 300_000),
            run_once=_bool(e, "ETL_RUN_ONCE", False),
            erasure_enabled=erasure_enabled,
            erasure_batch_size=_int(e, "ETL_ERASURE_BATCH_SIZE", 100),
            erasure_mutation_timeout_seconds=_int(e, "ETL_ERASURE_MUTATION_TIMEOUT_SECONDS", 600),
            amqp_url=amqp_url,
            amqp_password=read_secret("RABBITMQ_PASSWORD", e) if erasure_enabled else "",
            amqp_ca_file=amqp_ca,
            gl_enabled=_bool(e, "ETL_ENABLE_GL", False),
            audit_copy_enabled=audit_copy_enabled,
            audit_settle_seconds=_int(e, "ETL_AUDIT_SETTLE_SECONDS", 600),
            audit_late_window_seconds=_int(e, "ETL_AUDIT_LATE_WINDOW_SECONDS", 86_400),
            audit_batch_size=_int(e, "ETL_AUDIT_BATCH_SIZE", 2000),
            audit_recon_interval_seconds=_int(e, "ETL_AUDIT_RECON_INTERVAL_SECONDS", 86_400),
            audit_recon_content=_bool(e, "ETL_AUDIT_RECON_CONTENT", True),
            audit_epoch_auto=_epoch_auto(e),
            audit_epoch_anchors=_int_range(e, "ETL_AUDIT_EPOCH_ANCHORS", 20, 1, 1000),
            stock_enabled=_bool(e, "ETL_ENABLE_STOCK", odoo_enabled),
            stock_snapshot_interval_seconds=_int(e, "ETL_STOCK_SNAPSHOT_INTERVAL_SECONDS", 3600),
            points_product_codes=points_codes,
            audit_sink_enabled=sink_enabled,
            loki_url=loki_url,
            loki_ca_file=loki_ca,
            loki_client_cert_file=loki_cert,
            loki_client_key_file=loki_key,
            audit_sink_key=sink_key,
            audit_sink_window_seconds=_int(e, "ETL_AUDIT_SINK_WINDOW_SECONDS", 90_000),
            audit_anchor_lookback_seconds=_int(e, "ETL_AUDIT_ANCHOR_LOOKBACK_SECONDS", 691_200),
            loyalty_recon_enabled=loyalty_recon_enabled,
            loyalty_recon_interval_seconds=_int(e, "ETL_LOYALTY_RECON_INTERVAL_SECONDS", 86_400),
            loyalty_recon_lookback_hours=_int(e, "ETL_LOYALTY_RECON_LOOKBACK_HOURS", 72),
            loyalty_recon_settle_hours=_int(e, "ETL_LOYALTY_RECON_SETTLE_HOURS", 6),
            loyalty_recon_aged_hours=_int(e, "ETL_LOYALTY_RECON_AGED_HOURS", 24),
            loyalty_recon_open_days=_int(e, "ETL_LOYALTY_RECON_OPEN_DAYS", 30),
            loyalty_recon_not_before=_datetime(e, "ETL_LOYALTY_RECON_NOT_BEFORE"),
            loyalty_points_mode=points_mode,
            loyalty_points_tolerance_idr=_int_range(e, "ETL_LOYALTY_POINTS_TOLERANCE_IDR", 0, 0, 1000),
            loyalty_point_value_idr=_int_range(e, "LOYALTY_POINT_VALUE_IDR", 100, 1, 1_000_000_000),
            pseudonym_retention_years=_int_range(e, "CH_PSEUDONYM_RETENTION_YEARS", 5, 1, 30),
            geo_retention_days=_int_range(e, "CH_GEO_RETENTION_DAYS", 90, 1, 3650),
            partner_region_enabled=partner_region,
            loyalty_recon_online_enabled=recon_online,
            kds_enabled=kds_enabled,
            kds_online_enabled=kds_online,
            waste_enabled=waste_enabled,
            forecast_enabled=forecast_enabled,
            forecast_legacy_enabled=forecast_legacy,
            forecast_accuracy_weeks=_int_range(e, "ETL_FORECAST_ACCURACY_WEEKS", 2, 1, 12),
            forecast_accuracy_interval_seconds=_int_range(
                e, "ETL_FORECAST_ACCURACY_INTERVAL_SECONDS", 86_400, 900, 7 * 86_400
            ),
            behavior_enabled=_bool(e, "ETL_ENABLE_BEHAVIOR", False),
            # Staging PG hanya 7 hari -> hitung ulang agregat maksimal 7 hari ke belakang.
            behavior_agg_days=_int_range(e, "ETL_BEHAVIOR_AGG_DAYS", 3, 1, 7),
            behavior_agg_interval_seconds=_int_range(e, "ETL_BEHAVIOR_AGG_INTERVAL_SECONDS", 3600, 900, 86_400),
            # k-anonim istilah pencarian di agregat 2 tahun (usulan 10, menunggu DPO Q-SM17).
            behavior_k_min=_int_range(e, "ETL_BEHAVIOR_K_MIN", 10, 2, 1000),
            behavior_erasure_recheck_hours=_int_range(e, "ETL_BEHAVIOR_ERASURE_RECHECK_HOURS", 24, 1, 168),
            behavior_erasure_batch_size=_int_range(e, "ETL_BEHAVIOR_ERASURE_BATCH_SIZE", 500, 1, 1000),
            sm_enabled=sm_enabled,
            sm_companies=sm_companies,
            sm_expiry_enabled=sm_expiry,
            sm_campaign_enabled=sm_campaign,
            sm_fill_recalc_days=_int_range(e, "ETL_SM_FILL_RECALC_DAYS", 14, 1, 120),
            sm_campaign_attr_days=_int_range(e, "ETL_SM_CAMPAIGN_ATTR_DAYS", 30, 1, 365),
            sm_stock_backfill_days=_int_range(e, "ETL_SM_STOCK_BACKFILL_DAYS", 90, 1, 400),
            sm_stock_reconstruct_days=sm_reconstruct_days,
            sm_wms_enabled=sm_wms,
        )
