"""Shared value normalisers for the parsers: phones, IMEIs, numbers, dates, times."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache

_EXCEL_EPOCH = datetime(1899, 12, 30)


def cell_str(v) -> str:
    """Render any spreadsheet/CSV cell as a stripped string ('' for None).

    Integer-valued floats (Excel numbers) lose their trailing ``.0`` so that phone
    numbers and IMEIs stored as numbers round-trip exactly.
    """
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        if v == int(v) and abs(v) < 1e18:
            return str(int(v))
        return repr(v)
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (date, time)):
        return v.isoformat()
    return str(v).strip()


def norm_phone(v) -> str | None:
    """Normalise a phone number.

    Indian mobiles (with optional +91 / 91 / 0 / 0091 prefix, spaces or hyphens)
    become the last 10 digits (``[6-9]\\d{9}``). Anything else is returned as given
    with whitespace removed (short codes, SMS headers, foreign numbers).
    Returns None for empty input.
    """
    s = cell_str(v)
    if not s:
        return None
    compact = re.sub(r"[\s\-().]", "", s)
    if re.fullmatch(r"\+?\d+", compact):
        d = compact.lstrip("+")
        ok_len = (
            len(d) == 10
            or (len(d) == 11 and d.startswith("0"))
            or (len(d) == 12 and d.startswith("91"))
            or (len(d) == 13 and d.startswith("091"))
            or (len(d) == 14 and d.startswith("0091"))
        )
        if ok_len and re.fullmatch(r"[6-9]\d{9}", d[-10:]):
            return d[-10:]
    return re.sub(r"\s+", "", s)


def norm_digits(v) -> str | None:
    """Digits-only identifier (IMEI, IMSI, ICCID, account number); None when empty."""
    s = cell_str(v)
    if not s:
        return None
    d = re.sub(r"\D", "", s)
    return d or None


def norm_account(v) -> str | None:
    """Bank account numbers: digits only when numeric, else upper-cased stripped text."""
    s = cell_str(v)
    if not s:
        return None
    d = re.sub(r"[\s\-]", "", s)
    return d.upper() or None


def parse_decimal(v) -> Decimal | None:
    """Parse an amount such as ``1,00,000.00``, ``Rs. 4,500``, ``(250.00)`` or ``500.00 Dr``.

    Returns None for blank input; raises ValueError for non-numeric text.
    """
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(f"non-numeric amount {v!r}")
    if isinstance(v, (int, float, Decimal)):
        d = Decimal(str(v))
        if not d.is_finite():
            raise ValueError(f"non-numeric amount {v!r}")
        return d
    s = str(v).strip()
    if not s or s in {"-", "--", "NIL", "nil"}:
        return None
    t = re.sub(r"(?i)(₹|rs\.?|inr)", "", s)
    t = t.replace(",", "").replace(" ", "")
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    m = re.fullmatch(r"(?i)([+-]?\d*\.?\d+)(dr|cr|d|c)?\.?", t)
    if not m:
        raise ValueError(f"non-numeric amount {s!r}")
    try:
        d = Decimal(m.group(1))
    except InvalidOperation as exc:  # pragma: no cover - guarded by regex
        raise ValueError(f"non-numeric amount {s!r}") from exc
    if neg:
        d = -d
    return d


def amount_flag(v) -> str | None:
    """Return 'DR' or 'CR' when an amount/balance string carries a Dr/Cr suffix."""
    m = re.search(r"(?i)\b(dr|cr)\.?\s*$", str(v).strip()) if isinstance(v, str) else None
    return m.group(1).upper() if m else None


def parse_int(v) -> int | None:
    """Parse an integer cell (ports, seconds, bytes). None if blank; ValueError if invalid."""
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(f"non-numeric value {v!r}")
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    if re.fullmatch(r"\d+:\d{2}:\d{2}", s):
        h, m, sec = (int(x) for x in s.split(":"))
        return h * 3600 + m * 60 + sec
    if re.fullmatch(r"[+-]?\d+(\.0+)?", s):
        return int(float(s))
    raise ValueError(f"non-numeric value {s!r}")


def parse_float(v) -> float | None:
    """Parse a float cell (lat/lon); None if blank or not numeric."""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


@lru_cache(maxsize=65536)
def _strptime(s: str, fmt: str) -> datetime | None:
    try:
        return datetime.strptime(s, fmt)
    except ValueError:
        return None


def _excel_serial(v: float) -> datetime | None:
    if 20000 <= v <= 80000:
        return _EXCEL_EPOCH + timedelta(days=float(v))
    return None


def parse_datetime(v, formats: tuple[str, ...], min_year: int = 1900, max_year: int = 2100):
    """Parse a date or date-time value using ``formats`` (strptime patterns).

    Returns ``(datetime, matched_format_or_None)``; the format is None for native
    datetime/serial cells. Raises ValueError when nothing matches or the year is
    outside ``[min_year, max_year]``.
    """
    dt: datetime | None = None
    fmt_used: str | None = None
    if isinstance(v, datetime):
        dt = v
    elif isinstance(v, date):
        dt = datetime(v.year, v.month, v.day)
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        dt = _excel_serial(float(v))
    else:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("empty date")
        for fmt in formats:
            dt = _strptime(s, fmt)
            if dt is not None:
                fmt_used = fmt
                break
    if dt is None:
        raise ValueError(f"invalid date {cell_str(v)!r}")
    if not (min_year <= dt.year <= max_year):
        raise ValueError(f"date out of range {cell_str(v)!r}")
    return dt, fmt_used


def parse_time(v, formats: tuple[str, ...]) -> time | None:
    """Parse a time-of-day cell; None when blank, ValueError when unparsable."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.time().replace(microsecond=0)
    if isinstance(v, time):
        return v.replace(microsecond=0)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if 0 <= v < 1:
            secs = int(round(v * 86400))
            return (datetime.min + timedelta(seconds=secs)).time()
        raise ValueError(f"invalid time {v!r}")
    s = str(v).strip()
    if not s:
        return None
    for fmt in formats:
        dt = _strptime(s, fmt)
        if dt is not None:
            return dt.time()
    raise ValueError(f"invalid time {s!r}")


def norm_key(s) -> str:
    """Header/alias comparison key: lower-case alphanumerics only."""
    return re.sub(r"[^a-z0-9]+", "", cell_str(s).lower())
