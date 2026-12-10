"""Bank narration parsing: payment mode, counterparty and UTR/RRN reference."""
from __future__ import annotations

import re
from dataclasses import dataclass

IFSC_VPA_RE = re.compile(r"(\d{9,18})@([A-Za-z]{4}0[A-Za-z0-9]{6})\.ifsc\.npci", re.I)
VPA_RE = re.compile(r"(?<![\w.\-])([A-Za-z0-9][A-Za-z0-9._\-]{0,40}@[A-Za-z][A-Za-z0-9.\-]{1,30})")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
RRN_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
ACCT_RE = re.compile(r"(?<![A-Za-z0-9@])\d{9,18}(?![A-Za-z0-9@])")
UTR_RE = re.compile(r"\b[A-Z]{4}(?=[A-Z0-9]*\d{6})[A-Z0-9]{10,22}\b")

_MODES = [
    ("UPI", re.compile(r"\bUPI\b", re.I)),
    ("IMPS", re.compile(r"\bIMPS\b", re.I)),
    ("NEFT", re.compile(r"\bNEFT\b", re.I)),
    ("RTGS", re.compile(r"\bRTGS\b", re.I)),
    ("ATM", re.compile(r"\b(ATM|NFS|CASH\s*WDL|CASH\s*WITHDRAWAL)\b", re.I)),
    ("CASH", re.compile(r"\b(CASH\s*DEP(OSIT)?|BY\s*CASH|CDM)\b", re.I)),
    ("CARD", re.compile(r"\b(POS|ECOM|PUR|DEBIT\s*CARD|CARD)\b", re.I)),
]
_NOISE_TOKENS = re.compile(
    r"^(UPI|IMPS|NEFT|RTGS|DR|CR|P2A|P2P|P2M|P2V|TO|BY|TRANSFER|IN|OUT|DEBIT|CREDIT|MOB|MOBILE|ATM|CASH|WDL)$", re.I)


@dataclass
class Narration:
    """Result of parsing one narration string."""

    mode: str
    counterparty: str | None
    ref: str | None
    vpa: str | None = None
    account: str | None = None
    name: str | None = None


def parse_narration(narr: str | None) -> Narration:
    """Extract ``mode``, ``counterparty`` and ``ref`` from a bank narration.

    Counterparty preference: account number (IMPS/NEFT, or UPI to ``acct@IFSC.ifsc.npci``)
    > UPI VPA > counterparty name. ``ref`` is the 12-digit UPI/IMPS RRN or a NEFT/RTGS UTR.
    """
    text = re.sub(r"(?i)^\s*(TO|BY)\s+TRANSFER\s*-?\s*", "", (narr or "").strip())
    if not text:
        return Narration("OTHER", None, None)
    mode = "OTHER"
    for m, rx in _MODES:
        if rx.search(text):
            mode = m
            break

    acct_from_vpa = None
    m = IFSC_VPA_RE.search(text)
    scrub = text
    if m:
        acct_from_vpa = m.group(1)
        scrub = scrub.replace(m.group(0), " ")
    vpa_m = VPA_RE.search(scrub)
    vpa = vpa_m.group(1).lower() if vpa_m else None
    if vpa_m:
        scrub = scrub.replace(vpa_m.group(0), " ")

    ref = None
    if mode in ("UPI", "IMPS"):
        rm = RRN_RE.search(scrub)
        ref = rm.group(0) if rm else None
    elif mode in ("NEFT", "RTGS"):
        um = UTR_RE.search(scrub.upper())
        ref = um.group(0) if um else None
    if ref is None and mode in ("UPI", "IMPS", "NEFT", "RTGS"):
        rm = RRN_RE.search(scrub)
        ref = rm.group(0) if rm else None

    account = acct_from_vpa
    if account is None:
        for am in ACCT_RE.finditer(scrub):
            if am.group(0) != ref:
                account = am.group(0)
                break

    name = None
    sep = "/" if "/" in text else "-"
    for tok in (t.strip() for t in text.split(sep)):
        if not tok or _NOISE_TOKENS.match(tok):
            continue
        if re.fullmatch(r"[\d\s.]+", tok) or IFSC_RE.fullmatch(tok.upper()) or (ref and ref in tok):
            continue
        if "@" in tok or (ref and tok == ref):
            continue
        if re.fullmatch(r"[a-z]{3,12}", tok):  # bank handle such as okaxis / sbin / ybl
            continue
        if re.search(r"[A-Za-z]{3,}", tok) and not UTR_RE.fullmatch(tok.upper()):
            name = re.sub(r"\s+", " ", tok).upper()
            break

    if mode in ("ATM", "CASH", "CARD", "OTHER") and not (vpa or account):
        counterparty = None
    elif account and (mode != "UPI" or acct_from_vpa):
        counterparty = account
    elif vpa:
        counterparty = vpa
    elif account:
        counterparty = account
    else:
        counterparty = name
    return Narration(mode, counterparty, ref, vpa, account, name)
