"""Answer verifier (FR-15.4): every phone, IMEI, account, amount, date, time and count in an answer must be present
in the union of the tool `facts`. Names and prose are not checked; numbers are.

``verify(answer_text, tool_results, extra_facts=()) -> {"checked": n, "passed": n, "failed": [{"kind","value"}]}``
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from .lang import to_ascii_digits
from .router import MONTHS

_MARK = re.compile(r"\[\d+(?:\s*[,\-–]\s*\d+)*\]")
_NUM_FACT = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")
_ISO = re.compile(r"(?<![\d-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d-])")
_DMY = re.compile(r"(?<![\d./-])(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?![\d])")
_MON = "|".join(sorted((m for m in MONTHS if m.isascii()), key=len, reverse=True))
_DMON = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?(?:\s*,?\s*(\d{{4}}))?(?![a-z\d])", re.I)
_TIME = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2})(?::(\d{2}))?(?!\d|:\d)")
_AMPM = re.compile(r"(?<![\d:.])(\d{1,2})\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", re.I)
_TAMIL_HOUR = re.compile(r"(?<![\d:.])(\d{1,2})\s*மணி")
_IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_LAKH = r"lakhs?|lacs?|லட்சம்|லட்சங்கள்|லட்ச"
_CRORE = r"crores?|கோடி"
_AMT_SYM = re.compile(rf"(?:₹|(?<![a-z])(?:rs\.?|inr)|ரூ\.?|ரூபாய்)\s*(\d[\d,]*(?:\.\d+)?)\s*({_LAKH}|{_CRORE}|thousand|k(?![a-z]))?", re.I)
_AMT_WORD = re.compile(rf"(?<![\w.,])(\d[\d,]*(?:\.\d+)?)\s*({_LAKH}|{_CRORE}|rupees|ரூபாய்)", re.I)
_IDENT = re.compile(r"(?<![\d.])\d{9,}(?!\d)")
_PHONE_SPACED = re.compile(r"(?<![\d])(?:\+?91[ -]?)?[6-9]\d{4}[ -]\d{5}(?!\d)")
_REF = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*[A-Za-z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{8,}(?![A-Za-z0-9])")
_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _dec(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", "")).normalize()
    except InvalidOperation:
        return None


def _mkdate(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _hhmm(h: str, m: str, s: str | None = None) -> str:
    return f"{int(h):02d}:{m}" + (f":{s}" if s is not None else "")


class FactIndex:
    """Normalised lookup structures built from tool facts."""

    def __init__(self, facts: list[str]):
        self.numbers: set[Decimal] = set()
        self.idents: set[str] = set()
        self.dates: set[date] = set()
        self.times: set[str] = set()
        self.ips: set[str] = set()
        self.refs: set[str] = set()
        for f in facts:
            f = to_ascii_digits(str(f)).strip()
            if not f:
                continue
            if _NUM_FACT.match(f):
                d = _dec(f)
                if d is not None:
                    self.numbers.add(d)
                if re.fullmatch(r"\d{9,}", f):
                    self.idents.add(f)
            for m in _ISO.finditer(f):
                d = _mkdate(int(m[1]), int(m[2]), int(m[3]))
                if d:
                    self.dates.add(d)
            for m in _DMY.finditer(f):
                d = _mkdate(int(m[3]), int(m[2]), int(m[1]))
                if d:
                    self.dates.add(d)
            for m in _TIME.finditer(f):
                self.times.add(_hhmm(m[1], m[2], m[3]))
                self.times.add(_hhmm(m[1], m[2]))
            if _IP.fullmatch(f):
                self.ips.add(f)
            for m in re.finditer(r"\d{9,}", f):
                self.idents.add(m.group(0))
            for tok in re.findall(r"[A-Za-z0-9]{8,}", f):
                self.refs.add(tok.upper())


def verify(answer_text: str, tool_results: list[dict], extra_facts: list[str] | tuple = ()) -> dict:
    """Check every number-like literal of `answer_text` against the facts of `tool_results`."""
    facts: list[str] = list(extra_facts)
    for r in tool_results:
        facts.extend(r.get("facts", []))
    idx = FactIndex(facts)
    text = _MARK.sub(" ", to_ascii_digits(answer_text))
    checked: list[tuple[str, str, bool]] = []

    def mask(m: re.Match) -> str:
        return " " * (m.end() - m.start())

    def scan(rx: re.Pattern, fn) -> None:
        nonlocal text
        for m in list(rx.finditer(text)):
            fn(m)
        text = rx.sub(mask, text)

    def add(kind: str, value: str, ok: bool) -> None:
        checked.append((kind, value, ok))

    def do_ip(m):
        add("ip", m.group(0), m.group(0) in idx.ips)

    scan(_IP, do_ip)

    def do_date(m, order):
        y, mo, d = (int(m[1]), int(m[2]), int(m[3])) if order == "ymd" else (int(m[3]), int(m[2]), int(m[1]))
        dt = _mkdate(y, mo, d)
        add("date", m.group(0), bool(dt and dt in idx.dates))

    scan(_ISO, lambda m: do_date(m, "ymd"))
    scan(_DMY, lambda m: do_date(m, "dmy"))

    def do_dmon(m):
        mo = MONTHS.get(m[2].lower())
        ok = False
        if mo:
            if m[3]:
                dt = _mkdate(int(m[3]), mo, int(m[1]))
                ok = bool(dt and dt in idx.dates)
            else:
                ok = any(d.month == mo and d.day == int(m[1]) for d in idx.dates)
        add("date", m.group(0), ok)

    scan(_DMON, do_dmon)

    def do_time(m):
        v = _hhmm(m[1], m[2], m[3])
        add("time", m.group(0), v in idx.times)

    scan(_TIME, do_time)

    def do_ampm(m):
        h = int(m[1]) % 12 + (12 if m[2].lower().startswith("p") else 0)
        v = f"{h:02d}:00"
        add("time", m.group(0), v in idx.times or Decimal(int(m[1])) in idx.numbers)

    scan(_AMPM, do_ampm)
    scan(_TAMIL_HOUR, lambda m: add("time", m.group(0), f"{int(m[1]):02d}:00" in idx.times or Decimal(int(m[1])) in idx.numbers))

    def amount(m, unit_group=2):
        d = _dec(m[1])
        unit = (m[unit_group] or "").lower() if m.lastindex and m.lastindex >= unit_group else ""
        if d is None:
            return
        if re.fullmatch(_LAKH, unit):
            d *= 100000
        elif re.fullmatch(_CRORE, unit):
            d *= 10000000
        elif unit in ("thousand", "k"):
            d *= 1000
        add("amount", m.group(0).strip(), d.normalize() in idx.numbers)

    scan(_AMT_SYM, amount)
    scan(_AMT_WORD, amount)

    def do_phone_spaced(m):
        digits = re.sub(r"\D", "", m.group(0))
        add("phone", m.group(0), digits in idx.idents or digits[-10:] in idx.idents)

    scan(_PHONE_SPACED, do_phone_spaced)

    def do_ident(m):
        v = m.group(0)
        kind = "imei" if len(v) == 15 else "phone" if len(v) == 10 else "account"
        ok = v in idx.idents or (len(v) in (11, 12, 13) and v[-10:] in idx.idents and v[:-10] in ("91", "0", "091"))
        add(kind, v, ok)

    scan(_IDENT, do_ident)
    scan(_REF, lambda m: add("reference", m.group(0), m.group(0).upper() in idx.refs))

    def do_num(m):
        s = m.group(0).rstrip(",")
        d = _dec(s)
        add("count", s, d is not None and d in idx.numbers)

    scan(_NUM, do_num)

    failed = [{"kind": k, "value": v} for k, v, ok in checked if not ok]
    seen, uniq = set(), []
    for f in failed:
        key = (f["kind"], f["value"])
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return {"checked": len(checked), "passed": len(checked) - len(failed), "failed": uniq}
