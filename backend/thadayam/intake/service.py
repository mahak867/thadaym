"""Scan / set_record_type / parse implementations (FR-3, FR-4, FR-5).

Originals are opened read-only. ``parse`` commits after every file so a crashed batch
can be resumed, and one failing file never stops the others.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from .. import audit, identifiers
from ..parsers import TABLES, ParseContext, get_layout, parse_file
from ..parsers.layout import LayoutError
from .detect import detect_kind, guess_record

log = logging.getLogger(__name__)

OUTPUT_DIR = "_thadayam_output"
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
RECORD_TYPES = ("CDR", "IPDR", "CAF", "BANK", "OTHER")
SAMPLE_LIMIT = 10
_FILE_COLS = ("id, case_id, rel_path, size_bytes, sha256, file_kind, record_type, layout, status, "
              "status_reason, rows_read, rows_ok, rows_rejected, first_read_at, parsed_at")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """Streamed SHA-256 of the raw bytes."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _case(conn, case_id: int) -> dict:
    row = conn.execute("SELECT id, crime_no, folder_path FROM cases WHERE id=%s", (case_id,)).fetchone()
    if row is None:
        raise ValueError(f"case {case_id} not found")
    return row


def _file(conn, case_id: int, file_id: int) -> dict:
    row = conn.execute(f"SELECT {_FILE_COLS} FROM evidence_files WHERE id=%s AND case_id=%s",
                       (file_id, case_id)).fetchone()
    if row is None:
        raise ValueError(f"file {file_id} not found in case {case_id}")
    return row


def _walk(folder: Path):
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != OUTPUT_DIR)
        for name in sorted(files):
            if name in SKIP_NAMES or name.startswith("~$"):
                continue
            yield Path(root) / name


def scan(conn, case_id: int, user: dict | None = None) -> list[dict]:
    """Walk the case folder, hash and classify every file, upsert ``evidence_files``.

    New files are hashed (SHA-256 of raw bytes), typed and given a status
    (READY / NEEDS_OCR / UNSUPPORTED). Files already known with the same hash keep their
    record type, layout and status (officer corrections survive a rescan); a file whose
    bytes changed is reset and flagged in ``status_reason``. ``_thadayam_output/`` is
    skipped. Returns the full inventory ordered by path and audits ``SCAN``.
    """
    case = _case(conn, case_id)
    folder = Path(case["folder_path"])
    if not folder.is_dir():
        raise ValueError(f"case folder not found: {folder}")
    existing = {r["rel_path"]: r for r in conn.execute(
        f"SELECT {_FILE_COLS} FROM evidence_files WHERE case_id=%s", (case_id,))}
    new_files, changed, seen = [], [], []
    for path in _walk(folder):
        rel = path.relative_to(folder).as_posix()
        try:
            size = path.stat().st_size
            digest = sha256_file(path)
        except OSError as exc:
            log.warning("cannot read %s: %s", rel, exc)
            continue
        old = existing.get(rel)
        if old is not None and old["sha256"] == digest:
            if old["status"] == "READY" and old["layout"] is None and old["record_type"] != "OTHER":
                rtype, layout, note = guess_record(path, old["file_kind"], old["record_type"])
                conn.execute("UPDATE evidence_files SET layout=%s, status_reason=%s WHERE id=%s",
                             (layout, note, old["id"]))
            elif old["status"] == "READY" and old["record_type"] == "OTHER":
                rtype, layout, note = guess_record(path, old["file_kind"])
                if rtype != "OTHER":
                    conn.execute("UPDATE evidence_files SET record_type=%s, layout=%s, status_reason=%s "
                                 "WHERE id=%s", (rtype, layout, note, old["id"]))
            conn.execute("UPDATE evidence_files SET size_bytes=%s WHERE id=%s", (size, old["id"]))
            seen.append(rel)
            continue
        kind, status, reason = detect_kind(path)
        rtype, layout, note = "OTHER", None, None
        if status != "UNSUPPORTED":
            rtype, layout, note = guess_record(path, kind)
        reason = "; ".join(x for x in (reason, note) if x) or None
        if old is None:
            conn.execute(
                """INSERT INTO evidence_files (case_id, rel_path, size_bytes, sha256, file_kind,
                       record_type, layout, status, status_reason)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (case_id, rel, size, digest, kind, rtype, layout, status, reason))
            new_files.append(rel)
        else:
            reason = f"file content changed since first scan (previous sha256 {old['sha256']})" + (
                f"; {reason}" if reason else "")
            conn.execute(
                """UPDATE evidence_files SET size_bytes=%s, sha256=%s, file_kind=%s, record_type=%s,
                       layout=%s, status=%s, status_reason=%s, rows_read=NULL, rows_ok=NULL,
                       rows_rejected=NULL, parsed_at=NULL WHERE id=%s""",
                (size, digest, kind, rtype, layout, status, reason, old["id"]))
            changed.append(rel)
        seen.append(rel)
    files = conn.execute(f"SELECT {_FILE_COLS} FROM evidence_files WHERE case_id=%s ORDER BY rel_path",
                         (case_id,)).fetchall()
    audit.log(conn, "SCAN", user=user, case_id=case_id, detail={
        "folder": str(folder), "file_count": len(files), "new": new_files, "changed": changed,
        "files": [{"rel_path": f["rel_path"], "sha256": f["sha256"], "size_bytes": f["size_bytes"],
                   "file_kind": f["file_kind"], "record_type": f["record_type"], "status": f["status"]}
                  for f in files],
    })
    conn.commit()
    return files


def set_record_type(conn, case_id: int, file_id: int, record_type: str, user: dict | None = None) -> dict:
    """Officer correction of a file's record type; re-matches a layout for that type.

    A previously parsed file goes back to READY (re-parse replaces its rows).
    """
    record_type = record_type.upper()
    if record_type not in RECORD_TYPES:
        raise ValueError(f"record_type must be one of {RECORD_TYPES}")
    f = _file(conn, case_id, file_id)
    case = _case(conn, case_id)
    layout, note = None, None
    if record_type != "OTHER" and f["status"] not in ("UNSUPPORTED", "NEEDS_OCR"):
        _t, layout, note = guess_record(Path(case["folder_path"]) / f["rel_path"], f["file_kind"], record_type)
    status = f["status"]
    if status in ("PARSED", "FAILED"):
        status = "READY"
    conn.execute("UPDATE evidence_files SET record_type=%s, layout=%s, status=%s, status_reason=%s WHERE id=%s",
                 (record_type, layout, status, note, file_id))
    audit.log(conn, "RECORD_TYPE_SET", user=user, case_id=case_id, detail={
        "file": {"file_id": file_id, "rel_path": f["rel_path"], "sha256": f["sha256"]},
        "from": f["record_type"], "to": record_type, "layout": layout})
    conn.commit()
    return _file(conn, case_id, file_id)


def _summary(f: dict, ctx: ParseContext, ok: int, rej: int, sample: list[dict]) -> dict:
    return {"file_id": f["id"], "rel_path": f["rel_path"], "record_type": f["record_type"],
            "layout": f["layout"], "rows_read": ctx.rows_read, "rows_ok": ok, "rows_rejected": rej,
            "rejected_sample": sample, "warnings": list(ctx.warnings)}


def _parse_one(conn, case_id: int, f: dict, path: Path) -> dict:
    """Parse one file inside the caller's savepoint; returns its ImportSummary."""
    ctx = ParseContext()
    if f["status"] in ("UNSUPPORTED", "NEEDS_OCR"):
        ctx.warn(f"skipped: {f['status']}" + (f" ({f['status_reason']})" if f["status_reason"] else ""))
        return _summary(f, ctx, 0, 0, [])
    if f["record_type"] == "OTHER":
        ctx.warn("skipped: record type OTHER has no parser; set the record type to parse it")
        return _summary(f, ctx, 0, 0, [])
    digest = sha256_file(path)
    if digest != f["sha256"]:
        raise ValueError("file content differs from the hash recorded at first read; rescan the folder")
    layout_id = f["layout"]
    if layout_id is None:
        _t, layout_id, note = guess_record(path, f["file_kind"], f["record_type"])
        if layout_id is None:
            raise LayoutError(note or "no layout map matches this file")
        conn.execute("UPDATE evidence_files SET layout=%s WHERE id=%s", (layout_id, f["id"]))
        f = dict(f, layout=layout_id)
    layout = get_layout(layout_id)
    if layout.record_type != f["record_type"]:
        raise LayoutError(f"layout {layout_id} is for {layout.record_type}, file is typed {f['record_type']}")
    table, cols = TABLES[layout.record_type]
    for t in ("cdr", "ipdr", "caf", "bank_txn", "rejected_rows", "identifiers"):
        conn.execute(f"DELETE FROM {t} WHERE file_id=%s", (f["id"],))
    ok = rej = 0
    sample: list[dict] = []
    rejects: list[tuple] = []
    copy_sql = f"COPY {table} (case_id, file_id, {', '.join(cols)}) FROM STDIN"
    with conn.cursor() as cur:
        with cur.copy(copy_sql) as cp:
            for pr in parse_file(path, f["file_kind"], layout, ctx):
                if pr.ok:
                    d = pr.data
                    cp.write_row((case_id, f["id"], *[d.get(c) for c in cols]))
                    ok += 1
                else:
                    rej += 1
                    rejects.append((f["id"], pr.sheet, pr.row_no, pr.page_no, pr.raw, pr.reason))
                    if len(sample) < SAMPLE_LIMIT:
                        sample.append({"row_no": pr.row_no, "page_no": pr.page_no, "reason": pr.reason})
    if rejects:
        with conn.cursor() as cur:
            with cur.copy("COPY rejected_rows (file_id, sheet, row_no, page_no, raw, reason) FROM STDIN") as cp:
                for r in rejects:
                    cp.write_row(r)
    conn.execute("""UPDATE evidence_files SET status='PARSED', status_reason=NULL, rows_read=%s, rows_ok=%s,
                    rows_rejected=%s, parsed_at=now() WHERE id=%s""", (ctx.rows_read, ok, rej, f["id"]))
    return _summary(f, ctx, ok, rej, sample)


def parse(conn, case_id: int, file_ids: list[int], user: dict | None = None) -> list[dict]:
    """Parse the selected files into cdr / ipdr / caf / bank_txn (COPY bulk insert).

    Per file: the SHA-256 is re-verified, the file's old rows are replaced, rejected rows
    are stored with reasons, ``evidence_files`` counts/status are updated and the work is
    committed (so batches are resumable). A failing file is marked FAILED with the
    error in ``status_reason`` and the batch carries on. Finally audits ``PARSE`` and
    rebuilds the case identifiers.
    """
    case = _case(conn, case_id)
    folder = Path(case["folder_path"])
    summaries: list[dict] = []
    audit_files: list[dict] = []
    for fid in file_ids:
        f = _file(conn, case_id, fid)
        path = folder / f["rel_path"]
        try:
            with conn.transaction():
                s = _parse_one(conn, case_id, f, path)
        except Exception as exc:  # one bad file must never halt the batch
            log.warning("parse failed for file %s: %s", fid, exc)
            reason = f"{type(exc).__name__}: {str(exc)[:400]}"
            conn.execute("""UPDATE evidence_files SET status='FAILED', status_reason=%s, rows_read=NULL,
                            rows_ok=NULL, rows_rejected=NULL WHERE id=%s""", (reason, fid))
            s = {"file_id": fid, "rel_path": f["rel_path"], "record_type": f["record_type"],
                 "layout": f["layout"], "rows_read": 0, "rows_ok": 0, "rows_rejected": 0,
                 "rejected_sample": [], "warnings": [f"parse failed: {reason}"]}
        s["status"] = _file(conn, case_id, fid)["status"]
        summaries.append(s)
        audit_files.append({"file_id": fid, "rel_path": f["rel_path"], "sha256": f["sha256"],
                            "layout": s["layout"], "status": s["status"], "rows_read": s["rows_read"],
                            "rows_ok": s["rows_ok"], "rows_rejected": s["rows_rejected"]})
        conn.commit()
    identifiers.rebuild(conn, case_id)
    audit.log(conn, "PARSE", user=user, case_id=case_id, detail={"files": audit_files})
    conn.commit()
    return summaries
