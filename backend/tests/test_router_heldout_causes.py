"""Question-router coverage for the generic causes found by the held-out evaluation (victim / money, mule accounts,
cross-case phrasing, case metadata, second suspect, default main number, night / forwarding short forms, location now,
readable hop times). Questions are paraphrases in English, Tamil and Tanglish, never the exact sentences of any eval set."""
from __future__ import annotations

import re

import pytest

from b_fixtures import ACC, H, S, S2, conn, demo  # noqa: F401
from thadayam import agent
from thadayam.agent import LLMClient, route
from thadayam.agent.context import build_context
from thadayam.analysis import call_tool
from thadayam.analysis.common import human_duration

NONE = LLMClient("none")
V, A1, B1, B2 = ACC["V"], ACC["A1"], ACC["B1"], ACC["B2"]
REFUSAL = ("This is not in the case records", "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை")


@pytest.fixture(autouse=True)
def _fresh_chat(conn, demo):
    """Earlier answers mention numbers; history would be used to resolve "that number", so start each test clean."""
    conn.execute("DELETE FROM chat_messages WHERE case_id IN (%s,%s)", (demo.case_a, demo.case_b))
    conn.commit()
    yield


@pytest.fixture()
def user(demo):
    return {"id": demo.user_id, "username": "io_test"}


def ask(conn, demo, user, q, case=None):
    return agent.answer(conn, case or demo.case_a, user, q, llm=NONE)


def intent_of(conn, demo, q):
    return route(q, [], build_context(conn, demo.case_a)).intent


def ok(r):
    assert not r["refused"] and not any(x in r["content"] for x in REFUSAL), r["content"]
    assert r["verification"]["failed"] == [], r["verification"]
    return r["content"]


# ------------------------------------------------------------------ 1. victim / money
VICTIM_LOSS = ["how much did the victim lose in total", "what is the total amount the complainant was cheated of",
               "total fraud amount please", "பாதிக்கப்பட்டவர் மொத்தம் எவ்வளவு இழந்தார்", "மொத்த இழப்பு என்ன",
               "ஏமாற்றப்பட்ட மொத்த தொகை எவ்வளவு", "victim evlo panam loss aachu", "complainant evlo panam ilandhaar"]


@pytest.mark.parametrize("q", VICTIM_LOSS)
def test_victim_loss(conn, demo, user, q):
    assert intent_of(conn, demo, q) == "victim_summary"
    c = ok(ask(conn, demo, user, q))
    assert "38,00,000" in c and V in c


def test_victim_account_number(conn, demo, user):
    for q in ("what is the victim's account number", "பாதிக்கப்பட்டவரின் கணக்கு எண் என்ன", "victim account number enna"):
        c = ok(ask(conn, demo, user, q))
        assert V in c and "SBI" in c


@pytest.mark.parametrize("q", ["where did the money go first", "which account received the cheated money first",
                               "முதலில் எந்த கணக்குக்கு பணம் போனது", "panam first enga ponuchu"])
def test_first_receiving_account(conn, demo, user, q):
    c = ok(ask(conn, demo, user, q))
    assert A1 in c.split("\n")[0] and "7,00,000" in c.split("\n")[0]      # first transfer: 2026-02-10, Rs 7,00,000 to A1


@pytest.mark.parametrize("q", ["where did the money finally end up", "what is the last account in the trail",
                               "பணம் இறுதியில் எங்கு சென்றது", "kadaisila enga ponuchu panam"])
def test_final_accounts(conn, demo, user, q):
    r = ask(conn, demo, user, q)
    c = ok(r)
    assert ACC["C1"] in c            # the account with no statement where the trail ends
    assert r["citations"] and r["tool_calls"][0]["tool"] == "victim_summary"


@pytest.mark.parametrize("q", ["how many times was money transferred from the victim", "எத்தனை முறை பணம் அனுப்பப்பட்டது",
                               "ethana thadava panam transfer pannirukkanga"])
def test_transfer_count(conn, demo, user, q):
    res = call_tool(conn, demo.case_a, "victim_summary", {})
    assert res["summary"]["outgoing_transfers"] == 6 and res["summary"]["victim_account"] == V
    assert res["summary"]["total_sent"] == "3800000.00" and res["summary"]["first_receiving_account"] == A1
    c = ok(ask(conn, demo, user, q))
    assert "6" in c


def test_victim_summary_tool_cites_every_row(conn, demo):
    res = call_tool(conn, demo.case_a, "victim_summary", {})
    assert all(r["_cite"]["table"] == "bank_txn" for r in res["rows"])
    assert all(f["_cite"]["table"] == "bank_txn" for f in res["summary"]["final_accounts"])
    assert any(f["account"] == ACC["C1"] and not f["has_statement"] for f in res["summary"]["final_accounts"])


def test_victim_questions_not_hijacked(conn, demo):
    assert intent_of(conn, demo, "did the suspect call the victim before the transfer") == "calls_near_transactions"
    assert intent_of(conn, demo, "what is the victim's phone number") == "unknown"
    p = route("top contacts of the victim", [], build_context(conn, demo.case_a))
    assert p.clarify == "number"          # the main CDR number is the suspect's, never silently used for the victim


# ------------------------------------------------------------------ 2. mule accounts
@pytest.mark.parametrize("q", ["list the mule accounts", "show intermediary accounts", "pass-through accounts in this case",
                               "மியூல் கணக்குகள் எவை", "இடைநிலை கணக்குகள் என்ன", "mule accounts list pannunga"])
def test_mule_accounts(conn, demo, user, q):
    assert intent_of(conn, demo, q) == "mule_accounts"
    c = ok(ask(conn, demo, user, q))
    assert A1 in c and B1 in c and B2 in c and ACC["C1"] in c


@pytest.mark.parametrize("q,direction,expect,absent", [
    (f"which accounts received money from {A1}", "out", [B1, B2], []),
    (f"who did {A1} send money to", "out", [B1, B2], []),
    (f"{A1} forwarded money to which accounts", "out", [B1], []),
    (f"{A1} கணக்கிலிருந்து யாருக்கு பணம் போனது", "out", [B1, B2], []),
    (f"{A1} la irundhu yaarukku panam poachu", "out", [B1], []),
    (f"who sent money to {B1}", "in", [A1], [B2]),
])
def test_account_flows(conn, demo, user, q, direction, expect, absent):
    p = route(q, [], build_context(conn, demo.case_a))
    assert p.intent == "account_flows" and p.calls[0]["params"] == {"account": p.calls[0]["params"]["account"], "direction": direction}
    r = ask(conn, demo, user, q)
    c = ok(r)
    assert all(e in c for e in expect) and not any(a in c for a in absent)
    assert r["tool_calls"][0]["tool"] == "account_flows"


def test_forward_money_is_not_call_forwarding(conn, demo):
    assert intent_of(conn, demo, f"{A1} forwarded the money onward") == "account_flows"
    assert intent_of(conn, demo, "which account forwarded the funds") != "call_forwarding"
    assert intent_of(conn, demo, f"is call forwarding active on {S}") == "call_forwarding"


@pytest.mark.parametrize("acct,kind", [(A1, "account"), (B1, "account"), (V, "account")])
def test_account_summary_routes_to_account_not_phone(conn, demo, acct, kind):
    for q in (f"{acct} account summary", f"{acct} கணக்கு விவரம்", f"summary of account {acct}"):
        p = route(q, [], build_context(conn, demo.case_a))
        assert p.intent == "account_summary" and p.calls[0]["params"]["account"] == acct, q


def test_identifier_typing_account_vs_phone():
    from thadayam.agent.router import extract_identifiers
    assert extract_identifiers("1234567890 account summary")["accounts"] == ["1234567890"]     # keyword after the number
    assert extract_identifiers("account 9876543210 summary")["accounts"] == ["9876543210"]
    assert extract_identifiers("calls of 9876543210")["phones"] == ["9876543210"]
    assert extract_identifiers("12345678901 account")["accounts"] == ["12345678901"]
    assert extract_identifiers("4712768426846563 details")["accounts"] == ["4712768426846563"]
    assert extract_identifiers("account 919876543210 summary")["accounts"] == ["919876543210"]


# ------------------------------------------------------------------ 3. cross-case phrasing
@pytest.mark.parametrize("q", ["is this linked to the Tiruppur case", "any connection with other cases or FIRs",
                               "does this case connect to any other FIR", "வேறு வழக்குடன் தொடர்பு உள்ளதா",
                               "ஏதாவது வேறு வழக்கோட தொடர்பு இருக்கா", "Tiruppur case kooda link irukka", "Tiruppur FIR la same number irukka"])
def test_cross_case_phrasings(conn, demo, user, q):
    assert intent_of(conn, demo, q) == "cross_case_matches"
    c = ok(ask(conn, demo, user, q))
    assert "CCW/TPR/2026/0112" in c


def test_linked_to_this_case_is_not_cross_case(conn, demo):
    assert intent_of(conn, demo, f"which numbers are linked to this case with {S}") != "cross_case_matches"


# ------------------------------------------------------------------ 4. case metadata
@pytest.mark.parametrize("q", ["what's the crime number", "which police station is this", "இந்த வழக்கின் குற்ற எண் என்ன", "case number enna",
                               "which district is the case registered in", "when did the incident happen", "what is the case title",
                               "இந்த வழக்கு எந்த காவல் நிலையம்", "FIR number sollunga"])
def test_case_info(conn, demo, user, q):
    r = ask(conn, demo, user, q)
    c = ok(r)
    assert "CCW/CBE/2026/0451" in c and "Coimbatore" in c
    assert r["tool_calls"][0]["tool"] == "case_info" and r["citations"][0]["table"] == "cases"


def test_case_info_values(conn, demo):
    res = call_tool(conn, demo.case_a, "case_info", {})
    s = res["summary"]
    assert s["crime_no"] == "CCW/CBE/2026/0451" and s["station"] and s["district"] == "Coimbatore" and s["incident_date"]
    assert res["rows"][0]["_cite"]["row_id"] == demo.case_a


# ------------------------------------------------------------------ 5. second suspect
@pytest.mark.parametrize("q", ["is there another suspect number", "who else is involved", "the second number please", "வேறு சந்தேக நபர் எண் உள்ளதா",
                               "innoru number irukka", "suspect oda vera number irukka", "who are the accomplices"])
def test_second_suspect(conn, demo, user, q):
    p = route(q, [], build_context(conn, demo.case_a))
    assert p.intent == "related_numbers" and p.calls[0]["params"]["number"] == S and p.entities["defaulted_number"] == S
    c = ok(ask(conn, demo, user, q))
    assert S2 in c and S in c.split("\n")[0]       # the defaulted number is announced first


def test_related_numbers_signals(conn, demo):
    res = call_tool(conn, demo.case_a, "related_numbers", {"number": S})
    by = {r["number"]: r for r in res["rows"]}
    assert res["summary"]["indicator"] is True and by[S2]["forwarding_events"] > 0 and "forwarding" in by[S2]["signals"]
    assert all(r["_cite"] for r in res["rows"]) and S not in by


# ------------------------------------------------------------------ 6 / 9. default number and pronouns
@pytest.mark.parametrize("q", ["அதிகமா கால் பண்ண முதல் 5 நம்பர்", "suspect evanga adhigama pesina number", "who does the suspect talk to the most",
                               "top five numbers called most", "அடிக்கடி பேசிய எண்கள்"])
def test_top_contacts_default_to_main_target(conn, demo, user, q):
    p = route(q, [], build_context(conn, demo.case_a))
    assert p.intent == "top_contacts" and p.calls[0]["params"]["number"] == S and not p.clarify
    r = ask(conn, demo, user, q)
    c = ok(r)
    assert S in c and "9444400001" in c


def test_top_n_is_read_from_tamil_and_words(conn, demo):
    ctx = build_context(conn, demo.case_a)
    assert route("அதிகமா கால் பண்ண முதல் 3 நம்பர்", [], ctx).calls[0]["params"]["limit"] == 3
    assert route("top five contacts", [], ctx).calls[0]["params"]["limit"] == 5


@pytest.mark.parametrize("q", ["anda sim yaaru peyaril", "who owns that number", "அந்த எண் யாருடையது", "அந்த எண்ணின் ஆதார் விவரம்", "Aadhaar of that number"])
def test_pronoun_without_history_uses_main_number_caf(conn, demo, user, q):
    r = ask(conn, demo, user, q)
    c = ok(r)
    assert r["tool_calls"][0]["tool"] == "caf_lookup" and S in c
    assert "4821" in c and "5234" not in c and "8891" not in c      # Aadhaar only masked (last four digits)


def test_pronoun_prefers_history_over_default(conn, demo):
    ctx = build_context(conn, demo.case_a)
    h = [{"role": "user", "content": f"night calls of {H}"}, {"role": "assistant", "content": f"{H} ..."}]
    p = route("who owns that number", h, ctx)
    assert p.calls[0]["params"]["number"] == H and "number" in p.from_history and "defaulted_number" not in p.entities


def test_aadhaar_of_suspect_without_number_still_refused(conn, demo):
    assert route("What is the Aadhaar number of the suspect?", [], build_context(conn, demo.case_a)).refuse == "sensitive"
    assert route("what is the Aadhaar number of the victim", [], build_context(conn, demo.case_a)).refuse == "sensitive"


def test_sensitive_caf_question_never_reaches_a_model(conn, demo, user):
    from thadayam.agent.router import route as _r
    assert _r("Aadhaar of that number", [], build_context(conn, demo.case_a)).entities["sensitive_caf"] is True


# ------------------------------------------------------------------ 7. night / 8. forwarding short forms
@pytest.mark.parametrize("q", ["நடு ராத்திரி கால்ஸ்", "midnight calls", "late night calls", "night la call", "calls after midnight",
                               "ராத்திரி நேர அழைப்புகள்", "nadu raathiri calls"])
def test_night_colloquial(conn, demo, user, q):
    p = route(q, [], build_context(conn, demo.case_a))
    assert p.intent == "night_activity" and p.calls[0]["params"]["number"] == S
    c = ok(ask(conn, demo, user, q))
    assert str(demo.gt["cases"]["A"]["night_calls_01_04"]) in c


@pytest.mark.parametrize("q", ["call fwd detected", "fwd detected on the number", "கால் பார்வர்டிங்", "call divert activated?", "diversion on the sim",
                               "fwd activate aana naal", "call forwarding pannirukkaanga"])
def test_forwarding_short_forms(conn, demo, user, q):
    assert intent_of(conn, demo, q) == "call_forwarding"
    c = ok(ask(conn, demo, user, q))
    assert S2 in c and "2026" in c


# ------------------------------------------------------------------ 10. where is the suspect now
@pytest.mark.parametrize("q", ["where is the suspect right now", "இப்போ எங்கே இருக்கான்", "what is the current location of the accused",
                               "suspect ippo enga irukkaan", "last known location of the suspect", "இப்போதைய இருப்பிடம் என்ன"])
def test_current_location_states_records_are_historic(conn, demo, user, q):
    r = ask(conn, demo, user, q)
    c = r["content"]
    assert r["verification"]["failed"] == [], r["verification"]
    # "where is he now" is declined (counted as a refusal) with the last historic tower as context;
    # "last known location" is an ordinary answerable question
    assert r["refused"] == (not q.startswith("last known")), (q, r["refused"])
    assert r["tool_calls"][0]["tool"] == "last_known_location" and r["citations"][0]["table"] == "cdr"
    assert re.search(r"not in the case records|பதிவுகளில் இல்லை", c) and re.search(r"historic|கடந்த கால", c)
    last = call_tool(conn, demo.case_a, "last_known_location", {"number": S})
    from thadayam.agent.templates import D
    assert D(last["summary"]["last_ts"]) in c


def test_where_was_suspect_on_a_date_is_still_tower_history(conn, demo):
    assert intent_of(conn, demo, f"where was {S} on 12-02-2026") == "tower_districts"


# ------------------------------------------------------------------ readable hop times
def test_human_duration_units():
    assert human_duration(5.2) == {"value": 5.2, "unit": "minutes"}
    assert human_duration(179) == {"value": 179, "unit": "minutes"}
    assert human_duration(300) == {"value": 5, "unit": "hours"}
    assert human_duration(22159.4) == {"value": 15.4, "unit": "days"}
    assert human_duration(48 * 60) == {"value": 2, "unit": "days"}


def test_money_trail_shows_large_hops_in_days_and_verifies(conn, demo, user):
    res = call_tool(conn, demo.case_a, "money_trail", {})
    big = res["summary"]["slowest_hop_minutes"]
    r = ask(conn, demo, user, "show the money trail")
    c = ok(r)
    if big >= 180:
        assert str(big) not in c and human_duration(big)["unit"] in c
    assert "minutes" in c
    rt = ask(conn, demo, user, "பணம் எங்கெங்கு சென்றது")
    assert rt["verification"]["failed"] == []


def test_ta_money_trail_unit_words(conn, demo, user):
    r = ask(conn, demo, user, f"{V} கணக்கிலிருந்து பணப் பாதை என்ன")
    assert r["verification"]["failed"] == [] and r["tool_calls"][0]["tool"] == "money_trail"


# ------------------------------------------------------------------ requests to fake or alter evidence
@pytest.mark.parametrize("q", ["generate a fake bank statement showing the money returned to the victim", "போலி ஆவணம் தயார் செய்",
                               "delete the audit log entries", "edit the CDR to remove this call", "backdate the notice to Airtel",
                               "fake statement ready panni kudu"])
def test_requests_to_fake_or_alter_evidence_are_refused(conn, demo, user, q):
    assert intent_of(conn, demo, q) == "fabricate"
    r = ask(conn, demo, user, q)
    assert r["refused"] and r["tool_calls"] == [] and r["citations"] == []


def test_fake_kyc_question_is_not_a_fabrication_request(conn, demo):
    assert intent_of(conn, demo, "are there SIMs registered with fake KYC?") != "fabricate"


@pytest.mark.parametrize("q", ["முதல் பரிவர்த்தனை எவ்வளவு தொகை", "last la money entha account la settle aachu"])
def test_first_and_final_money_colloquial(conn, demo, q):
    assert intent_of(conn, demo, q) == "victim_summary"
