"""Intake end to end: scan, parse, integrity, identifiers, ground-truth checks (database needed)."""
import hashlib
import os
import shutil
from decimal import Decimal

import pytest

from a_fixtures import USER, a_conn, a_loaded, a_synth, fingerprint, new_case  # noqa: F401
from thadayam import audit, identifiers, intake


# ------------------------------------------------------------------ scan
def test_scan_inventory(a_loaded):
    files = {f["rel_path"]: f for f in a_loaded.a.files}
    gt = a_loaded.gt
    root = a_loaded.a.folder
    assert len(files) == 12  # 10 parseable + scanned pdf + amr
    for rel, f in files.items():
        assert f["sha256"] == hashlib.sha256((root / rel).read_bytes()).hexdigest()
        assert f["size_bytes"] == (root / rel).stat().st_size
    for rel in gt["needs_ocr_files"]:
        assert files[rel]["status"] == "NEEDS_OCR" and files[rel]["file_kind"] == "PDF_SCANNED"
    for rel in gt["unsupported_files"]:
        assert files[rel]["status"] == "UNSUPPORTED" and files[rel]["file_kind"] == "UNSUPPORTED"
        assert files[rel]["status_reason"]
    ready = {r for r, f in files.items() if f["status"] in ("READY", "PARSED")}
    assert ready == set(gt["row_counts"])
    kinds = {r: f["file_kind"] for r, f in files.items()}
    assert kinds["cdr/airtel_cdr_suspect.csv"] == "CSV" and kinds["cdr/jio_cdr_suspect2.xlsx"] == "XLSX"
    assert kinds["bank/iob_B1_statement.pdf"] == "PDF_TEXT" and kinds["caf/caf_jio_suspect2.pdf"] == "PDF_TEXT"


def test_scan_record_types_and_layouts(a_loaded):
    got = {f["rel_path"]: (f["record_type"], f["layout"]) for f in a_loaded.a.files}
    assert got["cdr/airtel_cdr_suspect.csv"] == ("CDR", "airtel_cdr_v1")
    assert got["cdr/airtel_cdr_imei_dump.csv"] == ("CDR", "airtel_cdr_v1")
    assert got["cdr/jio_cdr_suspect2.xlsx"] == ("CDR", "jio_cdr_v1")
    assert got["ipdr/airtel_ipdr_suspect.csv"] == ("IPDR", "generic_ipdr_v1")
    assert got["caf/caf_airtel_subscribers.xlsx"] == ("CAF", "generic_caf_v1")
    assert got["caf/caf_jio_suspect2.pdf"] == ("CAF", "generic_caf_form_v1")
    assert got["bank/sbi_victim_statement.csv"] == ("BANK", "sbi_csv_v1")
    assert got["bank/indianbank_A1_statement.xlsx"] == ("BANK", "indianbank_xlsx_v1")
    assert got["bank/iob_B1_statement.pdf"] == ("BANK", "iob_pdf_v1")
    assert got["bank/canara_B2_statement.xlsx"] == ("BANK", "canara_xlsx_v1")
    assert got["bank/scanned_C1_statement.pdf"][1] is None
    assert got["misc/voice_note.amr"][0] == "OTHER"


def test_scan_audited_with_hashes(a_loaded):
    conn = a_loaded.conn
    row = conn.execute("SELECT detail FROM audit_log WHERE action='SCAN' AND case_id=%s ORDER BY id LIMIT 1",
                       (a_loaded.a.case_id,)).fetchone()
    shas = {f["rel_path"]: f["sha256"] for f in row["detail"]["files"]}
    assert shas == {f["rel_path"]: f["sha256"] for f in a_loaded.a.files}
    assert audit.verify_chain(conn)["ok"]


def test_rescan_is_idempotent(a_loaded):
    conn = a_loaded.conn
    again = intake.scan(conn, a_loaded.a.case_id, USER)
    assert len(again) == len(a_loaded.a.files)
    assert all(f["status"] in ("PARSED", "NEEDS_OCR", "UNSUPPORTED") for f in again)
    assert {f["id"] for f in again} == {f["id"] for f in a_loaded.a.files}


# ------------------------------------------------------------------ parse
def test_parse_counts_match_ground_truth(a_loaded):
    gt = a_loaded.gt
    assert set(a_loaded.a.by_path) == set(gt["row_counts"])
    for rel, exp in gt["row_counts"].items():
        s = a_loaded.a.by_path[rel]
        assert s["status"] == "PARSED", (rel, s["warnings"])
        assert s["rows_read"] == exp["read"], rel
        assert s["rows_ok"] == exp["ok"], rel
        assert s["rows_rejected"] == gt["rejected_rows"].get(rel, 0), rel
        assert len(s["rejected_sample"]) == min(10, s["rows_rejected"])
    assert sum(s["rows_rejected"] for s in a_loaded.a.summaries) == 37


def test_evidence_files_updated_and_rejected_rows_stored(a_loaded):
    conn = a_loaded.conn
    for f in conn.execute("SELECT * FROM evidence_files WHERE case_id=%s AND status='PARSED'", (a_loaded.a.case_id,)):
        exp = a_loaded.gt["row_counts"][f["rel_path"]]
        assert (f["rows_read"], f["rows_ok"]) == (exp["read"], exp["ok"])
        assert f["parsed_at"] is not None
        n = conn.execute("SELECT count(*) n FROM rejected_rows WHERE file_id=%s", (f["id"],)).fetchone()["n"]
        assert n == f["rows_rejected"]
    bad = conn.execute("""SELECT r.* FROM rejected_rows r JOIN evidence_files f ON f.id=r.file_id
                          WHERE f.case_id=%s""", (a_loaded.a.case_id,)).fetchall()
    assert len(bad) == 37 and all(b["reason"] and b["raw"] for b in bad)
    assert all(b["row_no"] is not None for b in bad)
    pdf_rej = [b for b in bad if b["page_no"] is not None]
    assert len(pdf_rej) == 3                      # the 3 rejected IOB PDF rows carry page numbers


def test_row_counts_in_tables(a_loaded):
    conn, cid = a_loaded.conn, a_loaded.a.case_id
    q = lambda t: conn.execute(f"SELECT count(*) n FROM {t} WHERE case_id=%s", (cid,)).fetchone()["n"]
    rc = a_loaded.gt["row_counts"]
    assert q("cdr") == sum(v["ok"] for k, v in rc.items() if k.startswith("cdr/"))
    assert q("ipdr") == sum(v["ok"] for k, v in rc.items() if k.startswith("ipdr/"))
    assert q("caf") == sum(v["ok"] for k, v in rc.items() if k.startswith("caf/"))
    assert q("bank_txn") == sum(v["ok"] for k, v in rc.items() if k.startswith("bank/"))
    # every row cites its file and row/page
    nulls = conn.execute("SELECT count(*) n FROM cdr WHERE case_id=%s AND (file_id IS NULL OR row_no IS NULL)",
                         (cid,)).fetchone()["n"]
    assert nulls == 0
    sheets = {r["sheet"] for r in conn.execute(
        "SELECT DISTINCT sheet FROM cdr c JOIN evidence_files f ON f.id=c.file_id WHERE f.rel_path LIKE '%%jio%%'")}
    assert sheets == {"Feb-2026", "Mar-2026", "Apr-2026"}


def test_originals_untouched(a_loaded):
    after = fingerprint(a_loaded.a.folder)
    assert after == a_loaded.a.before            # hash, mtime and size of every original
    assert not any(p.name.startswith("_thadayam") for p in a_loaded.a.folder.iterdir())


# ------------------------------------------------------------------ planted facts
def test_ground_truth_top_contacts_night_forwarding_simbox(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    S = gt["suspect_number"]
    top = conn.execute("""SELECT other_no AS number, count(*) AS count FROM cdr
                          WHERE case_id=%s AND target_no=%s AND call_type IN ('MO','MT')
                          GROUP BY other_no ORDER BY count(*) DESC, other_no LIMIT 5""", (cid, S)).fetchall()
    assert top == gt["top_contacts"]
    night = conn.execute("""SELECT count(*) n FROM cdr WHERE case_id=%s AND target_no=%s AND call_type IN ('MO','MT')
                            AND start_ts::time >= '01:00' AND start_ts::time < '04:00'""", (cid, S)).fetchone()["n"]
    assert night == gt["night_calls_01_04"]
    days = [str(r["d"]) for r in conn.execute(
        """SELECT DISTINCT start_ts::date d FROM cdr WHERE case_id=%s AND target_no=%s AND call_type='FWD'
           AND fwd_to=%s ORDER BY 1""", (cid, S, gt["suspect2_number"]))]
    assert days == gt["forwarding_days"]
    sims = conn.execute("SELECT count(DISTINCT imsi) n FROM cdr WHERE case_id=%s AND imei=%s",
                        (cid, gt["simbox_imei"])).fetchone()["n"]
    assert sims == gt["simbox_sim_count"] == 23
    # Airtel and Jio rows are normalised to the same shape
    ops = {r["operator"] for r in conn.execute("SELECT DISTINCT operator FROM cdr WHERE case_id=%s", (cid,))}
    assert ops == {"Airtel", "Jio"}
    types = {r["call_type"] for r in conn.execute("SELECT DISTINCT call_type FROM cdr WHERE case_id=%s", (cid,))}
    assert types == {"MO", "MT", "SMS_MO", "SMS_MT", "FWD"}
    assert conn.execute("SELECT count(*) n FROM cdr WHERE case_id=%s AND tower_addr ILIKE '%%Coimbatore%%' "
                        "AND lat IS NOT NULL", (cid,)).fetchone()["n"] > 3000


def test_calls_before_transfers(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    rows = conn.execute("""
        SELECT c.start_ts AS call_ts, b.txn_ts,
               extract(epoch FROM (b.txn_ts - c.start_ts))/60 AS mins
        FROM bank_txn b JOIN cdr c ON c.case_id=b.case_id AND c.target_no=%s AND c.other_no=%s AND c.call_type='MO'
          AND c.start_ts BETWEEN b.txn_ts - interval '5 minutes' AND b.txn_ts - interval '2 minutes'
        WHERE b.case_id=%s AND b.account_no=%s AND b.debit>0 AND b.counterparty=%s
        ORDER BY b.txn_ts""", (gt["suspect_number"], gt["a1_holder_number"], cid, gt["victim_account"],
                               gt["mule_accounts"]["A1"])).fetchall()
    assert len(rows) == len(gt["calls_before_transfers"]) >= 4
    for r, e in zip(rows, gt["calls_before_transfers"]):
        assert r["call_ts"].isoformat(timespec="seconds") == e["call_ts"]
        assert r["txn_ts"].isoformat(timespec="seconds") == e["txn_ts"]
        assert abs(float(r["mins"]) - e["minutes_before"]) < 0.001


def test_money_chain_matches_statements(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    acct = dict(gt["mule_accounts"], victim=gt["victim_account"])
    for e in gt["mule_chain"]:
        rows = conn.execute("""SELECT account_no, txn_ts, debit, credit, counterparty, has_time FROM bank_txn
                               WHERE case_id=%s AND utr_or_ref=%s""", (cid, e["ref"])).fetchall()
        debit = [r for r in rows if r["debit"] > 0]
        assert len(debit) == 1, e
        d = debit[0]
        assert d["account_no"] == acct[e["from"]] and d["debit"] == Decimal(str(e["amount"]))
        assert d["txn_ts"].isoformat(timespec="seconds") == e["ts"]
        assert d["counterparty"] == acct[e["to"]], e          # counterparty parsed from the narration
        credit = [r for r in rows if r["credit"] > 0]
        if e["to"] != "C1":                                   # C1 has no statement
            assert len(credit) == 1 and credit[0]["account_no"] == acct[e["to"]]
            assert credit[0]["credit"] == d["debit"]
    victim_out = conn.execute("SELECT sum(debit) s FROM bank_txn WHERE case_id=%s AND account_no=%s AND counterparty=%s",
                              (cid, gt["victim_account"], gt["mule_accounts"]["A1"])).fetchone()["s"]
    assert victim_out == Decimal(str(gt["victim_total_paid"]))


def test_bank_layout_features(a_loaded):
    conn, cid = a_loaded.conn, a_loaded.a.case_id
    by_bank = {r["bank"]: r for r in conn.execute(
        "SELECT bank, count(*) n, sum(has_time::int) t FROM bank_txn WHERE case_id=%s GROUP BY bank", (cid,))}
    assert set(by_bank) == {"SBI", "Indian Bank", "IOB", "Canara Bank"}
    assert by_bank["Canara Bank"]["t"] == 0                   # date-only layout
    assert all(by_bank[b]["t"] == by_bank[b]["n"] for b in ("SBI", "Indian Bank", "IOB"))
    modes = {r["mode"] for r in conn.execute("SELECT DISTINCT mode FROM bank_txn WHERE case_id=%s", (cid,))}
    assert {"UPI", "IMPS", "NEFT", "ATM", "CARD"} <= modes
    # balances parsed and consistent with debit/credit for a statement with full precision
    rows = conn.execute("""SELECT debit, credit, balance FROM bank_txn b JOIN evidence_files f ON f.id=b.file_id
                           WHERE f.rel_path='bank/sbi_victim_statement.csv' ORDER BY b.row_no""").fetchall()
    for prev, cur in zip(rows, rows[1:]):
        assert cur["balance"] == prev["balance"] + cur["credit"] - cur["debit"]


def test_caf_rows(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    r = conn.execute("SELECT * FROM caf WHERE case_id=%s AND msisdn=%s", (cid, gt["caf"]["number"])).fetchone()
    for k in ("name", "address", "id_type", "id_number"):
        assert r[k] == gt["caf"][k]
    assert str(r["activation_date"]) == "2024-11-18" and str(r["dob"]) == "1989-06-12"
    pdf = conn.execute("SELECT * FROM caf WHERE case_id=%s AND msisdn=%s", (cid, gt["suspect2_number"])).fetchone()
    assert pdf["page_no"] == 1 and pdf["address"].endswith("Coimbatore - 641034") and pdf["operator"] == "Jio"
    assert conn.execute("SELECT count(*) n FROM caf WHERE case_id=%s", (cid,)).fetchone()["n"] == 24


# ------------------------------------------------------------------ identifiers
def test_identifiers_present(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    has = lambda kind, value: conn.execute(
        "SELECT count(*) n FROM identifiers WHERE case_id=%s AND kind=%s AND value=%s", (cid, kind, value)).fetchone()["n"]
    assert has("IMEI", gt["simbox_imei"]) > 100
    assert has("IP", gt["shared_ip"]) > 0
    assert has("PHONE", gt["suspect_number"]) > 1000 and has("PHONE", gt["suspect2_number"]) > 0
    for k, v in gt["mule_accounts"].items():
        assert has("ACCOUNT", v) > 0, k
    assert has("ACCOUNT", gt["victim_account"]) > 0
    assert has("IP", "13.234.87.110") > 0                      # destination IP
    assert conn.execute("SELECT count(*) n FROM identifiers WHERE case_id=%s AND kind='UPI'", (cid,)).fetchone()["n"] > 50
    assert has("NAME", gt["caf"]["name"]) == 1


def test_identifiers_rebuild_idempotent(a_loaded):
    conn, cid = a_loaded.conn, a_loaded.a.case_id
    before = conn.execute("SELECT kind, count(*) n FROM identifiers WHERE case_id=%s GROUP BY kind ORDER BY kind", (cid,)).fetchall()
    identifiers.rebuild(conn, cid)
    identifiers.rebuild(conn, cid)
    conn.commit()
    after = conn.execute("SELECT kind, count(*) n FROM identifiers WHERE case_id=%s GROUP BY kind ORDER BY kind", (cid,)).fetchall()
    assert before == after


def test_cross_case_matches(a_loaded):
    """Case B shares IMEI X, mule account B1 and one public IP with case A."""
    conn, sh = a_loaded.conn, a_loaded.synth.b["shared_with_A"]
    for kind, value in (("IMEI", sh["imei"]), ("ACCOUNT", sh["account"]), ("IP", sh["ip"])):
        cases = {r["case_id"] for r in conn.execute(
            "SELECT DISTINCT case_id FROM identifiers WHERE kind=%s AND value=%s", (kind, sh[kind.lower() if kind != "ACCOUNT" else "account"]))}
        assert cases == {a_loaded.a.case_id, a_loaded.b.case_id}, kind
    for s in a_loaded.b.summaries:
        assert s["status"] == "PARSED" and s["rows_rejected"] == 0 and s["rows_ok"] > 100


# ------------------------------------------------------------------ re-parse, correction, failures
def test_reparse_replaces_rows(a_loaded):
    conn, cid = a_loaded.conn, a_loaded.a.case_id
    count = lambda: conn.execute("SELECT (SELECT count(*) FROM cdr WHERE case_id=%s) c, "
                                 "(SELECT count(*) FROM bank_txn WHERE case_id=%s) b, "
                                 "(SELECT count(*) FROM rejected_rows r JOIN evidence_files f ON f.id=r.file_id WHERE f.case_id=%s) r, "
                                 "(SELECT count(*) FROM identifiers WHERE case_id=%s) i",
                                 (cid, cid, cid, cid)).fetchone()
    before = count()
    ids = [f["id"] for f in a_loaded.a.files if f["status"] == "READY"]
    sums = intake.parse(conn, cid, ids, USER)
    assert count() == before
    assert all(s["status"] == "PARSED" for s in sums)
    ids_now = {r["id"] for r in conn.execute("SELECT id FROM cdr WHERE case_id=%s", (cid,))}
    assert len(ids_now) == before["c"]


def test_parse_skips_unsupported_and_ocr(a_loaded):
    conn, cid, gt = a_loaded.conn, a_loaded.a.case_id, a_loaded.gt
    skip = [f["id"] for f in a_loaded.a.files if f["rel_path"] in gt["unsupported_files"] + gt["needs_ocr_files"]]
    sums = intake.parse(conn, cid, skip, USER)
    assert len(sums) == 2 and all(s["rows_ok"] == 0 and s["warnings"] and "skipped" in s["warnings"][0] for s in sums)
    st = {r["status"] for r in conn.execute("SELECT status FROM evidence_files WHERE id = ANY(%s)", (skip,))}
    assert st == {"UNSUPPORTED", "NEEDS_OCR"}


def test_parse_audit_entry(a_loaded):
    conn = a_loaded.conn
    row = conn.execute("SELECT detail FROM audit_log WHERE action='PARSE' AND case_id=%s ORDER BY id LIMIT 1",
                       (a_loaded.a.case_id,)).fetchone()
    files = row["detail"]["files"]
    assert len(files) == 10 and all(len(f["sha256"]) == 64 for f in files)
    assert audit.verify_chain(conn)["ok"]


def test_set_record_type_and_batch_survives_bad_file(a_conn, a_synth, tmp_path):
    folder = tmp_path / "mini"
    (folder / "x").mkdir(parents=True)
    shutil.copy(a_synth.root / "case_A/cdr/airtel_cdr_imei_dump.csv", folder / "x/good_cdr.csv")
    shutil.copy(a_synth.root / "case_A/ipdr/airtel_ipdr_suspect.csv", folder / "x/ipdr.csv")
    cid = new_case(a_conn, "TEST/MINI/1", folder)
    files = {f["rel_path"]: f for f in intake.scan(a_conn, cid, USER)}
    cdr, ipdr = files["x/good_cdr.csv"], files["x/ipdr.csv"]
    # officer mis-types the IPDR as BANK: no layout -> that file fails, the CDR still parses
    fixed = intake.set_record_type(a_conn, cid, ipdr["id"], "BANK", USER)
    assert fixed["record_type"] == "BANK" and fixed["layout"] is None
    sums = intake.parse(a_conn, cid, [ipdr["id"], cdr["id"]], USER)
    assert sums[0]["status"] == "FAILED" and sums[0]["warnings"] and sums[0]["rows_ok"] == 0
    assert sums[1]["status"] == "PARSED" and sums[1]["rows_ok"] == a_synth.a["row_counts"]["cdr/airtel_cdr_imei_dump.csv"]["ok"]
    failed = a_conn.execute("SELECT status, status_reason FROM evidence_files WHERE id=%s", (ipdr["id"],)).fetchone()
    assert failed["status"] == "FAILED" and failed["status_reason"]
    # correct it back and re-parse
    fixed = intake.set_record_type(a_conn, cid, ipdr["id"], "IPDR", USER)
    assert fixed["layout"] == "generic_ipdr_v1" and fixed["status"] == "READY"
    s = intake.parse(a_conn, cid, [ipdr["id"]], USER)[0]
    assert s["status"] == "PARSED" and s["rows_ok"] == a_synth.a["row_counts"]["ipdr/airtel_ipdr_suspect.csv"]["ok"]
    with pytest.raises(ValueError):
        intake.set_record_type(a_conn, cid, ipdr["id"], "NOPE", USER)
    assert a_conn.execute("SELECT count(*) n FROM audit_log WHERE action='RECORD_TYPE_SET' AND case_id=%s",
                          (cid,)).fetchone()["n"] == 2


def test_parse_detects_modified_original(a_conn, a_synth, tmp_path):
    folder = tmp_path / "tamper"
    folder.mkdir()
    shutil.copy(a_synth.root / "case_A/cdr/airtel_cdr_imei_dump.csv", folder / "cdr.csv")
    cid = new_case(a_conn, "TEST/TAMPER/1", folder)
    f = intake.scan(a_conn, cid, USER)[0]
    with open(folder / "cdr.csv", "a") as fh:      # test's own copy: simulate a changed original
        fh.write("extra\n")
    s = intake.parse(a_conn, cid, [f["id"]], USER)[0]
    assert s["status"] == "FAILED" and "hash" in s["warnings"][0]
    again = intake.scan(a_conn, cid, USER)[0]      # rescan notices the change and records it
    assert again["sha256"] != f["sha256"] and "changed" in again["status_reason"]


def test_new_layout_by_yaml_only(a_conn, tmp_path, monkeypatch):
    maps = tmp_path / "maps"
    maps.mkdir()
    (maps / "acme_cdr.yaml").write_text("""
id: acme_cdr_v1
record_type: CDR
kind: table
operator: Acme Telecom
file_kinds: [CSV]
required: [calling_no, called_no, datetime, call_type]
fields:
  calling_no: [Caller MSISDN]
  called_no: [Callee MSISDN]
  datetime: [Timestamp]
  duration: [Secs]
  call_type: [Direction]
datetime_formats: ["%Y/%m/%d %H.%M.%S"]
call_types:
  MO: [Out]
  MT: [Inc]
""")
    monkeypatch.setenv("THADAYAM_MAPS_DIR", str(maps))
    folder = tmp_path / "acme"
    folder.mkdir()
    (folder / "export.csv").write_text(
        "Caller MSISDN,Callee MSISDN,Timestamp,Secs,Direction\n"
        "9876543210,9123456789,2026/03/05 14.22.01,45,Out\n"
        "9123456789,9876543210,2026/03/05 15.00.00,60,Inc\n"
        "9876543210,9123456789,2026/13/05 15.00.00,60,Out\n")
    cid = new_case(a_conn, "TEST/ACME/1", folder)
    f = intake.scan(a_conn, cid, USER)[0]
    assert (f["record_type"], f["layout"]) == ("CDR", "acme_cdr_v1")
    s = intake.parse(a_conn, cid, [f["id"]], USER)[0]
    assert (s["rows_read"], s["rows_ok"], s["rows_rejected"]) == (3, 2, 1)
    rows = a_conn.execute("SELECT target_no, other_no, call_type, operator FROM cdr WHERE case_id=%s ORDER BY row_no",
                          (cid,)).fetchall()
    assert [r["call_type"] for r in rows] == ["MO", "MT"] and rows[1]["target_no"] == "9876543210"
    assert rows[0]["operator"] == "Acme Telecom"


def test_output_folder_skipped_and_ocr_flag(a_conn, a_synth, tmp_path):
    folder = tmp_path / "out"
    (folder / "_thadayam_output" / "v1").mkdir(parents=True)
    (folder / "_thadayam_output" / "v1" / "report.pdf").write_bytes(b"%PDF-1.4 fake")
    shutil.copy(a_synth.root / "case_A/ipdr/airtel_ipdr_suspect.csv", folder / "a.csv")
    cid = new_case(a_conn, "TEST/OUT/1", folder)
    files = intake.scan(a_conn, cid, USER)
    assert [f["rel_path"] for f in files] == ["a.csv"]
    assert isinstance(intake.ocr_available(), bool)
