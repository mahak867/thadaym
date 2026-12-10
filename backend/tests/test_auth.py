"""FR-1: bcrypt, sessions, inactivity lock, server-side role enforcement."""
from datetime import timedelta

import pytest

from c_fixtures import *  # noqa: F401,F403
from c_fixtures import audit_rows, login, new_case


def test_login_returns_token_user_and_limit(app_client):
    d = login(app_client, "io.kumar", "Thadayam@2026")
    assert len(d["token"]) >= 32
    assert d["user"]["role"] == "IO" and d["user"]["username"] == "io.kumar"
    assert "password_hash" not in d["user"]
    assert d["inactivity_minutes"] == 30


def test_password_stored_as_bcrypt_not_plaintext(dbconn):
    row = dbconn.execute("SELECT password_hash FROM users WHERE username='io.kumar'").fetchone()
    assert row["password_hash"].startswith("$2") and "Thadayam@2026" not in row["password_hash"]
    from thadayam.auth import verify_password

    assert verify_password("Thadayam@2026", row["password_hash"])
    assert not verify_password("wrong", row["password_hash"])


def test_wrong_password_rejected_and_audited(app_client, dbconn):
    before = len(audit_rows(dbconn, "LOGIN_FAILED", username="io.kumar"))
    r = app_client.post("/api/auth/login", json={"username": "io.kumar", "password": "nope"})
    assert r.status_code == 401
    assert len(audit_rows(dbconn, "LOGIN_FAILED", username="io.kumar")) == before + 1


def test_unknown_user_rejected_and_audited(app_client, dbconn):
    r = app_client.post("/api/auth/login", json={"username": "ghost", "password": "x"})
    assert r.status_code == 401
    rows = audit_rows(dbconn, "LOGIN_FAILED", username="ghost")
    assert rows and rows[-1]["detail"]["username"] == "ghost"


def test_login_audit_has_computer_name(app_client, dbconn):
    login(app_client, "io.kumar", "Thadayam@2026")
    row = audit_rows(dbconn, "LOGIN", username="io.kumar")[-1]
    assert row["computer_name"]


def test_requires_token(app_client):
    assert app_client.get("/api/me").status_code == 401
    assert app_client.get("/api/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert app_client.get("/api/cases").status_code == 401


def test_me(app_client, io_h):
    assert app_client.get("/api/me", headers=io_h).json()["username"] == "io.kumar"


def test_logout_ends_session_and_audits(app_client, io_h, dbconn):
    n = len(audit_rows(dbconn, "LOGOUT", username="io.kumar"))
    assert app_client.post("/api/auth/logout", headers=io_h).status_code == 200
    assert app_client.get("/api/me", headers=io_h).status_code == 401
    assert len(audit_rows(dbconn, "LOGOUT", username="io.kumar")) == n + 1


def test_lock_after_inactivity_and_unlock(app_client, io_h, dbconn, monkeypatch):
    from thadayam import auth

    t0 = auth._now()
    assert app_client.post("/api/auth/ping", headers=io_h).status_code == 200
    monkeypatch.setattr(auth, "_now", lambda: t0 + timedelta(minutes=31))
    r = app_client.post("/api/auth/ping", headers=io_h)
    assert r.status_code == 423
    # every protected endpoint stays locked
    assert app_client.get("/api/cases", headers=io_h).status_code == 423
    assert app_client.get("/api/me", headers=io_h).status_code == 423
    assert len(audit_rows(dbconn, "LOCK", username="io.kumar")) >= 1
    # wrong password does not unlock
    assert app_client.post("/api/auth/unlock", json={"password": "bad"}, headers=io_h).status_code == 401
    assert app_client.get("/api/cases", headers=io_h).status_code == 423
    # right password does
    assert app_client.post("/api/auth/unlock", json={"password": "Thadayam@2026"}, headers=io_h).status_code == 200
    assert app_client.get("/api/cases", headers=io_h).status_code == 200
    assert len(audit_rows(dbconn, "UNLOCK", username="io.kumar")) >= 1


def test_activity_resets_inactivity_timer(app_client, io_h, monkeypatch):
    from thadayam import auth

    t0 = auth._now()
    for minutes in (20, 40, 60):  # each gap is 20 minutes, below the 30 minute limit
        monkeypatch.setattr(auth, "_now", lambda m=minutes: t0 + timedelta(minutes=m))
        assert app_client.post("/api/auth/ping", headers=io_h).status_code == 200


def test_inactivity_limit_is_configurable(app_client, io_h, dbconn, monkeypatch):
    from thadayam import auth

    dbconn.execute("UPDATE settings SET value='2' WHERE key='inactivity_minutes'")
    dbconn.commit()
    try:
        t0 = auth._now()
        monkeypatch.setattr(auth, "_now", lambda: t0 + timedelta(minutes=3))
        assert app_client.post("/api/auth/ping", headers=io_h).status_code == 423
    finally:
        dbconn.execute("UPDATE settings SET value='30' WHERE key='inactivity_minutes'")
        dbconn.commit()


def test_unlock_on_unlocked_session_needs_password(app_client, io_h):
    assert app_client.post("/api/auth/unlock", json={"password": "bad"}, headers=io_h).status_code == 401


# ----- role enforcement (server side)
ADMIN_FORBIDDEN = [
    ("get", "/api/cases", None),
    ("post", "/api/cases", {"crime_no": "X", "folder_path": "/tmp"}),
    ("get", "/api/cases/1", None),
    ("post", "/api/cases/1/scan", None),
    ("patch", "/api/cases/1/files/1", {"record_type": "CDR"}),
    ("post", "/api/cases/1/parse", {"file_ids": [1]}),
    ("get", "/api/cases/1/files/1/rejected", None),
    ("get", "/api/cases/1/rows/cdr/1", None),
    ("get", "/api/cases/1/chat", None),
    ("post", "/api/cases/1/chat", {"question": "hi"}),
    ("get", "/api/cases/1/links", None),
    ("get", "/api/cases/1/money-trail", None),
    ("get", "/api/cases/1/towers?number=9876543210", None),
    ("get", "/api/cases/1/suggestions", None),
    ("get", "/api/templates", None),
    ("post", "/api/cases/1/documents", {"template_id": 1, "title": "t", "fields": {}}),
    ("get", "/api/cases/1/documents", None),
    ("get", "/api/documents/1/download?fmt=pdf", None),
    ("post", "/api/cases/1/evidence-pack", None),
]
IO_FORBIDDEN = [
    ("get", "/api/admin/users", None),
    ("post", "/api/admin/users", {"username": "u", "password": "longenough1", "role": "IO"}),
    ("get", "/api/admin/audit", None),
    ("get", "/api/admin/audit/verify", None),
    ("get", "/api/admin/audit/export", None),
    ("post", "/api/admin/cases/1/anonymised-export", None),
]


@pytest.mark.parametrize("method,url,body", ADMIN_FORBIDDEN)
def test_admin_gets_403_on_io_endpoints(app_client, admin_h, method, url, body):
    r = getattr(app_client, method)(url, headers=admin_h, **({"json": body} if body is not None else {}))
    assert r.status_code == 403, (url, r.status_code, r.text)


@pytest.mark.parametrize("method,url,body", IO_FORBIDDEN)
def test_io_gets_403_on_admin_endpoints(app_client, io_h, method, url, body):
    r = getattr(app_client, method)(url, headers=io_h, **({"json": body} if body is not None else {}))
    assert r.status_code == 403, (url, r.status_code, r.text)


def test_admin_can_use_admin_endpoints_and_system(app_client, admin_h):
    assert app_client.get("/api/admin/users", headers=admin_h).status_code == 200
    assert app_client.get("/api/system/eval", headers=admin_h).status_code in (200, 404)


def test_403_precedes_case_lookup(app_client, admin_h):
    # a case that does not exist still gives 403, never leaking existence
    assert app_client.get("/api/cases/999999", headers=admin_h).status_code == 403


def test_every_audit_entry_in_chain_valid(dbconn):
    from thadayam import audit

    dbconn.commit()
    assert audit.verify_chain(dbconn)["ok"]
