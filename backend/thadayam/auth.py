"""Authentication, sessions, inactivity lock and role enforcement (FR-1).

Role checks live here as FastAPI dependencies, so they are enforced on the server
for every request and never depend on what the UI chooses to show.
"""
from __future__ import annotations

import secrets
import socket
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, Header, HTTPException

from . import audit
from .db import get_conn, get_setting

_DUMMY_HASH = bcrypt.hashpw(b"thadayam-dummy", bcrypt.gensalt(rounds=4)).decode()


def _now() -> datetime:
    """Current time (UTC). Tests monkeypatch this to simulate inactivity."""
    return datetime.now(timezone.utc)


def computer_name() -> str:
    """Name of this machine, recorded in every audit entry."""
    return socket.gethostname()


class AuthError(Exception):
    """Raised for failed logins or unlocks."""


def hash_password(password: str) -> str:
    """Return a bcrypt hash of `password`."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time bcrypt check; False for malformed hashes."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


def public_user(row: dict) -> dict:
    """The user fields that may be sent to the client."""
    return {"id": row["id"], "username": row["username"], "role": row["role"],
            "full_name": row.get("full_name")}


def inactivity_minutes(conn) -> int:
    """Configured inactivity limit in minutes (settings.inactivity_minutes, default 30)."""
    try:
        return max(1, int(get_setting(conn, "inactivity_minutes", "30")))
    except ValueError:
        return 30


def login(conn, username: str, password: str) -> dict:
    """Verify credentials and create a session. Audits LOGIN / LOGIN_FAILED."""
    row = conn.execute("SELECT * FROM users WHERE username=%s", (username,)).fetchone()
    ok = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
    if not row or not ok:
        audit.log(conn, "LOGIN_FAILED", user={"id": row["id"], "username": username} if row else {"id": None, "username": username},
                  detail={"username": username}, computer_name=computer_name())
        raise AuthError("invalid username or password")
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions (token, user_id, computer_name, created_at, last_seen, locked) VALUES (%s,%s,%s,%s,%s,FALSE)",
        (token, row["id"], computer_name(), now, now),
    )
    audit.log(conn, "LOGIN", user=public_user(row), computer_name=computer_name())
    return {"token": token, "user": public_user(row), "inactivity_minutes": inactivity_minutes(conn)}


def logout(conn, user: dict) -> None:
    """End the session and audit LOGOUT."""
    conn.execute("DELETE FROM sessions WHERE token=%s", (user["token"],))
    audit.log(conn, "LOGOUT", user=user, computer_name=computer_name())


def unlock(conn, token: str, password: str) -> dict:
    """Unlock a locked session after re-entering the password."""
    row = conn.execute(
        "SELECT u.*, s.token FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=%s", (token,)
    ).fetchone()
    if not row:
        raise HTTPException(401, "invalid or expired session")
    if not verify_password(password, row["password_hash"]):
        audit.log(conn, "LOGIN_FAILED", user=public_user(row), detail={"during": "unlock"},
                  computer_name=computer_name())
        raise AuthError("invalid password")
    conn.execute("UPDATE sessions SET locked=FALSE, last_seen=%s WHERE token=%s", (_now(), token))
    audit.log(conn, "UNLOCK", user=public_user(row), computer_name=computer_name())
    return public_user(row)


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    return authorization[7:].strip()


def _load_session(token: str, allow_locked: bool) -> dict:
    """Resolve a token to a user, applying the inactivity lock."""
    locked_now = False
    user: dict | None = None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.role, u.full_name, s.token, s.last_seen, s.locked "
            "FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=%s", (token,)
        ).fetchone()
        if not row:
            raise HTTPException(401, "invalid or expired session")
        now = _now()
        user = {"id": row["id"], "username": row["username"], "role": row["role"],
                "full_name": row["full_name"], "token": row["token"]}
        if row["locked"]:
            locked_now = True
        elif now - row["last_seen"] > timedelta(minutes=inactivity_minutes(conn)):
            conn.execute("UPDATE sessions SET locked=TRUE WHERE token=%s", (token,))
            audit.log(conn, "LOCK", user=user, detail={"reason": "inactivity"}, computer_name=computer_name())
            locked_now = True
        else:
            conn.execute("UPDATE sessions SET last_seen=%s WHERE token=%s", (now, token))
    if locked_now and not allow_locked:
        raise HTTPException(423, "session locked")
    return user


def current_user(authorization: str | None = Header(default=None)) -> dict:
    """Dependency: authenticated, unlocked user (401 / 423 otherwise)."""
    return _load_session(_bearer(authorization), allow_locked=False)


def locked_ok_user(authorization: str | None = Header(default=None)) -> dict:
    """Dependency for the unlock endpoint: accepts a locked session."""
    return _load_session(_bearer(authorization), allow_locked=True)


def require_io(user: dict = Depends(current_user)) -> dict:
    """Dependency: only the IO role (ADMIN gets 403)."""
    if user["role"] != "IO":
        raise HTTPException(403, "this action is limited to Investigating Officers")
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    """Dependency: only the ADMIN role (IO gets 403)."""
    if user["role"] != "ADMIN":
        raise HTTPException(403, "this action is limited to administrators")
    return user


def create_user(conn, username: str, password: str, role: str, full_name: str | None,
                actor: dict | None = None) -> dict:
    """Create a user with a bcrypt hash. Raises ValueError on bad input."""
    if role not in ("IO", "ADMIN"):
        raise ValueError("role must be IO or ADMIN")
    if not username.strip() or len(password) < 8:
        raise ValueError("username required and password must be at least 8 characters")
    row = conn.execute(
        "INSERT INTO users (username, password_hash, role, full_name) VALUES (%s,%s,%s,%s) "
        "RETURNING id, username, role, full_name, created_at",
        (username.strip(), hash_password(password), role, full_name),
    ).fetchone()
    audit.log(conn, "USER_CREATE", user=actor, detail={"username": row["username"], "role": role})
    return row
