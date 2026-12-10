"""IPDR parser."""
from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from . import readers
from .base import ParsedRow, ParseContext, get, iter_data_rows, raw_text
from .common import norm_digits, norm_phone, parse_datetime, parse_int, parse_time
from .layout import Layout

COLUMNS = ["sheet", "row_no", "msisdn", "src_ip", "src_port", "public_ip", "public_port",
           "dst_ip", "dst_port", "start_ts", "end_ts", "bytes_up", "bytes_down", "imei", "cell_id"]


def _ip(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    return str(ipaddress.ip_address(s))


def parse(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """Yield ParsedRow per IPDR session; MSISDN and a valid start time are mandatory."""
    dfmts = layout.date_formats
    dtfmts = layout.datetime_formats or tuple(f"{d} {t}" for d in dfmts for t in layout.time_formats)
    rows = readers.iter_rows(path, file_kind)
    for sheet, page, row_no, cells, cm in iter_data_rows(rows, layout, ctx):
        try:
            msisdn = norm_phone(get(cells, cm, "msisdn"))
            if not msisdn:
                raise ValueError("missing MSISDN")
            if "start" in cm:
                start, _ = parse_datetime(get(cells, cm, "start"), dtfmts)
            else:
                d, _ = parse_datetime(get(cells, cm, "start_date"), dfmts)
                t = parse_time(get(cells, cm, "start_time"), layout.time_formats)
                start = datetime.combine(d.date(), t) if t else d
            end = None
            if get(cells, cm, "end") is not None:
                end, _ = parse_datetime(get(cells, cm, "end"), dtfmts)
            try:
                src_ip, public_ip, dst_ip = (_ip(get(cells, cm, k)) for k in ("src_ip", "public_ip", "dst_ip"))
            except ValueError as exc:
                raise ValueError(f"invalid IP address ({exc})") from exc
            data = {
                "sheet": sheet, "row_no": row_no, "msisdn": msisdn,
                "src_ip": src_ip, "src_port": parse_int(get(cells, cm, "src_port")),
                "public_ip": public_ip, "public_port": parse_int(get(cells, cm, "public_port")),
                "dst_ip": dst_ip, "dst_port": parse_int(get(cells, cm, "dst_port")),
                "start_ts": start, "end_ts": end,
                "bytes_up": parse_int(get(cells, cm, "bytes_up")),
                "bytes_down": parse_int(get(cells, cm, "bytes_down")),
                "imei": norm_digits(get(cells, cm, "imei")),
                "cell_id": None if get(cells, cm, "cell_id") is None else str(get(cells, cm, "cell_id")),
            }
        except ValueError as exc:
            yield ParsedRow(False, sheet, row_no, page, raw=raw_text(cells), reason=str(exc))
            continue
        yield ParsedRow(True, sheet, row_no, page, data=data)
