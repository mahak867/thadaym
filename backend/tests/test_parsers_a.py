"""Unit tests for the parser building blocks (no database needed)."""
import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from a_fixtures import a_synth  # noqa: F401
from thadayam.parsers import ParseContext, get_layout, load_layouts, parse_file
from thadayam.parsers.common import (amount_flag, norm_digits, norm_phone, parse_datetime, parse_decimal,
                                     parse_int, parse_time)
from thadayam.parsers.layout import detect_layout
from thadayam.parsers.narration import parse_narration


@pytest.mark.parametrize("raw,expected", [
    ("9876543210", "9876543210"), ("+91 98765 43210", "9876543210"), ("919876543210", "9876543210"),
    ("09876543210", "9876543210"), ("0091-9876543210", "9876543210"), (9876543210, "9876543210"),
    (9876543210.0, "9876543210"), ("98765-43210", "9876543210"), ("5876543210", "5876543210"),
    ("1800 123 456", "1800123456"), ("AX-AIRTEL", "AX-AIRTEL"), ("+44 7911 123456", "+447911123456"),
    ("", None), (None, None), ("  ", None),
])
def test_norm_phone(raw, expected):
    assert norm_phone(raw) == expected


def test_norm_digits_and_numbers():
    assert norm_digits(352914100926399.0) == "352914100926399"
    assert norm_digits(" 35-2914 ") == "352914"
    assert norm_digits("") is None
    assert parse_int("1,200") == 1200 and parse_int("00:01:05") == 65 and parse_int(None) is None
    with pytest.raises(ValueError):
        parse_int("abc")


@pytest.mark.parametrize("raw,expected", [
    ("38,00,000.00", "3800000.00"), ("Rs. 1,00,000", "100000"), ("₹49,000.50", "49000.50"),
    ("(250.00)", "-250.00"), ("500.00 Dr", "500.00"), (1234.5, "1234.5"), ("", None), ("-", None),
])
def test_parse_decimal(raw, expected):
    got = parse_decimal(raw)
    assert (got is None and expected is None) or got == Decimal(expected)


@pytest.mark.parametrize("bad", ["12O00", "NA", "1,2x,000", "abc", "NaN"])
def test_parse_decimal_rejects(bad):
    with pytest.raises(ValueError):
        parse_decimal(bad)


def test_amount_flag():
    assert amount_flag("1,000.00 Cr") == "CR" and amount_flag("12.00") is None


def test_dates_and_times():
    dt, fmt = parse_datetime("15-Mar-2026 10:11:12", ("%d-%b-%Y %H:%M:%S",))
    assert dt == datetime(2026, 3, 15, 10, 11, 12) and "%H" in fmt
    assert parse_datetime(datetime(2026, 1, 2, 3, 4, 5), ())[0] == datetime(2026, 1, 2, 3, 4, 5)
    assert parse_datetime(46100.5, ())[0].year == 2026          # Excel serial
    for bad in ("31-04-2026", "N/A", "", "2026-13-45"):
        with pytest.raises(ValueError):
            parse_datetime(bad, ("%d-%m-%Y", "%Y-%m-%d"))
    assert parse_time("03:59:59", ("%H:%M:%S",)).hour == 3
    assert parse_time(0.5, ()).hour == 12 and parse_time(None, ()) is None


@pytest.mark.parametrize("narr,mode,cp,ref", [
    ("UPI/DR/412345678901/RAVI K/okaxis/ravik@okaxis", "UPI", "ravik@okaxis", "412345678901"),
    ("TO TRANSFER-UPI/DR/412345678901/ARUN PRAKASH S/idib/6895559797123@IDIB000C017.ifsc.npci", "UPI",
     "6895559797123", "412345678901"),
    ("IMPS/P2A/412345678901/ARUN PRAKASH/IDIB000C017/68955597971", "IMPS", "68955597971", "412345678901"),
    ("IMPS-CR-412345678901-KARTHIK RAJA M-IOBA0001481-01147104974650", "IMPS", "01147104974650", "412345678901"),
    ("NEFT/HDFCN26071234567/ACME SALARY/HDFC0000001", "NEFT", "ACME SALARY", "HDFCN26071234567"),
    ("UPI/412345678901/CR/DIVYA/oksbi/divya.r@oksbi", "UPI", "divya.r@oksbi", "412345678901"),
    ("ATM/CASH WDL/38942197/COIMBATORE", "ATM", None, None),
    ("POS/AMAZON/440023", "CARD", None, None),
    ("INT.PD:SB INTEREST CREDIT", "OTHER", None, None),
])
def test_narration(narr, mode, cp, ref):
    n = parse_narration(narr)
    assert (n.mode, n.counterparty, n.ref) == (mode, cp, ref)


def test_narration_name_only_upi():
    n = parse_narration("UPI/DR/412345678901/SWIGGY/icici")
    assert n.counterparty == "SWIGGY" and n.mode == "UPI"


def test_layout_maps_load_and_are_yaml_only():
    layouts = load_layouts()
    assert {"airtel_cdr_v1", "jio_cdr_v1", "generic_ipdr_v1", "generic_caf_v1", "sbi_csv_v1", "indianbank_xlsx_v1",
            "iob_pdf_v1", "canara_xlsx_v1"} <= set(layouts)
    for lay in layouts.values():
        assert lay.required and all(r in lay.fields for r in lay.required)


def test_detect_layout_header_found_after_preamble():
    rows = [(None, None, 1, ["Some title"]), (None, None, 2, []),
            (None, None, 3, ["Calling No", "Called No", "Call Date", "Call Time", "Call Type"])]
    lay, score = detect_layout(rows, "CSV")
    assert lay is not None and lay.id == "airtel_cdr_v1" and score >= 5
    assert detect_layout([(None, None, 1, ["foo", "bar"])], "CSV")[0] is None


def _write_csv(path: Path, rows, enc="utf-8", delim=","):
    with open(path, "w", newline="", encoding=enc) as fh:
        csv.writer(fh, delimiter=delim).writerows(rows)


def _parse(path, kind, layout_id):
    ctx = ParseContext()
    out = list(parse_file(path, kind, get_layout(layout_id), ctx))
    return out, ctx


def test_cdr_semicolon_cp1252_and_direction_logic(tmp_path):
    p = tmp_path / "x.csv"
    _write_csv(p, [["Calling No", "Called No", "Call Date", "Call Time", "Dur(s)", "Call Type", "IMEI", "Fwd To"],
                   ["+91 98765 43210", "9123456780", "01-03-2026", "10:00:00", "30", "MOC", "352914100926399", ""],
                   ["9123456780", "98765 43210", "01-03-2026", "11:00", "20", "MTC", "", ""],
                   ["9123456780", "9876543210", "02-03-2026", "01:00:00", "", "CFW", "", "9000000001"],
                   ["AX-AIRTEL", "9876543210", "02-03-2026", "12:00:00", "0", "SMS-MT", "", ""],
                   ["9876543210", "9123456780", "03-03-2026", "12:00:00", "0", "WEIRD", "", ""]],
               enc="cp1252", delim=";")
    out, ctx = _parse(p, "CSV", "airtel_cdr_v1")
    ok = [o.data for o in out if o.ok]
    assert ctx.rows_read == 5 and len(ok) == 4 and not out[-1].ok and "call type" in out[-1].reason
    assert (ok[0]["target_no"], ok[0]["other_no"], ok[0]["call_type"]) == ("9876543210", "9123456780", "MO")
    assert (ok[1]["target_no"], ok[1]["other_no"], ok[1]["call_type"]) == ("9876543210", "9123456780", "MT")
    assert ok[2]["call_type"] == "FWD" and ok[2]["fwd_to"] == "9000000001" and ok[2]["target_no"] == "9876543210"
    assert ok[3]["call_type"] == "SMS_MT" and ok[3]["other_no"] == "AX-AIRTEL"
    assert ok[0]["imei"] == "352914100926399" and ok[0]["start_ts"] == datetime(2026, 3, 1, 10, 0)


def test_bank_csv_signed_balance_and_footer_rows(tmp_path):
    p = tmp_path / "acct_30112233445.csv"
    _write_csv(p, [["State Bank of India"], ["Account Name :", "TEST HOLDER"],
                   ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"],
                   ["", "", "Opening Balance", "", "", "", "1,000.00"],
                   ["01-03-2026", "01-03-2026", "UPI/DR/412345678901/SHOP/ybl/shop@ybl", "", "250.00", "", "750.00"],
                   ["02-03-2026 10:30:00", "02-03-2026", "NEFT/HDFCN26071234567/EMPLOYER/HDFC0000001", "", "",
                    "5,00,000.00", "5,00,750.00"],
                   ["", "", "Closing Balance", "", "", "", "5,00,750.00"]])
    out, ctx = _parse(p, "CSV", "sbi_csv_v1")
    ok = [o.data for o in out if o.ok]
    assert ctx.rows_read == 2 and len(ok) == 2
    assert ok[0]["account_no"] == "30112233445" and ok[0]["holder_name"] == "TEST HOLDER"  # from file name / header
    assert ok[0]["has_time"] is False and ok[1]["has_time"] is True
    assert ok[0]["debit"] == Decimal("250.00") and ok[1]["credit"] == Decimal("500000.00")
    assert ok[1]["mode"] == "NEFT" and ok[1]["utr_or_ref"] == "HDFCN26071234567"
    assert ctx.warnings and "file name" in ctx.warnings[0]


def test_bank_without_account_number_fails_cleanly(tmp_path):
    p = tmp_path / "statement.csv"
    _write_csv(p, [["State Bank of India"], ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit",
                                            "Credit", "Balance"],
                   ["01-03-2026", "", "x", "", "1.00", "", "1.00"]])
    with pytest.raises(Exception, match="account number"):
        list(parse_file(p, "CSV", get_layout("sbi_csv_v1"), ParseContext()))


def test_missing_header_raises(tmp_path):
    p = tmp_path / "x.csv"
    _write_csv(p, [["a", "b"], ["1", "2"]])
    with pytest.raises(Exception, match="header"):
        list(parse_file(p, "CSV", get_layout("airtel_cdr_v1"), ParseContext()))


def test_caf_keyvalue_text(tmp_path):
    p = tmp_path / "caf.txt"
    p.write_text("Customer Application Form\nMobile Number : 9876543210\nSubscriber Name : A B\n"
                 "Address : 1 Main Road,\nSalem - 636001\nID Proof Type : Aadhaar\nID Proof Number : 1234 5678 9012\n"
                 "Date of Birth : 01/02/1990\nOperator : Airtel\n")
    out, ctx = _parse(p, "TEXT", "generic_caf_form_v1")
    assert len(out) == 1 and out[0].ok
    d = out[0].data
    assert d["address"] == "1 Main Road, Salem - 636001" and d["id_number"] == "123456789012"
    assert d["msisdn"] == "9876543210" and str(d["dob"]) == "1990-02-01"


def test_legacy_xls_via_libreoffice(a_synth, tmp_path):
    """Legacy .xls is read with xlrd (converted from the synthetic XLSX when LibreOffice exists)."""
    import shutil
    import subprocess

    from thadayam.intake.detect import detect_kind, guess_record

    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("soffice not installed")
    src = a_synth.root / "case_A/cdr/jio_cdr_suspect2.xlsx"
    subprocess.run([soffice, "--headless", "--convert-to", "xls", "--outdir", str(tmp_path), str(src)],
                   check=True, capture_output=True, timeout=180)
    p = tmp_path / "jio_cdr_suspect2.xls"
    assert detect_kind(p)[:2] == ("XLS", "READY")
    assert guess_record(p, "XLS")[:2] == ("CDR", "jio_cdr_v1")
    out, ctx = _parse(p, "XLS", "jio_cdr_v1")
    exp = a_synth.a["row_counts"]["cdr/jio_cdr_suspect2.xlsx"]
    assert ctx.rows_read == exp["read"] and sum(o.ok for o in out) == exp["ok"]
