"""Mode pratinjau (`PRODPLAN_AUTH_MODE=insight`, docs/04 §30.18.2–§30.18.3, ADR-051 §9 amandemen A3 Proposed).

- `ServiceTokenProvider`: token akses akun service ESB KHUSUS BACA per brand. Token hanya di memori proses (tidak ke PG,
  log, metrik, repr); login malas saat panggilan pertama; password dibaca ulang dari file setiap login (rotasi tanpa
  restart); login gagal -> jeda 60 dtk per brand; `result.companyCode` ≠ `PRODPLAN_ESB_COMPANY_CODES` -> token dibuang
  + `esb_auth_failed` (melindungi dari akun brand salah).
- `ServiceEsbClient`: `EsbClient` dengan `allow_write=False` PERMANEN (hanya `POST /auth/login` lewat klien login
  terpisah + allowlist GET; POST/DELETE lain -> `EsbForbiddenCall` sebelum socket). ESB 401 -> token dibuang, login
  ulang SEKALI, lalu `EsbServiceAuthFailed`.
- `InsightIdentity`: `ppa3` terverifikasi -> `Actor` (`sub` = `prodplan.actor.id` aktor `kind='odoo'`).
- `ServiceOwner`: pemilik job di mode ini (tidak pernah `needs_login`).

Risiko R-S17 (akun service = sementara akun admin ESB) dimitigasi klien GET-only + start ditolak bila tulis aktif.
"""

import logging
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from efn_prodplan import metrics
from efn_prodplan.actor import Actor, Identity
from efn_prodplan.config import BrandConfig, ConfigError, ReadAccount, read_secret_file
from efn_prodplan.esb import (
    EsbAuthError,
    EsbClient,
    EsbError,
    EsbForbiddenCall,
    EsbInvalidCredentials,
    HttpResponse,
    TokenBucket,
    Transport,
    classify_call,
)
from efn_prodplan.logs import log_event
from efn_prodplan.session import READ_MIN_REMAINING, token_expiry
from efn_prodplan.workflow import ApiError

LOGIN_BACKOFF_SECONDS = 60.0
ACTOR_CACHE_MAX = 10_000
LOGIN_RESULTS = ("ok", "invalid_credentials", "company_mismatch", "esb_unavailable", "throttled", "secret_unreadable")


class EsbServiceAuthFailed(EsbAuthError):
    """Akun service tidak bisa login / token ditolak dua kali / companyCode asing -> job `esb_auth_failed`, API 502."""


# ====================================================================== token akun service
class ServiceTokenProvider:
    def __init__(
        self,
        *,
        brand: str,
        account: ReadAccount,
        expected_company_code: str,
        login_client: Callable[[], EsbClient],
        clock: Callable[[], float] = time.time,
        backoff_seconds: float = LOGIN_BACKOFF_SECONDS,
    ) -> None:
        self._brand = brand
        self._account = account
        self._expected = expected_company_code
        self._login_client = login_client
        self._clock = clock
        self._backoff = backoff_seconds
        self._token: str | None = None
        self._exp = 0.0
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"ServiceTokenProvider(brand={self._brand!r}, token=***)"

    def _result(self, result: str) -> None:
        metrics.SERVICE_LOGIN.inc(self._brand, result)
        log_event(
            "esb_service_login",
            logging.INFO if result == "ok" else logging.WARNING,
            esb_brand=self._brand,
            result=result,
        )

    def _fail(self, result: str, exc: type[EsbError], now: float) -> EsbError:
        self._token = None
        self._blocked_until = now + self._backoff
        self._result(result)
        return exc(f"login akun service ESB gagal ({result})")

    def token(self) -> str:
        """Token hidup (sisa >= 30 dtk) atau login baru. Login gagal -> jeda 60 dtk (maks 1 login gagal/menit/brand)."""
        with self._lock:
            now = self._clock()
            if self._token and self._exp - now >= READ_MIN_REMAINING:
                return self._token
            if now < self._blocked_until:
                self._result("throttled")
                raise EsbServiceAuthFailed("login akun service ESB ditahan (jeda setelah gagal)")
            try:
                password = read_secret_file(self._account.password_file, "PRODPLAN_ESB_READ_PASSWORD")
            except ConfigError:
                raise self._fail("secret_unreadable", EsbServiceAuthFailed, now) from None
            try:
                login = self._login_client().login(self._account.user, password)
            except EsbInvalidCredentials:
                raise self._fail("invalid_credentials", EsbServiceAuthFailed, now) from None
            except EsbError:
                raise self._fail("esb_unavailable", EsbError, now) from None
            if not login.flag_active or not login.access_token:
                raise self._fail("invalid_credentials", EsbServiceAuthFailed, now)
            if login.company_code != self._expected:
                raise self._fail("company_mismatch", EsbServiceAuthFailed, now)  # token dibuang, tidak dipakai
            self._token = login.access_token
            self._exp = token_expiry(login.access_token, now)
            self._result("ok")
            return self._token

    def invalidate(self, token: str) -> None:
        with self._lock:
            if self._token == token:
                self._token = None


# ====================================================================== klien GET-only
class ServiceEsbClient(EsbClient):
    """Klien baca bertoken akun service. `allow_write` selalu False; tidak ada logout (token milik proses)."""

    def __init__(self, *args: Any, provider: ServiceTokenProvider, **kwargs: Any) -> None:
        kwargs["allow_write"] = False
        super().__init__(*args, **kwargs)
        self._provider = provider

    def __repr__(self) -> str:
        return f"ServiceEsbClient(calls={self.calls})"

    def get_response(self, path: str, params: Mapping[str, Any] | None = None) -> HttpResponse:
        classify_call("GET", path, mfg_mode=self.mfg_mode, allow_write=False)
        query = urllib.parse.urlencode([(k, v) for k, v in (params or {}).items() if v is not None])
        token = self._provider.token()
        response = self._send_retry("GET", path, query, None, token)
        if response.status != 401:
            return response
        self._provider.invalidate(token)
        token = self._provider.token()  # login ulang SEKALI
        response = self._send_retry("GET", path, query, None, token)
        if response.status == 401:
            self._provider.invalidate(token)
            raise EsbServiceAuthFailed("token akun service ESB ditolak (401)")
        return response

    def _require_token(self) -> str:
        raise EsbForbiddenCall("klien akun service ESB hanya baca")

    def login(self, username: str, password: str) -> Any:
        raise EsbForbiddenCall("klien akun service ESB tidak login langsung")

    def logout(self) -> None:
        return


class ServiceClients:
    """Satu penyedia token per brand + token bucket per brand (R-O10). Login lewat klien tanpa token terpisah."""

    def __init__(
        self,
        *,
        base_url: str,
        mfg_mode: str,
        transport: Transport,
        brands: Sequence[BrandConfig],
        accounts: Mapping[str, ReadAccount],
        timeout: float = 30.0,
        rate_per_sec: float = 2.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._base = base_url
        self._mfg = mfg_mode
        self._transport = transport
        self._timeout = timeout
        self._buckets = {b.key: TokenBucket(rate_per_sec) for b in brands}
        login_bucket = TokenBucket(rate_per_sec)

        def login_client() -> EsbClient:
            return EsbClient(
                base_url, None, transport, login_bucket, mfg_mode=mfg_mode, allow_write=False, timeout=timeout
            )

        self.providers = {
            b.key: ServiceTokenProvider(
                brand=b.key,
                account=accounts[b.key],
                expected_company_code=b.esb_company_code,
                login_client=login_client,
                clock=clock,
            )
            for b in brands
            if b.key in accounts
        }

    def for_brand(self, brand: str, *, max_calls: int | None = None) -> ServiceEsbClient | None:
        provider = self.providers.get(brand)
        if provider is None:
            return None
        return ServiceEsbClient(
            self._base,
            None,
            self._transport,
            self._buckets[brand],
            mfg_mode=self._mfg,
            timeout=self._timeout,
            max_calls=max_calls,
            provider=provider,
        )


# ====================================================================== identitas ppa3 -> Actor
class OdooActorStore(Protocol):
    def upsert_odoo(self, esb_env: str, esb_brand: str, odoo_uid: int, display_name: str) -> int: ...


LocationMap = Mapping[str, Mapping[int, tuple[int, ...]]]


def preview_branches(brand: BrandConfig, source_locations: LocationMap) -> frozenset[int]:
    """Cabang yang boleh direncanakan/dibaca di mode `insight` = cabang CK ∪ cabang `PRODPLAN_SOURCE_LOCATIONS`."""
    return frozenset(brand.ck) | frozenset(source_locations.get(brand.key, {}))


class InsightIdentity:
    """§30.18.2 langkah setelah verifikasi: brand ∈ PRODPLAN_BRANDS dengan kode PT ∈ `codes` (else 403 `forbidden`),
    upsert aktor Odoo (cache memori uid -> (nama, id); nama berubah -> upsert ulang), lalu `Actor`."""

    def __init__(
        self,
        *,
        esb_env: str,
        brands: Sequence[BrandConfig],
        source_locations: Mapping[str, Mapping[int, tuple[int, ...]]],
        actors: OdooActorStore,
    ) -> None:
        self._env = esb_env
        self._brands = tuple(brands)
        self._sources = source_locations
        self._actors = actors
        self._cache: dict[tuple[str, int], tuple[str, int]] = {}
        self._lock = threading.Lock()

    def _actor_id(self, brand: str, uid: int, name: str) -> int:
        key = (brand, uid)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None and cached[0] == name:
            return cached[1]
        actor_id = int(self._actors.upsert_odoo(self._env, brand, uid, name[:64]))
        with self._lock:
            if len(self._cache) >= ACTOR_CACHE_MAX:
                self._cache.clear()
            self._cache[key] = (name, actor_id)
        return actor_id

    def resolve(self, ident: Identity) -> Actor:
        brand = next((b for b in self._brands if b.company_code in ident.codes), None)
        if brand is None:
            raise ApiError(403, "forbidden")
        return Actor(
            sub=self._actor_id(brand.key, ident.uid, ident.name),
            name=ident.name,
            roles=ident.roles,
            brand=brand.key,
            branch_ids=preview_branches(brand, self._sources),
        )


# ====================================================================== pemilik job
@dataclass(frozen=True)
class ServiceOwner:
    """Pengganti `Session` untuk `JobRunner` di mode `insight`: GET memakai akun service, sumber transfer dari env."""

    actor_id: int
    branch_ids: frozenset[int]
    fixed_sources: Mapping[int, tuple[int, ...]] = field(default_factory=dict)
    scope: str = ""


def service_scope(brand: str) -> str:
    """Kunci cache katalog BOM/nama di mode `insight`: data dibaca dengan hak akun service yang sama untuk semua
    pengguna brand itu, jadi cache dibagi per brand (bukan per aktor seperti §30.17.6)."""
    return f"svc:{brand}"
