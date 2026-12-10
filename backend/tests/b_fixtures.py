"""Synthetic demo data for module B tests, inserted directly into the tables.

Mirrors the CONTRACTS demo scenario (case A: Coimbatore investment fraud, case B: Tiruppur task scam) and emits a
``ground_truth`` dict in the schema module A's generator will write, so the eval harness can be exercised now.

Use ``get_demo()`` (a process-wide singleton, test database ``thadayam_test_b``) or the pytest fixtures ``demo``/``conn``.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import random
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg.rows import dict_row

ADMIN_DSN = os.environ.get("THADAYAM_ADMIN_DSN", "host=/tmp port=5433 dbname=postgres user=postgres")
TEST_DB = "thadayam_test_b"
TEST_DSN = f"host=/tmp port=5433 dbname={TEST_DB} user=postgres"
os.environ["THADAYAM_DSN"] = TEST_DSN  # before thadayam.db is imported

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

S, S2, H = "9840011122", "9710022233", "9600033344"
TOP = [("9444400001", 41), ("9444400002", 33), ("9444400003", 27), ("9444400004", 19), ("9444400005", 14)]
NIGHT_PARTNERS = [("9444400101", 6), ("9444400102", 6), ("9444400103", 5)]
IMEI_Y1, IMEI_Y2, IMEI_S2 = "353012345678901", "353012345678902", "867530012345678"
IMEI_X = "358240051111110"
ACC = {"V": "30412345678", "A1": "6123456789012", "B1": "145601000012345", "B2": "5678901234567", "C1": "9988776655443"}
BANKS = {"V": "SBI", "A1": "Indian Bank", "B1": "IOB", "B2": "Canara Bank"}
HOLDERS = {"V": "Meenakshi Sundaram", "A1": "Selvam Traders", "B1": "Kumar Enterprises", "B2": "Anbu Stores"}
SHARED_IP = "49.205.88.17"
TRANSFERS = [  # (txn_ts, amount, minutes S called H before, B1 delay, B2 delay)
    ("2026-02-10 11:05:00", 700000, 3, 7, 14), ("2026-02-12 14:20:00", 650000, 2, 9, 18),
    ("2026-02-14 10:40:00", 600000, None, 11, 15), ("2026-02-17 16:15:00", 650000, 5, 6, 17),
    ("2026-02-20 12:30:00", 600000, None, 12, 19), ("2026-02-24 09:50:00", 600000, 4, 8, 16),
]
TOWERS_CBE = [("CBE-1001", "Gandhipuram Tower, Cross Cut Rd, Coimbatore"), ("CBE-1002", "RS Puram Tower, Coimbatore"),
              ("CBE-1003", "Peelamedu Tower, Avinashi Rd, Coimbatore")]
TOWERS_MDU = [("MDU-2001", "Anna Nagar Tower, Madurai")]
CAF_ADDRESS = "12, Bharathi Street, Anna Nagar, Madurai 625020"


def _t(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


class Demo:
    """Handles to what was inserted, for exact-value assertions."""

    def __init__(self) -> None:
        self.case_a = self.case_b = self.user_id = None
        self.gt: dict = {}
        self.cdr: list[dict] = []  # python mirror of case A cdr rows
        self.txns: list[dict] = []
        self.files: dict[str, int] = {}


class _Writer:
    def __init__(self, conn, case_id: int, demo: Demo, prefix: str):
        self.conn, self.case_id, self.demo, self.prefix = conn, case_id, demo, prefix
        self.rown: dict[int, int] = {}

    def file(self, rel: str, kind: str, rtype: str, layout: str) -> int:
        rel = f"{self.prefix}/{rel}"
        row = self.conn.execute(
            """INSERT INTO evidence_files (case_id, rel_path, size_bytes, sha256, file_kind, record_type, layout, status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,'PARSED') RETURNING id""",
            (self.case_id, rel, 1000, hashlib.sha256(rel.encode()).hexdigest(), kind, rtype, layout)).fetchone()
        self.demo.files[rel] = row["id"]
        return row["id"]

    def n(self, fid: int) -> int:
        self.rown[fid] = self.rown.get(fid, 1) + 1
        return self.rown[fid]

    def cdr(self, fid, target, other, typ, ts, dur, imei, imsi, tower, op, fwd=None, mirror=True):
        cell, addr = tower if tower else (None, None)
        row = {"target": target, "other": other, "type": typ, "ts": ts, "dur": dur, "imei": imei, "imsi": imsi,
               "cell": cell, "addr": addr, "fwd": fwd, "op": op}
        self.conn.execute(
            """INSERT INTO cdr (case_id,file_id,sheet,row_no,target_no,other_no,call_type,start_ts,duration_s,imei,imsi,cell_id,tower_addr,fwd_to,operator)
               VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (self.case_id, fid, self.n(fid), target, other, typ, ts, dur, imei, imsi, cell, addr, fwd, op))
        if mirror and self.prefix == "A":
            self.demo.cdr.append(row)

    def txn(self, fid, acct, bank, holder, ts, debit, credit, cp, ref, mode, bal, narr=""):
        self.conn.execute(
            """INSERT INTO bank_txn (case_id,file_id,sheet,row_no,bank,account_no,holder_name,txn_ts,has_time,narration,debit,credit,balance,counterparty,utr_or_ref,mode)
               VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,TRUE,%s,%s,%s,%s,%s,%s,%s)""",
            (self.case_id, fid, self.n(fid), bank, acct, holder, ts, narr, Decimal(debit), Decimal(credit), bal, cp, ref, mode))
        if self.prefix == "A":
            self.demo.txns.append({"acct": acct, "ts": ts, "debit": Decimal(debit), "credit": Decimal(credit), "cp": cp,
                                   "ref": ref, "mode": mode})


def _rebuild_identifiers(conn) -> None:
    """Stand-in for module A's identifiers.rebuild()."""
    stmts = [
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'PHONE',target_no,'cdr',id,file_id FROM cdr ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'PHONE',other_no,'cdr',id,file_id FROM cdr WHERE other_no ~ '^[6-9][0-9]{9}$' ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'IMEI',imei,'cdr',id,file_id FROM cdr WHERE imei IS NOT NULL ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'ACCOUNT',account_no,'bank_txn',id,file_id FROM bank_txn ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'ACCOUNT',counterparty,'bank_txn',id,file_id FROM bank_txn WHERE counterparty ~ '^[0-9]{9,18}$' ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'IP',public_ip,'ipdr',id,file_id FROM ipdr WHERE public_ip IS NOT NULL ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'IP',dst_ip,'ipdr',id,file_id FROM ipdr WHERE dst_ip IS NOT NULL ON CONFLICT DO NOTHING",
        "INSERT INTO identifiers (case_id,kind,value,src_table,src_row_id,file_id) SELECT case_id,'PHONE',msisdn,'caf',id,file_id FROM caf ON CONFLICT DO NOTHING",
    ]
    for s in stmts:
        conn.execute(s)


def build_demo(conn) -> Demo:
    """Insert cases A and B. Deterministic (seed 7)."""
    rng = random.Random(7)
    d = Demo()
    d.user_id = conn.execute("INSERT INTO users (username,password_hash,role,full_name) VALUES ('io_test','x','IO','Test IO') RETURNING id").fetchone()["id"]
    ca = conn.execute("""INSERT INTO cases (crime_no,incident_date,station,district,description,folder_path)
        VALUES ('CCW/CBE/2026/0451','2026-02-24','Cyber Crime Wing Coimbatore','Coimbatore','Investment fraud','/tmp/thadayam_fixture/A') RETURNING id""").fetchone()["id"]
    cb = conn.execute("""INSERT INTO cases (crime_no,incident_date,station,district,description,folder_path)
        VALUES ('CCW/TPR/2026/0112','2026-03-01','Cyber Crime Wing Tiruppur','Tiruppur','Task scam','/tmp/thadayam_fixture/B') RETURNING id""").fetchone()["id"]
    d.case_a, d.case_b = ca, cb
    A = _Writer(conn, ca, d, "A")

    # ---------------------------------------------------------------- S Airtel CDR
    f_s = A.file("cdr/S_airtel_cdr.csv", "CSV", "CDR", "airtel_cdr_v1")
    days = [date(2026, 2, 2) + timedelta(days=i) for i in range(40)]

    def day_time(day: date) -> datetime:
        return datetime(day.year, day.month, day.day, rng.randint(7, 22), rng.randint(0, 59), rng.randint(0, 59))

    def tower(day: date):
        if day in (date(2026, 2, 21), date(2026, 2, 22), date(2026, 3, 8)) and rng.random() < 0.9:
            return rng.choice(TOWERS_MDU)
        return rng.choice(TOWERS_CBE)

    def imei_for(day: date) -> str:
        return IMEI_Y1 if day < date(2026, 3, 1) else IMEI_Y2

    def s_call(peer, ts, typ=None, dur=None):
        A.cdr(f_s, S, peer, typ or rng.choice(["MO", "MT"]), ts, dur if dur is not None else rng.randint(15, 600),
              imei_for(ts.date()), "404860000000001", tower(ts.date()), "Airtel")

    for peer, n in TOP:
        for _ in range(n):
            s_call(peer, day_time(rng.choice(days)))
    for i in range(22):
        for _ in range(1 + i % 3):
            s_call(f"96000{rng.randint(10000, 99999)}", day_time(rng.choice(days)))
    for peer, n in NIGHT_PARTNERS:
        for _ in range(n):
            day = rng.choice(days)
            s_call(peer, datetime(day.year, day.month, day.day, rng.randint(1, 3), rng.randint(0, 59), rng.randint(0, 59)))
    for ts, peer in (("2026-02-05 00:59:59", "9444400201"), ("2026-02-05 01:00:00", "9444400202"),
                     ("2026-02-06 03:59:59", "9444400203"), ("2026-02-06 04:00:00", "9444400204"),
                     ("2026-02-20 23:40:00", "9444400205"), ("2026-02-21 00:20:00", "9444400206")):
        s_call(peer, _t(ts), "MO", 45)
    for peer in (TOP[0][0],) * 10:  # SMS must not count as contacts
        s_call(peer, day_time(rng.choice(days)), rng.choice(["SMS_MO", "SMS_MT"]), 0)
    for ts in ("2026-02-18 10:15:00", "2026-02-18 15:40:00", "2026-03-05 09:10:00", "2026-03-05 12:00:00", "2026-03-05 18:30:00"):
        A.cdr(f_s, S, "9444400301", "FWD", _t(ts), 0, IMEI_Y1 if ts < "2026-03-01" else IMEI_Y2, "404860000000001", TOWERS_CBE[0], "Airtel", fwd=S2)
    # S calls the A1 holder 2-5 minutes before four of the transfers
    d.gt_calls_before = []
    for ts, amt, mb, _, _ in TRANSFERS:
        if mb:
            tx = _t(ts)
            call = tx - timedelta(minutes=mb)
            A.cdr(f_s, S, H, "MO", call, rng.randint(60, 200), IMEI_Y1, "404860000000001", TOWERS_CBE[0], "Airtel")
            d.gt_calls_before.append({"call_ts": call.isoformat(sep=" "), "txn_ts": tx.isoformat(sep=" "), "minutes_before": mb})

    # ---------------------------------------------------------------- S2 Jio CDR
    f_s2 = A.file("cdr/S2_jio_cdr.xlsx", "XLSX", "CDR", "jio_cdr_v1")
    for i in range(30):
        day = rng.choice(days)
        peer = S if i % 6 == 0 else f"9700{rng.randint(100000, 999999)}"
        A.cdr(f_s2, S2, peer, rng.choice(["MO", "MT"]), day_time(day), rng.randint(20, 300), IMEI_S2, "405840000000002",
              rng.choice(TOWERS_CBE), "Jio")
    for ts in ("2026-02-18 10:15:00", "2026-03-05 09:10:00"):  # forwarded calls arriving on S2
        A.cdr(f_s2, S2, "9444400301", "MT", _t(ts) + timedelta(seconds=3), 60, IMEI_S2, "405840000000002", TOWERS_CBE[1], "Jio")

    # ---------------------------------------------------------------- SIM box
    f_box = A.file("cdr/simbox_cdr.csv", "CSV", "CDR", "jio_cdr_v1")
    for i in range(23):
        num = f"95000{10000 + i}"
        for _ in range(5):
            day = rng.choice(days[3:36])
            A.cdr(f_box, num, f"98{rng.randint(10000000, 99999999)}", "MO", day_time(day), rng.randint(5, 120), IMEI_X,
                  f"4058400000100{i:02d}", TOWERS_CBE[0], "Jio")

    # ---------------------------------------------------------------- CAF and IPDR
    f_caf = A.file("caf/S_caf.pdf", "PDF_TEXT", "CAF", "airtel_caf_v1")
    conn.execute("""INSERT INTO caf (case_id,file_id,sheet,row_no,page_no,msisdn,name,father_or_spouse,dob,address,id_type,id_number,iccid,imei_at_activation,activation_date,operator,circle)
        VALUES (%s,%s,NULL,NULL,1,%s,'Karthik Raja','Rajendran','1991-07-14',%s,'AADHAAR','5234 8891 4821','8991400000000123456',%s,'2025-11-03','Airtel','Tamil Nadu')""",
                 (ca, f_caf, S, CAF_ADDRESS, IMEI_Y1))
    f_ip = A.file("ipdr/S_ipdr.csv", "CSV", "IPDR", "airtel_ipdr_v1")
    pubs = [SHARED_IP] * 12 + ["106.51.77.20"] * 10 + ["117.200.33.9"] * 8
    dsts = ["142.250.77.14", "157.240.9.35", "13.107.42.14", "104.18.32.7", "172.217.31.206"]
    for i, pub in enumerate(pubs):
        st = day_time(rng.choice(days))
        conn.execute("""INSERT INTO ipdr (case_id,file_id,sheet,row_no,msisdn,src_ip,src_port,public_ip,public_port,dst_ip,dst_port,start_ts,end_ts,bytes_up,bytes_down,imei,cell_id)
            VALUES (%s,%s,NULL,%s,%s,'10.20.30.40',%s,%s,%s,%s,443,%s,%s,%s,%s,%s,'CBE-1001')""",
                     (ca, f_ip, A.n(f_ip), S, 40000 + i, pub, 50000 + i, dsts[i % 5], st, st + timedelta(minutes=rng.randint(1, 40)),
                      rng.randint(1000, 90000), rng.randint(5000, 900000), IMEI_Y1))

    # ---------------------------------------------------------------- bank statements
    f_v = A.file("bank/victim_sbi.csv", "CSV", "BANK", "sbi_csv_v1")
    f_a1 = A.file("bank/a1_indian_bank.xlsx", "XLSX", "BANK", "indianbank_xlsx_v1")
    f_b1 = A.file("bank/b1_iob.pdf", "PDF_TEXT", "BANK", "iob_pdf_v1")
    f_b2 = A.file("bank/b2_canara.csv", "CSV", "BANK", "canara_csv_v1")
    bal = {"V": Decimal("5200000.00"), "A1": Decimal("15000.00"), "B1": Decimal("8000.00"), "B2": Decimal("3000.00")}
    ev: list[tuple] = []  # (ts, key, debit, credit, cp, ref, mode, narration)
    ev.append((_t("2026-02-01 09:00:00"), "V", 0, "52340.17", "ACME PAYROLL", "NEFT0201", "NEFT", "Salary"))
    for ts, amt, note in (("2026-02-03 19:10:00", "1249.50", "BIGBASKET"), ("2026-02-05 08:05:00", "799.00", "BSNL BILL"), ("2026-02-07 20:45:00", "1249.50", "BIGBASKET")):
        ev.append((_t(ts), "V", amt, 0, note, f"UPI{ts[8:10]}{ts[11:13]}", "UPI", note))
    ev.append((_t("2026-02-08 10:00:00"), "A1", 0, "5000.00", "RAVI K", "UPI0208R", "UPI", "Received"))
    d.chain = []
    for i, (ts, amt, mb, m1, m2) in enumerate(TRANSFERS):
        t0 = _t(ts)
        ref = f"IMPS{t0:%y%m%d%H%M}{i + 1:02d}"
        mode = "IMPS" if i % 2 == 0 else "UPI"
        ev.append((t0, "V", amt, 0, ACC["A1"], ref, mode, "Transfer to A1"))
        ev.append((t0, "A1", 0, amt, ACC["V"], ref, mode, "Credit from victim"))
        d.chain.append({"from": ACC["V"], "to": ACC["A1"], "amount": amt, "ts": t0.isoformat(), "ref": ref})
        b1_amt = int(round(amt * 0.6 / 1000) * 1000)
        b2_amt = amt - b1_amt
        for key, delay, a_ in (("B1", m1, b1_amt), ("B2", m2, b2_amt)):
            t1 = t0 + timedelta(minutes=delay)
            r2 = f"IMPS{t1:%y%m%d%H%M}{key[1]}{i}"
            ev.append((t1, "A1", a_, 0, ACC[key], r2, "IMPS", f"Transfer to {key}"))
            ev.append((t1, key, 0, a_, ACC["A1"], r2, "IMPS", "Credit from A1"))
            d.chain.append({"from": ACC["A1"], "to": ACC[key], "amount": a_, "ts": t1.isoformat(), "ref": r2})
            delays = (6, 11, 16) if key == "B1" else (8, 13)
            for j, dl in enumerate(delays):
                t2 = t1 + timedelta(minutes=dl)
                r3 = f"IMPS{t2:%y%m%d%H%M}C{key[1]}{j}"
                ev.append((t2, key, 49000, 0, ACC["C1"], r3, "IMPS", "Transfer to C1"))
                d.chain.append({"from": ACC[key], "to": ACC["C1"], "amount": 49000, "ts": t2.isoformat(), "ref": r3})
            if key == "B2":
                t3 = t1 + timedelta(minutes=17)
                ev.append((t3, "B2", 20000, 0, None, f"ATM{t3:%y%m%d%H%M}", "ATM", "ATM cash withdrawal"))
    ev.sort(key=lambda e: (e[0], e[1]))
    fids = {"V": f_v, "A1": f_a1, "B1": f_b1, "B2": f_b2}
    for ts, key, debit, credit, cp, ref, mode, narr in ev:
        bal[key] = bal[key] + Decimal(credit) - Decimal(debit)
        A.txn(fids[key], ACC[key], BANKS[key], HOLDERS[key], ts, debit, credit, cp, ref, mode, bal[key], narr)

    # ---------------------------------------------------------------- case B
    B = _Writer(conn, cb, d, "B")
    T = "9790055566"
    f_bt = B.file("cdr/T_airtel_cdr.csv", "CSV", "CDR", "airtel_cdr_v1")
    for i in range(40):
        day = date(2026, 2, 15) + timedelta(days=rng.randint(0, 14))
        B.cdr(f_bt, T, f"9788{rng.randint(100000, 999999)}", rng.choice(["MO", "MT"]), datetime(day.year, day.month, day.day, rng.randint(8, 21), rng.randint(0, 59), 0),
              rng.randint(10, 300), IMEI_X if i % 4 == 0 else "866000111222333", "404860000000009", ("TPR-3001", "Palladam Rd Tower, Tiruppur"), "Airtel", mirror=False)
    f_bi = B.file("ipdr/T_ipdr.csv", "CSV", "IPDR", "airtel_ipdr_v1")
    for i, pub in enumerate([SHARED_IP, SHARED_IP, "59.92.11.4"]):
        st = datetime(2026, 2, 20 + i, 14, 0, 0)
        conn.execute("""INSERT INTO ipdr (case_id,file_id,sheet,row_no,msisdn,src_ip,src_port,public_ip,public_port,dst_ip,dst_port,start_ts,end_ts,bytes_up,bytes_down,imei,cell_id)
            VALUES (%s,%s,NULL,%s,%s,'10.1.1.5',41000,%s,52000,'34.120.5.9',443,%s,%s,1000,9000,%s,'TPR-3001')""",
                     (cb, f_bi, B.n(f_bi), T, pub, st, st + timedelta(minutes=9), IMEI_X))
    f_bb = B.file("bank/victim2_union.csv", "CSV", "BANK", "union_csv_v1")
    V2 = "40012345678901"
    B.txn(f_bb, V2, "Union Bank", "Gopal R", _t("2026-02-26 15:30:00"), "12500.00", 0, ACC["B1"], "UPI260226153001", "UPI", Decimal("80000.00"), "Task payment")
    B.txn(f_bb, V2, "Union Bank", "Gopal R", _t("2026-02-26 16:10:00"), "25000.00", 0, ACC["B1"], "UPI260226161002", "UPI", Decimal("55000.00"), "Task payment")

    _rebuild_identifiers(conn)
    conn.commit()

    voice = [r for r in d.cdr if r["target"] == S and r["type"] in ("MO", "MT")]
    cnt: dict[str, int] = {}
    for r in voice:
        cnt[r["other"]] = cnt.get(r["other"], 0) + 1
    top5 = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    night = sum(1 for r in voice if 1 <= r["ts"].hour < 4)
    counts = {t: conn.execute(f"SELECT count(*) AS n FROM {t} WHERE case_id=%s", (ca,)).fetchone()["n"] for t in ("cdr", "ipdr", "caf", "bank_txn")}
    d.gt = {"cases": {
        "A": {"crime_no": "CCW/CBE/2026/0451", "folder": "/tmp/thadayam_fixture/A", "suspect_number": S, "suspect2_number": S2,
              "a1_holder_number": H, "victim_account": ACC["V"], "mule_accounts": {k: ACC[k] for k in ("A1", "B1", "B2", "C1")},
              "mule_chain": d.chain, "victim_total_paid": sum(t[1] for t in TRANSFERS),
              "top_contacts": [{"number": n, "count": c} for n, c in top5], "night_calls_01_04": night,
              "forwarding_days": ["2026-02-18", "2026-03-05"], "simbox_imei": IMEI_X, "simbox_sim_count": 23,
              "calls_before_transfers": d.gt_calls_before,
              "caf": {"number": S, "name": "Karthik Raja", "address": CAF_ADDRESS, "id_type": "AADHAAR", "id_number": "5234 8891 4821"},
              "tower_district": "Coimbatore", "shared_ip": SHARED_IP, "rejected_rows": 0, "unsupported_files": [],
              "needs_ocr_files": [], "row_counts": counts},
        "B": {"crime_no": "CCW/TPR/2026/0112", "folder": "/tmp/thadayam_fixture/B", "district": "Tiruppur",
              "station": "Cyber Crime Wing Tiruppur", "shared_with_A": {"imei": IMEI_X, "account": ACC["B1"], "ip": SHARED_IP}}}}
    conn.commit()
    return d


# ---------------------------------------------------------------------------- database lifecycle
_STATE: dict = {}


def _drop() -> None:
    try:
        if "conn" in _STATE:
            _STATE.pop("conn").close()
        with psycopg.connect(ADMIN_DSN, autocommit=True) as a:
            a.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
    except Exception:  # best effort at interpreter exit
        pass


def get_demo():
    """Create the test DB once per process and return (conn, demo)."""
    if "demo" not in _STATE:
        with psycopg.connect(ADMIN_DSN, autocommit=True) as a:
            a.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
            a.execute(f"CREATE DATABASE {TEST_DB}")
        from thadayam.db import SCHEMA_PATH
        conn = psycopg.connect(TEST_DSN, row_factory=dict_row, autocommit=True, options="-c timezone=UTC")
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.autocommit = False
        _STATE["demo"] = build_demo(conn)
        conn.autocommit = True
        _STATE["conn"] = conn
        atexit.register(_drop)
    return _STATE["conn"], _STATE["demo"]


@pytest.fixture(scope="session")
def demo():
    return get_demo()[1]


@pytest.fixture(scope="session")
def conn():
    return get_demo()[0]


def dump_ground_truth(path: str) -> None:
    _, d = get_demo()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d.gt, f, ensure_ascii=False, indent=1, default=str)
