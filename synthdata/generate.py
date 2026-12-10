#!/usr/bin/env python
"""Synthetic data generator for the Thadayam demo (two linked cybercrime cases).

Usage::

    python synthdata/generate.py --out DIR --seed 7 [--big]

Writes ``DIR/case_A`` (Coimbatore investment fraud), ``DIR/case_B`` (Tiruppur task scam)
and ``DIR/ground_truth.json``. Everything is synthetic: names, numbers, accounts and
addresses are invented. All ground-truth values are computed from the rows that were
actually written (and are valid), never assumed.

With ``--big`` an additional 100,000-row CDR is written into case_A for the
performance test.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
import zipfile
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl
from PIL import Image, ImageDraw, ImageFont
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

CRIME_A = "CCW/CBE/2026/0451"
CRIME_B = "CCW/TPR/2026/0112"
WINDOW_START = date(2026, 2, 15)
WINDOW_DAYS = 60

FIRST = ["Murugesan", "Senthil", "Karthikeyan", "Ramesh", "Selvam", "Palanisamy", "Ganesan", "Arumugam",
         "Rajendran", "Subramani", "Venkatesh", "Prakash", "Saravanan", "Manikandan", "Dinesh", "Vignesh",
         "Gopinath", "Balaji", "Sundar", "Naveen", "Lakshmi", "Divya", "Meena", "Kavitha", "Priya",
         "Revathi", "Saranya", "Anitha", "Mohammed", "Abdul", "Joseph", "Thomas", "Harish", "Surya"]
LAST = ["Kumar", "Raja", "Murugan", "Pandian", "Krishnan", "Natarajan", "Chinnasamy", "Subramaniam",
        "Velusamy", "Annamalai", "Shanmugam", "Ismail", "Basha", "Rajan", "Moorthy", "Gounder"]
MERCHANTS = [("SWIGGY", "swiggy@icici"), ("ZOMATO", "zomato@hdfcbank"), ("BIGBASKET", "bigbasket@ybl"),
             ("IRCTC", "irctc@sbi"), ("AMAZON PAY", "amazonpay@apl"), ("TNEB", "tneb@axisbank"),
             ("AIRTEL", "airtelprepaid@icici"), ("JIO", "jioprepaid@ybl"), ("DMART", "dmart@okhdfcbank"),
             ("APOLLO PHARMACY", "apollopharmacy@ybl"), ("PETROL BUNK", "tnpetrol@paytm")]
HANDLES = ["okaxis", "oksbi", "okicici", "okhdfcbank", "ybl", "paytm", "ibl", "axl"]

CBE_TOWERS = [
    ("RS Puram, Coimbatore", 11.0089, 76.9497), ("Gandhipuram Bus Stand, Coimbatore", 11.0183, 76.9674),
    ("Peelamedu, Avinashi Road, Coimbatore", 11.0261, 77.0033), ("Saibaba Colony, Coimbatore", 11.0312, 76.9435),
    ("Singanallur, Trichy Road, Coimbatore", 10.9996, 77.0268), ("Race Course Road, Coimbatore", 11.0043, 76.9737),
    ("Ukkadam, Coimbatore", 10.9895, 76.9618), ("Vadavalli, Coimbatore", 11.0236, 76.9034),
    ("Town Hall, Coimbatore", 10.9961, 76.9604), ("Ganapathy, Sathy Road, Coimbatore", 11.0432, 76.9926),
    ("Kuniyamuthur, Coimbatore", 10.9573, 76.9575), ("Thudiyalur, Coimbatore", 11.0765, 76.9387),
    ("Gandhipuram Cross Cut Road, Coimbatore", 11.0165, 76.9688), ("Hope College, Coimbatore", 11.0262, 77.0108),
]
TPR_TOWERS = [
    ("Kumaran Road, Tiruppur", 11.1085, 77.3411), ("Avinashi Road, Tiruppur", 11.1181, 77.2951),
    ("Palladam Road, Tiruppur", 11.0953, 77.3207), ("Pushpa Theatre, Tiruppur", 11.1118, 77.3439),
    ("Kangeyam Road, Tiruppur", 11.0965, 77.3665), ("Mangalam Road, Tiruppur", 11.1327, 77.3244),
    ("New Bus Stand, Tiruppur", 11.1019, 77.3378), ("Anupparpalayam, Tiruppur", 11.1209, 77.3516),
]
HOUR_W = {7: 2, 8: 4, 9: 6, 10: 7, 11: 7, 12: 6, 13: 5, 14: 6, 15: 7, 16: 7, 17: 7, 18: 8, 19: 8, 20: 7, 21: 5,
          22: 3, 23: 1}
SHORTCODES = ["AX-AIRTEL", "VM-SBIINB", "JD-HDFCBK", "VK-JIOPAY", "AD-TNEBLT", "BZ-AMAZON", "TM-IRCTCI", "JK-ZOMATO"]


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------
def inr(paise: int) -> str:
    """Indian digit grouping, two decimals: 380000000 -> '38,00,000.00'."""
    rupees, p = divmod(abs(paise), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return f"{'-' if paise < 0 else ''}{s}.{p:02d}"


def trunc(ts: datetime, res: str) -> datetime:
    """Truncate a timestamp to a statement's resolution ('s', 'm' or 'd')."""
    if res == "s":
        return ts.replace(microsecond=0)
    if res == "m":
        return ts.replace(second=0, microsecond=0)
    return ts.replace(hour=0, minute=0, second=0, microsecond=0)


def iso(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%S")


def luhn_imei(rng: random.Random, tac: str | None = None) -> str:
    """Valid 15-digit IMEI (Luhn check digit)."""
    body = (tac or rng.choice(["35291410", "86412305", "35694211", "35839706", "86954004"])) + "".join(
        str(rng.randrange(10)) for _ in range(6))
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return body + str((10 - total % 10) % 10)


class Pool:
    """Unique-value factory so numbers/accounts never collide."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.used: set[str] = set()

    def _unique(self, fn):
        while True:
            v = fn()
            if v not in self.used:
                self.used.add(v)
                return v

    def mobile(self) -> str:
        r = self.rng
        return self._unique(lambda: str(r.choice([6, 7, 8, 9, 9, 9, 8, 7])) + "".join(
            str(r.randrange(10)) for _ in range(9)))

    def digits(self, n: int, first: str | None = None) -> str:
        r = self.rng
        return self._unique(lambda: (first or str(r.randrange(1, 10))) + "".join(
            str(r.randrange(10)) for _ in range(n - 1)))

    def imsi(self, mcc_mnc: str) -> str:
        return self._unique(lambda: mcc_mnc + "".join(str(self.rng.randrange(10)) for _ in range(15 - len(mcc_mnc))))

    def name(self) -> str:
        r = self.rng
        return f"{r.choice(FIRST)} {r.choice(LAST)}"


# --------------------------------------------------------------------------------------
# ledgers (bank statements)
# --------------------------------------------------------------------------------------
class Ledger:
    """One bank account's transactions; computes running balances at the end."""

    def __init__(self, bank: str, account: str, holder: str, res: str, ifsc: str, vpa: str):
        self.bank, self.account, self.holder, self.res, self.ifsc, self.vpa = bank, account, holder, res, ifsc, vpa
        self.entries: list[dict] = []

    def add(self, true_ts: datetime, debit: int = 0, credit: int = 0, narr: str = "", ref: str = "") -> datetime:
        """Add an entry (paise amounts). Returns the timestamp as printed on the statement."""
        shown = trunc(true_ts, self.res)
        self.entries.append({"true_ts": true_ts, "ts": shown, "d": debit, "c": credit, "narr": narr, "ref": ref})
        return shown

    def finalize(self, rng: random.Random, buffer: tuple[int, int] = (20_000_00, 90_000_00)) -> None:
        self.entries.sort(key=lambda e: e["true_ts"])
        bal = 0
        low = 0
        for e in self.entries:
            bal += e["c"] - e["d"]
            low = min(low, bal)
        self.opening = -low + rng.randrange(*buffer)
        bal = self.opening
        for e in self.entries:
            bal += e["c"] - e["d"]
            e["bal"] = bal
        self.closing = bal


def new_workbook() -> openpyxl.Workbook:
    """Workbook with fixed created/modified stamps (determinism)."""
    wb = openpyxl.Workbook()
    wb.properties.created = FIXED_DT
    wb.properties.modified = FIXED_DT
    wb.properties.creator = "synthdata"
    return wb


def rrn(rng: random.Random) -> str:
    return str(rng.randrange(4 * 10**11, 6 * 10**11))


def utr(rng: random.Random, ifsc: str) -> str:
    return f"{ifsc[:4]}N{rng.randrange(10**11, 10**12)}"


def narr_pay(style: str, mode: str, direction: str, ref: str, name: str, ifsc: str = "", acct: str = "",
             vpa: str = "", handle: str = "") -> str:
    """Narration for a UPI/IMPS/NEFT payment in a bank-specific style.

    ``direction`` is 'DR' or 'CR'. When ``acct`` is given the counterparty is shown by
    account number (UPI uses the ``acct@IFSC.ifsc.npci`` form); otherwise by VPA.
    """
    pre = ""
    if style == "sbi":
        pre = "TO TRANSFER-" if direction == "DR" else "BY TRANSFER-"
    if mode == "UPI":
        target = f"{acct}@{ifsc}.ifsc.npci" if acct else vpa
        if style == "indb":
            return f"UPI/{ref}/{direction}/{name}/{handle}/{target}"
        if style == "iob":
            return f"UPI-{direction}-{ref}-{name}-{target}"
        return f"{pre}UPI/{direction}/{ref}/{name}/{handle}/{target}"
    if mode == "IMPS":
        if style == "indb":
            return f"IMPS/{ref}/{direction}/{name}/{ifsc}/{acct}"
        if style == "iob":
            return f"IMPS-{direction}-{ref}-{name}-{ifsc}-{acct}"
        if style == "canara":
            return f"IMPS/{direction}/{ref}/{name}/{ifsc}/{acct}"
        return f"{pre}IMPS/P2A/{ref}/{name}/{ifsc}/{acct}"
    if mode in ("NEFT", "RTGS"):
        if style == "indb":
            return f"{mode}/{ref}/{direction}/{name}/{ifsc}/{acct}"
        if style == "iob":
            return f"{mode}-{direction}-{ref}-{name}-{ifsc}-{acct}"
        return f"{pre}{mode}/{ref}/{name}/{ifsc}/{acct}"
    raise ValueError(mode)


# --------------------------------------------------------------------------------------
# CDR model
# --------------------------------------------------------------------------------------
@dataclass
class Call:
    target: str
    other: str
    ctype: str          # MO MT SMS_MO SMS_MT FWD
    ts: datetime
    dur: int
    imei: str
    imsi: str
    tower: tuple        # (addr, lat, lon, lac, ci)
    fwd_to: str = ""
    valid: bool = True


def make_towers(rng: random.Random, towers, prefix: str) -> list[tuple]:
    """Attach LAC / cell-id numbers to (addr, lat, lon) towers."""
    out = []
    for addr, lat, lon in towers:
        out.append((addr, lat, lon, rng.randrange(2000, 2400), rng.randrange(10000, 60000)))
    return out


def rand_daytime(rng: random.Random, d0: date, ndays: int) -> datetime:
    hours = list(HOUR_W)
    h = rng.choices(hours, weights=[HOUR_W[x] for x in hours])[0]
    day = d0 + timedelta(days=rng.randrange(ndays))
    return datetime(day.year, day.month, day.day, h, rng.randrange(60), rng.randrange(60))


def pick_tower(rng: random.Random, towers: list[tuple], home: int = 0) -> tuple:
    w = [6 if i == home else 3 if i < 4 else 1 for i in range(len(towers))]
    return rng.choices(towers, weights=w)[0]


def call_duration(rng: random.Random) -> int:
    return min(1800, int(rng.expovariate(1 / 110)) + 3)


# --------------------------------------------------------------------------------------
# main generator
# --------------------------------------------------------------------------------------
class Generator:
    def __init__(self, out: Path, seed: int, big: bool):
        self.out = out
        self.seed = seed
        self.rng = random.Random(seed)
        self.pool = Pool(self.rng)
        self.big = big
        self.row_counts: dict[str, dict] = {}
        self.rejected: dict[str, int] = {}
        self.unsupported: list[str] = []
        self.needs_ocr: list[str] = []
        self.a_dir = out / "case_A"
        self.b_dir = out / "case_B"

    # ---- bookkeeping -------------------------------------------------------------
    def record(self, rel: str, read: int, rejected: int) -> None:
        self.row_counts[rel] = {"read": read, "ok": read - rejected}
        if rejected:
            self.rejected[rel] = rejected

    @staticmethod
    def insert_random(rng: random.Random, rows: list, extra: list) -> list:
        """Insert ``extra`` rows at random positions (not first) of ``rows``."""
        rows = list(rows)
        for e in extra:
            rows.insert(rng.randrange(1, len(rows) + 1), e)
        return rows

    # ---- identities ---------------------------------------------------------------
    def setup_people(self) -> None:
        p, r = self.pool, self.rng
        self.S = p.mobile()
        self.S2 = p.mobile()
        self.A1_holder = p.mobile()
        self.B1_holder = p.mobile()
        self.victim_phone = p.mobile()
        self.B_suspect = p.mobile()
        self.names = {k: p.name().upper() for k in ["victim", "A1", "B1", "B2", "C1", "S", "S2"]}
        self.names["victim"] = "RAMACHANDRAN VENKATESAN"
        self.accts = {
            "victim": p.digits(11, "3"), "A1": p.digits(11, "6"), "B1": p.digits(14, "0"),
            "B2": p.digits(13, "1"), "C1": p.digits(16, "4"),
        }
        self.ifsc = {"victim": "SBIN0001234", "A1": "IDIB000C017", "B1": "IOBA0001481", "B2": "CNRB0002356",
                     "C1": "PUNB0123400"}
        self.vpas = {
            "victim": "ramachandran.v@oksbi", "A1": "arunprakash.s@okaxis", "B1": "karthikraja.m@ybl",
            "B2": "divyalakshmi.r@oksbi", "C1": "ismail.mohd@paytm",
        }
        self.imei_X = luhn_imei(r, "86412305")
        self.imei_S_personal = luhn_imei(r)
        self.imei_S2 = luhn_imei(r)
        self.imei_B = luhn_imei(r)
        self.shared_ip = "49.37.188.102"
        self.A_towers = make_towers(r, CBE_TOWERS, "A")
        self.B_towers = make_towers(r, TPR_TOWERS, "B")

    # ---- bank scenario ------------------------------------------------------------
    def build_money(self) -> None:
        """Plant the victim -> A1 -> B1/B2 -> C1 chain and the noise transactions."""
        r = self.rng
        self.led = {
            "victim": Ledger("SBI", self.accts["victim"], self.names["victim"], "s", self.ifsc["victim"], self.vpas["victim"]),
            "A1": Ledger("Indian Bank", self.accts["A1"], self.names["A1"], "s", self.ifsc["A1"], self.vpas["A1"]),
            "B1": Ledger("IOB", self.accts["B1"], self.names["B1"], "m", self.ifsc["B1"], self.vpas["B1"]),
            "B2": Ledger("Canara Bank", self.accts["B2"], self.names["B2"], "d", self.ifsc["B2"], self.vpas["B2"]),
        }
        style = {"victim": "sbi", "A1": "indb", "B1": "iob", "B2": "canara"}
        handle = {"victim": "oksbi", "A1": "okaxis", "B1": "ybl", "B2": "oksbi", "C1": "paytm"}
        led = self.led
        # six transfers, total exactly 38,00,000
        while True:
            amts = [r.randrange(550, 720) * 1000 for _ in range(5)]
            last = 3_800_000 - sum(amts)
            if 500_000 <= last <= 750_000:
                amts.append(last)
                break
        days = [date(2026, 3, 9), date(2026, 3, 11), date(2026, 3, 13), date(2026, 3, 16), date(2026, 3, 18),
                date(2026, 3, 20)]
        # each transfer is Rs 5-7.5 lakh: above the UPI (1L) and IMPS (5L) per-transaction limits, so the victim
        # was made to use RTGS (min 2L) from the branch / net banking, as in real investment-fraud complaints
        modes = ["RTGS", "RTGS", "NEFT", "RTGS", "RTGS", "NEFT"]
        chain: list[dict] = []
        self.transfers: list[dict] = []
        for i, (amt, day, mode) in enumerate(zip(amts, days, modes)):
            ts = datetime(day.year, day.month, day.day, r.randrange(10, 22), r.randrange(60), r.randrange(60))
            ref = f"{self.ifsc['victim'][:4]}{mode[0]}{r.randrange(10**11, 10**12)}"  # UTR: bank + N/R + 12 digits
            shown = led["victim"].add(
                ts, debit=amt * 100, ref=ref,
                narr=narr_pay("sbi", mode, "DR", ref, self.names["A1"], self.ifsc["A1"], self.accts["A1"],
                              self.vpas["A1"], "idib"))
            led["A1"].add(
                ts, credit=amt * 100, ref=ref,
                narr=narr_pay("indb", mode, "CR", ref, self.names["victim"], self.ifsc["victim"],
                              self.accts["victim"], self.vpas["victim"], "oksbi"))
            chain.append({"from": "victim", "to": "A1", "amount": float(amt), "ts": iso(shown), "ref": ref})
            self.transfers.append({"txn_ts": shown, "true_ts": ts, "amount": amt, "mode": mode})
            # A1 forwards within 5-20 minutes, split B1 / B2
            b1_amt = round(amt * r.uniform(0.55, 0.65) / 1000) * 1000
            parts = {"B1": b1_amt, "B2": amt - b1_amt}
            offs = sorted(r.sample(range(5 * 60, 20 * 60), 2))
            for (dest, a), off in zip(parts.items(), offs):
                t = ts + timedelta(seconds=off)
                ref2 = rrn(r)
                m2 = "IMPS"  # 2-5 lakh per hop: within the IMPS limit, above UPI's
                sh = led["A1"].add(
                    t, debit=a * 100, ref=ref2,
                    narr=narr_pay("indb", m2, "DR", ref2, self.names[dest], self.ifsc[dest], self.accts[dest],
                                  self.vpas[dest], handle[dest]))
                led[dest].add(
                    t, credit=a * 100, ref=ref2,
                    narr=narr_pay(style[dest], m2, "CR", ref2, self.names["A1"], self.ifsc["A1"],
                                  self.accts["A1"] if m2 == "IMPS" else "", self.vpas["A1"], "okaxis"))
                chain.append({"from": "A1", "to": dest, "amount": float(a), "ts": iso(sh), "ref": ref2})
                # cash-out chunks to C1 in round amounts
                remaining, tc = a, t + timedelta(minutes=r.randrange(20, 60))
                while remaining >= 49_000:
                    chunk = 100_000 if remaining >= 100_000 and r.random() < 0.55 else 49_000
                    ref3 = rrn(r)
                    m3 = r.choice(["IMPS", "IMPS", "UPI"])
                    sh = led[dest].add(
                        tc, debit=chunk * 100, ref=ref3,
                        narr=narr_pay(style[dest], m3, "DR", ref3, self.names["C1"], self.ifsc["C1"], self.accts["C1"],
                                      self.vpas["C1"], "paytm"))
                    chain.append({"from": dest, "to": "C1", "amount": float(chunk), "ts": iso(sh), "ref": ref3})
                    remaining -= chunk
                    tc += timedelta(minutes=r.randrange(3, 16), seconds=r.randrange(60))
        chain.sort(key=lambda e: (e["ts"], e["from"], e["to"], e["ref"]))
        self.chain = chain
        # background noise per ledger
        self.add_noise(led["victim"], "sbi", date(2026, 1, 1), date(2026, 4, 5), 190, salary=125_000)
        self.add_noise(led["A1"], "indb", date(2026, 2, 20), date(2026, 4, 5), 70, salary=0)
        self.add_noise(led["B1"], "iob", date(2026, 2, 20), date(2026, 4, 5), 80, salary=0)
        self.add_noise(led["B2"], "canara", date(2026, 2, 20), date(2026, 4, 5), 60, salary=0)
        for lg in led.values():
            lg.finalize(r)

    def add_noise(self, ledger: Ledger, style: str, d0: date, d1: date, n: int, salary: int) -> None:
        """Ordinary small transactions: UPI shopping, ATM, bills, optional salary credits."""
        r = self.rng
        ndays = (d1 - d0).days
        if salary:
            m = date(d0.year, d0.month, 1)
            while m <= d1:
                t = datetime(m.year, m.month, 1, 10, r.randrange(60), r.randrange(60))
                if d0 <= t.date() <= d1:
                    ref = utr(r, "CITI")
                    ledger.add(t, credit=salary * 100, narr=f"NEFT/{ref}/INFOSYS LTD SALARY/CITI0000001", ref=ref)
                    ledger.add(t + timedelta(days=3), debit=22_500 * 100, narr="ACH D-HDFC LTD-HOME LOAN EMI")
                m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        for _ in range(n):
            t = rand_daytime(r, d0, ndays)
            kind = r.random()
            amt = r.choice([49, 99, 120, 150, 230, 340, 450, 560, 799, 1200, 1850, 2400, 3150]) * 100 + r.randrange(100)
            ref = rrn(r)
            if kind < 0.55:
                name, vpa = r.choice(MERCHANTS)
                ledger.add(t, debit=amt, ref=ref, narr=narr_pay(style, "UPI", "DR", ref, name, vpa=vpa, handle=vpa.split("@")[1]))
            elif kind < 0.75:
                pn = self.pool.name().upper()
                h = r.choice(HANDLES)
                vpa = pn.lower().replace(" ", ".") + "@" + h
                if r.random() < 0.5:
                    ledger.add(t, credit=amt, ref=ref, narr=narr_pay(style, "UPI", "CR", ref, pn, vpa=vpa, handle=h))
                else:
                    ledger.add(t, debit=amt, ref=ref, narr=narr_pay(style, "UPI", "DR", ref, pn, vpa=vpa, handle=h))
            elif kind < 0.85:
                ledger.add(t, debit=r.choice([2000, 3000, 5000, 10000]) * 100,
                           narr=f"ATM/CASH WDL/{r.randrange(10**7, 10**8)}/COIMBATORE")
            elif kind < 0.93:
                ledger.add(t, debit=amt, narr=f"POS/{r.choice(['AMAZON', 'RELIANCE SMART', 'LULU MALL', 'DECATHLON'])}/{r.randrange(10**5, 10**6)}")
            else:
                ledger.add(t, credit=r.randrange(2, 9) * 100 + r.randrange(100), narr="INT.PD:SB INTEREST CREDIT")

    # ---- statement writers ---------------------------------------------------------
    def malformed_bank_rows(self, kind: str, ledger: Ledger, n: int) -> list[dict]:
        """Corrupt extra rows (never the planted ones): bad date / non-numeric amount / no amount."""
        r = self.rng
        recipes = ["bad_date", "bad_amount", "no_amount", "bad_date", "bad_amount"]
        out = []
        d0 = date(2026, 3, 1)
        for i in range(n):
            t = datetime(2026, 3, r.randrange(1, 28), r.randrange(8, 20), r.randrange(60), r.randrange(60))
            out.append({"recipe": recipes[i % len(recipes)], "ts": t, "amt": r.randrange(100, 5000) * 100,
                        "narr": f"UPI/DR/{rrn(r)}/MALFORMED ROW {i}/ybl/test{i}@ybl", "bal": ledger.closing})
        return out

    def write_sbi_csv(self, rel: str, ledger: Ledger, nbad: int) -> None:
        r = self.rng
        path = self.a_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for e in ledger.entries:
            rows.append([e["ts"].strftime("%d-%m-%Y %H:%M:%S"), e["ts"].strftime("%d-%m-%Y"), e["narr"], e["ref"],
                         inr(e["d"]) if e["d"] else "", inr(e["c"]) if e["c"] else "", inr(e["bal"])])
        bad = []
        for m in self.malformed_bank_rows("sbi", ledger, nbad):
            ts = m["ts"]
            row = [ts.strftime("%d-%m-%Y %H:%M:%S"), ts.strftime("%d-%m-%Y"), m["narr"], "", inr(m["amt"]), "", inr(m["bal"])]
            if m["recipe"] == "bad_date":
                row[0] = r.choice(["31-02-2026 10:15:00", "N/A", "2026-13-45 09:00:00"])
            elif m["recipe"] == "bad_amount":
                row[4] = r.choice(["12O00.00", "NA", "1,2x,000.00"])
            else:
                row[4] = ""
            bad.append(row)
        rows = self.insert_random(r, rows, bad)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["State Bank of India"])
            w.writerow(["Account Name :", ledger.holder])
            w.writerow(["Account Number :", ledger.account])
            w.writerow(["Branch :", "RS PURAM, COIMBATORE", "IFSC :", ledger.ifsc])
            w.writerow(["Statement Period :", "01-01-2026 to 05-04-2026"])
            w.writerow([])
            w.writerow(["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"])
            w.writerows(rows)
            w.writerow([])
            w.writerow(["This is a computer generated statement and does not require a signature"])
        self.record(rel, len(rows), len(bad))

    def write_indianbank_xlsx(self, rel: str, ledger: Ledger, nbad: int) -> None:
        r = self.rng
        path = self.a_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for e in ledger.entries:
            rows.append([datetime.combine(e["ts"].date(), datetime.min.time()), e["ts"].strftime("%H:%M:%S"),
                         e["narr"], e["ref"] or None, e["d"] / 100 if e["d"] else e["c"] / 100,
                         "DR" if e["d"] else "CR", e["bal"] / 100])
        bad = []
        for m in self.malformed_bank_rows("indb", ledger, nbad):
            ts = m["ts"]
            row = [datetime.combine(ts.date(), datetime.min.time()), ts.strftime("%H:%M:%S"), m["narr"], None,
                   m["amt"] / 100, "DR", m["bal"] / 100]
            if m["recipe"] == "bad_date":
                row[0] = r.choice(["31/02/2026", "NOT A DATE", "45/13/2026"])
            elif m["recipe"] == "bad_amount":
                row[4] = r.choice(["12O00.00", "N.A.", "1,2x,000.00"])
            else:
                row[4] = None
            bad.append(row)
        rows = self.insert_random(r, rows, bad)
        wb = new_workbook()
        ws = wb.active
        ws.title = "Statement"
        ws.append(["INDIAN BANK"])
        ws.append(["Account Statement"])
        ws.append(["Customer Name", ledger.holder])
        ws.append(["Account No", int(ledger.account)])
        ws.append(["IFSC", ledger.ifsc])
        ws.append([])
        ws.append(["Date", "Time", "Particulars", "Chq/Ref No", "Amount", "Dr/Cr", "Balance"])
        for row in rows:
            ws.append(row)
            if isinstance(row[0], datetime):
                ws.cell(ws.max_row, 1).number_format = "DD/MM/YYYY"
        ws.append(["Closing Balance", None, None, None, None, None, ledger.closing / 100])
        wb.save(path)
        self.record(rel, len(rows), len(bad))

    def write_canara_xlsx(self, rel: str, ledger: Ledger, nbad: int) -> None:
        r = self.rng
        path = self.a_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for e in ledger.entries:
            rows.append([e["ts"].strftime("%d-%m-%Y"), e["narr"], e["ref"] or None,
                         e["d"] / 100 if e["d"] else None, e["c"] / 100 if e["c"] else None, e["bal"] / 100])
        bad = []
        for m in self.malformed_bank_rows("canara", ledger, nbad):
            ts = m["ts"]
            row = [ts.strftime("%d-%m-%Y"), m["narr"], None, m["amt"] / 100, None, m["bal"] / 100]
            if m["recipe"] == "bad_date":
                row[0] = r.choice(["30-02-2026", "--", "2026/99/99"])
            elif m["recipe"] == "bad_amount":
                row[3] = r.choice(["12O00.00", "NIL?", "1,2x,000.00"])
            else:
                row[3] = None
            bad.append(row)
        rows = self.insert_random(r, rows, bad)
        wb = new_workbook()
        ws = wb.active
        ws.title = "Account Statement"
        ws.append(["CANARA BANK"])
        ws.append(["Statement of Account"])
        ws.append(["Account Name :", ledger.holder])
        ws.append(["Account Number :", ledger.account])
        ws.append([])
        ws.append(["Txn Date", "Description", "Cheque No", "Withdrawals", "Deposits", "Balance"])
        for row in rows:
            ws.append(row)
        ws.append(["Closing Balance", None, None, None, None, ledger.closing / 100])
        wb.save(path)
        self.record(rel, len(rows), len(bad))

    def write_iob_pdf(self, rel: str, ledger: Ledger, nbad: int, base: Path | None = None, track: bool = True) -> None:
        r = self.rng
        path = (base or self.a_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        for e in ledger.entries:
            rows.append([e["ts"].strftime("%d/%m/%Y"), e["ts"].strftime("%H:%M"), e["narr"], e["ref"],
                         inr(e["d"]) if e["d"] else "", inr(e["c"]) if e["c"] else "", inr(e["bal"])])
        bad = []
        for m in self.malformed_bank_rows("iob", ledger, nbad):
            ts = m["ts"]
            row = [ts.strftime("%d/%m/%Y"), ts.strftime("%H:%M"), m["narr"], "", inr(m["amt"]), "", inr(m["bal"])]
            if m["recipe"] == "bad_date":
                row[0] = r.choice(["31/02/2026", "XX/03/2026", "45/13/2026"])
            elif m["recipe"] == "bad_amount":
                row[4] = r.choice(["12O00.00", "N/A", "1,2x,000.00"])
            else:
                row[4] = ""
            bad.append(row)
        rows = self.insert_random(r, rows, bad)
        styles = getSampleStyleSheet()
        doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=30,
                                bottomMargin=30, title="Account Statement")
        story = [Paragraph("Indian Overseas Bank", styles["Title"]),
                 Paragraph("Statement of Account", styles["Heading3"]),
                 Paragraph(f"Account Name : {ledger.holder}", styles["Normal"]),
                 Paragraph(f"Account No : {ledger.account}", styles["Normal"]),
                 Paragraph(f"IFSC : {ledger.ifsc}", styles["Normal"]), Spacer(1, 8)]
        data = [["Date", "Time", "Narration", "Chq/Ref No", "Withdrawal", "Deposit", "Balance"],
                ["", "", "Opening Balance", "", "", "", inr(ledger.opening)]] + rows
        tbl = Table(data, repeatRows=1, colWidths=[52, 34, 330, 90, 70, 70, 80])
        tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 6.6),
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("ALIGN", (4, 1), (-1, -1), "RIGHT"),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        story.append(tbl)

        def footer(c: rl_canvas.Canvas, d) -> None:
            c.setFont("Helvetica", 7)
            c.drawString(24, 16, f"Page {d.page}   -   This is a system generated statement")

        doc.build(story, onFirstPage=footer, onLaterPages=footer)
        if track:
            self.record(rel, len(rows), len(bad))

    # ---- CDR ---------------------------------------------------------------------
    def person_calls(self, target: str, imsi: str, imeis: list[tuple[str, float]], towers: list[tuple],
                     heavy: list[tuple[str, int]], pool_n: int, sms_n: int, avoid: list[datetime] | None = None,
                     d0: date = WINDOW_START, ndays: int = WINDOW_DAYS, extra_pool: list[str] | None = None) -> list[Call]:
        """Normal-life calls and SMS for one subscriber (daytime only)."""
        r = self.rng
        avoid = avoid or []
        calls: list[Call] = []

        def imei() -> str:
            return r.choices([i for i, _ in imeis], weights=[w for _, w in imeis])[0]

        def too_close(ts: datetime) -> bool:
            return any(timedelta(minutes=-90) <= (ts - a) <= timedelta(minutes=30) for a in avoid)

        def mk(other: str, ctype: str, ts: datetime) -> Call:
            dur = call_duration(r) if ctype in ("MO", "MT") else 0
            return Call(target, other, ctype, ts, dur, imei(), imsi, pick_tower(r, towers))

        contacts = list(heavy)
        pool_numbers = (extra_pool or []) + [self.pool.mobile() for _ in range(pool_n - len(extra_pool or []))]
        for num in pool_numbers:
            contacts.append((num, r.choice([1, 1, 2, 2, 3, 4, 5, 6, 8, 10, 12, 14])))
        for num, cnt in contacts:
            for _ in range(cnt):
                while True:
                    ts = rand_daytime(r, d0, ndays)
                    if not too_close(ts):
                        break
                calls.append(mk(num, r.choice(["MO", "MO", "MT"]), ts))
        for _ in range(sms_n):
            num = r.choice(pool_numbers) if r.random() < 0.35 else r.choice(SHORTCODES)
            ctype = "SMS_MO" if num in pool_numbers and r.random() < 0.6 else "SMS_MT"
            calls.append(mk(num, ctype, rand_daytime(r, d0, ndays)))
        return calls

    def build_case_a_calls(self) -> None:
        r = self.rng
        self.imsi_S = self.pool.imsi("40494")
        self.imsi_S2 = self.pool.imsi("405840")
        imeis_S = [(self.imei_X, 0.8), (self.imei_S_personal, 0.2)]
        h1, h2, h3, h4 = (self.pool.mobile() for _ in range(4))
        self.N1, self.N2 = self.pool.mobile(), self.pool.mobile()
        heavy = [(h1, 150), (h2, 121), (self.A1_holder, 72), (h3, 63), (h4, 52)]
        txn_times = [t["txn_ts"] for t in self.transfers]
        calls = self.person_calls(self.S, self.imsi_S, imeis_S, self.A_towers, heavy, 75, 520, avoid=txn_times)
        # planted: S calls A1-holder 2-5 minutes before 5 of the 6 transfers
        self.planted_calls: list[Call] = []
        for tr in self.transfers[:5]:
            mins = r.uniform(2.1, 4.9)
            ts = (tr["txn_ts"] - timedelta(minutes=mins)).replace(microsecond=0)
            c = Call(self.S, self.A1_holder, "MO", ts, r.randrange(45, 180), self.imei_X, self.imsi_S,
                     self.A_towers[1])
            calls.append(c)
            self.planted_calls.append(c)
        # night calls 01:00-04:00 with two contacts (+ boundary cases)
        night = 0
        for nd in range(30):
            day = WINDOW_START + timedelta(days=r.randrange(WINDOW_DAYS))
            for _ in range(r.choice([1, 2, 2, 3])):
                if night >= 58:
                    break
                ts = datetime(day.year, day.month, day.day, r.randrange(1, 4), r.randrange(60), r.randrange(60))
                other = self.N1 if night % 2 == 0 else self.N2
                calls.append(Call(self.S, other, r.choice(["MO", "MT"]), ts, r.randrange(30, 600), self.imei_X,
                                  self.imsi_S, self.A_towers[0]))
                night += 1
        for hh, mm, ss, other in [(1, 0, 0, self.N1), (3, 59, 59, self.N2), (0, 59, 59, self.N1), (4, 0, 0, self.N2),
                                  (0, 41, 12, self.N1), (4, 12, 30, self.N2)]:
            d = WINDOW_START + timedelta(days=r.randrange(5, 50))
            calls.append(Call(self.S, other, "MT", datetime(d.year, d.month, d.day, hh, mm, ss), 61, self.imei_X,
                              self.imsi_S, self.A_towers[0]))
        # call forwarding S -> S2 on two transfer days
        self.fwd_days = [self.transfers[1]["txn_ts"].date(), self.transfers[4]["txn_ts"].date()]
        self.fwd_pairs: list[tuple[Call, Call]] = []
        for day in self.fwd_days:
            for k in range(5):
                ts = datetime(day.year, day.month, day.day, 9 + 2 * k, r.randrange(60), r.randrange(60))
                caller = self.pool.mobile()
                dur = r.randrange(20, 120)
                fs = Call(self.S, caller, "FWD", ts, dur, self.imei_X, self.imsi_S, self.A_towers[1], fwd_to=self.S2)
                fj = Call(self.S2, caller, "MT", ts + timedelta(seconds=2), dur - 1, self.imei_S2, self.imsi_S2,
                          self.A_towers[2])
                calls.append(fs)
                self.fwd_pairs.append((fs, fj))
        calls.sort(key=lambda c: c.ts)
        self.calls_S = calls
        # S2 (Jio)
        jio = self.person_calls(self.S2, self.imsi_S2, [(self.imei_S2, 1.0)], self.A_towers[::-1],
                                [(self.S, 61), (self.pool.mobile(), 74), (self.pool.mobile(), 52)], 60, 520)
        jio += [fj for _, fj in self.fwd_pairs]
        jio.sort(key=lambda c: c.ts)
        self.calls_S2 = jio
        # SIM box dump: 22 more SIMs on IMEI X (S's own SIM is the 23rd)
        self.sim_numbers = [self.pool.mobile() for _ in range(22)]
        dump: list[Call] = []
        box_towers = [self.A_towers[1], self.A_towers[12], self.A_towers[5]]
        outside = [self.pool.mobile() for _ in range(300)]
        for num in self.sim_numbers:
            imsi = self.pool.imsi("40494")
            for _ in range(r.randrange(34, 60)):
                ts = datetime.combine(WINDOW_START + timedelta(days=r.randrange(WINDOW_DAYS)), datetime.min.time()) + \
                    timedelta(seconds=r.randrange(86400))
                k = r.random()
                if k < 0.85:
                    dump.append(Call(num, r.choice(outside), "MO", ts, r.randrange(8, 75), self.imei_X, imsi,
                                     r.choice(box_towers)))
                elif k < 0.95:
                    dump.append(Call(num, r.choice(outside), "SMS_MO", ts, 0, self.imei_X, imsi, r.choice(box_towers)))
                else:
                    dump.append(Call(num, r.choice(outside), "MT", ts, r.randrange(5, 60), self.imei_X, imsi,
                                     r.choice(box_towers)))
        dump.sort(key=lambda c: c.ts)
        self.calls_dump = dump

    def airtel_row(self, c: Call) -> list:
        """Airtel CDR row for a Call (target-centric)."""
        if c.ctype in ("MO", "SMS_MO"):
            calling, called = c.target, c.other
        else:
            calling, called = c.other, c.target
        ct = {"MO": "MOC", "MT": "MTC", "SMS_MO": "SMS-MO", "SMS_MT": "SMS-MT", "FWD": "CFW"}[c.ctype]
        addr, lat, lon, lac, ci = c.tower
        return [calling, called, c.ts.strftime("%d-%m-%Y"), c.ts.strftime("%H:%M:%S"), c.dur, ct, c.imei, c.imsi,
                f"404-94-{lac}-{ci}", addr, f"{lat:.6f}", f"{lon:.6f}", c.fwd_to]

    def jio_row(self, c: Call, n: int) -> list:
        if c.ctype in ("MO", "SMS_MO"):
            orig, term = c.target, c.other
        else:
            orig, term = c.other, c.target
        st = {"MO": "Voice MO", "MT": "Voice MT", "SMS_MO": "SMS MO", "SMS_MT": "SMS MT", "FWD": "Call Forward"}[c.ctype]
        addr, lat, lon, lac, ci = c.tower
        return [n, orig, term, c.ts.strftime("%d-%b-%Y %H:%M:%S"), c.dur, st, c.imei, c.imsi, f"405840-{lac}-{ci}",
                addr, round(lat, 6), round(lon, 6), c.fwd_to or None]

    def bad_airtel_rows(self, n: int, towers: list[tuple]) -> list[list]:
        r = self.rng
        out = []
        for i in range(n):
            ts = datetime(2026, 3, r.randrange(1, 28), r.randrange(7, 22), r.randrange(60), r.randrange(60))
            c = Call(self.pool.mobile(), self.pool.mobile(), "MO", ts, r.randrange(10, 300), self.imei_X, self.imsi_S,
                     r.choice(towers))
            row = self.airtel_row(c)
            if i % 3 == 1:
                row[0] = ""            # missing calling number on an outgoing call
            else:
                row[2] = r.choice(["31-04-2026", "N/A", "2026-13-45", "15/15/2026", "00-03-2026"])
            out.append(row)
        return out

    def write_airtel_csv(self, base: Path, rel: str, title: str, calls: list[Call], nbad: int, towers: list[tuple],
                         track: bool = True) -> None:
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = self.insert_random(self.rng, [self.airtel_row(c) for c in calls], self.bad_airtel_rows(nbad, towers))
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Bharti Airtel Limited - Call Detail Records"])
            w.writerow([title])
            w.writerow([])
            w.writerow(["Calling No", "Called No", "Call Date", "Call Time", "Dur(s)", "Call Type", "IMEI", "IMSI",
                        "First Cell ID", "First Cell Address", "Lat", "Long", "Fwd To"])
            w.writerows(rows)
        if track:
            self.record(rel, len(rows), nbad)

    def write_jio_xlsx(self, rel: str, calls: list[Call], nbad: int) -> None:
        r = self.rng
        path = self.a_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        by_sheet: dict[str, list[list]] = {}
        n = 0
        for c in calls:
            n += 1
            by_sheet.setdefault(c.ts.strftime("%b-%Y"), []).append(self.jio_row(c, n))
        sheets = sorted(by_sheet, key=lambda s: datetime.strptime(s, "%b-%Y"))
        total_bad = 0
        for i in range(nbad):
            sh = sheets[r.randrange(len(sheets))]
            ts = datetime(2026, 3, r.randrange(1, 28), r.randrange(7, 22), r.randrange(60), r.randrange(60))
            c = Call(self.S2, self.pool.mobile(), "MO", ts, r.randrange(10, 300), self.imei_S2, self.imsi_S2,
                     r.choice(self.A_towers))
            row = self.jio_row(c, 0)
            if i % 3 == 1:
                row[1] = None
            else:
                row[3] = r.choice(["32-Mar-2026 10:11:12", "Mar-15-2026 10:11:12", "not available", "15-Foo-2026 10:00:00"])
            by_sheet[sh].insert(r.randrange(1, len(by_sheet[sh]) + 1), row)
            total_bad += 1
        wb = new_workbook()
        wb.remove(wb.active)
        total = 0
        for sh in sheets:
            ws = wb.create_sheet(sh)
            ws.append(["Reliance Jio Infocomm Limited - CDR Report"])
            ws.append([f"MSISDN: 91{self.S2}   Month: {sh}"])
            ws.append([])
            ws.append(["Sr No", "Originating Number", "Terminating Number", "Start Date & Time", "Duration (sec)",
                       "Service Type", "IMEI", "IMSI", "Cell Tower ID", "Cell Site Address", "Latitude", "Longitude",
                       "Forwarded To"])
            for row in by_sheet[sh]:
                ws.append(row)
                total += 1
        wb.save(path)
        self.record(rel, total, total_bad)

    def ipdr_rows(self, msisdn: str, imei: str, n: int, public_ips: list[str], dst_pool: list[str], d0: date,
                  ndays: int, imei_alt: str | None = None) -> list[list]:
        r = self.rng
        rows = []
        for _ in range(n):
            ts = datetime.combine(d0 + timedelta(days=r.randrange(ndays)), datetime.min.time()) + \
                timedelta(seconds=r.randrange(7 * 3600, 86400))
            end = ts + timedelta(seconds=r.randrange(5, 1800))
            rows.append([msisdn, f"100.72.{r.randrange(256)}.{r.randrange(1, 255)}", r.randrange(1024, 65535),
                         r.choice(public_ips), r.randrange(1024, 65535), r.choice(dst_pool),
                         r.choice([443, 443, 443, 80, 5228, 8080]), ts.strftime("%Y-%m-%d %H:%M:%S"),
                         end.strftime("%Y-%m-%d %H:%M:%S"), r.randrange(500, 900000), r.randrange(2000, 50_000_000),
                         imei if not imei_alt or r.random() < 0.7 else imei_alt, f"404-94-{r.randrange(2000, 2400)}"])
        return rows

    def write_ipdr(self, base: Path, rel: str, rows: list[list], nbad: int, track: bool = True) -> None:
        r = self.rng
        bad = []
        for i in range(nbad):
            row = list(rows[r.randrange(len(rows))])
            if i % 2 == 0:
                row[7] = r.choice(["2026-02-31 10:00:00", "NULL"])
            else:
                row[0] = ""
            bad.append(row)
        allrows = self.insert_random(r, rows, bad)
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["MSISDN", "Private IP", "Private Port", "Public IP", "Public Port", "Destination IP",
                        "Destination Port", "Session Start", "Session End", "Upload Bytes", "Download Bytes", "IMEI",
                        "Cell ID"])
            w.writerows(allrows)
        if track:
            self.record(rel, len(allrows), nbad)

    # ---- CAF ---------------------------------------------------------------------
    def build_caf(self) -> None:
        r = self.rng
        self.caf_S = {
            "number": self.S, "name": "MURUGESAN PALANISAMY",
            "address": "14/3, Vilangudi Road, Anuppanadi, Madurai - 625009", "id_type": "Aadhaar",
            "id_number": self.pool.digits(12, "4"),
        }
        towns = ["Salem", "Erode", "Tiruchirappalli", "Dindigul", "Theni", "Virudhunagar", "Karur", "Namakkal"]
        rows = [[self.S, self.caf_S["name"], "PALANISAMY MURUGESAN", "12/06/1989", self.caf_S["address"],
                 self.caf_S["id_type"], self.caf_S["id_number"], "8991" + self.pool.digits(15),
                 luhn_imei(r), datetime(2024, 11, 18), "Airtel", "Tamil Nadu"]]
        for num in self.sim_numbers:
            nm = self.pool.name().upper()
            town = r.choice(towns)
            rows.append([num, nm, self.pool.name().upper(), f"{r.randrange(1, 29):02d}/{r.randrange(1, 13):02d}/{r.randrange(1970, 2002)}",
                         f"{r.randrange(1, 200)}, {r.choice(['Gandhi Road', 'Nehru Street', 'Bazaar Street', 'Mettu Street'])}, {town} - 6{r.randrange(30000, 39999)}",
                         r.choice(["Aadhaar", "Voter ID", "Driving Licence"]), self.pool.digits(12, "5"),
                         "8991" + self.pool.digits(15), luhn_imei(r), datetime(2025, r.randrange(1, 13), r.randrange(1, 28)),
                         "Airtel", "Tamil Nadu"])
        bad = [
            ["", "NO MOBILE SUBSCRIBER", "X", "01/01/1990", "Address missing number", "Aadhaar", "999900001111",
             "8991" + self.pool.digits(15), luhn_imei(r), datetime(2025, 5, 5), "Airtel", "Tamil Nadu"],
            [self.pool.mobile(), "BAD DOB SUBSCRIBER", "Y", "31/02/1980", "Some Street, Salem - 636001", "Aadhaar",
             "999900002222", "8991" + self.pool.digits(15), luhn_imei(r), datetime(2025, 6, 6), "Airtel", "Tamil Nadu"],
        ]
        rows = self.insert_random(r, rows, bad)
        rel = "caf/caf_airtel_subscribers.xlsx"
        path = self.a_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = new_workbook()
        ws = wb.active
        ws.title = "CAF"
        ws.append(["Bharti Airtel Limited - Customer Application Form extract"])
        ws.append([])
        ws.append(["Mobile Number", "Subscriber Name", "Father/Husband Name", "Date of Birth", "Address",
                   "ID Proof Type", "ID Proof Number", "ICCID", "IMEI at Activation", "Activation Date", "Operator",
                   "Circle"])
        for row in rows:
            ws.append(row)
            if isinstance(row[9], datetime):
                ws.cell(ws.max_row, 10).number_format = "DD/MM/YYYY"
        wb.save(path)
        self.record(rel, len(rows), len(bad))
        # CAF for S2 as a text PDF
        rel2 = "caf/caf_jio_suspect2.pdf"
        p2 = self.a_dir / rel2
        c = rl_canvas.Canvas(str(p2), pagesize=A4)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(60, 790, "Reliance Jio Infocomm Limited - Customer Application Form")
        c.setFont("Helvetica", 11)
        lines = [f"Mobile Number : {self.S2}", f"Subscriber Name : {self.names['S2']}",
                 f"Father/Husband Name : {self.pool.name().upper()}", "Date of Birth : 03/09/1991",
                 "Address : 22, Mettupalayam Road, Thudiyalur,", "Coimbatore - 641034",
                 "ID Proof Type : Voter ID", f"ID Proof Number : TN{self.pool.digits(10)}",
                 f"ICCID : 8991{self.pool.digits(15)}", f"IMEI at Activation : {self.imei_S2}",
                 "Activation Date : 04/01/2025", "Operator : Jio", "Circle : Tamil Nadu"]
        y = 750
        for ln in lines:
            c.drawString(60, y, ln)
            y -= 20
        c.save()
        self.record(rel2, 1, 0)
        self.caf_S2_name = self.names["S2"]

    # ---- misc files ------------------------------------------------------------------
    def write_misc(self) -> None:
        r = self.rng
        misc = self.a_dir / "misc"
        misc.mkdir(parents=True, exist_ok=True)
        (misc / "voice_note.amr").write_bytes(b"#!AMR\n" + bytes(r.randrange(256) for _ in range(6000)))
        self.unsupported.append("misc/voice_note.amr")
        # image-only PDF
        bank = self.a_dir / "bank"
        bank.mkdir(parents=True, exist_ok=True)
        img = Image.new("L", (1240, 1754), 255)
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.load_default(size=30)
        except TypeError:  # old Pillow
            font = ImageFont.load_default()
        lines = ["PUNJAB NATIONAL BANK", "Statement of Account (scanned copy)", f"Account No : {self.accts['C1']}",
                 f"Name : {self.names['C1']}", "", "Date        Particulars                  Credit       Balance"]
        for i, (a, ts) in enumerate([(x["amount"], x["ts"]) for x in self.chain if x["to"] == "C1"][:14]):
            lines.append(f"{ts[8:10]}/{ts[5:7]}/{ts[:4]}   IMPS CR                     {a:,.2f}")
        y = 120
        for ln in lines:
            d.text((100, y), ln, fill=30, font=font)
            y += 52
        img = img.rotate(0.6, fillcolor=255)
        rel = "bank/scanned_C1_statement.pdf"
        img.save(self.a_dir / rel, "PDF", resolution=150.0, creationDate=FIXED_DT.timetuple(), modDate=FIXED_DT.timetuple())
        self.needs_ocr.append(rel)

    def write_big(self) -> None:
        """100,000-row CDR for the performance test (a single heavy subscriber)."""
        # own RNG + own number pool so --big never changes anything else in the data set
        r = random.Random(self.seed * 7919 + 1)
        pool = Pool(r)
        pool.used = set(self.pool.used)
        rel = "cdr/airtel_cdr_bulk_100k.csv"
        path = self.a_dir / rel
        target = pool.mobile()
        imsi = pool.imsi("40494")
        imeis = [luhn_imei(r) for _ in range(3)]
        contacts = [pool.mobile() for _ in range(900)]
        towers = self.A_towers
        t0 = datetime(2026, 1, 1)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Bharti Airtel Limited - Call Detail Records"])
            w.writerow(["Bulk CDR export (performance test)"])
            w.writerow([])
            w.writerow(["Calling No", "Called No", "Call Date", "Call Time", "Dur(s)", "Call Type", "IMEI", "IMSI",
                        "First Cell ID", "First Cell Address", "Lat", "Long", "Fwd To"])
            for i in range(100_000):
                ts = t0 + timedelta(seconds=i * 105 + r.randrange(100))
                other = r.choice(contacts)
                mo = r.random() < 0.5
                addr, lat, lon, lac, ci = r.choice(towers)
                w.writerow([target if mo else other, other if mo else target, ts.strftime("%d-%m-%Y"),
                            ts.strftime("%H:%M:%S"), r.randrange(0, 900), "MOC" if mo else "MTC", r.choice(imeis),
                            imsi, f"404-94-{lac}-{ci}", addr, f"{lat:.6f}", f"{lon:.6f}", ""])
        self.record(rel, 100_000, 0)

    # ---- case A / B ------------------------------------------------------------------
    def write_case_a(self) -> None:
        a = self.a_dir
        led = self.led
        self.write_airtel_csv(a, "cdr/airtel_cdr_suspect.csv", f"Subscriber: {self.S}   Period: 15-02-2026 to 15-04-2026",
                              self.calls_S, 9, self.A_towers)
        self.write_jio_xlsx("cdr/jio_cdr_suspect2.xlsx", self.calls_S2, 6)
        self.write_airtel_csv(a, "cdr/airtel_cdr_imei_dump.csv", f"IMEI Query: {self.imei_X}   Period: 15-02-2026 to 15-04-2026",
                              self.calls_dump, 4, self.A_towers)
        public_ips = [self.shared_ip, "106.51.74.213", "49.205.128.40", "157.45.9.171"]
        dst_pool = ["142.250.195.46", "157.240.198.60", "13.234.87.110", "13.234.87.110", "149.154.167.91",
                    "104.18.32.7", "13.234.87.110", "172.217.166.78"]
        self.fraud_site_ip = "13.234.87.110"
        rows = self.ipdr_rows(self.S, self.imei_X, 1100, public_ips, dst_pool, WINDOW_START, WINDOW_DAYS,
                              self.imei_S_personal)
        self.write_ipdr(a, "ipdr/airtel_ipdr_suspect.csv", rows, 3)
        self.build_caf()
        self.write_sbi_csv("bank/sbi_victim_statement.csv", led["victim"], 4)
        self.write_indianbank_xlsx("bank/indianbank_A1_statement.xlsx", led["A1"], 3)
        self.write_iob_pdf("bank/iob_B1_statement.pdf", led["B1"], 3)
        self.write_canara_xlsx("bank/canara_B2_statement.xlsx", led["B2"], 3)
        self.write_misc()
        if self.big:
            self.write_big()

    def write_case_b(self) -> None:
        r = self.rng
        b = self.b_dir
        b.mkdir(parents=True, exist_ok=True)
        imsi_T = self.pool.imsi("40494")
        heavy = [(self.B1_holder, 38), (self.pool.mobile(), 60), (self.pool.mobile(), 44)]
        calls = self.person_calls(self.B_suspect, imsi_T, [(self.imei_X, 0.5), (self.imei_B, 0.5)], self.B_towers,
                                  heavy, 40, 160, d0=date(2026, 3, 1), ndays=45)
        for _ in range(3):  # three more SIMs inside the same SIM box
            num, imsi = self.pool.mobile(), self.pool.imsi("40494")
            for _ in range(30):
                ts = datetime(2026, 3, 1) + timedelta(seconds=r.randrange(45 * 86400))
                calls.append(Call(num, self.pool.mobile(), "MO", ts, r.randrange(8, 70), self.imei_X, imsi,
                                  self.B_towers[3]))
        calls.sort(key=lambda c: c.ts)
        self.write_airtel_csv(b, "cdr/airtel_cdr_B_suspect.csv", f"Subscriber: {self.B_suspect}", calls, 0,
                              self.B_towers, track=False)
        public_ips = [self.shared_ip, "117.97.211.8"]
        rows = self.ipdr_rows(self.B_suspect, self.imei_B, 260, public_ips, ["142.250.195.46", "149.154.167.91",
                              "157.240.198.60"], date(2026, 3, 1), 45, self.imei_X)
        self.write_ipdr(b, "ipdr/airtel_ipdr_B.csv", rows, 0, track=False)
        # B1's statement as seen in case B (task-scam victims paying in)
        led = Ledger("IOB", self.accts["B1"], self.names["B1"], "m", self.ifsc["B1"], self.vpas["B1"])
        for _ in range(95):
            t = rand_daytime(r, date(2026, 3, 1), 45)
            amt = r.choice([1500, 2400, 3000, 5000, 7500, 9800, 12000, 15000, 22000, 31000, 48000]) * 100
            ref = rrn(r)
            pn = self.pool.name().upper()
            h = r.choice(HANDLES)
            led.add(t, credit=amt, ref=ref, narr=narr_pay("iob", "UPI", "CR", ref, pn,
                                                         vpa=pn.lower().replace(" ", ".") + "@" + h, handle=h))
            if r.random() < 0.6:
                ref2 = rrn(r)
                led.add(t + timedelta(minutes=r.randrange(4, 25)), debit=amt - 1000 * r.randrange(0, 2),
                        ref=ref2, narr=narr_pay("iob", "IMPS", "DR", ref2, self.names["C1"], self.ifsc["C1"],
                                                self.accts["C1"]))
        led.finalize(r)
        self.write_iob_pdf("bank/iob_B1_statement_caseB.pdf", led, 0, base=b, track=False)

    # ---- ground truth ------------------------------------------------------------------
    def ground_truth(self) -> dict:
        S = self.S
        valid = [c for c in self.calls_S if c.valid and c.target == S]
        voice = [c for c in valid if c.ctype in ("MO", "MT")]
        counts = Counter(c.other for c in voice)
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        assert ranked[4][1] > ranked[5][1], "top-5 contact counts must not tie with rank 6"
        top = [{"number": n, "count": c} for n, c in ranked[:5]]
        night = sum(1 for c in voice if 1 <= c.ts.hour < 4)
        fwd_days = sorted({c.ts.date().isoformat() for c in valid if c.ctype == "FWD" and c.fwd_to == self.S2})
        # SIMs per IMEI across all valid case-A CDR rows
        allc = self.calls_S + self.calls_S2 + self.calls_dump
        sims = {c.imsi for c in allc if c.imei == self.imei_X}
        assert len(sims) == 23, len(sims)
        # calls to the A1 holder 2-5 minutes before a victim->A1 transfer
        cbt = []
        for tr in self.transfers:
            for c in voice:
                if c.other == self.A1_holder and c.ctype == "MO":
                    mins = (tr["txn_ts"] - c.ts).total_seconds() / 60
                    if 2 <= mins <= 5:
                        cbt.append({"call_ts": iso(c.ts), "txn_ts": iso(tr["txn_ts"]), "minutes_before": round(mins, 4)})
        assert len(cbt) >= 4
        cbt.sort(key=lambda e: e["txn_ts"])
        return {"cases": {
            "A": {
                "crime_no": CRIME_A, "folder": "case_A", "district": "Coimbatore",
                "station": "Cyber Crime PS, Coimbatore City", "suspect_number": S, "suspect2_number": self.S2,
                "a1_holder_number": self.A1_holder, "victim_account": self.accts["victim"],
                "mule_accounts": {k: self.accts[k] for k in ("A1", "B1", "B2", "C1")},
                "mule_chain": self.chain, "victim_total_paid": 3800000.0, "top_contacts": top,
                "night_calls_01_04": night, "forwarding_days": fwd_days, "simbox_imei": self.imei_X,
                "simbox_sim_count": len(sims), "calls_before_transfers": cbt, "caf": self.caf_S,
                "tower_district": "Coimbatore", "shared_ip": self.shared_ip,
                "rejected_rows": dict(sorted(self.rejected.items())),
                "unsupported_files": sorted(self.unsupported), "needs_ocr_files": sorted(self.needs_ocr),
                "row_counts": dict(sorted(self.row_counts.items())),
            },
            "B": {
                "crime_no": CRIME_B, "folder": "case_B", "district": "Tiruppur",
                "station": "Cyber Crime PS, Tiruppur",
                "shared_with_A": {"imei": self.imei_X, "account": self.accts["B1"], "ip": self.shared_ip},
            },
        }}


FIXED_ZIP_DATE = (2026, 4, 20, 9, 0, 0)
FIXED_DT = datetime(2026, 4, 20, 9, 0, 0)


def normalise_xlsx(path: Path) -> None:
    """Rewrite an .xlsx with fixed zip timestamps so equal seeds give byte-identical files."""
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in sorted(zin.namelist()):
            zi = zipfile.ZipInfo(name, FIXED_ZIP_DATE)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            data = zin.read(name)
            if name == "docProps/core.xml":
                stamp = FIXED_DT.strftime("%Y-%m-%dT%H:%M:%SZ")
                data = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:(?:created|modified)>)",
                              rb"\g<1>" + stamp.encode() + rb"\g<2>", data)
            zout.writestr(zi, data)
    tmp.replace(path)


def generate(out: Path, seed: int = 7, big: bool = False) -> dict:
    """Generate both case folders and ground_truth.json under ``out``; returns the ground truth."""
    rl_config.invariant = 1          # reproducible PDFs
    out = Path(out)
    for sub in ("case_A", "case_B"):
        if (out / sub).exists():
            shutil.rmtree(out / sub)
    out.mkdir(parents=True, exist_ok=True)
    g = Generator(out, seed, big)
    g.a_dir.mkdir(parents=True, exist_ok=True)
    g.setup_people()
    g.build_money()
    g.build_case_a_calls()
    g.write_case_a()
    g.write_case_b()
    for x in sorted(out.rglob("*.xlsx")):
        normalise_xlsx(x)
    gt = g.ground_truth()
    (out / "ground_truth.json").write_text(json.dumps(gt, indent=2, ensure_ascii=False), encoding="utf-8")
    return gt


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate Thadayam synthetic demo data")
    ap.add_argument("--out", required=True, help="output directory (case_A, case_B, ground_truth.json)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--big", action="store_true", help="also write a 100,000-row CDR into case_A")
    args = ap.parse_args()
    gt = generate(Path(args.out), args.seed, args.big)
    a = gt["cases"]["A"]
    print(f"wrote {args.out}: suspect={a['suspect_number']} A1={a['mule_accounts']['A1']} "
          f"imei={a['simbox_imei']} shared_ip={a['shared_ip']}")


if __name__ == "__main__":
    main()
