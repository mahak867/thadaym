"""HTTP API (see CONTRACTS.md). Role checks are FastAPI dependencies from `thadayam.auth`.

Routes backed by modules owned by other parts of the system import them lazily and answer
HTTP 503 {"detail": "module not available"} when the import fails.
"""
from __future__ import annotations

import csv
import importlib
import io
import json
import os
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audit, auth, cases, export
from .db import get_conn, init_db
from .docs import DocError, MissingFields, discover_fields, generate
from .docs.generator import OUTPUT_DIRNAME

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_PATH = Path(os.environ.get("THADAYAM_EVAL", REPO_ROOT / "eval" / "results" / "latest.json"))
DIST_DIR = Path(os.environ.get("THADAYAM_DIST", REPO_ROOT / "frontend" / "dist"))
PROVISIONS_PATH = Path(__file__).with_name("legal") / "provisions.json"
RECORD_TYPES = {"CDR", "IPDR", "CAF", "BANK", "OTHER"}
MAX_TEMPLATE_BYTES = 5 * 1024 * 1024

# Whitelist: table -> fixed SQL (never built from the request).
ROW_SQL = {
    t: (f"SELECT t.*, f.rel_path AS _file, f.sha256 AS _file_sha256 FROM {t} t "
        f"JOIN evidence_files f ON f.id=t.file_id WHERE t.id=%s AND t.case_id=%s")
    for t in ("cdr", "ipdr", "caf", "bank_txn")
}
# an imported file (cited by the file_inventory tool)
ROW_SQL["evidence_files"] = ("SELECT t.*, t.rel_path AS _file, t.sha256 AS _file_sha256 FROM evidence_files t "
                             "WHERE t.id=%s AND t.case_id=%s")
# the case record itself (cited by the case_info tool); it has no source file
ROW_SQL["cases"] = ("SELECT t.*, 'case record ' || t.crime_no AS _file, NULL AS _file_sha256 FROM cases t "
                    "WHERE t.id=%s AND t.id=%s")


def data_dir() -> Path:
    """Directory for uploaded templates (THADAYAM_DATA or ~/.thadayam)."""
    d = Path(os.environ.get("THADAYAM_DATA", Path.home() / ".thadayam"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _lazy(module: str, name: str):
    """Import `module.name` or raise HTTP 503 so the app runs before other modules are integrated."""
    try:
        return getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        raise HTTPException(503, "module not available") from None


def _case_or_404(conn, case_id: int) -> dict:
    case = cases.get_case_row(conn, case_id)
    if case is None:
        raise HTTPException(404, "case not found")
    return case


# ----------------------------------------------------------------------------- request models
class LoginBody(BaseModel):
    username: str
    password: str


class UnlockBody(BaseModel):
    password: str


class CaseBody(BaseModel):
    crime_no: str
    incident_date: str | None = None
    station: str | None = None
    district: str | None = None
    description: str | None = None
    folder_path: str


class RecordTypeBody(BaseModel):
    record_type: str


class ParseBody(BaseModel):
    file_ids: list[int] = Field(min_length=1)


class ChatBody(BaseModel):
    question: str = Field(min_length=1)


class DocBody(BaseModel):
    template_id: int
    title: str
    fields: dict[str, Any] = Field(default_factory=dict)


class UserBody(BaseModel):
    username: str
    password: str
    role: str
    full_name: str | None = None


# ----------------------------------------------------------------------------- routers
public = APIRouter(prefix="/api")
io_router = APIRouter(prefix="/api")
admin = APIRouter(prefix="/api/admin")


@public.post("/auth/login")
def login(body: LoginBody):
    failed = False
    result = None
    with get_conn() as conn:
        try:
            result = auth.login(conn, body.username, body.password)
        except auth.AuthError:
            failed = True  # commit the LOGIN_FAILED audit entry before answering
    if failed:
        raise HTTPException(401, "invalid username or password")
    return result


@public.post("/auth/logout")
def logout(user: dict = Depends(auth.current_user)):
    with get_conn() as conn:
        auth.logout(conn, user)
    return {"ok": True}


@public.post("/auth/ping")
def ping(user: dict = Depends(auth.current_user)):
    return {"ok": True}


@public.post("/auth/unlock")
def unlock(body: UnlockBody, user: dict = Depends(auth.locked_ok_user)):
    failed = False
    out = None
    with get_conn() as conn:
        try:
            out = auth.unlock(conn, user["token"], body.password)
        except auth.AuthError:
            failed = True
    if failed:
        raise HTTPException(401, "invalid password")
    return {"ok": True, "user": out}


@public.get("/me")
def me(user: dict = Depends(auth.current_user)):
    return {"id": user["id"], "username": user["username"], "role": user["role"], "full_name": user["full_name"]}


@public.get("/system/model")
def system_model(user: dict = Depends(auth.current_user)):
    LLMClient = _lazy("thadayam.agent.llm", "LLMClient")
    return LLMClient().model_info()


@public.get("/system/eval")
def system_eval(user: dict = Depends(auth.current_user)):
    if not EVAL_PATH.is_file():
        raise HTTPException(404, "no evaluation results yet")
    return json.loads(EVAL_PATH.read_text(encoding="utf-8"))


@public.get("/system/health")
def health():
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok", "db": True}
    except psycopg.Error:
        return JSONResponse(status_code=503, content={"status": "degraded", "db": False})


# ----- cases
@io_router.get("/cases")
def list_cases(user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        return cases.list_cases(conn)


@io_router.post("/cases", status_code=201)
def create_case(body: CaseBody, user: dict = Depends(auth.require_io)):
    try:
        with get_conn() as conn:
            return cases.create_case(conn, user, body.model_dump())
    except cases.CaseError as e:
        raise HTTPException(e.status, str(e)) from None


@io_router.get("/cases/{case_id}")
def get_case(case_id: int, user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        case = cases.open_case(conn, user, case_id)
    if case is None:
        raise HTTPException(404, "case not found")
    return case


@io_router.post("/cases/{case_id}/scan")
def scan(case_id: int, user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.intake", "scan")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        return fn(conn, case_id, user)


@io_router.patch("/cases/{case_id}/files/{file_id}")
def set_record_type(case_id: int, file_id: int, body: RecordTypeBody, user: dict = Depends(auth.require_io)):
    if body.record_type not in RECORD_TYPES:
        raise HTTPException(422, f"record_type must be one of {sorted(RECORD_TYPES)}")
    fn = _lazy("thadayam.intake", "set_record_type")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        if not conn.execute("SELECT 1 FROM evidence_files WHERE id=%s AND case_id=%s", (file_id, case_id)).fetchone():
            raise HTTPException(404, "file not found in this case")
        return fn(conn, case_id, file_id, body.record_type, user)


@io_router.post("/cases/{case_id}/parse")
def parse(case_id: int, body: ParseBody, user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.intake", "parse")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        ok = conn.execute("SELECT count(*) AS n FROM evidence_files WHERE case_id=%s AND id = ANY(%s)",
                          (case_id, body.file_ids)).fetchone()["n"]
        if ok != len(set(body.file_ids)):
            raise HTTPException(404, "one or more files do not belong to this case")
        return fn(conn, case_id, body.file_ids, user)


@io_router.get("/cases/{case_id}/files/{file_id}/rejected")
def rejected_rows(case_id: int, file_id: int, user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        if not conn.execute("SELECT 1 FROM evidence_files WHERE id=%s AND case_id=%s", (file_id, case_id)).fetchone():
            raise HTTPException(404, "file not found in this case")
        return conn.execute(
            "SELECT id, sheet, row_no, page_no, raw, reason FROM rejected_rows WHERE file_id=%s ORDER BY id",
            (file_id,)).fetchall()


@io_router.get("/cases/{case_id}/rows/{table}/{row_id}")
def get_row(case_id: int, table: str, row_id: int, user: dict = Depends(auth.require_io)):
    sql = ROW_SQL.get(table)
    if sql is None:
        raise HTTPException(404, "unknown table")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        row = conn.execute(sql, (row_id, case_id)).fetchone()
    if row is None:
        raise HTTPException(404, "row not found in this case")
    file, sha = row.pop("_file"), row.pop("_file_sha256")
    citation = {"table": table, "row_id": row_id, "file": file, "sheet": row.get("sheet"),
                "row_no": row.get("row_no"), "page_no": row.get("page_no"), "file_sha256": sha}
    return {"row": row, "citation": citation}


# ----- chat and analysis
@io_router.get("/cases/{case_id}/chat")
def chat_history(case_id: int, user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        return conn.execute(
            """SELECT id, role, lang, content, citations, verification, model_name, model_version, model_sha256,
                      created_at FROM chat_messages WHERE case_id=%s ORDER BY id""", (case_id,)).fetchall()


@io_router.post("/cases/{case_id}/chat")
def chat(case_id: int, body: ChatBody, user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.agent", "answer")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        return fn(conn, case_id, user, body.question)


@io_router.post("/cases/{case_id}/legal")
def legal(case_id: int, body: ChatBody, user: dict = Depends(auth.require_io)):
    """Advisory legal provisions on request (FR-10). Extra route, not in the base contract."""
    fn = _lazy("thadayam.agent", "legal")
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        return fn(conn, case_id, body.question)


@io_router.get("/legal/provisions")
def legal_provisions(user: dict = Depends(auth.require_io)):
    """The curated, advisory provisions reference."""
    return json.loads(PROVISIONS_PATH.read_text(encoding="utf-8"))


def _analysis(case_id: int, user: dict, name: str, call):
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        out = call(conn)
        audit.log(conn, "ANALYSIS", user=user, case_id=case_id, detail={"tool": name})
        return out


@io_router.get("/cases/{case_id}/links")
def links(case_id: int, user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.analysis", "links")
    return _analysis(case_id, user, "links", lambda c: fn(c, case_id))


@io_router.get("/cases/{case_id}/money-trail")
def money_trail(case_id: int, account: str | None = None, start_ts: str | None = None,
                user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.analysis", "money_trail")
    if start_ts:
        try:
            datetime.fromisoformat(start_ts)
        except ValueError:
            raise HTTPException(422, "start_ts must be an ISO timestamp") from None
    return _analysis(case_id, user, "money_trail", lambda c: fn(c, case_id, account=account or None,
                                                              start_ts=start_ts or None))


@io_router.get("/cases/{case_id}/towers")
def towers(case_id: int, number: str = Query(min_length=1), user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.analysis", "tower_path")
    return _analysis(case_id, user, "tower_path", lambda c: fn(c, case_id, number))


@io_router.get("/cases/{case_id}/suggestions")
def suggestions(case_id: int, user: dict = Depends(auth.require_io)):
    fn = _lazy("thadayam.agent", "suggestions")
    return _analysis(case_id, user, "suggestions", lambda c: fn(c, case_id))


# ----- templates and documents
def _template_json(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "doc_kind": r["doc_kind"], "lang": r["lang"],
            "fields": r["fields"], "created_at": r["created_at"]}


@io_router.get("/templates")
def list_templates(user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        return [_template_json(r) for r in conn.execute("SELECT * FROM templates ORDER BY id").fetchall()]


@io_router.post("/templates", status_code=201)
def upload_template(file: UploadFile = File(...), name: str = Form(...), doc_kind: str = Form(...),
                    lang: str = Form("en"), user: dict = Depends(auth.require_io)):
    if doc_kind not in ("REPORT", "LETTER", "EMAIL"):
        raise HTTPException(422, "doc_kind must be REPORT, LETTER or EMAIL")
    suffix = ".txt" if doc_kind == "EMAIL" else ".docx"
    if not (file.filename or "").lower().endswith(suffix):
        raise HTTPException(422, f"{doc_kind} templates must be {suffix} files")
    data = file.file.read(MAX_TEMPLATE_BYTES + 1)
    if len(data) > MAX_TEMPLATE_BYTES:
        raise HTTPException(413, "template too large")
    dest_dir = data_dir() / "templates"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4().hex}{suffix}"
    dest.write_bytes(data)
    try:
        fields = discover_fields(dest)
    except DocError as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, str(e)) from None
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO templates (name, doc_kind, lang, file_path, fields, created_by) "
            "VALUES (%s,%s,%s,%s,%s::jsonb,%s) RETURNING *",
            (name.strip(), doc_kind, lang, str(dest), json.dumps(fields, ensure_ascii=False), user["id"])).fetchone()
        audit.log(conn, "TEMPLATE_UPLOAD", user=user, detail={"template_id": row["id"], "name": row["name"]})
    return _template_json(row)


def _doc_json(r: dict) -> dict:
    return {k: r[k] for k in ("id", "case_id", "template_id", "doc_kind", "title", "version", "out_paths", "sha256",
                              "author_id", "model_name", "model_version", "model_sha256", "created_at")}


@io_router.post("/cases/{case_id}/documents", status_code=201)
def create_document(case_id: int, body: DocBody, user: dict = Depends(auth.require_io)):
    try:
        with get_conn() as conn:
            _case_or_404(conn, case_id)
            return _doc_json(generate(conn, case_id, body.template_id, body.title, body.fields, user))
    except MissingFields as e:
        return JSONResponse(status_code=422, content={"missing_fields": e.fields})
    except DocError as e:
        raise HTTPException(500, str(e)) from None


@io_router.get("/cases/{case_id}/documents")
def list_documents(case_id: int, user: dict = Depends(auth.require_io)):
    with get_conn() as conn:
        _case_or_404(conn, case_id)
        return [_doc_json(r) for r in conn.execute(
            "SELECT * FROM generated_docs WHERE case_id=%s ORDER BY id DESC", (case_id,)).fetchall()]


_MEDIA = {"pdf": "application/pdf", "txt": "text/plain; charset=utf-8",
          "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


@io_router.get("/documents/{doc_id}/download")
def download_document(doc_id: int, fmt: str = "pdf", user: dict = Depends(auth.require_io)):
    if fmt not in _MEDIA:
        raise HTTPException(422, "fmt must be pdf, docx or txt")
    with get_conn() as conn:
        row = conn.execute("SELECT g.*, c.folder_path FROM generated_docs g JOIN cases c ON c.id=g.case_id "
                           "WHERE g.id=%s", (doc_id,)).fetchone()
        if row is None or fmt not in row["out_paths"]:
            raise HTTPException(404, "document or format not available")
        path = Path(row["out_paths"][fmt]).resolve()
        root = (Path(row["folder_path"]) / OUTPUT_DIRNAME).resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(404, "file not found")
        audit.log(conn, "DOC_DOWNLOAD", user=user, case_id=row["case_id"],
                  detail={"doc_id": doc_id, "format": fmt, "sha256": row["sha256"].get(fmt)})
    return FileResponse(path, media_type=_MEDIA[fmt], filename=path.name)


@io_router.post("/cases/{case_id}/evidence-pack")
def evidence_pack(case_id: int, user: dict = Depends(auth.require_io)):
    try:
        with get_conn() as conn:
            _case_or_404(conn, case_id)
            path, digest = export.evidence_pack(conn, case_id, user)
    except (export.ExportError, DocError) as e:
        raise HTTPException(500, str(e)) from None
    return FileResponse(path, media_type="application/zip", filename=path.name,
                        headers={"X-Evidence-Pack-SHA256": digest})


# ----- admin
@admin.get("/users")
def admin_users(user: dict = Depends(auth.require_admin)):
    with get_conn() as conn:
        return conn.execute("SELECT id, username, role, full_name, created_at FROM users ORDER BY id").fetchall()


@admin.post("/users", status_code=201)
def admin_create_user(body: UserBody, user: dict = Depends(auth.require_admin)):
    try:
        with get_conn() as conn:
            return auth.create_user(conn, body.username, body.password, body.role, body.full_name, actor=user)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "username already exists") from None


@admin.get("/audit")
def admin_audit(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
                action: str | None = None, user: dict = Depends(auth.require_admin)):
    where, params = ("WHERE action=%s", [action]) if action else ("", [])
    with get_conn() as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM audit_log {where}", params).fetchone()["n"]
        rows = conn.execute(
            f"SELECT id, ts, user_id, username, computer_name, action, case_id, detail FROM audit_log {where} "
            "ORDER BY id DESC LIMIT %s OFFSET %s", params + [limit, offset]).fetchall()
    return JSONResponse(content=_jsonable(rows), headers={"X-Total-Count": str(total)})


def _jsonable(obj):
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(obj)


@admin.get("/audit/verify")
def admin_audit_verify(user: dict = Depends(auth.require_admin)):
    with get_conn() as conn:
        return audit.verify_chain(conn)


def _csv_safe(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@admin.get("/audit/export")
def admin_audit_export(user: dict = Depends(auth.require_admin)):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        audit.log(conn, "EXPORT", user=user, detail={"kind": "audit_csv", "rows": len(rows)})
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "ts", "user_id", "username", "computer_name", "action", "case_id", "detail", "prev_hash",
                "row_hash"])
    for r in rows:
        w.writerow([r["id"], r["ts"].isoformat(), r["user_id"], _csv_safe(r["username"]),
                    _csv_safe(r["computer_name"]), r["action"], r["case_id"],
                    _csv_safe(json.dumps(r["detail"], ensure_ascii=False)), r["prev_hash"], r["row_hash"]])
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="thadayam_audit.csv"'})


@admin.post("/cases/{case_id}/anonymised-export")
def admin_anonymised_export(case_id: int, user: dict = Depends(auth.require_admin)):
    try:
        with get_conn() as conn:
            _case_or_404(conn, case_id)
            data = export.anonymised_export(conn, case_id, user)
    except export.ExportError as e:
        raise HTTPException(404, str(e)) from None
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="anonymised_case_{case_id}.zip"'})


# ----------------------------------------------------------------------------- app factory
def create_app(run_startup: bool = True) -> FastAPI:
    """Build the FastAPI app. On startup it initialises the schema and seeds defaults."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if run_startup:
            from .seed import run

            run()
        yield

    app = FastAPI(title="Thadayam", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.add_middleware(
        CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"], allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Total-Count", "X-Evidence-Pack-SHA256", "Content-Disposition"],
    )
    app.include_router(public)
    app.include_router(io_router)
    app.include_router(admin)

    @app.exception_handler(psycopg.OperationalError)
    async def db_down(request: Request, exc: psycopg.OperationalError):
        return JSONResponse(status_code=503, content={"detail": "database unavailable"})

    if DIST_DIR.is_dir():
        index = DIST_DIR / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404, "not found")
            target = (DIST_DIR / full_path).resolve()
            if full_path and DIST_DIR.resolve() in target.parents and target.is_file():
                return FileResponse(target)
            if index.is_file():
                return FileResponse(index)
            raise HTTPException(404, "frontend not built")

    return app


app = create_app()
