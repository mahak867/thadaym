"""Low-level, read-only file readers producing a uniform row stream.

Every reader yields ``(sheet, page_no, row_no, cells)`` where ``cells`` is a list of
raw cell values (str for CSV/PDF, native types for XLSX/XLS). Originals are only ever
opened for reading.
"""
from __future__ import annotations

import csv
import re
from collections.abc import Iterator
from pathlib import Path

RowTuple = tuple  # (sheet|None, page_no|None, row_no, cells)

csv.field_size_limit(1 << 24)


def sniff_encoding(path: Path) -> str:
    """utf-8 (with BOM) when the first MiB decodes cleanly, otherwise cp1252."""
    with open(path, "rb") as fh:
        head = fh.read(1 << 20)
    try:
        head.decode("utf-8")
        return "utf-8-sig"
    except UnicodeDecodeError as exc:
        # a multi-byte char cut at the 1 MiB boundary is not an encoding error
        if exc.start >= len(head) - 4:
            return "utf-8-sig"
        return "cp1252"


def _sniff_delimiter(sample: str) -> str:
    lines = [ln for ln in sample.splitlines()[:30] if ln.strip()]
    best, best_n = ",", 0
    for d in [",", "\t", ";", "|"]:
        n = sum(ln.count(d) for ln in lines)
        if n > best_n:
            best, best_n = d, n
    return best


def iter_csv(path: Path, max_rows: int | None = None) -> Iterator[RowTuple]:
    """Yield CSV/TSV rows (row_no is the 1-based record index)."""
    enc = sniff_encoding(path)
    with open(path, "r", encoding=enc, errors="replace", newline="") as fh:
        sample = fh.read(65536)
        fh.seek(0)
        reader = csv.reader(fh, delimiter=_sniff_delimiter(sample))
        for i, row in enumerate(reader, start=1):
            if max_rows is not None and i > max_rows:
                return
            yield None, None, i, row


def iter_xlsx(path: Path, max_rows: int | None = None, max_sheets: int | None = None) -> Iterator[RowTuple]:
    """Yield rows of every visible worksheet; row_no is the Excel row number."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for si, ws in enumerate(wb.worksheets):
            if max_sheets is not None and si >= max_sheets:
                break
            if getattr(ws, "sheet_state", "visible") != "visible":
                continue
            try:
                ws.reset_dimensions()
            except Exception:  # pragma: no cover - defensive
                pass
            for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if max_rows is not None and i > max_rows:
                    break
                yield ws.title, None, i, list(row)
    finally:
        wb.close()


def iter_xls(path: Path, max_rows: int | None = None, max_sheets: int | None = None) -> Iterator[RowTuple]:
    """Yield rows of legacy .xls workbooks via xlrd."""
    import xlrd

    wb = xlrd.open_workbook(str(path), on_demand=True, formatting_info=False)
    try:
        for si in range(wb.nsheets):
            if max_sheets is not None and si >= max_sheets:
                break
            ws = wb.sheet_by_index(si)
            for r in range(ws.nrows):
                if max_rows is not None and r + 1 > max_rows:
                    break
                cells: list = []
                for c in range(ws.ncols):
                    cell = ws.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        cells.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                    elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        cells.append(None)
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        v = cell.value
                        cells.append(int(v) if v == int(v) else v)
                    else:
                        cells.append(cell.value)
                yield wb.sheet_names()[si], None, r + 1, cells
    finally:
        wb.release_resources()


def _clean(c) -> str:
    return re.sub(r"\s+", " ", c).strip() if isinstance(c, str) else ""


def iter_pdf(path: Path, max_pages: int | None = None) -> Iterator[RowTuple]:
    """Yield table rows from a text-layer PDF, page by page.

    Ruled tables are read with pdfplumber's table finder; when a page has no ruled
    table, text lines are split on runs of 2+ spaces. ``row_no`` is the 1-based row
    index on its page.
    """
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            if max_pages is not None and pno > max_pages:
                return
            rn = 0
            tables = page.extract_tables()
            if tables:
                for tb in tables:
                    for row in tb:
                        rn += 1
                        yield None, pno, rn, [_clean(c) for c in row]
            else:
                text = page.extract_text() or ""
                for line in text.splitlines():
                    if not line.strip():
                        continue
                    rn += 1
                    yield None, pno, rn, [p.strip() for p in re.split(r"\s{2,}", line.strip())]


def iter_rows(path: Path, file_kind: str, max_rows: int | None = None,
              max_sheets: int | None = None, max_pages: int | None = None) -> Iterator[RowTuple]:
    """Dispatch to the reader for ``file_kind`` (CSV|XLSX|XLS|PDF_TEXT|TEXT)."""
    if file_kind in ("CSV", "TEXT"):
        return iter_csv(path, max_rows)
    if file_kind == "XLSX":
        return iter_xlsx(path, max_rows, max_sheets)
    if file_kind == "XLS":
        return iter_xls(path, max_rows, max_sheets)
    if file_kind == "PDF_TEXT":
        return iter_pdf(path, max_pages)
    raise ValueError(f"no tabular reader for file kind {file_kind}")


def pdf_text(path: Path, max_pages: int = 1) -> str:
    """Text layer of the first ``max_pages`` pages."""
    import pdfplumber

    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:max_pages]:
            out.append(page.extract_text() or "")
    return "\n".join(out)


def pdf_pages_text(path: Path) -> Iterator[tuple[int, str]]:
    """Yield ``(page_no, text)`` for every page."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            yield pno, page.extract_text() or ""


def preamble_text(path: Path, file_kind: str, max_rows: int = 40) -> str:
    """Text of the first rows / first PDF page: used for account headers and layout hints."""
    if file_kind == "PDF_TEXT":
        return pdf_text(path, 1)
    lines = []
    for _sheet, _pg, _rn, cells in iter_rows(path, file_kind, max_rows=max_rows, max_sheets=1):
        parts = [str(c).strip() for c in cells if c is not None and str(c).strip()]
        if parts:
            lines.append(" | ".join(parts))
    return "\n".join(lines)


def read_text_head(path: Path, nbytes: int = 8192) -> str:
    """First bytes of a text file, decoded leniently."""
    with open(path, "rb") as fh:
        return fh.read(nbytes).decode("utf-8", errors="replace")
