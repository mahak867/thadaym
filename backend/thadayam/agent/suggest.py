"""FR-9 guidance: "what next?" suggestions built from gaps in the data (rules only, no model)."""
from __future__ import annotations

from decimal import Decimal

from ..analysis import call_tool
from ..analysis.common import agg_cite, cites_for, collect_facts, inr, setting_int

MOBILE = "^[6-9][0-9]{9}$"


def _item(kind: str, text: str, text_ta: str, finding: str, finding_ta: str, citations: list[dict], values: list) -> dict:
    return {"kind": kind, "text": text, "text_ta": text_ta, "finding": finding, "finding_ta": finding_ta,
            "citations": citations, "facts": collect_facts(values)}


def suggestions(conn, case_id: int) -> list[dict]:
    """Rule-based next steps, each with its finding and citations, in English and Tamil.

    Rules: (1) frequent contact without CDR -> request CDR; (2) CAF address district differs from the dominant tower
    district -> verify CAF address; (3) money moved to an account with no statement -> trace / obtain statement;
    (4) SIM-box IMEI -> request IMEI-wise CDR; (5) identifiers shared with other cases -> coordinate;
    (6) call forwarded to a number with no CDR -> request its CDR/CAF.
    """
    out: list[dict] = []
    min_calls = setting_int(conn, "suggest_min_calls", 5)
    # 1. frequent contacts whose own CDR is missing
    rows = conn.execute(f"""SELECT c.target_no, c.other_no, count(*) AS n, min(c.id) AS cid FROM cdr c
            WHERE c.case_id=%s AND c.call_type IN ('MO','MT') AND c.other_no ~ '{MOBILE}'
              AND c.other_no NOT IN (SELECT DISTINCT target_no FROM cdr WHERE case_id=%s)
            GROUP BY 1,2 HAVING count(*) >= %s ORDER BY n DESC, c.other_no, c.target_no LIMIT 5""", (case_id, case_id, min_calls)).fetchall()
    cs = cites_for(conn, "cdr", [r["cid"] for r in rows])
    for r in rows:
        out.append(_item("request_cdr", f"Request the CDR of {r['other_no']} from the operator.", f"{r['other_no']} எண்ணின் CDR-ஐ தொலைத்தொடர்பு நிறுவனத்திடம் கோரவும்.",
                         f"{r['target_no']} had {r['n']} voice calls with {r['other_no']}, but the case has no CDR for {r['other_no']}.",
                         f"{r['target_no']} எண்ணுக்கும் {r['other_no']} எண்ணுக்கும் இடையே {r['n']} குரல் அழைப்புகள் உள்ளன; ஆனால் {r['other_no']} எண்ணின் CDR வழக்கில் இல்லை.",
                         [cs[r["cid"]]], [r["target_no"], r["other_no"], r["n"]]))
    # 2. CAF address vs tower district
    for r in conn.execute("SELECT DISTINCT msisdn FROM caf WHERE case_id=%s ORDER BY 1", (case_id,)).fetchall():
        td = call_tool(conn, case_id, "tower_districts", {"number": r["msisdn"]})
        s = td["summary"]
        if s.get("caf_district") and s.get("dominant_district") and not s.get("caf_matches_towers"):
            share = next((x for x in td["rows"] if x["district"] == s["dominant_district"]), None)
            out.append(_item("verify_caf", f"Verify the CAF address of {r['msisdn']} (field verification / KYC documents).", f"{r['msisdn']} எண்ணின் CAF முகவரியை சரிபார்க்கவும் (களச் சரிபார்ப்பு / KYC ஆவணங்கள்).",
                             f"The CAF address ({s['caf_address']}) is in {s['caf_district']}, but most tower events of {r['msisdn']} are in {s['dominant_district']}" + (f" ({share['share_percent']}%)." if share else "."),
                             f"CAF முகவரி ({s['caf_address']}) {s['caf_district']} மாவட்டத்தில் உள்ளது; ஆனால் {r['msisdn']} எண்ணின் பெரும்பாலான டவர் பதிவுகள் {s['dominant_district']} மாவட்டத்தில்" + (f" ({share['share_percent']}%) உள்ளன." if share else " உள்ளன."),
                             [s["_cite"]] + ([share["_cite"]] if share else []), [td["facts"]]))
    # 3. money sent to accounts without a statement
    thr = setting_int(conn, "trail_min_amount", 10000)
    rows = conn.execute("""SELECT t.counterparty AS acct, sum(t.debit) AS total, count(*) AS n, min(t.id) AS tid, array_agg(t.id ORDER BY t.txn_ts, t.id) AS ids, count(DISTINCT t.account_no) AS srcs
            FROM bank_txn t WHERE t.case_id=%s AND t.debit>0 AND t.counterparty ~ '^[0-9]{9,18}$'
              AND t.counterparty NOT IN (SELECT DISTINCT account_no FROM bank_txn WHERE case_id=%s)
            GROUP BY 1 HAVING sum(t.debit) >= %s ORDER BY total DESC, acct LIMIT 5""", (case_id, case_id, thr)).fetchall()
    cs = cites_for(conn, "bank_txn", [r["ids"][0] for r in rows])
    for r in rows:
        amt = "₹" + inr(r["total"])
        out.append(_item("trace_account", f"Trace account {r['acct']} and obtain its statement from the bank.", f"கணக்கு {r['acct']}-ஐ கண்டறிந்து அதன் வங்கி அறிக்கையை வங்கியிடம் இருந்து பெறவும்.",
                         f"{amt} was transferred to account {r['acct']} in {r['n']} transactions, and the case has no statement for it.",
                         f"கணக்கு {r['acct']}-க்கு {r['n']} பரிவர்த்தனைகளில் {amt} அனுப்பப்பட்டுள்ளது; இதற்கான வங்கி அறிக்கை வழக்கில் இல்லை.",
                         [agg_cite(cs[r["ids"][0]], r["ids"])], [r["acct"], r["n"], Decimal(r["total"])]))   # the total is the sum of these rows
    # 4. SIM box
    sb = call_tool(conn, case_id, "sims_on_imei", {})
    for r in sb["rows"]:
        out.append(_item("request_imei_cdr", f"Request IMEI-wise CDR for IMEI {r['imei']} from the operator(s).", f"IMEI {r['imei']}-க்கான IMEI வாரியான CDR-ஐ தொலைத்தொடர்பு நிறுவனம்(களிடம்) கோரவும்.",
                         f"IMEI {r['imei']} was used with {r['sim_count']} different SIMs ({r['events']} CDR events): a possible SIM-box indicator.",
                         f"IMEI {r['imei']} {r['sim_count']} வெவ்வேறு சிம்களுடன் பயன்படுத்தப்பட்டுள்ளது ({r['events']} CDR பதிவுகள்): SIM-box பயன்பாட்டிற்கான சாத்தியமான குறிகாட்டி.",
                         [r["_cite"]], [r["imei"], r["sim_count"], r["events"]]))
    # 5. shared identifiers with other cases
    cm = call_tool(conn, case_id, "cross_case_matches", {})
    by_case: dict[str, list[dict]] = {}
    for r in cm["rows"]:
        by_case.setdefault(r["other_crime_no"], []).append(r)
    for crime, rs in by_case.items():
        what = ", ".join(f"{r['kind']} {r['value']}" for r in rs)
        out.append(_item("coordinate_case", f"Coordinate with case {crime} ({rs[0]['other_station']}, {rs[0]['other_district']}).", f"வழக்கு {crime} ({rs[0]['other_station']}, {rs[0]['other_district']}) உடன் ஒருங்கிணைக்கவும்.",
                         f"This case shares {len(rs)} identifier(s) with case {crime}: {what}.", f"இந்த வழக்கு வழக்கு {crime} உடன் {len(rs)} அடையாளங்காட்டி(களை) பகிர்கிறது: {what}.",
                         [r["_cite"] for r in rs[:6]], [crime, len(rs), [r["value"] for r in rs]]))   # one row per shared value
    # 6. forwarded-to numbers without CDR
    fw = call_tool(conn, case_id, "call_forwarding", {})
    have = {r["target_no"] for r in conn.execute("SELECT DISTINCT target_no FROM cdr WHERE case_id=%s", (case_id,)).fetchall()}
    for r in fw["rows"]:
        if r["forwarded_to"] and r["forwarded_to"] not in have and not any(o["kind"] == "request_cdr" and r["forwarded_to"] in o["text"] for o in out):
            out.append(_item("request_cdr", f"Request the CDR and CAF of {r['forwarded_to']} (call-forwarding destination).", f"அழைப்பு திருப்பப்பட்ட {r['forwarded_to']} எண்ணின் CDR மற்றும் CAF-ஐ கோரவும்.",
                             f"Calls of {r['number']} were forwarded to {r['forwarded_to']} on {r['date']}, and the case has no CDR for it.",
                             f"{r['number']} எண்ணின் அழைப்புகள் {r['date']} அன்று {r['forwarded_to']} எண்ணுக்கு திருப்பப்பட்டுள்ளன; அதன் CDR வழக்கில் இல்லை.", [r["_cite"]], [r["forwarded_to"], r["number"], r["date"]]))
            break
    # group a long list of CAF-address checks into one item, so the strongest leads stay visible
    caf = [o for o in out if o["kind"] == "verify_caf"]
    if len(caf) > 3:
        nums = [o["text"].split(" of ", 1)[1].split(" ", 1)[0] for o in caf]
        shown = ", ".join(nums[:6]) + (f" and {len(nums) - 6} more" if len(nums) > 6 else "")
        shown_ta = ", ".join(nums[:6]) + (f" மற்றும் மேலும் {len(nums) - 6}" if len(nums) > 6 else "")
        grouped = _item("verify_caf", f"Verify the CAF addresses of {len(nums)} numbers (field verification / KYC documents): {shown}.",
                        f"{len(nums)} எண்களின் CAF முகவரிகளை சரிபார்க்கவும் (களச் சரிபார்ப்பு / KYC ஆவணங்கள்): {shown_ta}.",
                        f"For {len(nums)} numbers, the CAF address district differs from the district where most of their tower events are. "
                        f"Many SIMs registered far from where they are used can indicate SIMs obtained on borrowed or forged KYC.",
                        f"{len(nums)} எண்களுக்கு, CAF முகவரி மாவட்டம் அவற்றின் பெரும்பாலான டவர் பதிவுகள் உள்ள மாவட்டத்திலிருந்து வேறுபடுகிறது. "
                        f"பயன்படுத்தப்படும் இடத்திலிருந்து தொலைவில் பதிவு செய்யப்பட்ட பல சிம்கள், கடன் வாங்கிய அல்லது போலி KYC-யில் பெறப்பட்டவையாக இருக்கலாம்.",
                        [o["citations"][0] for o in caf[:6]], [len(nums), nums, max(len(nums) - 6, 0)])   # the CAF row of each number named in the text
        grouped["facts"] = sorted(set(grouped["facts"]) | {f for o in caf for f in o["facts"]}) if isinstance(grouped["facts"], list) else grouped["facts"]
        out = [o for o in out if o["kind"] != "verify_caf"] + [grouped]
    rank = {"request_imei_cdr": 0, "coordinate_case": 1, "trace_account": 2, "request_cdr": 3, "verify_caf": 4}
    out.sort(key=lambda o: rank.get(o["kind"], 9))  # stable: keeps each rule's own order
    return out
