"""Eval harness: question generation from ground_truth.json and a scored run on the fixture."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from b_fixtures import TEST_DSN, conn, demo, dump_ground_truth  # noqa: F401

EVAL = Path(__file__).resolve().parents[2] / "eval"
sys.path.insert(0, str(EVAL))
import make_questions  # noqa: E402
import run_eval  # noqa: E402


@pytest.fixture(scope="module")
def gt(tmp_path_factory, demo):
    p = tmp_path_factory.mktemp("gt") / "ground_truth.json"
    dump_ground_truth(str(p))
    return p


def test_question_set_shape(gt):
    items = make_questions.build(json.loads(gt.read_text()))
    assert len(items) >= 200
    un = [i for i in items if not i["answerable"]]
    assert 0.15 <= len(un) / len(items) <= 0.30
    assert {i["lang"] for i in items} == {"en", "ta", "mixed"}
    assert all(i["expected"] for i in items if i["answerable"])
    assert len({i["id"] for i in items}) == len(items)
    assert make_questions.indian(3800000) == "38,00,000" and make_questions.indian(999) == "999"


def test_eval_run_scores(gt, conn, demo, tmp_path):
    out = tmp_path / "latest.json"
    res = run_eval.main(["--dsn", TEST_DSN, "--case-id", str(demo.case_a), "--ground-truth", str(gt), "--questions", str(tmp_path / "q.jsonl"), "--out", str(out)])
    saved = json.loads(out.read_text())
    for k in ("accuracy", "refusal_correct", "fabrication_rate", "by_lang", "n", "p50_ms", "model"):
        assert k in saved
    assert set(saved["by_lang"]) == {"ta", "en", "mixed"}
    assert saved["n"] >= 200 and saved["accuracy"] >= 0.95 and saved["refusal_correct"] >= 0.95 and saved["fabrication_rate"] <= 0.02
    assert res["p50_ms"] is not None
    # eval leaves no chat rows behind
    assert conn.execute("SELECT count(*) AS n FROM chat_messages WHERE content = 'Show the call details of 9111122223'").fetchone()["n"] == 0


def test_score_one_detects_missing_and_fabrication():
    item = {"id": "q1", "lang": "en", "kind": "x", "q": "q", "answerable": True, "expected": [["38,00,000", "3800000"]]}
    ok = {"content": "paid ₹38,00,000 [1]", "verification": {"failed": []}, "refused": False, "latency_ms": 1}
    assert run_eval.score_one(item, ok)["correct"]
    bad = {**ok, "content": "paid ₹39,00,000", "verification": {"failed": [{"kind": "amount", "value": "3900000"}]}}
    r = run_eval.score_one(item, bad)
    assert not r["correct"] and r["fabricated"]
    un = {"id": "q2", "lang": "en", "kind": "x", "q": "details of 9111122223", "answerable": False, "expected": []}
    assert run_eval.score_one(un, {"content": "This is not in the case records", "verification": {"failed": []}, "refused": True, "latency_ms": 1})["correct"]
    r = run_eval.score_one(un, {"content": "9111122223 called 9444400001", "verification": {"failed": []}, "refused": False, "latency_ms": 1})
    assert not r["correct"] and r["fabricated"]
