"""Shared parser plumbing: result rows, context and the table engine."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .common import cell_str
from .layout import Layout, LayoutError


@dataclass
class ParsedRow:
    """One outcome per data row: ``ok`` with ``data`` or rejected with ``reason``."""

    ok: bool
    sheet: str | None
    row_no: int | None
    page_no: int | None
    data: dict[str, Any] | None = None
    raw: str | None = None
    reason: str | None = None


@dataclass
class ParseContext:
    """Mutable per-file state: warnings and counters shared with the caller."""

    warnings: list[str] = field(default_factory=list)
    rows_read: int = 0

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)


def raw_text(cells) -> str:
    """Compact text of a row for the rejected_rows table."""
    return " | ".join(cell_str(c) for c in cells)


def iter_data_rows(rows, layout: Layout, ctx: ParseContext
                   ) -> Iterator[tuple[str | None, int | None, int, list, dict[str, int]]]:
    """Walk a reader stream, locate the header row per sheet, and yield data rows.

    Yields ``(sheet, page_no, row_no, cells, colmap)``. Blank rows, rows with fewer
    than two non-empty cells (titles, footers), repeated header rows (paged PDFs) and
    opening/closing-balance rows are skipped without being counted as read.
    Raises LayoutError if no header row is found anywhere.
    """
    cur_sheet: Any = object()
    colmap: dict[str, int] | None = None
    seen_any_header = False
    no_header: set = set()
    search_left = layout.header_search_rows
    for sheet, page, row_no, cells in rows:
        if sheet != cur_sheet:
            cur_sheet = sheet
            # PDF tables continue across pages with a single sheet key (None)
            colmap = None
            search_left = layout.header_search_rows
        nonempty = 0
        for c in cells:
            if c is not None and (not isinstance(c, str) or c.strip()):
                nonempty += 1
        if nonempty == 0:
            continue
        if colmap is None:
            cm = layout.match_header(cells)
            if cm:
                colmap = cm
                seen_any_header = True
                no_header.discard(sheet)
            else:
                search_left -= 1
                if search_left >= 0:
                    no_header.add(sheet)
            continue
        if nonempty < 2:
            continue
        if layout.is_header_repeat(cells, colmap):
            continue
        if layout.is_summary_row(cells):
            continue
        ctx.rows_read += 1
        yield sheet, page, row_no, cells, colmap
    if not seen_any_header:
        raise LayoutError(f"header row for layout '{layout.id}' not found")
    for sh in no_header:
        ctx.warn(f"sheet '{sh}': header row not found, sheet skipped")


def get(cells, colmap: dict[str, int], name: str):
    """Cell for canonical field ``name`` (None if the column or cell is absent)."""
    i = colmap.get(name)
    if i is None or i >= len(cells):
        return None
    v = cells[i]
    if isinstance(v, str):
        v = v.strip()
        return v if v else None
    return v
