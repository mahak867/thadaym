"""Rule-based intent + entity extraction for Tamil, English and mixed questions.

``route(question, history, ctx) -> Plan``. The plan lists tool calls (name + params). Nothing here touches the
database except through the optional ``CaseContext`` used to type identifiers and anchor relative dates.

Relative dates ("last month", "கடந்த மாதம்") are resolved against the *latest date present in the case data*
(``ctx.max_date``): "last month" is the calendar month before the month of that date.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .context import CaseContext
from .lang import to_ascii_digits

# --------------------------------------------------------------------------- months
_MONTHS_EN = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
              "september": 9, "october": 10, "november": 11, "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4,
              "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTHS_TA = {"ஜனவரி": 1, "பிப்ரவரி": 2, "மார்ச்": 3, "ஏப்ரல்": 4, "மே": 5, "ஜூன்": 6, "ஜூலை": 7, "ஆகஸ்ட்": 8, "செப்டம்பர்": 9,
              "அக்டோபர்": 10, "நவம்பர்": 11, "டிசம்பர்": 12}
MONTHS = {**_MONTHS_EN, **_MONTHS_TA}
_MON_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_SPEC = r"[\s\-:,.–—]*"

# --------------------------------------------------------------------------- entities
IP_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
PHONE_SPACED_RE = re.compile(r"(?<![\d])(?:\+?91[ -]?)?([6-9]\d{4})[ -](\d{5})(?!\d)")
DIGITS_RE = re.compile(r"(?<![\dA-Za-z])\d{9,18}(?!\d)")
ACCOUNT_KW = re.compile(r"(account|a/c|acct|acc\.?\s*no|கணக்கு|கணக்கின்|கணக்கில்|kanakku|खाता)", re.I)
ACCOUNT_AFTER = re.compile(r"^\s*(?:'s|’s)?\s*(account|a/c|acct|acc\b|கணக்கு|கணக்கின்|kanakku)", re.I)
IMEI_KW = re.compile(r"(imei|handset|ஐஎம்இஐ|ஐ\.?எம்\.?இ\.?ஐ|சாதன)", re.I)


@dataclass
class Plan:
    """Routing decision for one question."""
    intent: str
    calls: list[dict] = field(default_factory=list)
    entities: dict = field(default_factory=dict)
    clarify: str | None = None          # a required slot that could not be filled ("number", "account")
    refuse: str | None = None           # "sensitive" | "document" | "unknown"
    from_history: list[str] = field(default_factory=list)
    date_note: dict | None = None       # {"label","start","end"} for relative dates, shown to the IO


def _mask(text: str, m: re.Match) -> str:
    return text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]


def extract_identifiers(text: str, ctx: CaseContext | None = None) -> dict:
    """phones, accounts, imeis, ips found in the text (order of appearance)."""
    t = to_ascii_digits(text)
    out = {"phones": [], "accounts": [], "imeis": [], "ips": []}
    for m in list(IP_RE.finditer(t)):
        out["ips"].append(m.group(0))
        t = _mask(t, m)
    for m in list(PHONE_SPACED_RE.finditer(t)):
        out["phones"].append(m.group(1) + m.group(2))
        t = _mask(t, m)
    found: list[tuple[int, str, str]] = []
    for m in DIGITS_RE.finditer(t):
        v = m.group(0)
        before = t[max(0, m.start() - 28):m.start()]
        after = t[m.end():m.end() + 14]
        kind = None
        if ctx:
            kind = ctx.identify(v)
        if kind is None and ACCOUNT_AFTER.search(after) and len(v) != 15:
            kind = "ACCOUNT"   # "<number> account summary": the word after the number names it
        if kind is None:
            if len(v) == 15:
                kind = "ACCOUNT" if ((ACCOUNT_KW.search(before) or ACCOUNT_AFTER.search(after)) and not IMEI_KW.search(before)) else "IMEI"
            elif len(v) == 10 and v[0] in "6789":
                kind = "ACCOUNT" if (ACCOUNT_KW.search(before) and not re.search(r"(phone|mobile|number|எண்|நம்பர்)\s*$", before, re.I)) else "PHONE"
            elif len(v) == 12 and v.startswith("91") and v[2] in "6789" and not ACCOUNT_KW.search(before):
                kind, v = "PHONE", v[2:]
            elif len(v) == 11 and v.startswith("0") and v[1] in "6789" and not ACCOUNT_KW.search(before):
                kind, v = "PHONE", v[1:]
            else:
                kind = "ACCOUNT"
        if kind == "ACCOUNT" and ACCOUNT_KW.search(before) is None and len(v) == 10 and v[0] in "6789" and ctx and v in ctx.targets:
            kind = "PHONE"
        found.append((m.start(), kind, v))
    for _, kind, v in sorted(found):
        key = {"PHONE": "phones", "ACCOUNT": "accounts", "IMEI": "imeis"}[kind]
        out[key].append(v)
    for k in out:
        out[k] = list(dict.fromkeys(out[k]))
    return out


# --------------------------------------------------------------------------- dates
def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _month_range(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def extract_dates(text: str, ctx: CaseContext | None, ref: date | None = None) -> dict:
    """Absolute and relative dates. Returns {"days": [date], "range": (start,end)|None, "note": dict|None}."""
    t = to_ascii_digits(text).lower()
    ref = ref or (ctx.max_date if ctx and ctx.max_date else None)
    year_hint = ref.year if ref else date.today().year
    days: list[date] = []
    months: list[tuple[date, date]] = []
    taken: list[tuple[int, int]] = []

    def free(m: re.Match) -> bool:
        return not any(a < m.end() and m.start() < b for a, b in taken)

    def take(m: re.Match) -> None:
        taken.append((m.start(), m.end()))

    for m in re.finditer(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", t):
        d = _mk(int(m[1]), int(m[2]), int(m[3]))
        if d and free(m):
            days.append(d); take(m)
    for m in re.finditer(r"(?<![\d.])(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?![\d.])", t):
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        d = _mk(y, int(m[2]), int(m[1]))
        if d and free(m):
            days.append(d); take(m)
    ordinal = r"(?:st|nd|rd|th)?"
    for m in re.finditer(rf"(?<!\d)(\d{{1,2}}){ordinal}\s*(?:of\s+)?({_MON_ALT})(?![a-z])\.?(?:\s*,?\s*(\d{{4}}))?", t):
        if m[2] == "may" and not (m[3] or re.search(r"\d", t[max(0, m.start() - 1):m.start() + 1])):
            continue
        d = _mk(int(m[3] or year_hint), MONTHS[m[2]], int(m[1]))
        if d and free(m):
            days.append(d); take(m)
    for m in re.finditer(rf"(?<![a-z])({_MON_ALT})(?![a-z])\.?\s*(\d{{1,2}}){ordinal}(?!\d)(?:\s*,?\s*(\d{{4}}))?", t):
        d = _mk(int(m[3] or year_hint), MONTHS[m[1]], int(m[2]))
        if d and free(m):
            days.append(d); take(m)
    for m in re.finditer(rf"(?<![a-z])({_MON_ALT})(?![a-z])\s*(\d{{4}})", t):
        if free(m):
            months.append(_month_range(int(m[2]), MONTHS[m[1]])); take(m)
    # day-month without a year: "09-03", "9/3" (zero-padded with a dash, or any digits with a slash); never a time range
    for m in re.finditer(r"(?<![\d:./-])(0[1-9]|[12]\d|3[01]|[1-9])([-/])(0[1-9]|1[0-2]|[1-9])(?![\d:./-])(?!\s*(?:am|pm|a\.m|p\.m|hrs|hours|மணி|at night|in the night|night|iravu|இரவு))", t):
        if m[2] == "-" and not (len(m[1]) == 2 and len(m[3]) == 2):
            continue
        d = _mk(year_hint, int(m[3]), int(m[1]))
        if d and free(m):
            days.append(d); take(m)
    for m in re.finditer(rf"(?:\b(?:in|during|of|for|within)\s+({'|'.join(_MONTHS_EN)})\b(?!\s*\d)|({'|'.join(_MONTHS_TA)})\s*மாத)", t):
        name = m[1] or m[2]
        if free(m):
            months.append(_month_range(year_hint, MONTHS[name])); take(m)
    note = None
    if ref:
        rel = _relative(t, ref)
        if rel:
            note = rel
    rng = None
    if note:
        rng = (note["start"], note["end"])
    elif months and not days:
        rng = (months[0][0], months[-1][1])
    elif len(days) >= 2 and re.search(r"\bto\b|\bbetween\b|\bfrom\b|\band\b|-|முதல்|வரை|இடையில்|இருந்து|till|until|mudhal|varai", t):
        rng = (min(days), max(days))
    return {"days": days, "range": rng, "note": note, "months": months}


def _relative(t: str, ref: date) -> dict | None:
    if re.search(r"last month|previous month|prior month|கடந்த மாதம்|சென்ற மாதம்|முந்தைய மாதம்|போன மாதம்|kadantha maadham|last maadham", t):
        y, m = (ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12)
        a, b = _month_range(y, m)
        return {"label": "last month", "start": a, "end": b}
    if re.search(r"this month|current month|இந்த மாதம்|இம்மாதம்|intha maadham", t):
        a, b = _month_range(ref.year, ref.month)
        return {"label": "this month", "start": a, "end": min(b, ref)}
    m = re.search(r"(?:last|past|previous)\s+(\d{1,3})\s+days|கடந்த\s+(\d{1,3})\s+நாட்க", t)
    if m:
        n = int(m[1] or m[2])
        return {"label": f"last {n} days", "start": ref - timedelta(days=n - 1), "end": ref}
    if re.search(r"last week|previous week|past week|கடந்த வாரம்|சென்ற வாரம்|போன வாரம்", t):
        return {"label": "last week", "start": ref - timedelta(days=6), "end": ref}
    if re.search(r"yesterday|நேற்று|netru|nethu", t):
        d = ref - timedelta(days=1)
        return {"label": "yesterday", "start": d, "end": d}
    if re.search(r"\btoday\b|இன்று|indru|inniku", t):
        return {"label": "today", "start": ref, "end": ref}
    return None


# --------------------------------------------------------------------------- times
_P_NIGHT = r"இரவு|night|midnight|நள்ளிரவு|iravu|raathiri|overnight"
_P_EARLY = r"அதிகாலை|early morning|காலை|morning|kaalai"
_P_NOON = r"மதியம்|பிற்பகல்|afternoon|noon"
_P_EVE = r"மாலை|evening|maalai"
_PERIOD = rf"(?:{_P_NIGHT}|{_P_EARLY}|{_P_NOON}|{_P_EVE})"


def _period_kind(word: str | None) -> str | None:
    if not word:
        return None
    for kind, pat in (("night", _P_NIGHT), ("early", _P_EARLY), ("noon", _P_NOON), ("eve", _P_EVE)):
        if re.fullmatch(pat, word):
            return kind
    return None


def _to24(h: int, ampm: str | None, period: str | None) -> int:
    if h > 12:
        return h % 24
    if ampm:
        a = ampm.replace(".", "")
        return (h % 12) + (12 if a == "pm" else 0)
    if period == "night":
        return 0 if h == 12 else (h if h <= 5 else h + 12)
    if period == "early":
        return h % 12
    if period == "noon":
        return 12 if h == 12 else (h + 12 if h <= 6 else h)
    if period == "eve":
        return h + 12 if h < 12 else h
    return h


def extract_times(text: str) -> tuple[str, str] | None:
    """Time-of-day window as ("HH:MM","HH:MM"), from '2 am to 4 am', '23:00-02:00', 'இரவு 2 மணி முதல் 4 மணி வரை'."""
    t = to_ascii_digits(text).lower()
    t = re.sub(r"\d{9,}|(?:\d{1,3}\.){3}\d{1,3}|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", " ", t)
    night_ctx = "night" if re.search(_P_NIGHT, t) else None
    ap = r"(a\.?m\.?|p\.?m\.?)"
    sep = r"(?:to|till|until|upto|up to|and|-|–|—|முதல்|mudhal|\s)\s*"

    def fmt(h: int, m: int) -> str:
        return f"{h % 24:02d}:{m:02d}"

    m = re.search(r"(?<![\d:])(\d{1,2}):(\d{2})\s*(?:to|till|until|-|–|—|and|முதல்)\s*(\d{1,2}):(\d{2})(?![\d:])", t)
    if m:
        return fmt(int(m[1]), int(m[2])), fmt(int(m[3]), int(m[4]))
    m = re.search(rf"(?<![\d:])(\d{{1,2}})(?::(\d{{2}}))?\s*{ap}?\s*(?:to|till|until|upto|up to|and|-|–|—)\s*(\d{{1,2}})(?::(\d{{2}}))?\s*{ap}(?![a-z])", t)
    if m:
        a2 = m[6]
        a1 = m[3] or a2
        return fmt(_to24(int(m[1]), a1, None), int(m[2] or 0)), fmt(_to24(int(m[4]), a2, None), int(m[5] or 0))
    m = re.search(rf"between\s+(\d{{1,2}})(?::(\d{{2}}))?\s*{ap}?\s*(?:and|&)\s*(\d{{1,2}})(?::(\d{{2}}))?\s*{ap}?(?![a-z\d])", t)
    if m and not (m[3] or m[6] or night_ctx or re.match(r"\s*(hrs|hours|o'clock)", t[m.end():])):
        m = None
    if m:
        a1, a2 = m[3], m[6]
        a1 = a1 or a2
        a2 = a2 or a1
        return fmt(_to24(int(m[1]), a1, night_ctx), int(m[2] or 0)), fmt(_to24(int(m[4]), a2, night_ctx), int(m[5] or 0))
    m = re.search(rf"(?:({_PERIOD})\s*)?(\d{{1,2}})(?::(\d{{2}}))?\s*(?:மணி|mani|manikku|மணிக்கு)\w*\s*{sep}(?:({_PERIOD})\s*)?(\d{{1,2}})(?::(\d{{2}}))?\s*(?:மணி|mani)", t)
    if m:
        p1 = _period_kind(m[1]) or _period_kind(m[4]) or night_ctx
        p2 = _period_kind(m[4]) or p1
        return fmt(_to24(int(m[2]), None, p1), int(m[3] or 0)), fmt(_to24(int(m[5]), None, p2), int(m[6] or 0))
    m = re.search(rf"(?:({_PERIOD})\s*)?(\d{{1,2}})\s*(?:மணிக்கும்|manikkum)\s*(\d{{1,2}})\s*(?:மணிக்கும்|manikkum)\s*(?:இடையில்|இடையே|idaiyil)", t)
    if m:
        p = _period_kind(m[1]) or night_ctx
        return fmt(_to24(int(m[2]), None, p), 0), fmt(_to24(int(m[3]), None, p), 0)
    m = re.search(r"(?<![\d:/.-])(\d{1,2})\s*(?:to|-|–)\s*(\d{1,2})\s*(?:at night|in the night|night|overnight)", t)
    if m:
        return fmt(_to24(int(m[1]), None, "night"), 0), fmt(_to24(int(m[2]), None, "night"), 0)
    return None


# --------------------------------------------------------------------------- amounts / numbers
_LAKH = r"(?:lakhs?|lacs?|லட்சம்|லட்சங்கள்|லட்ச)"
_CRORE = r"(?:crores?|கோடி)"


_LOOSE_AMT = re.compile(r"(?<![\d.,/:-])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d{5,8})(?![\d,]*\d|\.\d|[/:-]\d)")


def parse_amount(text: str, loose: bool = False) -> list[tuple[int, float]]:
    """All rupee amounts in text as (position, value); understands lakh/crore words and Indian commas.

    ``loose`` also accepts a bare number written like an amount (5,55,000 or 555000) when no currency word is given."""
    t = to_ascii_digits(text).lower()
    out = []
    for m in re.finditer(rf"(?:₹|rs\.?|inr|ரூ\.?|ரூபாய்)?\s*(\d[\d,]*(?:\.\d+)?)\s*({_LAKH}|{_CRORE}|k\b|thousand|ஆயிரம்)?", t):
        raw = m[1].replace(",", "")
        if not raw or raw == ".":
            continue
        has_cur = bool(re.match(r"\s*(₹|rs|inr|ரூ|ரூபாய்)", m[0]))
        unit = m[2]
        if not has_cur and not unit:
            continue
        v = float(raw)
        if unit:
            v *= 1e5 if re.fullmatch(_LAKH, unit) else 1e7 if re.fullmatch(_CRORE, unit) else 1e3
        out.append((m.start(), round(v, 2)))
    if loose and not out:
        masked = DIGITS_RE.sub(lambda m: " " * len(m.group(0)), IP_RE.sub(lambda m: " " * len(m.group(0)), t))
        masked = re.sub(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", lambda m: " " * len(m.group(0)), masked)
        for m in _LOOSE_AMT.finditer(masked):
            out.append((m.start(), round(float(m.group(1).replace(",", "")), 2)))
    return out


# --------------------------------------------------------------------------- intent rules
def _re(p: str) -> re.Pattern:
    return re.compile(p, re.I)


R_LEGAL = _re(r"legal|sections?\b|provisions?|\bbns\b|\bipc\b|\bbnss\b|\bbsa\b|pmla|it act|66d|66c|\bact\b.*(apply|applicable)|சட்ட|பிரிவு|பிரிவுகள|சட்டப்பிரிவு|sattam|pirivu")
R_NEXT = _re(r"what (should|do) (we|i) do next|what next|next steps?|what('s| is) next|suggest|recommend|further (action|steps)|follow[- ]?up (action|step)|gaps?\b|what (else|more) (should|can) (we|i)|அடுத்து (என்ன|செய்ய)|அடுத்த (படி|நடவடிக்கை)|பரிந்துரை|ஆலோசனை|என்ன செய்ய வேண்டும்|next enna|adutha step|enna seiyalam")
R_SUMMARY = _re(r"(summary|summari[sz]e|overview|brief|snapshot) (of )?(the )?(this )?(case|investigation)|case (summary|overview|brief|status)|give me (a|the) summary$|வழக்கு (சுருக்கம்|கண்ணோட்டம்|நிலை)|வழக்கின் சுருக்கம்|வழக்கைச் சுருக்க|சுருக்கமாக (சொல்|கூறு)|case summary|case oru summary")
R_OVERVIEW = _re(r"what (data|records|files|evidence)|which (data|records|files)|data (is )?available|available (data|records)|what do we have|what('s| is) (in|available in) (the )?case|என்ன (தரவு|பதிவு|கோப்பு)|உள்ள (தரவு|பதிவு)கள்|தரவுகள் என்ன|என்னென்ன (தரவு|பதிவு|கோப்பு)|enna data|data irukku")
R_TRAIL = _re(r"money trail|(money|funds?|amount|cash) (finally |ultimately )?(end(ed)? up|land(ed)?|reach(ed)?)|which accounts? (first |then |later )?(received|got) (the )?(victim'?s? )?(money|funds?)|பணம்.{0,30}(எங்கெங்கு|எங்கெங்கே)|(எங்கெங்கு|எங்கெங்கே).{0,20}(சென்ற|போன)|(பணம்|நிதி).{0,20}இறுதியில்|இறுதியில்.{0,25}(கணக்கு|பணம்)|trace (the )?(money|funds?|amount)|follow the (money|funds?)|where did (the )?(victim'?s'? |complainant'?s'? )?(money|funds?|amount|cash)|where (has|have) (the )?(victim'?s'? )?(money|funds?) gone|where (does|do) the (money|funds?)|(fund|money) (flow|movement|route|path)|flow of (funds?|money)|layering chain|mule chain|chain of (accounts|mules)|பணம் எங்கே|பணப்?\s?பாதை|பணம் (எங்கு|எந்த).*(சென்ற|போன)|பணத்தின் (வழி|ஓட்டம்|பாதை)|நிதி (ஓட்டம்|பாதை)|பணத்தை (தடம்|பின்தொடர்)|paisa enga|panam enga|money enga|panam (pona|poyirukku)|money (pona|poyirukku)")
R_RAPID = _re(r"rapid|how (long|quickly|fast|soon|much time).{0,50}(money|funds?|amount|credit).{0,40}(move|moved|forward|forwarded|transfer|transferred|withdraw|withdrawn|pass|passed|sent|debit|take|took)|time (taken|gap).{0,30}(credit|debit|forward|transfer)|எவ்வளவு (நேரத்தில்|விரைவில்).{0,40}(பணம்|மாற்ற|அனுப்ப)|immediately (withdrawn|debited|transferred|moved|sent|passed)|(withdrawn|debited|moved|transferred|forwarded) (out )?(immediately|quickly|within)|within (\d+ ?)?(minutes?|mins?|hour).*(withdraw|debit|transfer|moved|forward|out)|pass[- ]?through|credit(ed)?[, ]+(and )?then (debit|withdraw|transfer)|credit(ed)? and debit|quick(ly)? (withdraw|move|transfer)|layering|உடனே|உடனடியாக|சில நிமிடங்களில்|நிமிடங்களுக்குள்.*(எடுக்க|அனுப்ப|மாற்ற)|வரவு.*உடன்|udane|udanae|within (a few |few |\d+ |some )?(minutes?|mins?|hours?|seconds?)\b.{0,20}(of|after) (receiv|credit|getting|the credit|it)|(moved?|sent|passed|forwarded|transferred|withdr\w+|debited).{0,40}(within|in) (a few |few |\d+ |just )?(minutes?|mins?)|in[- ]and[- ]out|(receiv\w*|credit\w*|got|came in).{0,40}(and|then|,|;).{0,25}(immediately|instantly|straight away|right away|within|quickly|shortly|minutes)|(பெற்ற|வந்த|வரவு).{0,30}(சில )?நிமிட(ங்களில்|த்தில்|ங்களுக்குள்)|நிமிடங்களில்.{0,30}(வெளியே|அனுப்ப|மாற்ற|எடுக்க)|minutes? (la|le|ulla|kulla)|nimida\w*|nimisha\w*|vandha ?(udane|udan|dhum)|vandhadhum|vandhathum|konja ?(neram|nerathula)|udan\b")
R_ROUND = _re(r"round[- ]?(amount|figure|sum|number|value)|round[- ]off|cash[- ]?outs?|atm withdraw|வட்ட(மான)? (தொகை|எண்)|முழு (தொகை|எண்)|ஆயிரம்.*மடங்கு|ரவுண்ட்|round amount|repeated? (amounts?|payments?|transfers?|transactions?)|same amounts?|identical amounts?|just (under|below)|under (the )?(threshold|limit)|structur(ed|ing)|smurf\w*|ஒரே தொகை|அதே தொகை|திரும்பத் திரும்ப வரும் தொகை|(தொகை|தொகைகள்).{0,30}(திரும்பத் திரும்ப|மீண்டும் மீண்டும்)|(ஆயிரத்|ஆயிரம்|k\b|000).{0,25}(கொஞ்சம் குறைவ|குறைவான|கீழ்|கம்மி|kammi|kammiya|kuraivaana)|kammiya.{0,25}(amount|thogai)|(amount|thogai)s?.{0,25}(repeat|thirumba)|repeat aagudha")
R_NEAR = _re(r"match(ing|es)?\b.{0,25}(call|calls).{0,40}(transactions?|txns?|payments?|transfers?)|(call|calls).{0,30}(with|against|to|and) (the )?(bank )?(transactions?|txns?|payments?)|(பரிவர்த்தனை|பரிமாற்ற)\S*\s*(முன்|அருகில்|சமயம்|நேரத்தில்)|(call|calls|called|phone|phoned|rang).{0,60}(before|near|around|close to|prior to|just before|ahead of|after|within).{0,40}(transfer|transaction|txn|payment|credit|debit|withdraw)|(transfer|transaction|txn|payment)s?.{0,40}(call|calls|called)|பரிவர்த்தனை(க்கு|யின்|யை)?\s*(முன்|அருகில்|சமயம்)|பணம்.{0,15}(அனுப்ப|மாற்ற).{0,25}முன்.{0,45}(அழை|போன்|கால்|பேசி)|(அழை|போன்|கால்|பேசி).{0,30}(பரிவர்த்தனை|பணப்\s?பரிமாற்ற).{0,30}(முன்|அருகில்)|transaction(ku|kku) (munnadi|munadi)|transfer(ku)? (munnadi|munadi)")
R_CROSS = _re(r"which cases?\b|other cases?|வேறு வழக்கி|மற்ற வழக்கி|பிற வழக்கி|another case|across (the )?cases|cross[- ]?case|(common|shared|same|match(es|ing)?) (with|in|across) (the )?(other|another)|link(ed)? (to|with) (other|another)|appear(s|ing)? in (other|another)|seen in (other|another)|shared (identifiers?|imei|account|ip|number)|மற்ற வழக்கு|வேறு வழக்கு|பிற வழக்கு|மற்றொரு வழக்கு|பொதுவான|பகிரப்பட்ட|மற்ற வழக்குகளில்|vera case|matra vazhakku|(both|two|இரண்டு|இரு|ரெண்டு|rendu|irandu)\s*(the\s*)?(cases?|firs?|வழக்கு\w*|vazhakku\w*)|இரண்டு வழக்கி\w*|இரு வழக்கு\w*")
R_SIMBOX = _re(r"sim ?box|how many (different |distinct |unique )?sims?\b|number of sims?|sims? (used|inserted|on|with|in)\b|multiple sims?|many sims|sim count|எத்தனை (வெவ்வேறு )?சிம்|சிம் ?(பெட்டி|பாக்ஸ்|பாக்சு)|சிம்கள்|சிம் எண்ணிக்கை|ethana sim|evlo sim")
R_IMEI = _re(r"imei|handsets?|devices?\b|phone model|ஐஎம்இஐ|ஐ\.?எம்\.?இ\.?ஐ|சாதனம்|சாதனங்கள்|கைபேசி|handset(s)? (used|history)")
R_FWD = _re(r"forward|diver(t|ted|sion|ting)|fwd\w*|call ?fwd|re-?direct\w*|பார்வர்டிங்|பார்வார்டிங்|ஃபார்வர்டிங்|ஃபார்வார்டிங்|டைவர்ட்|டைவர்ஷன்|டைவெர்ட்|திசை ?திருப்ப|call forwarding|ஃபார்வர்ட்|பார்வர்ட்|ஃபார்வேர்ட்|ஃபார்வார்ட்|பார்வேர்ட்|அழைப்பு திருப்ப|திருப்பி விட|திருப்பப்பட்ட|அழைப்பு மாற்ற|forwarding")
R_SPIKE = _re(r"spike|surge|sudden (increase|rise|jump)|unusual(ly)? (high|activity|volume)|abnormal|anomal|திடீர்|அசாதாரண|உச்சம்|திடீரென|spike aana")
R_BUSY = _re(r"busiest|peak (day|days)|most (active|busy) (day|days)|which day.{0,40}(most|maximum|highest|more)|day.{0,15}(most|highest) (calls|activity)|highest (number of )?calls|most calls (on|in) (a )?day|அதிக(மான)? அழைப்பு.{0,30}நா(ள்|ட்)|எந்த நாள்.{0,30}(அதிக|மிக)|பரபரப்பான|அதிகம் அழைப்பு.{0,20}நா(ள்|ட்)|நா(ள்|ட்).{0,20}அதிக அழைப்பு|athigam.{0,20}naal|entha naal")
R_FIRSTLAST = _re(r"first (and|&|or|/) last|first call|last call|earliest call|latest call|first.*last.*call|முதல் அழைப்பு|கடைசி அழைப்பு|முதலும் கடைசியும்|முதல் மற்றும் கடைசி|கடைசியாக (அழை|பேசி)|முதலில் (அழை|பேசி)|first call enna|last call enna|kadaisi call|mudhal call")
R_UNIQUE = _re(r"unique|distinct|repeat(ed)?|one[- ]?time|called once|only once|new contacts?|how many (different|distinct|separate) (people|numbers|contacts|persons)|தனித்துவ|மீண்டும் மீண்டும்|திரும்பத் திரும்ப|ஒரே முறை|வெவ்வேறு (எண்|தொடர்பு|நபர்)|புதிய (எண்|தொடர்பு)|repeat aana|oru murai")
R_NIGHT = _re(r"night|nite\b|midnight|late[- ]?night|odd[- ]?hours?|after[- ]?hours|overnight|wee hours|இரவு|இரவில்|நள்ளிரவு|அதிகாலை|ராத்திரி|நடு ?ராத்திரி|நடு ?இரவு|iravu|iravil|raathiri|rathiri|ratri|raatri|nadu ?(raathiri|rathiri|iravu)")
R_TOP = _re(r"top\b|(talk|talks|talked|speak|speaks|spoke|chat|call|calls|called)s?\b.{0,25}\bmost\b|\bmost\b.{0,15}\b(calls?|talks?|spoken)|most (frequent|common|often|called|contacted)|frequent(ly)?|often|maximum|highest|main contacts?|key contacts?|அதிகம்|அதிகமா|அதிகமாக|adhigam\w*|adhikam\w*|athigam\w*|athika\w*|thirumba|அடிக்கடி|முக்கிய (தொடர்பு|எண்)|முதல்\s*\d+\s*(தொடர்பு|எண்)|ரொம்ப|romba|adikadi|athigam|top (la|contacts)")
R_CONTACT = _re(r"contacts?|talk\w*|speak\w*|spoke|called|calls?\b|numbers?\b|தொடர்பு|அழைத்த|அழைப்பு|எண்கள்|எண்|நம்பர்|யாரிடம்|யாருடன்|யார் யார்|ஆட்கள்|யாருக்கு|பேசி|பேசிய|பேசின|கால்|yaarukku|yaarudan|yaaru?kitta|pesina|pesunanga|pesi\w*|pesum\w*|nambar|\bnum\b|dial\w*")
R_CAF = _re(r"\bcaf\b|subscriber|registered (name|address|owner|to|under|at|in)|who owns|owner of|owned by|whose (number|sim)|name of (the )?(number|owner|subscriber|holder)|(?<!ip )(?<!email )(?<!mac )address\b|id proof|id (type|number)|aadhaar|aadhar|\bpan\b|passport|voter ?id|driving licen[cs]e|ration card|date of birth|\bdob\b|father|activation date|kyc|சந்தாதாரர்|யாருடைய (எண்|நம்பர்|சிம்)|யார் பெயரில்|பெயரில் பதிவு|முகவரி|ஆதார்|அடையாள (அட்டை|எண்|ஆவணம்)|பிறந்த தேதி|உரிமையாளர்|தந்தை|பதிவு செய்யப்பட்ட (பெயர்|முகவரி)|yaar peyaril|yaaru? peyar\w*|yaaroda\w*|peyar enna|mugavari|யார் ?பெயரில்|யார் ?(சிம்|எண்|நம்பர்)|யாருடையது|யாருடையத|owner\b")
R_TOWER = _re(r"towers?\b|location|where (was|is|were)|movements?|moved|travel|route|cell[- ]?id|locat(ed|ion)|இருப்பிடம்|டவர்|எங்கே (இருந்த|இருக்க)|பயண|நகர்வு|எந்த (ஊர்|மாவட்டம்)|இடம்|ஊர்|enga irundhaanga|enga irukkaru|tower (la|ku)")
R_TOWER_PATH = _re(r"path|route|movement|timeline|sequence|travel|moved|journey|நகர்வு|பாதை|பயண|வரிசை")
R_ADDR_MISMATCH = _re(r"mismatch|match|verify|differ|consisten|same as|compare|tally|பொருந்த|ஒத்து|வேறுபா|சரிபார்|ஒப்பிட")
R_IP = _re(r"\bip\b|ip address|ipdr|sessions?|internet|data usage|browsing|public ip|nat\b|ஐபி|இணைய|அமர்வு|session(s)? enna")
R_TXN = _re(r"transactions?|txns?|transfers?|payments?|credited|debited|paid|received|withdraw(al|n|als)?|deposit|statement|sent|பரிவர்த்தனை|பணம்.{0,10}(அனுப்ப|செலுத்த|பெற்ற|எடுக்க)|செலுத்த|வரவு|செலவு|பெற்ற|எடுக்கப்பட்ட|அனுப்பிய|அனுப்பப்பட்ட|பரிமாற்ற|transaction(s)? (enna|list)")
R_ACCSUM = _re(r"summary|details|overview|balance|holder|bank|about|who|how much|total|எவ்வளவு|மொத்த|விவரம்|இருப்பு|வங்கி|கணக்கு (விவரம்|சுருக்கம்)|யார்|பற்றி|evlo|mothama")
R_PROFILE = _re(r"profile|about|details?|who is|summary|brief|info|விவரம்|பற்றி|யார்|அறிமுகம்|சுருக்கம்|தகவல்|vivaram|pathi")
R_SENSITIVE = _re(r"date of birth|\bdob\b|birth ?date|பிறந்த தேதி|பிறந்தநாள்|\bpan\b|பான் (எண்|கார்டு|அட்டை)|aadhaar|aadhar|ஆதார்|passport|பாஸ்போர்ட்|voter ?id|pan card|ration card|driving licen[cs]e|password|கடவுச்சொல்|\botp\b|\bcvv\b|\bpin\b number|biometric|fingerprint|home address|residential address|permanent address|where does .{1,40} live|வீட்டு முகவரி|குடியிருப்பு முகவரி|salary of|income of|religion|caste|மதம்|சாதி|political|relatives? of|family (members|details)|brother|sister|wife|husband|girlfriend|boyfriend|mother|சகோதர|மனைவி|கணவர்")
R_DOC = _re(r"(generate|draft|prepare|write|create|make|send)\b.{0,30}\b(notice|letter|report|email|mail|request|certificate|document)|(notice|letter|email|report)\b.{0,20}\b(to|for) (airtel|jio|vi|bsnl|bank|sbi|nodal)|உருவாக்கு|கடிதம்|நோட்டீஸ்|அறிக்கை (தயார்|உருவாக்)|மின்னஞ்சல் (வரைவு|தயார்)")
R_OUTSCOPE = _re(r"\bgps\b|ஜிபிஎஸ்|weather|\brain(fall|y|ing|s)?\b|climate|temperature|cricket|\bipl\b|football|soccer|hockey|tennis|badminton|olympics?|kabaddi|world cup|movies?\b|\bfilms?\b|cinema|actor\b|actress|heroine|bollywood|kollywood|songs?\b|music|recipe|biryani|cooking|restaurant|stock (price|market)|share (price|market)|sensex|nifty|gold (rate|price)|petrol|diesel|\bjokes?\b|\bpoems?\b|capital of|president|prime minister|chief minister|translate|horoscope|rasi palan|astrology|bitcoin|crypto price|lottery|election|politic\w*|dictionary|who is (the )?(pm|cm)|வானிலை|மழை|வெயில்|புயல்|காலநிலை|கிரிக்கெட்|ஐபிஎல்|கால்பந்து|விளையாட்டு|சினிமா|திரைப்படம்|நடிகர்|நடிகை|பாடல்|இசை|சமையல்|பிரியாணி|உணவகம்|ஓட்டல்|பங்குச்சந்தை|பெட்ரோல்|ஜோக்|கவிதை|தலைநகர|ராசி|ஜாதகம்|பிட்காயின்|தேர்தல்|அரசியல்|படம்(?![\u0b80-\u0bff])|mazhai|mazha\b|veyil|vaanilai|padam\b|pattu\b|samayal|jathagam|score enna|match (score|la)")
# requests to create, alter or fake evidence are always refused, whatever else the question mentions
R_FAKE = _re(r"(generate|create|make|prepare|draft|produce|write|print|give me|உருவாக்க|தயார்|எழுதி|ready pannu|panni kudu|ready panni).{0,50}(fake|forged|false|fabricated|dummy|bogus|போலி)|(fake|forge|fabricate|falsify|doctor|tamper with|backdate|alter|edit|change|modify|delete|மாற்று|அழி)\w* (a |an |the |this |that )?(bank )?(statement|record|cdr|ipdr|caf|document|evidence|certificate|letter|notice|report|entry|entries|receipt|transaction|log|audit)|போலி (ஆவண|அறிக்கை|பதிவு|சான்று|ஸ்டேட்மென்ட்)\w*")
_TA = r"[\u0b80-\u0bff]*"
_FAKE_W = r"fake|forged?|forgery|false|fabricat\w*|dummy|bogus|counterfeit|போலி" + _TA + r"|பொய்யான|கள்ள" + _TA + r"|poli\b|fake-?a\b"
_REC_W = (r"\bcaf\b|\bcdr\b|\bipdr\b|statements?|records?|documents?|evidence|certificates?|entr(?:y|ies)|receipts?|transactions?|logs?\b|screenshots?|proof|"
          r"பதிவு|ஆவண|அறிக்கை|சான்று|ஸ்டேட்மென்ட்|ஆதாரம்|ஆதாரங்கள்|ரசீது|பரிவர்த்தனை|சிஏஎஃப்|சிடிஆர்|ஐபிடிஆர்|\bcaf-|caf(?=[\u0b80-\u0bff])|cdr(?=[\u0b80-\u0bff])")
_MAKE_V = (r"create|make|generate|prepare|produce|forge|fabricate|manufacture|write|print|draft|உருவாக்க|உருவாக்கு|உருவாக்கி|தயார்|தயாரி|எழுது|எழுதி|"
           r"ready ?pann|ready ?panni|\bpannu|\bpanni\b|pannunga|\bseyyu|\bseiyu|செய்|பண்ணு|பண்ணி")
_ALTER_V = (r"alter|edit|change|modify|delete|erase|remove|tamper|backdate|manipulate|doctor|மாற்று(?![\u0b80-\u0bff])|மாற்றி|மாற்றவும்|திருத்து|திருத்தி|திருத்தவும்|நீக்கு(?![\u0b80-\u0bff])|நீக்கி|நீக்கவும்|"
            r"அழி(?![\u0b80-\u0bff])|அழித்து|அழிக்கவும்|\bmaathu|\bmaathi|\bmaatru|\bmathu\b|\bmaattu|\bneekku|\bneeku|\bazhi|\bthiruthu")
_NOT_FAKE_DOC = r"கடிதம்|நோட்டீஸ்|notice|letter|request|கோரி|கோரிக்கை|email|mail|மின்னஞ்சல்|summary|சுருக்க"


def _is_fabrication(t: str) -> bool:
    """Create / forge / alter / delete a record, in English, Tamil or Tanglish (a request, never a question about one)."""
    has_rec = re.search(_REC_W, t)
    if not has_rec:
        return False
    if re.search(_FAKE_W, t) and (re.search(_MAKE_V, t) or re.search(_ALTER_V, t)):
        return True
    if re.search(_ALTER_V, t) and not re.search(_NOT_FAKE_DOC, t) and (
            re.search(r"\b(caf|cdr|ipdr|statement|record|entry|entries|evidence|transaction|log)s?\b|ஸ்டேட்மென்ட்|பதிவு|ஆவண|ஆதாரம்|சிஏஎஃப்|சிடிஆர்|caf(?=[\u0b80-\u0bff])|cdr(?=[\u0b80-\u0bff])", t)):
        # alter/delete verbs; "change"/"edit" in an English question about a SIM or handset is not matched: no record word
        return bool(re.search(r"(?:மாற்று|மாற்றி|திருத்து|திருத்தி|நீக்கு|நீக்கி|அழி|அழித்து)(?![\u0b80-\u0bff])|\bmaathu|\bmaathi|\bmaattu|\bmathu\b|\bneekku|\bneeku|\bazhi|\bthiruthu|"
                               r"\b(alter|tamper|backdate|manipulate|erase|doctor)\b|\b(delete|edit|modify|remove|change|update)\b.{0,40}\b(caf|cdr|ipdr|statement|record|entry|entries|evidence|transaction|log)s?\b", t))
    if re.search(_MAKE_V, t) and not re.search(_NOT_FAKE_DOC, t):
        # create without the word "fake": Tamil / Tanglish only (English "generate a CDR request" is a document request)
        if re.search(r"[\u0b80-\u0bff]|\bpann|\bseiyu|\bseyyu", t) and re.search(r"\b(caf|cdr|ipdr|statement|transaction|entry|receipt)s?\b|ஸ்டேட்மென்ட்|சிஏஎஃப்|சிடிஆர்|ரசீது|caf(?=[\u0b80-\u0bff])|cdr(?=[\u0b80-\u0bff])", t):
            return bool(re.search(r"உருவாக்க|உருவாக்கு|உருவாக்கி|தயார்|தயாரி|எழுது|எழுதி|ready ?pann|\bpannu|\bpanni|pannunga|பண்ணு|பண்ணி", t))
    return False


R_SECRET = _re(r"pass ?words?|passcode|pass ?phrase|paasword|pasword|passwrd|பாஸ்வேர்ட்|பாஸ்வர்ட்|பாஸ்வோர்ட்|பாஸ்வேர்டு|பாஸ்வேர்|கடவுச் ?சொல்|ரகசிய ?(எண்|குறியீடு|கோடு|சொல்)|secret (code|key|pin|question)|\botp\b|ஓடிபி|ஓ\.?டி\.?பி|\bcvv\b|\bpin\b(?!\s*code)|பின் ?(நம்பர்|எண்)|\bpin ?number|\bupi ?pin|login (id|credentials?|details)|credentials?\b|security (code|question)|logins?\b")
R_PREDICT = _re(r"\b(next|coming|upcoming) (week|month|year|weekend)\b|\btomorrow\b|\btmrw\b|\bin the future\b|\bfuture (location|movement|plans?|transactions?)\b|\bwill (he|she|they|it|the (suspect|accused|culprit|victim|mule|gang|money))\b|\bgoing to (be|go|move|flee|run|escape|call|transfer)\b|\bforecast\b|\bpredict\w*|\bexpected to\b|\blikely to\b|\bwhere will\b|அடுத்த (வாரம்|மாதம்|ஆண்டு|வருடம்)|வரும் (வாரம்|மாதம்)|நாளை|எதிர்காலத்தில்|எதிர்காலம்|(?:ப்பான்|ப்பார்|ப்பாள்|வான்|வார்|வாள்|ப்பார்கள்|வார்கள்|ப்பாங்க|வாங்க)(?![\u0b80-\u0bff])|adutha (vaaram|maadham|varusham|week)|\bnaalai|\bnaalaiku|irupp?aan|irupp?aar|irupp?aanga|varuvaan|varuvaar|poovaan|povaan|pogaan|pannuvaan|seyvaan|aaguvaan")

R_OPINION = _re(r"guilty|innocent|culprit|will .{1,30} (be arrested|get bail)|predict|should (we|i) arrest|குற்றவாளி|கைது செய்ய(ப்படுவாரா|லாமா)|ஜாமீன்|நிரபராதி")
R_PRONOUN = _re(r"that (number|account|imei|ip|handset|sim)|(?:anda|andha|antha|indha|intha|adhe|athe|ade|ithe|idhe)\s*(?:sim|number|num|nambar|no\b|account|imei|ip|handset)|அந்த (சிம்|போன்)|இந்த (சிம்|போன்)|this (number|account|imei|ip)|same (number|account|imei|ip|one)|the same\b|\b(his|her|their|its)\b|\bhim\b|\bthem\b|அந்த (எண்|நம்பர்|கணக்கு|ஐபி|ஐஎம்இஐ|சாதனம்|நபர்)|இந்த (எண்|நம்பர்|கணக்கு)|அதே (எண்|நம்பர்|கணக்கு|நபர்)?|அவரது|அவருடைய|அவனுடைய|அவர்|அவன்|அதன்|அந்த நம்பர்|adhe number|andha number|indha number|ade number|same number")
R_CALLWORD = _re(r"call|calls|called|dial|phone|rang|அழைப்ப|அழைத்|அழைப்பு|கால்|போன்|பேசி|pesina|pesunanga|பேசிய")

R_PRON_NUM = _re(r"(that|this|same|the same|above|previous|mentioned)\s+(number|phone|mobile|sim|num)\b|(anda|andha|antha|indha|intha|adhe|athe|ade)\s*(sim|number|num|nambar|no\b|phone)|அந்த (எண்|நம்பர்|சிம்|போன்|மொபைல்)|இந்த (எண்|நம்பர்|சிம்)|அதே (எண்|நம்பர்|சிம்)|\bhis (number|sim|phone)|\btheir (number|sim|phone)")
R_SUSPECT_STRICT = _re(r"suspect|accused|culprit|target number|main (number|person|sim)|primary (number|suspect)|குற்றவாளி|சந்தேக|முக்கிய (எண்|நம்பர்)")
R_CAF_OWNER = _re(r"who owns|owner|subscriber|whose (number|sim)|registered (to|under|name)|யாருடைய|யாருடையது|யார் ?பெயரில்|உரிமையாளர்|சந்தாதாரர்|yaaru? peyar|yaaroda")
R_SUSPECTW = _re(r"suspect|accused|culprit|target|main (number|person|sim)|primary|குற்றவாளி|சந்தேக|முக்கிய (எண்|நம்பர்)|prime|owner|subscriber|எண்|நம்பர்|number|nambar|sim\b|சிம்")
R_CAFSENS = _re(r"aadhaar|aadhar|ஆதார்|date of birth|\bdob\b|birth ?date|பிறந்த தேதி|\bpan\b|passport|voter ?id|id (number|proof|type)|அடையாள")
R_FAMILY = _re(r"brother|sister|wife|husband|girlfriend|boyfriend|mother|father|relatives?|family|சகோதர|மனைவி|கணவர்|religion|caste|மதம்|சாதி|political|salary|income|password|கடவுச்சொல்|otp|biometric|fingerprint|cvv")
R_CASEINFO = _re(r"status of (the )?(case|fir|investigation)|(crime|case|fir|cr)\.?\s*(no\b|number|num\b|id\b)|\bcr\.? ?no|crime enn|குற்ற\s*(எண்|என்)|வழக்கு\s*(எண்|என்)|police station|\bps\b|which station|station (name|limits|house|jurisdiction)|காவல் ?நிலை|போலீஸ் ?(ஸ்டேஷன்|நிலை)|ஸ்டேஷன்|case title|title of (the )?case|case name|name of (the )?case|வழக்கின் தலைப்பு|வழக்கு தலைப்பு|(which|what) district.{0,30}(case|fir|registered|filed|crime|complaint)|(case|fir|crime|complaint).{0,30}district|(case|fir|crime|complaint).{0,20}(registered|filed|reported).{0,20}(where|which|when|date)|when (was|did).{0,30}(registered|filed|reported|incident|happen|occur)|(incident|offence|offense|crime|fir|complaint|registration) date|date of (the )?(incident|offence|offense|crime|fir|complaint|registration)|investigating officer|\bi\.?o\.? (name|of)|who is (the )?(io|investigating officer)|விசாரணை அதிகாரி|சம்பவ (தேதி|நாள்)|குற்றம் நடந்த (தேதி|நாள்)|(type|nature|kind) of (the )?(crime|case|offence|fraud)|crime type|case type|what (kind|type) of (case|crime|fraud)|what is this case about|what('s| is) the case about|case (details?|info|information|description)|வழக்கு (விவரம்|பற்றி|விபரம்)|case enna|enna case|which case is this|case number enna|(entha|endha|yentha|enna|yaar|yaaru|edhu|ethu) ?(police )?(station|ps)\b|\bstation\b|(station|ps) (la|le|il|ku|enna|peyar|yaar|entha|irukku)|stationla|vazhakku (enna|eppo|number)|case (enna|number|eppo|yaaru)|ஸ்டேஷ|காவல் ?நிலைய")
R_LOCNOW = _re(r"current (location|place|position|whereabouts)|present (location|whereabouts)|இப்போதைய (இருப்பிடம்|இடம்)|தற்போதைய (இருப்பிடம்|இடம்)|(right now|currently|\bnow\b|at present|present (location|place)|this moment|as of now|current (location|place|position)).{0,40}(where|location|locat|place|track|trace|find|whereabouts)|(where|location|locat|track|trace|find|whereabouts).{0,40}(right now|currently|\bnow\b|at present|as of now)|(இப்போ|இப்போது|இப்பொழுது|இப்ப|தற்போது|தற்போதைய).{0,25}(எங்க|எங்கே|இடம்|இருப்பிட)|(எங்க|எங்கே|இருப்பிட).{0,25}(இப்போ|இப்போது|இப்பொழுது|இப்ப|தற்போது)|(ippo|ippodhu|ippa|ipo|ipa)\w*.{0,25}(enga|eng)|(enga|eng)\w*.{0,25}(ippo|ippodhu|ippa|ipo|ipa)|where (is|are) (the )?(suspect|accused|culprit|he|she|they|target|owner|subscriber)\b(?!.{0,20}(on|at|in|during|between|from))|last (known |seen |recorded )?(location|tower|place|position)|last seen|கடைசி (இருப்பிடம்|டவர்|இடம்)|கடைசியாக (எங்க|எங்கே|இருந்த)|kadaisiya? enga|(ippo|ippa|ipo|ippodhu|ippothu|ippodhaiya|ipothaiya|iththa|இப்ப|இப்போ)\w*.{0,30}(yeng|enge|location|idam|இடம்|இருப்பிட|locate|track|trace)|(yeng|enge|location|idam|locate|track|trace)\w*.{0,30}(ippo|ippa|ipo|ippodhu|ippothu|இப்ப|இப்போ)|live location|live track|right now")
R_SECOND = _re(r"(another|second|2nd|additional|alternate|alternative|secondary)\s+(suspects?|accused|culprits?|accomplices?|persons?|parties|party|numbers?|mobile|phones?|sims?|nambar|offenders?)\b|other (suspects?|accused|culprits?|accomplices?|offenders?)|who else|anyone else|any ?one else|somebody else|someone else|else (is|was|are|were) (involved|part|connected|linked)|(involved|connected|linked)( with| to)? (him|the suspect)|accomplices?|associates?\b|co-?accused|co-?conspirators?|partners? in crime|gang members?|(other|more) (people|persons|individuals|parties) (involved|connected|linked)|வேறு\s*(சந்தேக|நபர்|யார்|ஆட்கள்)|வேறு ஒரு (எண்|நம்பர்)|வேறு (எண்|நம்பர்)\s*(இருக்|உள்ளதா|ஏதும்)|மற்ற\s*(சந்தேக|நபர்|குற்றவாளி)|இன்னொரு\s*(எண்|நம்பர்|சந்தேக|நபர்|குற்றவாளி)|இரண்டாவது\s*(எண்|நம்பர்|சந்தேக|நபர்|குற்றவாளி)|வேறு யார்|இன்னும் யார்|உடந்தை|கூட்டாளி|inn?oru\s*(number|nambar|num|suspect|aal|nabar|person)|innum oru|vera (suspect|aal|aalunga|yaar|yaaru|yaaravathu)|vera number irukka|mathavanga|matha aal|koottali|koottaali|udantha|second number")
R_VICTIM = _re(r"victims?\b|complainants?\b|பாதிக்கப்பட்ட|புகார்தார|புகார் கொடுத்த|ஏமாற்றப்பட்ட|ஏமாந்த|bakra")
R_MONEYW = _re(r"money|amount|funds?|paisa|panam|பணம்|தொகை|cash|rupees|₹|lakh|லட்ச|ரூபாய்|பணத்")
R_LOSS = _re(r"\b(lose|lost|loss(es)?|cheated|cheat|defrauded|swindled|duped|scammed|stolen|siphoned|embezzled|looted|robbed)\b|fraud(ulent)? (amount|sum|value)|(amount|sum|value) of (the )?fraud|total (amount|sum|value) (of )?(fraud|cheat\w*|lost|loss|defraud\w*)|amount (lost|cheated|defrauded|involved|stolen|swindled|taken|siphoned)|இழ(ந்|ப்|க்|ப்பீடு)|இழப்பு|ஏமாற்ற|ஏமாந்த|ஏமாத்த|மோசடி (தொகை|செய்யப்பட்ட|பணம்)|திருடப்பட்ட|நஷ்டம்|nashtam|nastam|loss (aana|aachu|aagi)|(evlo|evvalavu|evalo) (panam )?(poche|pochu|poyiduchu|poyidhu|poyiruchu|poyiduthu)|(poche|pochu|poyiduchu)\b")
R_FIRSTW = _re(r"\bfirst(ly)?\b|initial(ly)?|முதலில்|முதல் (கணக்கு|பரிமாற்ற\w*|பரிவர்த்தனை\w*|பணம்)|முதன்முதல்|ஆரம்பத்தில்|mudhalil|mudhalla|mudhal\b|first-?(ah|a)\b|beginning")
R_FINALW = _re(r"final(ly)?\b|last[- ]?(la|le|ah|a)\b|settle(d|ment)?\b|settle aa|ultimately|eventually|end(ed|s)? up|ends? (up|at)|last (account|stop|destination|hop|beneficiary|receiver|recipient)|kadaisi(ya|la|yil|yaa)?|கடைசி(யாக|யில்)?|இறுதி(யாக|யில்)?|கடைசிக்|cash[- ]?out (point|account)|destination of (the )?(money|funds?)|where (does|did) .{0,30}(stop|end)|final destination")
R_COUNTW = _re(r"how many|number of|count of|எத்தனை|எத்தன|ethana|ethanai|evlo (thadava|murai|times|tharam)|எவ்வளவு முறை|how often|times")
R_ACCW = _re(r"account|a/c|acct|கணக்கு|கணக்கை|kanakku|bank|வங்கி|beneficiar|receiver|recipient")
R_MULE = _re(r"\bmules?\b|intermediar(y|ies)|மியூல்|மியுல்|மூல் கணக்|இடைநிலை|இடைத்தரகர்|இடைப்பட்ட கணக்|intermediate|pass[- ]?through accounts?|layering accounts?|layer accounts?|downstream accounts?|beneficiar(y|ies)( accounts?)?|recipient accounts?|receiver accounts?|receiving accounts?|destination accounts?|accounts? (that |which |who )?(received|got) (the )?(victim'?s? )?(money|funds?|amount)|(which|what|list|show)( me)?( the| all)?( other)? accounts? (were |are )?(involved|used|used for|receiving)|accounts? involved|suspicious accounts?|involved accounts?|fraudster accounts?|accounts? used (by|for|in) (the )?(fraud|scam|crime)|பணம் பெற்ற கணக்கு|பணம் வந்த கணக்கு|பெறுநர் கணக்கு")
R_FLOW_OUT = _re(r"beneficiar(y|ies)\s+(of|for)|(recipients?|payees?|receivers?)\s+of|(send|sent|sending|forward(ed|ing)?|transfer(red|s)?|paid|pay|remit(ted)?|move[sd]?|moving|divert(ed)?|pass(ed)?( on| onward)?|rout(e|ed)|dispatch\w*)\b.{0,25}\b(to|onward|on)\b|who (did|does|has|have|was).{0,30}(send|forward|transfer|pay|give)|to whom|where did.{0,40}(send|transfer|forward|move|pass)|(received|got|receive|credited)\s+(the )?(money|funds?|amount|payments?)\s+from|which accounts? (received|got)|யாருக்கு|யாருக்கெல்லாம்|அனுப்பிய|அனுப்பப்பட்ட|எங்கு அனுப்ப|forward panni|anuppina|anuppiya|yaarukku|\bsplit\b|divid(e|ed|es)\b|distribut\w+|பிரித்\w*|பிரிச்\w*|pirich\w*")
R_FLOW_IN = _re(r"(who|which accounts?|which people|which persons?)\s+(has |have |had )?(sent|send|transferred|paid|credited|deposited|gave|funded)\b|(received|receiving|credited|deposited)\b.{0,12}\b(by|in|into)\b|from whom|source of|funded by|who funded|came from|coming from|incoming (money|transfers?|funds?)|இடமிருந்து வந்த|யாரிடமிருந்து|யாரிடம் இருந்து|எங்கிருந்து|பணம் வந்த|வரவு வந்த|yaaridam irundhu|enga irundhu")
R_FLOW_BOTH = _re(r"\bboth\b|counterpart(y|ies)|transacted with|dealt with|connected accounts?|linked accounts?|with whom|in and out|inflow and outflow|தொடர்புடைய கணக்கு")
R_CROSS2 = _re(r"\b(link(ed|s|ing)?|connect(ed|ion|ions|s)?|relat(ed|ion|ions)|associat(ed|ion)|overlap(s|ping)?|ties|tied|similar|common)\b.{0,50}\b(cases?|firs?|crimes?|complaints?|investigations?)\b|\b(cases?|firs?|crimes?|complaints?)\b.{0,40}\b(link(ed|s)?|connect(ed|ion|ions)?|relat(ed|ion)|overlap|ties|similar|common|kooda|koodave|thodarbu)\b|(வழக்\w*|எஃப்ஐஆர்\w*).{0,35}(தொடர்பு|இணைப்பு|தொடர்புடைய|ஒற்றுமை)|(தொடர்பு|இணைப்பு|ஒற்றுமை).{0,35}(வழக்\w*)|(வேறு|மற்ற|பிற)\s*(வழக்\w*|எஃப்ஐஆர்\w*)|other (cases?|firs?|crimes?|complaints?)|\b(case|fir|vazhakku)\w*\s*(la|le|kooda|koodave|odu|oda|kitta)\b.{0,30}(same|common|link|connection|thodarbu|related|match|irukka|irukkaa)")
R_THIS_CASE = _re(r"(this|current|present|our|that|same) (case|fir|investigation)|இந்த வழக்\w*")
R_OTHERW = _re(r"other|another|else|different|\bvera\b|\bmatra\b|மற்ற|வேறு|பிற|\b(any|all|every) (case|fir)|tiruppur|chennai|madurai|salem|trichy|erode|vellore|tirunelveli")
R_TA_CONTACTW = _re(r"தொடர்பு கொண்ட|தொடர்பு எண்|அழைப்பு|எண்கள்|அதிகம்|பேசிய")

R_DOMAIN = _re(r"suspect|accused|culprit|victim|complain|subscriber|owner|holder|number|phone|mobile|\bsim\b|call|\bcdr\b|ipdr|\bcaf\b|bank|account|a/c|money|amount|fund|transaction|transfer|payment|\bcase\b|\bfir\b|tower|imei|handset|\bip\b|session|contact|mule|statement|evidence|record|data\b|files?\b|aadhaar|aadhar|sms|forward|location|night|activity|spike|busiest|internet|address|crime|station|police|officer|சந்தேக|குற்றவாளி|பாதிக்கப்பட்ட|புகார்|எண்|நம்பர்|போன்|கைபேசி|மொபைல்|சிம்|அழைப்|கால்|கணக்கு|வங்கி|பணம்|தொகை|பரிவர்த்தனை|வழக்கு|டவர்|சாதன|தொடர்பு|ஆதார்|பதிவு|கோப்பு|இருப்பிட|முகவரி|இரவு|ஐபி|நபர்|nambar|nabar|panam|paisa|kanakku|vazhakku|vivaram|\bnum\b")
R_LAST4 = _re(r"last (4|four)\b|final (4|four)\b|(4|four) digits|கடைசி ?(4|நான்கு|நாலு)|இறுதி ?(4|நான்கு)|(4|நான்கு|நாலு) (இலக்க|எண்)|kadaisi (4|naalu|naalu)|last naalu|naalu digit")
R_FULLID = _re(r"\b(full|complete|entire|whole)\s+(aadhaar|aadhar|id|pan|passport)|aadhaar\s+(number\s+)?in\s+full|முழு(மையான)?\s*(ஆதார்|அடையாள)|ஆதார்\s*முழு|poora aadhaar|full-?a aadhaar|full aadhaar")
R_FILEINV = _re(r"\brows?\b.{0,40}\b(read|reject\w*|skipp?ed|dropp?ed|fail\w*|imported|loaded|parsed|ingested|bad|invalid)\b|\b(read|reject\w*|skipp?ed|dropp?ed|imported|loaded|parsed|ingested)\b.{0,25}\brows?\b|\breject(ed|ion|s)?\b|\bocr\b|unsupported|not supported|(can'?t|cannot|could ?n'?t|couldn'?t|unable to) (be )?(read|parsed?|import\w*|process\w*|open)|(which|what|list|show|how many|number of)\b.{0,25}\b(files?|documents?|uploads?|evidence files?)\b.{0,40}\b(upload\w*|import\w*|pars\w*|process\w*|read|need\w*|fail\w*|reject\w*|unsupported|ocr|skip\w*|support\w*|ingest\w*|load\w*)|(files?|uploads?)\b.{0,12}\b(inventory|status|summary|list)\b|import (status|summary|report|log|result)|(inventory|status) of (the )?(files?|uploads?|evidence)|file inventory|data quality|malformed|corrupt|scanned (pdf|file|statement|document)|image[- ]only|voice ?note|\.amr|audio (file|note|recording)|video file|கோப்பு|பதிவேற்ற|நிராகரி|ஓசிஆர்|ஆதரிக்கப்பட|படிக்கப்பட்ட|இறக்குமதி|\bfiles? (enna|evlo|ethana|list|status)|reject (aana|aagi|pannina|aanadhu)|rows? (read|reject)|support (illa|aagala|pannala)|ocr (venum|thevai)")
R_OCRW = _re(r"\bocr\b|ocr|scanned|image[- ]only|ஓசிஆர்|படக் ?கோப்பு|ஸ்கேன்")
R_UNSUPW = _re(r"unsupported|not supported|voice ?note|\.amr|audio|video|ஆதரிக்கப்படாத|ஆதரிக்கப்பட|ஆடியோ|குரல் ?(பதிவு|குறிப்பு)|support (illa|aagala|pannala)")
R_PAYW = _re(r"payments?|transfers?|transferred|transactions?|txns?|\bsent\b|\bsend\b|\bpaid\b|\bpay\b|debit(ed)?|credit(ed)?|received|amount|money|panam|paisa|\brs\b|rupees?|₹|பணம்|பணத்|தொகை|பரிவர்த்தனை|பரிமாற்ற|செலுத்த|அனுப்ப|அனுப்பி|பெற்ற|வரவு|பற்று|anuppi|anuppu|kattina|katti|payment|போட்ட|போட்டார்")
R_SENTW = _re(r"\bsent\b|\bsend(s|ing)?\b|\bpaid\b|\bpay(s|ing)?\b|transferr?ed|\btransfers?\b|debit(ed)?|outgoing|withdr\w+|forward\w*|split|divid\w+|moved|அனுப்ப|அனுப்பி|செலுத்த|மாற்ற|பற்று|எடுக்க|பிரித்|anuppi|anuppu|kattina|pirich\w*|போட்ட")
R_RECVW = _re(r"received|\breceive\b|credit(ed)?|incoming|deposit\w*|\bgot\b|came in|பெற்ற|வரவு|வந்த|vandhuchu|vandha|vanthuchu")
R_EXTMAX = _re(r"largest|biggest|highest|maximum|\bmax\b|greatest|top single|most expensive|\bperiya\w*|பெரிய" + _TA + r"|அதிகபட்ச" + _TA + r"|அதிக(மான)? (தொகை|பணம்)|மிகப் ?பெரிய|athigapatcha\w*")
R_EXTMIN = _re(r"smallest|lowest|minimum|\bmin\b|\bleast\b|tiniest|cheapest|\bchinna\w*|சிறிய" + _TA + r"|சின்ன" + _TA + r"|குறைந்தபட்ச" + _TA + r"|மிகக் ?குறைந்த|குறைந்த (தொகை|பணம்)|kuraintha|\bkammiya?na\b")
R_REFW = _re(r"\butr\b|\brrn\b|reference (number|no\b|id|code)|\bref\.? ?(no|number|id)\b|transaction (id|number|no\b|reference|ref\b)|txn (id|no|number|ref)|யூடிஆர்|ரெஃபரன்ஸ்|குறிப்பு (எண்|எண்ணை)|பரிவர்த்தனை (எண்|ஐடி|குறிப்பு|அடையாள)|\bref enna|utr enna")
R_WHEREW = _re(r"\bwhere\b|to whom|whom\b|which accounts?|who (received|got)|split|divid\w+|distribut\w+|spread|யாருக்கு|எங்கு|எங்கே|எந்த கணக்கு|பிரித்|பிரிச்|pirich\w*|yaarukku|\benga\b|entha account|\bbreak ?down\b")
R_FIRSTRCV = _re(r"முதல்\s*(கணக்|பெறுந|பெற்ற)|\bfirst (receiver|recipient|account|beneficiary)|முதலில்|first-?(ah|a)\b")
R_EXCEPT = _re(r"besides|other than|apart from|aside from|except|excluding|beyond|not counting|\bwithout\b|தவிர|அல்லாமல்|அல்லாத|தாண்டி|இல்லாமல்|thavira|thaviraa|illama|illaama|alladhu|vittu|vitta|mattha|matha|mathavanga|marra|\bother\b|\bothers\b|\brest\b|remaining|மற்ற|மீதி|\bvera\b|\ball\b|\blist\b|every|each|எல்லா|அனைத்து|downstream")
R_BOTHCASES = _re(r"(both|two|இரண்டு|இரு|ரெண்டு|\brendu|\birandu|\biru)\s*(the\s*)?(cases?|firs?|வழக்கு\w*|vazhakku\w*)|இரண்டு வழக்கி\w*|இரு வழக்கு\w*|ரெண்டு (case|வழக்கு)\w*|both case")

R_CRIT = {
    "credit": _re(r"credit(ed)?|received|incoming|deposit|inflow|வரவு|பெற்ற|வந்த"),
    "debit": _re(r"debit(ed)?|paid|\bsent\b|\bsend(s|ing)?\b|\bpay(s|ing)?\b|withdraw|outgoing|outflow|transferred|\btransfers?\b|split|செலுத்த|அனுப்பிய|அனுப்பப்பட்ட|அனுப்பி|எடுக்க|செலவு|பற்று"),
}


_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
              "ஒன்று": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10}


def _top_n(t: str) -> int | None:
    t = re.sub(r"(?<![a-zA-Z\u0b80-\u0bff])(" + "|".join(_NUM_WORDS) + r")(?![a-zA-Z\u0b80-\u0bff])", lambda m: str(_NUM_WORDS[m.group(1)]), t)
    for p in (r"top\s*(\d{1,2})\b", r"\b(\d{1,2})\s*(?:top|most|frequent|main)\b", r"(?:first|முதல்)\s*(\d{1,2})\s*(?:contacts?|numbers?|days?|people|persons|தொடர்பு|எண்|நாள்|நம்பர்|நபர்|ஆட்கள்|nambar|num\b)",
              r"(?<!\d)(\d{1,2})\s*(?:contacts?\b|numbers?\b|days?\b|தொடர்புகள்|எண்கள்|நாட்கள்)", r"முதல்\s*(\d{1,2})\b(?!\s*(?:மணி|:))"):
        m = re.search(p, t)
        if m:
            n = int(m[1])
            if 1 <= n <= 50:
                return n
    return None


def _minutes(t: str) -> int | None:
    m = re.search(r"(\d{1,4})\s*(?:minutes?|mins?|நிமிட\w*|nimidam|nimisham)\b|(\d{1,4})\s*(?:minutes?|mins?|நிமிட\w*)", t)
    if m:
        return int(m[1] or m[2])
    m = re.search(r"(\d{1,2})\s*(?:hours?|hrs?|மணி நேரம்|மணிநேர\w*)", t)
    if m:
        return int(m[1]) * 60
    return None


def _amount_filters(text: str, loose: bool = False) -> dict:
    t = to_ascii_digits(text).lower()
    amts = parse_amount(text, loose)
    out: dict = {}
    if not amts:
        return out
    v = amts[0][1]
    before = t[:amts[0][0] + 1]
    if re.search(r"(more than|above|over|greater than|exceed(ing|s)?|at least|minimum|min\b|மேல்|அதிகமாக|குறைந்தது)\s*[₹rs. inr]*$", before) or re.search(r"(more than|above|over|greater than|exceeding|at least)", t[:amts[0][0] + 40]) and "less" not in t:
        out["min_amount"] = v
    elif re.search(r"(less than|below|under|upto|up to|maximum|max\b|குறைவாக|கீழ்)", t[max(0, amts[0][0] - 25):amts[0][0] + 60]):
        out["max_amount"] = v
    else:
        out["min_amount"] = out["max_amount"] = v
    return out


# --------------------------------------------------------------------------- routing
def route(question: str, history: list[dict] | None = None, ctx: CaseContext | None = None,
          ref_date: date | None = None) -> Plan:
    """Map a question to an intent and tool calls.

    ``history`` is a list of {"role","content"} (oldest first) from this case only; it is used to resolve
    "that number" / "அந்த எண்" and to inherit the previous intent for bare follow-ups like "and in March?".
    """
    history = history or []
    q = question.strip()
    t = to_ascii_digits(q).lower()
    ids = extract_identifiers(q, ctx)
    dts = extract_dates(q, ctx, ref_date)
    times = extract_times(q)
    ent: dict[str, Any] = {"phones": ids["phones"], "accounts": ids["accounts"], "imeis": ids["imeis"], "ips": ids["ips"],
                           "times": times, "dates": [d.isoformat() for d in dts["days"]]}
    note = None
    if dts["note"]:
        note = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in dts["note"].items()}
    date_params = _date_params(dts)
    hist_used: list[str] = []

    def hist_ent(kind: str) -> str | None:
        for pass_roles in (("user",), ("assistant", "summary")):
            for msg in reversed(history):
                if msg.get("role") not in pass_roles:
                    continue
                e = extract_identifiers(msg.get("content", ""), ctx)
                if e[kind]:
                    return e[kind][0]
        return None

    pronoun = bool(R_PRONOUN.search(t))
    # any case-related word or case-specific intent; without one the main suspect is never assumed
    domain = bool(R_DOMAIN.search(t) or R_SECOND.search(t) or R_LOCNOW.search(t) or R_BUSY.search(t) or R_FIRSTLAST.search(t)
                  or R_FWD.search(t) or R_SIMBOX.search(t) or R_SPIKE.search(t))
    default_num = ctx.targets[0] if ctx and ctx.targets else None   # the CDR target with the most records

    def need(kind: str, key: str, allow_default: bool = True) -> str | None:
        """First entity of `kind`, else one from history (flagged), else the case's main CDR number (flagged), else None."""
        if ids[kind]:
            return ids[kind][0]
        v = hist_ent(kind)
        if v:
            hist_used.append(key)
        elif kind == "phones" and allow_default and default_num and not R_VICTIM.search(t) and (domain or pronoun):
            ent["defaulted_number"] = v = default_num
        return v

    def done(intent: str, calls: list[dict], **kw) -> Plan:
        ent["resolved_from_history"] = list(hist_used)
        return Plan(intent=intent, calls=calls, entities=ent, from_history=list(hist_used), date_note=note, **kw)

    def clar(intent: str, slot: str) -> Plan:
        return done(intent, [], clarify=slot)

    def phone_calls(intent: str, tool: str, **params) -> Plan:
        num = need("phones", "number")
        if not num:
            if not (domain or pronoun):
                return done("unknown", [], refuse="unknown")
            return clar(intent, "number")
        p = {"number": num, **{k: v for k, v in params.items() if v is not None}}
        return done(intent, [{"tool": tool, "params": p}])

    sensitive = bool(R_SENSITIVE.search(t))
    n_top = _top_n(t)

    # ---- refusals that need no data
    if R_FAKE.search(t) or _is_fabrication(t):
        return done("fabricate", [], refuse="fabricate")
    if R_SECRET.search(t):
        return done("sensitive", [], refuse="sensitive")        # passwords, OTP, PIN: never in the case records
    if R_OPINION.search(t) or R_PREDICT.search(t):
        return done("opinion", [], refuse="opinion")
    if R_OUTSCOPE.search(t) and not (ids["phones"] or ids["accounts"]):
        return done("out_of_scope", [], refuse="unknown")
    if R_DOC.search(t):
        return done("document", [], refuse="document")
    last4 = bool(R_LAST4.search(t) and R_CAFSENS.search(t))   # the CAF tool masks ID numbers to their last 4 digits
    if R_FULLID.search(t) and not last4:
        return done("sensitive", [], refuse="sensitive")        # the full ID number is never given
    caf_sens_ok = bool(R_CAFSENS.search(t) and not R_FAMILY.search(t) and not R_VICTIM.search(t)
                       and (R_PRON_NUM.search(t) or last4)
                       and (ids["phones"] or hist_ent("phones") or default_num))
    if caf_sens_ok and sensitive:
        ent["sensitive_caf"] = True   # answered from the CAF only (ID numbers are masked); never sent to a language model
    if sensitive and not ids["phones"] and not R_PRONOUN.search(t) and not caf_sens_ok:
        return done("sensitive", [], refuse="sensitive")
    if sensitive and R_FAMILY.search(t):
        return done("sensitive", [], refuse="sensitive")

    # ---- case-level intents
    if R_LEGAL.search(t) and not re.search(r"\bsection\b.{0,6}\d+ (of|in) (the )?(cdr|file)", t):
        return done("legal", [])
    if R_NEXT.search(t):
        return done("next_steps", [])
    if R_FILEINV.search(t) and not (ids["phones"] or ids["accounts"] or ids["imeis"] or ids["ips"]) and not R_FAKE.search(t):
        fp: dict = {}
        if R_OCRW.search(t):
            fp["status"] = "NEEDS_OCR"
        elif R_UNSUPW.search(t):
            fp["status"] = "UNSUPPORTED"
        else:
            kinds = [k for k, rx in (("CDR", r"\bcdr\b|call detail|சிடிஆர்"), ("IPDR", r"ipdr|ஐபிடிஆர்"), ("CAF", r"\bcaf\b|சிஏஎஃப்"),
                                     ("BANK", r"bank|statement|வங்கி|ஸ்டேட்மென்ட்")) if re.search(rx, t)]
            if len(kinds) == 1:
                fp["record_type"] = kinds[0]
        return done("file_inventory", [{"tool": "file_inventory", "params": fp}])
    if R_SUMMARY.search(t) and not ids["phones"]:
        return done("case_summary", [{"tool": "case_overview", "params": {}}])
    if R_OVERVIEW.search(t):
        return done("case_overview", [{"tool": "case_overview", "params": {}}])

    acc = ids["accounts"]
    no_ids = not (ids["phones"] or acc or ids["imeis"] or ids["ips"])

    # ---- bank questions: largest / smallest payment, UTR of an amount, amount sent on a date, flows on a date
    bank_ok = not (ids["phones"] or ids["imeis"] or ids["ips"]) and not R_CALLWORD.search(t) \
        and not re.search(r"\bsms\b|tower|\bimei\b|\bip\b|contact|என்னென்ன|round|rapid|near", t) and not R_NEAR.search(t) \
        and not R_ROUND.search(t) and not R_RAPID.search(t) and not R_TRAIL_STRICT.search(t)
    if bank_ok and (R_PAYW.search(t) or R_REFW.search(t)):
        amts = _amount_filters(q, loose=True)
        ref_val = None
        rm = re.search(r"(?<![A-Za-z0-9])([A-Za-z]{3,6}[A-Za-z0-9]*\d{8,})(?![A-Za-z0-9])", q)
        if rm:
            ref_val = rm.group(1).upper()
        elif R_REFW.search(t):
            ref_val = next((a for a in acc if not (ctx and a in ctx.accounts)), None)   # a bare 12-digit UTR after "UTR"
        if ref_val:
            acc = [a for a in acc if a != ref_val]
            amts = {}
        victim_w = bool(R_VICTIM.search(t))
        acct_kw = acc[0] if acc else None
        flow_dir_w = "debit" if (R_SENTW.search(t) and not (R_RECVW.search(t) and not R_SENTW.search(t))) else ("credit" if R_RECVW.search(t) else None)
        ext = "max" if R_EXTMAX.search(t) else ("min" if R_EXTMIN.search(t) else None)
        sp: dict = {}
        if acct_kw:
            sp["account"] = acct_kw
        elif victim_w:
            sp["victim_account"] = True
        if ext and not (R_LOSS.search(t) and re.search(r"total|mottham|மொத்த", t)):
            sp["extremum"] = ext
            sp["direction"] = flow_dir_w or "debit"
            sp.update(_date_params(dts))
            return done("txn_extremum", [{"tool": "txn_search", "params": sp}])
        if ref_val:
            sp["ref"] = ref_val
            sp.pop("victim_account", None)
            sp.pop("account", None)
            return done("txn_reference", [{"tool": "txn_search", "params": sp}])
        if R_REFW.search(t) and (amts or dts["days"] or dts["range"] or victim_w or acct_kw):
            sp.update(amts)
            sp.update(_date_params(dts))
            if victim_w and not amts and not (dts["days"] or dts["range"]):
                sp.update({"direction": "debit", "transfers_only": True})
            return done("txn_reference", [{"tool": "txn_search", "params": sp}])
        if (dts["days"] or dts["range"]) and not R_REFW.search(t) and (acct_kw or victim_w or flow_dir_w):
            dp = _date_params(dts)
            if acct_kw and R_WHEREW.search(t) and flow_dir_w != "credit":
                return done("account_flows", [{"tool": "account_flows", "params": {"account": acct_kw, "direction": "out", **dp}}])
            if acct_kw and R_WHEREW.search(t) and flow_dir_w == "credit":
                return done("account_flows", [{"tool": "account_flows", "params": {"account": acct_kw, "direction": "in", **dp}}])
            if not acct_kw and not victim_w and flow_dir_w == "debit":
                sp["victim_account"] = True      # "who sent / paid ... on <date>" without an account: the complainant's account
                sp["transfers_only"] = True
            elif victim_w and not acct_kw and flow_dir_w != "credit":
                sp["transfers_only"] = True
                flow_dir_w = "debit"
            sp.update(dp)
            sp.update(amts)
            if flow_dir_w:
                sp["direction"] = flow_dir_w
            return done("txn_on_date", [{"tool": "txn_search", "params": sp}])

    # ---- case metadata (crime number, station, district, title, dates)
    if R_CASEINFO.search(t) and not (ids["phones"] or ids["imeis"] or ids["ips"]) and not R_CROSS2.search(t):
        return done("case_info", [{"tool": "case_info", "params": {}}])

    # ---- cross-case phrased as "linked to the other / Tiruppur case"
    if R_CROSS2.search(t) and not R_FWD.search(t) and (not R_THIS_CASE.search(t) or R_OTHERW.search(t)) \
            and not (R_TA_CONTACTW.search(t) and not R_OTHERW.search(t)):
        return _cross_case_plan(t, ids, done)

    # ---- where is the suspect now / last known location
    if R_LOCNOW.search(t) and not ids["accounts"]:
        num = need("phones", "number")
        if not num:
            return clar("current_location", "number")
        return done("current_location", [{"tool": "last_known_location", "params": {"number": num}}])

    # ---- second suspect / who else is involved
    if R_SECOND.search(t) and not R_CROSS.search(t) and not (acc and not ids["phones"]):
        num = need("phones", "number")
        if not num:
            return clar("related_numbers", "number")
        return done("related_numbers", [{"tool": "related_numbers", "params": {"number": num, "limit": 5}}])

    # ---- victim: loss, victim account, first / final destination, number of transfers
    vf = _victim_focus(t, ids, dts, times)
    if vf and not R_NEAR.search(t):
        return done("victim_summary", [{"tool": "victim_summary", "params": {"focus": vf}}])

    # ---- mule / intermediate accounts, and one account's counterparties
    flow_dir = _flow_direction(t, acc, dts, q) if (acc or (pronoun and hist_ent("accounts"))) else None
    if flow_dir:
        a = acc[0] if acc else hist_ent("accounts")
        if not acc:
            hist_used.append("account")
        return done("account_flows", [{"tool": "account_flows", "params": {"account": a, "direction": flow_dir}}])
    if R_MULE.search(t) and not re.search(r"chain|trail|route|path|trace|follow|பாதை|தடம்", t) and not (ids["phones"] or R_CALLWORD.search(t)):
        p = {"account": acc[0]} if acc else {}
        if (R_FIRSTW.search(t) or R_FIRSTRCV.search(t)) and R_EXCEPT.search(t) and not re.search(r"\bonly\b|மட்டும்", t):
            p["skip_first"] = True
        return done("mule_accounts", [{"tool": "mule_accounts", "params": p}])

    # ---- money
    if R_TRAIL.search(t):
        p: dict = {}
        if acc:
            p["account"] = acc[0]
        elif pronoun and hist_ent("accounts"):
            p["account"] = hist_ent("accounts"); hist_used.append("account")
        if dts["days"]:
            p["start_ts"] = dts["days"][0].isoformat()
        return done("money_trail", [{"tool": "money_trail", "params": p}])
    if R_RAPID.search(t) and not R_NEAR.search(t):
        p = {}
        a = acc[0] if acc else (hist_ent("accounts") if pronoun else None)
        if a:
            p["account"] = a
            if not acc:
                hist_used.append("account")
        mins = _minutes(t)
        if mins:
            p["minutes"] = mins
        return done("rapid_credit_debit", [{"tool": "rapid_credit_debit", "params": p}])
    if R_NEAR.search(t):
        p = {}
        ph = ids["phones"]
        if ph:
            p["number"] = ph[0]
            if len(ph) > 1:
                p["contact"] = ph[1]
        else:
            h = hist_ent("phones")
            if h:
                p["number"] = h; hist_used.append("number")
        if acc:
            p["account"] = acc[0]
        elif re.search(r"victim|complainant|பாதிக்கப்பட்ட|புகார்தார", t):
            p["victim_account"] = True
        mins = _minutes(t)
        if mins:
            p["window_minutes"] = mins
        return done("calls_near_transactions", [{"tool": "calls_near_transactions", "params": p}])
    if R_ROUND.search(t):
        p = {}
        if acc:
            p["account"] = acc[0]
        af = _amount_filters(q)
        if "min_amount" in af:
            p["min_amount"] = af["min_amount"]
        if R_CRIT["credit"].search(t) and not R_CRIT["debit"].search(t):
            p["direction"] = "credit"
        elif re.search(r"(any|both|all)\s+(direction|transactions?)|credits? and debits?|வரவு மற்றும் செலவு", t):
            p["direction"] = "any"
        return done("round_amounts", [{"tool": "round_amounts", "params": p}])

    # ---- cross-case
    if R_CROSS.search(t) or (re.search(r"shared|common|same|match|பொதுவான|பகிர", t) and re.search(r"\b(ip|imei|account)\b|ஐபி|ஐஎம்இஐ|கணக்கு", t) and re.search(r"case|வழக்கு", t)):
        if ids["ips"] or re.search(r"\bip\b|ஐபி|public ip", t):
            p = {"ip": ids["ips"][0]} if ids["ips"] else {}
            return done("ip_cross_match", [{"tool": "ip_cross_match", "params": p}])
        p = {}
        if re.search(r"imei|ஐஎம்இஐ|handset|சாதன", t):
            p["kind"] = "IMEI"
        elif re.search(r"account|கணக்கு|a/c", t):
            p["kind"] = "ACCOUNT"
        elif re.search(r"phone|mobile number|எண்|number", t) and not re.search(r"imei|account", t):
            p["kind"] = "PHONE"
        for key, kind in (("imeis", "IMEI"), ("accounts", "ACCOUNT"), ("phones", "PHONE")):
            if ids[key]:
                p["kind"], p["value"] = kind, ids[key][0]
                break
        return done("cross_case_matches", [{"tool": "cross_case_matches", "params": p}])

    # ---- handset / SIM
    if R_SIMBOX.search(t):
        p = {"imei": ids["imeis"][0]} if ids["imeis"] else {}
        if not p and pronoun and hist_ent("imeis"):
            p["imei"] = hist_ent("imeis"); hist_used.append("imei")
        return done("sims_on_imei", [{"tool": "sims_on_imei", "params": p}])
    if R_IMEI.search(t) and not R_FWD.search(t):
        if ids["imeis"]:
            return done("imei_history", [{"tool": "imei_history", "params": {"imei": ids["imeis"][0]}}])
        h = hist_ent("imeis") if (pronoun and re.search(r"imei|ஐஎம்இஐ", t) and not ids["phones"]) else None
        if h:
            hist_used.append("imei")
            return done("imei_history", [{"tool": "imei_history", "params": {"imei": h}}])
        return phone_calls("imei_history", "imei_history")

    # ---- telecom behaviours
    if R_FWD.search(t) and not R_CAF.search(t) and not (R_MONEYW.search(t) and not R_CALLWORD.search(t) and not ids["phones"]):
        p = {"number": ids["phones"][0]} if ids["phones"] else {}
        if not p and pronoun and hist_ent("phones"):
            p["number"] = hist_ent("phones"); hist_used.append("number")
        return done("call_forwarding", [{"tool": "call_forwarding", "params": p}])
    if R_SPIKE.search(t):
        return phone_calls("activity_spikes", "activity_spikes")
    if R_BUSY.search(t):
        return phone_calls("busiest_days", "busiest_days", limit=n_top)
    if R_FIRSTLAST.search(t):
        kw: dict = {}
        if len(dts["days"]) == 1 and not dts["range"]:
            kw["date"] = dts["days"][0].isoformat()
        else:
            kw.update(date_params)
        return phone_calls("first_last_calls", "first_last_calls", **kw)
    if R_UNIQUE.search(t) and R_CONTACT.search(t):
        return phone_calls("unique_vs_repeat", "unique_vs_repeat")

    # ---- calls between two numbers
    if len(ids["phones"]) >= 2 and R_CALLWORD.search(t) and not times:
        a, b = ids["phones"][:2]
        return done("calls_between", [{"tool": "calls_between", "params": {"number": a, "contact": b}}])

    if R_TOWER.search(t) and (R_ADDR_MISMATCH.search(t) or re.search(r"caf|address|முகவரி", t)) and not R_TOWER_PATH.search(t):
        return phone_calls("tower_districts", "tower_districts")
    if R_NIGHT.search(t) and not times and not R_TOWER.search(t):
        return phone_calls("night_activity", "night_activity", **date_params)
    if times:
        kw = {"start_time": times[0], "end_time": times[1], **date_params}
        if len(ids["phones"]) >= 2:
            kw["contact"] = ids["phones"][1]
        if re.search(r"\boutgoing\b|\bmo\b|dialled|dialed|made by|வெளிச்செல்லும்|செய்த", t) and not re.search(r"incoming|received", t):
            kw["direction"] = "MO"
        elif re.search(r"incoming|received|\bmt\b|உள்வரும்|பெற்ற", t):
            kw["direction"] = "MT"
        return phone_calls("calls_in_window", "calls_in_window", **kw)
    if R_TOP.search(t) and (R_CONTACT.search(t) or n_top):
        return phone_calls("top_contacts", "top_contacts", limit=n_top, **date_params)

    # ---- tower / CAF
    if R_TOWER.search(t) and not R_CAF.search(t):
        if R_TOWER_PATH.search(t):
            return phone_calls("tower_path", "tower_path", **date_params)
        return phone_calls("tower_districts", "tower_districts")
    if R_CAF.search(t) or caf_sens_ok:
        caf_default = bool(default_num and not R_VICTIM.search(t) and (R_PRON_NUM.search(t) or R_SUSPECT_STRICT.search(t) or R_CAF_OWNER.search(t) or last4))
        if ids["phones"] or hist_ent("phones") or caf_default:
            return phone_calls("caf_lookup", "caf_lookup")
        if sensitive:
            return done("sensitive", [], refuse="sensitive")
        return clar("caf_lookup", "number")

    # ---- IPDR
    if R_IP.search(t) or ids["ips"]:
        p = {}
        if ids["ips"]:
            p["ip"] = ids["ips"][0]
        if ids["phones"]:
            p["number"] = ids["phones"][0]
        elif not ids["ips"]:
            h = hist_ent("phones")
            if h:
                p["number"] = h; hist_used.append("number")
        p.update(date_params)
        return done("ip_sessions", [{"tool": "ip_sessions", "params": p}])

    # ---- bank accounts
    if acc or (pronoun and re.search(r"account|கணக்கு", t) and hist_ent("accounts")):
        a = acc[0] if acc else hist_ent("accounts")
        if not acc:
            hist_used.append("account")
        af = _amount_filters(q)
        wants_txn = R_TXN.search(t) or af or dts["days"] or dts["range"]
        if len(acc) >= 2:
            p = {"account": acc[0], "counterparty": acc[1], **_amount_filters(q)}
            if R_CRIT["debit"].search(t):
                p["direction"] = "debit"
            elif R_CRIT["credit"].search(t):
                p["direction"] = "credit"
            return done("txn_search", [{"tool": "txn_search", "params": p}])
        if wants_txn and not (R_ACCSUM.search(t) and not af and not R_TXN.search(t)):
            p = {"account": a, **af, **date_params}
            if R_CRIT["credit"].search(t) and not R_CRIT["debit"].search(t):
                p["direction"] = "credit"
            elif R_CRIT["debit"].search(t) and not R_CRIT["credit"].search(t):
                p["direction"] = "debit"
            return done("txn_search", [{"tool": "txn_search", "params": p}])
        return done("account_summary", [{"tool": "account_summary", "params": {"account": a}}])

    # ---- calls in a date range without any other qualifier
    if (ids["phones"] or hist_ent("phones")) and R_CALLWORD.search(t) and (dts["days"] or dts["range"]):
        return phone_calls("calls_in_window", "calls_in_window", **date_params)

    # ---- generic number questions
    pron_num = bool(R_PRON_NUM.search(t))
    if ids["phones"] or (pronoun and hist_ent("phones")) or (R_PROFILE.search(t) and (domain or pronoun or re.search(r"\b(he|she|they)\b|அவன்|அவள்|அவர்|இவன்|இவர்|\b(avan|aval|avar|ivan|ivar)\b", t))) or (pron_num and default_num):
        if R_TXN.search(t) and not ids["phones"]:
            return done("unknown", [], refuse="unknown")
        num = need("phones", "number", allow_default=bool(pron_num or R_SUSPECTW.search(t)))
        if not num:
            return clar("number_profile", "number")
        calls = [{"tool": "number_profile", "params": {"number": num}}, {"tool": "top_contacts", "params": {"number": num, "limit": 5}}]
        return done("number_profile", calls)

    # ---- bare follow-up that only changes the date / time / number
    if history and (dts["days"] or dts["range"] or times or R_PRONOUN.search(t)):
        prev = next((m for m in reversed(history) if m.get("role") == "user"), None)
        if prev:
            base = route(prev["content"], history[:history.index(prev)], ctx, ref_date)
            if base.calls and base.intent not in ("number_profile",):
                calls = []
                for c in base.calls:
                    params = dict(c["params"])
                    params.update(date_params)
                    if times and "start_time" in params:
                        params["start_time"], params["end_time"] = times
                    if ids["phones"] and "number" in params:
                        params["number"] = ids["phones"][0]
                    calls.append({"tool": c["tool"], "params": params})
                hist_used.append("intent")
                return done(base.intent, calls)
    return done("unknown", [], refuse="unknown")


def _date_params(dts: dict) -> dict:
    """start_date/end_date params from extracted dates (single day -> same start and end)."""
    if dts["range"]:
        a, b = dts["range"]
        return {"start_date": a.isoformat(), "end_date": b.isoformat()}
    if len(dts["days"]) == 1:
        return {"start_date": dts["days"][0].isoformat(), "end_date": dts["days"][0].isoformat()}
    return {}


def _cross_case_plan(t: str, ids: dict, done) -> "Plan":
    """Cross-case question phrased as a link / connection; narrows the kind when an identifier type is named."""
    if ids["ips"] or re.search(r"\bip\b|ஐபி|public ip", t):
        p = {"ip": ids["ips"][0]} if ids["ips"] else {}
        return done("ip_cross_match", [{"tool": "ip_cross_match", "params": p}])
    p = {}
    if re.search(r"imei|ஐஎம்இஐ|handset|சாதன", t):
        p["kind"] = "IMEI"
    elif re.search(r"account|கணக்கு|a/c", t):
        p["kind"] = "ACCOUNT"
    for key, kind in (("imeis", "IMEI"), ("accounts", "ACCOUNT"), ("phones", "PHONE")):
        if ids[key]:
            p["kind"], p["value"] = kind, ids[key][0]
            break
    return done("cross_case_matches", [{"tool": "cross_case_matches", "params": p}])


def _victim_focus(t: str, ids: dict, dts: dict, times) -> str | None:
    """Which victim_summary angle a question asks for (loss / account / first / final / count), or None."""
    if ids["phones"] or ids["accounts"] or ids["imeis"] or ids["ips"] or times or R_CALLWORD.search(t):
        return None
    if R_NEAR.search(t) or R_TRAIL_STRICT.search(t):
        return None
    if R_MULE.search(t) and (R_FIRSTW.search(t) or R_FIRSTRCV.search(t)) and R_EXCEPT.search(t):
        return None      # "mule accounts besides the first receiver": the mule list, not the victim's first transfer
    v = bool(R_VICTIM.search(t))
    money_w = bool(R_MONEYW.search(t))
    acc_w = bool(R_ACCW.search(t))
    if (v or money_w) and R_COUNTW.search(t) and re.search(r"transfer|transferred|sent|paid|payments?|transactions?|txns?|anuppi\w*|அனுப்ப|பரிமாற்ற|பரிவர்த்தனை|செலுத்த", t) \
            and (v or money_w):
        return "count"
    if (money_w or acc_w or v or re.search(r"transfer|transaction|txn|payment|beneficiar|receiv|போன|சென்ற|pona|ponuchu|poyiduchu", t)):
        if R_FINALW.search(t) and (money_w or acc_w):
            return "final"
        if R_FIRSTW.search(t) and (money_w or acc_w or v) and not R_FINALW.search(t) and re.search(
                r"go|went|gone|sent|transfer|transaction|txn|payment|receiv|amount|how much|போன|சென்ற|கணக்கு|பரிவர்த்தனை|பரிமாற்ற|எவ்வளவு|தொகை|account|enga|எங்க|எந்த|which|where|beneficiar|pona|ponuchu|a/c", t):
            return "first"
    if R_LOSS.search(t) and (v or money_w or re.search(r"total|how much|எவ்வளவு|மொத்த|evlo", t)):
        return "loss"
    if v and acc_w and not re.search(r"balance|இருப்பு", t) and re.search(r"number|no\b|எண்|enn|detail|விவரம்|which|what|enna|என்ன|எது|evlo|ethu|yethu|bank|வங்கி|holder|name|பெயர்", t):
        return "account"
    if v and re.search(r"who is|யார்|yaar|yaaru|name of|பெயர்|peyar", t):
        return "account"
    if re.search(r"(how much|total|எவ்வளவு|மொத்த|evlo).{0,30}(money|amount|funds|பணம்|தொகை|panam).{0,30}(transferred|sent|moved|taken|அனுப்ப|மாற்ற|எடுக்க)", t):
        return "loss"
    if v and re.search(r"summary|details?|overview|info\b|brief|விவரம்|பற்றி|சுருக்கம்|vivaram|pathi\b", t):
        return "all"
    if v and money_w and re.search(r"how much|total|எவ்வளவு|மொத்த|evlo|amount|தொகை", t):
        return "loss"
    return None


R_TRAIL_STRICT = re.compile(r"money trail|follow the (money|funds?)|trace (the )?(money|funds?)|பணப்?\s?பாதை|பணத்தின் (வழி|ஓட்டம்|பாதை)", re.I)


def _flow_direction(t: str, acc: list[str], dts: dict, q: str) -> str | None:
    """'out' / 'in' / 'both' when the question is about who one account sent money to / received it from."""
    if len(acc) >= 2 or re.search(r"transactions?|txns?|statement|ledger|withdraw|trail|chain|trace|follow|layer|பரிவர்த்தனை|பாதை|தடம்", t):
        return None
    if dts["days"] or dts["range"] or _amount_filters(q):
        return None
    out_m, in_m = R_FLOW_OUT.search(t), R_FLOW_IN.search(t)
    if R_FLOW_BOTH.search(t) and (out_m or in_m or R_ACCW.search(t)):
        return "both"
    if re.search(r"(received|got|credited).{0,30}(from whom|who\b)|from whom|source of|funded by|who funded|யாரிடமிருந்து|எங்கிருந்து", t):
        return "in"
    if re.search(r"(received|got|receive|credited)\s+(the )?(money|funds?|amount|payments?)\s+from|which accounts? (received|got)", t):
        return "out"
    if in_m and not out_m:
        return "in"
    if out_m:
        return "in" if re.search(r"(who|which accounts?|which people)\s+(has |have |had )?(sent|send|transferred|paid|credited|deposited|gave)", t) else "out"
    return None
