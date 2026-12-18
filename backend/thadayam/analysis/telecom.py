"""CDR based tools: contacts, windows, forwarding, SIM box, IMEI, towers."""
from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta

from .common import (INDICATOR_NOTE_EN, INDICATOR_NOTE_TA, P_ACCOUNT, P_DATE, P_LIMIT, P_NUMBER, P_TIME,
                     cites_for, collect_cites, district_of, make_result, money, norm_phone, q,
                     setting_int, to_date, to_time, tool, ts_str)

VOICE = "('MO','MT')"
FROM = "FROM cdr c JOIN evidence_files f ON f.id=c.file_id"


def _cite(table: str, r: dict) -> dict:
    return {"table": table, "row_id": r["id"], "file": r["_file"], "sheet": r.get("sheet"),
            "row_no": r.get("row_no"), "page_no": r.get("page_no")}


def scope(conn, case_id: int, number: str) -> dict:
    """Decide whether `number` has its own CDR in the case or only appears as a B-party."""
    own = conn.execute("SELECT count(*) AS n FROM cdr WHERE case_id=%s AND target_no=%s", (case_id, number)).fetchone()["n"]
    if own:
        return {"source": "own_cdr", "where": "c.case_id=%s AND c.target_no=%s", "peer": "c.other_no",
                "params": [case_id, number]}
    bp = conn.execute("SELECT count(*) AS n FROM cdr WHERE case_id=%s AND other_no=%s", (case_id, number)).fetchone()["n"]
    if bp:
        return {"source": "b_party", "where": "c.case_id=%s AND c.other_no=%s", "peer": "c.target_no",
                "params": [case_id, number]}
    return {"source": "none", "where": "c.case_id=%s AND c.target_no=%s", "peer": "c.other_no",
            "params": [case_id, number]}


def _dates(start_date, end_date) -> tuple[str, list]:
    sql, p = "", []
    sd, ed = to_date(start_date), to_date(end_date)
    if sd:
        sql += " AND c.start_ts >= %s"
        p.append(datetime.combine(sd, datetime.min.time()))
    if ed:
        sql += " AND c.start_ts < %s"
        p.append(datetime.combine(ed + timedelta(days=1), datetime.min.time()))
    return sql, p


def _tod(start_time, end_time) -> tuple[str, list, bool]:
    """Time-of-day filter on [start, end); wraps past midnight when start > end."""
    st, et = to_time(start_time), to_time(end_time)
    if st is None or et is None or st == et:
        return "", [], False
    if st < et:
        return " AND c.start_ts::time >= %s AND c.start_ts::time < %s", [st, et], False
    return " AND (c.start_ts::time >= %s OR c.start_ts::time < %s)", [st, et], True


def _call_row(r: dict) -> dict:
    return {"ts": ts_str(r["start_ts"]), "date": r["start_ts"].date().isoformat(),
            "time": r["start_ts"].strftime("%H:%M:%S"), "type": r["call_type"], "peer": r["peer"],
            "duration_s": r["duration_s"], "imei": r["imei"], "cell_id": r["cell_id"],
            "tower": r["tower_addr"], "_cite": _cite("cdr", r)}


# first / last row (by time) of a GROUP BY group: these rows hold the first / last date and time the answer states
FL = "(array_agg(c.id ORDER BY c.start_ts, c.id))[1] AS fid, (array_agg(c.id ORDER BY c.start_ts DESC, c.id DESC))[1] AS lid"


def _fl_cites(conn, res: list[dict]) -> dict[int, dict]:
    return cites_for(conn, "cdr", [x for r in res for x in (r["fid"], r["lid"])])


def _sel(sc: dict) -> str:
    return f"SELECT c.*, {sc['peer']} AS peer, f.rel_path AS _file"


def _src_note(sc: dict) -> dict:
    return {"cdr_source": sc["source"]}


# ----------------------------------------------------------------------------- profile
@tool("number_profile", "Profile of a phone number: CDR period, call/SMS counts, distinct contacts, handsets (IMEI), "
      "total talk time and subscriber name if a CAF exists.", {"number": P_NUMBER}, ["number"])
def number_profile(conn, case_id, number, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    p = {"number": number}
    if sc["source"] == "none":
        caf = q(conn, "SELECT c.*, f.rel_path AS _file FROM caf c JOIN evidence_files f ON f.id=c.file_id WHERE c.case_id=%s AND c.msisdn=%s", (case_id, number))
        rows = [{"kind": "caf", "name": r["name"], "_cite": _cite("caf", r)} for r in caf]
        summ = {"found": bool(rows), "cdr_source": "none", "calls": 0}
        if caf:
            summ["subscriber_name"] = caf[0]["name"]
        return make_result("number_profile", p, summ, rows)
    agg = q(conn, f"""SELECT count(*) FILTER (WHERE call_type IN ('MO','MT')) AS voice,
                   count(*) FILTER (WHERE call_type='MO') AS mo, count(*) FILTER (WHERE call_type='MT') AS mt,
                   count(*) FILTER (WHERE call_type IN ('SMS_MO','SMS_MT')) AS sms,
                   count(*) FILTER (WHERE call_type='FWD') AS fwd,
                   count(DISTINCT {sc['peer']}) FILTER (WHERE call_type IN ('MO','MT')) AS peers,
                   count(DISTINCT c.imei) AS imeis, coalesce(sum(duration_s) FILTER (WHERE call_type IN ('MO','MT')),0) AS dur,
                   min(c.start_ts) AS first_ts, max(c.start_ts) AS last_ts, count(*) AS total,
                   {FL}, max(c.operator) AS operator
            {FROM} WHERE {sc['where']}""", sc["params"])[0]
    summary = {"found": True, "cdr_source": sc["source"], "operator": agg["operator"], "events": agg["total"],
               "voice_calls": agg["voice"], "outgoing": agg["mo"], "incoming": agg["mt"], "sms": agg["sms"],
               "forwarded_events": agg["fwd"], "distinct_contacts": agg["peers"], "distinct_imeis": agg["imeis"],
               "talk_time_s": int(agg["dur"]), "first_event": ts_str(agg["first_ts"]), "last_event": ts_str(agg["last_ts"])}
    cites = _fl_cites(conn, [agg])
    # the first and the last event the answer states are held by two different rows
    rows = [{"kind": "cdr", "label": "first CDR row", "_cite": cites[agg["fid"]]}]
    if agg["lid"] != agg["fid"]:
        rows.append({"kind": "cdr", "label": "last CDR row", "_cite": cites[agg["lid"]]})
    imeis = q(conn, f"SELECT c.imei, count(*) AS n, min(c.id) AS cid {FROM} WHERE {sc['where']} AND c.imei IS NOT NULL GROUP BY c.imei ORDER BY n DESC, c.imei", sc["params"])
    ic = cites_for(conn, "cdr", [r["cid"] for r in imeis])
    summary["imeis"] = [{"imei": r["imei"], "events": r["n"], "_cite": ic[r["cid"]]} for r in imeis]
    caf = q(conn, "SELECT c.*, f.rel_path AS _file FROM caf c JOIN evidence_files f ON f.id=c.file_id WHERE c.case_id=%s AND c.msisdn=%s ORDER BY c.id LIMIT 1", (case_id, number))
    if caf:
        summary["subscriber_name"] = caf[0]["name"]
        rows.append({"kind": "caf", "label": "CAF", "_cite": _cite("caf", caf[0])})
    return make_result("number_profile", p, summary, rows)


# ----------------------------------------------------------------------------- contacts
@tool("top_contacts", "Most frequent voice contacts (MO+MT calls, SMS excluded) of a number, ranked by number of calls.",
      {"number": P_NUMBER, "limit": P_LIMIT, "start_date": P_DATE, "end_date": P_DATE}, ["number"])
def top_contacts(conn, case_id, number, limit=5, start_date=None, end_date=None, **_):
    number = norm_phone(number)
    limit = int(limit or 5)
    sc = scope(conn, case_id, number)
    dsql, dp = _dates(start_date, end_date)
    p = {"number": number, "limit": limit}
    if start_date:
        p["start_date"] = str(to_date(start_date))
    if end_date:
        p["end_date"] = str(to_date(end_date))
    res = q(conn, f"""SELECT {sc['peer']} AS peer, count(*) AS n, count(*) FILTER (WHERE call_type='MO') AS mo,
              count(*) FILTER (WHERE call_type='MT') AS mt, coalesce(sum(duration_s),0) AS dur,
              min(c.start_ts) AS first_ts, max(c.start_ts) AS last_ts, {FL}
            {FROM} WHERE {sc['where']} AND c.call_type IN {VOICE} AND {sc['peer']} IS NOT NULL {dsql}
            GROUP BY {sc['peer']} ORDER BY n DESC, {sc['peer']} ASC LIMIT %s""", sc["params"] + dp + [limit])
    total = q(conn, f"""SELECT count(*) AS n, count(DISTINCT {sc['peer']}) AS d {FROM}
            WHERE {sc['where']} AND c.call_type IN {VOICE} AND {sc['peer']} IS NOT NULL {dsql}""", sc["params"] + dp)[0]
    cs = _fl_cites(conn, res)
    # the answer states the LAST call of each contact: `_cite` is the row that holds it (`_cite_first` the first call)
    rows = [{"rank": i + 1, "number": r["peer"], "calls": r["n"], "outgoing": r["mo"], "incoming": r["mt"],
             "talk_time_s": int(r["dur"]), "first_call": ts_str(r["first_ts"]), "last_call": ts_str(r["last_ts"]),
             "_cite": cs[r["lid"]], "_cites": [cs[r["lid"]], cs[r["fid"]]]} for i, r in enumerate(res)]
    summary = {"found": bool(rows), "cdr_source": sc["source"], "total_voice_calls": total["n"],
               "distinct_contacts": total["d"], "shown": len(rows)}
    return make_result("top_contacts", p, summary, rows)


@tool("calls_in_window", "Voice calls of a number inside a time-of-day window (e.g. 02:00 to 04:00; windows may cross "
      "midnight, e.g. 23:00 to 02:00) and optional date range / contact filter. Window is [start, end).",
      {"number": P_NUMBER, "start_time": P_TIME, "end_time": P_TIME, "start_date": P_DATE, "end_date": P_DATE,
       "contact": P_NUMBER, "direction": {"type": "string", "enum": ["MO", "MT"]}, "limit": P_LIMIT}, ["number"])
def calls_in_window(conn, case_id, number, start_time=None, end_time=None, start_date=None, end_date=None,
                    contact=None, direction=None, limit=100, include_sms=False, _tool="calls_in_window",
                    _indicator=False, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    tsql, tp, crosses = _tod(start_time, end_time)
    dsql, dp = _dates(start_date, end_date)
    extra, ep = "", []
    if contact:
        extra += f" AND {sc['peer']} = %s"
        ep.append(norm_phone(contact))
    if direction:
        extra += " AND c.call_type = %s"
        ep.append(direction)
    types = "('MO','MT','SMS_MO','SMS_MT')" if include_sms else VOICE
    where = f"{sc['where']} AND c.call_type IN {types}{tsql}{dsql}{extra}"
    wp = sc["params"] + tp + dp + ep
    agg = q(conn, f"SELECT count(*) AS n, count(DISTINCT {sc['peer']}) AS d, min(c.start_ts) AS a, max(c.start_ts) AS b, "
                  f"coalesce(sum(duration_s),0) AS dur {FROM} WHERE {where}", wp)[0]
    res = q(conn, f"{_sel(sc)} {FROM} WHERE {where} ORDER BY c.start_ts, c.id LIMIT %s", wp + [int(limit or 100)])
    last = q(conn, f"{_sel(sc)} {FROM} WHERE {where} ORDER BY c.start_ts DESC, c.id DESC LIMIT 1", wp) if agg["n"] else []
    p = {"number": number}
    for k, v in (("start_time", start_time), ("end_time", end_time), ("contact", contact), ("direction", direction)):
        if v:
            p[k] = str(v)[:5] if k.endswith("time") else v
    if start_date:
        p["start_date"] = str(to_date(start_date))
    if end_date:
        p["end_date"] = str(to_date(end_date))
    rows = [_call_row(r) for r in res]
    by_day = q(conn, f"SELECT c.start_ts::date AS d, count(*) AS n {FROM} WHERE {where} GROUP BY 1 ORDER BY n DESC, d LIMIT 5", wp)
    summary = {"found": agg["n"] > 0, "cdr_source": sc["source"], "total_calls": agg["n"], "shown": len(rows),
               "distinct_contacts": agg["d"], "talk_time_s": int(agg["dur"]), "crosses_midnight": crosses,
               "first_call": ts_str(agg["a"]), "last_call": ts_str(agg["b"]),
               "busiest_days": [{"date": r["d"].isoformat(), "calls": r["n"]} for r in by_day]}
    if res:   # rows that hold the first and the last call the answer states
        summary["_cites"] = [_cite("cdr", res[0]), _cite("cdr", last[0])]
    if _indicator:
        summary["indicator"] = True
    return make_result(_tool, p, summary, rows)


@tool("night_activity", "Night-time voice calls of a number (default window 01:00 to 04:00) with a per-day breakdown. "
      "An indicator for the IO to verify.", {"number": P_NUMBER, "start_time": P_TIME, "end_time": P_TIME,
                                              "start_date": P_DATE, "end_date": P_DATE}, ["number"])
def night_activity(conn, case_id, number, start_time="01:00", end_time="04:00", start_date=None, end_date=None, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    tsql, tp, crosses = _tod(start_time, end_time)
    dsql, dp = _dates(start_date, end_date)
    where = f"{sc['where']} AND c.call_type IN {VOICE}{tsql}{dsql}"
    wp = sc["params"] + tp + dp
    tot = q(conn, f"SELECT count(*) AS n, count(DISTINCT {sc['peer']}) AS d, count(DISTINCT c.start_ts::date) AS days {FROM} WHERE {where}", wp)[0]
    all_voice = q(conn, f"SELECT count(*) AS n {FROM} WHERE {sc['where']} AND c.call_type IN {VOICE}{dsql}", sc["params"] + dp)[0]["n"]
    days = q(conn, f"""SELECT c.start_ts::date AS d, count(*) AS n, min(c.start_ts::time) AS t1, max(c.start_ts::time) AS t2,
            (array_agg(c.id ORDER BY c.start_ts::time, c.id))[1] AS fid, (array_agg(c.id ORDER BY c.start_ts::time DESC, c.id DESC))[1] AS lid
            {FROM} WHERE {where} GROUP BY 1 ORDER BY n DESC, d LIMIT 60""", wp)
    cs = _fl_cites(conn, days)
    # earliest / latest time of the night are held by two different rows: both are cited
    rows = [{"date": r["d"].isoformat(), "calls": r["n"], "earliest": r["t1"].strftime("%H:%M:%S"),
             "latest": r["t2"].strftime("%H:%M:%S"), "_cite": cs[r["fid"]], "_cites": [cs[r["fid"]], cs[r["lid"]]]} for r in sorted(days, key=lambda x: x["d"])]
    peers = q(conn, f"""SELECT {sc['peer']} AS peer, count(*) AS n, min(c.id) AS cid {FROM} WHERE {where}
            AND {sc['peer']} IS NOT NULL GROUP BY 1 ORDER BY n DESC, peer LIMIT 3""", wp)
    pc = cites_for(conn, "cdr", [r["cid"] for r in peers])
    summary = {"found": tot["n"] > 0, "indicator": True, "cdr_source": sc["source"], "night_calls": tot["n"],
               "nights_with_calls": tot["days"], "distinct_contacts": tot["d"], "total_voice_calls": all_voice,
               "window_start": str(to_time(start_time))[:5], "window_end": str(to_time(end_time))[:5],
               "top_night_contacts": [{"number": r["peer"], "calls": r["n"], "_cite": pc[r["cid"]]} for r in peers]}
    p = {"number": number, "start_time": summary["window_start"], "end_time": summary["window_end"]}
    if start_date:
        p["start_date"] = str(to_date(start_date))
    if end_date:
        p["end_date"] = str(to_date(end_date))
    return make_result("night_activity", p, summary, rows)


@tool("busiest_days", "Days with the most voice calls for a number, ranked.",
      {"number": P_NUMBER, "limit": P_LIMIT}, ["number"])
def busiest_days(conn, case_id, number, limit=5, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    res = q(conn, f"""SELECT c.start_ts::date AS d, count(*) AS n, count(DISTINCT {sc['peer']}) AS peers, min(c.id) AS cid
            {FROM} WHERE {sc['where']} AND c.call_type IN {VOICE} GROUP BY 1 ORDER BY n DESC, d LIMIT %s""",
            sc["params"] + [int(limit or 5)])
    cs = cites_for(conn, "cdr", [r["cid"] for r in res])
    rows = [{"rank": i + 1, "date": r["d"].isoformat(), "calls": r["n"], "distinct_contacts": r["peers"],
             "_cite": cs[r["cid"]]} for i, r in enumerate(res)]
    return make_result("busiest_days", {"number": number, "limit": int(limit or 5)},
                       {"found": bool(rows), "cdr_source": sc["source"], "shown": len(rows)}, rows)


@tool("first_last_calls", "First and last voice call of each day (or of one given date) for a number.",
      {"number": P_NUMBER, "date": P_DATE, "start_date": P_DATE, "end_date": P_DATE, "limit": P_LIMIT}, ["number"])
def first_last_calls(conn, case_id, number, date=None, start_date=None, end_date=None, limit=31, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    p = {"number": number}
    if date:
        start_date = end_date = date
        p["date"] = str(to_date(date))
    else:
        if start_date:
            p["start_date"] = str(to_date(start_date))
        if end_date:
            p["end_date"] = str(to_date(end_date))
    dsql, dp = _dates(start_date, end_date)
    base = f"{sc['where']} AND c.call_type IN {VOICE}{dsql}"
    wp = sc["params"] + dp
    res = q(conn, f"""WITH d AS (SELECT c.*, {sc['peer']} AS peer, f.rel_path AS _file,
              row_number() OVER (PARTITION BY c.start_ts::date ORDER BY c.start_ts, c.id) AS rf,
              row_number() OVER (PARTITION BY c.start_ts::date ORDER BY c.start_ts DESC, c.id DESC) AS rl
              {FROM} WHERE {base}) SELECT * FROM d WHERE rf=1 OR rl=1 ORDER BY start_ts, id""", wp)
    days: dict[date, dict] = {}
    for r in res:
        d = days.setdefault(r["start_ts"].date(), {})
        if r["rf"] == 1:
            d["first"] = r
        if r["rl"] == 1:
            d["last"] = r
    rows = []
    for dt in sorted(days)[: int(limit or 31)]:
        f, l = days[dt]["first"], days[dt]["last"]
        rows.append({"date": dt.isoformat(), "first_time": f["start_ts"].strftime("%H:%M:%S"), "first_peer": f["peer"],
                     "last_time": l["start_ts"].strftime("%H:%M:%S"), "last_peer": l["peer"],
                     "_cite": _cite("cdr", f), "_cites": [_cite("cdr", f), _cite("cdr", l)]})
    summary = {"found": bool(rows), "cdr_source": sc["source"], "days": len(days), "shown": len(rows)}
    if res:
        first = min(days)
        last = max(days)
        summary["first_call"] = {"ts": ts_str(days[first]["first"]["start_ts"]), "peer": days[first]["first"]["peer"],
                                 "_cite": _cite("cdr", days[first]["first"])}
        summary["last_call"] = {"ts": ts_str(days[last]["last"]["start_ts"]), "peer": days[last]["last"]["peer"],
                                "_cite": _cite("cdr", days[last]["last"])}
    return make_result("first_last_calls", p, summary, rows)


@tool("unique_vs_repeat", "How many distinct contacts a number called once versus repeatedly (voice calls).",
      {"number": P_NUMBER, "limit": P_LIMIT}, ["number"])
def unique_vs_repeat(conn, case_id, number, limit=5, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    res = q(conn, f"""SELECT {sc['peer']} AS peer, count(*) AS n, min(c.id) AS cid {FROM}
            WHERE {sc['where']} AND c.call_type IN {VOICE} AND {sc['peer']} IS NOT NULL GROUP BY 1 ORDER BY n DESC, peer""",
            sc["params"])
    once = sum(1 for r in res if r["n"] == 1)
    rep = [r for r in res if r["n"] >= 2]
    top = rep[: int(limit or 5)]
    cs = cites_for(conn, "cdr", [r["cid"] for r in top])
    rows = [{"number": r["peer"], "calls": r["n"], "_cite": cs[r["cid"]]} for r in top]
    summary = {"found": bool(res), "cdr_source": sc["source"], "distinct_contacts": len(res), "contacted_once": once,
               "repeat_contacts": len(rep), "voice_calls": sum(r["n"] for r in res), "shown": len(rows)}
    return make_result("unique_vs_repeat", {"number": number, "limit": int(limit or 5)}, summary, rows)


@tool("call_forwarding", "Call-forwarding events (forwarded-to number and days) in the CDR; optionally for one number.",
      {"number": P_NUMBER}, [])
def call_forwarding(conn, case_id, number=None, **_):
    where, params = "c.case_id=%s AND (c.call_type='FWD' OR c.fwd_to IS NOT NULL)", [case_id]
    p = {}
    if number:
        number = norm_phone(number)
        where += " AND c.target_no=%s"
        params.append(number)
        p["number"] = number
    res = q(conn, f"""SELECT c.target_no, c.fwd_to, c.start_ts::date AS d, count(*) AS n, min(c.start_ts::time) AS t1,
            max(c.start_ts::time) AS t2,
            (array_agg(c.id ORDER BY c.start_ts, c.id))[1] AS fid, (array_agg(c.id ORDER BY c.start_ts DESC, c.id DESC))[1] AS lid
            {FROM} WHERE {where}
            GROUP BY 1,2,3 ORDER BY d, c.target_no LIMIT 100""", params)
    cs = _fl_cites(conn, res)
    rows = [{"date": r["d"].isoformat(), "number": r["target_no"], "forwarded_to": r["fwd_to"], "events": r["n"],
             "first_time": r["t1"].strftime("%H:%M:%S"), "last_time": r["t2"].strftime("%H:%M:%S"),
             "_cite": cs[r["fid"]], "_cites": [cs[r["fid"]], cs[r["lid"]]]} for r in res]
    summary = {"found": bool(rows), "indicator": True, "days": len({r["date"] for r in rows}),
               "dates": sorted({r["date"] for r in rows}), "events": sum(r["events"] for r in rows),
               "forwarded_to": sorted({r["forwarded_to"] for r in rows if r["forwarded_to"]}),
               "numbers": sorted({r["number"] for r in rows})}
    return make_result("call_forwarding", p, summary, rows)


@tool("activity_spikes", "Days on which a number's voice-call count is unusually high versus its own daily average "
      "(mean + N standard deviations). An indicator.", {"number": P_NUMBER, "sigma": {"type": "number"}}, ["number"])
def activity_spikes(conn, case_id, number, sigma=2.0, **_):
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    sigma = float(sigma or 2.0)
    res = q(conn, f"""SELECT c.start_ts::date AS d, count(*) AS n, min(c.id) AS cid {FROM}
            WHERE {sc['where']} AND c.call_type IN {VOICE} GROUP BY 1 ORDER BY 1""", sc["params"])
    if not res:
        return make_result("activity_spikes", {"number": number}, {"found": False, "indicator": True}, [])
    first, last = res[0]["d"], res[-1]["d"]
    span = (last - first).days + 1
    counts = {r["d"]: r["n"] for r in res}
    series = [counts.get(first + timedelta(days=i), 0) for i in range(span)]
    mean = statistics.fmean(series)
    sd = statistics.pstdev(series) if span > 1 else 0.0
    thr = mean + sigma * sd
    flagged = [r for r in res if r["n"] > thr and r["n"] >= 2 * mean]
    flagged.sort(key=lambda r: (-r["n"], r["d"]))
    cs = cites_for(conn, "cdr", [r["cid"] for r in flagged])
    rows = [{"date": r["d"].isoformat(), "calls": r["n"], "daily_average": f"{mean:.1f}", "_cite": cs[r["cid"]]}
            for r in flagged[:10]]
    summary = {"found": bool(rows), "indicator": True, "cdr_source": sc["source"], "days_observed": span,
               "daily_average": f"{mean:.1f}", "threshold": f"{thr:.1f}", "spike_days": len(flagged),
               "sigma": f"{sigma:g}"}
    return make_result("activity_spikes", {"number": number}, summary, rows)


# ----------------------------------------------------------------------------- handsets / SIM box
@tool("imei_history", "Handsets (IMEI) used by a number with first/last seen, or, given an IMEI, the numbers (SIMs) seen on it.",
      {"number": P_NUMBER, "imei": {"type": "string", "description": "15-digit IMEI"}}, [])
def imei_history(conn, case_id, number=None, imei=None, **_):
    if imei:
        imei = str(imei).strip()
        res = q(conn, f"""SELECT c.target_no AS k, count(*) AS n, min(c.start_ts) AS a, max(c.start_ts) AS b, {FL},
                count(DISTINCT c.imsi) AS imsis {FROM} WHERE c.case_id=%s AND c.imei=%s GROUP BY 1 ORDER BY n DESC, k""",
                (case_id, imei))
        cs = _fl_cites(conn, res)
        rows = [{"number": r["k"], "events": r["n"], "first_seen": ts_str(r["a"]), "last_seen": ts_str(r["b"]),
                 "_cite": cs[r["fid"]], "_cites": [cs[r["fid"]], cs[r["lid"]]]} for r in res]
        return make_result("imei_history", {"imei": imei}, {"found": bool(rows), "mode": "imei", "distinct_numbers": len(rows),
                                                            "events": sum(r["events"] for r in rows)}, rows)
    number = norm_phone(number)
    sc = scope(conn, case_id, number)
    res = q(conn, f"""SELECT c.imei AS k, count(*) AS n, min(c.start_ts) AS a, max(c.start_ts) AS b, {FL},
            count(DISTINCT c.target_no) AS nums {FROM} WHERE {sc['where']} AND c.imei IS NOT NULL
            GROUP BY 1 ORDER BY a, k""", sc["params"])
    cs = _fl_cites(conn, res)
    rows = [{"imei": r["k"], "events": r["n"], "first_seen": ts_str(r["a"]), "last_seen": ts_str(r["b"]),
             "_cite": cs[r["fid"]], "_cites": [cs[r["fid"]], cs[r["lid"]]]} for r in res]
    return make_result("imei_history", {"number": number},
                       {"found": bool(rows), "mode": "number", "cdr_source": sc["source"], "distinct_imeis": len(rows)}, rows)


@tool("sims_on_imei", "How many different SIMs (numbers) used one IMEI; with no IMEI lists handsets used with many SIMs "
      "(SIM-box indicator).", {"imei": {"type": "string", "description": "15-digit IMEI"},
                              "min_sims": {"type": "integer"}}, [])
def sims_on_imei(conn, case_id, imei=None, min_sims=None, **_):
    min_sims = int(min_sims or setting_int(conn, "simbox_min_sims", 5))
    if imei:
        imei = str(imei).strip()
        res = q(conn, f"""SELECT c.target_no AS num, max(c.imsi) AS imsi, count(*) AS n, min(c.start_ts) AS a, max(c.start_ts) AS b,
                min(c.id) AS cid {FROM} WHERE c.case_id=%s AND c.imei=%s GROUP BY 1 ORDER BY n DESC, num""", (case_id, imei))
        cs = cites_for(conn, "cdr", [r["cid"] for r in res])
        rows = [{"number": r["num"], "imsi": r["imsi"], "events": r["n"], "first_seen": ts_str(r["a"]),
                 "last_seen": ts_str(r["b"]), "_cite": cs[r["cid"]]} for r in res]
        summary = {"found": bool(rows), "indicator": True, "mode": "imei", "sim_count": len(rows),
                   "events": sum(r["events"] for r in rows), "simbox_threshold": min_sims,
                   "simbox_indicator": len(rows) >= min_sims}
        return make_result("sims_on_imei", {"imei": imei}, summary, rows)
    res = q(conn, f"""SELECT c.imei, count(DISTINCT c.target_no) AS sims, count(*) AS n, min(c.id) AS cid {FROM}
            WHERE c.case_id=%s AND c.imei IS NOT NULL GROUP BY 1 HAVING count(DISTINCT c.target_no) >= %s
            ORDER BY sims DESC, c.imei""", (case_id, min_sims))
    cs = cites_for(conn, "cdr", [r["cid"] for r in res])
    rows = [{"imei": r["imei"], "sim_count": r["sims"], "events": r["n"], "_cite": cs[r["cid"]]} for r in res]
    return make_result("sims_on_imei", {"min_sims": min_sims}, {"found": bool(rows), "indicator": True, "mode": "scan",
                                                                 "simbox_threshold": min_sims, "imeis_flagged": len(rows)}, rows)


# ----------------------------------------------------------------------------- towers
def tower_path(conn, case_id: int, number: str, start_date=None, end_date=None) -> list[dict]:
    """Chronological tower stops of a number (consecutive events on one cell are merged)."""
    number = norm_phone(number)
    dsql, dp = _dates(start_date, end_date)
    res = q(conn, f"""SELECT c.*, f.rel_path AS _file {FROM} WHERE c.case_id=%s AND c.target_no=%s
            AND (c.cell_id IS NOT NULL OR c.tower_addr IS NOT NULL){dsql} ORDER BY c.start_ts, c.id""", [case_id, number] + dp)
    path: list[dict] = []
    for r in res:
        key = (r["cell_id"], r["tower_addr"])
        if path and path[-1]["_key"] == key:
            path[-1]["to_ts"] = ts_str(r["start_ts"])
            path[-1]["events"] += 1
            continue
        path.append({"_key": key, "from_ts": ts_str(r["start_ts"]), "to_ts": ts_str(r["start_ts"]), "cell_id": r["cell_id"],
                     "tower_addr": r["tower_addr"], "lat": r["lat"], "lon": r["lon"],
                     "district": district_of(r["tower_addr"]), "events": 1, "_cite": _cite("cdr", r)})
    for s in path:
        s.pop("_key")
    return path


@tool("tower_path", "Chronological tower/location path of a number from its CDR.",
      {"number": P_NUMBER, "start_date": P_DATE, "end_date": P_DATE, "limit": P_LIMIT}, ["number"])
def tower_path_tool(conn, case_id, number, start_date=None, end_date=None, limit=40, **_):
    number = norm_phone(number)
    path = tower_path(conn, case_id, number, start_date, end_date)
    districts = sorted({s["district"] for s in path if s["district"]})
    rows = path[: int(limit or 40)]
    for r in rows:
        r.pop("lat", None)
        r.pop("lon", None)
    summary = {"found": bool(path), "stops": len(path), "shown": len(rows), "districts": districts}
    p = {"number": number}
    return make_result("tower_path", p, summary, rows)


@tool("tower_districts", "Districts where a number's towers were seen (share of events) and, if a CAF exists, whether "
      "the registered address district matches.", {"number": P_NUMBER}, ["number"])
def tower_districts(conn, case_id, number, **_):
    number = norm_phone(number)
    res = q(conn, f"""SELECT c.tower_addr, count(*) AS n, min(c.start_ts) AS a, (array_agg(c.id ORDER BY c.start_ts, c.id))[1] AS cid {FROM}
            WHERE c.case_id=%s AND c.target_no=%s AND c.tower_addr IS NOT NULL GROUP BY 1""", (case_id, number))
    agg: dict[str, dict] = {}
    for r in res:
        d = district_of(r["tower_addr"]) or "Unknown"
        a = agg.setdefault(d, {"events": 0, "cid": r["cid"], "first": r["a"]})
        a["events"] += r["n"]
        if (r["a"], r["cid"]) < (a["first"], a["cid"]):
            a["first"], a["cid"] = r["a"], r["cid"]
    cs = cites_for(conn, "cdr", [a["cid"] for a in agg.values()])
    order = sorted(agg.items(), key=lambda kv: (-kv[1]["events"], kv[0]))
    total = sum(a["events"] for a in agg.values())
    # `first_seen` is the first tower event in that district; `_cite` is the CDR row that holds it
    rows = [{"district": d, "events": a["events"], "share_percent": f"{100 * a['events'] / total:.1f}",
             "first_seen": ts_str(a["first"]), "_cite": cs[a["cid"]]} for d, a in order]
    summary = {"found": bool(rows), "events_with_tower": total,
               "dominant_district": order[0][0] if order and order[0][0] != "Unknown" else None}
    caf = q(conn, "SELECT c.*, f.rel_path AS _file FROM caf c JOIN evidence_files f ON f.id=c.file_id WHERE c.case_id=%s AND c.msisdn=%s ORDER BY c.id LIMIT 1", (case_id, number))
    if caf:
        cd = district_of(caf[0]["address"])
        summary["caf_address"] = caf[0]["address"]
        summary["caf_district"] = cd
        summary["caf_matches_towers"] = bool(cd and cd == summary["dominant_district"])
        summary["indicator"] = True
        summary["_cite"] = _cite("caf", caf[0])
    return make_result("tower_districts", {"number": number}, summary, rows)


@tool("calls_between", "All voice calls between two numbers (either direction) with counts and first/last call.",
      {"number": P_NUMBER, "contact": P_NUMBER, "limit": P_LIMIT}, ["number", "contact"])
def calls_between(conn, case_id, number, contact, limit=20, **_):
    a, b = norm_phone(number), norm_phone(contact)
    res = q(conn, f"""SELECT c.*, c.other_no AS peer, f.rel_path AS _file {FROM}
            WHERE c.case_id=%s AND c.call_type IN {VOICE} AND ((c.target_no=%s AND c.other_no=%s) OR (c.target_no=%s AND c.other_no=%s))
            ORDER BY c.start_ts, c.id""", (case_id, a, b, b, a))
    # A call present in both parties' CDR is the same call; count only rows from `number`'s own CDR when available.
    own = [r for r in res if r["target_no"] == a] or res
    rows = [_call_row(r) | {"cdr_of": r["target_no"]} for r in own[: int(limit or 20)]]
    summary = {"found": bool(own), "calls": len(own), "outgoing": sum(1 for r in own if r["call_type"] == "MO"),
               "incoming": sum(1 for r in own if r["call_type"] == "MT"), "shown": len(rows),
               "talk_time_s": int(sum(r["duration_s"] or 0 for r in own)),
               "first_call": ts_str(own[0]["start_ts"]) if own else None,
               "last_call": ts_str(own[-1]["start_ts"]) if own else None}
    summary["entity_known"] = bool(own) or conn.execute(
        "SELECT 1 FROM cdr WHERE case_id=%s AND (target_no IN (%s,%s) OR other_no IN (%s,%s)) LIMIT 1", (case_id, a, b, a, b)).fetchone() is not None
    return make_result("calls_between", {"number": a, "contact": b}, summary, rows)


# ----------------------------------------------------------------------------- location now / related numbers
@tool("last_known_location", "Last tower location of a number in its CDR, with the time of that event. The records only hold "
      "historic locations: the current (live) location is not in the case records.", {"number": P_NUMBER}, ["number"])
def last_known_location(conn, case_id, number, **_):
    number = norm_phone(number)
    res = q(conn, f"""SELECT c.*, f.rel_path AS _file {FROM} WHERE c.case_id=%s AND c.target_no=%s
            AND (c.cell_id IS NOT NULL OR c.tower_addr IS NOT NULL) ORDER BY c.start_ts DESC, c.id DESC LIMIT 1""", (case_id, number))
    last_any = q(conn, "SELECT max(start_ts) AS t, count(*) AS n FROM cdr WHERE case_id=%s AND target_no=%s", (case_id, number))[0]
    if not res:
        return make_result("last_known_location", {"number": number}, {"found": False, "entity_known": bool(last_any["n"])}, [])
    r = res[0]
    row = {"ts": ts_str(r["start_ts"]), "cell_id": r["cell_id"], "tower_addr": r["tower_addr"], "district": district_of(r["tower_addr"]),
           "call_type": r["call_type"], "_cite": _cite("cdr", r)}
    summary = {"found": True, "last_ts": row["ts"], "cell_id": r["cell_id"], "tower_addr": r["tower_addr"], "district": row["district"],
               "last_record_ts": ts_str(last_any["t"]), "records_for_number": last_any["n"], "live_location_available": False}
    return make_result("last_known_location", {"number": number}, summary, [row])


@tool("related_numbers", "Numbers most strongly linked to a (suspect) number: call-forwarding destination, numbers seen on the same "
      "handset (IMEI) and its most frequent contacts, ranked by how many of these signals each shows. An indicator.",
      {"number": P_NUMBER, "limit": P_LIMIT}, ["number"])
def related_numbers(conn, case_id, number, limit=5, **_):
    number = norm_phone(number)
    mobile = r"^[6-9][0-9]{9}$"
    cand: dict[str, dict] = {}

    def get(n: str) -> dict:
        return cand.setdefault(n, {"number": n, "signals": [], "forwarding_events": 0, "shared_imeis": [], "shared_imei_events": 0,
                                   "calls": 0, "outgoing": 0, "incoming": 0, "cids": []})

    fwd = q(conn, f"""SELECT c.fwd_to AS n, count(*) AS k, min(c.id) AS cid {FROM} WHERE c.case_id=%s AND c.target_no=%s AND c.fwd_to ~ %s
            AND c.fwd_to<>%s GROUP BY 1""", (case_id, number, mobile, number))
    for r in fwd:
        g = get(r["n"])
        g["signals"].append("forwarding")
        g["forwarding_events"] = r["k"]
        g["cids"].append(r["cid"])
    imeis = [r["imei"] for r in q(conn, "SELECT DISTINCT imei FROM cdr WHERE case_id=%s AND target_no=%s AND imei IS NOT NULL ORDER BY 1", (case_id, number))]
    if imeis:
        for r in q(conn, """SELECT target_no AS n, array_agg(DISTINCT imei ORDER BY imei) AS imeis, count(*) AS k, min(id) AS cid FROM cdr
                WHERE case_id=%s AND imei = ANY(%s) AND target_no<>%s AND target_no ~ %s GROUP BY 1""", (case_id, imeis, number, mobile)):
            g = get(r["n"])
            g["signals"].append("same_imei")
            g["shared_imeis"] = list(r["imeis"])
            g["shared_imei_events"] = r["k"]
            g["cids"].append(r["cid"])
    for r in q(conn, f"""SELECT c.other_no AS n, count(*) AS k, sum((c.call_type='MO')::int) AS mo, sum((c.call_type='MT')::int) AS mt, min(c.id) AS cid
            {FROM} WHERE c.case_id=%s AND c.target_no=%s AND c.call_type IN {VOICE} AND c.other_no ~ %s AND c.other_no<>%s
            GROUP BY 1 ORDER BY k DESC, n LIMIT 10""", (case_id, number, mobile, number)):
        g = get(r["n"])
        g["signals"].append("frequent_contact")
        g["calls"], g["outgoing"], g["incoming"] = r["k"], int(r["mo"]), int(r["mt"])
        g["cids"].append(r["cid"])
    # calls between the pair for forwarding / IMEI candidates that did not make the top-10 contacts
    for n, g in cand.items():
        if "frequent_contact" not in g["signals"]:
            r = q(conn, f"""SELECT count(*) AS k, sum((c.call_type='MO')::int) AS mo, sum((c.call_type='MT')::int) AS mt {FROM}
                    WHERE c.case_id=%s AND c.target_no=%s AND c.other_no=%s AND c.call_type IN {VOICE}""", (case_id, number, n))[0]
            g["calls"], g["outgoing"], g["incoming"] = r["k"], int(r["mo"] or 0), int(r["mt"] or 0)
    ranked = sorted(cand.values(), key=lambda g: (-len(g["signals"]), -(g["forwarding_events"] > 0), -g["shared_imei_events"], -g["calls"], g["number"]))
    ranked = ranked[: int(limit or 5)]
    cs = cites_for(conn, "cdr", [c for g in ranked for c in g["cids"]])
    own = {r["target_no"] for r in q(conn, "SELECT DISTINCT target_no FROM cdr WHERE case_id=%s", (case_id,))}
    names = {r["msisdn"]: r["name"] for r in q(conn, "SELECT msisdn, name FROM caf WHERE case_id=%s", (case_id,))}
    rows = []
    for g in ranked:
        cites = [cs[c] for c in g["cids"] if c in cs]
        row = {k: v for k, v in g.items() if k != "cids"}
        row.update({"signal_count": len(g["signals"]), "has_cdr": g["number"] in own, "caf_name": names.get(g["number"]),
                    "_cite": cites[0], "_cites": cites})
        rows.append(row)
    summary = {"found": bool(rows), "indicator": True, "base_number": number, "candidates": len(cand), "shown": len(rows)}
    sc = scope(conn, case_id, number)
    summary["cdr_source"] = sc["source"]
    return make_result("related_numbers", {"number": number, "limit": int(limit or 5)}, summary, rows)
