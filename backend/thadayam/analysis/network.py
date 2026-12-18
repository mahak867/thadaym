"""CAF, IPDR, cross-case matching, link graph and case overview tools."""
from __future__ import annotations

import re

from .common import (P_DATE, P_LIMIT, P_NUMBER, cites_for, district_of, make_result, money, norm_phone, q, to_date,
                     tool, ts_str)

KIND_ORDER = {"IMEI": 0, "ACCOUNT": 1, "IP": 2, "PHONE": 3, "UPI": 4, "NAME": 5, "IFSC": 6}


def _cite(table: str, r: dict) -> dict:
    return {"table": table, "row_id": r["id"], "file": r["_file"], "sheet": r.get("sheet"),
            "row_no": r.get("row_no"), "page_no": r.get("page_no")}


# ----------------------------------------------------------------------------- CAF
def mask_id(v):
    """Aadhaar Act s.29 / data minimisation: show only the last 4 digits; the cited CAF row keeps the full value."""
    if not v:
        return v
    v = "".join(str(v).split())
    return "X" * max(len(v) - 4, 4) + v[-4:]


@tool("caf_lookup", "Subscriber (CAF) details of a mobile number as recorded in the case: name, father/spouse, DOB, address, "
      "ID type and number, ICCID, activation date, operator. Only numbers with a CAF in the case can be answered.",
      {"number": P_NUMBER}, ["number"])
def caf_lookup(conn, case_id, number, **_):
    number = norm_phone(number)
    res = q(conn, "SELECT c.*, f.rel_path AS _file FROM caf c JOIN evidence_files f ON f.id=c.file_id "
                  "WHERE c.case_id=%s AND c.msisdn=%s ORDER BY c.id", (case_id, number))
    rows = []
    for r in res:
        rows.append({"number": r["msisdn"], "name": r["name"], "father_or_spouse": r["father_or_spouse"],
                     "dob": r["dob"].isoformat() if r["dob"] else None, "address": r["address"],
                     "address_district": district_of(r["address"]), "id_type": r["id_type"], "id_number": mask_id(r["id_number"]),
                     "iccid": r["iccid"], "imei_at_activation": r["imei_at_activation"],
                     "activation_date": r["activation_date"].isoformat() if r["activation_date"] else None,
                     "operator": r["operator"], "circle": r["circle"], "_cite": _cite("caf", r)})
    return make_result("caf_lookup", {"number": number}, {"found": bool(rows), "records": len(rows)}, rows)


# ----------------------------------------------------------------------------- IPDR
@tool("ip_sessions", "IPDR sessions of a number or for an IP address: counts, first/last time, data volume, grouped by "
      "public IP and by destination IP.", {"number": P_NUMBER, "ip": {"type": "string"}, "start_date": P_DATE,
                                           "end_date": P_DATE, "limit": P_LIMIT}, [])
def ip_sessions(conn, case_id, number=None, ip=None, start_date=None, end_date=None, limit=10, **_):
    where, params, p = ["t.case_id=%s"], [case_id], {}
    if number:
        number = norm_phone(number)
        where.append("t.msisdn=%s"); params.append(number); p["number"] = number
    if ip:
        ip = str(ip).strip()
        where.append("(t.public_ip=%s OR t.src_ip=%s OR t.dst_ip=%s)"); params += [ip, ip, ip]; p["ip"] = ip
    if start_date:
        where.append("t.start_ts >= %s"); params.append(to_date(start_date)); p["start_date"] = str(to_date(start_date))
    if end_date:
        from datetime import timedelta
        where.append("t.start_ts < %s"); params.append(to_date(end_date) + timedelta(days=1)); p["end_date"] = str(to_date(end_date))
    w = " AND ".join(where)
    tot = q(conn, f"SELECT count(*) AS n, count(DISTINCT t.public_ip) AS pubs, count(DISTINCT t.dst_ip) AS dsts, count(DISTINCT t.msisdn) AS nums FROM ipdr t WHERE {w}", params)[0]
    rows: list[dict] = []
    for role, col in (("public_ip", "t.public_ip"), ("destination_ip", "t.dst_ip")):
        res = q(conn, f"""SELECT {col} AS ip, count(*) AS n, min(t.start_ts) AS a, max(t.start_ts) AS b,
                count(DISTINCT t.msisdn) AS nums, coalesce(sum(t.bytes_up),0) AS up, coalesce(sum(t.bytes_down),0) AS down,
                (array_agg(t.id ORDER BY t.start_ts, t.id))[1] AS fid, (array_agg(t.id ORDER BY t.start_ts DESC, t.id DESC))[1] AS lid
                FROM ipdr t WHERE {w} AND {col} IS NOT NULL GROUP BY 1 ORDER BY n DESC, ip LIMIT %s""",
                params + [int(limit or 10)])
        cs = cites_for(conn, "ipdr", [x for r in res for x in (r["fid"], r["lid"])])
        # the first and the last session are held by two different rows: both are cited
        rows += [{"role": role, "ip": r["ip"], "sessions": r["n"], "first_seen": ts_str(r["a"]), "last_seen": ts_str(r["b"]),
                  "numbers": r["nums"], "bytes_up": int(r["up"]), "bytes_down": int(r["down"]), "_cite": cs[r["fid"]],
                  "_cites": [cs[r["fid"]], cs[r["lid"]]]} for r in res]
    summary = {"found": tot["n"] > 0, "sessions": tot["n"], "distinct_public_ips": tot["pubs"],
               "distinct_destination_ips": tot["dsts"], "numbers": tot["nums"], "shown": len(rows)}
    return make_result("ip_sessions", p, summary, rows)


def _ident_matches(conn, case_id: int, kind: str | None = None, value: str | None = None) -> list[dict]:
    where, params = ["i1.case_id=%s"], [case_id]
    if kind:
        where.append("i1.kind=%s"); params.append(kind.upper())
    if value:
        where.append("i1.value=%s"); params.append(value)
    # a link must point at a person: real mobile numbers only (not SMS sender IDs such as AX-AIRTEL), and only
    # subscriber-side public IPs in both cases (destination IPs are shared platform servers: every Telegram user
    # "shares" 149.154.167.91). The candidate values are narrowed first, so the self-join stays small.
    return q(conn, f"""WITH pub AS (SELECT DISTINCT case_id, public_ip FROM ipdr WHERE public_ip IS NOT NULL),
            mine AS (SELECT DISTINCT i1.kind, i1.value FROM identifiers i1 WHERE {' AND '.join(where)}
                       AND (i1.kind <> 'PHONE' OR i1.value ~ '^(91)?[6-9][0-9]{{9}}$')
                       AND (i1.kind <> 'IP' OR EXISTS (SELECT 1 FROM pub WHERE pub.case_id=i1.case_id AND pub.public_ip=i1.value))),
            shared AS (SELECT m.kind, m.value FROM mine m
                       WHERE EXISTS (SELECT 1 FROM identifiers x WHERE x.kind=m.kind AND x.value=m.value AND x.case_id<>%s)),
            -- count each side separately: joining row-to-row would pair e.g. 3014 x 431 rows of one shared IMEI
            here AS (SELECT i.kind, i.value, count(*) AS n, (array_agg(i.src_table ORDER BY i.id))[1] AS t,
                            (array_agg(i.src_row_id ORDER BY i.id))[1] AS r
                     FROM identifiers i JOIN shared s ON s.kind=i.kind AND s.value=i.value WHERE i.case_id=%s GROUP BY 1, 2),
            there AS (SELECT i.kind, i.value, i.case_id, count(*) AS n, (array_agg(i.src_table ORDER BY i.id))[1] AS t,
                             (array_agg(i.src_row_id ORDER BY i.id))[1] AS r
                      FROM identifiers i JOIN shared s ON s.kind=i.kind AND s.value=i.value WHERE i.case_id<>%s
                        AND (i.kind <> 'IP' OR EXISTS (SELECT 1 FROM pub WHERE pub.case_id=i.case_id AND pub.public_ip=i.value))
                      GROUP BY 1, 2, 3)
            SELECT h.kind, h.value, c2.id AS other_case_id, c2.crime_no, c2.station, c2.district,
                   h.n AS here, th.n AS there, h.t AS t1, h.r AS r1, th.t AS t2, th.r AS r2
            FROM here h JOIN there th ON th.kind=h.kind AND th.value=h.value JOIN cases c2 ON c2.id=th.case_id""",
             params + [case_id, case_id, case_id])


def _match_rows(conn, ms: list[dict]) -> list[dict]:
    ms = sorted(ms, key=lambda m: (KIND_ORDER.get(m["kind"], 9), m["value"], m["crime_no"]))
    by_t: dict[str, set] = {}
    for m in ms:
        by_t.setdefault(m["t1"], set()).add(m["r1"])
        by_t.setdefault(m["t2"], set()).add(m["r2"])
    cites = {t: cites_for(conn, t, list(ids)) for t, ids in by_t.items()}
    rows = []
    for m in ms:
        c1, c2 = cites.get(m["t1"], {}).get(m["r1"]), cites.get(m["t2"], {}).get(m["r2"])
        if not c1 or not c2:
            continue
        rows.append({"kind": m["kind"], "value": m["value"], "other_case_id": m["other_case_id"], "other_crime_no": m["crime_no"],
                     "other_station": m["station"], "other_district": m["district"], "rows_here": m["here"],
                     "rows_in_other_case": m["there"], "_cite": c1, "_cite_other": c2, "_cites": [c1, c2]})
    return rows


@tool("cross_case_matches", "Identifiers (phone, IMEI, bank account, IP) of this case that also appear in other cases, "
      "citing the source row in both cases.", {"kind": {"type": "string", "enum": ["PHONE", "IMEI", "ACCOUNT", "UPI", "IP"]},
                                              "value": {"type": "string"}}, [])
def cross_case_matches(conn, case_id, kind=None, value=None, **_):
    rows = _match_rows(conn, _ident_matches(conn, case_id, kind, value))
    p = {k: v for k, v in (("kind", kind), ("value", value)) if v}
    by_kind: dict[str, int] = {}
    for r in rows:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    summary = {"found": bool(rows), "indicator": True, "matches": len(rows), "by_kind": by_kind,
               "other_cases": sorted({r["other_crime_no"] for r in rows})}
    return make_result("cross_case_matches", p, summary, rows)


@tool("ip_cross_match", "Match IP addresses seen in this case's IPDR with other cases, and list IPs shared by several numbers.",
      {"ip": {"type": "string"}}, [])
def ip_cross_match(conn, case_id, ip=None, **_):
    rows = _match_rows(conn, _ident_matches(conn, case_id, "IP", ip))
    for r in rows:
        r["scope"] = "other_case"
    where, params = "t.case_id=%s AND t.public_ip IS NOT NULL", [case_id]
    if ip:
        where += " AND t.public_ip=%s"; params.append(ip)
    shared = q(conn, f"""SELECT t.public_ip AS ip, count(DISTINCT t.msisdn) AS nums, count(*) AS n, min(t.id) AS tid FROM ipdr t
            WHERE {where} GROUP BY 1 HAVING count(DISTINCT t.msisdn) > 1 ORDER BY nums DESC, ip""", params)
    cs = cites_for(conn, "ipdr", [r["tid"] for r in shared])
    for r in shared:
        rows.append({"scope": "same_case_multiple_numbers", "kind": "IP", "value": r["ip"], "numbers": r["nums"],
                     "sessions": r["n"], "_cite": cs[r["tid"]]})
    p = {"ip": ip} if ip else {}
    summary = {"found": bool(rows), "indicator": True, "other_case_matches": sum(1 for r in rows if r["scope"] == "other_case"),
               "multi_number_ips": len(shared), "other_cases": sorted({r["other_crime_no"] for r in rows if "other_crime_no" in r})}
    return make_result("ip_cross_match", p, summary, rows)


# ----------------------------------------------------------------------------- overview
@tool("case_overview", "What data is available in the case: row counts and periods of CDR, IPDR, CAF and bank statements, "
      "and which numbers and accounts they cover.", {}, [])
def case_overview(conn, case_id, **_):
    case = conn.execute("SELECT crime_no, station, district FROM cases WHERE id=%s", (case_id,)).fetchone() or {}
    rows: list[dict] = []
    summary: dict = {"found": False, "crime_no": case.get("crime_no")}

    def first_cite(table: str, order: str) -> dict | None:
        r = conn.execute(f"SELECT id FROM {table} WHERE case_id=%s ORDER BY {order} LIMIT 1", (case_id,)).fetchone()
        return cites_for(conn, table, [r["id"]]).get(r["id"]) if r else None

    cd = q(conn, "SELECT count(*) AS n, min(start_ts) AS a, max(start_ts) AS b, count(DISTINCT target_no) AS nums FROM cdr WHERE case_id=%s", (case_id,))[0]
    if cd["n"]:
        nums = q(conn, "SELECT target_no, count(*) AS n, max(operator) AS op FROM cdr WHERE case_id=%s GROUP BY 1 ORDER BY n DESC, target_no", (case_id,))
        rows.append({"dataset": "CDR", "rows": cd["n"], "from": ts_str(cd["a"]), "to": ts_str(cd["b"]), "_cite": first_cite("cdr", "id")})
        summary["cdr_numbers"] = [{"number": r["target_no"], "rows": r["n"], "operator": r["op"]} for r in nums[:30]]
        summary["cdr_number_count"] = cd["nums"]
    ip = q(conn, "SELECT count(*) AS n, min(start_ts) AS a, max(start_ts) AS b FROM ipdr WHERE case_id=%s", (case_id,))[0]
    if ip["n"]:
        rows.append({"dataset": "IPDR", "rows": ip["n"], "from": ts_str(ip["a"]), "to": ts_str(ip["b"]), "_cite": first_cite("ipdr", "id")})
    cf = q(conn, "SELECT msisdn FROM caf WHERE case_id=%s ORDER BY id", (case_id,))
    if cf:
        rows.append({"dataset": "CAF", "rows": len(cf), "from": None, "to": None, "_cite": first_cite("caf", "id")})
        summary["caf_numbers"] = sorted({r["msisdn"] for r in cf})
    bk = q(conn, "SELECT count(*) AS n, min(txn_ts) AS a, max(txn_ts) AS b FROM bank_txn WHERE case_id=%s", (case_id,))[0]
    if bk["n"]:
        accts = q(conn, "SELECT account_no, count(*) AS n, max(bank) AS bank FROM bank_txn WHERE case_id=%s GROUP BY 1 ORDER BY 1", (case_id,))
        rows.append({"dataset": "BANK", "rows": bk["n"], "from": ts_str(bk["a"]), "to": ts_str(bk["b"]), "_cite": first_cite("bank_txn", "id")})
        summary["statement_accounts"] = [{"account": r["account_no"], "rows": r["n"], "bank": r["bank"]} for r in accts]
    summary["found"] = bool(rows)
    summary["datasets"] = len(rows)
    return make_result("case_overview", {}, summary, rows)


# ----------------------------------------------------------------------------- file inventory / import status
@tool("file_inventory", "Import status of the evidence files of the case: for every file its record type (CDR, IPDR, CAF, BANK, OTHER), "
      "status (PARSED, NEEDS_OCR, UNSUPPORTED, FAILED, READY), rows read, rows loaded and rows rejected (with the reasons), "
      "which files need OCR and which file formats are unsupported. Optional filters: `record_type`, `status`.",
      {"record_type": {"type": "string", "enum": ["CDR", "IPDR", "CAF", "BANK", "OTHER"]},
       "status": {"type": "string", "enum": ["PARSED", "NEEDS_OCR", "UNSUPPORTED", "FAILED", "READY"]},
       "limit": P_LIMIT}, [])
def file_inventory(conn, case_id, record_type=None, status=None, limit=100, **_):
    where, params, p = ["f.case_id=%s"], [case_id], {}
    if record_type:
        where.append("f.record_type=%s"); params.append(str(record_type).upper()); p["record_type"] = str(record_type).upper()
    if status:
        where.append("f.status=%s"); params.append(str(status).upper()); p["status"] = str(status).upper()
    w = " AND ".join(where)
    files = q(conn, f"SELECT f.* FROM evidence_files f WHERE {w} ORDER BY f.record_type, f.rel_path LIMIT %s", params + [int(limit or 100)])
    reasons: dict[int, dict[str, int]] = {}
    if files:
        for r in q(conn, "SELECT file_id, reason FROM rejected_rows WHERE file_id = ANY(%s)", ([f["id"] for f in files],)):
            clean = re.sub(r"\s*'[^']*'", "", r["reason"] or "").strip() or "rejected"   # quoted raw cell values stay out of the answer
            reasons.setdefault(r["file_id"], {}).setdefault(clean, 0)
            reasons[r["file_id"]][clean] += 1
    rows = []
    for f in files:
        cite = {"table": "evidence_files", "row_id": f["id"], "file": f["rel_path"], "sheet": None, "row_no": None, "page_no": None}
        rows.append({"file": f["rel_path"], "record_type": f["record_type"], "file_kind": f["file_kind"], "status": f["status"],
                     "status_reason": f["status_reason"], "rows_read": f["rows_read"], "rows_loaded": f["rows_ok"],
                     "rows_rejected": f["rows_rejected"],
                     "reject_reasons": [{"reason": k, "rows": v} for k, v in sorted(reasons.get(f["id"], {}).items(), key=lambda kv: (-kv[1], kv[0]))][:3],
                     "_cite": cite})
    parsed = [r for r in rows if r["rows_read"] is not None]
    summary = {"found": bool(rows), "files": len(rows),
               "parsed_files": sum(1 for r in rows if r["status"] == "PARSED"),
               "rows_read": sum(r["rows_read"] for r in parsed), "rows_loaded": sum(r["rows_loaded"] or 0 for r in parsed),
               "rows_rejected": sum(r["rows_rejected"] or 0 for r in parsed),
               "files_with_rejections": [r["file"] for r in rows if (r["rows_rejected"] or 0) > 0],
               "needs_ocr": [r["file"] for r in rows if r["status"] == "NEEDS_OCR"],
               "unsupported": [r["file"] for r in rows if r["status"] == "UNSUPPORTED"],
               "failed": [r["file"] for r in rows if r["status"] == "FAILED"]}
    return make_result("file_inventory", p, summary, rows)


# ----------------------------------------------------------------------------- link graph
def links(conn, case_id: int) -> dict:
    """Entity graph of the case: {"nodes", "edges", "matches"}. Cross-case matches come from `identifiers`."""
    from .money import _edges
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def node(kind: str, value: str, **extra) -> str:
        nid = f"{kind}:{value}"
        n = nodes.setdefault(nid, {"id": nid, "kind": kind, "label": value})
        n.update({k: v for k, v in extra.items() if v is not None})
        return nid

    calls = q(conn, """SELECT target_no, other_no, count(*) AS n, min(id) AS cid FROM cdr WHERE case_id=%s AND call_type IN ('MO','MT')
            AND other_no IS NOT NULL GROUP BY 1,2 ORDER BY n DESC, target_no, other_no LIMIT 300""", (case_id,))
    cs = cites_for(conn, "cdr", [r["cid"] for r in calls])
    for r in calls:
        edges.append({"source": node("PHONE", r["target_no"]), "target": node("PHONE", r["other_no"]), "kind": "CALL",
                      "weight": r["n"], "label": f"{r['n']} calls", "cite": cs[r["cid"]]})
    im = q(conn, "SELECT target_no, imei, count(*) AS n, min(id) AS cid FROM cdr WHERE case_id=%s AND imei IS NOT NULL GROUP BY 1,2 ORDER BY target_no, imei", (case_id,))
    ic = cites_for(conn, "cdr", [r["cid"] for r in im])
    for r in im:
        edges.append({"source": node("PHONE", r["target_no"]), "target": node("IMEI", r["imei"]), "kind": "USES_IMEI",
                      "weight": r["n"], "label": f"{r['n']} events", "cite": ic[r["cid"]]})
    ip = q(conn, "SELECT msisdn, public_ip, count(*) AS n, min(id) AS cid FROM ipdr WHERE case_id=%s AND msisdn IS NOT NULL AND public_ip IS NOT NULL GROUP BY 1,2 ORDER BY msisdn, public_ip", (case_id,))
    pc = cites_for(conn, "ipdr", [r["cid"] for r in ip])
    for r in ip:
        edges.append({"source": node("PHONE", r["msisdn"]), "target": node("IP", r["public_ip"]), "kind": "USES_IP",
                      "weight": r["n"], "label": f"{r['n']} sessions", "cite": pc[r["cid"]]})
    for r in q(conn, "SELECT msisdn, name, address FROM caf WHERE case_id=%s", (case_id,)):
        node("PHONE", r["msisdn"], name=r["name"], district=district_of(r["address"]))
    tx, stmt = _edges(conn, case_id)
    agg: dict[tuple, dict] = {}
    for e in tx:
        a = agg.setdefault((e["src"], e["dst"]), {"amount": 0, "n": 0, "cite": e["cite"]})
        a["amount"] += e["amount"]; a["n"] += 1
    for (s, d), a in agg.items():
        edges.append({"source": node("ACCOUNT", s, bank=stmt.get(s, {}).get("bank"), holder=stmt.get(s, {}).get("holder"),
                                     has_statement=s in stmt),
                      "target": node("ACCOUNT", d, bank=stmt.get(d, {}).get("bank"), holder=stmt.get(d, {}).get("holder"),
                                     has_statement=d in stmt),
                      "kind": "TXN", "weight": a["n"], "amount": money(a["amount"]), "label": f"₹{money(a['amount'])}", "cite": a["cite"]})
    matches = _match_rows(conn, _ident_matches(conn, case_id))
    for m in matches:  # shape the frontend reads: other_case {id, crime_no}, citations
        m["other_case"] = {"id": m["other_case_id"], "crime_no": m["other_crime_no"],
                           "station": m["other_station"], "district": m["other_district"]}
        m["citations"] = m["_cites"]
    for m in matches:
        nid = f"{m['kind']}:{m['value']}"
        if nid in nodes:
            nodes[nid].setdefault("shared_with", []).append(m["other_crime_no"])
    return {"nodes": list(nodes.values()), "edges": edges, "matches": matches}


# ----------------------------------------------------------------------------- case metadata
@tool("case_info", "Case metadata from the case record: crime number, police station, district, incident date, description (case "
      "title), status, when it was opened and by whom.", {}, [])
def case_info(conn, case_id, **_):
    c = conn.execute("""SELECT c.*, u.full_name AS creator FROM cases c LEFT JOIN users u ON u.id=c.created_by WHERE c.id=%s""", (case_id,)).fetchone()
    if not c:
        return make_result("case_info", {}, {"found": False}, [])
    cite = {"table": "cases", "row_id": c["id"], "file": f"case record {c['crime_no']}", "sheet": None, "row_no": None, "page_no": None}
    desc = c["description"] or ""
    summary = {"found": True, "crime_no": c["crime_no"], "station": c["station"], "district": c["district"],
               "incident_date": c["incident_date"].isoformat() if c["incident_date"] else None, "description": desc or None,
               "status": c["status"],
               "opened_by": c["creator"], "_cite": cite}
    import re
    amounts = [x for tok in re.findall(r"\d[\d,]*(?:\.\d+)?", desc) for x in (tok.rstrip(",."), tok.replace(",", "").rstrip("."))]
    return make_result("case_info", {}, summary, [{"field": "case", "_cite": cite}], extra_facts=amounts)
