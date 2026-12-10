"""File-kind detection (extension + magic bytes) and record-type / layout guessing."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from ..parsers import readers
from ..parsers.layout import detect_keyvalue_layout, detect_layout

_IMAGE_MAGIC = [b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*", b"BM", b"GIF8"]
_NAME_HINTS = [
    ("IPDR", re.compile(r"ipdr", re.I)),
    ("CDR", re.compile(r"cdr|call[_\- ]?detail", re.I)),
    ("CAF", re.compile(r"\bcaf\b|caf[_\-.]|[_\-]caf|subscriber|application[_\- ]form", re.I)),
    ("BANK", re.compile(r"bank|statement|passbook|account|a_c|acct", re.I)),
]


def _looks_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    if not head:
        return True
    bad = sum(1 for b in head if b < 9 or (13 < b < 32 and b != 27))
    return bad / len(head) < 0.02


def pdf_kind(path: Path, max_pages: int = 30) -> tuple[str, str | None]:
    """Return ('PDF_TEXT'|'PDF_SCANNED'|'UNSUPPORTED', reason) by checking for a text layer."""
    import pdfplumber

    try:
        with pdfplumber.open(path) as pdf:
            n = len(pdf.pages)
            if n == 0:
                return "UNSUPPORTED", "PDF has no pages"
            with_text, without = [], []
            for i, page in enumerate(pdf.pages[:max_pages], start=1):
                nchars = len(page.chars)
                (with_text if nchars >= 10 else without).append(i)
    except Exception as exc:  # corrupt, encrypted, truncated
        return "UNSUPPORTED", f"unreadable PDF ({type(exc).__name__}: {str(exc)[:80]})"
    if not with_text:
        return "PDF_SCANNED", "no text layer (image-only PDF): needs OCR"
    if without:
        return "PDF_TEXT", f"pages without text layer: {','.join(map(str, without[:10]))} (need OCR)"
    return "PDF_TEXT", None


def detect_kind(path: Path) -> tuple[str, str, str | None]:
    """Detect ``(file_kind, status, reason)`` from extension and magic bytes.

    status is READY, NEEDS_OCR or UNSUPPORTED. The file is only read, never modified.
    """
    ext = path.suffix.lower()
    with open(path, "rb") as fh:
        head = fh.read(4096)
    if not head:
        return "UNSUPPORTED", "UNSUPPORTED", "empty file"
    if head.startswith(b"%PDF") or b"%PDF-" in head[:1024]:
        kind, reason = pdf_kind(path)
        if kind == "PDF_SCANNED":
            return kind, "NEEDS_OCR", reason
        if kind == "UNSUPPORTED":
            return kind, "UNSUPPORTED", reason
        return kind, "READY", reason
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            return "UNSUPPORTED", "UNSUPPORTED", "corrupt zip/Office container"
        if "xl/workbook.xml" in names and ext in (".xlsx", ".xlsm"):
            return "XLSX", "READY", None
        if "word/document.xml" in names:
            return "UNSUPPORTED", "UNSUPPORTED", "Word document is not supported; export as PDF"
        return "UNSUPPORTED", "UNSUPPORTED", "archive/zip file is not supported; extract the files into the case folder"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if ext == ".xls":
            return "XLS", "READY", None
        return "UNSUPPORTED", "UNSUPPORTED", "legacy Office document is not supported"
    if any(head.startswith(m) for m in _IMAGE_MAGIC) and ext in (
            ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"):
        return "IMAGE", "NEEDS_OCR", "image file: needs OCR"
    if head.startswith(b"#!AMR") or ext in (".amr", ".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".opus", ".ogg"):
        return "UNSUPPORTED", "UNSUPPORTED", "audio/video file is not supported"
    if ext in (".csv", ".tsv"):
        if _looks_text(head):
            return "CSV", "READY", None
        return "UNSUPPORTED", "UNSUPPORTED", "binary content despite .csv extension"
    if ext in (".txt", ".text", ".log"):
        if _looks_text(head):
            return "TEXT", "READY", None
        return "UNSUPPORTED", "UNSUPPORTED", "binary content despite text extension"
    return "UNSUPPORTED", "UNSUPPORTED", f"unsupported file type '{ext or 'no extension'}'"


def guess_record(path: Path, file_kind: str, forced: str | None = None) -> tuple[str, str | None, str | None]:
    """Guess ``(record_type, layout_id, note)`` by matching headers against the YAML maps.

    ``forced`` restricts matching to one record type (used when the officer corrects
    the type). For files without a matching map the file name gives a type hint and
    layout is None; scanned/unsupported kinds only get the name hint.
    """
    layout = None
    note = None
    try:
        if file_kind in ("CSV", "XLSX", "XLS", "PDF_TEXT"):
            sample = list(readers.iter_rows(path, file_kind, max_rows=60, max_sheets=5, max_pages=1))
            text = readers.pdf_text(path, 1) if file_kind == "PDF_TEXT" else ""
            layout, _score = detect_layout(sample, file_kind, text, forced)
            if layout is None and file_kind == "PDF_TEXT":
                layout = detect_keyvalue_layout(text, forced)
        elif file_kind == "TEXT":
            layout = detect_keyvalue_layout(readers.read_text_head(path, 1 << 16), forced)
    except Exception as exc:
        note = f"could not read file to detect layout ({type(exc).__name__})"
    if layout is not None:
        return layout.record_type, layout.id, None
    if forced:
        return forced, None, note or f"no layout map matches this file as {forced}; add a YAML map"
    hinted = None
    for rtype, rx in _NAME_HINTS:
        if rx.search(path.name):
            hinted = rtype
            break
    if hinted:
        return hinted, None, note or f"record type guessed from file name; no layout map matched"
    return "OTHER", None, note
