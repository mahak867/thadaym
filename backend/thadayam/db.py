"""Database access. One local PostgreSQL, reached only over a Unix socket or 127.0.0.1."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

DSN = os.environ.get(
    "THADAYAM_DSN", "host=/tmp port=5433 dbname=thadayam user=postgres"
)
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect() -> psycopg.Connection:
    return psycopg.connect(DSN, row_factory=dict_row, autocommit=False, options="-c timezone=UTC -c jit=off")


@contextmanager
def get_conn():
    """Yield a connection; commit on success, roll back on error."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn: psycopg.Connection | None = None) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    if conn is None:
        with get_conn() as c:
            c.execute(sql)
    else:
        conn.execute(sql)


def get_setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=%s", (key,)).fetchone()
    return row["value"] if row else default
