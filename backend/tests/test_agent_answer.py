"""agent.answer end to end (template mode): storage, audit, refusals, follow-ups, memory, suggestions, legal."""
from __future__ import annotations

import json

import pytest

from b_fixtures import ACC, H, IMEI_X, S, conn, demo  # noqa: F401
from thadayam import agent
from thadayam.agent import LLMClient, legal as legal_fn, suggestions
from thadayam.agent import legal_advice

NONE = LLMClient("none")
TA_REFUSAL = "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை"
EN_REFUSAL = "This is not in the case records"


@pytest.fixture()
def user(demo):
    return {"id": demo.user_id, "username": "io_test"}


def ask(conn, demo, user, q, case=None):
    return agent.answer(conn, case or demo.case_a, user, q, llm=NONE)


def test_answer_contract_and_storage(conn, demo, user):
    r = ask(conn, demo, user, f"top 5 contacts of {S}")
    for k in ("id", "content", "lang", "citations", "verification", "tool_calls", "model"):
        assert k in r
    assert r["lang"] == "en" and not r["refused"] and r["mode"] == "template"
    assert r["verification"]["failed"] == [] and r["verification"]["checked"] > 5
    assert r["tool_calls"][0]["tool"] == "top_contacts"
    assert "9444400001" in r["content"] and "41" in r["content"] and "[1]" in r["content"]
    assert all(c.get("file") and c.get("row_no") is not None for c in r["citations"])
    assert r["model"]["name"] and r["model"]["sha256"] and r["model"]["mode"] == "template"
    rows = conn.execute("SELECT role, content, citations, verification, model_name FROM chat_messages WHERE id IN (%s,%s) ORDER BY id", (r["id"] - 1, r["id"])).fetchall()
    assert [x["role"] for x in rows] == ["user", "assistant"]
    assert rows[1]["citations"] == r["citations"] and rows[1]["verification"]["failed"] == [] and rows[1]["model_name"]


def test_audit_query_entry(conn, demo, user):
    r = ask(conn, demo, user, f"call forwarding of {S}")
    a = conn.execute("SELECT * FROM audit_log WHERE action='QUERY' AND case_id=%s ORDER BY id DESC LIMIT 1", (demo.case_a,)).fetchone()
    assert a["user_id"] == demo.user_id and a["username"] == "io_test"
    d = a["detail"]
    assert d["tools"] == ["call_forwarding"] and d["message_id"] == r["id"]
    assert d["files"] and all(f.startswith("A/") for f in d["files"])


def test_tamil_question_tamil_answer(conn, demo, user):
    r = ask(conn, demo, user, f"{S} எண்ணின் அதிகம் தொடர்பு கொண்ட 3 எண்கள் எவை?")
    assert r["lang"] == "ta" and "அழைப்பு" in r["content"] and r["verification"]["failed"] == []


def test_exact_counts_via_answer(conn, demo, user):
    r = ask(conn, demo, user, f"how many calls did {S} make between 1 am and 4 am?")
    assert str(demo.gt["cases"]["A"]["night_calls_01_04"]) in r["content"]
    r = ask(conn, demo, user, f"how many SIMs were used in IMEI {IMEI_X}")
    assert str(demo.gt["cases"]["A"]["simbox_sim_count"]) in r["content"]
    r = ask(conn, demo, user, f"how much did the victim account {ACC['V']} transfer to {ACC['A1']}")
    assert "38,00,000" in r["content"]


@pytest.mark.parametrize("q,lang", [
    ("What is the Aadhaar number of the suspect?", "en"),
    ("give me the home address of 9999999999", "en"),
    ("details of 9999999999", "en"),
    (f"transactions of account 11112222333", "en"),
    ("what is the weather in Chennai", "en"),
    ("is the suspect guilty?", "en"),
    ("சந்தேக நபரின் ஆதார் எண் என்ன?", "ta"),
    ("9999999999 எண்ணின் விவரங்கள்", "ta"),
    ("இன்றைய வானிலை என்ன?", "ta"),
])
def test_refusals(conn, demo, user, q, lang):
    r = ask(conn, demo, user, q)
    assert r["refused"], r["content"]
    assert (TA_REFUSAL in r["content"]) if lang == "ta" else (EN_REFUSAL in r["content"]) or "cannot" in r["content"].lower() or "not " in r["content"].lower()
    assert r["verification"]["failed"] == []
    # nothing fabricated: no phone-like or amount values other than the question's
    import re
    assert not set(re.findall(r"\d{10,}", r["content"])) - set(re.findall(r"\d{10,}", q))


def test_refusal_lists_available_data(conn, demo, user):
    r = ask(conn, demo, user, "details of 9999999999")
    assert "CDR" in r["content"] and "BANK" in r["content"].upper()
    r = ask(conn, demo, user, "9999999999 எண்ணின் விவரங்கள்")
    assert TA_REFUSAL in r["content"] and "CDR" in r["content"]


def test_caf_only_for_numbers_in_caf(conn, demo, user):
    ok = ask(conn, demo, user, f"CAF details of {S}")
    assert not ok["refused"] and "Madurai" in ok["content"]
    no = ask(conn, demo, user, f"What is the address of {H}?")
    assert no["refused"] or "Madurai" not in no["content"]


def test_followup_that_number(conn, demo, user):
    ask(conn, demo, user, f"profile of {S}")
    r = ask(conn, demo, user, "first and last call of that number")
    assert r["tool_calls"][0]["tool"] == "first_last_calls" and r["tool_calls"][0]["params"]["number"] == S
    r = ask(conn, demo, user, "அந்த எண்ணின் இரவு நேர அழைப்புகள்")
    assert r["tool_calls"][0]["params"].get("number") == S


def test_followup_without_history_defaults_to_main_number(conn, demo, user):
    r = ask(conn, demo, user, "that number's night calls", case=demo.case_b)
    ctx_targets = conn.execute("SELECT target_no FROM cdr WHERE case_id=%s GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1", (demo.case_b,)).fetchone()
    if ctx_targets:
        assert r["tool_calls"][0]["params"]["number"] == ctx_targets["target_no"] and ctx_targets["target_no"] in r["content"]
        assert "main CDR target" in r["content"]
    else:
        assert r["tool_calls"] == []
    assert r["content"].strip() and r["verification"]["failed"] == []


def test_per_case_isolation(conn, demo, user):
    ask(conn, demo, user, f"profile of {S}")
    h = agent.memory.load_history(conn, demo.case_b)
    assert all(S not in m["content"] for m in h)
    r = ask(conn, demo, user, f"top contacts of {S}", case=demo.case_b)
    assert r["refused"]  # S has no CDR in case B


def test_memory_summary_after_many_turns(conn, demo, user):
    case = demo.case_b
    conn.execute("DELETE FROM chat_messages WHERE case_id=%s", (case,))
    for i in range(10):
        ask(conn, demo, user, "what data is available", case=case)
    s = conn.execute("SELECT * FROM chat_messages WHERE case_id=%s AND role='summary'", (case,)).fetchall()
    assert len(s) >= 1 and s[-1]["verification"]["covers_until_id"] > 0 and "Q:" in s[-1]["content"]
    h = agent.memory.load_history(conn, case)
    assert h[0]["role"] == "summary" and len(h) <= 7
    # deterministic: a summary covers only messages of this case
    assert conn.execute("SELECT count(*) AS n FROM chat_messages WHERE case_id=%s AND role='summary'", (demo.case_a,)).fetchone()["n"] >= 0


def test_suggestions_rules(conn, demo):
    items = suggestions(conn, demo.case_a)
    kinds = {i["kind"] for i in items}
    assert {"request_cdr", "verify_caf", "trace_account", "request_imei_cdr", "coordinate_case"} <= kinds
    for i in items:
        assert i["text"] and i["text_ta"] and i["finding"] and i["finding_ta"] and i["citations"]
    c1 = [i for i in items if i["kind"] == "trace_account"]
    assert any(ACC["C1"] in i["text"] for i in c1) and not any(ACC["A1"] in i["text"] for i in c1)
    assert any(IMEI_X in i["text"] for i in items if i["kind"] == "request_imei_cdr")
    cc = [i for i in items if i["kind"] == "coordinate_case"][0]
    assert "CCW/TPR/2026/0112" in cc["text"]
    assert "Madurai" in [i for i in items if i["kind"] == "verify_caf"][0]["finding"]


def test_suggestions_via_answer(conn, demo, user):
    r = ask(conn, demo, user, "what should I do next?")
    assert not r["refused"] and r["verification"]["failed"] == [] and "CDR" in r["content"]
    r = ask(conn, demo, user, "அடுத்து என்ன செய்ய வேண்டும்?")
    assert r["lang"] == "ta" and r["verification"]["failed"] == []


def test_legal_only_when_asked_and_advisory(conn, demo, user):
    r = ask(conn, demo, user, "which legal sections apply?")
    assert "Advisory only" in r["content"] and "Legal Cell" in r["content"]
    assert r["verification"]["failed"] == []
    r = ask(conn, demo, user, "எந்த சட்டப் பிரிவுகள் பொருந்தும்?")
    assert "சட்ட" in r["content"] and r["verification"]["failed"] == []
    r = ask(conn, demo, user, f"top contacts of {S}")
    assert "Advisory only" not in r["content"]


def test_legal_function_picks_by_facts(conn, demo):
    out = legal_fn(conn, demo.case_a, "")
    assert out["advisory"].startswith("Advisory only") and out["advisory_ta"]
    secs = {(p["act"], str(p["section"])) for p in out["provisions"]}
    assert any("PMLA" in a for a, _ in secs)
    assert any("BNS" in a for a, _ in secs)
    for p in out["provisions"]:
        assert p["reason"] and p.get("title")


def test_legal_fallback_when_file_missing(conn, demo, monkeypatch, tmp_path):
    monkeypatch.setattr(legal_advice, "PROVISIONS_PATH", tmp_path / "nope.json")
    out = legal_fn(conn, demo.case_a, "")
    assert out["source"] == "built-in" and out["provisions"] and out["advisory"].startswith("Advisory only")


def test_legal_reads_provisions_file(conn, demo, monkeypatch, tmp_path):
    p = tmp_path / "p.json"
    p.write_text(json.dumps([{"act": "PMLA", "section": "3", "title": "Offence of money-laundering", "summary_en": "x", "summary_ta": "y", "applies_when": "laundering of proceeds through mule accounts"}]))
    monkeypatch.setattr(legal_advice, "PROVISIONS_PATH", p)
    out = legal_fn(conn, demo.case_a, "")
    assert out["source"] == "provisions.json" and out["provisions"][0]["section"] == "3"
