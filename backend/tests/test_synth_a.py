"""Synthetic data generator: determinism, schema and planted facts."""
import json
import subprocess
import sys
from datetime import datetime

from a_fixtures import REPO, a_synth, fingerprint, load_generator  # noqa: F401

GT_A_KEYS = {"crime_no", "folder", "district", "station", "suspect_number", "suspect2_number", "a1_holder_number",
             "victim_account", "mule_accounts", "mule_chain", "victim_total_paid", "top_contacts",
             "night_calls_01_04", "forwarding_days", "simbox_imei", "simbox_sim_count", "calls_before_transfers",
             "caf", "tower_district", "shared_ip", "rejected_rows", "unsupported_files", "needs_ocr_files",
             "row_counts"}


def test_ground_truth_schema(a_synth):
    gt = json.loads((a_synth.root / "ground_truth.json").read_text())
    assert set(gt) == {"cases"} and set(gt["cases"]) == {"A", "B"}
    a, b = gt["cases"]["A"], gt["cases"]["B"]
    assert set(a) == GT_A_KEYS
    assert set(b) == {"crime_no", "folder", "district", "station", "shared_with_A"}
    assert a["crime_no"] == "CCW/CBE/2026/0451" and b["crime_no"] == "CCW/TPR/2026/0112"
    assert set(a["mule_accounts"]) == {"A1", "B1", "B2", "C1"}
    assert set(a["caf"]) == {"number", "name", "address", "id_type", "id_number"}
    assert set(b["shared_with_A"]) == {"imei", "account", "ip"}
    assert a["victim_total_paid"] == 3800000.0 and a["simbox_sim_count"] == 23
    assert a["tower_district"] == "Coimbatore"


def test_planted_money_chain(a_synth):
    a = a_synth.a
    chain = a["mule_chain"]
    # chain nodes are role names (victim, A1, B1, B2, C1); victim->A1 are the six payments
    v = [e for e in chain if e["from"] == "victim"]
    assert len(v) == 6 and sum(e["amount"] for e in v) == 3800000.0
    a1_out = [e for e in chain if e["from"] == "A1"]
    assert {e["to"] for e in a1_out} == {"B1", "B2"} and len(a1_out) == 12
    # every victim payment is forwarded in full within 5-20 minutes of it
    for e in v:
        t0 = datetime.fromisoformat(e["ts"])
        legs = [x for x in a1_out if 5 * 60 <= (datetime.fromisoformat(x["ts"]) - t0).total_seconds() <= 20 * 60]
        assert len(legs) >= 2
    cash = [e for e in chain if e["to"] == "C1"]
    assert cash and {e["amount"] for e in cash} <= {49000.0, 100000.0}
    assert {e["from"] for e in cash} == {"B1", "B2"}


def test_planted_calls_and_counts(a_synth):
    a = a_synth.a
    assert len(a["calls_before_transfers"]) >= 4
    for c in a["calls_before_transfers"]:
        assert 2 <= c["minutes_before"] <= 5
    assert len(a["top_contacts"]) == 5
    counts = [t["count"] for t in a["top_contacts"]]
    assert counts == sorted(counts, reverse=True)
    assert a["night_calls_01_04"] >= 50
    assert len(a["forwarding_days"]) == 2
    assert sum(a["rejected_rows"].values()) == 37
    assert a["unsupported_files"] and a["needs_ocr_files"]
    assert a["caf"]["address"].endswith("Madurai - 625009")
    assert a["shared_ip"] == a_synth.b["shared_with_A"]["ip"]
    assert a["mule_accounts"]["B1"] == a_synth.b["shared_with_A"]["account"]
    assert a["simbox_imei"] == a_synth.b["shared_with_A"]["imei"]


def test_files_exist_and_layouts_vary(a_synth):
    root = a_synth.root / "case_A"
    for rel in a_synth.a["row_counts"]:
        assert (root / rel).is_file(), rel
    assert (root / a_synth.a["unsupported_files"][0]).is_file()
    head = (root / "cdr/airtel_cdr_suspect.csv").read_text().splitlines()
    assert any(ln.startswith("Calling No,Called No,Call Date,Call Time,Dur(s),Call Type") for ln in head[:6])
    assert (root / "cdr/jio_cdr_suspect2.xlsx").read_bytes()[:2] == b"PK"
    assert (root / "bank/iob_B1_statement.pdf").read_bytes()[:4] == b"%PDF"
    assert a_synth.b["folder"] == "case_B" and (a_synth.root / "case_B").is_dir()


def test_deterministic_and_seed_sensitive(tmp_path):
    gen = load_generator()
    gt1 = gen.generate(tmp_path / "one", seed=11)
    gt2 = gen.generate(tmp_path / "two", seed=11)
    gt3 = gen.generate(tmp_path / "three", seed=12)
    f1 = {k: v[0] for k, v in fingerprint(tmp_path / "one").items()}
    f2 = {k: v[0] for k, v in fingerprint(tmp_path / "two").items()}
    assert f1 == f2 and gt1 == gt2
    assert gt3["cases"]["A"]["suspect_number"] != gt1["cases"]["A"]["suspect_number"]


def test_cli_and_big_flag(tmp_path):
    out = tmp_path / "cli"
    r = subprocess.run([sys.executable, str(REPO / "synthdata" / "generate.py"), "--out", str(out), "--seed", "7",
                        "--big"], capture_output=True, text=True, check=True)
    assert "suspect=" in r.stdout
    gt = json.loads((out / "ground_truth.json").read_text())
    rc = gt["cases"]["A"]["row_counts"]["cdr/airtel_cdr_bulk_100k.csv"]
    assert rc == {"read": 100000, "ok": 100000}
    lines = (out / "case_A/cdr/airtel_cdr_bulk_100k.csv").read_text().splitlines()
    assert len(lines) == 100000 + 4
