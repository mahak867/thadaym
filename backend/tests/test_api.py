"""API smoke tests, rows endpoint safety, evidence pack, anonymised export, admin."""
import csv
import hashlib
import importlib
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from c_fixtures import *  # noqa: F401,F403
from c_fixtures import add_evidence, audit_rows, login, new_case

PHONE_A, PHONE_B = "9876543210", "9123456780"
ACCOUNT, HOLDER, ADDRESS, VPA = "6012345678", "Ramesh Kumar Senthil", "12 Gandhi Road, Coimbatore 641001", "ramesh@oksbi"


def available(module: str, name: str) -> bool:
    try:
        return hasattr(importlib.import_module(module), name)
    except ImportError:
        return False


def seed_rows(conn, case) -> dict:
    """One row in each parsed table for the case, with PII-looking values."""
    f = case["evidence"][0]["id"]
    cid = case["id"]
    ids = {}
    ids["cdr"] = conn.execute(
        "INSERT INTO cdr (case_id,file_id,sheet,row_no,target_no,other_no,call_type,start_ts,duration_s,imei,imsi,"
        "tower_addr,lat,lon,operator) VALUES (%s,%s,'Sheet1',2,%s,%s,'MO','2026-03-14 02:10:00',60,"
        "'356938035643809','404450123456789',%s,11.0,77.0,'Airtel') RETURNING id",
        (cid, f, PHONE_A, PHONE_B, ADDRESS)).fetchone()["id"]
    ids["ipdr"] = conn.execute(
        "INSERT INTO ipdr (case_id,file_id,row_no,msisdn,src_ip,public_ip,dst_ip,start_ts) "
        "VALUES (%s,%s,3,%s,'10.1.2.3','49.37.1.2','8.8.8.8','2026-03-14 02:10:00') RETURNING id",
        (cid, f, PHONE_A)).fetchone()["id"]
    ids["caf"] = conn.execute(
        "INSERT INTO caf (case_id,file_id,row_no,msisdn,name,father_or_spouse,dob,address,id_type,id_number,iccid) "
        "VALUES (%s,%s,4,%s,%s,'Senthil Kumar','1985-06-01',%s,'AADHAAR','123412341234','8991000000000001') "
        "RETURNING id", (cid, f, PHONE_A, HOLDER, ADDRESS)).fetchone()["id"]
    ids["bank_txn"] = conn.execute(
        "INSERT INTO bank_txn (case_id,file_id,row_no,page_no,bank,account_no,holder_name,txn_ts,narration,debit,"
        "counterparty,utr_or_ref,mode) VALUES (%s,%s,5,1,'SBI',%s,%s,'2026-03-14 11:00:00',"
        "'UPI/ramesh@oksbi/9876543210',49000,%s,'UTR998877','UPI') RETURNING id",
        (cid, f, ACCOUNT, HOLDER, VPA)).fetchone()["id"]
    conn.commit()
    return ids


# ----------------------------------------------------------------------------- smoke
def test_health_is_public(app_client):
    assert app_client.get("/api/system/health").json() == {"status": "ok", "db": True}


def test_eval_404_then_200(app_client, io_h, tmp_path, monkeypatch):
    import thadayam.api as api

    monkeypatch.setattr(api, "EVAL_PATH", tmp_path / "missing.json")
    assert app_client.get("/api/system/eval", headers=io_h).status_code == 404
    p = tmp_path / "latest.json"
    p.write_text(json.dumps({"accuracy": 0.9, "n": 10}))
    monkeypatch.setattr(api, "EVAL_PATH", p)
    assert app_client.get("/api/system/eval", headers=io_h).json()["accuracy"] == 0.9


def test_system_model_503_until_module_present(app_client, io_h):
    r = app_client.get("/api/system/model", headers=io_h)
    if available("thadayam.agent.llm", "LLMClient"):
        assert r.status_code == 200 and "sha256" in r.json()
    else:
        assert r.status_code == 503 and r.json() == {"detail": "module not available"}


LAZY = [
    ("post", "/scan", None, "thadayam.intake", "scan"),
    ("patch", "/files/{fid}", {"record_type": "CDR"}, "thadayam.intake", "set_record_type"),
    ("post", "/parse", {"file_ids": ["{fid}"]}, "thadayam.intake", "parse"),
    ("post", "/chat", {"question": "who called most?"}, "thadayam.agent", "answer"),
    ("post", "/legal", {"question": "which sections?"}, "thadayam.agent", "legal"),
    ("get", "/suggestions", None, "thadayam.agent", "suggestions"),
    ("get", "/links", None, "thadayam.analysis", "links"),
    ("get", "/money-trail?account=1", None, "thadayam.analysis", "money_trail"),
    ("get", "/towers?number=9876543210", None, "thadayam.analysis", "tower_path"),
]


@pytest.mark.parametrize("method,suffix,body,module,name", LAZY)
def test_unavailable_modules_give_503(app_client, io_h, case, method, suffix, body, module, name):
    if available(module, name):
        pytest.skip(f"{module}.{name} is integrated; 503 path not applicable")
    fid = case["evidence"][0]["id"]
    url = f"/api/cases/{case['id']}" + suffix.format(fid=fid)
    kw = {}
    if body is not None:
        kw["json"] = json.loads(json.dumps(body).replace('"{fid}"', str(fid)))
    r = getattr(app_client, method)(url, headers=io_h, **kw)
    assert r.status_code == 503 and r.json() == {"detail": "module not available"}


def test_lazy_routes_call_module_with_contract_signature(app_client, io_h, case, monkeypatch):
    """Stub the contract functions and check the call shape and result passthrough."""
    import sys
    import types

    calls = {}
    intake = types.ModuleType("thadayam.intake")
    intake.scan = lambda conn, case_id, user: calls.setdefault("scan", (case_id, user["username"])) and [{"id": 1}]
    intake.set_record_type = lambda conn, cid, fid, rt, user: {"id": fid, "record_type": rt}
    intake.parse = lambda conn, cid, fids, user: [{"file_id": f, "rows_read": 5} for f in fids]
    agent = types.ModuleType("thadayam.agent")
    agent.answer = lambda conn, cid, user, q: {"id": 1, "content": "echo " + q, "citations": []}
    agent.suggestions = lambda conn, cid: [{"text": "t"}]
    analysis = types.ModuleType("thadayam.analysis")
    analysis.links = lambda conn, cid: {"nodes": [], "edges": [], "matches": []}
    analysis.money_trail = lambda conn, cid, account=None, start_ts=None: {"nodes": [account], "edges": [start_ts]}
    analysis.tower_path = lambda conn, cid, number: [number]
    for m in (intake, agent, analysis):
        monkeypatch.setitem(sys.modules, m.__name__, m)
    base, fid = f"/api/cases/{case['id']}", case["evidence"][0]["id"]
    assert app_client.post(base + "/scan", headers=io_h).json() == [{"id": 1}]
    assert calls["scan"] == (case["id"], "io.kumar")
    assert app_client.patch(f"{base}/files/{fid}", headers=io_h, json={"record_type": "BANK"}).json()["record_type"] == "BANK"
    assert app_client.patch(f"{base}/files/{fid}", headers=io_h, json={"record_type": "BOGUS"}).status_code == 422
    assert app_client.post(base + "/parse", headers=io_h, json={"file_ids": [fid]}).json()[0]["file_id"] == fid
    assert app_client.post(base + "/parse", headers=io_h, json={"file_ids": [fid + 9999]}).status_code == 404
    assert app_client.post(base + "/parse", headers=io_h, json={"file_ids": []}).status_code == 422
    assert app_client.post(base + "/chat", headers=io_h, json={"question": "hi"}).json()["content"] == "echo hi"
    assert app_client.get(base + "/suggestions", headers=io_h).json() == [{"text": "t"}]
    assert app_client.get(base + "/links", headers=io_h).json()["nodes"] == []
    mt = app_client.get(base + "/money-trail?account=ACC&start_ts=2026-03-14T10:00:00", headers=io_h).json()
    assert mt == {"nodes": ["ACC"], "edges": ["2026-03-14T10:00:00"]}
    assert app_client.get(base + "/money-trail?start_ts=garbage", headers=io_h).status_code == 422
    assert app_client.get(base + "/towers", headers=io_h).status_code == 422
    assert app_client.get(base + "/towers?number=98", headers=io_h).json() == ["98"]


def test_unknown_case_404_on_case_routes(app_client, io_h):
    for url in ("/api/cases/99999/chat", "/api/cases/99999/documents", "/api/cases/99999/rows/cdr/1"):
        assert app_client.get(url, headers=io_h).status_code == 404
    assert app_client.post("/api/cases/99999/evidence-pack", headers=io_h).status_code == 404


def test_chat_history_endpoint(app_client, io_h, case, dbconn):
    dbconn.execute("INSERT INTO chat_messages (case_id,role,lang,content) VALUES (%s,'user','en','q1')", (case["id"],))
    dbconn.execute("INSERT INTO chat_messages (case_id,role,lang,content,citations) VALUES "
                   "(%s,'assistant','en','a1','[{\"table\":\"cdr\",\"row_id\":1}]')", (case["id"],))
    dbconn.commit()
    msgs = app_client.get(f"/api/cases/{case['id']}/chat", headers=io_h).json()
    assert [m["content"] for m in msgs] == ["q1", "a1"] and msgs[1]["citations"][0]["table"] == "cdr"


# ----------------------------------------------------------------------------- rows endpoint
def test_row_endpoint_returns_row_and_citation(app_client, io_h, case, dbconn):
    ids = seed_rows(dbconn, case)
    for table, rid in ids.items():
        r = app_client.get(f"/api/cases/{case['id']}/rows/{table}/{rid}", headers=io_h)
        assert r.status_code == 200, (table, r.text)
        d = r.json()
        assert d["row"]["id"] == rid
        cit = d["citation"]
        assert cit["table"] == table and cit["row_id"] == rid
        assert cit["file"] == "airtel_cdr.csv" and cit["file_sha256"] == case["evidence"][0]["sha256"]
        assert "_file" not in d["row"]
    assert app_client.get(f"/api/cases/{case['id']}/rows/cdr/{ids['cdr']}", headers=io_h).json()["citation"]["row_no"] == 2
    assert app_client.get(f"/api/cases/{case['id']}/rows/bank_txn/{ids['bank_txn']}",
                          headers=io_h).json()["citation"]["page_no"] == 1


def test_row_endpoint_rejects_foreign_case_rows(app_client, io_h, case, dbconn, tmp_path):
    ids = seed_rows(dbconn, case)
    other_folder = tmp_path / "other"
    other_folder.mkdir()
    other = new_case(app_client, io_h, other_folder)
    for table, rid in ids.items():
        assert app_client.get(f"/api/cases/{other['id']}/rows/{table}/{rid}", headers=io_h).status_code == 404


def test_row_endpoint_table_whitelist_and_injection(app_client, io_h, case, dbconn):
    ids = seed_rows(dbconn, case)
    base = f"/api/cases/{case['id']}/rows"
    for bad in ("users", "sessions", "audit_log", "cases", "evidence_files", "pg_catalog.pg_user",
                "cdr;DROP TABLE cdr", "cdr%20WHERE%201=1", "cdr--", "CDR", "../users"):
        r = app_client.get(f"{base}/{bad}/1", headers=io_h)
        assert r.status_code in (404, 422), (bad, r.status_code)
    for bad_id in ("1 OR 1=1", "1;DROP TABLE cdr", "abc", "-1"):
        r = app_client.get(f"{base}/cdr/{bad_id}", headers=io_h)
        assert r.status_code in (404, 422), (bad_id, r.status_code)
    assert dbconn.execute("SELECT count(*) AS n FROM cdr WHERE case_id=%s", (case["id"],)).fetchone()["n"] == 1
    assert app_client.get(f"{base}/cdr/{ids['cdr']}", headers=io_h).status_code == 200


def test_rejected_rows_endpoint(app_client, io_h, case, dbconn, tmp_path):
    fid = case["evidence"][0]["id"]
    dbconn.execute("INSERT INTO rejected_rows (file_id,sheet,row_no,raw,reason) VALUES (%s,'S',9,'bad,,row','bad date')",
                   (fid,))
    dbconn.commit()
    r = app_client.get(f"/api/cases/{case['id']}/files/{fid}/rejected", headers=io_h)
    assert r.status_code == 200 and r.json()[0]["reason"] == "bad date" and r.json()[0]["row_no"] == 9
    other_folder = tmp_path / "o2"
    other_folder.mkdir()
    other = new_case(app_client, io_h, other_folder)
    assert app_client.get(f"/api/cases/{other['id']}/files/{fid}/rejected", headers=io_h).status_code == 404


# ----------------------------------------------------------------------------- evidence pack
def test_evidence_pack_contents(app_client, io_h, case, dbconn):
    from thadayam.docs import generate  # noqa: F401

    r = app_client.post(f"/api/cases/{case['id']}/evidence-pack", headers=io_h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert hashlib.sha256(r.content).hexdigest() == r.headers["x-evidence-pack-sha256"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "manifest.json" in names and "manifest.pdf" in names
    assert any(n.startswith("s63_part_a/") and n.endswith(".docx") for n in names)
    assert any(n.startswith("s63_part_a/") and n.endswith(".pdf") for n in names)
    m = json.loads(z.read("manifest.json"))
    assert m["case"]["crime_no"] == case["crime_no"] and m["disclaimer"].startswith("This document is a processed")
    got = {f["name"]: f for f in m["evidence_files"]}
    for ev in case["evidence"]:
        f = got[ev["rel_path"]]
        assert f["sha256"] == ev["sha256"] and f["size_bytes"] == ev["size"] and f["first_read_at"]
    assert m["audit_chain_verification"]["ok"] is True and m["audit_chain_verification"]["checked"] > 0
    assert m["generated_documents"] and m["generated_documents"][-1]["title"] == "S63 Part A certificate"
    assert all(len(h) == 64 for d in m["generated_documents"] for h in d["sha256"].values())
    # the manifest PDF names every file and hash
    import pdfplumber

    with pdfplumber.open(io.BytesIO(z.read("manifest.pdf"))) as pdf:
        text = " ".join(" ".join((p.extract_text() or "").split()) for p in pdf.pages).replace(" ", "")
    for ev in case["evidence"]:
        assert ev["rel_path"] in text and ev["sha256"] in text
    # S.63 certificate inside the pack lists each record
    from thadayam.docs import docx_text

    cert = z.read(next(n for n in names if n.endswith(".docx")))
    p = Path(case["folder"]) / "_cert_check.docx"
    p.write_bytes(cert)
    try:
        ct = docx_text(p)
    finally:
        p.unlink()
    assert all(ev["sha256"] in ct for ev in case["evidence"])
    # saved in the output folder (excluded from scans), logged, and originals untouched
    saved = list((case["folder"] / "_thadayam_output" / "_evidence_pack").glob("*.zip"))
    assert len(saved) == 1
    ex = audit_rows(dbconn, "EXPORT", case_id=case["id"])
    assert ex and ex[-1]["detail"]["kind"] == "evidence_pack" and ex[-1]["detail"]["sha256"] == r.headers["x-evidence-pack-sha256"]
    for ev in case["evidence"]:
        assert hashlib.sha256((case["folder"] / ev["rel_path"]).read_bytes()).hexdigest() == ev["sha256"]


# ----------------------------------------------------------------------------- anonymised export
def test_anonymised_export_admin_only(app_client, io_h, case):
    assert app_client.post(f"/api/admin/cases/{case['id']}/anonymised-export", headers=io_h).status_code == 403
    assert app_client.post(f"/api/admin/cases/{case['id']}/anonymised-export").status_code == 401


def test_anonymised_export_has_no_originals_and_is_consistent(app_client, admin_h, case, dbconn):
    seed_rows(dbconn, case)
    r = app_client.post(f"/api/admin/cases/{case['id']}/anonymised-export", headers=admin_h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert {"cdr.csv", "ipdr.csv", "caf.csv", "bank_txn.csv", "README.txt"} <= set(z.namelist())
    blob = "\n".join(z.read(n).decode() for n in z.namelist())
    for secret in (PHONE_A, PHONE_B, ACCOUNT, HOLDER, "Ramesh", "Gandhi Road", VPA, "356938035643809",
                   "404450123456789", "123412341234", "8991000000000001", "UTR998877", "49.37.1.2", "10.1.2.3",
                   "Senthil", "oksbi"):
        assert secret not in blob, secret
    assert not re.search(r"(?<!\d)[6-9]\d{9}(?!\d)", blob)
    cdr = list(csv.DictReader(io.StringIO(z.read("cdr.csv").decode())))
    caf = list(csv.DictReader(io.StringIO(z.read("caf.csv").decode())))
    ipdr = list(csv.DictReader(io.StringIO(z.read("ipdr.csv").decode())))
    bank = list(csv.DictReader(io.StringIO(z.read("bank_txn.csv").decode())))
    assert len(cdr) == len(caf) == len(ipdr) == len(bank) == 1
    # the same phone gets the same pseudonym across tables
    assert cdr[0]["target_no"] == caf[0]["msisdn"] == ipdr[0]["msisdn"] and cdr[0]["target_no"].startswith("PH-")
    assert cdr[0]["target_no"] != cdr[0]["other_no"]
    assert bank[0]["narration"] == "[REDACTED]" and bank[0]["debit"] == "49000.00"
    assert caf[0]["dob"] == "1985"
    # analytic values are kept
    assert cdr[0]["start_ts"] == "2026-03-14 02:10:00" and cdr[0]["call_type"] == "MO"
    ex = audit_rows(dbconn, "EXPORT_ANONYMISED", case_id=case["id"])
    assert ex and ex[-1]["detail"]["rows"]["cdr"] == 1 and ex[-1]["username"] == "admin"


def test_anonymised_key_is_per_export(app_client, admin_h, case, dbconn):
    seed_rows(dbconn, case)
    outs = []
    for _ in range(2):
        z = zipfile.ZipFile(io.BytesIO(app_client.post(f"/api/admin/cases/{case['id']}/anonymised-export",
                                                       headers=admin_h).content))
        outs.append(list(csv.DictReader(io.StringIO(z.read("cdr.csv").decode())))[0]["target_no"])
    assert outs[0] != outs[1]  # keys are random and never stored


def test_pseudonymiser_is_consistent_and_normalises():
    from thadayam.export import Pseudonymiser

    p = Pseudonymiser()
    assert p("PHONE", "9876543210") == p("PHONE", " 9876543210 ")
    assert p("NAME", "A B") == p("NAME", "a  b")
    assert p("PHONE", "9876543210") != p("PHONE", "9876543211")
    assert p("PHONE", None) == "" and p.counterparty("a@upi").startswith("UP-") and p.counterparty("123456789012").startswith("AC-")
    assert Pseudonymiser()("PHONE", "9876543210") != p("PHONE", "9876543210")


# ----------------------------------------------------------------------------- admin
def test_admin_create_user_and_login(app_client, admin_h, dbconn):
    r = app_client.post("/api/admin/users", headers=admin_h,
                        json={"username": "io.test2", "password": "StrongPass#1", "role": "IO", "full_name": "SI Test"})
    assert r.status_code == 201 and "password_hash" not in r.json()
    assert dbconn.execute("SELECT password_hash FROM users WHERE username='io.test2'").fetchone()["password_hash"].startswith("$2")
    assert login(app_client, "io.test2", "StrongPass#1")["user"]["role"] == "IO"
    dup = app_client.post("/api/admin/users", headers=admin_h, json={"username": "io.test2", "password": "StrongPass#1", "role": "IO"})
    assert dup.status_code == 409
    assert app_client.post("/api/admin/users", headers=admin_h, json={"username": "z", "password": "short", "role": "IO"}).status_code == 422
    assert app_client.post("/api/admin/users", headers=admin_h, json={"username": "z9", "password": "longenough", "role": "ROOT"}).status_code == 422
    users = app_client.get("/api/admin/users", headers=admin_h).json()
    assert {"io.kumar", "admin", "io.test2"} <= {u["username"] for u in users} and all("password_hash" not in u for u in users)
    assert audit_rows(dbconn, "USER_CREATE", username="admin")


def test_admin_audit_listing_filter_verify_export(app_client, admin_h, io_h, case):
    r = app_client.get("/api/admin/audit?limit=5&offset=0", headers=admin_h)
    assert r.status_code == 200 and len(r.json()) == 5 and int(r.headers["x-total-count"]) >= 5
    ids = [x["id"] for x in r.json()]
    assert ids == sorted(ids, reverse=True)
    only = app_client.get("/api/admin/audit?action=CASE_CREATE&limit=1000", headers=admin_h).json()
    assert only and {x["action"] for x in only} == {"CASE_CREATE"}
    assert set(only[0]) >= {"ts", "username", "computer_name", "action", "case_id", "detail"}
    assert app_client.get("/api/admin/audit?limit=0", headers=admin_h).status_code == 422
    v = app_client.get("/api/admin/audit/verify", headers=admin_h).json()
    assert v["ok"] is True and v["checked"] > 0
    e = app_client.get("/api/admin/audit/export", headers=admin_h)
    assert e.status_code == 200 and e.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(e.text)))
    assert rows[0][:6] == ["id", "ts", "user_id", "username", "computer_name", "action"] and len(rows) > 5


def test_audit_export_neutralises_csv_injection(app_client, admin_h, dbconn):
    from thadayam import audit

    audit.log(dbconn, "LOGIN_FAILED", user={"id": None, "username": "=HYPERLINK(\"http://x\")"}, detail={})
    dbconn.commit()
    text = app_client.get("/api/admin/audit/export", headers=admin_h).text
    assert "'=HYPERLINK" in text and ",=HYPERLINK" not in text


def test_audit_is_append_only_for_everyone(dbconn):
    import psycopg

    for sql in ("UPDATE audit_log SET action='X'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(psycopg.Error):
            dbconn.execute(sql)
        dbconn.rollback()


def test_every_action_is_audited_end_to_end(app_client, io_h, admin_h, case, dbconn, tpl_id=None):
    """Create/open/doc/pack/export each leave an entry with user, computer name and case id."""
    app_client.get(f"/api/cases/{case['id']}", headers=io_h)
    tid = dbconn.execute("SELECT id FROM templates WHERE name='Email draft to nodal officer'").fetchone()["id"]
    app_client.post(f"/api/cases/{case['id']}/documents", headers=io_h,
                    json={"template_id": tid, "title": "E", "fields": {
                        "to_email": "a@b.in", "nodal_officer_name": "N", "operator_name": "O", "numbers": "1",
                        "period_from": "a", "period_to": "b"}})
    app_client.post(f"/api/cases/{case['id']}/evidence-pack", headers=io_h)
    app_client.post(f"/api/admin/cases/{case['id']}/anonymised-export", headers=admin_h)
    dbconn.commit()
    rows = dbconn.execute("SELECT action, username, computer_name FROM audit_log WHERE case_id=%s", (case["id"],)).fetchall()
    actions = {r["action"] for r in rows}
    assert {"CASE_CREATE", "FOLDER_ASSIGN", "CASE_OPEN", "DOC_GENERATE", "EXPORT", "EXPORT_ANONYMISED"} <= actions
    assert all(r["username"] and r["computer_name"] for r in rows)


# ----------------------------------------------------------------------------- hardening
def test_cors_allows_only_vite_dev_origins(app_client):
    ok = app_client.options("/api/cases", headers={"Origin": "http://localhost:5173",
                                                   "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    ok2 = app_client.options("/api/cases", headers={"Origin": "http://127.0.0.1:5173",
                                                    "Access-Control-Request-Method": "GET"})
    assert ok2.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    bad = app_client.options("/api/cases", headers={"Origin": "http://evil.example",
                                                    "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_foreign_host_header_refused(app_client):
    assert app_client.get("/api/system/health", headers={"Host": "evil.example"}).status_code == 400


def test_main_binds_loopback_without_access_log(monkeypatch):
    from thadayam import main

    monkeypatch.setenv("THADAYAM_PORT", "9123")
    srv = main.make_server()
    assert srv.config.host == "127.0.0.1" and srv.config.port == 9123 and srv.config.access_log is False


def test_spa_static_serving(c_db, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import thadayam.api as api

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>THADAYAM-SPA</html>")
    (dist / "assets" / "a.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("top secret")
    monkeypatch.setattr(api, "DIST_DIR", dist)
    with TestClient(api.create_app(run_startup=False)) as c:
        assert "THADAYAM-SPA" in c.get("/").text
        assert "THADAYAM-SPA" in c.get("/cases/12/chat").text  # SPA fallback
        assert c.get("/assets/a.js").text == "console.log(1)"
        assert c.get("/api/unknown").status_code == 404
        assert "top secret" not in c.get("/..%2fsecret.txt").text
        assert c.get("/api/system/health").json()["status"] == "ok"


def test_seed_is_idempotent_and_does_not_reset_passwords(dbconn):
    from thadayam.seed import seed

    before = dbconn.execute("SELECT count(*) AS n FROM templates").fetchone()["n"]
    users = dbconn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    h = dbconn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()["password_hash"]
    seed(dbconn)
    seed(dbconn)
    dbconn.commit()
    assert dbconn.execute("SELECT count(*) AS n FROM templates").fetchone()["n"] == before
    assert dbconn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == users
    assert dbconn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()["password_hash"] == h
    st = dict(dbconn.execute("SELECT key, value FROM settings").fetchall() and
              [(r["key"], r["value"]) for r in dbconn.execute("SELECT key, value FROM settings").fetchall()])
    assert st["inactivity_minutes"] == "30" and "txn_call_window_minutes" in st and "rapid_out_minutes" in st


def test_provisions_reference_shape():
    p = json.loads((Path(__file__).resolve().parents[1] / "thadayam" / "legal" / "provisions.json").read_text("utf-8"))
    assert "advisory" in p["note"].lower() and "Legal Cell" in p["note"]
    items = p["provisions"]
    assert len(items) >= 20
    for it in items:
        assert set(it) == {"act", "section", "title", "summary_en", "summary_ta", "applies_when"}
        assert all(isinstance(v, str) and v.strip() for v in it.values())
        assert re.search(r"[஀-௿]", it["summary_ta"])
    have = {(i["act"], i["section"]) for i in items}
    for must in [("BNS 2023", "318"), ("BNS 2023", "319"), ("BNS 2023", "316"), ("BNS 2023", "61"), ("BNS 2023", "111"),
                 ("BNS 2023", "336"), ("BNS 2023", "338"), ("BNS 2023", "340"), ("IT Act 2000", "66C"),
                 ("IT Act 2000", "66D"), ("IT Act 2000", "43"), ("IT Act 2000", "66"), ("PMLA 2002", "3"),
                 ("PMLA 2002", "4"), ("BNSS 2023", "94"), ("BNSS 2023", "106"), ("BNSS 2023", "107"),
                 ("BSA 2023", "63")]:
        assert must in have, must
    assert len(have) == len(items)  # no duplicates


def test_provisions_endpoint_io_only(app_client, io_h, admin_h):
    assert app_client.get("/api/legal/provisions", headers=io_h).json()["provisions"]
    assert app_client.get("/api/legal/provisions", headers=admin_h).status_code == 403
