"""Bank-statement tools: account summaries, transaction search, rapid pass-through, round amounts,
call/transaction proximity and the forward money trail."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from .common import (P_ACCOUNT, agg_cite, P_DATE, P_LIMIT, P_NUMBER, cites_for, human_duration, make_result, money, norm_phone, q,
                     setting_int, to_date, tool, ts_str)

from .common import AGG_MAX_ROWS  # noqa: E402

BFROM = "FROM bank_txn t JOIN evidence_files f ON f.id=t.file_id"
MODES_CASH = ("ATM", "CASH")


def _cite(r: dict) -> dict:
    return {"table": "bank_txn", "row_id": r["id"], "file": r["_file"], "sheet": r.get("sheet"),
            "row_no": r.get("row_no"), "page_no": r.get("page_no")}


def _mins(seconds: float) -> int | float:
    m = seconds / 60
    return int(round(m)) if abs(m - round(m)) < 1e-9 else round(m, 1)


def _txn_row(r: dict) -> dict:
    cr = r["credit"] > 0
    return {"ts": ts_str(r["txn_ts"]), "account": r["account_no"], "bank": r["bank"],
            "direction": "credit" if cr else "debit", "amount": money(r["credit"] if cr else r["debit"]),
            "counterparty": r["counterparty"], "mode": r["mode"], "ref": r["utr_or_ref"], "_cite": _cite(r)}


def _agg_of(conn, where: str, params: list) -> dict | None:
    """Aggregate citation of every bank row matching `where` (the rows a stated total adds up); its primary row is the first by time."""
    rs = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE {where} ORDER BY t.txn_ts, t.id LIMIT %s", params + [AGG_MAX_ROWS + 1])
    if not rs:
        return None
    return agg_cite(_cite(rs[0]), [r["id"] for r in rs]) if len(rs) <= AGG_MAX_ROWS else _cite(rs[0])


def _agg_edges(es: list[dict]) -> dict | None:
    """Aggregate citation of trail edges (money_trail output rows): the transfers a stated total adds up, first by time as primary."""
    if not es:
        return None
    es = sorted(es, key=lambda e: (e["ts"], e["_cite"]["row_id"]))
    return agg_cite(es[0]["_cite"], [e["_cite"]["row_id"] for e in es])


def _dt(v: Any, end_of_day: bool = False) -> datetime | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime.combine(v + (timedelta(days=1) if end_of_day else timedelta(0)), datetime.min.time())
    s = str(v).strip()
    if len(s) > 10:
        return datetime.fromisoformat(s.replace("T", " "))
    d = to_date(s)
    return datetime.combine(d + (timedelta(days=1) if end_of_day else timedelta(0)), datetime.min.time())


# ----------------------------------------------------------------------------- summaries
@tool("account_summary", "Summary of a bank account: bank, holder, credits/debits totals, period and its main counterparties. "
      "Works also for accounts without a statement in the case (seen only as counterparty).",
      {"account": P_ACCOUNT, "limit": P_LIMIT}, ["account"])
def account_summary(conn, case_id, account, limit=10, **_):
    account = str(account).strip()
    agg = q(conn, """SELECT count(*) AS n, coalesce(sum(credit),0) AS cr, coalesce(sum(debit),0) AS db,
            min(txn_ts) AS a, max(txn_ts) AS b, max(bank) AS bank, max(holder_name) AS holder
            FROM bank_txn WHERE case_id=%s AND account_no=%s""", (case_id, account))[0]
    p = {"account": account}
    if agg["n"]:
        last = q(conn, "SELECT balance FROM bank_txn WHERE case_id=%s AND account_no=%s AND balance IS NOT NULL ORDER BY txn_ts DESC, id DESC LIMIT 1", (case_id, account))
        res = q(conn, """SELECT counterparty, count(*) AS n, coalesce(sum(credit),0) AS cr, coalesce(sum(debit),0) AS db,
                min(id) AS tid, min(txn_ts) AS a, max(txn_ts) AS b FROM bank_txn WHERE case_id=%s AND account_no=%s AND counterparty IS NOT NULL
                GROUP BY 1 ORDER BY (coalesce(sum(credit),0)+coalesce(sum(debit),0)) DESC, counterparty LIMIT %s""",
                (case_id, account, int(limit or 10)))
        # received / sent per counterparty are sums: each line cites the rows added up (`_agg_of`)
        rows = [{"counterparty": r["counterparty"], "txns": r["n"], "received": money(r["cr"]), "sent": money(r["db"]),
                 "first_ts": ts_str(r["a"]), "last_ts": ts_str(r["b"]),
                 "_cite": _agg_of(conn, "t.case_id=%s AND t.account_no=%s AND t.counterparty=%s", [case_id, account, r["counterparty"]])} for r in res]
        summary = {"found": True, "has_statement": True, "bank": agg["bank"], "holder": agg["holder"],
                   "txn_count": agg["n"], "total_credit": money(agg["cr"]), "total_debit": money(agg["db"]),
                   "first_ts": ts_str(agg["a"]), "last_ts": ts_str(agg["b"]), "shown": len(rows)}
        if last:
            summary["closing_balance"] = money(last[0]["balance"])
        # total credits / debits, period and closing balance: one aggregate citation over every row of the account
        summary["_cite"] = _agg_of(conn, "t.case_id=%s AND t.account_no=%s", [case_id, account])
        return make_result("account_summary", p, summary, rows)
    res = q(conn, """SELECT account_no, max(bank) AS bank, count(*) AS n, coalesce(sum(debit),0) AS paid_in, coalesce(sum(credit),0) AS paid_out,
            min(id) AS tid, min(txn_ts) AS a, max(txn_ts) AS b FROM bank_txn WHERE case_id=%s AND counterparty=%s
            GROUP BY 1 ORDER BY paid_in DESC, account_no LIMIT %s""", (case_id, account, int(limit or 10)))
    rows = [{"counterparty": r["account_no"], "txns": r["n"], "received": money(r["paid_in"]), "sent": money(r["paid_out"]),
             "first_ts": ts_str(r["a"]), "last_ts": ts_str(r["b"]),
             "_cite": _agg_of(conn, "t.case_id=%s AND t.account_no=%s AND t.counterparty=%s", [case_id, r["account_no"], account])} for r in res]
    summary = {"found": bool(rows), "has_statement": False, "txn_count": sum(r["txns"] for r in rows),
               "total_received": money(sum(Decimal(r["received"]) for r in rows)),
               "total_sent": money(sum(Decimal(r["sent"]) for r in rows)), "shown": len(rows)}
    if rows:
        summary["_cite"] = _agg_of(conn, "t.case_id=%s AND t.counterparty=%s", [case_id, account])
    return make_result("account_summary", p, summary, rows)


@tool("txn_search", "Search bank transactions in the case by account, counterparty, direction (credit/debit), amount range, "
      "dates and mode; returns totals. `extremum` (max/min) returns the single largest / smallest matching transaction with its date "
      "and reference; `transfers_only` keeps only transfers to a named counterparty (no cash, no card) of at least the trail "
      "minimum amount; `victim_account` searches the victim's account (the root of the money trail).",
      {"account": P_ACCOUNT, "counterparty": {"type": "string"}, "direction": {"type": "string", "enum": ["credit", "debit"]},
       "min_amount": {"type": "number"}, "max_amount": {"type": "number"}, "start_date": P_DATE, "end_date": P_DATE,
       "mode": {"type": "string"}, "extremum": {"type": "string", "enum": ["max", "min"]}, "transfers_only": {"type": "boolean"},
       "victim_account": {"type": "boolean"}, "ref": {"type": "string", "description": "transaction reference / UTR"},
       "limit": P_LIMIT}, [])
def txn_search(conn, case_id, account=None, counterparty=None, direction=None, min_amount=None, max_amount=None,
               start_date=None, end_date=None, mode=None, extremum=None, transfers_only=False, victim_account=False,
               ref=None, limit=50, **_):
    where, params, p = ["t.case_id=%s"], [case_id], {}
    if victim_account and not account:
        roots = money_trail(conn, case_id)["roots"]
        if roots:
            account = roots[0]
    if account:
        where.append("t.account_no=%s"); params.append(str(account).strip()); p["account"] = str(account).strip()
    if counterparty:
        where.append("t.counterparty=%s"); params.append(str(counterparty).strip()); p["counterparty"] = str(counterparty).strip()
    extremum = extremum if extremum in ("max", "min") else None
    if extremum:
        transfers_only = True
        direction = direction or "debit"
    col = "(t.credit+t.debit)"
    if direction == "credit":
        where.append("t.credit>0"); col = "t.credit"; p["direction"] = "credit"
    elif direction == "debit":
        where.append("t.debit>0"); col = "t.debit"; p["direction"] = "debit"
    if transfers_only:
        floor = Decimal(setting_int(conn, "trail_min_amount", 10000))
        where.append("coalesce(t.counterparty,'') <> ''")
        where.append("upper(coalesce(t.mode,'')) NOT IN ('ATM','CASH','CARD')")
        p["transfers_only"] = True
        if min_amount in (None, ""):
            min_amount = floor
    if min_amount not in (None, ""):
        where.append(f"{col} >= %s"); params.append(Decimal(str(min_amount))); p["min_amount"] = money(min_amount)
    if max_amount not in (None, ""):
        where.append(f"{col} <= %s"); params.append(Decimal(str(max_amount))); p["max_amount"] = money(max_amount)
    if start_date:
        where.append("t.txn_ts >= %s"); params.append(_dt(start_date)); p["start_date"] = str(to_date(start_date))
    if end_date:
        where.append("t.txn_ts < %s"); params.append(_dt(end_date, True)); p["end_date"] = str(to_date(end_date))
    if mode:
        where.append("upper(t.mode)=%s"); params.append(str(mode).upper()); p["mode"] = str(mode).upper()
    if ref:
        where.append("upper(t.utr_or_ref)=%s"); params.append(str(ref).strip().upper()); p["ref"] = str(ref).strip().upper()
    w = " AND ".join(where)
    agg = q(conn, f"SELECT count(*) AS n, coalesce(sum(t.credit),0) AS cr, coalesce(sum(t.debit),0) AS db, min(t.txn_ts) AS a, max(t.txn_ts) AS b {BFROM} WHERE {w}", params)[0]
    if extremum:
        p["extremum"] = extremum
        pick = q(conn, f"SELECT {'max' if extremum == 'max' else 'min'}({col}) AS v {BFROM} WHERE {w}", params)[0]["v"]
        ew, ep = w + f" AND {col} = %s", params + [pick]
        res = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE {ew} ORDER BY t.txn_ts, t.id LIMIT %s", ep + [5])
    else:
        res = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE {w} ORDER BY t.txn_ts, t.id LIMIT %s", params + [int(limit or 50)])
    rows = [_txn_row(r) for r in res]
    summary = {"found": agg["n"] > 0, "total_txns": agg["n"], "total_credit": money(agg["cr"]), "total_debit": money(agg["db"]),
               "first_ts": ts_str(agg["a"]), "last_ts": ts_str(agg["b"]), "shown": len(rows)}
    if agg["n"] and not extremum:
        # the rows that hold the stated first / last time, and one citation of the total listing every row that was added up
        ends = [q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE {w} ORDER BY t.txn_ts {o}, t.id {o} LIMIT 1", params)[0] for o in ("", "DESC")]
        c_first, c_last = _cite(ends[0]), _cite(ends[1])
        ids = [r["id"] for r in q(conn, f"SELECT t.id {BFROM} WHERE {w} ORDER BY t.txn_ts, t.id LIMIT %s", params + [AGG_MAX_ROWS + 1])]
        c_total = agg_cite(c_first, ids) if len(ids) <= AGG_MAX_ROWS else c_first
        # one aggregate citation (its row_ids include the first and the last row) backs total, first and last time; beyond the cap
        # the total is not citable and the first / last rows are cited on their own
        summary["_cites"] = [c_total] if c_total.get("row_ids") else [c_first, c_last]
    if extremum and rows:
        summary["extreme_amount"] = rows[0]["amount"]
    if transfers_only:
        summary["transfer_floor"] = p.get("min_amount")
    if account and not agg["n"]:
        summary["entity_known"] = _acct_known(conn, case_id, p["account"])
    return make_result("txn_search", p, summary, rows)


# ----------------------------------------------------------------------------- rapid credit -> debit
def _acct_known(conn, case_id: int, acct: str) -> bool:
    return conn.execute("SELECT 1 FROM bank_txn WHERE case_id=%s AND (account_no=%s OR counterparty=%s) LIMIT 1", (case_id, acct, acct)).fetchone() is not None


def _accounts_with_statements(conn, case_id) -> list[str]:
    return [r["account_no"] for r in q(conn, "SELECT DISTINCT account_no FROM bank_txn WHERE case_id=%s ORDER BY 1", (case_id,))]


@tool("rapid_credit_debit", "Credits that were debited onward within N minutes (pass-through / layering indicator). "
      "Default window is the setting rapid_out_minutes (60).", {"account": P_ACCOUNT, "minutes": {"type": "integer"},
                                                               "min_amount": {"type": "number"}, "limit": P_LIMIT}, [])
def rapid_credit_debit(conn, case_id, account=None, minutes=None, min_amount=None, limit=100, **_):
    window = int(minutes or setting_int(conn, "rapid_out_minutes", 60))
    accts = [str(account).strip()] if account else _accounts_with_statements(conn, case_id)
    pairs: list[dict] = []
    for acct in accts:
        txns = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE t.case_id=%s AND t.account_no=%s ORDER BY t.txn_ts, t.id", (case_id, acct))
        credits = [{"r": r, "rem": r["credit"]} for r in txns if r["credit"] > 0
                   and (min_amount in (None, "") or r["credit"] >= Decimal(str(min_amount)))]
        for d in (r for r in txns if r["debit"] > 0):
            left = d["debit"]
            for c in credits:
                if left <= 0:
                    break
                cr = c["r"]
                if c["rem"] <= 0 or cr["txn_ts"] > d["txn_ts"]:
                    continue
                gap = (d["txn_ts"] - cr["txn_ts"]).total_seconds()
                timed = cr["has_time"] and d["has_time"]
                if timed and gap > window * 60:
                    continue
                if not timed and cr["txn_ts"].date() != d["txn_ts"].date():
                    continue
                alloc = min(c["rem"], left)
                c["rem"] -= alloc
                left -= alloc
                pairs.append({"account": acct, "credit_ts": ts_str(cr["txn_ts"]), "credit_amount": money(cr["credit"]),
                              "credit_from": cr["counterparty"], "debit_ts": ts_str(d["txn_ts"]),
                              "debit_amount": money(d["debit"]), "debit_to": d["counterparty"], "debit_mode": d["mode"],
                              "amount_moved": money(alloc), "minutes_after_credit": _mins(gap) if timed else None,
                              "after_credit": human_duration(gap / 60) if timed else None,
                              "_cite": _cite(cr), "_cites": [_cite(cr), _cite(d)], "_k": (cr["txn_ts"], d["txn_ts"])})
    pairs.sort(key=lambda x: (x["_k"], x["account"]))
    for x in pairs:
        x.pop("_k")
    mins = [x["minutes_after_credit"] for x in pairs if x["minutes_after_credit"] is not None]
    rows = pairs[: int(limit or 100)]
    summary = {"found": bool(pairs), "indicator": True, "window_minutes": window, "pairs": len(pairs),
               "credits_flagged": len({(x["account"], x["credit_ts"], x["credit_amount"]) for x in pairs}),
               "total_moved": money(sum(Decimal(x["amount_moved"]) for x in pairs)),
               "accounts": sorted({x["account"] for x in pairs}), "shown": len(rows)}
    per: dict[str, dict] = {}
    for x in pairs:
        g = per.setdefault(x["account"], {"account": x["account"], "pairs": 0, "moved": Decimal(0), "fastest": None})
        g["pairs"] += 1
        g["moved"] += Decimal(x["amount_moved"])
        if x["minutes_after_credit"] is not None:
            g["fastest"] = x["minutes_after_credit"] if g["fastest"] is None else min(g["fastest"], x["minutes_after_credit"])
    # "moved" = amount of the debits that left within the window: when every such debit was matched in full, it is the sum of the debit rows,
    # so the total and each account's total cite the debit rows behind them (a partly matched debit leaves the total uncited)
    def debit_agg(ps: list[dict]) -> dict | None:
        ds = {x["_cites"][1]["row_id"]: x["_cites"][1] for x in ps}
        whole = {x["_cites"][1]["row_id"]: Decimal(x["debit_amount"]) for x in ps}
        if not ds or sum(whole.values()) != sum(Decimal(x["amount_moved"]) for x in ps):
            return None   # the total is a credit-to-debit matching (partly matched debits): no set of rows adds up to it, so it stays uncited
        first = min(ds.values(), key=lambda c: c["row_id"])
        return agg_cite(first, list(ds))
    summary["by_account"] = [{"account": g["account"], "pairs": g["pairs"], "total_moved": money(g["moved"]), "fastest_minutes": g["fastest"],
                              "_cite": debit_agg([x for x in pairs if x["account"] == g["account"]])}
                             for g in sorted(per.values(), key=lambda g: (-g["moved"], g["account"]))][:8]
    if pairs:
        summary["_cite"] = debit_agg(pairs)
    if mins:
        summary["fastest_minutes"], summary["slowest_minutes"] = min(mins), max(mins)
        summary["fastest"], summary["slowest"] = human_duration(min(mins)), human_duration(max(mins))
    p = {"minutes": window}
    if account:
        p["account"] = str(account).strip()
        if not pairs:
            summary["entity_known"] = _acct_known(conn, case_id, p["account"])
    return make_result("rapid_credit_debit", p, summary, rows)


@tool("round_amounts", "Transactions whose amount is a round figure (multiple of 1000 by default, at least 10,000), "
      "e.g. cash-out patterns. An indicator.", {"account": P_ACCOUNT, "multiple": {"type": "integer"},
      "min_amount": {"type": "number"}, "direction": {"type": "string", "enum": ["credit", "debit", "any"]},
      "limit": P_LIMIT}, [])
def round_amounts(conn, case_id, account=None, multiple=1000, min_amount=10000, direction="debit", limit=50, **_):
    multiple = int(multiple or 1000)
    min_amount = Decimal(str(min_amount if min_amount not in (None, "") else 10000))
    direction = direction or "debit"
    where, params = ["t.case_id=%s"], [case_id]
    p = {"multiple": multiple, "min_amount": money(min_amount), "direction": direction}
    if account:
        where.append("t.account_no=%s"); params.append(str(account).strip()); p["account"] = str(account).strip()
    amt = {"debit": "t.debit", "credit": "t.credit"}.get(direction, "(t.debit+t.credit)")
    where += [f"{amt} >= %s", f"mod({amt}, %s) = 0"]
    params += [min_amount, multiple]
    w = " AND ".join(where)
    agg = q(conn, f"SELECT count(*) AS n, coalesce(sum({amt}),0) AS s, count(DISTINCT t.counterparty) AS cps {BFROM} WHERE {w}", params)[0]
    res = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE {w} ORDER BY t.txn_ts, t.id LIMIT %s", params + [int(limit or 50)])
    freq = q(conn, f"SELECT {amt} AS a, count(*) AS n {BFROM} WHERE {w} GROUP BY 1 HAVING count(*) > 1 ORDER BY n DESC, a LIMIT 6", params)
    rows = [_txn_row(r) for r in res]
    summary = {"found": agg["n"] > 0, "indicator": True, "round_txns": agg["n"], "total_amount": money(agg["s"]),
               "distinct_counterparties": agg["cps"], "shown": len(rows),
               "repeated_amounts": [{"amount": money(r["a"]), "times": r["n"]} for r in freq]}
    if account and not agg["n"]:
        summary["entity_known"] = _acct_known(conn, case_id, p["account"])
    if agg["n"]:
        summary["_cite"] = _agg_of(conn, w, params)   # the total is the sum of these rows; the repeated amounts are among them
    return make_result("round_amounts", p, summary, rows)


# ----------------------------------------------------------------------------- calls near transactions
@tool("calls_near_transactions", "Match a number's voice calls with bank transactions occurring within N minutes "
      "(default setting txn_call_window_minutes = 30). minutes_before is positive when the call came first. An indicator.",
      {"number": P_NUMBER, "contact": P_NUMBER, "account": P_ACCOUNT, "window_minutes": {"type": "integer"},
       "direction": {"type": "string", "enum": ["credit", "debit"]}, "victim_account": {"type": "boolean"},
       "limit": P_LIMIT}, [])
def calls_near_transactions(conn, case_id, number=None, contact=None, account=None, window_minutes=None,
                            direction=None, victim_account=False, limit=100, **_):
    window = int(window_minutes or setting_int(conn, "txn_call_window_minutes", 30))
    p: dict = {"window_minutes": window}
    if victim_account and not account:
        # the victim's account is the root of the money trail: it sends money but receives none from the case's other accounts
        roots = money_trail(conn, case_id)["roots"]
        if roots:
            account, direction = roots[0], direction or "debit"
    cw, cp = ["c.case_id=%s", "c.call_type IN ('MO','MT')"], [case_id]
    if number:
        number = norm_phone(number)
        own = conn.execute("SELECT 1 FROM cdr WHERE case_id=%s AND target_no=%s LIMIT 1", (case_id, number)).fetchone()
        cw.append("c.target_no=%s" if own else "c.other_no=%s"); cp.append(number); p["number"] = number
        peer = "c.other_no" if own else "c.target_no"
    else:
        peer = "c.other_no"
    if contact:
        cw.append(f"{peer}=%s"); cp.append(norm_phone(contact)); p["contact"] = norm_phone(contact)
    tw, tp = ["t.case_id=%s", "t.has_time"], [case_id]
    if account:
        tw.append("t.account_no=%s"); tp.append(str(account).strip()); p["account"] = str(account).strip()
    if direction == "credit":
        tw.append("t.credit>0"); p["direction"] = "credit"
    elif direction == "debit":
        tw.append("t.debit>0"); p["direction"] = "debit"
    res = q(conn, f"""SELECT t.id AS tid, t.account_no, t.txn_ts, t.credit, t.debit, t.counterparty, t.utr_or_ref, t.mode,
              t.sheet AS tsheet, t.row_no AS trow, t.page_no AS tpage, tf.rel_path AS tfile,
              c.id AS cid, c.start_ts, c.call_type, {peer} AS peer, c.duration_s, c.sheet AS csheet, c.row_no AS crow, cf.rel_path AS cfile,
              extract(epoch FROM (t.txn_ts - c.start_ts)) AS delta_s
            FROM bank_txn t JOIN evidence_files tf ON tf.id=t.file_id
            JOIN cdr c ON c.start_ts BETWEEN t.txn_ts - make_interval(mins => %s) AND t.txn_ts + make_interval(mins => %s)
            JOIN evidence_files cf ON cf.id=c.file_id
            WHERE {' AND '.join(tw)} AND {' AND '.join(cw)}
            ORDER BY t.txn_ts, c.start_ts, t.id""", [window, window] + tp + cp)
    seen: set = set()
    pairs = []
    for r in res:
        key = (r["cid"], r["utr_or_ref"] or (r["txn_ts"], r["credit"], r["debit"]))
        if key in seen:
            continue
        seen.add(key)
        pairs.append(r)
    # strongest signal first: calls made BEFORE a transaction, largest transactions first (a call minutes before
    # a 6-lakh transfer matters more than one near a 500-rupee bill payment); chronological within equal amounts
    pairs.sort(key=lambda r: (not r["delta_s"] > 0, -(r["credit"] if r["credit"] > 0 else r["debit"]), r["txn_ts"], r["start_ts"]))
    rows = []
    for r in pairs[: int(limit or 100)]:
        cr = r["credit"] > 0
        cc = {"table": "cdr", "row_id": r["cid"], "file": r["cfile"], "sheet": r["csheet"], "row_no": r["crow"], "page_no": None}
        tc = {"table": "bank_txn", "row_id": r["tid"], "file": r["tfile"], "sheet": r["tsheet"], "row_no": r["trow"], "page_no": r["tpage"]}
        rows.append({"call_ts": ts_str(r["start_ts"]), "txn_ts": ts_str(r["txn_ts"]), "minutes_before": _mins(float(r["delta_s"])),
                     "call_with": r["peer"], "call_type": r["call_type"], "call_duration_s": r["duration_s"],
                     "account": r["account_no"], "direction": "credit" if cr else "debit",
                     "amount": money(r["credit"] if cr else r["debit"]), "counterparty": r["counterparty"],
                     "ref": r["utr_or_ref"], "_cite": cc, "_cites": [cc, tc]})
    before = [x["minutes_before"] for x in rows if x["minutes_before"] > 0]
    summary = {"found": bool(pairs), "indicator": True, "window_minutes": window, "matches": len(pairs),
               "distinct_calls": len({r["cid"] for r in pairs}), "distinct_txns": len({r["utr_or_ref"] or r["tid"] for r in pairs}),
               "calls_before_txn": sum(1 for r in pairs if r["delta_s"] > 0), "shown": len(rows)}
    if before:
        summary["min_minutes_before"], summary["max_minutes_before"] = min(before), max(before)
    return make_result("calls_near_transactions", p, summary, rows)


# ----------------------------------------------------------------------------- money trail
def _edges(conn, case_id: int) -> tuple[list[dict], dict[str, dict]]:
    rows = q(conn, f"SELECT t.*, f.rel_path AS _file {BFROM} WHERE t.case_id=%s ORDER BY t.txn_ts, t.id", (case_id,))
    stmt: dict[str, dict] = {}
    for r in rows:
        s = stmt.setdefault(r["account_no"], {"bank": r["bank"], "holder": r["holder_name"], "first_id": r["id"], "cite": _cite(r)})
        s["bank"] = s["bank"] or r["bank"]
        s["holder"] = s["holder"] or r["holder_name"]
    edges: list[dict] = []
    for r in rows:
        cp = (r["counterparty"] or "").strip()
        if r["debit"] > 0:
            dst = cp or (f"CASH-OUT:{r['account_no']}" if (r["mode"] or "").upper() in MODES_CASH else "")
            if dst and dst != r["account_no"]:
                edges.append({"src": r["account_no"], "dst": dst, "amount": r["debit"], "ts": r["txn_ts"], "has_time": r["has_time"],
                              "ref": r["utr_or_ref"], "mode": r["mode"], "cite": _cite(r), "from_debit": True})
        elif r["credit"] > 0 and cp and cp != r["account_no"]:
            edges.append({"src": cp, "dst": r["account_no"], "amount": r["credit"], "ts": r["txn_ts"], "has_time": r["has_time"],
                          "ref": r["utr_or_ref"], "mode": r["mode"], "cite": _cite(r), "from_debit": False})
    # one transfer shows up as a debit in one statement and a credit in another: keep the debit side
    debit_keys = [e for e in edges if e["from_debit"]]
    out: list[dict] = []
    for e in edges:
        if not e["from_debit"]:
            dup = any(d["src"] == e["src"] and d["dst"] == e["dst"] and d["amount"] == e["amount"] and
                      ((d["ref"] and d["ref"] == e["ref"]) or abs((d["ts"] - e["ts"]).total_seconds()) <= 1800)
                      for d in debit_keys)
            if dup:
                continue
        out.append(e)
    out.sort(key=lambda e: (e["ts"], e["cite"]["row_id"]))
    return out, stmt


def money_trail(conn, case_id: int, account: str | None = None, start_ts: Any = None, max_layers: int = 8,
                min_amount: Any = None) -> dict:
    """Follow funds forward in time from an account: credits received, then debited onward, layer by layer.

    Transfers below `min_amount` (setting ``trail_min_amount``, default 10,000; 0 disables) are ignored so that
    everyday payments do not clutter the trail.

    Returns {"nodes", "edges", "roots"}. A transfer is only followed if it happens after the funds reached
    its source account (temporal reachability), so the trail respects the order of events.
    """
    edges, stmt = _edges(conn, case_id)
    start = _dt(start_ts)
    floor = Decimal(str(min_amount if min_amount not in (None, "") else setting_int(conn, "trail_min_amount", 10000)))
    if account:
        roots = [str(account).strip()]
    else:
        inbound = {e["dst"] for e in edges if e["src"] in stmt and e["src"] != e["dst"]}
        roots = sorted(a for a in stmt if a not in inbound and any(e["src"] == a for e in edges))
    reached: dict[str, datetime] = {}
    layer: dict[str, int] = {}
    inbound_ts: dict[str, list[datetime]] = {}
    for rt in roots:
        reached[rt] = start or datetime.min
        layer[rt] = 0
        inbound_ts[rt] = []
    used: list[dict] = []
    for e in edges:  # chronological
        s = e["src"]
        if s not in reached or e["ts"] < reached[s] or e["amount"] < floor:
            continue
        if start and e["ts"] < start:
            continue
        if layer[s] + 1 > max_layers:
            continue
        hop = None
        if s not in roots:
            prior = [t for t in inbound_ts.get(s, []) if t <= e["ts"]]
            if prior and e["has_time"]:
                hop = _mins((e["ts"] - max(prior)).total_seconds())
        d = e["dst"]
        if d not in reached:
            reached[d] = e["ts"]
            layer[d] = layer[s] + 1
        else:
            layer[d] = min(layer[d], layer[s] + 1)
        inbound_ts.setdefault(d, []).append(e["ts"])
        used.append({"from": s, "to": d, "amount": money(e["amount"]), "ts": ts_str(e["ts"]), "ref": e["ref"], "mode": e["mode"],
                     "layer": layer[s] + 1, "minutes_since_credit": hop, "_cite": e["cite"]})
    tot_in: dict[str, Decimal] = {}
    tot_out: dict[str, Decimal] = {}
    for u in used:
        tot_out[u["from"]] = tot_out.get(u["from"], Decimal(0)) + Decimal(u["amount"])
        tot_in[u["to"]] = tot_in.get(u["to"], Decimal(0)) + Decimal(u["amount"])
    nodes = []
    for n in sorted(layer, key=lambda x: (layer[x], x)):
        if n not in roots and n not in tot_in:
            continue
        st = stmt.get(n)
        nodes.append({"id": n, "layer": layer[n], "has_statement": st is not None, "bank": st["bank"] if st else None,
                      "holder": st["holder"] if st else None, "received": money(tot_in.get(n, 0)),
                      "sent_onward": money(tot_out.get(n, 0)), "is_root": n in roots,
                      "cash_out": n.startswith("CASH-OUT:")})
    return {"nodes": nodes, "edges": used, "roots": roots}


@tool("money_trail", "Follow money forward in time from an account (layers, minutes between hops, amounts); with no "
      "account, starts from source accounts (e.g. the victim). Also reports accounts with no statement in the case.",
      {"account": P_ACCOUNT, "start_ts": {"type": "string", "description": "only follow transfers from this time"},
       "min_amount": {"type": "number", "description": "ignore transfers below this amount"}}, [])
def money_trail_tool(conn, case_id, account=None, start_ts=None, min_amount=None, **_):
    tr = money_trail(conn, case_id, account, start_ts, min_amount=min_amount)
    nodes, edges = tr["nodes"], tr["edges"]
    p = {}
    if account:
        p["account"] = str(account).strip()
    if start_ts:
        p["start_ts"] = str(start_ts)
    hops = [e["minutes_since_credit"] for e in edges if e["minutes_since_credit"] is not None]
    # money sent from the source account to other accounts; the source holder's own cash withdrawals are reported apart
    root_out = sum(Decimal(e["amount"]) for e in edges if e["layer"] == 1 and not str(e["to"]).startswith("CASH-OUT:"))
    root_cash = sum(Decimal(e["amount"]) for e in edges if e["layer"] == 1 and str(e["to"]).startswith("CASH-OUT:"))
    no_stmt = [n["id"] for n in nodes if not n["has_statement"] and not n["cash_out"] and not n["is_root"]]
    summary = {"found": bool(edges), "roots": tr["roots"], "accounts": len(nodes), "transfers": len(edges),
               "layers": max((e["layer"] for e in edges), default=0), "first_layer_total": money(root_out), "first_layer_cash": money(root_cash),
               "accounts_without_statement": no_stmt, "nodes": [{k: v for k, v in n.items()} for n in nodes]}
    groups: dict[tuple, list] = {}
    for e in edges:
        groups.setdefault((e["layer"], e["from"], e["to"]), []).append(e)
    summary["_cite_first_layer"] = _agg_edges([e for e in edges if e["layer"] == 1 and not str(e["to"]).startswith("CASH-OUT:")])
    summary["_cite_cash"] = _agg_edges([e for e in edges if e["layer"] == 1 and str(e["to"]).startswith("CASH-OUT:")])
    summary["_cites"] = [c for c in (summary["_cite_first_layer"], summary["_cite_cash"]) if c]
    summary["hops"] = []
    for (layer, a, b), es in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1][0]["ts"], kv[0][1], kv[0][2])):
        mins = [x["minutes_since_credit"] for x in es if x["minutes_since_credit"] is not None]
        hop = {"layer": layer, "from": a, "to": b, "transfers": len(es), "total": money(sum(Decimal(x["amount"]) for x in es)),
               "first_ts": es[0]["ts"], "last_ts": es[-1]["ts"], "_cite": _agg_edges(es)}   # the hop total is the sum of these transfers
        if mins:
            hop["min_minutes"], hop["max_minutes"] = min(mins), max(mins)
            hop["min_hop"], hop["max_hop"] = human_duration(min(mins)), human_duration(max(mins))
        summary["hops"].append(hop)
    if account and not edges:
        summary["entity_known"] = _acct_known(conn, case_id, p["account"])
    if hops:
        summary["fastest_hop_minutes"], summary["slowest_hop_minutes"] = min(hops), max(hops)
        summary["fastest_hop"], summary["slowest_hop"] = human_duration(min(hops)), human_duration(max(hops))
    return make_result("money_trail", p, summary, edges)


# ----------------------------------------------------------------------------- victim / mule / account flows
def _node_label(nodes: dict[str, dict], acct: str) -> dict:
    n = nodes.get(acct, {})
    return {"bank": n.get("bank"), "holder": n.get("holder"), "has_statement": bool(n.get("has_statement"))}


@tool("victim_summary", "The victim's side of the money trail: victim account (root of the trail), number of outgoing transfers to other "
      "accounts, total sent, first and last transfer, first receiving account and the accounts where the trail finally ends "
      "(no statement in the case, or cash-out). `focus` only selects which fact the answer leads with.",
      {"account": P_ACCOUNT, "focus": {"type": "string", "enum": ["loss", "account", "first", "final", "count", "all"]}}, [])
def victim_summary(conn, case_id, account=None, focus=None, **_):
    tr = money_trail(conn, case_id, account)
    p = {"focus": focus or "all", "min_amount": money(setting_int(conn, "trail_min_amount", 10000))}   # the floor the trail applied
    if account:
        p["account"] = str(account).strip()
    nodes = {n["id"]: n for n in tr["nodes"]}
    roots = tr["roots"]
    if not roots or not tr["edges"]:
        s = {"found": False}
        if account:
            s["entity_known"] = _acct_known(conn, case_id, p["account"])
        return make_result("victim_summary", p, s, [])
    root = roots[0]
    out = [e for e in tr["edges"] if e["from"] == root and not str(e["to"]).startswith("CASH-OUT:")]
    cash = [e for e in tr["edges"] if e["from"] == root and str(e["to"]).startswith("CASH-OUT:")]
    if not out:
        return make_result("victim_summary", p, {"found": False}, [])
    lab = _node_label(nodes, root)
    rows = []
    for e in out:
        rows.append({"ts": e["ts"], "to": e["to"], "amount": e["amount"], "mode": e["mode"], "ref": e["ref"],
                     **{f"to_{k}": v for k, v in _node_label(nodes, e["to"]).items() if k != "has_statement"}, "_cite": e["_cite"]})
    first, last = rows[0], rows[-1]
    # where the trail ends: accounts that received money in the trail but sent nothing onward
    # (no statement in the case, a cash-out, or a statement showing no onward transfer)
    last_in: dict[str, dict] = {}
    for e in tr["edges"]:
        last_in[e["to"]] = e
    finals = []
    for n in tr["nodes"]:
        if n["is_root"] or Decimal(n["sent_onward"]) > 0:
            continue
        e = last_in.get(n["id"])
        # `received` is the sum of the transfers into this account: the citation lists them (the last credit is among them)
        finals.append({"account": n["id"], "cash_out": bool(n["cash_out"]), "has_statement": bool(n["has_statement"]), "bank": n["bank"],
                       "holder": n["holder"], "layer": n["layer"], "received": n["received"],
                       "last_received_ts": e["ts"] if e else None,
                       "_cite": _agg_edges([x for x in tr["edges"] if x["to"] == n["id"]]) or first["_cite"]})
    finals.sort(key=lambda f: (f["cash_out"], f["layer"], f["account"]))
    summary = {"found": True, "victim_account": root, "bank": lab["bank"], "holder": lab["holder"], "has_statement": lab["has_statement"],
               "outgoing_transfers": len(rows), "total_sent": money(sum(Decimal(r["amount"]) for r in rows)),
               "_cite_total": _agg_edges(out), "_cite_cash": _agg_edges(cash),
               "receiving_accounts": len({r["to"] for r in rows}), "first_transfer": first, "last_transfer": last,
               "first_receiving_account": first["to"], "cash_withdrawn": money(sum(Decimal(e["amount"]) for e in cash)),
               "cash_withdrawals": len(cash), "final_accounts": finals, "final_account_count": len(finals),
               "trail_accounts": len(tr["nodes"]), "trail_layers": max((e["layer"] for e in tr["edges"]), default=0),
               "min_transfer_considered": money(setting_int(conn, "trail_min_amount", 10000))}
    return make_result("victim_summary", p, summary, rows)


@tool("mule_accounts", "Intermediate (pass-through / mule candidate) accounts of the money trail: every account that received money "
      "from the victim's trail and is not the victim or a cash-out, with bank, holder, layer, amounts received and passed on, and whether "
      "its statement is in the case. `skip_first` leaves out the first-layer accounts (the first receivers of the victim's money), "
      "i.e. lists only the downstream mules. An indicator.", {"account": P_ACCOUNT, "skip_first": {"type": "boolean"}}, [])
def mule_accounts(conn, case_id, account=None, skip_first=False, **_):
    tr = money_trail(conn, case_id, account)
    p = {"account": str(account).strip()} if account else {}
    if skip_first:
        p["skip_first"] = True
    first_in: dict[str, dict] = {}
    for e in tr["edges"]:
        first_in.setdefault(e["to"], e)
    rows = []
    for n in tr["nodes"]:
        if n["is_root"] or n["cash_out"] or (skip_first and n["layer"] <= 1):
            continue
        e = first_in[n["id"]]
        # received / passed on are sums: one citation lists the transfers in (first credit among them), one the transfers out
        c_in = _agg_edges([x for x in tr["edges"] if x["to"] == n["id"]])
        c_out = _agg_edges([x for x in tr["edges"] if x["from"] == n["id"]])
        rows.append({"account": n["id"], "layer": n["layer"], "bank": n["bank"], "holder": n["holder"], "has_statement": bool(n["has_statement"]),
                     "received": n["received"], "sent_onward": n["sent_onward"], "first_received_ts": e["ts"], "first_received_from": e["from"],
                     "_cite": c_in, "_cites": [c for c in (c_in, c_out) if c]})
    summary = {"found": bool(rows), "indicator": True, "roots": tr["roots"], "mule_accounts": len(rows),
               "with_statement": sum(1 for r in rows if r["has_statement"]),
               "without_statement": [r["account"] for r in rows if not r["has_statement"]],
               "layers": max((r["layer"] for r in rows), default=0)}
    if account and not rows:
        summary["entity_known"] = _acct_known(conn, case_id, p["account"])
    return make_result("mule_accounts", p, summary, rows)


@tool("account_flows", "Counterparties of one account: where it sent money (direction out), where it received money from (in), or both; "
      "totals per counterparty from all bank statements of the case, optionally on one date or within a date range "
      "(start_date / end_date). Transfers below the trail minimum amount are ignored.",
      {"account": P_ACCOUNT, "direction": {"type": "string", "enum": ["out", "in", "both"]}, "min_amount": {"type": "number"},
       "start_date": P_DATE, "end_date": P_DATE, "limit": P_LIMIT}, ["account"])
def account_flows(conn, case_id, account, direction="out", min_amount=None, start_date=None, end_date=None, limit=20, **_):
    account = str(account).strip()
    direction = direction if direction in ("out", "in", "both") else "out"
    floor = Decimal(str(min_amount if min_amount not in (None, "") else setting_int(conn, "trail_min_amount", 10000)))
    edges, stmt = _edges(conn, case_id)
    lo = _dt(start_date) if start_date else None
    hi = _dt(end_date, True) if end_date else None
    if lo or hi:
        edges = [e for e in edges if (not lo or e["ts"] >= lo) and (not hi or e["ts"] < hi)]
    rows: list[dict] = []
    for d, label in (("out", "sent_to"), ("in", "received_from")):
        if direction not in (d, "both"):
            continue
        agg: dict[str, dict] = {}
        for e in edges:
            a, other = (e["src"], e["dst"]) if d == "out" else (e["dst"], e["src"])
            if a != account or e["amount"] < floor:
                continue
            g = agg.setdefault(other, {"n": 0, "total": Decimal(0), "first": e["ts"], "last": e["ts"], "cite": e["cite"], "ids": []})
            g["ids"].append(e["cite"]["row_id"])
            g["n"] += 1
            g["total"] += e["amount"]
            g["last"] = max(g["last"], e["ts"])
        for other, g in sorted(agg.items(), key=lambda kv: (-kv[1]["total"], kv[0])):
            st = stmt.get(other) or {}
            rows.append({"direction": d, "counterparty": other, "transfers": g["n"], "total": money(g["total"]), "first_ts": ts_str(g["first"]),
                         "last_ts": ts_str(g["last"]), "bank": st.get("bank"), "holder": st.get("holder"), "has_statement": bool(st),
                         "cash_out": other.startswith("CASH-OUT:"), "_cite": agg_cite(g["cite"], g["ids"])})
    rows = rows[: int(limit or 20)]
    p = {"account": account, "direction": direction, "min_amount": money(floor)}
    if start_date:
        p["start_date"] = str(to_date(start_date))
    if end_date:
        p["end_date"] = str(to_date(end_date))
    summary = {"found": bool(rows), "min_amount": money(floor), "has_statement": account in stmt, "counterparties": len(rows),
               "total": money(sum(Decimal(r["total"]) for r in rows)), "shown": len(rows),
               "out_counterparties": sum(1 for r in rows if r["direction"] == "out"), "in_counterparties": sum(1 for r in rows if r["direction"] == "in")}
    if not rows:
        summary["entity_known"] = _acct_known(conn, case_id, account)
    return make_result("account_flows", p, summary, rows)
