"""Idempotent seed: demo users, default settings and the built-in templates.

Run with `python -m thadayam.seed`. Safe to run any number of times.
"""
from __future__ import annotations

import json

from .auth import hash_password
from .db import get_conn, init_db
from .docs import builtin

DEMO_USERS = [
    ("io.kumar", "Thadayam@2026", "IO", "Insp. R. Kumar"),
    ("admin", "Admin@2026", "ADMIN", "System Administrator"),
]
DEFAULT_SETTINGS = {
    "inactivity_minutes": "30",
    "txn_call_window_minutes": "30",
    "rapid_out_minutes": "60",
}


def ensure_builtin_templates(conn) -> list[int]:
    """Create the template files if missing and register them in `templates` (no duplicates)."""
    ids = []
    for t in builtin.build_all():
        row = conn.execute("SELECT id FROM templates WHERE name=%s AND created_by IS NULL", (t["name"],)).fetchone()
        if row:
            conn.execute("UPDATE templates SET file_path=%s, doc_kind=%s, lang=%s, fields=%s::jsonb WHERE id=%s",
                         (t["file_path"], t["doc_kind"], t["lang"], json.dumps(t["fields"], ensure_ascii=False),
                          row["id"]))
            ids.append(row["id"])
        else:
            r = conn.execute(
                "INSERT INTO templates (name, doc_kind, lang, file_path, fields) VALUES (%s,%s,%s,%s,%s::jsonb) "
                "RETURNING id",
                (t["name"], t["doc_kind"], t["lang"], t["file_path"], json.dumps(t["fields"], ensure_ascii=False)),
            ).fetchone()
            ids.append(r["id"])
    return ids


def seed(conn) -> None:
    """Seed users (only if absent), settings (never overwritten) and built-in templates."""
    for username, password, role, full_name in DEMO_USERS:
        if not conn.execute("SELECT 1 FROM users WHERE username=%s", (username,)).fetchone():
            conn.execute("INSERT INTO users (username, password_hash, role, full_name) VALUES (%s,%s,%s,%s)",
                         (username, hash_password(password), role, full_name))
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT INTO settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO NOTHING", (k, v))
    ensure_builtin_templates(conn)


def run() -> None:
    """Initialise the schema and seed."""
    with get_conn() as conn:
        init_db(conn)
        seed(conn)


if __name__ == "__main__":
    run()
    print("Seeded: users io.kumar / admin, settings, built-in templates.")
