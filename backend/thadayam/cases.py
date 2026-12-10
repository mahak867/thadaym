"""Case management (FR-2). Cases are linked to exactly one IO-chosen, existing folder."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from . import audit


class CaseError(Exception):
    """Validation problem with a case request. `status` is the suggested HTTP code."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def validate_folder(folder_path: str) -> Path:
    """Return the resolved folder; it must already exist and be a directory (never created here)."""
    if not folder_path or not str(folder_path).strip():
        raise CaseError("folder_path is required")
    p = Path(str(folder_path).strip()).expanduser()
    if not p.is_absolute():
        raise CaseError("folder_path must be an absolute path")
    if not p.exists():
        raise CaseError(f"folder does not exist: {p}")
    if not p.is_dir():
        raise CaseError(f"folder_path is not a directory: {p}")
    return p.resolve()


def _parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as e:
        raise CaseError("incident_date must be YYYY-MM-DD") from e


def create_case(conn, user: dict, data: dict) -> dict:
    """Create a case. Audits CASE_CREATE and FOLDER_ASSIGN."""
    crime_no = (data.get("crime_no") or "").strip()
    if not crime_no:
        raise CaseError("crime_no is required")
    folder = validate_folder(data.get("folder_path") or "")
    incident = _parse_date(data.get("incident_date"))
    if conn.execute("SELECT 1 FROM cases WHERE crime_no=%s", (crime_no,)).fetchone():
        raise CaseError(f"a case with crime_no {crime_no} already exists", 409)
    row = conn.execute(
        """INSERT INTO cases (crime_no, incident_date, station, district, description, folder_path, created_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (crime_no, incident, data.get("station"), data.get("district"), data.get("description"),
         str(folder), user["id"]),
    ).fetchone()
    audit.log(conn, "CASE_CREATE", user=user, case_id=row["id"], detail={"crime_no": crime_no})
    audit.log(conn, "FOLDER_ASSIGN", user=user, case_id=row["id"], detail={"folder_path": str(folder)})
    return row


def list_cases(conn) -> list[dict]:
    """All cases with file_count and last_activity (latest audit entry for the case)."""
    return conn.execute(
        """SELECT c.id, c.crime_no, c.incident_date, c.station, c.district, c.status, c.updated_at,
                  (SELECT count(*) FROM evidence_files f WHERE f.case_id=c.id)::int AS file_count,
                  COALESCE((SELECT max(a.ts) FROM audit_log a WHERE a.case_id=c.id), c.created_at) AS last_activity
           FROM cases c ORDER BY last_activity DESC"""
    ).fetchall()


def get_case_row(conn, case_id: int) -> dict | None:
    """Plain case row or None (no audit)."""
    return conn.execute("SELECT * FROM cases WHERE id=%s", (case_id,)).fetchone()


def open_case(conn, user: dict, case_id: int) -> dict | None:
    """Case plus its evidence files; audits CASE_OPEN. None if it does not exist."""
    case = get_case_row(conn, case_id)
    if case is None:
        return None
    case["files"] = conn.execute(
        """SELECT id, rel_path, size_bytes, sha256, file_kind, record_type, layout, status, status_reason,
                  rows_read, rows_ok, rows_rejected, first_read_at, parsed_at
           FROM evidence_files WHERE case_id=%s ORDER BY rel_path""", (case_id,)
    ).fetchall()
    audit.log(conn, "CASE_OPEN", user=user, case_id=case_id, detail={"crime_no": case["crime_no"]})
    return case
