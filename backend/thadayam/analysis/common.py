"""Shared helpers for the deterministic analysis tools.

Conventions
-----------
* Rows returned by tools hold only JSON-friendly values: timestamps as
  ``"YYYY-MM-DD HH:MM:SS"`` strings, money as 2-decimal strings, counts as ints.
* ``facts`` is derived automatically from every literal in params, summary and rows,
  so the answer layer can only state values that really came out of SQL/Python.
* Every row carries ``_cite`` (and ``_cites`` when it rests on several source rows).
"""
from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Callable

ToolResult = dict

INDICATOR_NOTE_EN = ("Indicator only. These are patterns for the Investigating Officer to verify, "
                     "not a conclusion of guilt.")
INDICATOR_NOTE_TA = ("இது ஒரு குறிகாட்டி மட்டுமே. விசாரணை அதிகாரி சரிபார்க்க வேண்டிய முறைமை; "
                     "குற்றம் உறுதிசெய்யப்பட்டது என்று பொருள் அல்ல.")

# Tamil Nadu districts, used to read a district out of a tower or CAF address.
TN_DISTRICTS = [
    "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore", "Dharmapuri", "Dindigul",
    "Erode", "Kallakurichi", "Kancheepuram", "Kanchipuram", "Kanyakumari", "Karur", "Krishnagiri",
    "Madurai", "Mayiladuthurai", "Nagapattinam", "Namakkal", "Nilgiris", "Perambalur",
    "Pudukkottai", "Ramanathapuram", "Ranipet", "Salem", "Sivaganga", "Tenkasi", "Thanjavur",
    "Theni", "Thoothukudi", "Tiruchirappalli", "Trichy", "Tirunelveli", "Tirupathur", "Tiruppur",
    "Tirupur", "Tiruvallur", "Tiruvannamalai", "Tiruvarur", "Vellore", "Viluppuram", "Villupuram",
    "Virudhunagar",
]
_DIST_CANON = {"Tirupur": "Tiruppur", "Trichy": "Tiruchirappalli", "Kanchipuram": "Kancheepuram",
               "Villupuram": "Viluppuram"}
_DIST_RE = re.compile(r"\b(" + "|".join(sorted(TN_DISTRICTS, key=len, reverse=True)) + r")\b", re.I)


def district_of(text: str | None) -> str | None:
    """Return the Tamil Nadu district named in an address string, if any (last mention wins)."""
    if not text:
        return None
    found = _DIST_RE.findall(text)
    if not found:
        return None
    name = found[-1].title()
    return _DIST_CANON.get(name, name)


# ----------------------------------------------------------------------------- formatting
def inr(value: Any) -> str:
    """Indian digit grouping: 3800000 -> '38,00,000'; fractions kept only when non-zero."""
    d = Decimal(str(value)).quantize(Decimal("0.01"))
    neg = d < 0
    ip, fp = f"{abs(d):.2f}".split(".")
    if len(ip) > 3:
        head, tail = ip[:-3], ip[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        ip = ",".join(groups + [tail])
    return ("-" if neg else "") + ip + ("" if fp == "00" else "." + fp)


def money(value: Any) -> str:
    """Canonical 2-decimal money string used in rows."""
    return f"{Decimal(str(value)).quantize(Decimal('0.01')):.2f}"


def human_duration(minutes: float | int) -> dict:
    """Readable unit for a duration given in minutes: {"value", "unit": "minutes"|"hours"|"days"}.

    Under 3 hours stays in minutes, under 2 days in hours, otherwise days (one decimal). The value is returned as a
    number so it becomes a tool fact and the verifier accepts it in the answer.
    """
    m = float(minutes)
    if m < 180:
        v, unit = m, "minutes"
    elif m < 48 * 60:
        v, unit = m / 60, "hours"
    else:
        v, unit = m / 1440, "days"
    v = round(v, 1)
    return {"value": int(v) if v == int(v) else v, "unit": unit}


def ts_str(v: datetime | None) -> str | None:
    return v.strftime("%Y-%m-%d %H:%M:%S") if v else None


def date_str(v: date | None) -> str | None:
    return v.isoformat() if v else None


def dmy(v: date | str) -> str:
    d = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    return d.strftime("%d-%m-%Y")


def norm_phone(v: Any) -> str:
    """Indian mobile -> last 10 digits; anything else stripped of spaces."""
    s = re.sub(r"[\s\-()]", "", str(v or ""))
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 10 and re.fullmatch(r"[6-9]\d{9}", digits[-10:]) and (len(digits) == 10 or digits[:-10] in ("91", "0", "091")):
        return digits[-10:]
    return s.lstrip("+") if s.startswith("+") else s


def to_date(v: Any) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    return date.fromisoformat(s[:10])


def to_time(v: Any) -> time | None:
    if v in (None, ""):
        return None
    if isinstance(v, time):
        return v
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(v).strip())
    if not m:
        raise ValueError(f"bad time {v!r}")
    return time(int(m[1]) % 24, int(m[2]), int(m[3] or 0))


# ----------------------------------------------------------------------------- facts
_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")
_AMT_RE = re.compile(r"^-?\d+\.\d{2}$")
_IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


class Facts:
    """Ordered, de-duplicated set of literal strings the answer may state."""

    def __init__(self) -> None:
        self._items: dict[str, None] = {}

    def add(self, *vals: Any) -> None:
        for v in vals:
            if v is None:
                continue
            s = str(v).strip()
            if s:
                self._items.setdefault(s)

    def amount(self, v: Any) -> None:
        d = Decimal(str(v)).quantize(Decimal("0.01"))
        self.add(f"{d:.2f}", inr(d), inr(d) if d == d.to_integral() else None)
        if d == d.to_integral():
            self.add(f"{d:.0f}", f"{inr(d)}.00")
        else:
            self.add(inr(d))

    def count(self, n: int) -> None:
        self.add(str(n))
        if abs(n) >= 1000:
            self.add(inr(n))

    def date(self, d: date) -> None:
        self.add(d.isoformat(), d.strftime("%d-%m-%Y"))

    def ts_parts(self, y, mo, d, h, mi, s) -> None:
        self.add(f"{y}-{mo}-{d}", f"{d}-{mo}-{y}", f"{h}:{mi}")
        if s is not None:
            self.add(f"{h}:{mi}:{s}")

    def value(self, v: Any) -> None:
        """Add one literal, expanding it into every normalised spelling."""
        if v is None or isinstance(v, bool):
            return
        if isinstance(v, datetime):
            self.value(v.strftime("%Y-%m-%d %H:%M:%S"))
        elif isinstance(v, date):
            self.date(v)
        elif isinstance(v, time):
            self.add(v.strftime("%H:%M"), v.strftime("%H:%M:%S"))
        elif isinstance(v, Decimal):
            self.amount(v)
        elif isinstance(v, int):
            self.count(v)
        elif isinstance(v, float):
            self.add(f"{v:g}", f"{v:.1f}", f"{v:.2f}")
        elif isinstance(v, str):
            self._string(v.strip())
        elif isinstance(v, dict):
            for k, x in v.items():
                if not str(k).startswith("_"):
                    self.value(x)
        elif isinstance(v, (list, tuple, set)):
            for x in v:
                self.value(x)

    def _string(self, s: str) -> None:
        if not s:
            return
        self.add(s)
        m = _TS_RE.match(s)
        if m:
            self.ts_parts(*m.groups())
            return
        if _DATE_RE.match(s):
            y, mo, d = s.split("-")
            self.add(f"{d}-{mo}-{y}")
            return
        m = _TIME_RE.match(s)
        if m:
            self.add(f"{m[1]}:{m[2]}")
            return
        if _AMT_RE.match(s):
            self.amount(s)
            return
        if _IP_RE.match(s):
            return
        if re.fullmatch(r"\d+", s):
            return
        for tok in re.findall(r"\d+(?:\.\d+)?", s):  # numbers embedded in names / addresses / ids
            self.add(tok)
        digits = re.sub(r"\D", "", s)
        if len(digits) >= 9 and len(digits) != len(s):
            self.add(digits)

    def as_list(self) -> list[str]:
        return list(self._items)


def collect_facts(*objs: Any) -> list[str]:
    f = Facts()
    for o in objs:
        f.value(o)
    return f.as_list()


def make_result(tool: str, params: dict, summary: dict, rows: list[dict],
                extra_facts: list[Any] | None = None) -> ToolResult:
    """Assemble a ToolResult; facts are derived from every literal in params/summary/rows."""
    summary.setdefault("found", bool(rows))
    f = Facts()
    f.value(params)
    f.value(summary)
    f.value(rows)
    f.count(len(rows))
    for x in extra_facts or []:
        f.value(x)
    return {"tool": tool, "params": params, "summary": summary, "rows": rows, "facts": f.as_list()}


def collect_cites(result: ToolResult) -> list[dict]:
    """Every citation attached to a tool result (rows and nested summary), de-duplicated."""
    seen: dict[tuple, dict] = {}

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("_cite", "_cite_other") and isinstance(v, dict):
                    seen.setdefault((v["table"], v["row_id"], len(v.get("row_ids") or ())), v)
                elif k == "_cites" and isinstance(v, list):
                    for c in v:
                        seen.setdefault((c["table"], c["row_id"], len(c.get("row_ids") or ())), c)
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    walk(result.get("rows"))
    walk(result.get("summary"))
    return list(seen.values())


# ----------------------------------------------------------------------------- citations
_CITE_SQL = {
    "cdr": "SELECT t.id, f.rel_path AS file, t.sheet, t.row_no, NULL::int AS page_no FROM cdr t JOIN evidence_files f ON f.id=t.file_id WHERE t.id = ANY(%s)",
    "ipdr": "SELECT t.id, f.rel_path AS file, t.sheet, t.row_no, NULL::int AS page_no FROM ipdr t JOIN evidence_files f ON f.id=t.file_id WHERE t.id = ANY(%s)",
    "caf": "SELECT t.id, f.rel_path AS file, t.sheet, t.row_no, t.page_no FROM caf t JOIN evidence_files f ON f.id=t.file_id WHERE t.id = ANY(%s)",
    "bank_txn": "SELECT t.id, f.rel_path AS file, t.sheet, t.row_no, t.page_no FROM bank_txn t JOIN evidence_files f ON f.id=t.file_id WHERE t.id = ANY(%s)",
}


def cites_for(conn, table: str, ids: list[int]) -> dict[int, dict]:
    """Build citations for rows of a source table: {row_id: Citation}."""
    if table not in _CITE_SQL or not ids:
        return {}
    out = {}
    for r in conn.execute(_CITE_SQL[table], (list({int(i) for i in ids}),)).fetchall():
        out[r["id"]] = {"table": table, "row_id": r["id"], "file": r["file"], "sheet": r["sheet"],
                        "row_no": r["row_no"], "page_no": r["page_no"]}
    return out


AGG_MAX_ROWS = 500   # an aggregate citation lists at most this many summed rows; larger totals stay uncited


def agg_cite(primary: dict, row_ids) -> dict:
    """Citation of a COMPUTED TOTAL (e.g. the sum of 30 transfers): one marker for the primary row, plus `row_ids`, the ids of every
    row that was summed, so the total can be re-added from the cited rows. Falls back to the plain citation for a single row or
    for more than AGG_MAX_ROWS rows (the total is then not backed by its citation)."""
    ids = sorted({int(i) for i in row_ids})
    if len(ids) < 2 or len(ids) > AGG_MAX_ROWS or int(primary["row_id"]) not in ids:
        return primary
    return {**primary, "row_ids": ids}


def cite_one(conn, table: str, row_id: int) -> dict | None:
    return cites_for(conn, table, [row_id]).get(int(row_id))


def q(conn, sql: str, params: tuple | list = ()) -> list[dict]:
    return conn.execute(sql, params).fetchall()


def setting_int(conn, key: str, default: int) -> int:
    from ..db import get_setting
    try:
        return int(get_setting(conn, key, str(default)))
    except ValueError:
        return default


def case_info(conn, case_id: int) -> dict | None:
    return conn.execute("SELECT * FROM cases WHERE id=%s", (case_id,)).fetchone()


# ----------------------------------------------------------------------------- registry
TOOLS: dict[str, tuple[Callable[..., ToolResult], dict, str]] = {}


def tool(name: str, description: str, props: dict[str, dict], required: list[str] | None = None):
    """Register ``fn(conn, case_id, **params) -> ToolResult`` with its JSON schema."""
    schema = {"type": "object", "properties": props, "required": required or []}

    def deco(fn):
        TOOLS[name] = (fn, schema, description)
        fn.tool_name = name
        return fn

    return deco


P_NUMBER = {"type": "string", "description": "10-digit mobile number"}
P_ACCOUNT = {"type": "string", "description": "bank account number"}
P_DATE = {"type": "string", "description": "date YYYY-MM-DD"}
P_TIME = {"type": "string", "description": "time of day HH:MM (24h)"}
P_LIMIT = {"type": "integer", "description": "maximum rows"}
