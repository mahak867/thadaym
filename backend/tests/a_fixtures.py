"""Fixtures for module A tests (intake, parsers, synthdata).

Import the fixtures you need into a test module::

    from a_fixtures import a_conn, a_synth, a_loaded   # noqa: F401

The module uses its own database ``thadayam_test_a`` (created fresh, dropped at the
end of the session) and its own psycopg connections, so it does not depend on the
import-time value of ``THADAYAM_DSN`` in ``thadayam.db``.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.rows import dict_row

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

ADMIN_DSN = os.environ.get("THADAYAM_ADMIN_DSN", "host=/tmp port=5433 dbname=postgres user=postgres")
TEST_DB = "thadayam_test_a"
TEST_DSN = ADMIN_DSN.replace("dbname=postgres", f"dbname={TEST_DB}")
USER = {"id": None, "username": "tester"}


def load_generator():
    """Import synthdata/generate.py (not a package) by path."""
    path = REPO / "synthdata" / "generate.py"
    spec = importlib.util.spec_from_file_location("synth_generate", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["synth_generate"] = mod
    spec.loader.exec_module(mod)
    return mod


def fingerprint(root: Path) -> dict[str, tuple[str, int, int]]:
    """rel path -> (sha256, mtime_ns, size) for every file under ``root``."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(root).as_posix()] = (hashlib.sha256(p.read_bytes()).hexdigest(), st.st_mtime_ns,
                                                   st.st_size)
    return out


def make_db() -> None:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {TEST_DB}")
    from thadayam import db

    with psycopg.connect(TEST_DSN, row_factory=dict_row) as c:
        db.init_db(c)
        c.commit()


def drop_db() -> None:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture(scope="session")
def a_conn():
    """Connection to a freshly created ``thadayam_test_a`` database."""
    make_db()
    conn = psycopg.connect(TEST_DSN, row_factory=dict_row, autocommit=False)
    yield conn
    conn.close()
    drop_db()


@pytest.fixture(scope="session")
def a_synth(tmp_path_factory):
    """Generated synthetic data (seed 7): root dir, ground truth, generator module."""
    gen = load_generator()
    root = tmp_path_factory.mktemp("synth_a")
    gt = gen.generate(root, seed=7, big=False)
    return SimpleNamespace(root=root, gt=gt, a=gt["cases"]["A"], b=gt["cases"]["B"], gen=gen)


def new_case(conn, crime_no: str, folder: Path) -> int:
    row = conn.execute("INSERT INTO cases (crime_no, folder_path) VALUES (%s,%s) RETURNING id",
                       (crime_no, str(folder))).fetchone()
    conn.commit()
    return row["id"]


@pytest.fixture(scope="session")
def a_loaded(a_conn, a_synth):
    """Cases A and B scanned and fully parsed. Holds inventories, summaries and pre-parse fingerprints."""
    from thadayam import intake

    out = SimpleNamespace(conn=a_conn, synth=a_synth, gt=a_synth.a)
    for key, crime, folder in (("a", a_synth.a["crime_no"], a_synth.root / "case_A"),
                               ("b", a_synth.b["crime_no"], a_synth.root / "case_B")):
        case_id = new_case(a_conn, crime, folder)
        before = fingerprint(folder)
        files = intake.scan(a_conn, case_id, USER)
        ready = [f["id"] for f in files if f["status"] == "READY"]
        summaries = intake.parse(a_conn, case_id, ready, USER)
        setattr(out, key, SimpleNamespace(case_id=case_id, folder=folder, before=before, files=files,
                                          summaries=summaries, by_path={s["rel_path"]: s for s in summaries}))
    return out
