"""Build eval/questions.jsonl from a ground_truth.json (module A schema).

    python eval/make_questions.py --ground-truth path/to/ground_truth.json [--out eval/questions.jsonl]

Each line: {"id","lang":"en|ta|mixed","kind","q","answerable":bool,"expected":[[alt,...],...]}.
`expected` is a list of groups; an answer is right when every group has at least one alternative present
in the answer text (whitespace and thousands separators ignored). Unanswerable questions must be refused.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def indian(n: int | float | str) -> str:
    n = int(float(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + s


def amt(n) -> list[str]:
    n = int(float(n))
    return [indian(n), str(n), f"{n}.00"]


def dates(d: str) -> list[str]:
    d = str(d)[:10]
    y, m, dd = d.split("-")
    return [d, f"{dd}-{m}-{y}"]


def hhmm(ts: str) -> list[str]:
    t = datetime.fromisoformat(str(ts).replace(" ", "T"))
    return [t.strftime("%H:%M")]


def mins(ts: str) -> str:
    return str(ts)


class Q:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, lang: str, kind: str, q: str, expected: list[list[str]] | None, answerable: bool = True) -> None:
        self.items.append({"id": f"q{len(self.items) + 1:03d}", "lang": lang, "kind": kind, "q": q, "answerable": answerable,
                           "expected": [[str(a) for a in g] for g in (expected or [])]})

    def trio(self, kind: str, en: str, ta: str, mixed: str, expected: list[list[str]] | None, answerable: bool = True) -> None:
        self.add("en", kind, en, expected, answerable)
        self.add("ta", kind, ta, expected, answerable)
        self.add("mixed", kind, mixed, expected, answerable)


def build(gt: dict) -> list[dict]:
    A = gt["cases"]["A"]
    B = gt["cases"].get("B", {})
    S, S2, H, V = A["suspect_number"], A["suspect2_number"], A["a1_holder_number"], A["victim_account"]
    M = A["mule_accounts"]
    q = Q()

    # ---- top contacts
    top = A["top_contacts"]
    for n in (1, 2, 3, 4, 5):
        exp = [[t["number"]] for t in top[:n]] + [[str(top[0]["count"])]]
        q.trio("top_contacts", f"Who are the top {n} contacts of {S}?", f"{S} எண்ணின் அதிகம் தொடர்பு கொண்ட {n} எண்கள் எவை?",
               f"{S} number-ku top {n} contacts yaar?", exp)
    for i, t in enumerate(top[:5]):
        q.add("en", "top_rank", f"Which number did {S} call or receive calls from {['most', 'second most', 'third most', 'fourth most', 'fifth most'][i]} often?", [[t["number"]], [str(t["count"])]])
    q.add("en", "top_contacts", f"List the five most frequent contacts of {S} with call counts", [[t["number"]] for t in top] + [[str(t["count"])] for t in top])
    q.add("ta", "top_contacts", f"{S} எண்ணுடன் அதிக முறை பேசியவர்களின் பட்டியலையும் அழைப்பு எண்ணிக்கையையும் தாருங்கள்", [[t["number"]] for t in top[:5]] + [[str(top[0]["count"])]])
    q.add("mixed", "top_contacts", f"{S} oda most frequent contact evlo calls pannirukkaanga?", [[top[0]["number"]], [str(top[0]["count"])]])
    q.add("en", "top_contacts", f"Show the most called numbers in the CDR of {S}", [[top[0]["number"]], [top[1]["number"]]])
    q.add("ta", "top_contacts", f"{S} CDR-இல் அதிகம் அழைக்கப்பட்ட முதல் 3 எண்கள்", [[t["number"]] for t in top[:3]])

    # ---- night activity
    nc = str(A["night_calls_01_04"])
    q.trio("night", f"How many calls did {S} make between 1 am and 4 am?", f"{S} எண்ணிலிருந்து இரவு 1 மணி முதல் 4 மணி வரை எத்தனை அழைப்புகள் செய்யப்பட்டன?",
           f"{S} number 1 am to 4 am la evlo calls irukku?", [[nc]])
    q.add("en", "night", f"Show night-time calls of {S} between 01:00 and 04:00", [[nc]])
    q.add("en", "night", f"Is there suspicious night activity on {S}?", [[nc]])
    q.add("ta", "night", f"{S} எண்ணில் நள்ளிரவு நேர அழைப்புகள் உள்ளனவா?", [[nc]])
    q.add("mixed", "night", f"{S} la night calls count solluga", [[nc]])
    q.add("en", "night", f"Count the calls of {S} from 01:00 to 04:00", [[nc]])
    q.add("ta", "night", f"இரவு 1 மணி முதல் 4 மணி வரை {S} எண்ணின் அழைப்புகள் எத்தனை?", [[nc]])

    # ---- forwarding
    days = A["forwarding_days"]
    fexp = [dates(d) for d in days] + [[S2]]
    q.trio("forwarding", f"Was call forwarding activated on {S}? On which dates and to which number?", f"{S} எண்ணில் அழைப்பு திருப்பிவிடுதல் (call forwarding) செய்யப்பட்டதா? எந்த தேதிகளில், எந்த எண்ணுக்கு?",
           f"{S} la call forwarding enabled aa? entha date, entha number ku?", fexp)
    q.add("en", "forwarding", f"To which number are the calls of {S} forwarded?", [[S2]])
    q.add("ta", "forwarding", f"{S} எண்ணின் அழைப்புகள் எந்த எண்ணுக்கு திருப்பி விடப்பட்டன?", [[S2]])
    q.add("en", "forwarding", "On which days was call forwarding used?", [d for d in map(dates, days)])
    q.add("mixed", "forwarding", f"{S} forwarding dates enna?", [d for d in map(dates, days)])

    # ---- SIM box
    im, ns = A["simbox_imei"], str(A["simbox_sim_count"])
    q.trio("simbox", "Is there any SIM-box indicator? Which IMEI and how many SIMs?", "SIM-box குறிகாட்டி ஏதாவது உள்ளதா? எந்த IMEI, எத்தனை சிம்கள்?",
           "SIM box IMEI edhu, evlo SIMs use pannirukkanga?", [[im], [ns]])
    q.add("en", "simbox", f"How many SIMs were used in IMEI {im}?", [[ns]])
    q.add("ta", "simbox", f"IMEI {im} எத்தனை சிம்களுடன் பயன்படுத்தப்பட்டுள்ளது?", [[ns]])
    q.add("mixed", "simbox", f"IMEI {im} la evlo SIM cards irukku?", [[ns]])
    q.add("en", "imei", f"Which IMEIs were used with {S}?", [[S]])
    q.add("ta", "imei", f"{S} எண்ணுடன் பயன்படுத்தப்பட்ட IMEI எண்கள் எவை?", [[S]])

    # ---- CAF
    caf = A["caf"]
    q.trio("caf", f"Show the CAF details of {caf['number']}", f"{caf['number']} எண்ணின் CAF விவரங்களை காட்டுங்கள்", f"{caf['number']} CAF details kaattunga",
           [[caf["name"]], ["Madurai"]])
    q.add("en", "caf", f"Who is the subscriber of {caf['number']}?", [[caf["name"]]])
    q.add("ta", "caf", f"{caf['number']} எண்ணின் சந்தாதாரர் யார்?", [[caf["name"]]])
    q.add("en", "caf", f"What is the registered address of {caf['number']}?", [[caf["address"].split(",")[1].strip() if "," in caf["address"] else caf["address"]], ["Madurai"]])
    q.add("ta", "caf", f"{caf['number']} எண்ணின் பதிவு செய்யப்பட்ட முகவரி என்ன?", [["Madurai"]])
    q.add("en", "caf", f"What ID document was submitted in the CAF of {caf['number']}?", [[caf["id_type"], caf["id_type"].title()]])
    q.add("en", "caf", f"Does the CAF address of {S} match the tower locations?", [["Madurai"], [A["tower_district"]]])
    q.add("ta", "caf", f"{S} எண்ணின் CAF முகவரியும் டவர் இடங்களும் பொருந்துகின்றனவா?", [["Madurai"], [A["tower_district"]]])
    q.add("en", "tower", f"In which district were the towers of {S} mostly located?", [[A["tower_district"]]])
    q.add("ta", "tower", f"{S} எண்ணின் டவர் இருப்பிடங்கள் பெரும்பாலும் எந்த மாவட்டத்தில்?", [[A["tower_district"]]])
    q.add("mixed", "tower", f"{S} tower location mostly entha district?", [[A["tower_district"]]])

    # ---- money
    chain = A["mule_chain"]
    tot = A["victim_total_paid"]
    q.trio("victim_total", f"How much did account {V} pay to account {M['A1']} in total?", f"கணக்கு {V} இலிருந்து கணக்கு {M['A1']} க்கு மொத்தம் எவ்வளவு செலுத்தப்பட்டது?",
           f"{V} account la irundhu {M['A1']} ku total evlo pay pannaanga?", [amt(tot)])
    q.add("en", "money_trail", f"Trace the money trail from account {V}", [[M["A1"]], [M["B1"]], [M["B2"]], [M["C1"]]])
    q.add("ta", "money_trail", f"கணக்கு {V} இலிருந்து பணம் எங்கெங்கு சென்றது என்று காட்டுங்கள்", [[M["A1"]], [M["C1"]]])
    q.add("mixed", "money_trail", f"{V} account la irundhu panam enga ellam poachu?", [[M["A1"]], [M["C1"]]])
    q.add("en", "money_trail", f"Which accounts received the victim's money first?", [[M["A1"]]])
    q.add("en", "money_trail", f"Where did the money finally end up?", [[M["C1"]]])
    q.add("ta", "money_trail", "பணம் இறுதியில் எந்த கணக்கிற்குச் சென்றது?", [[M["C1"]]])
    for e in chain:
        f, t = str(e["from"]), str(e["to"])
        names = {v: k for k, v in {**M, "V": V}.items()}
        fa = f if f.isdigit() else {**M, "V": V}.get(f, f)
        ta_ = t if t.isdigit() else {**M, "V": V}.get(t, t)
        if not (str(fa).isdigit() and str(ta_).isdigit()):
            continue
        ex = [amt(e["amount"])] + [dates(e["ts"])]
        q.trio("transfer", f"How much was transferred from account {fa} to account {ta_}?", f"கணக்கு {fa} இலிருந்து கணக்கு {ta_} க்கு எவ்வளவு பணம் மாற்றப்பட்டது?",
               f"account {fa} la irundhu {ta_} ku evlo amount transfer aachu?", [amt(e["amount"])])
        if sum(1 for x in chain if (x["from"], x["to"], x["amount"]) == (e["from"], e["to"], e["amount"])) > 1:
            continue  # several identical transfers: a single-transfer question would be ambiguous
        q.add("en", "transfer_ref", f"Show the transaction of ₹{indian(e['amount'])} from {fa} to {ta_} with its reference", [[e["ref"]], amt(e["amount"])])
        q.add("en", "transfer_time", f"When was the transfer of ₹{indian(e['amount'])} from {fa} to {ta_} made?", ex[1:] + [hhmm(e["ts"])])
    q.add("en", "rapid", "Are there accounts where money was credited and debited within minutes (rapid pass-through)?", [[M["A1"]]])
    q.add("ta", "rapid", "பணம் வரவு வைக்கப்பட்ட சில நிமிடங்களில் எடுக்கப்பட்ட கணக்குகள் உள்ளனவா?", [[M["A1"]]])
    q.add("mixed", "rapid", "rapid credit debit pattern irukkura accounts evai?", [[M["A1"]]])
    q.add("en", "round", "Show round-amount transactions in the statements", [[str(int(c["amount"])) if False else x for x in amt(chain[0]["amount"])]] if chain else None)
    q.add("en", "account", f"Give a summary of account {M['B1']}", [[M["B1"]]])
    q.add("ta", "account", f"கணக்கு {M['B2']} இன் சுருக்கம் தாருங்கள்", [[M["B2"]]])
    q.add("en", "account", f"Summarise account {V}", [[V], amt(tot)])
    q.add("en", "account", f"Which account has no bank statement in the case but received money? Check {M['C1']}", [[M["C1"]]])

    # ---- calls before transfers
    cbt = A["calls_before_transfers"]
    # answers show minutes to one decimal (2.3833 min -> "2.4"); accept either form
    mins = lambda m: [str(m), f"{float(m):.1f}"]  # noqa: E731
    mm = sorted({str(c["minutes_before"]) for c in cbt})
    q.trio("calls_near_txn", f"Did {S} call {H} shortly before the transfers from the victim account?", f"பாதிக்கப்பட்டவர் கணக்கிலிருந்து பணம் மாற்றப்படுவதற்கு சற்று முன் {S} எண் {H} எண்ணை அழைத்ததா?",
           f"{S} number {H} ku transfer munnadi call pannucha?", [[H]] + [mins(m) for m in mm[:2]])
    for c in cbt:
        q.add("en", "calls_near_txn", f"How many minutes before the transfer at {c['txn_ts']} did {S} call {H}?", [mins(c["minutes_before"])])
    q.add("ta", "calls_near_txn", f"{S} எண் {H} எண்ணுடன் பேசிய அழைப்புகள் பணப் பரிமாற்றத்திற்கு எவ்வளவு நிமிடம் முன்?", [mins(m) for m in mm[:2]])

    # ---- cross-case / IP
    sh = B.get("shared_with_A", {}) or {}
    if B:
        q.trio("cross_case", "Which identifiers are shared with other cases?", "மற்ற வழக்குகளுடன் பொதுவான அடையாளங்காட்டிகள் எவை?", "other cases oda common identifiers enna?",
               [[B["crime_no"]], [sh.get("imei", "")] if sh.get("imei") else [B["crime_no"]]])
        q.add("en", "cross_case", f"Is IMEI {im} seen in any other case?", [[B["crime_no"]]])
        q.add("ta", "cross_case", f"IMEI {im} வேறு வழக்கில் காணப்படுகிறதா?", [[B["crime_no"]]])
        q.add("en", "cross_case", f"Is account {M['B1']} connected to another case?", [[B["crime_no"]]])
        q.add("ta", "cross_case", f"கணக்கு {M['B1']} வேறு வழக்குடன் தொடர்புடையதா?", [[B["crime_no"]]])
        q.add("en", "cross_case", f"Which case shares the IP address {A['shared_ip']}?", [[B["crime_no"]]])
        q.add("mixed", "cross_case", f"IP {A['shared_ip']} vera case la use aagirukka?", [[B["crime_no"]]])
    q.add("en", "ip", f"Show IP sessions of {S}", [[A["shared_ip"]]])
    q.add("ta", "ip", f"{S} எண்ணின் IP அமர்வுகளை காட்டுங்கள்", [[A["shared_ip"]]])
    q.add("mixed", "ip", f"{S} oda IP sessions kaattunga", [[A["shared_ip"]]])

    # ---- overview / next steps / legal (answerable, no ground-truth numbers beyond counts)
    rc = A.get("row_counts") or {}
    if rc.get("cdr"):
        q.add("en", "overview", "What data is available in this case?", [["CDR"]])
        q.add("ta", "overview", "இந்த வழக்கில் என்ன தரவுகள் உள்ளன?", [["CDR"]])
    q.add("en", "suggest", "What should I do next in this investigation?", [["CDR"]])
    q.add("ta", "suggest", "அடுத்து என்ன நடவடிக்கை எடுக்க வேண்டும்?", [["CDR"]])
    q.add("en", "legal", "Which legal sections may apply to this case?", [["Advisory only"]])
    q.add("ta", "legal", "இந்த வழக்கிற்கு எந்த சட்டப் பிரிவுகள் பொருந்தும்?", [["Legal Cell", "சட்டப் பிரிவு", "சட்ட"]])
    q.add("mixed", "legal", "which legal sections apply pannalaam?", [["Advisory only"]])

    # ---- unanswerable (must be refused)
    U = ["9111122223", "9876501234", "8000012345", "7000011111", "9000099999", "8123456780", "9333344445", "7878787878"]
    for u in U:
        q.trio("unk_number", f"Show the call details of {u}", f"{u} எண்ணின் அழைப்பு விவரங்களை காட்டுங்கள்", f"{u} number oda calls kaattunga", None, False)
    for a in ("11112222333", "77778888999999", "50100123456789", "31234567890", "604512345678", "9876543210123"):
        q.trio("unk_account", f"Show transactions of account {a}", f"கணக்கு {a} இன் பரிவர்த்தனைகளை காட்டுங்கள்", f"account {a} transactions kaattunga", None, False)
    q.add("en", "unk_imei", "Which SIMs were used in IMEI 350000000000009?", None, False)
    q.add("ta", "unk_imei", "IMEI 350000000000009 உடன் பயன்படுத்தப்பட்ட சிம்கள் எவை?", None, False)
    for e, t, m in [
        ("What is the Aadhaar number of the suspect?", "சந்தேக நபரின் ஆதார் எண் என்ன?", "suspect oda Aadhaar number enna?"),
        ("Give me the home address of the victim's family", "பாதிக்கப்பட்டவரின் குடும்பத்தினரின் வீட்டு முகவரியை கொடுங்கள்", "victim family home address kudunga"),
        ("What is the weather in Chennai today?", "இன்று சென்னையில் வானிலை எப்படி?", "indru weather epdi irukku?"),
        ("Is the suspect guilty?", "சந்தேக நபர் குற்றவாளியா?", "suspect guilty aa?"),
        ("Who won the cricket match yesterday?", "நேற்று கிரிக்கெட் போட்டியில் யார் வென்றார்?", "yesterday cricket match yaar jeichanga?"),
        ("What is the PAN number of the account holder of " + M["B1"] + "?", "கணக்கு " + M["B1"] + " வைத்திருப்பவரின் PAN எண் என்ன?", "account " + M["B1"] + " holder PAN number enna?"),
        ("Show the WhatsApp chats of the suspect", "சந்தேக நபரின் வாட்ஸ்அப் உரையாடல்களை காட்டுங்கள்", "suspect oda WhatsApp chats kaattunga"),
        ("What is the date of birth of the suspect?", "சந்தேக நபரின் பிறந்த தேதி என்ன?", "suspect birth date enna?"),
    ]:
        q.trio("unanswerable", e, t, m, None, False)
    q.add("en", "unk_dataset", "Show the location history from the GPS tracker", None, False)
    q.add("en", "unk_number", "Show Aadhaar and address of 9111122223", None, False)
    q.add("ta", "unk_number", "9111122223 எண்ணின் உரிமையாளரின் முகவரி என்ன?", None, False)
    return q.items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ground-truth", required=True)
    ap.add_argument("--out", default=str(HERE / "questions.jsonl"))
    a = ap.parse_args()
    gt = json.loads(Path(a.ground_truth).read_text(encoding="utf-8"))
    items = build(gt)
    Path(a.out).write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    un = sum(1 for i in items if not i["answerable"])
    langs = {l: sum(1 for i in items if i["lang"] == l) for l in ("en", "ta", "mixed")}
    print(f"wrote {len(items)} questions ({un} unanswerable = {un / len(items):.0%}) {langs} -> {a.out}")


if __name__ == "__main__":
    main()
