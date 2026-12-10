"""Shared fixtures for module C tests (auth, cases, docs, api).

Test files do `from c_fixtures import *`. The database `thadayam_test_c` is created once per
pytest process and dropped at exit. THADAYAM_DSN is set before thadayam.db is imported.
"""
from __future__ import annotations

import atexit
import hashlib
import os
import tempfile
import uuid
from pathlib import Path

import psycopg
import pytest

TEST_DB = "thadayam_test_c"
ADMIN_DSN = "host=/tmp port=5433 dbname=postgres user=postgres"
TEST_DSN = f"host=/tmp port=5433 dbname={TEST_DB} user=postgres"
os.environ["THADAYAM_DSN"] = TEST_DSN
os.environ.setdefault("THADAYAM_DATA", tempfile.mkdtemp(prefix="thadayam_data_"))

_state = {"ready": False}


def _drop() -> None:
    try:
        with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
    except psycopg.Error:
        pass


def ensure_db() -> None:
    """Create, initialise and seed the test database once per process."""
    if _state["ready"]:
        return
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {TEST_DB}")
    atexit.register(_drop)
    from thadayam import db

    db.DSN = TEST_DSN
    from thadayam.seed import run

    run()
    _state["ready"] = True


@pytest.fixture(scope="session")
def c_db():
    ensure_db()
    return TEST_DSN


@pytest.fixture()
def app_client(c_db):
    from fastapi.testclient import TestClient

    from thadayam.api import create_app

    with TestClient(create_app(run_startup=False)) as client:
        yield client


def login(client, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def io_h(app_client):
    return {"Authorization": "Bearer " + login(app_client, "io.kumar", "Thadayam@2026")["token"]}


@pytest.fixture()
def admin_h(app_client):
    return {"Authorization": "Bearer " + login(app_client, "admin", "Admin@2026")["token"]}


@pytest.fixture()
def dbconn(c_db):
    from thadayam.db import connect

    conn = connect()
    yield conn
    conn.commit()
    conn.close()


@pytest.fixture()
def folder(tmp_path):
    d = tmp_path / "casefolder"
    d.mkdir()
    return d


def new_case(client, headers, folder: Path, **over) -> dict:
    body = {"crime_no": "CCW/TST/2026/" + uuid.uuid4().hex[:8], "incident_date": "2026-03-14",
            "station": "Race Course", "district": "Coimbatore", "description": "Investment fraud, Rs 38,00,000",
            "folder_path": str(folder)}
    body.update(over)
    r = client.post("/api/cases", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def add_evidence(conn, case_id: int, folder: Path, rel: str, content: bytes) -> dict:
    """Write a file into the case folder and register it (as a scan would)."""
    p = folder / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    row = conn.execute(
        "INSERT INTO evidence_files (case_id, rel_path, size_bytes, sha256, file_kind, record_type, status) "
        "VALUES (%s,%s,%s,%s,'CSV','CDR','PARSED') RETURNING id", (case_id, rel, len(content), sha)).fetchone()
    conn.commit()
    return {"id": row["id"], "rel_path": rel, "sha256": sha, "size": len(content)}


@pytest.fixture()
def case(app_client, io_h, folder, dbconn):
    """A case with two evidence files."""
    c = new_case(app_client, io_h, folder)
    c["evidence"] = [add_evidence(dbconn, c["id"], folder, "airtel_cdr.csv", b"a,b\n1,2\n"),
                     add_evidence(dbconn, c["id"], folder, "sbi_stmt.csv", b"x,y\n3,4\n")]
    c["folder"] = folder
    return c


def audit_rows(conn, action: str, case_id: int | None = None, username: str | None = None) -> list[dict]:
    conn.commit()
    q, p = "SELECT * FROM audit_log WHERE action=%s", [action]
    if case_id is not None:
        q += " AND case_id=%s"
        p.append(case_id)
    if username is not None:
        q += " AND username=%s"
        p.append(username)
    return conn.execute(q + " ORDER BY id", p).fetchall()
