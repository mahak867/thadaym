"""End-to-end demo setup and smoke run against the real API.

Generates the synthetic cases, resets the database, then drives the app exactly
as an officer would: create both cases, scan, parse, ask questions in Tamil and
English, open the analysis views, generate a document and an evidence pack, and
verify the audit chain as admin.

Usage (server must be running on THADAYAM_PORT, default 8765):
    python scripts/demo_setup.py [--data DIR] [--quiet]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "demo_data"))
    ap.add_argument("--port", default="8765")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    data = Path(a.data)
    if not (data / "ground_truth.json").exists():
        subprocess.run([sys.executable, str(ROOT / "synthdata" / "generate.py"), "--out", str(data), "--seed", "7"], check=True)
    gt = json.loads((data / "ground_truth.json").read_text())
    A, B = gt["cases"]["A"], gt["cases"]["B"]

    c = httpx.Client(base_url=f"http://127.0.0.1:{a.port}/api", timeout=120)
    say = (lambda *x: None) if a.quiet else print

    tok = c.post("/auth/login", json={"username": "io.kumar", "password": "Thadayam@2026"}).raise_for_status().json()["token"]
    c.headers["Authorization"] = f"Bearer {tok}"

    ids = {}
    existing = {x["crime_no"]: x["id"] for x in c.get("/cases").raise_for_status().json()}
    for key, g, desc, date in (("A", A, "Online investment fraud via WhatsApp trading group; victim lost Rs 38,00,000.", "2026-03-20"),
                               ("B", B, "Task-based part-time job scam reported from Tiruppur.", "2026-03-25")):
        if g["crime_no"] in existing:
            ids[key] = existing[g["crime_no"]]
            continue
        r = c.post("/cases", json={"crime_no": g["crime_no"], "incident_date": date, "station": g["station"],
                                   "district": g["district"], "description": desc, "folder_path": str(data / g["folder"])})
        r.raise_for_status()
        ids[key] = r.json()["id"]

    for key in ("B", "A"):
        files = c.post(f"/cases/{ids[key]}/scan").raise_for_status().json()
        ready = [f["id"] for f in files if f["status"] in ("READY", "PARSED")]
        say(f"case {key}: {len(files)} files, parsing {len(ready)}")
        for s in c.post(f"/cases/{ids[key]}/parse", json={"file_ids": ready}).raise_for_status().json():
            say(f"  {s['rel_path']:<45} {s['record_type']:<5} ok={s['rows_ok']:<6} rejected={s['rows_rejected']}")

    cid = ids["A"]
    qs = [
        f"Who are the top contacts of {A['suspect_number']}?",
        f"{A['suspect_number']} இந்த எண் இரவு 1 மணி முதல் 4 மணி வரை யாரை அழைத்தது?",
        "Where did the victim's money go?",
        f"Is IMEI {A['simbox_imei']} used with many SIM cards?",
        f"{A['suspect_number']} ka call forwarding irukka?",
        "Does this case share anything with other cases?",
        f"What is the name of the wife of {A['suspect_number']}?",  # refusal: not in records, sensitive
        "What should I do next?",
    ]
    for q in qs:
        r = c.post(f"/cases/{cid}/chat", json={"question": q}).raise_for_status().json()
        v = r.get("verification") or {}
        say(f"\nQ: {q}\nA [{r.get('lang')}, verified {v.get('passed')}/{v.get('checked')}, tools={[t['tool'] for t in r.get('tool_calls', [])]}]:\n{r['content'][:700]}")

    links = c.get(f"/cases/{cid}/links").raise_for_status().json()
    say("\ncross-case matches:", [(m["kind"], m["value"], m["other_case"]["crime_no"]) for m in links["matches"]][:6])
    trail = c.get(f"/cases/{cid}/money-trail", params={"account": A["victim_account"]}).raise_for_status().json()
    say("money trail:", len(trail["nodes"]), "nodes,", len(trail["edges"]), "edges")
    towers = c.get(f"/cases/{cid}/towers", params={"number": A["suspect_number"]}).raise_for_status().json()
    say("tower points:", len(towers))
    sugg = c.get(f"/cases/{cid}/suggestions").raise_for_status().json()
    say("suggestions:", [s["text"][:90] for s in sugg])

    tpl = {t["name"]: t for t in c.get("/templates").raise_for_status().json()}
    say("templates:", list(tpl))
    r = c.post(f"/cases/{cid}/documents", json={"template_id": next(t["id"] for n, t in tpl.items() if "elecom" in n and t["lang"] == "en"),
                                               "title": "Telecom data request - Airtel", "fields": {}})
    say("doc without fields:", r.status_code, r.json() if r.status_code == 422 else "")
    pack = c.post(f"/cases/{cid}/evidence-pack")
    say("evidence pack:", pack.status_code, len(pack.content), "bytes")

    adm = httpx.Client(base_url=c.base_url, timeout=60)
    at = adm.post("/auth/login", json={"username": "admin", "password": "Admin@2026"}).raise_for_status().json()["token"]
    adm.headers["Authorization"] = f"Bearer {at}"
    say("admin chat attempt:", adm.post(f"/cases/{cid}/chat", json={"question": "hi"}).status_code)
    say("audit verify:", adm.get("/admin/audit/verify").raise_for_status().json())
    print(json.dumps({"case_ids": ids}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
