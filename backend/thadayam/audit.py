"""FR-13: append-only, hash-chained audit log.

Each row stores prev_hash and row_hash = sha256(prev_hash | canonical JSON of the row's fields).
The table has a trigger that blocks UPDATE/DELETE/TRUNCATE for every role, and
verify_chain() recomputes every hash, so a change made by bypassing the trigger
(e.g. a superuser disabling it) is still detected.
"""
from __future__ import annotations

import hashlib
import json
import socket
from datetime import datetime

GENESIS = "0" * 64


def _canonical(fields: dict) -> str:
    def default(o):
        if isinstance(o, datetime):
            return o.isoformat()
        return str(o)

    return json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=default)


def compute_hash(prev_hash: str, fields: dict) -> str:
    return hashlib.sha256((prev_hash + "|" + _canonical(fields)).encode("utf-8")).hexdigest()


def log(conn, action: str, *, user: dict | None = None, case_id: int | None = None,
        detail: dict | None = None, computer_name: str | None = None) -> int:
    """Append one audit entry. `user` is a dict with id and username (or None for system)."""
    detail = detail or {}
    computer_name = computer_name or socket.gethostname()
    # Serialise writers so the chain never forks.
    conn.execute("SELECT pg_advisory_xact_lock(814207)")
    last = conn.execute("SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["row_hash"] if last else GENESIS
    ts = conn.execute("SELECT clock_timestamp() AS ts").fetchone()["ts"]
    fields = {
        "ts": ts.isoformat(),
        "user_id": user.get("id") if user else None,
        "username": user.get("username") if user else None,
        "computer_name": computer_name,
        "action": action,
        "case_id": case_id,
        "detail": detail,
    }
    row_hash = compute_hash(prev_hash, fields)
    row = conn.execute(
        """INSERT INTO audit_log (ts, user_id, username, computer_name, action, case_id, detail, prev_hash, row_hash)
           VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s) RETURNING id""",
        (ts, fields["user_id"], fields["username"], computer_name, action, case_id,
         json.dumps(detail, ensure_ascii=False, default=str), prev_hash, row_hash),
    ).fetchone()
    return row["id"]


def verify_chain(conn) -> dict:
    """Recompute every hash. Returns {"ok", "checked", "first_bad_id", "reason"}."""
    prev = GENESIS
    checked = 0
    for r in conn.execute("SELECT * FROM audit_log ORDER BY id"):
        fields = {
            "ts": r["ts"].isoformat(),
            "user_id": r["user_id"],
            "username": r["username"],
            "computer_name": r["computer_name"],
            "action": r["action"],
            "case_id": r["case_id"],
            "detail": r["detail"],
        }
        if r["prev_hash"] != prev:
            return {"ok": False, "checked": checked, "first_bad_id": r["id"], "reason": "prev_hash mismatch"}
        if compute_hash(prev, fields) != r["row_hash"]:
            return {"ok": False, "checked": checked, "first_bad_id": r["id"], "reason": "row_hash mismatch"}
        prev = r["row_hash"]
        checked += 1
    return {"ok": True, "checked": checked, "first_bad_id": None, "reason": None}
