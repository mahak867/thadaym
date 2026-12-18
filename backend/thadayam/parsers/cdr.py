"""CDR parser (operator-specific layouts described by YAML maps)."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from . import readers
from .base import ParsedRow, ParseContext, get, iter_data_rows, raw_text
from .common import (norm_digits, norm_key, norm_phone, parse_datetime, parse_float,
                     parse_int, parse_time)
from .layout import Layout

COLUMNS = ["sheet", "row_no", "target_no", "other_no", "call_type", "start_ts", "duration_s",
           "imei", "imsi", "cell_id", "tower_addr", "lat", "lon", "fwd_to", "operator"]

# Normalised call-type words understood everywhere; maps may add more under ``call_types``.
DEFAULT_CALL_TYPES = {
    "MO": ["MOC", "MO", "OUTGOING", "OUT", "VOICEMO", "MOBILEORIGINATED", "CALLOUT", "OG"],
    "MT": ["MTC", "MT", "INCOMING", "IN", "VOICEMT", "MOBILETERMINATED", "CALLIN", "IC"],
    "SMS_MO": ["SMSMO", "SMSOUT", "SMSOUTGOING", "MOSMS", "SMSO"],
    "SMS_MT": ["SMSMT", "SMSIN", "SMSINCOMING", "MTSMS", "SMST"],
    "FWD": ["CFW", "CALLFORWARD", "CALLFORWARDING", "CFU", "CFB", "CFNRY", "FWD", "FORWARD"],
    "DATA": ["DATA", "GPRS", "PS", "INTERNET"],
}


def _call_type_lookup(layout: Layout) -> dict[str, str]:
    table: dict[str, str] = {}
    for canon, words in DEFAULT_CALL_TYPES.items():
        for w in words:
            table[norm_key(w).upper()] = canon
    for canon, words in (layout.raw.get("call_types") or {}).items():
        for w in words:
            table[norm_key(w).upper()] = canon
    return table


def parse(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """Yield ParsedRow for each CDR record.

    Target/other numbers are derived per row from the call direction (MO/SMS_MO:
    target = calling; MT/SMS_MT/FWD: target = called), unless the layout provides an
    explicit ``target_no`` column. Multi-target files therefore work unchanged.
    """
    ctypes = _call_type_lookup(layout)
    dfmts = layout.date_formats
    tfmts = layout.time_formats
    dtfmts = layout.datetime_formats or tuple(f"{d} {t}" for d in dfmts for t in tfmts)
    operator = layout.operator
    bad_geo = 0
    rows = readers.iter_rows(path, file_kind)
    for sheet, page, row_no, cells, cm in iter_data_rows(rows, layout, ctx):
        def rej(reason: str, _s=sheet, _p=page, _r=row_no, _c=cells) -> ParsedRow:
            return ParsedRow(False, _s, _r, _p, raw=raw_text(_c), reason=reason)

        # call type
        ct_raw = get(cells, cm, "call_type")
        ct = ctypes.get(norm_key(ct_raw).upper()) if ct_raw is not None else None
        if ct is None:
            if ct_raw is None and "call_type" not in cm:
                ct = "MO"
            else:
                yield rej(f"unknown call type {ct_raw!r}")
                continue
        # timestamp
        try:
            if "datetime" in cm:
                ts, _ = parse_datetime(get(cells, cm, "datetime"), dtfmts)
            else:
                d, _ = parse_datetime(get(cells, cm, "date"), dfmts)
                t = parse_time(get(cells, cm, "time"), tfmts)
                ts = datetime.combine(d.date(), t) if t else d
        except ValueError as exc:
            yield rej(str(exc))
            continue
        # numbers
        calling = norm_phone(get(cells, cm, "calling_no"))
        called = norm_phone(get(cells, cm, "called_no"))
        explicit_target = norm_phone(get(cells, cm, "target_no")) if "target_no" in cm else None
        fwd_to = norm_phone(get(cells, cm, "fwd_to"))
        if ct in ("MO", "SMS_MO", "DATA"):
            target, other = calling, called
        else:
            target, other = called, calling
        if explicit_target:
            target = explicit_target
            other = called if (calling == target or calling is None) else calling
        if not target:
            yield rej("missing subscriber (target) number")
            continue
        try:
            dur = parse_int(get(cells, cm, "duration"))
        except ValueError as exc:
            yield rej(str(exc))
            continue
        lat = parse_float(get(cells, cm, "lat"))
        lon = parse_float(get(cells, cm, "lon"))
        if (get(cells, cm, "lat") is not None and lat is None) or (get(cells, cm, "lon") is not None and lon is None):
            bad_geo += 1
        cell_id = get(cells, cm, "cell_id")
        tower = get(cells, cm, "tower_addr")
        yield ParsedRow(True, sheet, row_no, page, data={
            "sheet": sheet, "row_no": row_no, "target_no": target, "other_no": other,
            "call_type": ct, "start_ts": ts, "duration_s": dur,
            "imei": norm_digits(get(cells, cm, "imei")), "imsi": norm_digits(get(cells, cm, "imsi")),
            "cell_id": None if cell_id is None else str(cell_id),
            "tower_addr": None if tower is None else str(tower),
            "lat": lat, "lon": lon, "fwd_to": fwd_to, "operator": operator,
        })
    if bad_geo:
        ctx.warn(f"{bad_geo} row(s) had unreadable latitude/longitude (stored empty)")
