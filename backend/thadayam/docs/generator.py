"""Template-driven document generation: DOCX + PDF for REPORT/LETTER, TXT for EMAIL.

Outputs go to `<case folder>/_thadayam_output/<slug(title)>/v<N>/` and are never overwritten:
regenerating a document creates the next version. Each output is SHA-256 hashed, stored in
`generated_docs` and logged as DOC_GENERATE.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

import jinja2
from docx import Document
from docx.shared import Pt
from docxtpl import DocxTemplate, Listing
from jinja2 import meta

from .. import audit

DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."
OUTPUT_DIRNAME = "_thadayam_output"
SOFFICE = shutil.which("soffice") or "/usr/bin/soffice"

# Filled by the system from the case, the user and the model; never asked from the officer.
AUTO_FIELDS = {
    "crime_no", "incident_date", "station", "district", "case_description", "io_name", "date", "ref_no",
    "generated_by", "generated_at", "files", "model_name", "model_version", "model_sha256", "disclaimer",
    "doc_title",
}
# Auto values that may be blank on the case; the officer is then asked for them.
_ASK_IF_BLANK = {"station", "district", "crime_no"}


class DocError(Exception):
    """Document generation failed (bad template, conversion failure, leftover placeholder)."""


class MissingFields(Exception):
    """Mandatory fields have no value. API maps this to HTTP 422 {"missing_fields": [...]}."""

    def __init__(self, fields: list[str]):
        super().__init__("missing mandatory fields: " + ", ".join(fields))
        self.fields = fields


# ----------------------------------------------------------------------------- templates
def _text_env() -> jinja2.Environment:
    return jinja2.Environment(autoescape=False, keep_trailing_newline=True)


def template_fields(path: str | Path) -> list[str]:
    """Names of the Jinja variables a template needs (sorted)."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".docx":
            return sorted(DocxTemplate(str(path)).get_undeclared_template_variables())
        env = _text_env()
        return sorted(meta.find_undeclared_variables(env.parse(path.read_text(encoding="utf-8"))))
    except Exception as e:  # corrupt zip, bad Jinja syntax, unreadable file
        raise DocError(f"cannot read template {path.name}: {e}") from e


def discover_fields(path: str | Path) -> list[dict]:
    """Field metadata for an uploaded template: every non-auto variable is a mandatory text field."""
    out = []
    for name in template_fields(path):
        if name in AUTO_FIELDS:
            continue
        out.append({"name": name, "label": name.replace("_", " ").capitalize(), "label_ta": name,
                    "default": None, "type": "text"})
    return out


def slugify(title: str) -> str:
    """Folder-safe slug that keeps Tamil and other letters/marks/digits."""
    out, prev_us = [], False
    for ch in title.strip():
        cat = unicodedata.category(ch)
        if cat[0] in "LNM" or ch == "-":
            out.append(ch)
            prev_us = False
        elif not prev_us:
            out.append("_")
            prev_us = True
    s = "".join(out).strip("_")[:80]
    return s or "document"


# ----------------------------------------------------------------------------- context
def model_info() -> dict:
    """Model name/version/hash from the LLM client, or a stub when that module is absent."""
    try:
        from ..agent.llm import LLMClient  # type: ignore

        info = LLMClient().model_info()
        return {"name": str(info.get("name")), "version": str(info.get("version")),
                "sha256": str(info.get("sha256")), "backend": info.get("backend"),
                "available": info.get("available")}
    except Exception:  # module not integrated yet, or backend unavailable
        stub = "thadayam-rule-engine"
        return {"name": stub, "version": "0", "sha256": hashlib.sha256(stub.encode()).hexdigest(),
                "backend": "none", "available": False}


def case_files(conn, case_id: int) -> list[dict]:
    """Evidence files of the case with hashes, for REPORT-kind documents."""
    rows = conn.execute(
        "SELECT rel_path, size_bytes, sha256, record_type, first_read_at FROM evidence_files "
        "WHERE case_id=%s ORDER BY rel_path", (case_id,)
    ).fetchall()
    return [{"name": r["rel_path"], "size": r["size_bytes"], "sha256": r["sha256"],
             "record_type": r["record_type"],
             "first_read_at": r["first_read_at"].isoformat() if r["first_read_at"] else ""} for r in rows]


def _blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict)):
        return len(v) == 0
    return False


def _prep(v):
    """Make a value safe for docxtpl: multi-line strings keep their line breaks."""
    if isinstance(v, str):
        v = v.strip()
        return Listing(v) if "\n" in v else v
    if isinstance(v, dict):
        return {k: _prep(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_prep(x) for x in v]
    return v


def _fmt_date(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def docx_text(path: str | Path) -> str:
    """All text of a DOCX: body, tables, headers and footers (one paragraph per line)."""
    from docx.oxml.ns import qn

    doc = Document(str(path))
    parts = [doc.element.body]
    for s in doc.sections:
        parts += [s.header._element, s.footer._element]
    lines = []
    for root in parts:
        for p in root.iter(qn("w:p")):
            lines.append("".join(t.text or "" for t in p.iter(qn("w:t"))))
    return "\n".join(lines)


def _leftover(text: str) -> list[str]:
    return [m for m in ("{{", "}}", "{%", "%}") if m in text]


# ----------------------------------------------------------------------------- conversion
def docx_to_pdf(docx_path: Path, outdir: Path, timeout: int = 180) -> Path:
    """Convert with LibreOffice (headless, private profile so calls can run concurrently)."""
    profile = Path("/tmp") / f"lo_{uuid.uuid4().hex}"
    try:
        proc = subprocess.run(
            [SOFFICE, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", "pdf",
             "--outdir", str(outdir), str(docx_path)],
            capture_output=True, timeout=timeout, text=True,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        raise DocError(f"PDF conversion failed: {e}") from e
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    pdf = outdir / (docx_path.stem + ".pdf")
    if proc.returncode != 0 or not pdf.exists() or pdf.stat().st_size == 0:
        raise DocError(f"PDF conversion failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return pdf


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ----------------------------------------------------------------------------- ensure mandatory content
def _ensure_docx_content(path: Path, kind: str, ctx: dict) -> None:
    """Guarantee the FR-4.3 content is present even for uploaded templates lacking it."""
    text = docx_text(path)
    if kind == "REPORT":
        need = [("Case number", ctx["crime_no"]), ("Generated by", ctx["generated_by"]),
                ("Generated at", ctx["generated_at"]), ("Model name", ctx["model_name"]),
                ("Model version", ctx["model_version"]), ("Model SHA-256", ctx["model_sha256"])]
        missing = [(k, v) for k, v in need if str(v) not in text]
        file_missing = [f for f in ctx["files"] if f["sha256"] not in text]
        no_disc = DISCLAIMER not in text
        if not (missing or file_missing or no_disc):
            return
        doc = Document(str(path))
        p = doc.add_paragraph()
        r = p.add_run("Document integrity details")
        r.bold = True
        r.font.size = Pt(11)
        for k, v in missing:
            doc.add_paragraph(f"{k}: {v}")
        for f in file_missing:
            doc.add_paragraph(f"Source file: {f['name']}  SHA-256: {f['sha256']}")
        if no_disc:
            q = doc.add_paragraph()
            q.add_run(DISCLAIMER).bold = True
        doc.save(str(path))
    else:  # LETTER
        need = [("Crime No.", ctx["crime_no"]), ("Prepared by", ctx["generated_by"]),
                ("Generated at", ctx["generated_at"])]
        if all(str(v) in text for _, v in need):
            return
        doc = Document(str(path))
        p = doc.add_paragraph()
        r = p.add_run(" | ".join(f"{k} {v}" for k, v in need))
        r.italic = True
        r.font.size = Pt(8.5)
        doc.save(str(path))


# ----------------------------------------------------------------------------- generate
def _next_version(conn, case_id: int, slug: str, base: Path) -> int:
    rows = conn.execute("SELECT title, version FROM generated_docs WHERE case_id=%s", (case_id,)).fetchall()
    v = max([r["version"] for r in rows if slugify(r["title"]) == slug], default=0)
    if base.exists():
        for d in base.iterdir():
            if d.is_dir() and d.name.startswith("v") and d.name[1:].isdigit():
                v = max(v, int(d.name[1:]))
    return v + 1


def generate(conn, case_id: int, template_id: int, title: str, fields: dict | None, user: dict) -> dict:
    """Render a template for a case and record it.

    Raises MissingFields([...]) when a mandatory field has no value and DocError on any
    other failure (nothing is left on disk or in the database in that case).
    """
    fields = dict(fields or {})
    title = (title or "").strip()
    if not title:
        raise MissingFields(["title"])
    case = conn.execute("SELECT * FROM cases WHERE id=%s", (case_id,)).fetchone()
    if case is None:
        raise DocError("case not found")
    tpl = conn.execute("SELECT * FROM templates WHERE id=%s", (template_id,)).fetchone()
    if tpl is None:
        raise DocError("template not found")
    tpath = Path(tpl["file_path"])
    if not tpath.is_file():
        raise DocError(f"template file missing: {tpath.name}")
    kind = tpl["doc_kind"]
    folder = Path(case["folder_path"])
    if not folder.is_dir():
        raise DocError("case folder no longer exists")

    meta_by_name = {f["name"]: f for f in (tpl["fields"] or [])}
    needed = [n for n in template_fields(tpath) if n not in AUTO_FIELDS]
    # Apply defaults, then find what is still missing.
    values: dict = {}
    missing: list[str] = []
    for name in needed:
        v = fields.get(name)
        if _blank(v):
            v = (meta_by_name.get(name) or {}).get("default")
        if _blank(v):
            if not name.startswith("opt_"):
                missing.append(name)
            v = ""
        values[name] = v

    now = datetime.now().astimezone()
    mi = model_info()
    files = case_files(conn, case_id) if kind == "REPORT" or "files" in template_fields(tpath) else []
    io_name = user.get("full_name") or user["username"]
    auto = {
        "crime_no": case["crime_no"], "station": case["station"] or "", "district": case["district"] or "",
        "incident_date": _fmt_date(case["incident_date"]) or "Not recorded",
        "case_description": (case["description"] or "").strip() or "Not recorded",
        "io_name": io_name, "date": now.strftime("%d-%m-%Y"),
        "generated_by": f"{io_name} ({user['username']})", "generated_at": now.strftime("%d-%m-%Y %H:%M:%S %Z"),
        "files": files, "model_name": mi["name"], "model_version": mi["version"], "model_sha256": mi["sha256"],
        "disclaimer": DISCLAIMER, "doc_title": title,
    }
    # The officer may supply station/district when the case record lacks them.
    for k in _ASK_IF_BLANK:
        if _blank(auto[k]) and not _blank(fields.get(k)):
            auto[k] = str(fields[k]).strip()
    used = set(template_fields(tpath))
    for k in _ASK_IF_BLANK:
        if k in used and _blank(auto[k]):
            missing.append(k)
    if missing:
        raise MissingFields(sorted(set(missing)))

    slug = slugify(title)
    base = folder / OUTPUT_DIRNAME / slug
    version = _next_version(conn, case_id, slug, base)
    auto["ref_no"] = f"{case['crime_no']}/{now.strftime('%Y%m%d')}/v{version}"
    ctx = {**values, **auto}
    outdir = base / f"v{version}"
    outdir.mkdir(parents=True, exist_ok=False)
    stem = f"{slug}_v{version}"
    outs: dict[str, Path] = {}
    try:
        if tpath.suffix.lower() == ".docx":
            dt = DocxTemplate(str(tpath))
            try:
                dt.render({k: _prep(v) for k, v in ctx.items()}, autoescape=True)
            except jinja2.TemplateError as e:
                raise DocError(f"template error: {e}") from e
            docx_path = outdir / f"{stem}.docx"
            dt.save(str(docx_path))
            _ensure_docx_content(docx_path, kind, ctx)
            bad = _leftover(docx_text(docx_path))
            if bad:
                raise DocError(f"unfilled placeholder text left in document: {bad}")
            pdf_path = docx_to_pdf(docx_path, outdir)
            outs = {"docx": docx_path, "pdf": pdf_path}
        else:
            text = _text_env().from_string(tpath.read_text(encoding="utf-8")).render(
                {k: (v if not isinstance(v, str) else v.strip()) for k, v in ctx.items()})
            if _leftover(text):
                raise DocError(f"unfilled placeholder text left in document: {_leftover(text)}")
            txt_path = outdir / f"{stem}.txt"
            txt_path.write_text(text, encoding="utf-8")
            outs = {"txt": txt_path}
        hashes = {fmt: _sha256(p) for fmt, p in outs.items()}
        paths = {fmt: str(p) for fmt, p in outs.items()}
        row = conn.execute(
            """INSERT INTO generated_docs (case_id, template_id, doc_kind, title, version, out_paths, sha256,
                                           author_id, model_name, model_version, model_sha256)
               VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s,%s) RETURNING *""",
            (case_id, template_id, kind, title, version, json.dumps(paths), json.dumps(hashes),
             user["id"], mi["name"], mi["version"], mi["sha256"]),
        ).fetchone()
        detail = {"doc_id": row["id"], "title": title, "version": version, "kind": kind,
                  "template": tpl["name"], "outputs": paths, "sha256": hashes}
        if kind == "REPORT":
            detail["source_files"] = [{"file": f["name"], "sha256": f["sha256"]} for f in files]
        audit.log(conn, "DOC_GENERATE", user=user, case_id=case_id, detail=detail)
    except Exception:
        shutil.rmtree(outdir, ignore_errors=True)
        raise
    return row
