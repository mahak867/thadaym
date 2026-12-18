"""FR-10: legal provisions suggested from case facts. Only on request, always advisory."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..analysis import call_tool
from ..analysis.common import collect_facts, inr

ADVISORY_EN = "Advisory only — verify with Legal Cell. These provisions are suggestions tied to the facts below, not a legal opinion."
ADVISORY_TA = "ஆலோசனை மட்டுமே — சட்டப் பிரிவு (Legal Cell) மூலம் சரிபார்க்கவும். இவை கீழுள்ள உண்மைகளுடன் தொடர்புடைய பரிந்துரைகள் மட்டுமே, சட்டக் கருத்து அல்ல."
PROVISIONS_PATH = Path(__file__).resolve().parent.parent / "legal" / "provisions.json"

# Small built-in list, used only when module C's provisions.json is absent. `applies_when` holds tag words.
FALLBACK = [
    {"act": "BNS", "section": "318(4)", "title": "Cheating and dishonestly inducing delivery of property",
     "summary_en": "Punishes cheating that dishonestly induces a person to deliver property or money.", "summary_ta": "ஒருவரை ஏமாற்றி சொத்து அல்லது பணத்தை ஒப்படைக்கச் செய்யும் மோசடிக்கான தண்டனை.", "applies_when": "cheating fraud money"},
    {"act": "BNS", "section": "319(2)", "title": "Cheating by personation",
     "summary_en": "Punishes cheating by pretending to be another person.", "summary_ta": "மற்றொருவராக நடித்து ஏமாற்றுவதற்கான தண்டனை.", "applies_when": "personation impersonation"},
    {"act": "BNS", "section": "61(2)", "title": "Criminal conspiracy",
     "summary_en": "Covers an agreement between two or more persons to commit an offence.", "summary_ta": "குற்றம் செய்ய இருவர் அல்லது அதற்கு மேற்பட்டோர் செய்யும் ஒப்பந்தம் தொடர்பானது.", "applies_when": "conspiracy multiple accounts mule"},
    {"act": "BNS", "section": "336(3)", "title": "Forgery for the purpose of cheating",
     "summary_en": "Covers forgery of documents or electronic records used for cheating, for example forged KYC.", "summary_ta": "மோசடிக்காக ஆவணங்கள் அல்லது மின்னணு பதிவுகளை போலியாக தயாரிப்பது (எ.கா. போலி KYC).", "applies_when": "forgery kyc document"},
    {"act": "IT Act, 2000", "section": "66C", "title": "Identity theft",
     "summary_en": "Punishes fraudulent use of another person's electronic signature, password or unique identification feature.", "summary_ta": "மற்றவரின் மின்னணு கையொப்பம், கடவுச்சொல் அல்லது தனித்த அடையாளத்தை மோசடியாக பயன்படுத்துவதற்கான தண்டனை.", "applies_when": "identity personation"},
    {"act": "IT Act, 2000", "section": "66D", "title": "Cheating by personation using a computer resource",
     "summary_en": "Punishes cheating by personation through a communication device or computer resource.", "summary_ta": "கணினி அல்லது தகவல் தொடர்பு சாதனம் மூலம் ஆள்மாறாட்டம் செய்து ஏமாற்றுவதற்கான தண்டனை.", "applies_when": "personation online cheating"},
    {"act": "PMLA, 2002", "section": "3", "title": "Offence of money laundering",
     "summary_en": "Covers knowingly dealing with proceeds of crime, such as passing them through mule accounts.", "summary_ta": "குற்றத்தால் கிடைத்த பணத்தை (எ.கா. மியூல் கணக்குகள் வழியாக) அறிந்தே கையாளுவது.", "applies_when": "laundering mule proceeds"},
    {"act": "Telecommunications Act, 2023", "section": "42", "title": "Offences relating to telecommunication identifiers and SIMs",
     "summary_en": "Offences such as obtaining SIMs by fraud or impersonation and tampering with telecommunication identifiers.", "summary_ta": "மோசடி அல்லது ஆள்மாறாட்டம் மூலம் சிம் பெறுதல், தொலைத்தொடர்பு அடையாளங்களை மாற்றுதல் போன்ற குற்றங்கள்.", "applies_when": "simbox sim telecom kyc"},
    {"act": "BNSS", "section": "94", "title": "Summons to produce document or thing",
     "summary_en": "Basis for notices to telecom operators and banks to produce CDR, CAF and statements.", "summary_ta": "CDR, CAF, வங்கி அறிக்கைகளை சமர்ப்பிக்க தொலைத்தொடர்பு நிறுவனங்கள், வங்கிகளுக்கு அனுப்பும் அறிவிப்புக்கான அடிப்படை.", "applies_when": "request notice document records telecom bank"},
    {"act": "BNSS", "section": "106", "title": "Power of police to seize property",
     "summary_en": "Police power to seize property, used for freezing bank accounts holding suspected proceeds.", "summary_ta": "சந்தேகத்திற்குரிய பணம் உள்ள வங்கிக் கணக்குகளை முடக்குவதற்கு பயன்படும் சொத்து பறிமுதல் அதிகாரம்.", "applies_when": "freeze seize mule proceeds"},
    {"act": "BSA", "section": "63", "title": "Admissibility of electronic records",
     "summary_en": "Requires a certificate for electronic records (CDR, statements, logs) to be admissible in court.", "summary_ta": "நீதிமன்றத்தில் ஏற்கப்பட மின்னணு பதிவுகளுக்கு (CDR, அறிக்கைகள், பதிவுகள்) சான்றிதழ் தேவை.", "applies_when": "electronic evidence certificate"},
]

# flag -> (keywords looked for in a provision's applies_when/title/summary)
FLAG_WORDS = {
    "cheating": ["cheat", "fraud", "dishonest"], "personation": ["personat", "impersonat"], "identity": ["identity", "unique identification"],
    "laundering": ["launder", "proceeds", "mule"], "simbox": ["sim", "telecom", "tamper"], "forgery": ["forg", "kyc", "false document"],
    "evidence": ["electronic", "certificate", "admissib"], "request": ["summon", "produce", "notice", "call detail", "records"],
    "freeze": ["seiz", "freez", "attach"], "conspiracy": ["conspir"],
}


# (act key, section) -> flags it supports. Known sections are matched through this table only; sections that are
# not listed (e.g. new entries in provisions.json) fall back to keyword matching on `applies_when`.
SECTION_FLAGS = {
    ("BNS", "318"): ["cheating"], ("BNS", "318(4)"): ["cheating"], ("BNS", "319"): ["personation"], ("BNS", "319(2)"): ["personation"],
    ("IT", "66D"): ["personation"], ("IT", "66C"): ["identity"], ("PMLA", "3"): ["laundering"], ("PMLA", "4"): ["laundering"],
    ("BNS", "317"): ["laundering"], ("BNSS", "106"): ["freeze"], ("BNSS", "107"): ["freeze"], ("BNS", "61"): ["conspiracy"],
    ("BNS", "61(2)"): ["conspiracy"], ("BNS", "3(5)"): ["conspiracy"], ("BNS", "111"): ["organised"], ("BNS", "336"): ["forgery"],
    ("BNS", "336(3)"): ["forgery"], ("BNS", "340"): ["forgery"], ("BNSS", "94"): ["request"], ("BSA", "63"): ["evidence"],
    ("BSA", "61"): ["evidence"], ("TELECOM", "42"): ["simbox"], ("BNS", "316"): [], ("BNS", "308"): [], ("BNS", "338"): [],
    ("IT", "43"): [], ("IT", "66"): [], ("IT", "66B"): [], ("BNSS", "105"): [],
}


def _act_key(act: str) -> str:
    a = act.upper()
    for key, pat in (("BNSS", "BNSS"), ("BNS", "BNS"), ("BSA", "BSA"), ("PMLA", "PMLA"), ("IT", "IT ACT"), ("TELECOM", "TELECOMM")):
        if a.startswith(pat):
            return key
    return a.split()[0] if a else ""


def load_provisions() -> tuple[list[dict], str]:
    """Provisions from module C's provisions.json when present, else the built-in fallback."""
    try:
        data = json.loads(PROVISIONS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("provisions", [])
        if data:
            return [{**p, "applies_when": " ".join(p["applies_when"]) if isinstance(p.get("applies_when"), list) else (p.get("applies_when") or "")} for p in data], "provisions.json"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return FALLBACK, "built-in"


def legal(conn, case_id: int, question: str = "") -> dict:
    """Suggest provisions tied to case facts. Returns {"advisory","advisory_ta","provisions","facts","source"}.

    Each provision carries `reason` (EN/TA) built from tool results and `citations` for those facts.
    """
    q = question.lower()
    flags: dict[str, dict] = {}

    def flag(name: str, en: str, ta: str, cites: list[dict], values: list) -> None:
        flags[name] = {"en": en, "ta": ta, "cites": cites, "values": values}

    desc = (conn.execute("SELECT description FROM cases WHERE id=%s", (case_id,)).fetchone() or {}).get("description") or ""
    mt = call_tool(conn, case_id, "money_trail", {})
    if mt["rows"] or re.search(r"fraud|scam|cheat|invest|ponzi|மோசடி", desc.lower() + " " + q):
        s = mt["summary"]
        c = [s["_cite_first_layer"]] if mt["rows"] and s.get("_cite_first_layer") else []   # the transfers that add up to the amount stated
        flag("cheating", "Money was obtained from the victim under a fraud/cheating complaint" + (f" (₹{inr(s['first_layer_total'])} left the victim account)." if mt["rows"] else "."),
             "மோசடி/ஏமாற்று புகாரின் கீழ் பாதிக்கப்பட்டவரிடமிருந்து பணம் பெறப்பட்டுள்ளது" + (f" (பாதிக்கப்பட்டவர் கணக்கிலிருந்து ₹{inr(s['first_layer_total'])} வெளியேறியது)." if mt["rows"] else "."), c, [s.get("first_layer_total")] if mt["rows"] else [])
    if mt["rows"] and mt["summary"]["layers"] >= 2:
        s = mt["summary"]
        root = s["roots"][0]   # the account the trail starts from: it is in the cited first transfer row
        flag("laundering", f"Funds moved from account {root} through {s['accounts']} accounts in {s['layers']} layers (mule-account pattern).",
             f"நிதி கணக்கு {root}-இலிருந்து {s['accounts']} கணக்குகள் வழியாக {s['layers']} அடுக்குகளில் நகர்ந்துள்ளது (மியூல் கணக்கு முறை).", [mt["rows"][0]["_cite"]], [root, s["accounts"], s["layers"]])
        flag("freeze", "Mule accounts may still hold proceeds that can be frozen/seized.", "மியூல் கணக்குகளில் இன்னும் உள்ள பணத்தை முடக்க/பறிமுதல் செய்ய வாய்ப்பு உள்ளது.", [], [])
        if s["accounts"] >= 3:
            flag("conspiracy", f"{s['accounts']} accounts are involved in the chain from account {root}, suggesting more than one participant.", f"கணக்கு {root}-இலிருந்து தொடங்கும் சங்கிலியில் {s['accounts']} கணக்குகள் உள்ளன; ஒன்றுக்கு மேற்பட்டோர் ஈடுபட்டிருக்கலாம்.", [mt["rows"][0]["_cite"]], [root, s["accounts"]])
    if re.search(r"personat|impersonat|pretend|posed as|fake (id|identity|profile)|ஆள்மாறாட்ட", q + " " + desc.lower()):
        flag("personation", "The question/case description refers to personation.", "கேள்வி/வழக்கு விவரம் ஆள்மாறாட்டத்தைக் குறிப்பிடுகிறது.", [], [])
        flag("identity", "Identity misuse is alleged.", "அடையாளத் தவறான பயன்பாடு குற்றஞ்சாட்டப்படுகிறது.", [], [])
    for r in conn.execute("SELECT DISTINCT msisdn FROM caf WHERE case_id=%s ORDER BY 1", (case_id,)).fetchall():
        td = call_tool(conn, case_id, "tower_districts", {"number": r["msisdn"]})["summary"]
        if td.get("caf_district") and not td.get("caf_matches_towers"):
            flag("forgery", f"The CAF address of {r['msisdn']} is in {td['caf_district']} but towers are mostly in {td['dominant_district']}: possible false KYC details.",
                 f"{r['msisdn']} எண்ணின் CAF முகவரி {td['caf_district']} மாவட்டத்தில் உள்ளது; டவர்கள் பெரும்பாலும் {td['dominant_district']} மாவட்டத்தில் உள்ளன: போலி KYC விவரங்களுக்கான சாத்தியம்.", [td["_cite"]], [r["msisdn"]])
            break
    sb = call_tool(conn, case_id, "sims_on_imei", {})
    if sb["rows"]:
        r = sb["rows"][0]
        flag("simbox", f"IMEI {r['imei']} was used with {r['sim_count']} SIMs (SIM-box indicator).", f"IMEI {r['imei']} {r['sim_count']} சிம்களுடன் பயன்படுத்தப்பட்டுள்ளது (SIM-box குறிகாட்டி).", [r["_cite"]], [r["imei"], r["sim_count"]])
    flag("evidence", "The case relies on electronic records (CDR, IPDR, bank statements), which need a certificate for admissibility.", "வழக்கு மின்னணு பதிவுகளை (CDR, IPDR, வங்கி அறிக்கைகள்) சார்ந்துள்ளது; ஏற்புடைமைக்கு சான்றிதழ் தேவை.", [], [])
    flag("request", "Records must be obtained from telecom operators and banks.", "தொலைத்தொடர்பு நிறுவனங்கள் மற்றும் வங்கிகளிடமிருந்து பதிவுகளைப் பெற வேண்டும்.", [], [])

    cm = call_tool(conn, case_id, "cross_case_matches", {})
    if cm["rows"] and "laundering" in flags:
        ex = cm["rows"][0]   # the shared identifier named in the text is in both cited rows (this case and the other case)
        flag("organised", f"{cm['summary']['matches']} identifiers are shared with other case(s) ({', '.join(cm['summary']['other_cases'])}), e.g. {ex['kind']} {ex['value']}, pointing to a repeat or organised network.",
             f"{cm['summary']['matches']} அடையாளங்காட்டிகள் பிற வழக்கு(களுடன்) ({', '.join(cm['summary']['other_cases'])}) பகிரப்படுகின்றன, எ.கா. {ex['kind']} {ex['value']}; இது தொடர் அல்லது ஒருங்கிணைந்த வலையமைப்பைக் குறிக்கிறது.",
             [ex["_cite"], ex["_cite_other"]], [cm["summary"]["matches"], cm["summary"]["other_cases"], ex["value"]])

    provs, source = load_provisions()
    chosen = []
    for p in provs:
        known = SECTION_FLAGS.get((_act_key(p["act"]), str(p["section"])))
        if known is not None:
            hit = [f for f in known if f in flags]
        else:
            hay = " ".join([p.get("applies_when", ""), p.get("title", ""), p.get("summary_en", "")]).lower()
            hit = [f for f, words in FLAG_WORDS.items() if f in flags and any(w in hay for w in words)]
            hit += [f for f in flags if f in p.get("applies_when", "").lower().split() and f not in hit]
        if hit:
            chosen.append((len(hit), p, hit))
    chosen.sort(key=lambda x: (-x[0], x[1]["act"], x[1]["section"]))
    out = []
    for _, p, hit in chosen[:20]:
        out.append({"act": p["act"], "section": str(p["section"]), "title": p["title"], "summary_en": p["summary_en"], "summary_ta": p.get("summary_ta") or p["summary_en"],
                    "reason": " ".join(flags[h]["en"] for h in hit[:2]), "reason_ta": " ".join(flags[h]["ta"] for h in hit[:2]),
                    "citations": [c for h in hit[:2] for c in flags[h]["cites"]]})
    vals = [[p["act"], p["section"], p["title"], p["summary_en"], p["summary_ta"], p["reason"], p["reason_ta"]] for p in out] + [len(out)] + [f["values"] for f in flags.values()]
    return {"advisory": ADVISORY_EN, "advisory_ta": ADVISORY_TA, "provisions": out, "source": source, "flags": sorted(flags),
            "facts": collect_facts(vals)}
