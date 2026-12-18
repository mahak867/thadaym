"""Analysis tools against the synthetic demo case: exact counts, windows, trail hops, cross-case citations."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest

from b_fixtures import ACC, H, IMEI_X, IMEI_Y1, IMEI_Y2, S, S2, SHARED_IP, conn, demo  # noqa: F401
from thadayam import analysis
from thadayam.analysis import TOOLS, call_tool
from thadayam.analysis.common import collect_cites, district_of, inr


def voice(d, target=S):
    return [r for r in d.cdr if r["target"] == target and r["type"] in ("MO", "MT")]


def test_registry_and_contract_shape(conn, demo):
    for name in ("number_profile", "top_contacts", "calls_in_window", "busiest_days", "first_last_calls", "unique_vs_repeat",
                 "call_forwarding", "night_activity", "activity_spikes", "imei_history", "sims_on_imei", "caf_lookup", "account_summary",
                 "txn_search", "rapid_credit_debit", "round_amounts", "calls_near_transactions", "ip_sessions", "ip_cross_match",
                 "cross_case_matches", "tower_path", "money_trail"):
        fn, schema, desc = TOOLS[name]
        assert callable(fn) and schema["type"] == "object" and desc
    params = {"number": S, "account": ACC["V"], "imei": IMEI_X}
    for name, (fn, schema, _) in TOOLS.items():
        p = {k: v for k, v in params.items() if k in schema["properties"]}
        if any(r not in p for r in schema["required"]):
            p.update({"contact": H})
        res = call_tool(conn, demo.case_a, name, p)
        assert set(res) == {"tool", "params", "summary", "rows", "facts"}
        assert res["tool"] == name
        for row in res["rows"]:
            assert "_cite" in row and row["_cite"]["table"] in ("cdr", "ipdr", "caf", "bank_txn", "cases", "evidence_files")
            assert set(row["_cite"]) - {"row_ids"} == {"table", "row_id", "file", "sheet", "row_no", "page_no"}   # row_ids: optional, aggregate citation
        assert all(isinstance(f, str) for f in res["facts"])


def test_indian_format():
    assert inr("3800000") == "38,00,000" and inr(49000) == "49,000" and inr("1470000.00") == "14,70,000" and inr("52340.17") == "52,340.17"
    assert inr("100") == "100" and inr("12345678") == "1,23,45,678"


def test_district_of():
    assert district_of("12, Anna Nagar, Madurai 625020") == "Madurai"
    assert district_of("Gandhipuram Tower, Cross Cut Rd, Coimbatore") == "Coimbatore"
    assert district_of("somewhere") is None


def test_top_contacts_exact(conn, demo):
    res = call_tool(conn, demo.case_a, "top_contacts", {"number": S})
    gt = demo.gt["cases"]["A"]["top_contacts"]
    assert [(r["number"], r["calls"]) for r in res["rows"]] == [(g["number"], g["count"]) for g in gt]
    assert res["summary"]["total_voice_calls"] == len(voice(demo))
    sms_peer = gt[0]["number"]  # SMS to this contact must not be counted
    assert res["rows"][0]["calls"] == sum(1 for r in voice(demo) if r["other"] == sms_peer)
    for r in res["rows"]:
        assert r["number"] in res["facts"] and str(r["calls"]) in res["facts"]


def test_top_contacts_limit_and_dates(conn, demo):
    res = call_tool(conn, demo.case_a, "top_contacts", {"number": S, "limit": 3, "start_date": "2026-02-01", "end_date": "2026-02-28"})
    mine = Counter(r["other"] for r in voice(demo) if r["ts"].month == 2)
    exp = sorted(mine.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    assert [(r["number"], r["calls"]) for r in res["rows"]] == exp


def test_night_calls_match_ground_truth_and_boundaries(conn, demo):
    res = call_tool(conn, demo.case_a, "night_activity", {"number": S})
    assert res["summary"]["night_calls"] == demo.gt["cases"]["A"]["night_calls_01_04"]
    assert res["summary"]["indicator"] is True
    win = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "start_time": "01:00", "end_time": "04:00", "limit": 500})
    times = {r["ts"] for r in win["rows"]}
    assert "2026-02-05 01:00:00" in times and "2026-02-06 03:59:59" in times  # start inclusive
    assert "2026-02-06 04:00:00" not in times and "2026-02-05 00:59:59" not in times  # end exclusive


def _in_window(ts: datetime, a: time, b: time) -> bool:
    t = ts.time()
    return (a <= t < b) if a < b else (t >= a or t < b)


def test_midnight_crossing_window(conn, demo):
    res = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "start_time": "23:00", "end_time": "02:00", "limit": 500})
    exp = [r for r in voice(demo) if _in_window(r["ts"], time(23), time(2))]
    assert res["summary"]["total_calls"] == len(exp) and res["summary"]["crosses_midnight"] is True
    assert {r["ts"] for r in res["rows"]} == {r["ts"].strftime("%Y-%m-%d %H:%M:%S") for r in exp}
    assert "2026-02-20 23:40:00" in {r["ts"] for r in res["rows"]} and "2026-02-21 00:20:00" in {r["ts"] for r in res["rows"]}


def test_window_with_date_filter_and_contact(conn, demo):
    res = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "start_date": "2026-02-10", "end_date": "2026-02-10", "limit": 500})
    exp = [r for r in voice(demo) if r["ts"].date().isoformat() == "2026-02-10"]
    assert res["summary"]["total_calls"] == len(exp)
    res = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "contact": H})
    assert res["summary"]["total_calls"] == 4 and all(r["peer"] == H for r in res["rows"])
    res = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "direction": "MT", "limit": 500})
    assert res["summary"]["total_calls"] == sum(1 for r in voice(demo) if r["type"] == "MT")


def test_busiest_first_last_unique(conn, demo):
    cnt = Counter(r["ts"].date() for r in voice(demo))
    top = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    res = call_tool(conn, demo.case_a, "busiest_days", {"number": S})
    assert [(r["date"], r["calls"]) for r in res["rows"]] == [(d.isoformat(), n) for d, n in top]
    res = call_tool(conn, demo.case_a, "first_last_calls", {"number": S, "date": "2026-02-10"})
    day = sorted(r["ts"] for r in voice(demo) if r["ts"].date().isoformat() == "2026-02-10")
    assert res["rows"][0]["first_time"] == day[0].strftime("%H:%M:%S") and res["rows"][0]["last_time"] == day[-1].strftime("%H:%M:%S")
    res = call_tool(conn, demo.case_a, "unique_vs_repeat", {"number": S})
    c = Counter(r["other"] for r in voice(demo))
    assert res["summary"]["distinct_contacts"] == len(c)
    assert res["summary"]["contacted_once"] == sum(1 for v in c.values() if v == 1)
    assert res["summary"]["repeat_contacts"] == sum(1 for v in c.values() if v > 1)


def test_forwarding(conn, demo):
    res = call_tool(conn, demo.case_a, "call_forwarding", {})
    assert res["summary"]["dates"] == demo.gt["cases"]["A"]["forwarding_days"]
    assert res["summary"]["forwarded_to"] == [S2] and res["summary"]["events"] == 5 and res["summary"]["indicator"]


def test_imei_and_simbox(conn, demo):
    res = call_tool(conn, demo.case_a, "sims_on_imei", {"imei": IMEI_X})
    assert res["summary"]["sim_count"] == demo.gt["cases"]["A"]["simbox_sim_count"] == 23 and res["summary"]["simbox_indicator"]
    scan = call_tool(conn, demo.case_a, "sims_on_imei", {})
    assert [r["imei"] for r in scan["rows"]] == [IMEI_X] and scan["rows"][0]["sim_count"] == 23
    h = call_tool(conn, demo.case_a, "imei_history", {"number": S})
    assert [r["imei"] for r in h["rows"]] == [IMEI_Y1, IMEI_Y2]
    h = call_tool(conn, demo.case_a, "imei_history", {"imei": IMEI_X})
    assert h["summary"]["distinct_numbers"] == 23


def test_caf_and_towers(conn, demo):
    res = call_tool(conn, demo.case_a, "caf_lookup", {"number": S})
    caf = demo.gt["cases"]["A"]["caf"]
    r = res["rows"][0]
    assert (r["name"], r["address"], r["id_type"]) == (caf["name"], caf["address"], caf["id_type"])
    full = "".join(caf["id_number"].split())
    assert r["id_number"] == "X" * (len(full) - 4) + full[-4:]  # ID numbers are shown masked (Aadhaar Act s.29)
    assert r["address_district"] == "Madurai" and "523488914821" not in res["facts"] and "5234 8891 4821" not in res["facts"]  # full ID never reaches the model
    assert call_tool(conn, demo.case_a, "caf_lookup", {"number": "9999999999"})["rows"] == []
    td = call_tool(conn, demo.case_a, "tower_districts", {"number": S})
    assert td["summary"]["dominant_district"] == demo.gt["cases"]["A"]["tower_district"] == "Coimbatore"
    assert td["summary"]["caf_district"] == "Madurai" and td["summary"]["caf_matches_towers"] is False
    path = analysis.tower_path(conn, demo.case_a, S)
    assert path and {"from_ts", "to_ts", "cell_id", "district", "_cite"} <= set(path[0])
    assert {p["district"] for p in path} == {"Coimbatore", "Madurai"}
    assert all(a["cell_id"] != b["cell_id"] for a, b in zip(path, path[1:]))


def test_account_summary_and_txn_search(conn, demo):
    v = call_tool(conn, demo.case_a, "account_summary", {"account": ACC["V"]})
    assert v["summary"]["has_statement"] and v["summary"]["bank"] == "SBI"
    assert Decimal(v["summary"]["total_debit"]) == sum(t["debit"] for t in demo.txns if t["acct"] == ACC["V"])
    c1 = call_tool(conn, demo.case_a, "account_summary", {"account": ACC["C1"]})
    assert c1["summary"]["has_statement"] is False and Decimal(c1["summary"]["total_received"]) == sum(
        t["debit"] for t in demo.txns if t["cp"] == ACC["C1"])
    t = call_tool(conn, demo.case_a, "txn_search", {"account": ACC["V"], "counterparty": ACC["A1"], "direction": "debit"})
    assert Decimal(t["summary"]["total_debit"]) == Decimal(demo.gt["cases"]["A"]["victim_total_paid"]) == Decimal("3800000")
    assert t["summary"]["total_txns"] == 6
    assert "3800000.00" in t["facts"] and "38,00,000" in t["facts"]
    big = call_tool(conn, demo.case_a, "txn_search", {"account": ACC["V"], "min_amount": 650000})
    assert big["summary"]["total_txns"] == 3
    on = call_tool(conn, demo.case_a, "txn_search", {"account": ACC["V"], "start_date": "2026-02-10", "end_date": "2026-02-10"})
    assert on["summary"]["total_txns"] == 1


def test_rapid_credit_debit(conn, demo):
    res = call_tool(conn, demo.case_a, "rapid_credit_debit", {"account": ACC["A1"]})
    assert res["summary"]["window_minutes"] == 60 and res["summary"]["indicator"]
    assert res["summary"]["credits_flagged"] == 6 and res["summary"]["pairs"] == 12
    assert 5 <= res["summary"]["fastest_minutes"] and res["summary"]["slowest_minutes"] <= 20
    assert {r["debit_to"] for r in res["rows"]} == {ACC["B1"], ACC["B2"]}
    tight = call_tool(conn, demo.case_a, "rapid_credit_debit", {"account": ACC["A1"], "minutes": 10})
    assert all(r["minutes_after_credit"] <= 10 for r in tight["rows"]) and 0 < tight["summary"]["pairs"] < 12
    # every pair cites the credit row and the debit row
    assert all(len(r["_cites"]) == 2 for r in res["rows"])


def test_rapid_window_setting(conn, demo):
    conn.execute("INSERT INTO settings VALUES ('rapid_out_minutes','8') ON CONFLICT (key) DO UPDATE SET value='8'")
    try:
        res = call_tool(conn, demo.case_a, "rapid_credit_debit", {"account": ACC["A1"]})
        assert res["summary"]["window_minutes"] == 8 and all(r["minutes_after_credit"] <= 8 for r in res["rows"])
    finally:
        conn.execute("DELETE FROM settings WHERE key='rapid_out_minutes'")


def test_round_amounts(conn, demo):
    res = call_tool(conn, demo.case_a, "round_amounts", {"account": ACC["B1"]})
    assert res["summary"]["round_txns"] == 18 and res["summary"]["repeated_amounts"][0] == {"amount": "49000.00", "times": 18}
    assert all(Decimal(r["amount"]) % 1000 == 0 for r in res["rows"])
    allr = call_tool(conn, demo.case_a, "round_amounts", {})
    assert allr["summary"]["indicator"] and allr["summary"]["round_txns"] > 18


def test_calls_near_transactions_matches_ground_truth(conn, demo):
    res = call_tool(conn, demo.case_a, "calls_near_transactions", {"number": S, "contact": H, "account": ACC["V"]})
    gt = demo.gt["cases"]["A"]["calls_before_transfers"]
    assert len(res["rows"]) == len(gt) == 4
    got = sorted((r["call_ts"], r["txn_ts"], r["minutes_before"]) for r in res["rows"])
    assert got == sorted((g["call_ts"], g["txn_ts"], g["minutes_before"]) for g in gt)
    assert res["summary"]["window_minutes"] == 30
    narrow = call_tool(conn, demo.case_a, "calls_near_transactions", {"number": S, "contact": H, "account": ACC["V"], "window_minutes": 3})
    assert sorted(r["minutes_before"] for r in narrow["rows"]) == [2, 3]


def test_money_trail_hops_and_minutes(conn, demo):
    tr = analysis.money_trail(conn, demo.case_a)
    assert tr["roots"] == [ACC["V"]]
    layers = {n["id"]: n["layer"] for n in tr["nodes"]}
    assert layers[ACC["V"]] == 0 and layers[ACC["A1"]] == 1 and layers[ACC["B1"]] == 2 and layers[ACC["B2"]] == 2 and layers[ACC["C1"]] == 3
    e1 = [e for e in tr["edges"] if e["layer"] == 1]
    assert len(e1) == 6 and sum(Decimal(e["amount"]) for e in e1) == Decimal("3800000")
    e2 = [e for e in tr["edges"] if e["layer"] == 2]
    assert len(e2) == 12 and all(5 <= e["minutes_since_credit"] <= 20 for e in e2)
    # exact hop minutes for the first transfer: credit 11:05, B1 at +7, B2 at +14
    first = sorted((e for e in e2 if e["ts"].startswith("2026-02-10")), key=lambda e: e["ts"])
    assert [(e["to"], e["minutes_since_credit"]) for e in first] == [(ACC["B1"], 7), (ACC["B2"], 14)]
    c1_in = [e for e in tr["edges"] if e["to"] == ACC["C1"]]
    assert len(c1_in) == 30 and all(e["amount"] == "49000.00" for e in c1_in)
    assert any(n["cash_out"] for n in tr["nodes"])
    assert all(e["_cite"]["table"] == "bank_txn" for e in tr["edges"])


def test_money_trail_from_account_and_start_ts(conn, demo):
    tr = analysis.money_trail(conn, demo.case_a, ACC["A1"])
    assert tr["roots"] == [ACC["A1"]] and all(e["layer"] >= 1 for e in tr["edges"])
    assert ACC["V"] not in {n["id"] for n in tr["nodes"]}
    late = analysis.money_trail(conn, demo.case_a, ACC["V"], start_ts="2026-02-17 00:00:00")
    assert sum(1 for e in late["edges"] if e["layer"] == 1) == 3
    res = call_tool(conn, demo.case_a, "money_trail", {"account": ACC["V"]})
    assert res["summary"]["accounts_without_statement"] == [ACC["C1"]] and res["summary"]["layers"] == 3
    assert res["summary"]["fastest_hop_minutes"] >= 5 and res["summary"]["slowest_hop_minutes"] <= 20


def test_ip_tools(conn, demo):
    res = call_tool(conn, demo.case_a, "ip_sessions", {"number": S})
    assert res["summary"]["sessions"] == 30 and res["summary"]["distinct_public_ips"] == 3
    pub = {r["ip"]: r["sessions"] for r in res["rows"] if r["role"] == "public_ip"}
    assert pub[SHARED_IP] == 12
    x = call_tool(conn, demo.case_a, "ip_cross_match", {})
    assert x["summary"]["other_case_matches"] == 1 and x["rows"][0]["value"] == SHARED_IP


def test_cross_case_matches_cite_both_cases(conn, demo):
    res = call_tool(conn, demo.case_a, "cross_case_matches", {})
    sh = demo.gt["cases"]["B"]["shared_with_A"]
    assert {(r["kind"], r["value"]) for r in res["rows"]} == {("IMEI", sh["imei"]), ("ACCOUNT", sh["account"]), ("IP", sh["ip"])}
    for r in res["rows"]:
        assert r["other_crime_no"] == "CCW/TPR/2026/0112"
        assert r["_cite"]["file"].startswith("A/") and r["_cite_other"]["file"].startswith("B/")
        assert len(r["_cites"]) == 2
    files = {c["file"][0] for c in collect_cites(res)}
    assert files == {"A", "B"}
    # symmetric from case B
    back = call_tool(conn, demo.case_b, "cross_case_matches", {})
    assert {r["value"] for r in back["rows"]} == {sh["imei"], sh["account"], sh["ip"]}
    only = call_tool(conn, demo.case_a, "cross_case_matches", {"kind": "IMEI"})
    assert len(only["rows"]) == 1


def test_calls_between_and_profile(conn, demo):
    cb = call_tool(conn, demo.case_a, "calls_between", {"number": S, "contact": H})
    assert cb["summary"]["calls"] == 4 and cb["summary"]["outgoing"] == 4
    p = call_tool(conn, demo.case_a, "number_profile", {"number": S})
    assert p["summary"]["voice_calls"] == len(voice(demo)) and p["summary"]["subscriber_name"] == "Karthik Raja"
    assert p["summary"]["sms"] == 10 and p["summary"]["forwarded_events"] == 5
    none = call_tool(conn, demo.case_a, "number_profile", {"number": "9000000000"})
    assert none["summary"]["found"] is False and none["summary"]["cdr_source"] == "none"
    # a number that only appears as the other party
    bp = call_tool(conn, demo.case_a, "top_contacts", {"number": "9444400001"})
    assert bp["summary"]["cdr_source"] == "b_party" and bp["rows"][0]["number"] == S


def test_spikes_and_overview_and_links(conn, demo):
    sp = call_tool(conn, demo.case_a, "activity_spikes", {"number": S})
    assert sp["summary"]["indicator"] and sp["summary"]["days_observed"] == 40
    ov = call_tool(conn, demo.case_a, "case_overview", {})
    assert {r["dataset"] for r in ov["rows"]} == {"CDR", "IPDR", "CAF", "BANK"}
    assert next(r for r in ov["rows"] if r["dataset"] == "CDR")["rows"] == demo.gt["cases"]["A"]["row_counts"]["cdr"]
    g = analysis.links(conn, demo.case_a)
    assert set(g) == {"nodes", "edges", "matches"} and len(g["matches"]) == 3
    kinds = {e["kind"] for e in g["edges"]}
    assert {"CALL", "TXN", "USES_IMEI", "USES_IP"} <= kinds
    shared = [n for n in g["nodes"] if n.get("shared_with")]
    assert {n["kind"] for n in shared} == {"IMEI", "ACCOUNT", "IP"}


def test_other_case_data_is_not_mixed(conn, demo):
    res = call_tool(conn, demo.case_b, "top_contacts", {"number": S})
    assert res["rows"] == []
    assert call_tool(conn, demo.case_b, "account_summary", {"account": ACC["V"]})["summary"]["found"] is False


def test_call_tool_validation(conn, demo):
    with pytest.raises(analysis.ToolError):
        call_tool(conn, demo.case_a, "nope", {})
    with pytest.raises(analysis.ToolError):
        call_tool(conn, demo.case_a, "top_contacts", {})
    r = call_tool(conn, demo.case_a, "top_contacts", {"number": "+91 98400 11122", "bogus": 1})
    assert r["params"]["number"] == S


def test_facts_cover_literals(conn, demo):
    res = call_tool(conn, demo.case_a, "txn_search", {"account": ACC["V"], "direction": "debit", "min_amount": 600000})
    for r in res["rows"]:
        assert r["amount"] in res["facts"] and r["ts"][:10] in res["facts"]
        y, m, d = r["ts"][:10].split("-")
        assert f"{d}-{m}-{y}" in res["facts"] and r["ts"][11:16] in res["facts"]
    from thadayam.analysis.common import inr as _inr
    assert _inr(res["rows"][0]["amount"]) in res["facts"]
