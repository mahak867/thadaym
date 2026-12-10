"""File parsers for CDR, IPDR, CAF and bank statements, driven by YAML layout maps."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from . import bank, caf, cdr, ipdr
from .base import ParsedRow, ParseContext
from .layout import Layout, LayoutError, detect_keyvalue_layout, detect_layout, get_layout, load_layouts

#: record type -> (table name, insert columns excluding case_id/file_id)
TABLES: dict[str, tuple[str, list[str]]] = {
    "CDR": ("cdr", cdr.COLUMNS),
    "IPDR": ("ipdr", ipdr.COLUMNS),
    "CAF": ("caf", caf.COLUMNS),
    "BANK": ("bank_txn", bank.COLUMNS),
}


def parse_file(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """Dispatch to the parser for ``layout.record_type``; yields ParsedRow items."""
    rt = layout.record_type
    if rt == "CDR":
        return cdr.parse(path, file_kind, layout, ctx)
    if rt == "IPDR":
        return ipdr.parse(path, file_kind, layout, ctx)
    if rt == "BANK":
        return bank.parse(path, file_kind, layout, ctx)
    if rt == "CAF":
        if layout.kind == "keyvalue":
            return caf.parse_keyvalue(path, file_kind, layout, ctx)
        return caf.parse_table(path, file_kind, layout, ctx)
    raise LayoutError(f"no parser for record type {rt}")


__all__ = ["TABLES", "parse_file", "Layout", "LayoutError", "ParsedRow", "ParseContext",
           "detect_layout", "detect_keyvalue_layout", "get_layout", "load_layouts"]
