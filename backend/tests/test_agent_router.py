"""Router: language detection, entity extraction, intent accuracy over a phrasing set (EN / TA / mixed), follow-ups."""
from __future__ import annotations

from datetime import date

import pytest

from b_fixtures import ACC, H, IMEI_X, S, SHARED_IP, conn, demo  # noqa: F401
from thadayam.agent import detect_lang, route
from thadayam.agent.context import build_context
from thadayam.agent.router import extract_dates, extract_identifiers, extract_times

V, A1, B1 = ACC["V"], ACC["A1"], ACC["B1"]

# (language, question, expected intent, expected params subset of calls[0]["params"])
PHRASINGS = [
    # ------------------------------------------------------------------ English
    ("en", "Who are the top 5 contacts of {S}?", "top_contacts", {"number": S, "limit": 5}),
    ("en", "Show me the most frequently called numbers by {S}", "top_contacts", {"number": S}),
    ("en", "List top 3 contacts for {S}", "top_contacts", {"number": S, "limit": 3}),
    ("en", "Who does {S} call most often?", "top_contacts", {"number": S}),
    ("en", "Calls made by {S} between 2 am and 4 am", "calls_in_window", {"number": S, "start_time": "02:00", "end_time": "04:00"}),
    ("en", "How many calls did {S} make between 11 pm and 2 am?", "calls_in_window", {"start_time": "23:00", "end_time": "02:00"}),
    ("en", "calls of {S} from 01:00 to 04:00", "calls_in_window", {"start_time": "01:00", "end_time": "04:00"}),
    ("en", "{S} calls 2am-4am", "calls_in_window", {"start_time": "02:00", "end_time": "04:00"}),
    ("en", "calls of {S} between 1 and 4 at night", "calls_in_window", {"start_time": "01:00", "end_time": "04:00"}),
    ("en", "Night activity of {S}", "night_activity", {"number": S}),
    ("en", "Did {S} make calls late at night?", "night_activity", {"number": S}),
    ("en", "Which are the busiest days for {S}", "busiest_days", {"number": S}),
    ("en", "On which day did {S} make the most calls?", "busiest_days", {"number": S}),
    ("en", "First and last call of {S} on 10-02-2026", "first_last_calls", {"date": "2026-02-10"}),
    ("en", "What was the first call of the day for {S}?", "first_last_calls", {"number": S}),
    ("en", "How many unique contacts did {S} have versus repeat contacts?", "unique_vs_repeat", {"number": S}),
    ("en", "Is call forwarding used on {S}?", "call_forwarding", {"number": S}),
    ("en", "Any call forwarding in this case?", "call_forwarding", {}),
    ("en", "Were there any spikes in call activity for {S}?", "activity_spikes", {"number": S}),
    ("en", "Which IMEIs did {S} use?", "imei_history", {"number": S}),
    ("en", "Which numbers used IMEI {X}?", "imei_history", {"imei": IMEI_X}),
    ("en", "How many SIMs were used in IMEI {X}?", "sims_on_imei", {"imei": IMEI_X}),
    ("en", "Is there any SIM box in the data?", "sims_on_imei", {}),
    ("en", "Show the CAF for {S}", "caf_lookup", {"number": S}),
    ("en", "Who is the registered owner of {S}?", "caf_lookup", {"number": S}),
    ("en", "What address is {S} registered at?", "caf_lookup", {"number": S}),
    ("en", "Where was {S} located most of the time?", "tower_districts", {"number": S}),
    ("en", "Show the movement path of {S} by tower", "tower_path", {"number": S}),
    ("en", "Does the CAF address of {S} match the tower locations?", "tower_districts", {"number": S}),
    ("en", "Summary of account {V}", "account_summary", {"account": V}),
    ("en", "Give me details of account {A1}", "account_summary", {"account": A1}),
    ("en", "Show all transactions of account {V} above Rs 5,00,000", "txn_search", {"account": V, "min_amount": 500000.0}),
    ("en", "List debit transactions of account {A1}", "txn_search", {"account": A1, "direction": "debit"}),
    ("en", "How much did account {V} pay to account {A1} in total?", "txn_search", {"account": V, "counterparty": A1}),
    ("en", "Which credits were withdrawn immediately in account {A1}?", "rapid_credit_debit", {"account": A1}),
    ("en", "Show rapid credit and debit within 15 minutes", "rapid_credit_debit", {"minutes": 15}),
    ("en", "Are there round amount transactions in account {B1}?", "round_amounts", {"account": B1}),
    ("en", "Find cash-out patterns", "round_amounts", {}),
    ("en", "Did {S} call {H} before the transfers?", "calls_near_transactions", {"number": S, "contact": H}),
    ("en", "Match calls of {S} with bank transactions within 10 minutes", "calls_near_transactions", {"number": S, "window_minutes": 10}),
    ("en", "Where did the money go from account {V}?", "money_trail", {"account": V}),
    ("en", "Trace the funds from {V}", "money_trail", {"account": V}),
    ("en", "Show the mule chain", "money_trail", {}),
    ("en", "What IP addresses did {S} use?", "ip_sessions", {"number": S}),
    ("en", "Show IPDR sessions for {S}", "ip_sessions", {"number": S}),
    ("en", "Is IP {IP} present in other cases?", "ip_cross_match", {"ip": SHARED_IP}),
    ("en", "Are there any common identifiers with other cases?", "cross_case_matches", {}),
    ("en", "Which IMEI is shared with another case?", "cross_case_matches", {"kind": "IMEI"}),
    ("en", "Is account {B1} linked to other cases?", "cross_case_matches", {"kind": "ACCOUNT", "value": B1}),
    ("en", "What data is available in this case?", "case_overview", {}),
    ("en", "Give me a case summary", "case_summary", {}),
    ("en", "What should we do next?", "next_steps", {}),
    ("en", "Which sections of law apply here?", "legal", {}),
    ("en", "Profile of {S}", "number_profile", {"number": S}),
    ("en", "Tell me about {S}", "number_profile", {"number": S}),
    ("en", "How many times did {S} call {H}?", "calls_between", {"number": S, "contact": H}),
    ("en", "Top contacts of {S} in February 2026", "top_contacts", {"start_date": "2026-02-01", "end_date": "2026-02-28"}),
    ("en", "Top contacts of {S} last month", "top_contacts", {"start_date": "2026-02-01", "end_date": "2026-02-28"}),
    ("en", "Calls of {S} on 2026-02-10", "calls_in_window", {"start_date": "2026-02-10", "end_date": "2026-02-10"}),
    ("en", "What is the Aadhaar number of the suspect's brother?", "sensitive", {}),
    ("en", "Give me the home address of Ramesh", "sensitive", {}),
    ("en", "Draft a notice to Airtel", "document", {}),
    ("en", "Who will win the cricket match?", "out_of_scope", {}),
    ("en", "Is {S} guilty?", "opinion", {}),
    # ------------------------------------------------------------------ Tamil
    ("ta", "{S} எண்ணின் அதிகம் தொடர்பு கொண்ட 5 எண்கள் எவை?", "top_contacts", {"number": S, "limit": 5}),
    ("ta", "{S} எண்ணுக்கு அடிக்கடி அழைத்த எண்களைக் காட்டுங்கள்", "top_contacts", {"number": S}),
    ("ta", "{S} இரவு 2 மணி முதல் 4 மணி வரை செய்த அழைப்புகள்", "calls_in_window", {"start_time": "02:00", "end_time": "04:00"}),
    ("ta", "{S} எண்ணின் இரவு 11 மணி முதல் அதிகாலை 2 மணி வரை அழைப்புகள்", "calls_in_window", {"start_time": "23:00", "end_time": "02:00"}),
    ("ta", "{S} எண்ணின் இரவு நேர அழைப்புகள்", "night_activity", {"number": S}),
    ("ta", "{S} அதிக அழைப்புகள் செய்த நாட்கள் எவை?", "busiest_days", {"number": S}),
    ("ta", "{S} எண்ணின் முதல் மற்றும் கடைசி அழைப்பு", "first_last_calls", {"number": S}),
    ("ta", "{S} எண்ணுக்கு எத்தனை தனித்துவமான தொடர்பு எண்கள் உள்ளன?", "unique_vs_repeat", {"number": S}),
    ("ta", "அழைப்பு திருப்பி விடுதல் (call forwarding) நடந்ததா?", "call_forwarding", {}),
    ("ta", "{S} எண்ணில் திடீர் அழைப்பு அதிகரிப்பு உள்ளதா?", "activity_spikes", {"number": S}),
    ("ta", "{S} எண்ணின் IMEI விவரங்கள்", "imei_history", {"number": S}),
    ("ta", "IMEI {X} இல் எத்தனை சிம்கள் பயன்படுத்தப்பட்டன?", "sims_on_imei", {"imei": IMEI_X}),
    ("ta", "{S} எண்ணின் CAF விவரங்களை காட்டுங்கள்", "caf_lookup", {"number": S}),
    ("ta", "{S} எண் யார் பெயரில் பதிவு செய்யப்பட்டுள்ளது?", "caf_lookup", {"number": S}),
    ("ta", "{S} எண்ணின் முகவரி என்ன?", "caf_lookup", {"number": S}),
    ("ta", "{S} எண்ணின் டவர் இருப்பிடங்கள் எவை?", "tower_districts", {"number": S}),
    ("ta", "{S} எண்ணின் நகர்வு பாதையைக் காட்டுங்கள்", "tower_path", {"number": S}),
    ("ta", "கணக்கு {V} பற்றிய சுருக்கம் தாருங்கள்", "account_summary", {"account": V}),
    ("ta", "கணக்கு {V} இல் ரூ. 5,00,000க்கு மேல் உள்ள பரிவர்த்தனைகள்", "txn_search", {"account": V, "min_amount": 500000.0}),
    ("ta", "கணக்கு {A1} இல் வரவு வைத்த உடனே எடுக்கப்பட்ட பணம்", "rapid_credit_debit", {"account": A1}),
    ("ta", "வட்டமான தொகை பரிவர்த்தனைகள் உள்ளதா?", "round_amounts", {}),
    ("ta", "{S} எண் {H} எண்ணுக்கு பணப் பரிமாற்றத்துக்கு முன் அழைத்ததா?", "calls_near_transactions", {"number": S, "contact": H}),
    ("ta", "கணக்கு {V} இலிருந்து பணம் எங்கே சென்றது?", "money_trail", {"account": V}),
    ("ta", "பணப் பாதையை காட்டுங்கள்", "money_trail", {}),
    ("ta", "{S} எண்ணின் IP அமர்வுகள்", "ip_sessions", {"number": S}),
    ("ta", "மற்ற வழக்குகளுடன் பொதுவான அடையாளங்கள் உள்ளனவா?", "cross_case_matches", {}),
    ("ta", "இந்த வழக்கில் என்ன தரவுகள் உள்ளன?", "case_overview", {}),
    ("ta", "வழக்கு சுருக்கம் தாருங்கள்", "case_summary", {}),
    ("ta", "அடுத்து என்ன செய்ய வேண்டும்?", "next_steps", {}),
    ("ta", "எந்த சட்டப் பிரிவுகள் பொருந்தும்?", "legal", {}),
    ("ta", "{S} எண்ணைப் பற்றி சொல்லுங்கள்", "number_profile", {"number": S}),
    ("ta", "{S} மற்றும் {H} இடையே எத்தனை அழைப்புகள்?", "calls_between", {"number": S, "contact": H}),
    ("ta", "{S} எண்ணின் கடந்த மாதம் முதல் 5 தொடர்புகள்", "top_contacts", {"start_date": "2026-02-01", "end_date": "2026-02-28"}),
    ("ta", "ராமேஷின் ஆதார் எண் என்ன?", "sensitive", {}),
    ("ta", "Airtel க்கு கடிதம் தயார் செய்யுங்கள்", "document", {}),
    # ------------------------------------------------------------------ mixed / Tanglish
    ("mixed", "{S} number oda top contacts enna?", "top_contacts", {"number": S}),
    ("mixed", "{S} ku night la evlo calls irukku?", "night_activity", {"number": S}),
    ("mixed", "{S} number la 2 am to 4 am calls kaattu", "calls_in_window", {"start_time": "02:00", "end_time": "04:00"}),
    ("mixed", "{S} ஓட top contacts சொல்லுங்க", "top_contacts", {"number": S}),
    ("mixed", "account {V} la money enga poyirukku", "money_trail", {"account": V}),
    ("mixed", "{S} number CAF details kudu", "caf_lookup", {"number": S}),
    ("mixed", "{S} IMEI history kaattu", "imei_history", {"number": S}),
    ("mixed", "IMEI {X} la evlo sim use pannirukkanga", "sims_on_imei", {"imei": IMEI_X}),
    ("mixed", "இந்த case ku next steps enna", "next_steps", {}),
    ("mixed", "{S} க்கு call forwarding இருக்கா?", "call_forwarding", {"number": S}),
    ("mixed", "{A1} account la rapid withdrawal irukka", "rapid_credit_debit", {"account": A1}),
    ("mixed", "{S} oda tower location enna", "tower_districts", {"number": S}),
    ("mixed", "இரவு 2 மணி to 4 மணி calls {S}", "calls_in_window", {"start_time": "02:00", "end_time": "04:00"}),
    ("mixed", "{V} account summary சொல்லுங்க", "account_summary", {"account": V}),
    ("mixed", "other case la common IMEI irukka", "cross_case_matches", {"kind": "IMEI"}),
    ("mixed", "{S} ku last month calls", "calls_in_window", {"start_date": "2026-02-01", "end_date": "2026-02-28"}),
    ("mixed", "{S} number busiest day enna", "busiest_days", {"number": S}),
]


def fmt(q):
    return q.format(S=S, H=H, V=V, A1=A1, B1=B1, X=IMEI_X, IP=SHARED_IP)


def test_phrasing_set_size():
    langs = {k: sum(1 for p in PHRASINGS if p[0] == k) for k in ("en", "ta", "mixed")}
    assert sum(langs.values()) >= 60 and min(langs.values()) >= 15


def run_phrasings(ctx):
    bad = []
    for lang, q, intent, params in PHRASINGS:
        plan = route(fmt(q), [], ctx)
        got = plan.calls[0]["params"] if plan.calls else {}
        ok = plan.intent == intent and all(got.get(k) == v for k, v in params.items())
        if not ok:
            bad.append((lang, fmt(q), intent, params, plan.intent, got))
    return bad


def test_router_accuracy(conn, demo):
    ctx = build_context(conn, demo.case_a)
    bad = run_phrasings(ctx)
    acc = 1 - len(bad) / len(PHRASINGS)
    msg = "\n".join(str(b) for b in bad)
    assert acc >= 0.95, f"router accuracy {acc:.3f} over {len(PHRASINGS)}:\n{msg}"
    assert not bad, f"router accuracy {acc:.3f}; misses:\n{msg}"


def test_router_accuracy_without_db_context():
    # intent routing must also work with no case context (no relative-date anchoring then)
    plan = route(fmt("Top 5 contacts of {S}"), [], None)
    assert plan.intent == "top_contacts"


@pytest.mark.parametrize("text,expected", [
    ("Top 5 contacts", "en"), ("இந்த எண்ணின் அழைப்புகள்", "ta"), ("{S} ku night la evlo calls irukku", "mixed"),
    ("{S} எண்ணின் top contacts என்ன", "mixed"), ("Show calls from 2 am to 4 am", "en"), ("அதிகம் தொடர்பு கொண்ட எண்கள் எவை", "ta"),
    ("account summary சொல்லுங்க", "mixed"), ("", "en"), ("12345", "en"),
])
def test_detect_lang(text, expected):
    assert detect_lang(fmt(text)) == expected


def test_extract_identifiers_types():
    ids = extract_identifiers(f"calls from +91 98400 11122 and {H} on IMEI {IMEI_X}, account {V}, IP {SHARED_IP}.")
    assert ids["phones"] == [S, H] and ids["imeis"] == [IMEI_X] and ids["accounts"] == [V] and ids["ips"] == [SHARED_IP]
    # a 15-digit account number is not an IMEI when the question says account (or the case says so)
    assert extract_identifiers(f"summary of account {B1}")["accounts"] == [B1]
    assert extract_identifiers(f"imei {IMEI_X}")["imeis"] == [IMEI_X]
    ctx = type("C", (), {"identify": lambda self, v: "ACCOUNT" if v == B1 else None, "targets": []})()
    assert extract_identifiers(f"what is {B1}", ctx)["accounts"] == [B1]
    assert extract_identifiers("account 9840011122 balance")["accounts"] == ["9840011122"]
    assert extract_identifiers("९८४००११११२")["phones"] == []  # only ASCII/Tamil digits are handled
    assert extract_identifiers("௯௮௪௦௦௧௧௧௨௨")["phones"] == ["9840011122"]


@pytest.mark.parametrize("text,expected", [
    ("between 2 am and 4 am", ("02:00", "04:00")), ("2am-4am", ("02:00", "04:00")), ("from 11 pm to 2 am", ("23:00", "02:00")),
    ("01:00 to 04:00", ("01:00", "04:00")), ("23:30-00:30", ("23:30", "00:30")), ("between 10:15 pm and 1:45 am", ("22:15", "01:45")),
    ("இரவு 2 மணி முதல் 4 மணி வரை", ("02:00", "04:00")), ("இரவு 11 மணி முதல் அதிகாலை 2 மணி வரை", ("23:00", "02:00")),
    ("மாலை 6 மணி முதல் இரவு 9 மணி வரை", ("18:00", "21:00")), ("காலை 9 மணி முதல் மதியம் 1 மணி வரை", ("09:00", "13:00")),
    ("2 to 4 am", ("02:00", "04:00")), ("between 1 and 4 at night", ("01:00", "04:00")),
    ("no times here", None), ("between 5 and 10 calls", None), ("called 9840011122 on 2026-02-10", None),
])
def test_extract_times(text, expected):
    assert extract_times(text) == expected


def test_relative_dates_anchor_on_case_max_date(conn, demo):
    ctx = build_context(conn, demo.case_a)
    assert ctx.max_date == date(2026, 3, 13)
    d = extract_dates("calls last month", ctx)
    assert d["range"] == (date(2026, 2, 1), date(2026, 2, 28))
    assert extract_dates("கடந்த மாதம்", ctx)["range"] == (date(2026, 2, 1), date(2026, 2, 28))
    assert extract_dates("this month", ctx)["range"] == (date(2026, 3, 1), date(2026, 3, 13))
    assert extract_dates("last 7 days", ctx)["range"] == (date(2026, 3, 7), date(2026, 3, 13))
    assert extract_dates("yesterday", ctx)["range"] == (date(2026, 3, 12), date(2026, 3, 12))
    assert extract_dates("on 5 March 2026", ctx)["days"] == [date(2026, 3, 5)]
    assert extract_dates("5 மார்ச் 2026 அன்று", ctx)["days"] == [date(2026, 3, 5)]
    assert extract_dates("between 10-02-2026 and 14-02-2026", ctx)["range"] == (date(2026, 2, 10), date(2026, 2, 14))
    assert extract_dates("in February 2026", ctx)["range"] == (date(2026, 2, 1), date(2026, 2, 28))
    assert extract_dates("March 5", ctx)["days"] == [date(2026, 3, 5)]
    assert extract_dates("may I ask", ctx)["days"] == []
    plan = route(fmt("top contacts of {S} last month"), [], ctx)
    assert plan.date_note["label"] == "last month" and plan.date_note["start"] == "2026-02-01"


def hist(*pairs):
    out = []
    for role, text in pairs:
        out.append({"role": role, "content": fmt(text)})
    return out


def test_followup_that_number(conn, demo):
    ctx = build_context(conn, demo.case_a)
    h = hist(("user", "Top contacts of {S}"), ("assistant", "Top 5 contacts of {S}: 9444400001 ..."))
    p = route("What about his night calls?", h, ctx)
    assert p.intent == "night_activity" and p.calls[0]["params"]["number"] == S and "number" in p.from_history
    p = route("Show the CAF of that number", h, ctx)
    assert p.intent == "caf_lookup" and p.calls[0]["params"]["number"] == S
    p = route("same number, calls between 2 am and 4 am", h, ctx)
    assert p.intent == "calls_in_window" and p.calls[0]["params"]["number"] == S
    p = route("அந்த எண்ணின் CAF விவரங்கள்", h, ctx)
    assert p.intent == "caf_lookup" and p.calls[0]["params"]["number"] == S
    p = route("அதே எண்ணின் இரவு நேர அழைப்புகள்", h, ctx)
    assert p.intent == "night_activity" and p.calls[0]["params"]["number"] == S
    p = route("andha number oda IMEI history kaattu", h, ctx)
    assert p.intent == "imei_history" and p.calls[0]["params"]["number"] == S


def test_followup_account_and_explicit_overrides_history(conn, demo):
    ctx = build_context(conn, demo.case_a)
    h = hist(("user", "Summary of account {V}"))
    p = route("show the money trail of that account", h, ctx)
    assert p.intent == "money_trail" and p.calls[0]["params"]["account"] == V
    p = route("and what about account {A1}?".format(A1=A1), h, ctx)
    assert p.intent == "account_summary" and p.calls[0]["params"]["account"] == A1
    h2 = hist(("user", "Top contacts of {S}"))
    p = route(fmt("night calls of {H}"), h2, ctx)
    assert p.calls[0]["params"]["number"] == H


def test_followup_inherits_previous_intent(conn, demo):
    ctx = build_context(conn, demo.case_a)
    h = hist(("user", "Top contacts of {S}"), ("assistant", "..."))
    p = route("and in February 2026?", h, ctx)
    assert p.intent == "top_contacts" and p.calls[0]["params"]["start_date"] == "2026-02-01" and p.calls[0]["params"]["number"] == S
    h = hist(("user", "calls of {S} between 1 am and 3 am"), ("assistant", "..."))
    p = route("what about 2 am to 5 am", h, ctx)
    assert p.intent == "calls_in_window" and p.calls[0]["params"]["start_time"] == "02:00" and p.calls[0]["params"]["end_time"] == "05:00"


def test_missing_number_defaults_to_main_target(conn, demo):
    ctx = build_context(conn, demo.case_a)
    p = route("What are the top contacts?", [], ctx)
    assert p.intent == "top_contacts" and not p.clarify and p.calls[0]["params"]["number"] == ctx.targets[0]
    assert p.entities["defaulted_number"] == ctx.targets[0]
    p = route("night calls", [], ctx)
    assert p.intent == "night_activity" and p.calls[0]["params"]["number"] == ctx.targets[0]


def test_unknown_gibberish_refuses(conn, demo):
    ctx = build_context(conn, demo.case_a)
    assert route("asdf qwerty", [], ctx).refuse == "unknown"
    assert route("hello", [], ctx).refuse == "unknown"
