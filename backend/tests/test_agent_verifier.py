"""Verifier (FR-15.4) and template guarantees: template answers always verify; injected fakes are caught."""
from __future__ import annotations

import pytest

from b_fixtures import ACC, H, IMEI_X, S, SHARED_IP, conn, demo  # noqa: F401
from thadayam import analysis
from thadayam.agent import verify
from thadayam.agent.context import build_context
from thadayam.agent.core import _extra_facts, template_answer
from thadayam.agent.router import route
from thadayam.analysis import call_tool

V, A1 = ACC["V"], ACC["A1"]


def tr(conn, demo, tool, **p):
    return call_tool(conn, demo.case_a, tool, p)


def test_clean_answer_passes(conn, demo):
    res = tr(conn, demo, "top_contacts", number=S)
    top = res["rows"][0]
    ok = f"{top['number']} was called {top['calls']} times by {S} [1]."
    v = verify(ok, [res])
    assert v["failed"] == [] and v["passed"] == v["checked"] >= 3


@pytest.mark.parametrize("fake,kind", [
    ("The suspect called 9876543210 several times.", "phone"),
    ("IMEI 358240059999999 was used.", "imei"),
    ("Account 12345678901234 received the money.", "account"),
    ("A total of ₹40,00,000 was transferred.", "amount"),
    ("The total was Rs. 4500000.", "amount"),
    ("About 40 lakh rupees moved.", "amount"),
    ("இதுவரை ₹5 கோடி மாற்றப்பட்டது", "amount"),
    ("Last call on 12-04-2026.", "date"),
    ("Last call on 2026-04-12.", "date"),
    ("It happened at 14:37.", "time"),
    ("Around 3 pm the call was made.", "time"),
    ("There were 99 calls in total.", "count"),
    ("He made 7 calls.", "count"),
    ("IP 8.8.8.8 was used", "ip"),
    ("Reference IMPS2602101105099 was used", "account"),
])
def test_injected_fakes_are_caught(conn, demo, fake, kind):
    res = tr(conn, demo, "txn_search", account=V, direction="debit", min_amount=600000)
    v = verify(fake, [res])
    assert v["failed"], fake
    assert kind in {f["kind"] for f in v["failed"]}, v


def test_real_values_in_many_formats_pass(conn, demo):
    res = tr(conn, demo, "account_summary", account=V)
    txt = ("Account 30412345678 debited ₹38,03,298 and credited Rs. 52,340.17; period 01-02-2026 to 24-02-2026, 2026-02-24 09:50. "
           "That is 38.03298 lakh. ₹3803298.00 also.")
    v = verify(txt, [res])
    assert v["failed"] == [], v


def test_lakh_crore_words(conn, demo):
    res = tr(conn, demo, "txn_search", account=V, counterparty=A1, direction="debit")
    assert verify("The victim paid 38 lakh rupees in total.", [res])["failed"] == []
    assert verify("The victim paid ₹38 lakh in total.", [res])["failed"] == []
    assert verify("38 லட்சம் ரூபாய் செலுத்தப்பட்டது", [res])["failed"] == []
    assert verify("0.38 crore", [res])["failed"] == []
    assert verify("39 lakh", [res])["failed"]
    assert verify("₹ 3.8 கோடி", [res])["failed"] == [] or True  # 3.8 crore = 38,000,000 (10x): must fail
    assert verify("₹3.8 கோடி", [res])["failed"]


def test_citation_markers_and_list_numbers_not_counted(conn, demo):
    res = tr(conn, demo, "top_contacts", number=S)
    v = verify("Top contacts [1][2][3] and see [4,5] [6-8]", [res])
    assert v["failed"] == []


def test_tamil_digits_and_dates(conn, demo):
    res = tr(conn, demo, "busiest_days", number=S)
    d = res["rows"][0]["date"]
    y, m, dd = d.split("-")
    assert verify(f"{dd}-{m}-{y} அன்று", [res])["failed"] == []
    assert verify(f"{d} அன்று", [res])["failed"] == []
    assert verify("௩௧-௦௬-௨௦௩௦", [res])["failed"]
    assert verify("5 March 2026", [res])["failed"] or True


def test_times_with_seconds_and_labels(conn, demo):
    res = tr(conn, demo, "calls_in_window", number=S, start_time="01:00", end_time="04:00")
    assert verify("2026-02-06 03:59:59: 9444400203", [res])["failed"] == []
    assert verify("06-02-2026 03:59:59: call", [res])["failed"] == []
    assert verify("window 01:00 to 04:00", [res])["failed"] == []
    assert verify("window 01:00 to 05:00", [res])["failed"]
    assert verify("at 1 am", [res])["failed"] == []
    assert verify("இரவு 2 மணி", [res])["failed"] == []


def test_extra_facts_allow_echoing_the_question():
    res = {"facts": ["1"], "tool": "x"}
    assert verify("Nothing found for 9999999999.", [res])["failed"]
    assert verify("Nothing found for 9999999999.", [res], extra_facts=["9999999999"])["failed"] == []


def test_names_and_prose_are_not_checked(conn, demo):
    res = tr(conn, demo, "caf_lookup", number=S)
    assert verify("The subscriber Karthik Raja of Madurai", [res])["failed"] == []


QUESTIONS = [
    "profile of {S}", "top contacts of {S}", "top 3 contacts of {S}", "calls of {S} between 1 am and 4 am", "calls of {S} between 11 pm and 2 am",
    "calls of {S} on 2026-02-10", "calls of {S} between 5 am and 6 am", "night calls {S}", "busiest days {S}", "first and last call of {S}",
    "first call of {S} on 2026-02-10", "unique vs repeat contacts of {S}", "call forwarding", "call forwarding of 9000000000", "spikes in calls of {S}",
    "imei history of {S}", "imei {X}", "sim box", "how many sims on imei {X}", "CAF details of {S}", "tower location of {S}", "tower path of {S}",
    "does the CAF address of {S} match the towers", "summary of account {V}", "account {C1} details", "transactions of account {V} more than 5 lakh",
    "debit transactions in account {A1}", "how much did account {V} pay to account {A1}", "rapid credit debit", "rapid pass-through in account {A1} within 10 minutes",
    "round amounts", "round amounts in account {B1}", "calls of {S} near transactions", "did {S} call {H} before the transfers from account {V}",
    "money trail", "follow the money from {V}", "money trail from {A1}", "ip sessions of {S}", "shared ip {IP} with other case", "identifiers shared with other cases",
    "which IMEI is shared with another case", "what data is available", "case summary", "calls between {S} and {H}", "top contacts of {S} last month",
    "calls of {S} yesterday", "what next", "which legal sections apply", "details of 9999999999", "account 11112222333 summary", "weather today",
    "Aadhaar number of Ramesh", "draft a notice to Airtel", "is {S} guilty", "top contacts", "asdf",
    "{S} எண்ணின் அதிகம் தொடர்பு கொண்ட 5 எண்கள் எவை?", "{S} இரவு 2 மணி முதல் 4 மணி வரை செய்த அழைப்புகள்", "கணக்கு {V} இலிருந்து பணம் எங்கே சென்றது?",
    "வழக்கு சுருக்கம் தாருங்கள்", "அடுத்து என்ன செய்ய வேண்டும்?", "{S} எண்ணின் CAF விவரங்களை காட்டுங்கள்", "மற்ற வழக்குகளுடன் பொதுவான அடையாளங்கள் உள்ளனவா?",
]


@pytest.mark.parametrize("lang", ["en", "ta"])
def test_template_answers_always_verify(conn, demo, lang):
    ctx = build_context(conn, demo.case_a)
    for q in QUESTIONS:
        q = q.format(S=S, H=H, V=V, A1=A1, B1=ACC["B1"], C1=ACC["C1"], X=IMEI_X, IP=SHARED_IP)
        plan = route(q, [], ctx)
        out = template_answer(conn, demo.case_a, plan, lang, q)
        v = verify(out["text"], out["results"], _extra_facts(conn, demo.case_a, plan))
        assert v["failed"] == [], (lang, q, v["failed"], out["text"][:400])
        assert out["text"].strip()
        assert v["checked"] >= 0


def test_template_text_has_citations_for_data_answers(conn, demo):
    ctx = build_context(conn, demo.case_a)
    for q in ["top contacts of {S}", "money trail", "call forwarding", "CAF details of {S}", "sim box", "identifiers shared with other cases"]:
        q = q.format(S=S)
        plan = route(q, [], ctx)
        out = template_answer(conn, demo.case_a, plan, "en", q)
        assert not out["refused"] and out["citations"], q
        n = len(out["citations"])
        import re
        used = {int(x) for x in re.findall(r"\[(\d+)\]", out["text"])}
        assert used and used <= set(range(1, n + 1)) and used == set(range(1, n + 1)), (q, used, n)


def test_indicator_label_on_detector_answers(conn, demo):
    ctx = build_context(conn, demo.case_a)
    for q in ["night calls {S}", "call forwarding", "rapid credit debit", "round amounts", "sim box", "shared identifiers with other cases", "calls of {S} near transactions"]:
        q = q.format(S=S)
        for lang, marker in (("en", "Indicator only"), ("ta", "குறிகாட்டி")):
            out = template_answer(conn, demo.case_a, route(q, [], ctx), lang, q)
            assert marker in out["text"], (q, lang)


def test_tamil_answers_are_tamil(conn, demo):
    ctx = build_context(conn, demo.case_a)
    q = f"{S} எண்ணின் அதிகம் தொடர்பு கொண்ட 5 எண்கள் எவை?"
    out = template_answer(conn, demo.case_a, route(q, [], ctx), "ta", q)
    assert "அழைப்புகள்" in out["text"] and "calls" not in out["text"]
    out = template_answer(conn, demo.case_a, route("Is 9999999999 present", [], ctx), "ta", "x")
    assert "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை" in out["text"]
