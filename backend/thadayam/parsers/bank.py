"""Bank statement parser (CSV/XLSX/XLS/text PDF, many bank layouts via YAML maps)."""
from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from . import readers
from .base import ParsedRow, ParseContext, get, iter_data_rows, raw_text
from .common import (amount_flag, cell_str, norm_account, parse_datetime, parse_decimal,
                     parse_time)
from .layout import Layout, LayoutError
from .narration import parse_narration

COLUMNS = ["sheet", "row_no", "page_no", "bank", "account_no", "holder_name", "txn_ts", "has_time",
           "narration", "debit", "credit", "balance", "counterparty", "utr_or_ref", "mode"]

DEFAULT_DR = {"DR", "D", "DEBIT", "WITHDRAWAL", "W"}
DEFAULT_CR = {"CR", "C", "CREDIT", "DEPOSIT"}
_ZERO = Decimal("0")


def _preamble_value(layout: Layout, key: str, text: str) -> str | None:
    for pat in (layout.raw.get("preamble") or {}).get(key, []):
        m = re.search(pat, text)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip() or None
    return None


def parse(path: Path, file_kind: str, layout: Layout, ctx: ParseContext) -> Iterator[ParsedRow]:
    """Yield ParsedRow per transaction.

    The account number and holder come from the statement header (YAML regexes) with the
    file name as a fallback for the account number. Debit/credit may be two columns or
    one amount plus a Dr/Cr flag column. ``has_time`` is true when a time of day was
    present in the file for that row.
    """
    pre = readers.preamble_text(path, file_kind)
    account = _preamble_value(layout, "account_no", pre)
    if account is None:
        m = re.search(r"(?<!\d)(\d{9,18})(?!\d)", path.stem)
        if m:
            account = m.group(1)
            ctx.warn("account number taken from file name (not found in statement header)")
    if account is None:
        raise LayoutError("account number not found in statement header or file name")
    account = norm_account(account)
    holder = _preamble_value(layout, "holder_name", pre)
    dfmts = layout.date_formats
    tfmts = layout.time_formats
    dr_words = {w.upper() for w in (layout.raw.get("debit_flags") or DEFAULT_DR)}
    cr_words = {w.upper() for w in (layout.raw.get("credit_flags") or DEFAULT_CR)}
    rows = readers.iter_rows(path, file_kind)
    for sheet, page, row_no, cells, cm in iter_data_rows(rows, layout, ctx):
        try:
            dt, fmt = parse_datetime(get(cells, cm, "date"), dfmts)
            has_time = bool(fmt and re.search(r"%[HIMp]", fmt)) or (
                fmt is None and (dt.hour or dt.minute or dt.second) != 0)
            if "time" in cm:
                t = parse_time(get(cells, cm, "time"), tfmts)
                if t is not None:
                    dt = datetime.combine(dt.date(), t)
                    has_time = True
            debit = credit = _ZERO
            if "amount" in cm and "drcr" in cm:
                amt = parse_decimal(get(cells, cm, "amount"))
                flag = cell_str(get(cells, cm, "drcr")).upper().rstrip(".")
                if amt is None:
                    raise ValueError("missing amount")
                if flag in dr_words:
                    debit = abs(amt)
                elif flag in cr_words:
                    credit = abs(amt)
                else:
                    raise ValueError(f"unknown Dr/Cr flag {flag!r}")
            else:
                raw_d, raw_c = get(cells, cm, "debit"), get(cells, cm, "credit")
                d, c = parse_decimal(raw_d), parse_decimal(raw_c)
                debit, credit = abs(d) if d else _ZERO, abs(c) if c else _ZERO
                if "amount" in cm and not (debit or credit):
                    # single signed amount column, negative = debit
                    a = parse_decimal(get(cells, cm, "amount"))
                    if a is not None:
                        debit, credit = (abs(a), _ZERO) if a < 0 else (_ZERO, a)
            if not debit and not credit:
                raise ValueError("no debit or credit amount")
            balance = None
            braw = get(cells, cm, "balance")
            if braw is not None:
                try:
                    balance = parse_decimal(braw)
                    if balance is not None and amount_flag(braw) == "DR":
                        balance = -abs(balance)
                except ValueError:
                    ctx.warn("some balances were unreadable and stored empty")
            narr = get(cells, cm, "narration")
            narr = re.sub(r"\s+", " ", cell_str(narr)) if narr is not None else None
            pn = parse_narration(narr)
            ref_cell = get(cells, cm, "ref")
            ref = pn.ref or (cell_str(ref_cell) or None)
        except ValueError as exc:
            yield ParsedRow(False, sheet, row_no, page, raw=raw_text(cells), reason=str(exc))
            continue
        yield ParsedRow(True, sheet, row_no, page, data={
            "sheet": sheet, "row_no": row_no, "page_no": page, "bank": layout.bank,
            "account_no": account, "holder_name": holder, "txn_ts": dt, "has_time": has_time,
            "narration": narr, "debit": debit, "credit": credit, "balance": balance,
            "counterparty": pn.counterparty, "utr_or_ref": ref, "mode": pn.mode,
        })
