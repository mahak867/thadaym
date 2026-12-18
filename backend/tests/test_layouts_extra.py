"""Vi / BSNL CDR and HDFC / ICICI / Axis / KVB statement layouts (synthetic fixtures, no database)."""
import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from thadayam.intake.detect import detect_kind, guess_record
from thadayam.parsers import ParseContext, get_layout, parse_file
from thadayam.parsers.layout import detect_layout
from thadayam.parsers.narration import parse_narration

FIX = Path(__file__).parent / "fixtures" / "layouts"

# file -> (layout id, record type, ok rows, rejected rows)
CASES = {
    "vi_cdr.csv": ("vi_cdr_v1", "CDR", 26, 2),
    "bsnl_cdr.csv": ("bsnl_cdr_v1", "CDR", 26, 2),
    "hdfc_statement.xlsx": ("hdfc_xlsx_v1", "BANK", 24, 3),
    "icici_statement.csv": ("icici_csv_v1", "BANK", 25, 2),
    "axis_statement.csv": ("axis_csv_v1", "BANK", 25, 2),
    "kvb_statement.xlsx": ("kvb_xlsx_v1", "BANK", 25, 2),
}


def run(name: str):
    path = FIX / name
    kind, _status, _why = detect_kind(path)
    _rt, lid, _note = guess_record(path, kind)
    ctx = ParseContext()
    rows = list(parse_file(path, kind, get_layout(lid), ctx))
    return rows, ctx


@pytest.mark.parametrize("name", CASES)
def test_detection_picks_layout(name):
    lid, rtype, _ok, _bad = CASES[name]
    path = FIX / name
    kind, status, _ = detect_kind(path)
    assert status == "READY"
    assert guess_record(path, kind) == (rtype, lid, None)


@pytest.mark.parametrize("name", CASES)
def test_counts_and_reasons(name):
    _lid, _rt, n_ok, n_bad = CASES[name]
    rows, ctx = run(name)
    ok = [r for r in rows if r.ok]
    bad = [r for r in rows if not r.ok]
    assert (len(ok), len(bad)) == (n_ok, n_bad)
    assert ctx.rows_read == len(rows)
    for r in bad:  # rejected, with a reason and the raw text, not a crash
        assert r.reason and r.raw and r.data is None


def test_header_only_detection_does_not_confuse_similar_layouts():
    """BSNL headers also fit the Airtel alias list; SBI-like KVB headers fit SBI. The richer map must win."""
    def rows(*cells):
        return [(None, None, 1, list(cells))]
    lay, _ = detect_layout(rows("CALLING_NO", "CALLED_NO", "CALL_DATE", "CALL_TIME", "DURATION", "CALL_TYPE",
                                "CELL_ID", "IMEI", "IMSI", "LRN"), "CSV")
    assert lay.id == "bsnl_cdr_v1"
    lay, _ = detect_layout(rows("Calling No", "Called No", "Call Date", "Call Time", "Call Type"), "CSV")
    assert lay.id == "airtel_cdr_v1"
    lay, _ = detect_layout(rows("Target No", "B Party No", "Call Date", "Call Time", "Call Type"), "CSV")
    assert lay.id == "vi_cdr_v1"
    lay, _ = detect_layout(rows("Txn Date", "Value Date", "Description", "Ref No", "Debit", "Credit", "Balance"), "XLSX")
    assert lay.id == "kvb_xlsx_v1"
    lay, _ = detect_layout(rows("Txn Date", "Description", "Ref No", "Debit", "Credit", "Balance"), "XLSX")
    assert lay.id == "sbi_csv_v1"
    lay, _ = detect_layout(rows("Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.",
                                "Closing Balance"), "XLSX")
    assert lay.id == "hdfc_xlsx_v1"


# ----------------------------- CDR -----------------------------
def test_vi_values():
    rows, _ = run("vi_cdr.csv")
    a, b, c = rows[0].data, rows[1].data, rows[2].data
    assert (a["target_no"], a["other_no"], a["call_type"]) == ("9812300001", "9876501234", "MO")  # "+91 98123 00001"
    assert a["start_ts"] == datetime(2026, 3, 5, 23, 59, 58) and a["duration_s"] == 125
    assert a["imei"] == "353918101234560" and a["imsi"] == "404450000123456"
    assert a["cell_id"] == "404-45-10231-4021" and a["operator"] == "Vi"
    assert (b["call_type"], b["target_no"], b["other_no"]) == ("MT", "9812300001", "9123456780")
    assert b["start_ts"] == datetime(2026, 3, 5, 0, 0, 7)
    assert (c["call_type"], c["other_no"], c["duration_s"]) == ("SMS_MO", "8899776655", 0)
    assert {r.data["call_type"] for r in rows if r.ok} == {"MO", "MT", "SMS_MO", "SMS_MT"}
    reasons = [r.reason for r in rows if not r.ok]
    assert "invalid date '31-02-2026'" in reasons and "unknown call type 'XYZ'" in reasons


def test_bsnl_values():
    rows, _ = run("bsnl_cdr.csv")
    a, b = rows[0].data, rows[1].data
    assert (a["target_no"], a["other_no"], a["call_type"]) == ("9490011122", "9876501234", "MO")  # 919876501234
    assert a["start_ts"] == datetime(2026, 4, 3, 18, 30, 5)
    assert a["duration_s"] == 125                      # "00:02:05"
    assert a["operator"] == "BSNL" and a["cell_id"] == "4041-7733-100" and a["imsi"] == "404380123456789"
    # MTC: target is the called number; 03-APR-2026 date style
    assert (b["call_type"], b["target_no"], b["other_no"]) == ("MT", "9490011122", "9876501234")  # 09876501234
    assert b["start_ts"] == datetime(2026, 4, 3, 0, 0, 9) and b["duration_s"] == 61
    reasons = " ".join(r.reason for r in rows if not r.ok)
    assert "32/04/2026" in reasons and "25:61:00" in reasons


def test_malformed_row_in_the_middle_does_not_stop_the_batch(tmp_path):
    src = (FIX / "vi_cdr.csv").read_text().splitlines()
    src.insert(5, "9812300001,9876501234,not-a-date,10:00:00,30,MOC,c1,c2,1,2,N")
    p = tmp_path / "vi_mid.csv"
    p.write_text("\n".join(src) + "\n")
    ctx = ParseContext()
    rows = list(parse_file(p, "CSV", get_layout("vi_cdr_v1"), ctx))
    assert len(rows) == 29 and sum(1 for r in rows if not r.ok) == 3
    assert not rows[2].ok and rows[3].ok and rows[-3].ok


# ----------------------------- bank -----------------------------
def txn(name, i):
    rows, _ = run(name)
    return rows[i].data


def test_hdfc_values():
    rows, _ = run("hdfc_statement.xlsx")
    a, b, c = (r.data for r in rows[:3])
    assert a["bank"] == "HDFC Bank" and a["account_no"] == "00001234567890123" and a["holder_name"] == "MAHAK SHARMA"
    assert a["txn_ts"] == datetime(2026, 4, 5) and a["has_time"] is False   # dd/mm/yy
    assert (a["debit"], a["credit"], a["balance"]) == (Decimal("1500"), Decimal("0"), Decimal("98500"))
    assert (a["mode"], a["counterparty"], a["utr_or_ref"]) == ("UPI", "ravik@okaxis", "412345678901")
    assert (b["mode"], b["counterparty"], b["utr_or_ref"], b["credit"]) == (
        "NEFT", "ACME LTD", "SBINR52026010112345", Decimal("45000"))
    assert (c["mode"], c["counterparty"], c["utr_or_ref"], c["debit"]) == (
        "IMPS", "ARUN PRAKASH", "412345678903", Decimal("2500.5"))
    reasons = [r.reason for r in rows if not r.ok]
    assert any("31/02/26" in x for x in reasons) and any("12O0" in x for x in reasons)
    assert "no debit or credit amount" in reasons
    assert not any("Closing Balance" in (r.raw or "") for r in rows)  # summary row skipped, not rejected


def test_icici_values():
    rows, _ = run("icici_statement.csv")
    a, b, c = (r.data for r in rows[:3])
    assert a["bank"] == "ICICI Bank" and a["account_no"] == "123456789012"
    assert a["txn_ts"] == datetime(2026, 4, 5)
    assert (a["debit"], a["credit"], a["balance"]) == (Decimal("1500.00"), Decimal("0"), Decimal("98500.00"))
    assert (a["mode"], a["counterparty"], a["utr_or_ref"]) == ("UPI", "ravik@ybl", "412345678901")
    assert (b["mode"], b["counterparty"], b["utr_or_ref"]) == ("IMPS", "RAVI KUMAR", "412345678903")  # MMT/IMPS/..
    assert b["credit"] == Decimal("200000.00") and b["balance"] == Decimal("298500.00")   # Indian grouping
    assert (c["mode"], c["counterparty"], c["utr_or_ref"]) == ("NEFT", "ACME LTD", "ICIN26012345678")
    reasons = [r.reason for r in rows if not r.ok]
    assert any("30/02/2026" in x for x in reasons) and any("'abc'" in x for x in reasons)


def test_axis_values():
    rows, _ = run("axis_statement.csv")
    a, b, c = (r.data for r in rows[:3])
    assert a["bank"] == "Axis Bank" and a["account_no"] == "917010012345678" and a["holder_name"] == "MAHAK SHARMA"
    assert (a["debit"], a["credit"]) == (Decimal("1500.00"), Decimal("0"))
    assert (a["mode"], a["counterparty"], a["utr_or_ref"]) == ("UPI", "RAVI KUMAR", "412345678901")
    assert (b["mode"], b["counterparty"], b["utr_or_ref"], b["credit"]) == (
        "IMPS", "ARUN PRAKASH", "412345678903", Decimal("2500.00"))
    assert (c["mode"], c["counterparty"], c["utr_or_ref"]) == ("NEFT", "ACME LTD", "ICICN26012345678")
    assert c["debit"] == Decimal("10000.00") and c["balance"] == Decimal("91000.00")
    reasons = [r.reason for r in rows if not r.ok]
    assert "invalid date '32-04-2026'" in reasons and "no debit or credit amount" in reasons


def test_kvb_values():
    rows, _ = run("kvb_statement.xlsx")
    a, b, c = (r.data for r in rows[:3])
    assert a["bank"] == "Karur Vysya Bank" and a["account_no"] == "1234135000012345"
    assert (a["mode"], a["counterparty"], a["utr_or_ref"], a["debit"]) == (
        "UPI", "ravik@okaxis", "412345678901", Decimal("1500"))
    assert (b["mode"], b["counterparty"], b["utr_or_ref"], b["credit"]) == (
        "IMPS", "50100123456789", "412345678903", Decimal("2500"))
    assert (c["mode"], c["counterparty"], c["utr_or_ref"]) == ("NEFT", "ACME LTD", "SBINR52026010112345")
    reasons = [r.reason for r in rows if not r.ok]
    assert any("31-02-2026" in x for x in reasons) and any("ten rupees" in x for x in reasons)


@pytest.mark.parametrize("narr,mode,cp,ref", [
    # HDFC
    ("UPI-RAVI KUMAR-ravik@okaxis-HDFC0000123-412345678901-UPI", "UPI", "ravik@okaxis", "412345678901"),
    ("UPI-SELVI M-9876501234@ybl-YESB0YBLUPI-412345678902-Rent", "UPI", "9876501234@ybl", "412345678902"),
    ("NEFT CR-SBIN0001234-ACME LTD-MAHAK-SBINR52026010112345", "NEFT", "ACME LTD", "SBINR52026010112345"),
    ("NEFT DR-ICIC0000011-XYZ TRADERS PVT LTD-N123456789012-NETBANK", "NEFT", "XYZ TRADERS PVT LTD", "N123456789012"),
    ("RTGS DR-ICIC0000011-BIG CORP LTD-ICICR52026010112345-", "RTGS", "BIG CORP LTD", "ICICR52026010112345"),
    ("IMPS-412345678903-ARUN PRAKASH-HDFC-XXXXXXXXXX1234-fees", "IMPS", "ARUN PRAKASH", "412345678903"),
    # ICICI
    ("MMT/IMPS/412345678903/Rent/RAVI KUMAR/HDFC Bank", "IMPS", "RAVI KUMAR", "412345678903"),
    ("NEFT-ICIN26012345678-ACME LTD-/ATTN//INB", "NEFT", "ACME LTD", "ICIN26012345678"),
    ("RTGS-SBINR52026010112345-BIG CORP", "RTGS", "BIG CORP", "SBINR52026010112345"),
    ("UPI/RAVI KUMAR/ravik@okaxis/Payment/ICICI Bank/412345678904", "UPI", "ravik@okaxis", "412345678904"),
    # Axis
    ("UPI/P2M/412345678904/AMAZON PAY/Payment", "UPI", "AMAZON PAY", "412345678904"),
    ("RTGS/SBINR52026010112345/BIG CORP LTD", "RTGS", "BIG CORP LTD", "SBINR52026010112345"),
    # KVB
    ("UPI/CR/412345678905/DIVYA R/oksbi/divya.r@oksbi", "UPI", "divya.r@oksbi", "412345678905"),
    ("NEFT-SBIN0001234-ACME LTD-SBINR52026010112345", "NEFT", "ACME LTD", "SBINR52026010112345"),
    # no counterparty for cash / card
    ("ATM-CASH/KVB/123456/KARUR", "ATM", None, None),
])
def test_narration_bank_styles(narr, mode, cp, ref):
    n = parse_narration(narr)
    assert (n.mode, n.counterparty, n.ref) == (mode, cp, ref)
