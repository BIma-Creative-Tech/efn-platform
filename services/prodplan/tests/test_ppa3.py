"""Asersi `ppa3` (docs/04 §30.18.2) + App mode `insight`: vektor positif/negatif, `ppa2`/`ppa3` silang mode -> 401,
`/v1/session` -> 404, `codes` tanpa PB -> 403, identitas -> aktor Odoo (SoD dua uid)."""

import base64
import hashlib
import hmac
import itertools
import json

import pytest

from efn_prodplan.actor import (
    ActorInvalid,
    Identity,
    JtiCache,
    body_hash,
    make_header,
    make_header_ppa3,
    verify_assertion,
    verify_identity_assertion,
)
from efn_prodplan.api import App
from efn_prodplan.config import BrandConfig
from efn_prodplan.service_account import InsightIdentity, preview_branches
from efn_prodplan.workflow import ApiError, check_sod

KEY = ("cd" * 32).encode("ascii")
NOW = 1_795_000_000
_jti = itertools.count()


def claims(method="GET", path="/v1/meta", body=b"", **over):
    out = {
        "aud": "prodplan",
        "bh": body_hash(body),
        "codes": ["PB"],
        "exp": NOW + 60,
        "iat": NOW,
        "jti": f"{next(_jti):022d}",
        "m": method,
        "name": "Planner Rekaan",
        "p": path,
        "roles": ["pp_planner"],
        "sub": 42,
    }
    out.update(over)
    return out


def verify(header, method="GET", path="/v1/meta", body=b"", cache=None, now=NOW):
    return verify_identity_assertion(
        header, method=method, path=path, body=body, key=KEY, jti_cache=cache or JtiCache(), now=now
    )


def reason(header, **kw):
    with pytest.raises(ActorInvalid) as exc:
        verify(header, **kw)
    return exc.value.reason


def _raw_header(payload: bytes, key=KEY, prefix="ppa3"):
    p64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    sig = hmac.new(key, f"{prefix}.{p64}".encode(), hashlib.sha256).digest()
    return f"{prefix}.{p64}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"


# ---------------------------------------------------------------- format byte-exact
def test_header_format_is_json_stringify_of_11_ordered_keys():
    c = claims(name="Plänner é")
    header = make_header_ppa3(c, KEY)
    prefix, p64, sig = header.split(".")
    assert prefix == "ppa3" and len(sig) == 43
    payload = base64.urlsafe_b64decode(p64 + "=" * (-len(p64) % 4))
    # JSON.stringify: tanpa spasi, UTF-8 apa adanya, urutan kunci = urutan objek
    expected = json.dumps({k: c[k] for k in c}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert payload == expected
    assert payload.startswith(b'{"aud":"prodplan","bh":') and "Plänner".encode() in payload
    mac = hmac.new(KEY, ("ppa3." + p64).encode("ascii"), hashlib.sha256).digest()
    assert sig == base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
    assert header == _raw_header(expected)


def test_shared_vector_with_insight_web():
    """VEKTOR BERSAMA FE <-> BE.
    Salinan identik: services/insight-web/tests/prodplan-token-v3.test.ts ('vektor bersama').
    Ubah KEDUANYA bersamaan. Kunci = byte ASCII string hex (bukan hasil hex-decode); HMAC atas "ppa3." + payload."""
    key_text = "0123456789abcdef" * 4  # sintetis, bukan secret — gitleaks:allow
    expected = (
        '{"aud":"prodplan","bh":"47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU","codes":["IMD","PB"],"exp":1795000060,'
        '"iat":1795000000,"jti":"AAAAAAAAAAAAAAAAAAAAAA","m":"GET","name":"Rina Pünner",'
        '"p":"/v1/plans?brand=pb&limit=50","roles":["pp_planner","pp_warehouse"],"sub":7}'
    )
    path = "/v1/plans?brand=pb&limit=50"
    c = claims(
        "GET",
        path,
        b"",
        codes=["IMD", "PB"],
        roles=["pp_planner", "pp_warehouse"],
        name="Rina Pünner",
        sub=7,
        jti="A" * 22,
    )
    header = make_header_ppa3(c, key_text.encode("ascii"))
    prefix, p64, sig = header.split(".")
    assert prefix == "ppa3"
    assert base64.urlsafe_b64decode(p64 + "=" * (-len(p64) % 4)).decode("utf-8") == expected
    assert p64 == base64.urlsafe_b64encode(expected.encode("utf-8")).rstrip(b"=").decode()
    mac = hmac.new(key_text.encode("ascii"), f"ppa3.{p64}".encode("ascii"), hashlib.sha256).digest()
    assert sig == base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
    wrong = hmac.new(bytes.fromhex(key_text), f"ppa3.{p64}".encode("ascii"), hashlib.sha256).digest()
    assert sig != base64.urlsafe_b64encode(wrong).rstrip(b"=").decode()
    # dan pemverifikasi BE menerima header itu (waktu = iat)
    ident = verify_identity_assertion(
        header, method="GET", path=path, body=b"", key=key_text.encode("ascii"), jti_cache=JtiCache(), now=NOW
    )
    assert ident == Identity(7, "Rina Pünner", frozenset({"pp_planner", "pp_warehouse"}), frozenset({"IMD", "PB"}))


def test_positive_identity():
    ident = verify(make_header_ppa3(claims(codes=["IMD", "PB"], roles=["pp_planner", "pp_warehouse"]), KEY))
    assert ident == Identity(42, "Planner Rekaan", frozenset({"pp_planner", "pp_warehouse"}), frozenset({"IMD", "PB"}))
    assert "Planner Rekaan" not in repr(ident)


def test_body_and_query_binding():
    body = b'{"row_version":3}'
    path = "/v1/order-moq?brand=pb"
    header = make_header_ppa3(claims("PUT", path, body), KEY)
    assert verify(header, method="PUT", path=path, body=body).uid == 42
    assert reason(make_header_ppa3(claims("PUT", path, body), KEY), method="PUT", path=path, body=b"{}") == "body_hash"
    assert reason(make_header_ppa3(claims("PUT", path, body), KEY), method="POST", path=path, body=body) == "binding"
    other = "/v1/order-moq?brand=wtz"
    assert reason(make_header_ppa3(claims("PUT", path, body), KEY), method="PUT", path=other, body=body) == "binding"


# ---------------------------------------------------------------- negatif
def test_wrong_key_and_tampering():
    assert reason(make_header_ppa3(claims(), ("ef" * 32).encode())) == "signature"
    header = make_header_ppa3(claims(), KEY)
    assert reason(header[:-1] + ("A" if header[-1] != "A" else "B")) == "signature"
    # HMAC dengan awalan ppa2 (pesan berbeda) tidak sah untuk ppa3
    payload = json.dumps(claims(), separators=(",", ":")).encode()
    p64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    sig2 = _raw_header(payload, prefix="ppa2").split(".")[2]
    assert reason(f"ppa3.{p64}.{sig2}") == "signature"


def test_expired_and_future_and_ttl():
    assert reason(make_header_ppa3(claims(), KEY), now=NOW + 60) == "expired"
    assert reason(make_header_ppa3(claims(iat=NOW + 31, exp=NOW + 91), KEY)) == "expired"
    assert verify(make_header_ppa3(claims(iat=NOW + 30, exp=NOW + 90), KEY)).uid == 42
    assert reason(make_header_ppa3(claims(exp=NOW + 120), KEY)) == "expired"
    assert reason(make_header_ppa3(claims(iat="1", exp=NOW + 60), KEY)) == "time"


def test_replay_rejected():
    cache = JtiCache()
    header = make_header_ppa3(claims(), KEY)
    verify(header, cache=cache)
    assert reason(header, cache=cache) == "replay"


def test_extra_missing_or_reordered_keys_rejected():
    c = claims()
    extra = _raw_header(json.dumps({**c, "x": 1}, separators=(",", ":")).encode())
    assert reason(extra) == "keys"
    missing = dict(c)
    missing.pop("name")
    assert reason(_raw_header(json.dumps(missing, separators=(",", ":")).encode())) == "keys"
    reordered = {"bh": c["bh"], **{k: v for k, v in c.items() if k != "bh"}}
    assert reason(_raw_header(json.dumps(reordered, separators=(",", ":")).encode())) == "keys"
    dup = _raw_header(b'{"aud":"prodplan","aud":"prodplan"}')
    assert reason(dup) == "payload"


def test_aud_and_claim_domains():
    assert reason(make_header_ppa3(claims(aud="insight"), KEY)) == "aud"
    bad = [
        {"roles": ["pp_admin"]},  # di luar PP_ROLES
        {"roles": []},
        {"roles": ["pp_warehouse", "pp_planner"]},  # tidak urut
        {"roles": ["pp_planner", "pp_planner"]},
        {"codes": ["SMD"]},  # bukan ESB_CODES
        {"codes": []},
        {"codes": ["PB", "IMD"]},  # tidak urut
        {"sub": 0},
        {"sub": "42"},
        {"sub": True},
        {"name": ""},
        {"name": "x" * 65},
        {"name": "Planner\nRekaan"},
        {"p": "/v2/meta"},
        {"m": "get", "p": "/v1/meta"},
    ]
    for over in bad:
        method = over.get("m", "GET")
        path = over.get("p", "/v1/meta")
        assert reason(make_header_ppa3(claims(method, path, **over), KEY), method=method, path=path) == "claims", over


def test_jti_format():
    assert reason(make_header_ppa3(claims(jti="short"), KEY)) == "jti"


def test_ppa2_and_ppa3_cross_rejected_by_regex():
    ppa2 = make_header(
        {
            "aud": "prodplan",
            "bh": body_hash(b""),
            "exp": NOW + 60,
            "iat": NOW,
            "jti": "j" * 22,
            "m": "GET",
            "p": "/v1/meta",
            "sid": "s" * 43,
        },
        KEY,
    )
    assert reason(ppa2) == "format"
    with pytest.raises(ActorInvalid) as exc:
        verify_assertion(
            make_header_ppa3(claims(), KEY),
            method="GET",
            path="/v1/meta",
            body=b"",
            key=KEY,
            jti_cache=JtiCache(),
            now=NOW,
        )
    assert exc.value.reason == "format"
    assert reason("ppa3." + "a" * 1801 + "." + "b" * 43) == "format"


# ---------------------------------------------------------------- identitas -> aktor Odoo
class FakeActors:
    def __init__(self):
        self.ids: dict[tuple[str, int], int] = {}
        self.calls = []

    def upsert_odoo(self, esb_env, esb_brand, odoo_uid, display_name):
        self.calls.append((esb_env, esb_brand, odoo_uid, display_name))
        return self.ids.setdefault((esb_brand, odoo_uid), 2_000_000 + len(self.ids))


PB = BrandConfig(key="pb", company_code="PB", esb_company_code="CORP-UJI", ck={4: (7,), 38: (99,)})
SOURCES = {"pb": {4: (8,), 12: (21,)}}


def identity(actors=None):
    return InsightIdentity(esb_env="staging", brands=(PB,), source_locations=SOURCES, actors=actors or FakeActors())


def test_identity_maps_to_odoo_actor_with_preview_branches():
    actors = FakeActors()
    resolver = identity(actors)
    actor = resolver.resolve(Identity(42, "Planner", frozenset({"pp_planner"}), frozenset({"PB"})))
    assert actor.brand == "pb" and actor.branch_ids == frozenset({4, 12, 38}) == preview_branches(PB, SOURCES)
    assert actor.sub == 2_000_000 and actor.roles == frozenset({"pp_planner"})
    assert actor.doc_insert == frozenset() and actor.doc_delete == frozenset()
    resolver.resolve(Identity(42, "Planner", frozenset({"pp_planner"}), frozenset({"PB"})))
    assert len(actors.calls) == 1  # cache memori: tanpa upsert ulang bila nama sama
    resolver.resolve(Identity(42, "Planner Baru", frozenset({"pp_planner"}), frozenset({"PB"})))
    assert actors.calls[-1] == ("staging", "pb", 42, "Planner Baru")  # nama berubah -> diperbarui


def test_codes_without_pb_is_403():
    with pytest.raises(ApiError) as exc:
        identity().resolve(Identity(42, "X", frozenset({"pp_planner"}), frozenset({"IMD"})))
    assert (exc.value.status, exc.value.code) == (403, "forbidden")


def test_sod_two_odoo_uids_distinct_same_uid_rejected():
    resolver = identity()
    planner = resolver.resolve(Identity(42, "P", frozenset({"pp_planner"}), frozenset({"PB"})))
    warehouse = resolver.resolve(Identity(43, "W", frozenset({"pp_warehouse"}), frozenset({"PB"})))
    check_sod(warehouse.sub, planner.sub, planner.sub)  # dua uid Odoo berbeda -> boleh
    same = resolver.resolve(Identity(42, "P", frozenset({"pp_warehouse"}), frozenset({"PB"})))
    with pytest.raises(ApiError) as exc:
        check_sod(same.sub, planner.sub, planner.sub)
    assert exc.value.code == "sod_violation"


# ---------------------------------------------------------------- App mode insight
class Stub:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def handler(*args):
            self.calls.append((name, args))
            if name == "post":
                raise ApiError(403, "preview_mode")
            return {"ok": name}

        return handler


def app(service=None, resolver=None):
    return App(
        enabled=True,
        assert_key=KEY,
        service=service or Stub(),
        ready_check=lambda: True,
        clock=lambda: NOW,
        auth_mode="insight",
        identity=resolver or identity(),
    )


def call(a, method, path, body=b"", header=None):
    status, _, out = a.handle(method, path, {"x-efn-actor": header} if header else {}, body)
    return status, json.loads(out)


def test_insight_app_accepts_ppa3_and_passes_actor():
    svc = Stub()
    a = app(svc)
    status, out = call(a, "GET", "/v1/meta", header=make_header_ppa3(claims(), KEY))
    assert status == 200 and out == {"ok": "meta"}
    actor = svc.calls[0][1][0]
    assert actor.brand == "pb" and actor.sub >= 2_000_000


def test_insight_app_rejects_ppa2_and_session_routes_404():
    a = app()
    ppa2 = make_header(
        {
            "aud": "prodplan",
            "bh": body_hash(b""),
            "exp": NOW + 60,
            "iat": NOW,
            "jti": "k" * 22,
            "m": "GET",
            "p": "/v1/meta",
            "sid": "s" * 43,
        },
        KEY,
    )
    assert call(a, "GET", "/v1/meta", header=ppa2) == (
        401,
        {"error": {"code": "actor_invalid", "message": "Identitas pengguna tidak valid"}},
    )
    for method in ("POST", "GET", "DELETE"):
        status, out = call(a, method, "/v1/session", header=make_header_ppa3(claims(method, "/v1/session"), KEY))
        assert status == 404 and out["error"]["code"] == "not_found"


def test_insight_app_codes_without_pb_403_and_without_identity_503():
    a = app()
    header = make_header_ppa3(claims(codes=["IMD"]), KEY)
    assert call(a, "GET", "/v1/meta", header=header)[0] == 403
    disabled = App(enabled=True, assert_key=KEY, service=Stub(), ready_check=lambda: True, auth_mode="insight")
    assert call(disabled, "GET", "/v1/meta")[0] == 503


def test_esb_app_rejects_ppa3():
    from efn_prodplan.session import SessionStore

    a = App(
        enabled=True,
        assert_key=KEY,
        service=Stub(),
        ready_check=lambda: True,
        sessions=SessionStore(),
        login=object(),
        clock=lambda: NOW,
    )
    assert call(a, "GET", "/v1/meta", header=make_header_ppa3(claims(), KEY))[0] == 401


def test_insight_post_returns_403_preview_mode():
    a = app()
    path = "/v1/plans/0b6f1c1e-1111-4222-8333-444455556666/post"
    body = b'{"phase":"transfers"}'
    status, out = call(a, "POST", path, body, make_header_ppa3(claims("POST", path, body), KEY))
    assert status == 403 and out["error"]["code"] == "preview_mode"
