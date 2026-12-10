"""YAML layout maps: loading, header matching and layout detection.

A *layout map* (``parsers/maps/*.yaml``) describes one operator or bank export:

```yaml
id: airtel_cdr_v1            # stored in evidence_files.layout
record_type: CDR             # CDR | IPDR | CAF | BANK
kind: table                  # table (header row + data rows) | keyvalue (label: value text)
file_kinds: [CSV, XLSX]      # which file kinds the map applies to
required: [calling_no, ...]  # canonical fields that must all be found in the header row
fields:                      # canonical field -> accepted header aliases (case/punctuation-blind)
  calling_no: [Calling No, A Party]
date_formats: ["%d-%m-%Y"]   # strptime patterns tried in order
```

Because aliases, formats, call-type words and skip patterns all live in the YAML, a new
tabular layout is added by dropping one more file into the maps directory (or a
directory named by the ``THADAYAM_MAPS_DIR`` environment variable).
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .common import norm_key

log = logging.getLogger(__name__)
MAPS_DIR = Path(__file__).with_name("maps")
TABULAR_KINDS = {"CSV", "XLSX", "XLS", "PDF_TEXT"}


class LayoutError(Exception):
    """Raised when a file cannot be matched to / read with a layout."""


@dataclass
class Layout:
    """A parsed YAML layout map."""

    id: str
    record_type: str
    kind: str = "table"
    title: str = ""
    file_kinds: tuple[str, ...] = ("CSV", "XLSX", "XLS")
    operator: str | None = None
    bank: str | None = None
    required: tuple[str, ...] = ()
    fields: dict[str, frozenset[str]] = field(default_factory=dict)
    header_search_rows: int = 40
    date_formats: tuple[str, ...] = ("%d-%m-%Y",)
    time_formats: tuple[str, ...] = ("%H:%M:%S", "%H:%M")
    datetime_formats: tuple[str, ...] = ()
    raw: dict = field(default_factory=dict)

    @property
    def detect(self) -> dict:
        return self.raw.get("detect") or {}

    def match_header(self, cells) -> dict[str, int] | None:
        """Return ``{field: column_index}`` if ``cells`` is this layout's header row."""
        keys = [norm_key(c) if isinstance(c, str) else "" for c in cells]
        colmap: dict[str, int] = {}
        used: set[int] = set()
        for fld, aliases in self.fields.items():
            for i, k in enumerate(keys):
                if k and i not in used and k in aliases:
                    colmap[fld] = i
                    used.add(i)
                    break
        if all(r in colmap for r in self.required):
            return colmap
        return None

    def is_header_repeat(self, cells, colmap: dict[str, int]) -> bool:
        """True when a data-position row is a repeated header (paged PDF tables)."""
        for fld in self.required:
            i = colmap[fld]
            if i >= len(cells) or not isinstance(cells[i], str):
                return False
            if norm_key(cells[i]) not in self.fields[fld]:
                return False
        return True

    def is_summary_row(self, cells) -> bool:
        """Opening/closing balance and totals rows are not transactions."""
        pats = self._skip
        if not pats:
            return False
        for c in cells:
            if isinstance(c, str) and c.strip():
                for p in pats:
                    if p.search(c.strip()):
                        return True
        return False

    @property
    def _skip(self):
        if not hasattr(self, "_skip_cache"):
            self._skip_cache = [re.compile(p) for p in (self.raw.get("skip_row_patterns") or [])]
        return self._skip_cache

    def text_hint_score(self, text: str) -> int:
        """Bonus score when the layout's ``detect.text_contains`` phrases occur in ``text``."""
        hints = self.detect.get("text_contains") or []
        low = text.lower()
        return 20 if any(h.lower() in low for h in hints) else 0

    def requires_text(self) -> bool:
        return bool(self.detect.get("require_text"))


def _build(d: dict) -> Layout:
    fields = {k: frozenset(norm_key(a) for a in (v or [])) for k, v in (d.get("fields") or {}).items()}
    return Layout(
        id=d["id"],
        record_type=d["record_type"],
        kind=d.get("kind", "table"),
        title=d.get("title", d["id"]),
        file_kinds=tuple(d.get("file_kinds") or ("CSV", "XLSX", "XLS")),
        operator=d.get("operator"),
        bank=d.get("bank"),
        required=tuple(d.get("required") or ()),
        fields=fields,
        header_search_rows=int(d.get("header_search_rows", 40)),
        date_formats=tuple(d.get("date_formats") or ("%d-%m-%Y",)),
        time_formats=tuple(d.get("time_formats") or ("%H:%M:%S", "%H:%M")),
        datetime_formats=tuple(d.get("datetime_formats") or ()),
        raw=d,
    )


def load_layouts() -> dict[str, Layout]:
    """Load every ``*.yaml`` map (package maps first, then ``THADAYAM_MAPS_DIR``).

    Maps are re-read on every call so edits made by an officer take effect at once.
    """
    dirs = [MAPS_DIR]
    extra = os.environ.get("THADAYAM_MAPS_DIR")
    if extra:
        dirs.append(Path(extra))
    out: dict[str, Layout] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.y*ml")):
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or "id" not in data:
                    continue
                out[data["id"]] = _build(data)
            except (yaml.YAMLError, KeyError, TypeError) as exc:
                log.warning("ignoring invalid layout map %s: %s", p.name, exc)
    return out


def get_layout(layout_id: str) -> Layout:
    """Look a layout up by id (LayoutError if unknown)."""
    lay = load_layouts().get(layout_id)
    if lay is None:
        raise LayoutError(f"unknown layout '{layout_id}'")
    return lay


def _flatten(rows) -> str:
    return "\n".join(" | ".join(str(c) for c in cells if c not in (None, "")) for _s, _p, _r, cells in rows)


def detect_layout(sample_rows: list, file_kind: str, text: str = "", record_type: str | None = None
                  ) -> tuple[Layout | None, int]:
    """Pick the best layout for a file from its first rows.

    ``sample_rows`` is a list of reader tuples (first rows per sheet/page). Returns
    ``(layout, score)`` where score = matched header fields (+20 for a text hint);
    ``(None, 0)`` when nothing matches. Restrict by ``record_type`` when the officer
    has already fixed it.
    """
    best: tuple[int, Layout] | None = None
    preamble = text or _flatten(sample_rows[:60])
    for lay in load_layouts().values():
        if lay.kind != "table" or file_kind not in lay.file_kinds:
            continue
        if record_type and lay.record_type != record_type:
            continue
        hint = lay.text_hint_score(preamble)
        if lay.requires_text() and not hint:
            continue
        found = None
        per_sheet: dict = {}
        for sheet, page, _rn, cells in sample_rows:
            key = sheet
            n = per_sheet.get(key, 0)
            if n >= lay.header_search_rows:
                continue
            per_sheet[key] = n + 1
            cm = lay.match_header(cells)
            if cm:
                found = cm
                break
        if found is None:
            continue
        score = len(found) + hint
        if best is None or score > best[0]:
            best = (score, lay)
    if best is None:
        return None, 0
    return best[1], best[0]


def detect_keyvalue_layout(text: str, record_type: str | None = None) -> Layout | None:
    """Match label/value documents (e.g. CAF printed as a form) by label coverage."""
    best: tuple[int, Layout] | None = None
    for lay in load_layouts().values():
        if lay.kind != "keyvalue":
            continue
        if record_type and lay.record_type != record_type:
            continue
        line_keys = set()
        for ln in text.splitlines():
            m = re.match(r"\s*([^:]{2,40}?)\s*:", ln)
            if m:
                line_keys.add(norm_key(m.group(1)))
        labels_found = sum(1 for aliases in lay.fields.values() if aliases & line_keys)
        need = int(lay.detect.get("min_labels", 3))
        if labels_found < need or not all(r in {f for f, al in lay.fields.items() if al & line_keys}
                                           for r in lay.required):
            continue
        score = labels_found + lay.text_hint_score(text)
        if best is None or score > best[0]:
            best = (score, lay)
    return best[1] if best else None
