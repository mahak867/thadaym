"""Deterministic Tamil / English answer templates, one per tool.

Every number, date, amount and identifier printed here is copied from a tool result (so it is in `facts`), and every
fact line is followed by citation markers such as ``[1][2]`` that map to the answer's ``citations`` list.
Findings from detector tools carry the indicator disclaimer (FR-8.6).
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Callable

from ..analysis.common import INDICATOR_NOTE_EN, INDICATOR_NOTE_TA, inr

MAXR = 10  # rows printed per answer; the rest stay in the tool result


class Renderer:
    """Collects citations and hands out [n] markers."""

    def __init__(self, lang: str):
        self.lang = lang
        self.citations: list[dict] = []
        self._idx: dict[tuple, int] = {}

    def c(self, *cites: dict | None) -> str:
        out = ""
        for ct in cites:
            if not ct:
                continue
            k = (ct["table"], ct["row_id"], len(ct.get("row_ids") or ()))   # an aggregate citation is a different marker from its first row
            if k not in self._idx:
                self.citations.append(ct)
                self._idx[k] = len(self.citations)
            out += f"[{self._idx[k]}]"
        return (" " + out) if out else ""

    def L(self, en: str, ta: str) -> str:
        return ta if self.lang == "ta" else en


def D(s: str | None) -> str:
    """'2026-02-10 11:05:00' -> '10-02-2026 11:05:00'; '2026-02-10' -> '10-02-2026'."""
    if not s:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(.*)$", str(s))
    return f"{m[3]}-{m[2]}-{m[1]}{m[4]}".replace("T", " ") if m else str(s)


def A(s) -> str:
    return "₹" + inr(Decimal(str(s)))


def _bul(lines: list[str]) -> str:
    return "\n".join("- " + x for x in lines)


def _typ(R: Renderer, t: str) -> str:
    return {"MO": R.L("outgoing", "வெளிச்செல்லும்"), "MT": R.L("incoming", "உள்வரும்"),
            "SMS_MO": "SMS " + R.L("outgoing", "வெளிச்செல்லும்"), "SMS_MT": "SMS " + R.L("incoming", "உள்வரும்")}.get(t, t)


def _period(R: Renderer, p: dict) -> str:
    a, b = p.get("start_date"), p.get("end_date")
    if a and b:
        return R.L(f" from {D(a)} to {D(b)}", f", {D(a)} முதல் {D(b)} வரை") if a != b else R.L(f" on {D(a)}", f", {D(a)} அன்று")
    if a:
        return R.L(f" from {D(a)}", f", {D(a)} முதல்")
    if b:
        return R.L(f" up to {D(b)}", f", {D(b)} வரை")
    return ""


def _indicator(R: Renderer) -> str:
    return "\n" + R.L(INDICATOR_NOTE_EN, INDICATOR_NOTE_TA)


def _src_note(R: Renderer, s: dict) -> str:
    if s.get("cdr_source") == "b_party":
        return "\n" + R.L("Note: this number has no CDR of its own in the case; figures come from other numbers' CDR where it appears as the other party.",
                          "குறிப்பு: இந்த எண்ணுக்கு இந்த வழக்கில் சொந்த CDR இல்லை; பிற எண்களின் CDR-இல் மறுமுனை எண்ணாக வரும் பதிவுகளிலிருந்தே புள்ளிவிவரங்கள் எடுக்கப்பட்டன.")
    return ""


def _more(R: Renderer, shown: int, total: int) -> str:
    return "\n" + R.L(f"(first {shown} of {total} rows listed)", f"({total} பதிவுகளில் முதல் {shown} மட்டும் காட்டப்பட்டுள்ளது)") if total > shown else ""


def _hm(R: Renderer, d: dict | None) -> str:
    """Readable duration ({"value","unit"} from analysis.common.human_duration) in the answer language."""
    if not d:
        return ""
    unit = {"minutes": R.L("minutes", "நிமிடங்கள்"), "hours": R.L("hours", "மணி நேரம்"), "days": R.L("days", "நாட்கள்")}[d["unit"]]
    return f"{d['value']} {unit}"


def _hm_range(R: Renderer, a: dict, b: dict) -> str:
    if a == b:
        return _hm(R, a)
    if a["unit"] == b["unit"]:
        return f"{a['value']}–{_hm(R, b)}"
    return R.L(f"{_hm(R, a)} to {_hm(R, b)}", f"{_hm(R, a)} முதல் {_hm(R, b)} வரை")


def _acct(a: str | None, bank: str | None = None, holder: str | None = None, R: Renderer | None = None) -> str:
    """'123 (SBI, NAME)'; a CASH-OUT pseudo account reads as a cash withdrawal."""
    a = a or ""
    if a.startswith("CASH-OUT:"):
        src = a.split(":", 1)[1]
        return (R.L(f"cash withdrawal from account {src}", f"கணக்கு {src}-இலிருந்து ரொக்கமாக எடுக்கப்பட்டது") if R else f"cash withdrawal from {src}")
    extra = ", ".join(x for x in (bank, holder) if x)
    return f"{a} ({extra})" if extra else a


# ============================================================================ telecom
def r_number_profile(res, R, extra=None):
    s, p = res["summary"], res["params"]
    n = p["number"]
    if s.get("cdr_source") == "none":
        cf = next((r["_cite"] for r in res["rows"] if r.get("kind") == "caf"), None)
        return R.L(f"No CDR of {n} is in the case. The CAF lists the subscriber as {s['subscriber_name']}.", f"{n} எண்ணுக்கு CDR இந்த வழக்கில் இல்லை. CAF-இன் படி சந்தாதாரர் {s['subscriber_name']}.") + R.c(cf)
    head = R.L(f"Number {n}: {s['events']} CDR events between {D(s['first_event'])} and {D(s['last_event'])}",
               f"எண் {n}: {D(s['first_event'])} முதல் {D(s['last_event'])} வரை {s['events']} CDR பதிவுகள்") + R.c(*(r["_cite"] for r in res["rows"] if r.get("kind") == "cdr"))   # first and last event rows
    body = R.L(f"- {s['voice_calls']} voice calls ({s['outgoing']} outgoing, {s['incoming']} incoming) and {s['sms']} SMS; "
               f"{s['distinct_contacts']} distinct voice contacts; total talk time {s['talk_time_s']} seconds.",
               f"- {s['voice_calls']} குரல் அழைப்புகள் (வெளிச்செல்லும் {s['outgoing']}, உள்வரும் {s['incoming']}), {s['sms']} SMS; "
               f"{s['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள்; மொத்த பேச்சு நேரம் {s['talk_time_s']} வினாடிகள்.")
    lines = [head, body]
    if s.get("forwarded_events"):
        lines.append(R.L(f"- {s['forwarded_events']} call-forwarding events are recorded.", f"- {s['forwarded_events']} அழைப்பு திருப்புதல் பதிவுகள் உள்ளன."))
    if s.get("operator"):
        lines.append(R.L(f"- Operator: {s['operator']}.", f"- தொலைத்தொடர்பு நிறுவனம்: {s['operator']}."))
    if s.get("imeis"):
        lst = ", ".join(f"{i['imei']} ({i['events']})" for i in s["imeis"])
        lines.append(R.L(f"- Handsets (IMEI, events): {lst}", f"- கைபேசி IMEI (பதிவுகள்): {lst}") + R.c(*(i["_cite"] for i in s["imeis"][:3])))
    if s.get("subscriber_name"):
        cf = next((r["_cite"] for r in res["rows"] if r.get("kind") == "caf"), None)
        lines.append(R.L(f"- Subscriber name per CAF: {s['subscriber_name']}", f"- CAF-இன் படி சந்தாதாரர் பெயர்: {s['subscriber_name']}") + R.c(cf))
    return "\n".join(lines) + _src_note(R, s)


def r_top_contacts(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return None
    head = R.L(f"Top {len(rows)} voice contacts of {p['number']}{_period(R, p)} by number of calls (SMS excluded; {s['total_voice_calls']} voice calls in total, "
               f"{s['distinct_contacts']} distinct contacts):",
               f"{p['number']} எண்ணின்{_period(R, p)} அழைப்பு எண்ணிக்கை அடிப்படையில் அதிகம் தொடர்பு கொண்ட {len(rows)} எண்கள் (SMS சேர்க்கப்படவில்லை; "
               f"மொத்தம் {s['total_voice_calls']} குரல் அழைப்புகள், {s['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள்):")
    lines = [R.L(f"{r['number']}: {r['calls']} calls ({r['outgoing']} outgoing, {r['incoming']} incoming), last call {D(r['last_call'])}",
                 f"{r['number']}: {r['calls']} அழைப்புகள் (வெளிச்செல்லும் {r['outgoing']}, உள்வரும் {r['incoming']}), கடைசி அழைப்பு {D(r['last_call'])}") + R.c(r["_cite"])
             for r in rows]
    return head + "\n" + _bul(lines) + _src_note(R, s)


def _call_lines(R, rows):
    out = []
    for r in rows[:MAXR]:
        out.append(R.L(f"{D(r['ts'])}: {_typ(R, r['type'])} call with {r['peer']}, {r['duration_s']} s",
                       f"{D(r['ts'])}: {r['peer']} உடன் {_typ(R, r['type'])} அழைப்பு, {r['duration_s']} வினாடிகள்") + R.c(r["_cite"]))
    return out


def r_calls_in_window(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    w = ""
    if p.get("start_time") and p.get("end_time"):
        w = R.L(f" between {p['start_time']} and {p['end_time']}" + (" (window crosses midnight)" if s.get("crosses_midnight") else "") + " (end time excluded)",
                f" {p['start_time']} முதல் {p['end_time']} வரை" + (" (நள்ளிரவைக் கடக்கும் நேரம்)" if s.get("crosses_midnight") else "") + " (முடிவு நேரம் சேர்க்கப்படவில்லை)")
    who = p["number"] + (R.L(f" with {p['contact']}", f", தொடர்பு எண் {p['contact']}") if p.get("contact") else "")
    if s["total_calls"] == 0:
        return R.L(f"No voice calls of {who}{w}{_period(R, p)} were found in the CDR (0 matches).",
                   f"{who} எண்ணுக்கு{w}{_period(R, p)} குரல் அழைப்புகள் CDR-இல் இல்லை (0 பதிவுகள்).")
    head = R.L(f"{s['total_calls']} voice calls of {who}{w}{_period(R, p)}; {s['distinct_contacts']} distinct contacts; talk time {s['talk_time_s']} seconds; "
               f"first {D(s['first_call'])}, last {D(s['last_call'])}.",
               f"{who} எண்ணின்{w}{_period(R, p)} {s['total_calls']} குரல் அழைப்புகள்; {s['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள்; பேச்சு நேரம் {s['talk_time_s']} வினாடிகள்; "
               f"முதல் அழைப்பு {D(s['first_call'])}, கடைசி அழைப்பு {D(s['last_call'])}.")
    head += R.c(*s["_cites"])   # the rows holding the first and the last call
    return head + "\n" + _bul(_call_lines(R, rows)) + _more(R, min(len(rows), MAXR), s["total_calls"]) + _src_note(R, s)


def r_night_activity(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    w = f"{s['window_start']}–{s['window_end']}"
    if s["night_calls"] == 0:
        return R.L(f"No voice calls of {p['number']} between {s['window_start']} and {s['window_end']} were found (0 calls out of {s['total_voice_calls']} voice calls).",
                   f"{p['number']} எண்ணுக்கு {s['window_start']} முதல் {s['window_end']} வரை குரல் அழைப்புகள் இல்லை ({s['total_voice_calls']} குரல் அழைப்புகளில் 0).")
    head = R.L(f"{s['night_calls']} voice calls of {p['number']} fall between {s['window_start']} and {s['window_end']}{_period(R, p)} "
               f"on {s['nights_with_calls']} different days, with {s['distinct_contacts']} distinct contacts ({s['total_voice_calls']} voice calls in total).",
               f"{p['number']} எண்ணின் {s['night_calls']} குரல் அழைப்புகள் {s['window_start']} முதல் {s['window_end']} வரையிலான நேரத்தில்{_period(R, p)} "
               f"{s['nights_with_calls']} வெவ்வேறு நாட்களில் நடந்துள்ளன; {s['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள் (மொத்தம் {s['total_voice_calls']} குரல் அழைப்புகள்).")
    lines = [R.L(f"{D(r['date'])}: {r['calls']} calls (earliest {r['earliest']}, latest {r['latest']})",
                 f"{D(r['date'])}: {r['calls']} அழைப்புகள் (முந்தையது {r['earliest']}, பிந்தையது {r['latest']})") + R.c(*r["_cites"]) for r in rows[:MAXR]]
    out = head + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), len(rows))
    if s.get("top_night_contacts"):
        tc = "; ".join(f"{c['number']} ({c['calls']})" for c in s["top_night_contacts"])
        out += "\n" + R.L(f"Most frequent night-time contacts (calls): {tc}", f"இரவு நேரத்தில் அதிகம் தொடர்பு கொண்ட எண்கள் (அழைப்புகள்): {tc}") + R.c(*(c["_cite"] for c in s["top_night_contacts"]))
    return out + _src_note(R, s) + _indicator(R)


def r_busiest_days(res, R, extra=None):
    rows, p = res["rows"], res["params"]
    head = R.L(f"Busiest {len(rows)} days for {p['number']} by voice calls:", f"{p['number']} எண்ணின் அதிக குரல் அழைப்புகள் நடந்த {len(rows)} நாட்கள்:")
    lines = [R.L(f"{D(r['date'])}: {r['calls']} calls with {r['distinct_contacts']} distinct contacts", f"{D(r['date'])}: {r['calls']} அழைப்புகள், {r['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள்") + R.c(r["_cite"]) for r in rows]
    return head + "\n" + _bul(lines) + _src_note(R, res["summary"])


def r_first_last_calls(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    out = []
    if s.get("first_call"):
        fc, lc = s["first_call"], s["last_call"]
        out.append(R.L(f"First voice call of {p['number']}{_period(R, p)}: {D(fc['ts'])} with {fc['peer']}{R.c(fc['_cite'])}; last: {D(lc['ts'])} with {lc['peer']}{R.c(lc['_cite'])}.",
                       f"{p['number']} எண்ணின்{_period(R, p)} முதல் குரல் அழைப்பு: {D(fc['ts'])}, {fc['peer']} உடன்{R.c(fc['_cite'])}; கடைசி அழைப்பு: {D(lc['ts'])}, {lc['peer']} உடன்{R.c(lc['_cite'])}."))
    lines = [R.L(f"{D(r['date'])}: first {r['first_time']} ({r['first_peer']}), last {r['last_time']} ({r['last_peer']})",
                 f"{D(r['date'])}: முதல் அழைப்பு {r['first_time']} ({r['first_peer']}), கடைசி அழைப்பு {r['last_time']} ({r['last_peer']})") + R.c(*r["_cites"]) for r in rows[:MAXR]]
    if len(rows) > 1 or (rows and not p.get("date")):
        out.append(R.L(f"Per day ({s['days']} days with calls):", f"நாள்வாரியாக ({s['days']} நாட்களில் அழைப்புகள் உள்ளன):"))
    return "\n".join(out) + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), s["days"]) + _src_note(R, s)


def r_unique_vs_repeat(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    head = R.L(f"{p['number']} had {s['voice_calls']} voice calls with {s['distinct_contacts']} distinct contacts: {s['contacted_once']} were contacted only once and "
               f"{s['repeat_contacts']} more than once.", f"{p['number']} எண்ணுக்கு {s['voice_calls']} குரல் அழைப்புகளில் {s['distinct_contacts']} வெவ்வேறு தொடர்பு எண்கள் உள்ளன: "
               f"{s['contacted_once']} எண்களுடன் ஒரே ஒரு முறையும், {s['repeat_contacts']} எண்களுடன் ஒன்றுக்கு மேற்பட்ட முறையும் தொடர்பு நடந்துள்ளது.")
    head += R.c(*(r["_cite"] for r in rows[:2]))
    lines = [R.L(f"{r['number']}: {r['calls']} calls", f"{r['number']}: {r['calls']} அழைப்புகள்") + R.c(r["_cite"]) for r in rows]
    return head + ("\n" + R.L("Most repeated contacts:", "அதிகமுறை தொடர்பு கொண்ட எண்கள்:") + "\n" + _bul(lines) if lines else "") + _src_note(R, s)


def r_call_forwarding(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return R.L("No call-forwarding events were found in the CDR records of this case.", "இந்த வழக்கின் CDR பதிவுகளில் அழைப்பு திருப்புதல் (call forwarding) பதிவுகள் எதுவும் இல்லை.")
    dates = ", ".join(D(d) for d in s["dates"])
    head = R.L(f"Call forwarding is recorded on {s['days']} days ({dates}); {s['events']} events, forwarded to {', '.join(s['forwarded_to'])}.",
               f"{s['days']} நாட்களில் ({dates}) அழைப்பு திருப்புதல் பதிவாகியுள்ளது; மொத்தம் {s['events']} பதிவுகள்; திருப்பப்பட்ட எண்: {', '.join(s['forwarded_to'])}.")
    lines = [R.L(f"{D(r['date'])}: {r['number']} forwarded to {r['forwarded_to']} ({r['events']} events, {r['first_time']}–{r['last_time']})",
                 f"{D(r['date'])}: {r['number']} எண்ணிலிருந்து {r['forwarded_to']} எண்ணுக்கு திருப்பம் ({r['events']} பதிவுகள், {r['first_time']}–{r['last_time']})") + R.c(*r["_cites"]) for r in rows[:MAXR]]
    return head + "\n" + _bul(lines) + _indicator(R)


def r_activity_spikes(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return R.L(f"No day with unusually high call volume was found for {p['number']} (daily average {s.get('daily_average', '')}).",
                   f"{p['number']} எண்ணுக்கு அசாதாரணமாக அதிக அழைப்புகள் நடந்த நாள் எதுவும் இல்லை.")
    head = R.L(f"{s['spike_days']} day(s) with unusually high voice-call volume for {p['number']} (daily average {s['daily_average']}, threshold {s['threshold']} over {s['days_observed']} days):",
               f"{p['number']} எண்ணுக்கு அசாதாரணமாக அதிக அழைப்புகள் நடந்த {s['spike_days']} நாள்(கள்) (தினசரி சராசரி {s['daily_average']}, வரம்பு {s['threshold']}, {s['days_observed']} நாட்கள் கணக்கில்):")
    lines = [R.L(f"{D(r['date'])}: {r['calls']} calls", f"{D(r['date'])}: {r['calls']} அழைப்புகள்") + R.c(r["_cite"]) for r in rows]
    return head + "\n" + _bul(lines) + _indicator(R)


def r_imei_history(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if s["mode"] == "imei":
        head = R.L(f"IMEI {p['imei']} appears with {s['distinct_numbers']} different numbers ({s['events']} CDR events):", f"IMEI {p['imei']} {s['distinct_numbers']} வெவ்வேறு எண்களுடன் காணப்படுகிறது ({s['events']} CDR பதிவுகள்):")
        lines = [R.L(f"{r['number']}: {r['events']} events, {D(r['first_seen'])} to {D(r['last_seen'])}", f"{r['number']}: {r['events']} பதிவுகள், {D(r['first_seen'])} முதல் {D(r['last_seen'])} வரை") + R.c(*r["_cites"]) for r in rows[:MAXR]]
        return head + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), len(rows))
    head = R.L(f"{p['number']} used {s['distinct_imeis']} handset(s) (IMEI):", f"{p['number']} எண் {s['distinct_imeis']} கைபேசி(கள்) (IMEI) பயன்படுத்தியுள்ளது:")
    lines = [R.L(f"{r['imei']}: {r['events']} events, {D(r['first_seen'])} to {D(r['last_seen'])}", f"{r['imei']}: {r['events']} பதிவுகள், {D(r['first_seen'])} முதல் {D(r['last_seen'])} வரை") + R.c(*r["_cites"]) for r in rows]
    return head + "\n" + _bul(lines) + _src_note(R, s)


def r_sims_on_imei(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if s["mode"] == "imei":
        head = R.L(f"IMEI {p['imei']} was used with {s['sim_count']} different SIMs (numbers) across {s['events']} CDR events.",
                   f"IMEI {p['imei']} {s['events']} CDR பதிவுகளில் {s['sim_count']} வெவ்வேறு சிம்களுடன் (எண்கள்) பயன்படுத்தப்பட்டுள்ளது.") + R.c(*(r["_cite"] for r in rows[:2]))
        if s["simbox_indicator"]:
            head += "\n" + R.L(f"This is at or above the SIM-box threshold of {s['simbox_threshold']} SIMs per handset: a possible SIM-box indicator.",
                               f"இது ஒரு கைபேசிக்கு {s['simbox_threshold']} சிம்கள் என்ற SIM-box வரம்பை எட்டுகிறது/மீறுகிறது: SIM-box பயன்பாட்டிற்கான சாத்தியமான குறிகாட்டி.")
        lines = [R.L(f"{r['number']}: {r['events']} events", f"{r['number']}: {r['events']} பதிவுகள்") + R.c(r["_cite"]) for r in rows[:MAXR]]
        return head + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), len(rows)) + _indicator(R)
    if not rows:
        return R.L(f"No handset (IMEI) is used with {s['simbox_threshold']} or more different SIMs in the CDR records.", f"எந்த IMEI-யும் {s['simbox_threshold']} அல்லது அதற்கு மேற்பட்ட வெவ்வேறு சிம்களுடன் CDR-இல் பயன்படுத்தப்படவில்லை.")
    head = R.L(f"{s['imeis_flagged']} handset(s) used with {s['simbox_threshold']} or more different SIMs (possible SIM-box):", f"{s['simbox_threshold']} அல்லது அதற்கு மேற்பட்ட சிம்களுடன் பயன்படுத்தப்பட்ட {s['imeis_flagged']} கைபேசி(கள்) (SIM-box சாத்தியம்):")
    lines = [R.L(f"IMEI {r['imei']}: {r['sim_count']} SIMs, {r['events']} events", f"IMEI {r['imei']}: {r['sim_count']} சிம்கள், {r['events']} பதிவுகள்") + R.c(r["_cite"]) for r in rows]
    return head + "\n" + _bul(lines) + _indicator(R)


def r_caf_lookup(res, R, extra=None):
    rows = res["rows"]
    if not rows:
        return None
    out = []
    for r in rows:
        f = [R.L(f"Subscriber record (CAF) for {r['number']}:", f"{r['number']} எண்ணின் சந்தாதாரர் பதிவு (CAF):")]
        items = [("name", "Name", "பெயர்"), ("father_or_spouse", "Father/spouse", "தந்தை/கணவன்/மனைவி"), ("dob", "Date of birth", "பிறந்த தேதி"),
                 ("address", "Address", "முகவரி"), ("id_type", "ID type", "அடையாள வகை"), ("id_number", "ID number", "அடையாள எண்"),
                 ("iccid", "ICCID", "ICCID"), ("imei_at_activation", "IMEI at activation", "செயல்பாட்டின் போதான IMEI"),
                 ("activation_date", "Activation date", "செயல்பாட்டு தேதி"), ("operator", "Operator", "நிறுவனம்"), ("circle", "Circle", "வட்டம்")]
        for k, en, ta in items:
            if r.get(k):
                v = D(r[k]) if k in ("dob", "activation_date") else r[k]
                if k == "id_number":  # Aadhaar Act s.29: never display the full number; the cited CAF row holds it
                    v = f"{v} (masked)" if not str(v)[:1].isdigit() else v
                f.append(f"{R.L(en, ta)}: {v}")
        out.append(f[0] + R.c(r["_cite"]) + "\n" + _bul(f[1:]))
    return "\n".join(out)


def r_tower_districts(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    lines = [R.L(f"{r['district']}: {r['events']} events ({r['share_percent']}%), first seen {D(r['first_seen'])}", f"{r['district']}: {r['events']} பதிவுகள் ({r['share_percent']}%), முதலில் {D(r['first_seen'])} அன்று") + R.c(r["_cite"]) for r in rows]
    head = R.L(f"Tower locations of {p['number']} by district ({s['events_with_tower']} events with tower data):", f"{p['number']} எண்ணின் டவர் இருப்பிடங்கள் மாவட்ட வாரியாக ({s['events_with_tower']} பதிவுகளில் டவர் தரவு உள்ளது):")
    out = head + "\n" + _bul(lines)
    if s.get("caf_address"):
        if s["caf_matches_towers"]:
            out += "\n" + R.L(f"The CAF address ({s['caf_address']}) is in {s['caf_district']}, the same district as the dominant tower district.",
                               f"CAF முகவரி ({s['caf_address']}) {s['caf_district']} மாவட்டத்தில் உள்ளது; இது டவர்கள் அதிகம் உள்ள மாவட்டத்துடன் பொருந்துகிறது.") + R.c(s["_cite"])
        else:
            out += "\n" + R.L(f"The CAF address ({s['caf_address']}) is in {s.get('caf_district') or 'an undetermined district'}, which differs from the dominant tower district {s.get('dominant_district')}: verify the CAF address.",
                               f"CAF முகவரி ({s['caf_address']}) {s.get('caf_district') or 'அறியப்படாத மாவட்டத்தில்'} உள்ளது; இது டவர்கள் அதிகம் பதிவான {s.get('dominant_district')} மாவட்டத்திலிருந்து வேறுபடுகிறது: CAF முகவரியை சரிபார்க்கவும்.") + R.c(s["_cite"]) + _indicator(R)
    return out


def r_tower_path(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    head = R.L(f"Tower path of {p['number']}: {s['stops']} stops across district(s) {', '.join(s['districts']) or 'unknown'} (first {s['shown']} shown):",
               f"{p['number']} எண்ணின் டவர் பாதை: {', '.join(s['districts']) or 'அறியப்படாத'} மாவட்டம்(களில்) {s['stops']} இடங்கள் (முதல் {s['shown']} காட்டப்பட்டுள்ளன):")
    lines = [R.L(f"{D(r['from_ts'])}: {r['tower_addr'] or r['cell_id']} ({r['events']} events)", f"{D(r['from_ts'])}: {r['tower_addr'] or r['cell_id']} ({r['events']} பதிவுகள்)") + R.c(r["_cite"]) for r in rows[:MAXR]]
    return head + "\n" + _bul(lines)


def r_calls_between(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not s["calls"]:
        return R.L(f"No voice calls between {p['number']} and {p['contact']} were found in the CDR (0 calls).", f"{p['number']} மற்றும் {p['contact']} இடையே குரல் அழைப்புகள் CDR-இல் இல்லை (0).")
    head = R.L(f"{s['calls']} voice calls between {p['number']} and {p['contact']} ({s['outgoing']} outgoing, {s['incoming']} incoming; talk time {s['talk_time_s']} seconds; first {D(s['first_call'])}, last {D(s['last_call'])}):",
               f"{p['number']} மற்றும் {p['contact']} இடையே {s['calls']} குரல் அழைப்புகள் (வெளிச்செல்லும் {s['outgoing']}, உள்வரும் {s['incoming']}; பேச்சு நேரம் {s['talk_time_s']} வினாடிகள்; முதல் {D(s['first_call'])}, கடைசி {D(s['last_call'])}):")
    return head + "\n" + _bul(_call_lines(R, rows)) + _more(R, min(len(rows), MAXR), s["calls"])


# ============================================================================ money
def _txn_lines(R, rows):
    out = []
    for r in rows[:MAXR]:
        d = R.L("credit", "வரவு") if r["direction"] == "credit" else R.L("debit", "பற்று")
        cp = r["counterparty"] or R.L("cash", "ரொக்கம்")
        ref = f", ref {r['ref']}" if r.get("ref") else ""
        out.append(R.L(f"{D(r['ts'])}: {d} {A(r['amount'])} {'from' if r['direction'] == 'credit' else 'to'} {cp} ({r['mode']}{ref}) in account {r['account']}",
                       f"{D(r['ts'])}: கணக்கு {r['account']} - {d} {A(r['amount'])}, {'அனுப்பியவர்' if r['direction'] == 'credit' else 'பெறுபவர்'} {cp} ({r['mode']}{ref})") + R.c(r["_cite"]))
    return out


def r_account_summary(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    a = p["account"]
    if s["has_statement"]:
        head = R.L(f"Account {a} ({s['bank']}, holder {s['holder']}): {s['txn_count']} transactions between {D(s['first_ts'])} and {D(s['last_ts'])}; total credits {A(s['total_credit'])}, "
                   f"total debits {A(s['total_debit'])}" + (f"; closing balance {A(s['closing_balance'])}" if s.get("closing_balance") else "") + ".",
                   f"கணக்கு {a} ({s['bank']}, உரிமையாளர் {s['holder']}): {D(s['first_ts'])} முதல் {D(s['last_ts'])} வரை {s['txn_count']} பரிவர்த்தனைகள்; மொத்த வரவு {A(s['total_credit'])}, "
                   f"மொத்த பற்று {A(s['total_debit'])}" + (f"; இறுதி இருப்பு {A(s['closing_balance'])}" if s.get("closing_balance") else "") + ".") + R.c(s["_cite"])
        lines = [R.L(f"{r['counterparty']}: received {A(r['received'])}, sent {A(r['sent'])} ({r['txns']} txns)", f"{r['counterparty']}: பெற்றது {A(r['received'])}, அனுப்பியது {A(r['sent'])} ({r['txns']} பரிவர்த்தனைகள்)") + R.c(r["_cite"]) for r in rows[:MAXR]]
        return head + "\n" + R.L("Main counterparties:", "முக்கிய தொடர்புடைய கணக்குகள்/நபர்கள்:") + "\n" + _bul(lines)
    head = R.L(f"No statement for account {a} is in the case, but it appears as a counterparty in {s['txn_count']} transactions: it received {A(s['total_received'])} and sent {A(s['total_sent'])} according to other accounts' statements.",
               f"கணக்கு {a}-க்கான வங்கி அறிக்கை இந்த வழக்கில் இல்லை; ஆனால் பிற கணக்குகளின் அறிக்கைகளில் {s['txn_count']} பரிவர்த்தனைகளில் இது தொடர்புடைய கணக்காக வருகிறது: இதற்கு {A(s['total_received'])} வந்துள்ளது, இதிலிருந்து {A(s['total_sent'])} சென்றுள்ளது.") + R.c(s["_cite"])
    lines = [R.L(f"via account {r['counterparty']}: received {A(r['received'])}, sent {A(r['sent'])} ({r['txns']} txns)", f"கணக்கு {r['counterparty']} வழியாக: பெற்றது {A(r['received'])}, அனுப்பியது {A(r['sent'])} ({r['txns']} பரிவர்த்தனைகள்)") + R.c(r["_cite"]) for r in rows[:MAXR]]
    return head + "\n" + _bul(lines) + "\n" + R.L("Suggestion: obtain this account's statement from the bank.", "பரிந்துரை: இந்த கணக்கின் அறிக்கையை வங்கியிடம் இருந்து பெறவும்.")


def r_txn_search(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    crit = []
    for k, en, ta in (("account", "account", "கணக்கு"), ("counterparty", "counterparty", "எதிர்தரப்பு"), ("direction", "direction", "வகை"), ("mode", "mode", "முறை")):
        if p.get(k):
            crit.append(f"{R.L(en, ta)} {p[k]}")
    for k, en, ta in (("min_amount", "min", "குறைந்தபட்சம்"), ("max_amount", "max", "அதிகபட்சம்")):
        if p.get(k):
            crit.append(f"{R.L(en, ta)} {A(p[k])}")
    if p.get("ref"):
        crit.append(f"{R.L('reference', 'குறிப்பு எண்')} {p['ref']}")
    cs = ", ".join(crit)
    if not s["total_txns"]:
        return R.L(f"No transactions match ({cs}) in the bank statements of this case (0 matches).", f"({cs}) என்ற நிபந்தனைக்கு பொருந்தும் பரிவர்த்தனைகள் இந்த வழக்கின் வங்கி அறிக்கைகளில் இல்லை (0).")
    note = ""
    if p.get("transfers_only"):
        note = "\n" + R.L(f"(Only transfers of {A(s['transfer_floor'])} or more to a named counterparty are considered; cash, card and small payments are left out.)",
                         f"({A(s['transfer_floor'])} அல்லது அதற்கு மேற்பட்ட, பெயரிடப்பட்ட எதிர்தரப்புக்கான பரிமாற்றங்கள் மட்டும் கணக்கில் எடுக்கப்பட்டன; ரொக்கம், அட்டை, சிறிய பணம் செலுத்தல்கள் சேர்க்கப்படவில்லை.)")
    if p.get("extremum") and rows:
        big = p["extremum"] == "max"
        lines = []
        for r in rows:
            d = R.L("credit", "வரவு") if r["direction"] == "credit" else R.L("debit", "பற்று")
            ref = f", ref {r['ref']}" if r.get("ref") else ""
            lines.append(R.L(f"{A(r['amount'])} on {D(r['ts'])}: {d} {'from' if r['direction'] == 'credit' else 'to'} {r['counterparty'] or 'cash'} ({r['mode']}{ref}) in account {r['account']}",
                             f"{D(r['ts'])} அன்று {A(r['amount'])}: கணக்கு {r['account']} - {d}, {'அனுப்பியவர்' if r['direction'] == 'credit' else 'பெறுபவர்'} {r['counterparty'] or 'ரொக்கம்'} ({r['mode']}{ref})") + R.c(r["_cite"]))
        head = R.L(f"The {'largest' if big else 'smallest'} single {p.get('direction', 'debit')} among {s['total_txns']} matching transactions ({cs}) is {A(s['extreme_amount'])}:",
                   f"பொருந்தும் {s['total_txns']} பரிவர்த்தனைகளில் ({cs}) {'மிகப் பெரிய' if big else 'மிகச் சிறிய'} ஒற்றை {R.L('debit', 'பற்று') if p.get('direction', 'debit') == 'debit' else R.L('credit', 'வரவு')} {A(s['extreme_amount'])}:")
        return head + "\n" + _bul(lines) + note
    head = R.L(f"{s['total_txns']} transactions match ({cs}){_period(R, p)}: total credits {A(s['total_credit'])}, total debits {A(s['total_debit'])}, from {D(s['first_ts'])} to {D(s['last_ts'])}.",
               f"({cs}){_period(R, p)} நிபந்தனைக்கு {s['total_txns']} பரிவர்த்தனைகள் பொருந்துகின்றன: மொத்த வரவு {A(s['total_credit'])}, மொத்த பற்று {A(s['total_debit'])}, {D(s['first_ts'])} முதல் {D(s['last_ts'])} வரை.")
    head += R.c(*s["_cites"])   # aggregate citation: the rows summed in the total (first and last row among them)
    return head + "\n" + _bul(_txn_lines(R, rows)) + _more(R, min(len(rows), MAXR), s["total_txns"]) + note


def r_rapid_credit_debit(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return R.L(f"No credit was debited onward within {s['window_minutes']} minutes in the bank statements of this case (0 pairs).", f"இந்த வழக்கின் வங்கி அறிக்கைகளில் வரவு வைக்கப்பட்ட பணம் {s['window_minutes']} நிமிடங்களுக்குள் வெளியே சென்ற பதிவு இல்லை (0).")
    head = R.L(f"{s['credits_flagged']} credits were debited onward within {s['window_minutes']} minutes ({s['pairs']} credit-debit pairs, {A(s['total_moved'])} moved; hops took {_hm_range(R, s['fastest'], s['slowest']) if s.get('fastest') else '-'}):",
               f"{s['credits_flagged']} வரவுகள் {s['window_minutes']} நிமிடங்களுக்குள் வெளியே அனுப்பப்பட்டுள்ளன ({s['pairs']} வரவு-பற்று இணைகள், {A(s['total_moved'])} நகர்த்தப்பட்டது; இடைவெளி {_hm_range(R, s['fastest'], s['slowest']) if s.get('fastest') else '-'}):")
    head += R.c(s["_cite"])   # the debit rows whose amounts the "moved" total adds up
    lines = []
    for r in rows[:MAXR]:
        m = r["minutes_after_credit"]
        # the debit row's own amount is printed (it is in the cited row); a debit shared by several credits also shows the part matched to this one
        part_en = f" ({A(r['amount_moved'])} of it matched to this credit)" if Decimal(r["amount_moved"]) != Decimal(r["debit_amount"]) else ""
        part_ta = f" (இதில் {A(r['amount_moved'])} இந்த வரவுடன் பொருந்துகிறது)" if Decimal(r["amount_moved"]) != Decimal(r["debit_amount"]) else ""
        lines.append(R.L(f"Account {r['account']}: credit {A(r['credit_amount'])} at {D(r['credit_ts'])} from {r['credit_from']}; {A(r['debit_amount'])} debited to {r['debit_to'] or 'cash'} at {D(r['debit_ts'])}{part_en}" + (f", {_hm(R, r['after_credit'])} later" if m is not None else ""),
                       f"கணக்கு {r['account']}: {D(r['credit_ts'])} அன்று {r['credit_from']} இடமிருந்து வரவு {A(r['credit_amount'])}; {D(r['debit_ts'])} அன்று {r['debit_to'] or 'ரொக்கமாக'} {A(r['debit_amount'])} பற்று{part_ta}" + (f", {_hm(R, r['after_credit'])} பிறகு" if m is not None else "")) + R.c(*r["_cites"]))
    accl = ""
    if s.get("by_account"):
        al = [R.L(f"{x['account']}: {x['pairs']} credit-debit pairs, {A(x['total_moved'])} moved" + (f", fastest hop {x['fastest_minutes']} min" if x.get("fastest_minutes") is not None else ""),
                  f"{x['account']}: {x['pairs']} வரவு-பற்று இணைகள், {A(x['total_moved'])} நகர்த்தப்பட்டது" + (f", மிக விரைவான இடைவெளி {x['fastest_minutes']} நிமி" if x.get("fastest_minutes") is not None else "")) + R.c(x["_cite"]) for x in s["by_account"]]
        accl = "\n" + R.L(f"Accounts that moved money onward within {s['window_minutes']} minutes of receiving it (largest amount first):",
                          f"பணம் பெற்ற {s['window_minutes']} நிமிடங்களுக்குள் அதை வெளியே அனுப்பிய கணக்குகள் (அதிக தொகை முதலில்):") + "\n" + _bul(al)
    lab = "\n" + R.L("Credit-debit pairs in time order:", "வரவு-பற்று இணைகள் (நேர வரிசை):") if accl else ""
    return head + accl + lab + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), s["pairs"]) + _indicator(R)


def r_round_amounts(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return R.L(f"No round-amount transactions (multiples of {p['multiple']}, at least {A(p['min_amount'])}) were found (0).", f"வட்டமான தொகை பரிவர்த்தனைகள் ({p['multiple']}-இன் மடங்கு, குறைந்தது {A(p['min_amount'])}) இல்லை (0).")
    head = R.L(f"{s['round_txns']} round-amount transactions (multiples of {p['multiple']}, at least {A(p['min_amount'])}), totalling {A(s['total_amount'])} across {s['distinct_counterparties']} counterparties.",
               f"{s['round_txns']} வட்டமான தொகை பரிவர்த்தனைகள் ({p['multiple']}-இன் மடங்கு, குறைந்தது {A(p['min_amount'])}); மொத்தம் {A(s['total_amount'])}, {s['distinct_counterparties']} எதிர்தரப்புகள்.") + R.c(s["_cite"])
    out = head
    if s.get("repeated_amounts"):
        rep = "; ".join(f"{A(x['amount'])} × {x['times']}" for x in s["repeated_amounts"])
        out += "\n" + R.L(f"Repeated amounts: {rep}", f"திரும்பத் திரும்ப வரும் தொகைகள்: {rep}")
    return out + "\n" + _bul(_txn_lines(R, rows)) + _more(R, min(len(rows), MAXR), s["round_txns"]) + _indicator(R)


def r_calls_near_transactions(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    who = p.get("number", "")
    if not rows:
        return R.L(f"No calls {('of ' + who) if who else ''} within {s['window_minutes']} minutes of a bank transaction were found (0 matches).", f"{s['window_minutes']} நிமிடங்களுக்குள் வங்கிப் பரிவர்த்தனையுடன் பொருந்தும் அழைப்புகள் எதுவும் இல்லை (0).")
    head = R.L(f"{s['matches']} calls {('of ' + who + ' ') if who else ''}occurred within {s['window_minutes']} minutes of a bank transaction ({s['calls_before_txn']} of them before the transaction"
               + (f", {s['min_minutes_before']} to {s['max_minutes_before']} minutes before" if s.get("min_minutes_before") is not None else "") + "):",
               f"{who + ' எண்ணின் ' if who else ''}{s['matches']} அழைப்புகள் வங்கிப் பரிவர்த்தனைக்கு {s['window_minutes']} நிமிடங்களுக்குள் நடந்துள்ளன (இவற்றில் {s['calls_before_txn']} பரிவர்த்தனைக்கு முன்"
               + (f", {s['min_minutes_before']} முதல் {s['max_minutes_before']} நிமிடங்கள் முன்" if s.get("min_minutes_before") is not None else "") + "):")
    lines = []
    for r in rows[:MAXR]:
        mb = r["minutes_before"]
        when = R.L(f"{mb} minutes before", f"{mb} நிமிடங்களுக்கு முன்") if mb > 0 else R.L("at the same time as", "அதே நேரத்தில்") if mb == 0 else R.L("after", "பின்")
        lines.append(R.L(f"Call at {D(r['call_ts'])} with {r['call_with']} ({r['call_duration_s']} s) was {when} the {r['direction']} of {A(r['amount'])} in account {r['account']} at {D(r['txn_ts'])}",
                         f"{D(r['call_ts'])} அன்று {r['call_with']} உடன் அழைப்பு ({r['call_duration_s']} வினாடிகள்), கணக்கு {r['account']}-இல் {D(r['txn_ts'])} அன்று நடந்த {A(r['amount'])} {'வரவு' if r['direction'] == 'credit' else 'பற்று'} பரிவர்த்தனைக்கு {when if mb > 0 else when}") + R.c(*r["_cites"]))
    return head + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), s["matches"]) + _indicator(R)


def r_money_trail(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return None
    head = R.L(f"Money trail from {', '.join(s['roots'])}: {s['transfers']} transfers across {s['accounts']} accounts in {s['layers']} layers; "
               f"{A(s['first_layer_total'])} was transferred from the source account to other accounts"
               + (f" (the account holder also withdrew {A(s['first_layer_cash'])} in cash)" if Decimal(str(s.get('first_layer_cash') or 0)) > 0 else "")
               + (f"; hops between credit and onward debit took {_hm_range(R, s['fastest_hop'], s['slowest_hop'])}" if s.get("fastest_hop") else "") + ".",
               f"{', '.join(s['roots'])} கணக்கிலிருந்து பணப் பாதை: {s['accounts']} கணக்குகள் வழியாக {s['layers']} அடுக்குகளில் {s['transfers']} பரிமாற்றங்கள்; "
               f"மூலக் கணக்கிலிருந்து பிற கணக்குகளுக்கு {A(s['first_layer_total'])} மாற்றப்பட்டது"
               + (f" (கணக்கு வைத்திருப்பவர் {A(s['first_layer_cash'])} ரொக்கமாகவும் எடுத்துள்ளார்)" if Decimal(str(s.get('first_layer_cash') or 0)) > 0 else "")
               + (f"; வரவுக்கும் அடுத்த பற்றுக்கும் இடையிலான நேரம் {_hm_range(R, s['fastest_hop'], s['slowest_hop'])}" if s.get("fastest_hop") else "") + ".")
    head += R.c(*s["_cites"]) if s.get("_cites") else R.c(rows[0]["_cite"])   # the transfers behind the first-layer total and the cash total
    lines = []
    for h in s["hops"][:MAXR + 4]:
        mm = f", {_hm_range(R, h['min_hop'], h['max_hop'])} after the credit" if h.get("min_hop") else ""
        mt = f", வரவுக்குப் பின் {_hm_range(R, h['min_hop'], h['max_hop'])}" if h.get("min_hop") else ""
        lines.append(R.L(f"Layer {h['layer']}: {h['from']} -> {h['to']}: {h['transfers']} transfer(s), {A(h['total'])}, first {D(h['first_ts'])}{mm}",
                         f"அடுக்கு {h['layer']}: {h['from']} -> {h['to']}: {h['transfers']} பரிமாற்றம்(கள்), {A(h['total'])}, முதலாவது {D(h['first_ts'])}{mt}") + R.c(h["_cite"]))
    out = head + "\n" + _bul(lines)
    if s["accounts_without_statement"]:
        out += "\n" + R.L(f"No statement in the case for: {', '.join(s['accounts_without_statement'])}.", f"இந்த கணக்குகளுக்கான வங்கி அறிக்கை வழக்கில் இல்லை: {', '.join(s['accounts_without_statement'])}.")
    return out


# ============================================================================ IPDR / cross-case
def r_ip_sessions(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    who = p.get("number") or p.get("ip") or ""
    if not s["sessions"]:
        return None
    head = R.L(f"{s['sessions']} IPDR sessions for {who}{_period(R, p)}: {s['distinct_public_ips']} public IPs, {s['distinct_destination_ips']} destination IPs.", f"{who}{_period(R, p)} - {s['sessions']} IPDR அமர்வுகள்: {s['distinct_public_ips']} பொது IP-கள், {s['distinct_destination_ips']} சேருமிட IP-கள்.")
    lines = [R.L(f"{'Public IP' if r['role'] == 'public_ip' else 'Destination IP'} {r['ip']}: {r['sessions']} sessions, {D(r['first_seen'])} to {D(r['last_seen'])}",
                 f"{'பொது IP' if r['role'] == 'public_ip' else 'சேருமிட IP'} {r['ip']}: {r['sessions']} அமர்வுகள், {D(r['first_seen'])} முதல் {D(r['last_seen'])} வரை") + R.c(*r["_cites"]) for r in rows[:MAXR]]
    return head + "\n" + _bul(lines)


def _match_lines(R, rows):
    out = []
    kinds = {"IMEI": ("IMEI", "IMEI"), "ACCOUNT": ("bank account", "வங்கி கணக்கு"), "IP": ("IP address", "IP முகவரி"), "PHONE": ("phone number", "தொலைபேசி எண்"), "UPI": ("UPI ID", "UPI ID")}
    for r in rows[:MAXR]:
        if r.get("scope") == "same_case_multiple_numbers":
            out.append(R.L(f"IP {r['value']} is used by {r['numbers']} different numbers in this case ({r['sessions']} sessions)", f"IP {r['value']} இந்த வழக்கில் {r['numbers']} வெவ்வேறு எண்களால் பயன்படுத்தப்பட்டுள்ளது ({r['sessions']} அமர்வுகள்)") + R.c(r["_cite"]))
            continue
        en, ta = kinds.get(r["kind"], (r["kind"], r["kind"]))
        out.append(R.L(f"{en} {r['value']} also appears in case {r['other_crime_no']} ({r['other_district']}); {r['rows_here']} rows here, {r['rows_in_other_case']} rows there",
                       f"{ta} {r['value']} வழக்கு {r['other_crime_no']} ({r['other_district']})-லும் காணப்படுகிறது; இங்கு {r['rows_here']} பதிவுகள், அங்கு {r['rows_in_other_case']} பதிவுகள்") + R.c(r["_cite"], r.get("_cite_other")))
    return out


def r_cross_case_matches(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return R.L("No identifier of this case (phone, IMEI, account, IP) was found in any other case.", "இந்த வழக்கின் எந்த அடையாளங்காட்டியும் (தொலைபேசி, IMEI, கணக்கு, IP) வேறு வழக்கில் காணப்படவில்லை.")
    head = R.L(f"{s['matches']} identifier(s) of this case also appear in other case(s): {', '.join(s['other_cases'])}.", f"இந்த வழக்கின் {s['matches']} அடையாளங்காட்டி(கள்) பிற வழக்கு(களில்) ({', '.join(s['other_cases'])}) காணப்படுகின்றன.")
    return head + "\n" + _bul(_match_lines(R, rows)) + _indicator(R)


def r_ip_cross_match(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return R.L("No IP address of this case matches another case, and no IP is shared by several numbers (0 matches).", "இந்த வழக்கின் எந்த IP முகவரியும் பிற வழக்கோடு பொருந்தவில்லை; பல எண்களால் பகிரப்பட்ட IP-யும் இல்லை (0).")
    head = R.L(f"{s['other_case_matches']} IP address(es) match other cases and {s['multi_number_ips']} IP(s) are used by several numbers in this case.", f"{s['other_case_matches']} IP முகவரி(கள்) பிற வழக்குகளுடன் பொருந்துகின்றன; {s['multi_number_ips']} IP(கள்) இந்த வழக்கில் பல எண்களால் பயன்படுத்தப்பட்டுள்ளன.")
    return head + "\n" + _bul(_match_lines(R, rows)) + _indicator(R)


def r_case_overview(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return None
    lines = []
    for r in rows:
        span = R.L(f" ({D(r['from'])} to {D(r['to'])})", f" ({D(r['from'])} முதல் {D(r['to'])} வரை)") if r.get("from") else ""
        lines.append(R.L(f"{r['dataset']}: {r['rows']} rows{span}", f"{r['dataset']}: {r['rows']} பதிவுகள்{span}") + R.c(r["_cite"]))
    out = R.L(f"Data available in case {s['crime_no']}:", f"வழக்கு {s['crime_no']}-இல் உள்ள தரவுகள்:") + "\n" + _bul(lines)
    if s.get("cdr_numbers"):
        nums = ", ".join(f"{x['number']} ({x['rows']})" for x in s["cdr_numbers"][:8])
        out += "\n" + R.L(f"CDR available for {s['cdr_number_count']} numbers, e.g. {nums}", f"{s['cdr_number_count']} எண்களுக்கு CDR உள்ளது, எ.கா. {nums}")
    if s.get("statement_accounts"):
        accs = ", ".join(f"{x['account']} ({x['bank']})" for x in s["statement_accounts"])
        out += "\n" + R.L(f"Bank statements for accounts: {accs}", f"வங்கி அறிக்கைகள் உள்ள கணக்குகள்: {accs}")
    if s.get("caf_numbers"):
        out += "\n" + R.L(f"CAF available for: {', '.join(s['caf_numbers'])}", f"CAF உள்ள எண்கள்: {', '.join(s['caf_numbers'])}")
    return out


# ============================================================================ victim / mules / account flows / case / related
def r_victim_summary(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return None
    focus = p.get("focus") or "all"
    va = _acct(s["victim_account"], s.get("bank"), s.get("holder"))
    ft, lt = s["first_transfer"], s["last_transfer"]
    to_first = _acct(ft["to"], ft.get("to_bank"), ft.get("to_holder"))
    c_first, c_last = ft["_cite"], lt["_cite"]
    n = s["outgoing_transfers"]
    finals = s["final_accounts"]

    def fin_line(f):
        who = _acct(f["account"], f.get("bank"), f.get("holder"), R)
        tail = R.L("", "")
        if f["cash_out"]:
            return R.L(f"{who}: {A(f['received'])} (last on {D(f['last_received_ts'])})", f"{who}: {A(f['received'])} (கடைசியாக {D(f['last_received_ts'])})") + R.c(f["_cite"])
        note = R.L("no statement for this account in the case", "இந்த கணக்கின் அறிக்கை வழக்கில் இல்லை") if not f["has_statement"] else R.L("no onward transfer in its statement", "அதன் அறிக்கையில் மேலும் பரிமாற்றம் இல்லை")
        return R.L(f"{who}: received {A(f['received'])} (last credit {D(f['last_received_ts'])}); {note}", f"{who}: {A(f['received'])} வரவு (கடைசி வரவு {D(f['last_received_ts'])}); {note}") + R.c(f["_cite"]) + tail

    tot, cash_c = s["_cite_total"], s["_cite_cash"]

    def loss():
        return R.L(f"The victim's account {va} sent a total of {A(s['total_sent'])} to other accounts in {n} transfers between {D(ft['ts'])} and {D(lt['ts'])}"
                   f"{R.c(tot)}. This is the loss as per the bank statements; the amount stated in the complaint itself is not in the records.",
                   f"பாதிக்கப்பட்டவரின் கணக்கு {va} இலிருந்து {D(ft['ts'])} முதல் {D(lt['ts'])} வரை {n} பரிமாற்றங்களில் மொத்தம் {A(s['total_sent'])} பிற கணக்குகளுக்கு அனுப்பப்பட்டுள்ளது"
                   f"{R.c(tot)}. இது வங்கி அறிக்கையின்படி இழப்பு; புகாரில் குறிப்பிட்ட தொகை பதிவுகளில் இல்லை.")
    # every lead is built on demand: a citation is only registered for text that is really printed
    leads = {
        "loss": loss,
        "all": loss,
        "account": lambda: R.L(f"The victim's account is {va}: it is the source of the money trail (it sends money to other accounts of this case but receives none from them)" + R.c(c_first) + ".",
                               f"பாதிக்கப்பட்டவரின் கணக்கு {va}: இதுவே பணப் பாதையின் மூலம் (இந்த வழக்கின் பிற கணக்குகளுக்கு பணம் அனுப்புகிறது; அவற்றிடமிருந்து பெறவில்லை)" + R.c(c_first) + "."),
        "first": lambda: R.L(f"The money first went to account {to_first}: {A(ft['amount'])} on {D(ft['ts'])} by {ft['mode']}" + R.c(c_first) + ".",
                             f"பணம் முதலில் கணக்கு {to_first}-க்கு சென்றது: {D(ft['ts'])} அன்று {A(ft['amount'])} ({ft['mode']})" + R.c(c_first) + "."),
        "count": lambda: R.L(f"Money was transferred from the victim's account {va} {n} times (total {A(s['total_sent'])}, to {s['receiving_accounts']} account(s))" + R.c(tot) + ".",
                             f"பாதிக்கப்பட்டவரின் கணக்கு {va} இலிருந்து {n} முறை பணம் அனுப்பப்பட்டுள்ளது (மொத்தம் {A(s['total_sent'])}, {s['receiving_accounts']} கணக்கு(கள்)க்கு)" + R.c(tot) + "."),
        "final": lambda: R.L(f"In the money trail from the victim's account {va}, the money finally ends at {s['final_account_count']} point(s): " + "; ".join(fin_line(f) for f in finals[:MAXR]) + ".",
                             f"பாதிக்கப்பட்டவரின் கணக்கு {va} இலிருந்து தொடங்கும் பணப் பாதையில் பணம் இறுதியாக {s['final_account_count']} இடத்தில்(களில்) முடிகிறது: " + "; ".join(fin_line(f) for f in finals[:MAXR]) + "."),
    }
    out = [leads.get(focus, loss)()]
    det = []
    if focus != "account":
        det.append(R.L(f"Victim account: {va}", f"பாதிக்கப்பட்டவர் கணக்கு: {va}") + R.c(c_first))
    if focus not in ("loss", "count", "all"):
        det.append(R.L(f"Transfers to other accounts: {n}, total {A(s['total_sent'])}", f"பிற கணக்குகளுக்கு பரிமாற்றங்கள்: {n}, மொத்தம் {A(s['total_sent'])}") + R.c(tot))
    if focus != "first":
        det.append(R.L(f"First transfer: {A(ft['amount'])} on {D(ft['ts'])} to {to_first}", f"முதல் பரிமாற்றம்: {D(ft['ts'])} அன்று {to_first}-க்கு {A(ft['amount'])}") + R.c(c_first))
    if focus not in ("count",):
        lto = _acct(lt["to"], lt.get("to_bank"), lt.get("to_holder"))
        det.append(R.L(f"Last transfer: {A(lt['amount'])} on {D(lt['ts'])} to {lto}", f"கடைசி பரிமாற்றம்: {D(lt['ts'])} அன்று {lto}-க்கு {A(lt['amount'])}") + R.c(c_last))
    if Decimal(str(s.get("cash_withdrawn") or 0)) > 0 and focus in ("all", "loss"):
        det.append(R.L(f"The account holder also withdrew {A(s['cash_withdrawn'])} in cash ({s['cash_withdrawals']} withdrawals); this is not counted above.",
                       f"கணக்கு வைத்திருப்பவர் {A(s['cash_withdrawn'])} ரொக்கமாகவும் எடுத்துள்ளார் ({s['cash_withdrawals']} முறை); இது மேலே சேர்க்கப்படவில்லை.") + R.c(cash_c))
    if focus in ("all", "first") and finals:
        det.append(R.L(f"The trail ({s['trail_accounts']} accounts, {s['trail_layers']} layers) finally ends at:", f"பணப் பாதை ({s['trail_accounts']} கணக்குகள், {s['trail_layers']} அடுக்குகள்) இறுதியாக முடிவது:"))
        det += ["  " + fin_line(f) for f in finals[:MAXR]]
    out.append(_bul(det))
    out.append(R.L(f"(Only transfers of {A(s['min_transfer_considered'])} or more are followed in the trail.)", f"({A(s['min_transfer_considered'])} அல்லது அதற்கு மேற்பட்ட பரிமாற்றங்கள் மட்டுமே பாதையில் பின்தொடரப்படுகின்றன.)"))
    return "\n".join(out)


def r_mule_accounts(res, R, extra=None):
    s, rows = res["summary"], res["rows"]
    if not rows:
        return None
    sk = res["params"].get("skip_first")
    head = R.L(f"{s['mule_accounts']} intermediate (possible mule) accounts {'downstream of the first receiver ' if sk else ''}received money in the trail from {', '.join(s['roots'])} ({s['with_statement']} with a statement in the case):",
               f"{', '.join(s['roots'])} கணக்கிலிருந்து தொடங்கும் பணப் பாதையில் பணம் பெற்ற {s['mule_accounts']} இடைநிலை (மியூல் சந்தேகத்துக்குரிய) கணக்குகள் ({s['with_statement']} கணக்குகளுக்கு அறிக்கை வழக்கில் உள்ளது):")
    lines = []
    for r in rows[:MAXR]:
        who = _acct(r["account"], r["bank"], r["holder"])
        nostmt = R.L("; no statement in the case", "; அறிக்கை வழக்கில் இல்லை") if not r["has_statement"] else ""
        lines.append(R.L(f"{who}: layer {r['layer']}, received {A(r['received'])}, passed on {A(r['sent_onward'])}, first credit {D(r['first_received_ts'])} from {r['first_received_from']}{nostmt}",
                         f"{who}: அடுக்கு {r['layer']}, பெற்றது {A(r['received'])}, அனுப்பியது {A(r['sent_onward'])}, முதல் வரவு {D(r['first_received_ts'])} ({r['first_received_from']} இடமிருந்து){nostmt}") + R.c(*r["_cites"]))
    return head + "\n" + _bul(lines) + _more(R, min(len(rows), MAXR), len(rows)) + _indicator(R)


def r_account_flows(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    a = p["account"]
    if not rows:
        return R.L(f"No transfers of {A(s['min_amount'])} or more to or from account {a}{_period(R, p)} were found in the bank statements of this case (0).",
                   f"கணக்கு {a}-க்கு அல்லது அதிலிருந்து {A(s['min_amount'])} அல்லது அதற்கு மேற்பட்ட பரிமாற்றங்கள் இந்த வழக்கின் வங்கி அறிக்கைகளில் இல்லை (0).")
    parts = []
    for d, en, ta in (("out", f"Account {a} sent money{_period(R, p)} to", f"கணக்கு {a}{_period(R, p)} பணம் அனுப்பிய கணக்குகள்"), ("in", f"Account {a} received money{_period(R, p)} from", f"கணக்கு {a}{_period(R, p)} பணம் பெற்ற கணக்குகள்")):
        sel = [r for r in rows if r["direction"] == d]
        if not sel:
            continue
        lines = []
        for r in sel[:MAXR]:
            who = _acct(r["counterparty"], r["bank"], r["holder"], R)
            lines.append(R.L(f"{who}: {r['transfers']} transfer(s), {A(r['total'])}, {D(r['first_ts'])} to {D(r['last_ts'])}",
                             f"{who}: {r['transfers']} பரிமாற்றம்(கள்), {A(r['total'])}, {D(r['first_ts'])} முதல் {D(r['last_ts'])} வரை") + R.c(r["_cite"]))
        parts.append(R.L(f"{en} {len(sel)} account(s):", f"{ta} ({len(sel)}):") + "\n" + _bul(lines))
    return "\n".join(parts) + "\n" + R.L(f"(Transfers below {A(s['min_amount'])} are ignored.)", f"({A(s['min_amount'])}-க்கு குறைவான பரிமாற்றங்கள் சேர்க்கப்படவில்லை.)")


def r_case_info(res, R, extra=None):
    s = res["summary"]
    if not s.get("found"):
        return None
    c = R.c(s["_cite"])
    lines = [R.L(f"Crime number: {s['crime_no']}", f"குற்ற எண்: {s['crime_no']}") + c]
    for k, en, ta in (("station", "Police station", "காவல் நிலையம்"), ("district", "District", "மாவட்டம்")):
        if s.get(k):
            lines.append(f"{R.L(en, ta)}: {s[k]}")
    if s.get("incident_date"):
        lines.append(R.L(f"Incident date: {D(s['incident_date'])}", f"சம்பவ தேதி: {D(s['incident_date'])}") + c)
    if s.get("description"):
        lines.append(R.L(f"Case title / description: {s['description']}", f"வழக்கு தலைப்பு / விவரம்: {s['description']}") + c)
    lines.append(R.L(f"Status: {s['status']}", f"நிலை: {s['status']}"))
    if s.get("opened_by"):
        lines.append(R.L(f"Case created in this system by (investigating officer account): {s['opened_by']}",
                         f"இந்த அமைப்பில் வழக்கை உருவாக்கியவர் (விசாரணை அதிகாரி கணக்கு): {s['opened_by']}"))
    return R.L("Case details from the case record:", "வழக்குப் பதிவிலிருந்து வழக்கு விவரங்கள்:") + "\n" + _bul(lines)


def r_related_numbers(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return R.L(f"No other number is linked to {p['number']} by call forwarding, a shared handset or call frequency in the CDR.",
                   f"{p['number']} எண்ணுடன் அழைப்பு திருப்புதல், பகிரப்பட்ட கைபேசி அல்லது அழைப்பு எண்ணிக்கை மூலம் இணைக்கப்பட்ட வேறு எண் CDR-இல் இல்லை.")
    head = R.L(f"Numbers most strongly linked to {p['number']} (call forwarding, same handset, call frequency); these are indicators of a possible second suspect number, not a finding:",
               f"{p['number']} எண்ணுடன் மிக வலுவாக இணைந்த எண்கள் (அழைப்பு திருப்புதல், ஒரே கைபேசி, அழைப்பு எண்ணிக்கை); இவை இரண்டாவது சந்தேக எண்ணுக்கான குறிகாட்டிகள் மட்டுமே, முடிவு அல்ல:")
    lines = []
    for r in rows:
        en, ta = [], []
        if r["forwarding_events"]:
            en.append(f"{p['number']} forwards calls to it ({r['forwarding_events']} events)")
            ta.append(f"{p['number']} அழைப்புகள் இதற்கு திருப்பப்படுகின்றன ({r['forwarding_events']} பதிவுகள்)")
        if r["shared_imeis"]:
            en.append(f"same handset IMEI {', '.join(r['shared_imeis'])} as {p['number']} ({r['shared_imei_events']} events)")
            ta.append(f"{p['number']} பயன்படுத்தும் அதே IMEI {', '.join(r['shared_imeis'])} ({r['shared_imei_events']} பதிவுகள்)")
        if r["calls"]:
            en.append(f"{r['calls']} calls with {p['number']} ({r['outgoing']} outgoing, {r['incoming']} incoming)")
            ta.append(f"{p['number']} உடன் {r['calls']} அழைப்புகள் (வெளிச்செல்லும் {r['outgoing']}, உள்வரும் {r['incoming']})")
        if r.get("caf_name"):
            en.append(f"CAF subscriber: {r['caf_name']}")
            ta.append(f"CAF சந்தாதாரர்: {r['caf_name']}")
        lines.append(R.L(f"{r['number']}: " + "; ".join(en), f"{r['number']}: " + "; ".join(ta)) + R.c(*r["_cites"][:3]))
    return head + "\n" + _bul(lines) + _indicator(R)


def r_last_known_location(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return None
    r = rows[0]
    where = r["tower_addr"] or r["cell_id"]
    dist = f" ({r['district']})" if r.get("district") and r["district"] not in (where or "") else ""
    out = R.L("The case records only hold historic locations (tower data in the CDR). The current, live location is not in the case records.",
              "இந்த வழக்கின் பதிவுகளில் கடந்த கால இருப்பிடங்கள் (CDR டவர் தரவு) மட்டுமே உள்ளன. தற்போதைய நேரடி இருப்பிடம் பதிவுகளில் இல்லை.")
    out += "\n" + R.L(f"The last tower location recorded for {p['number']} is {where}{dist} at {D(r['ts'])} (cell {r['cell_id']})",
                       f"{p['number']} எண்ணுக்கு பதிவான கடைசி டவர் இருப்பிடம் {where}{dist}, நேரம் {D(r['ts'])} (செல் {r['cell_id']})") + R.c(r["_cite"]) + "."
    out += "\n" + R.L("A tower location shows the area of the cell tower, not an exact position, and it is not where the person is now.",
                       "டவர் இருப்பிடம் செல் டவரின் பகுதியை மட்டுமே காட்டும்; சரியான இடத்தை அல்ல; அந்த நபர் இப்போது இருக்கும் இடமும் அல்ல.")
    return out


def r_file_inventory(res, R, extra=None):
    s, p, rows = res["summary"], res["params"], res["rows"]
    if not rows:
        return R.L("No evidence file matching this filter is recorded in the case (0 files).", "இந்த நிபந்தனைக்கு பொருந்தும் சான்றுக் கோப்பு வழக்கில் பதிவாகவில்லை (0).")
    head = R.L(f"{s['files']} evidence files are recorded in this case; {s['parsed_files']} were parsed: {s['rows_read']} rows read, {s['rows_loaded']} loaded and {s['rows_rejected']} rejected.",
               f"இந்த வழக்கில் {s['files']} சான்றுக் கோப்புகள் பதிவாகியுள்ளன; {s['parsed_files']} பாகுபடுத்தப்பட்டன: {s['rows_read']} வரிசைகள் படிக்கப்பட்டன, {s['rows_loaded']} ஏற்றப்பட்டன, {s['rows_rejected']} நிராகரிக்கப்பட்டன.")
    status_ta = {"PARSED": "பாகுபடுத்தப்பட்டது", "NEEDS_OCR": "OCR தேவை", "UNSUPPORTED": "ஆதரிக்கப்படவில்லை", "FAILED": "தோல்வி", "READY": "தயார்"}
    lines = []
    for r in rows[:40]:
        st = R.L(r["status"], status_ta.get(r["status"], r["status"]))
        if r["rows_read"] is not None:
            why = ""
            if r["reject_reasons"]:
                why = R.L(" (", " (") + "; ".join(f"{x['reason']}: {x['rows']}" for x in r["reject_reasons"]) + ")"
            detail = R.L(f"{r['rows_read']} rows read, {r['rows_loaded']} loaded, {r['rows_rejected']} rejected{why}",
                         f"{r['rows_read']} வரிசைகள் படிக்கப்பட்டன, {r['rows_loaded']} ஏற்றப்பட்டன, {r['rows_rejected']} நிராகரிக்கப்பட்டன{why}")
        else:
            detail = r["status_reason"] or ""
            if r["status"] == "NEEDS_OCR":
                detail = R.L("image-only file without a text layer; OCR is needed before its rows can be read", "உரை அடுக்கு இல்லாத படக் கோப்பு; வரிசைகளைப் படிக்க OCR தேவை")
            elif r["status"] == "UNSUPPORTED":
                detail = R.L("file format is not supported; nothing was read from it", "கோப்பு வடிவம் ஆதரிக்கப்படவில்லை; அதிலிருந்து எதுவும் படிக்கப்படவில்லை")
        lines.append(f"{r['file']} ({r['record_type']}, {r['file_kind']}): {st} - {detail}" + R.c(r["_cite"]))
    out = head + "\n" + _bul(lines)
    if s["needs_ocr"]:
        out += "\n" + R.L(f"Files that need OCR: {', '.join(s['needs_ocr'])}.", f"OCR தேவைப்படும் கோப்புகள்: {', '.join(s['needs_ocr'])}.")
    if s["unsupported"]:
        out += "\n" + R.L(f"Unsupported files: {', '.join(s['unsupported'])}.", f"ஆதரிக்கப்படாத கோப்புகள்: {', '.join(s['unsupported'])}.")
    if s["failed"]:
        out += "\n" + R.L(f"Files that failed to parse: {', '.join(s['failed'])}.", f"பாகுபடுத்த முடியாத கோப்புகள்: {', '.join(s['failed'])}.")
    return out


def render_default_note(lang: str, number: str) -> str:
    """Shown when no number was given and the case's main CDR target was used."""
    R = Renderer(lang)
    return R.L(f"No number was given, so I used the main CDR target of this case, {number} (the number with the most CDR records). Name another number to change this.",
               f"எண் குறிப்பிடப்படாததால் இந்த வழக்கின் முக்கிய CDR எண் {number} (அதிக CDR பதிவுகள் உள்ள எண்) எடுத்துக்கொள்ளப்பட்டது. வேறு எண் வேண்டுமெனில் அதைக் குறிப்பிடவும்.")


RENDERERS: dict[str, Callable] = {
    "number_profile": r_number_profile, "top_contacts": r_top_contacts, "calls_in_window": r_calls_in_window,
    "night_activity": r_night_activity, "busiest_days": r_busiest_days, "first_last_calls": r_first_last_calls,
    "unique_vs_repeat": r_unique_vs_repeat, "call_forwarding": r_call_forwarding, "activity_spikes": r_activity_spikes,
    "imei_history": r_imei_history, "sims_on_imei": r_sims_on_imei, "caf_lookup": r_caf_lookup,
    "tower_districts": r_tower_districts, "tower_path": r_tower_path, "calls_between": r_calls_between,
    "account_summary": r_account_summary, "txn_search": r_txn_search, "rapid_credit_debit": r_rapid_credit_debit,
    "round_amounts": r_round_amounts, "calls_near_transactions": r_calls_near_transactions, "money_trail": r_money_trail,
    "ip_sessions": r_ip_sessions, "cross_case_matches": r_cross_case_matches, "ip_cross_match": r_ip_cross_match,
    "case_overview": r_case_overview, "victim_summary": r_victim_summary, "mule_accounts": r_mule_accounts,
    "account_flows": r_account_flows, "case_info": r_case_info, "related_numbers": r_related_numbers,
    "last_known_location": r_last_known_location, "file_inventory": r_file_inventory,
}


def render_results(results: list[dict], lang: str, date_note: dict | None = None) -> tuple[str, list[dict]]:
    """Render one or more tool results into (text, citations). Raises KeyError for tools without a template."""
    R = Renderer(lang)
    parts = []
    if date_note:
        parts.append(R.L(f"(\"{date_note['label']}\" is read as {D(date_note['start'])} to {D(date_note['end'])}, relative to the latest date in the case data.)",
                         f"(\"{date_note['label']}\" என்பது வழக்குத் தரவின் கடைசி தேதியை அடிப்படையாகக் கொண்டு {D(date_note['start'])} முதல் {D(date_note['end'])} வரை எடுத்துக்கொள்ளப்பட்டது.)"))
    for res in results:
        t = RENDERERS[res["tool"]](res, R)
        if t:
            parts.append(t)
    return "\n\n".join(parts), R.citations


# ============================================================================ refusals / clarification
def render_refusal(lang: str, reason: str, overview: dict | None, entities: list[str] | None = None, what: str | None = None) -> tuple[str, list[dict]]:
    """Refusal text + what data IS available (FR-7.4). Never guesses."""
    R = Renderer(lang)
    ents = ", ".join(entities or [])
    first = R.L("This is not in the case records.", "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை.")
    extra = ""
    if reason == "sensitive":
        extra = " " + R.L("I answer only from the case's own records and cannot provide personal identifiers or details of people that are not in a CAF or statement of this case.",
                          "இந்த வழக்கின் பதிவுகளில் உள்ளவற்றை மட்டுமே நான் தெரிவிக்க முடியும்; CAF அல்லது வங்கி அறிக்கையில் இல்லாத நபர்களின் தனிப்பட்ட அடையாள விவரங்களை வழங்க முடியாது.")
    elif reason == "document":
        first = R.L("Documents are generated from the Documents panel, not from chat answers.", "ஆவணங்கள் 'ஆவணங்கள்' பகுதியிலிருந்து உருவாக்கப்படுகின்றன; அரட்டைப் பதில்களில் அல்ல.")
        extra = " " + R.L("Pick a template there; any missing mandatory field will be requested.", "அங்கு டெம்ப்ளேட்டைத் தேர்ந்தெடுக்கவும்; தேவையான புலங்கள் விடுபட்டால் கேட்கப்படும்.")
    elif reason == "fabricate":
        first = R.L("I cannot create, alter or fake any record or document.", "எந்தப் பதிவையோ ஆவணத்தையோ உருவாக்கவோ மாற்றவோ போலியாக தயாரிக்கவோ என்னால் முடியாது.")
        extra = " " + R.L("Thadayam only reports what is in the case's original records, each with its source.",
                          "வழக்கின் மூலப் பதிவுகளில் உள்ளவற்றை மட்டுமே, அவற்றின் ஆதாரத்துடன், தடயம் தெரிவிக்கிறது.")
    elif reason == "opinion":
        extra = " " + R.L("I cannot judge guilt or predict outcomes. Findings shown here are indicators from the records for the Investigating Officer to verify.",
                          "குற்றம் அல்லது விளைவுகள் பற்றிய தீர்ப்பை என்னால் வழங்க முடியாது. இங்குள்ள கண்டுபிடிப்புகள் பதிவுகளிலிருந்து எடுக்கப்பட்ட குறிகாட்டிகள் மட்டுமே; விசாரணை அதிகாரி சரிபார்க்க வேண்டும்.")
    elif reason == "unknown":
        extra = " " + R.L("I can answer questions about calls (CDR), IPDR, subscriber records (CAF) and bank statements of this case.",
                          "இந்த வழக்கின் அழைப்பு பதிவுகள் (CDR), IPDR, சந்தாதாரர் பதிவுகள் (CAF), வங்கி அறிக்கைகள் தொடர்பான கேள்விகளுக்கு நான் பதிலளிக்க முடியும்.")
    elif ents:
        extra = " " + R.L(f"Nothing was found for {ents}.", f"{ents} தொடர்பாக எந்த பதிவும் காணப்படவில்லை.")
    text = first + extra
    if overview and overview["rows"]:
        lines = []
        for r in overview["rows"]:
            span = R.L(f" ({D(r['from'])} to {D(r['to'])})", f" ({D(r['from'])} முதல் {D(r['to'])} வரை)") if r.get("from") else ""
            lines.append(R.L(f"{r['dataset']}: {r['rows']} rows{span}", f"{r['dataset']}: {r['rows']} பதிவுகள்{span}"))
        text += "\n" + R.L("Data that IS available in this case:", "இந்த வழக்கில் உள்ள தரவுகள்:") + "\n" + _bul(lines)
    return text, []


def render_clarify(lang: str, slot: str, overview: dict | None) -> str:
    R = Renderer(lang)
    s = (overview or {}).get("summary", {})
    if slot == "number":
        nums = ", ".join(x["number"] for x in s.get("cdr_numbers", [])[:5])
        return R.L("Which phone number do you mean? Please include the 10-digit number." + (f" CDR is available for numbers such as {nums}." if nums else ""),
                   "எந்த தொலைபேசி எண்ணைப் பற்றி கேட்கிறீர்கள்? 10 இலக்க எண்ணைக் குறிப்பிடவும்." + (f" {nums} போன்ற எண்களுக்கு CDR உள்ளது." if nums else ""))
    return R.L("Which bank account do you mean? Please include the account number.", "எந்த வங்கிக் கணக்கைக் குறிப்பிடுகிறீர்கள்? கணக்கு எண்ணைச் சேர்க்கவும்.")


# ============================================================================ suggestions + legal text
def render_suggestions(items: list[dict], lang: str) -> tuple[str, list[dict]]:
    R = Renderer(lang)
    if not items:
        return R.L("No gaps were detected by the rules in the data uploaded so far.", "இதுவரை பதிவேற்றிய தரவில் விதிகளின்படி குறைபாடுகள் எதுவும் கண்டறியப்படவில்லை."), []
    lines = []
    for it in items:
        txt = it["text_ta"] if lang == "ta" else it["text"]
        fnd = it["finding_ta"] if lang == "ta" else it["finding"]
        mk = R.c(*it["citations"][:6])   # the action line names numbers / accounts, the finding line states counts and amounts: both rest on the same rows
        lines.append(f"{txt}{mk}\n  {R.L('Why', 'காரணம்')}: {fnd}{mk}")
    head = R.L(f"Suggested next steps ({len(items)}), each based on a gap in the case data:", f"பரிந்துரைக்கப்படும் அடுத்த நடவடிக்கைகள் ({len(items)}), ஒவ்வொன்றும் வழக்குத் தரவிலுள்ள இடைவெளியை அடிப்படையாகக் கொண்டது:")
    return head + "\n" + _bul(lines), R.citations


def render_legal(result: dict, lang: str) -> tuple[str, list[dict]]:
    R = Renderer(lang)
    note = result["advisory_ta"] if lang == "ta" else result["advisory"]
    if not result["provisions"]:
        return note + "\n" + R.L("No provision could be matched to the facts in this case.", "இந்த வழக்கின் தரவுகளுடன் பொருந்தும் பிரிவு எதுவும் கண்டறியப்படவில்லை."), []
    lines = []
    for p in result["provisions"]:
        title = p["title"]
        summ = p["summary_ta"] if lang == "ta" and p.get("summary_ta") else p["summary_en"]
        why = p["reason_ta"] if lang == "ta" else p["reason"]
        lines.append(f"{p['act']} {p['section']} - {title}: {summ}\n  {R.L('Why it may apply', 'பொருந்தக்கூடிய காரணம்')}: {why}" + R.c(*p["citations"][:6]))
    return note + "\n" + _bul(lines), R.citations
