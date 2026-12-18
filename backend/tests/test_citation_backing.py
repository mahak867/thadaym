"""Every literal an answer states is backed by a row it cites on that line (eval/run_eval.py `answers_fully_cited`):
the analysis tools return the rows that hold each stated date / time / amount, totals carry aggregate citations, and the
metric accepts only echoed parameters, masked IDs and totals that equal the sum of the cited rows."""
from __future__ import annotations

import copy
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from b_fixtures import ACC, IMEI_X, S, conn, demo  # noqa: F401
from thadayam import agent
from thadayam.agent import LLMClient
from thadayam.agent.verifier import verify
from thadayam.analysis import call_tool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
import run_eval  # noqa: E402

NONE = LLMClient("none")


def ask(conn, demo, q):
    res = agent.answer(conn, demo.case_a, None, q, llm=NONE)
    return res, run_eval.check_citations(conn, demo.case_a, res)


def row(conn, table, rid):
    return conn.execute(f"SELECT * FROM {table} WHERE id=%s", (rid,)).fetchone()


QUESTIONS = [
    f"top 5 contacts of {S}", f"how many calls did {S} make between 1 am and 4 am", f"call details of {S} between 2 am and 4 am",
    f"profile of {S}", f"which handsets did {S} use", "was call forwarding activated", f"tower location district of {S}",
    "how much did the victim lose", "where did the victim's money first go", "where does the money trail end",
    "which accounts passed on the money", "show the money trail", f"show account summary of {ACC['V']}", "show round-amount transactions",
    f"CAF details of {S}", "what are the next steps", "which legal sections may apply", "how many rows were rejected in the files",
    "which case is this", f"IPDR sessions of {S}",
]


@pytest.mark.parametrize("q", QUESTIONS)
def test_answers_are_fully_cited(conn, demo, q):
    res, chk = ask(conn, demo, q)
    if res["refused"]:
        pytest.skip("refused for this fixture")
    assert chk["unbacked"] == [], chk["unbacked"]
    assert chk["n_unreferenced"] == 0            # every returned citation is marked in the text
    assert chk["n_supported"] == chk["n_citations"], chk["bad"]
    assert res["verification"]["failed"] == []   # the verifier still passes every answer


def test_top_contacts_cite_the_row_holding_the_last_call(conn, demo):
    res = call_tool(conn, demo.case_a, "top_contacts", {"number": S})
    for r in res["rows"]:
        hold = row(conn, "cdr", r["_cite"]["row_id"])
        assert hold["start_ts"].strftime("%Y-%m-%d %H:%M:%S") == r["last_call"]
        first = row(conn, "cdr", r["_cites"][1]["row_id"])
        assert first["start_ts"].strftime("%Y-%m-%d %H:%M:%S") == r["first_call"]
    text = agent.answer(conn, demo.case_a, None, f"top 5 contacts of {S}", llm=NONE)["content"]
    assert text.count("last call") == len(res["rows"]) and all(" [" in l for l in text.splitlines() if "last call" in l)


def test_calls_in_window_cites_first_and_last_call(conn, demo):
    res = call_tool(conn, demo.case_a, "calls_in_window", {"number": S, "start_time": "00:00", "end_time": "23:59"})
    first, last = (row(conn, "cdr", c["row_id"]) for c in res["summary"]["_cites"])
    assert first["start_ts"].strftime("%Y-%m-%d %H:%M:%S") == res["summary"]["first_call"]
    assert last["start_ts"].strftime("%Y-%m-%d %H:%M:%S") == res["summary"]["last_call"]


def test_totals_carry_aggregate_citations_that_add_up(conn, demo):
    res = call_tool(conn, demo.case_a, "txn_search", {"account": ACC["V"], "direction": "debit"})
    agg = res["summary"]["_cites"][0]
    assert agg["row_ids"] and agg["row_id"] in agg["row_ids"] and len(agg["row_ids"]) == res["summary"]["total_txns"]
    got = conn.execute("SELECT sum(debit) AS s FROM bank_txn WHERE id = ANY(%s) AND case_id=%s", (agg["row_ids"], demo.case_a)).fetchone()["s"]
    assert Decimal(res["summary"]["total_debit"]) == got
    vs = call_tool(conn, demo.case_a, "victim_summary", {})
    tot = vs["summary"]["_cite_total"]
    s = conn.execute("SELECT sum(debit) AS s FROM bank_txn WHERE id = ANY(%s)", (tot["row_ids"],)).fetchone()["s"]
    assert Decimal(vs["summary"]["total_sent"]) == s
    # one marker for the whole total: the citation list stays short
    r = agent.answer(conn, demo.case_a, None, "how much did the victim lose", llm=NONE)
    assert any(c.get("row_ids") for c in r["citations"]) and len(r["citations"]) <= 6


def test_no_citation_is_registered_for_text_that_is_not_printed(conn, demo):
    for q in ("how much did the victim lose", "where did the victim's money first go", "where does the money trail end", "what is the victim's account"):
        r = agent.answer(conn, demo.case_a, None, q, llm=NONE)
        used = {int(n) for m in run_eval._MARK_RE.finditer(r["content"]) for n in run_eval._marks(m.group(0))}
        assert used == set(range(1, len(r["citations"]) + 1)), q


def test_metric_rejects_a_wrong_total(conn, demo):
    res, chk = ask(conn, demo, "how much did the victim lose")
    assert chk["fully_cited"]
    bad = copy.deepcopy(res)
    total = call_tool(conn, demo.case_a, "victim_summary", {})["summary"]["total_sent"]
    from thadayam.agent.templates import A
    assert A(total) in bad["content"]
    bad["content"] = bad["content"].replace(A(total), A(Decimal(total) + 1))
    assert not run_eval.check_citations(conn, demo.case_a, bad)["fully_cited"]


def test_metric_rejects_an_aggregate_citation_with_foreign_rows(conn, demo):
    res, _ = ask(conn, demo, "how much did the victim lose")
    bad = copy.deepcopy(res)
    for c in bad["citations"]:
        if c.get("row_ids"):
            c["row_ids"] = c["row_ids"] + [10 ** 9]
    chk = run_eval.check_citations(conn, demo.case_a, bad)
    assert not chk["fully_cited"] and chk["n_supported"] < chk["n_citations"]


def test_masked_id_is_backed_by_the_cited_caf_row(conn, demo):
    res, chk = ask(conn, demo, f"CAF details of {S}")
    assert "(masked)" in res["content"] and chk["fully_cited"]
    caf = row(conn, "caf", res["citations"][0]["row_id"])
    assert caf["id_number"][-4:] in res["content"]
    bad = copy.deepcopy(res)
    bad["content"] = bad["content"].replace(caf["id_number"][-4:], "0000")
    assert not run_eval.check_citations(conn, demo.case_a, bad)["fully_cited"]


def test_echoed_parameters_are_not_claims_about_the_evidence(conn, demo):
    res, chk = ask(conn, demo, f"how many calls did {S} make between 1 am and 4 am")
    assert "01:00" in res["content"] and "04:00" in res["content"] and chk["fully_cited"]
    stripped = copy.deepcopy(res)
    stripped["tool_calls"] = []     # without the parameters the window times are unbacked literals
    assert not run_eval.check_citations(conn, demo.case_a, stripped)["fully_cited"]


def test_reference_containing_inr_is_not_read_as_an_amount():
    v = verify("ref SBINR699964271845 on 09-03-2026", [], [])
    assert all(f["kind"] != "amount" for f in v["failed"])   # it used to be read as "INR 699964271845"
    assert verify("paid INR 5,000 and Rs 40", [], [])["failed"][0]["kind"] == "amount"
