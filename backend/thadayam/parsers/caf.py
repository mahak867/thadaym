"""CAF (subscriber application form) parsers: tabular files and label/value text PDFs."""
from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from . import readers
from .base import ParsedRow, ParseContext, get, iter_data_rows, raw_text
from .common import cell_str, norm_digits, norm_key, norm_phone, parse_datetime
from .layout import Layout

COLUMNS = ["sheet", "row_no", "page_no", "msisdn", "name", "father_or_spouse", "dob", "address",
           "id_type", "id_number", "iccid", "imei_at_activation", "activation_date", "operator", "circle"]


def _collapse(v) -> str | None:
    s = cell_str(v)
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def _build(layout: Layout, get_field, sheet, row_no, page_no) -> dict:
    """Shared conversion once raw values for each canonical field can be fetched."""
    msisdn = norm_phone(get_field("msisdn"))
    if not msisdn:
        raise ValueError("missing mobile number")
    dfmts = layout.date_formats
    dates = {}
    for fld in ("dob", "activation_date"):
        v = get_field(fld)
        if v is None or cell_str(v) == "":
            dates[fld] = None
        else:
            dates[fld] = parse_datetime(v, dfmts, min_year=1890)[0].date()
    idn = get_field("id_number")
    return {
        "sheet": sheet, "row_no": row_no, "page_no": page_no, "msisdn": msisdn,
        "name": _collapse(get_field("name")),
        "father_or_spouse": _collapse(get_field("father_or_spouse")),
        "dob": dates["dob"], "address": _collapse(get_field("address")),
        "id_type": _collapse(get_field("id_type")),
        "id_number": None if idn is None else re.sub(r"\s+", "", cell_str(idn)) or None,
        "iccid": norm_digits(get_field("iccid")),
        "imei_at_activation": norm_digits(get_field("imei")),
        "activation_date": dates["activation_date"],
        "operator": _collapse(get_field("operator")) or layout.operator,
        "circle": _collapse(get_field("circle")),
    }


def parse_table(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """CAF rows from CSV/XLSX/XLS/PDF tables (one subscriber per row)."""
    rows = readers.iter_rows(path, file_kind)
    for sheet, page, row_no, cells, cm in iter_data_rows(rows, layout, ctx):
        try:
            data = _build(layout, lambda f: get(cells, cm, f), sheet, row_no, page)
        except ValueError as exc:
            yield ParsedRow(False, sheet, row_no, page, raw=raw_text(cells), reason=str(exc))
            continue
        yield ParsedRow(True, sheet, row_no, page, data=data)


def parse_keyvalue(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """CAF printed as ``Label : value`` text (text-layer PDF or .txt); one subscriber per page/file."""
    if file_kind == "PDF_TEXT":
        pages = list(readers.pdf_pages_text(path))
    else:
        pages = [(None, readers.read_text_head(path, 1 << 20))]
    multiline = set(layout.raw.get("multiline_fields") or ["address"])
    for pno, text in pages:
        if not text.strip():
            continue
        values: dict[str, str] = {}
        cur: str | None = None
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"([^:]{2,40}?)\s*:\s*(.*)$", line)
            fld = None
            if m:
                key = norm_key(m.group(1))
                for f, aliases in layout.fields.items():
                    if key in aliases:
                        fld = f
                        break
            if fld:
                values[fld] = m.group(2).strip()
                cur = fld
            elif cur in multiline and not re.match(r"[^:]{2,40}:", line):
                values[cur] = (values[cur] + " " + line).strip()
            else:
                cur = None
        if not values:
            continue
        ctx.rows_read += 1
        raw = " | ".join(f"{k}={v}" for k, v in values.items())
        try:
            data = _build(layout, lambda f: values.get(f), None, None, pno)
        except ValueError as exc:
            yield ParsedRow(False, None, None, pno, raw=raw, reason=str(exc))
            continue
        yield ParsedRow(True, None, None, pno, data=data)
