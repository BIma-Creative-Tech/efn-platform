"""Klien akun service ESB mode `insight` (docs/04 §30.18.3): GET-only, 401 -> satu login ulang, companyCode asing
ditolak, jeda 60 dtk setelah login gagal, password dibaca ulang tiap login. Tanpa jaringan (transport palsu)."""

import base64
import json

import pytest

from efn_prodplan import metrics
from efn_prodplan.config import BrandConfig, ReadAccount
from efn_prodplan.esb import EsbError, EsbForbiddenCall, HttpResponse
from efn_prodplan.jobs import job_error_code
from efn_prodplan.service import esb_api_error
from efn_prodplan.service_account import EsbServiceAuthFailed, ServiceClients, ServiceOwner, service_scope

STG = "https://stg7.esb.co.id/core-stg"
NOW = 1_795_000_000.0


def _jwt(exp):
    seg = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    return f"h.{seg}.s"


class FakeTransport:
    def __init__(self, company="CORP-UJI"):
        self.company = company
        self.sent = []  # (method, path, auth)
        self.logins = []  # password yang diterima (hanya di test)
        self.reject_tokens: set[str] = set()
        self.login_status = 200
        self.counter = 0

    def send(self, method, url, headers, body, timeout):
        path = url.split("/core-stg", 1)[1].split("?", 1)[0]
        self.sent.append((method, path, headers.get("Authorization")))
        if path == "/auth/login":
            self.logins.append(json.loads(body)["password"])
            if self.login_status != 200:
                return HttpResponse(self.login_status, b"{}", {})
            self.counter += 1
            token = _jwt(int(NOW) + 3600) + str(self.counter)
            result = {"accessToken": token, "fullName": "Akun Baca", "companyCode": self.company, "flagActive": 1}
            return HttpResponse(200, json.dumps({"status": "ok", "result": result}).encode(), {})
        token = (headers.get("Authorization") or "").removeprefix("Bearer ")
        if token in self.reject_tokens:
            return HttpResponse(401, b"{}", {})
        return HttpResponse(200, json.dumps({"status": "ok", "result": {"data": [{"x": 1}]}}).encode(), {})


@pytest.fixture()
def setup(tmp_path):
    pw = tmp_path / "pw"
    pw.write_text("pw-awal", encoding="utf-8")
    transport = FakeTransport()
    clock = [NOW]
    brand = BrandConfig(key="pb", company_code="PB", esb_company_code="CORP-UJI", ck={4: (7,)})
    clients = ServiceClients(
        base_url=STG,
        mfg_mode="actual",
        transport=transport,
        brands=(brand,),
        accounts={"pb": ReadAccount(user="akun.baca", password_file=str(pw))},
        rate_per_sec=4.0,
        clock=lambda: clock[0],
    )
    return clients, transport, pw, clock


def test_lazy_login_then_get_with_service_token(setup):
    clients, transport, _, _ = setup
    client = clients.for_brand("pb")
    assert transport.sent == []  # login malas
    assert client.get("/product/bom", {"bomTypeID": 1}) == {"data": [{"x": 1}]}
    assert [s[1] for s in transport.sent] == ["/auth/login", "/product/bom"]
    assert transport.sent[1][2].startswith("Bearer ")
    clients.for_brand("pb").get("/product")
    assert [s[1] for s in transport.sent].count("/auth/login") == 1  # token dipakai ulang lintas klien
    assert "pw-awal" not in repr(client) and "Bearer" not in repr(clients.providers["pb"])


def test_writes_and_authorize_are_forbidden_before_socket(setup):
    clients, transport, _, _ = setup
    client = clients.for_brand("pb")
    assert client.allow_write is False
    with pytest.raises(EsbForbiddenCall):
        client.post_doc("simple_transfer", {"a": 1})
    with pytest.raises(EsbForbiddenCall):
        client.post_doc("simple_manufacturing", {"a": 1})
    with pytest.raises(EsbForbiddenCall):
        client.delete_doc("simple_transfer", "ST202612070001")
    with pytest.raises(EsbForbiddenCall):
        client.get("/simple-transfer/ST202612070001/authorize")
    with pytest.raises(EsbForbiddenCall):
        client._write("POST", "/simple-transfer/ST202612070001/authorize", b"{}")
    with pytest.raises(EsbForbiddenCall):
        client.login("x", "y")
    assert transport.sent == []  # tidak ada socket, termasuk login


def test_401_relogins_once_then_fails(setup):
    clients, transport, _, _ = setup
    client = clients.for_brand("pb")
    client.get("/product")
    first = transport.sent[-1][2].removeprefix("Bearer ")
    transport.reject_tokens.add(first)
    assert client.get("/product") == {"data": [{"x": 1}]}  # login ulang sekali -> sukses
    assert [s[1] for s in transport.sent].count("/auth/login") == 2
    # token baru pun ditolak -> satu login ulang lalu galat
    transport.reject_tokens.add(transport.sent[-1][2].removeprefix("Bearer "))
    transport.reject_tokens.add(f"{_jwt(int(NOW) + 3600)}3")
    with pytest.raises(EsbServiceAuthFailed):
        client.get("/product")
    assert [s[1] for s in transport.sent].count("/auth/login") == 3


def test_foreign_company_code_rejected_and_throttled(setup):
    clients, transport, _, clock = setup
    transport.company = "CORP-LAIN"
    before = metrics.SERVICE_LOGIN.value("pb", "company_mismatch")
    with pytest.raises(EsbServiceAuthFailed):
        clients.for_brand("pb").get("/product")
    assert metrics.SERVICE_LOGIN.value("pb", "company_mismatch") == before + 1
    assert [s[1] for s in transport.sent] == ["/auth/login"]  # token tidak pernah dipakai
    transport.company = "CORP-UJI"
    with pytest.raises(EsbServiceAuthFailed):
        clients.for_brand("pb").get("/product")  # masih dalam jeda 60 dtk -> tanpa login
    assert len(transport.logins) == 1
    clock[0] += 61
    assert clients.for_brand("pb").get("/product") == {"data": [{"x": 1}]}


def test_invalid_credentials_and_password_reread_each_login(setup):
    clients, transport, pw, clock = setup
    transport.login_status = 401
    with pytest.raises(EsbServiceAuthFailed):
        clients.for_brand("pb").get("/product")
    pw.write_text("pw-rotasi", encoding="utf-8")  # rotasi tanpa restart
    transport.login_status = 200
    clock[0] += 61
    clients.for_brand("pb").get("/product")
    assert transport.logins == ["pw-awal", "pw-rotasi"]


def test_login_unavailable_is_esb_unavailable_not_auth(setup):
    clients, transport, _, _ = setup
    transport.login_status = 503
    with pytest.raises(EsbError) as exc:
        clients.for_brand("pb").get("/product")
    assert not isinstance(exc.value, EsbServiceAuthFailed)
    assert job_error_code(exc.value) == "esb_unavailable"


def test_error_mapping_never_needs_login():
    assert job_error_code(EsbServiceAuthFailed("x")) == "esb_auth_failed"
    err = esb_api_error(EsbServiceAuthFailed("x"))
    assert (err.status, err.code) == (502, "esb_unavailable")  # bukan 401 session_expired


def test_expired_token_refreshed(setup):
    clients, transport, _, clock = setup
    clients.for_brand("pb").get("/product")
    clock[0] += 3600 - 29  # sisa < 30 dtk -> login baru
    clients.for_brand("pb").get("/product")
    assert [s[1] for s in transport.sent].count("/auth/login") == 2


def test_unknown_brand_has_no_client_and_owner_scope(setup):
    clients, _, _, _ = setup
    assert clients.for_brand("wtz") is None
    owner = ServiceOwner(actor_id=7, branch_ids=frozenset({4}), fixed_sources={4: (8,)}, scope=service_scope("pb"))
    assert owner.scope == "svc:pb" and owner.fixed_sources == {4: (8,)}


def test_job_budget_applies(setup):
    from efn_prodplan.esb import CallBudgetExceeded

    clients, _, _, _ = setup
    client = clients.for_brand("pb", max_calls=1)
    client.get("/product")
    with pytest.raises(CallBudgetExceeded):
        client.get("/product")
