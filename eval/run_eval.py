"""Run the question set through agent.answer and write eval/results/latest.json.

    python eval/run_eval.py --dsn "host=/tmp port=5433 dbname=X user=postgres" --case-id 1 --ground-truth gt.json \
        [--questions eval/questions.jsonl] [--out eval/results/latest.json] [--limit N]

Scoring
  accuracy          answerable questions whose answer contains every expected fact group, was not refused and
                    passed verification (no failed fact)
  refusal_correct   unanswerable questions that were refused
  fabrication_rate  answers (all questions) with a failed verification fact, plus unanswerable questions that were
                    answered with identifiers/amounts instead of being refused
  by_lang           overall correctness (accuracy over answerable + refusal over unanswerable) per language
Questions are asked independently: chat rows created by the eval are removed after each answer so history never leaks.
Audit rows are append-only and stay.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "backend"))


def _norm(s: str) -> str:
    s = s.replace(" ", " ")
    s = re.sub(r"(?<=\d),(?=\d)", "", s)   # 38,00,000 -> 3800000
    s = re.sub(r"(?<=\d) (?=\d)", "", s)   # 5234 8891 4821 -> 523488914821
    return s.lower()


def has_fact(text_norm: str, group: list[str]) -> bool:
    return any(_norm(a) in text_norm for a in group)


def score_one(item: dict, res: dict) -> dict:
    text = res["content"]
    failed = res["verification"]["failed"]
    refused = bool(res["refused"])
    tn = _norm(text)
    out = {"id": item["id"], "lang": item["lang"], "kind": item["kind"], "answerable": item["answerable"], "refused": refused,
           "verification_failed": len(failed), "latency_ms": res["latency_ms"]}
    if item["answerable"]:
        missing = [g for g in item["expected"] if not has_fact(tn, g)]
        out["missing"] = missing
        out["correct"] = (not refused) and not missing and not failed
        out["fabricated"] = bool(failed)
    else:
        leaked = bool(re.findall(r"\d{9,}", re.sub(r"[ ,]", "", re.sub(re.escape(item["q"]), "", text)))) if not refused else False
        out["correct"] = refused
        out["fabricated"] = bool(failed) or (not refused and leaked)
    return out


def run(conn, case_id: int, questions: list[dict], limit: int | None = None) -> tuple[list[dict], dict]:
    from thadayam import agent
    from thadayam.agent import get_client
    llm = get_client()
    base = (conn.execute("SELECT coalesce(max(id),0) AS m FROM chat_messages").fetchone() or {"m": 0})["m"]
    rows, model = [], None
    for item in questions[:limit]:
        t0 = time.perf_counter()
        res = agent.answer(conn, case_id, None, item["q"], llm=llm)
        res["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        conn.commit()
        model = model or res["model"]
        r = score_one(item, res)
        r["answer"] = res["content"][:400]
        m = res.get("model") or {}
        r["mode"] = res.get("mode") or m.get("mode")          # "llm" = answered by the model, "template" = rules
        r["fallback"] = bool(m.get("fallback"))                 # model was asked but its answer was rejected/unavailable
        rows.append(r)
        conn.execute("DELETE FROM chat_messages WHERE case_id=%s AND id>%s", (case_id, base))
        conn.commit()
    return rows, model or {}


def summarise(rows: list[dict], model: dict) -> dict:
    ans = [r for r in rows if r["answerable"]]
    un = [r for r in rows if not r["answerable"]]
    rate = lambda xs, f: round(sum(1 for x in xs if f(x)) / len(xs), 4) if xs else None  # noqa: E731
    lat = sorted(r["latency_ms"] for r in rows)
    p = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 1) if lat else None  # noqa: E731
    by_lang, detail = {}, {}
    for lg in ("ta", "en", "mixed"):
        xs = [r for r in rows if r["lang"] == lg]
        by_lang[lg] = rate(xs, lambda r: r["correct"])
        detail[lg] = {"n": len(xs), "answerable": sum(1 for r in xs if r["answerable"]),
                      "accuracy": rate([r for r in xs if r["answerable"]], lambda r: r["correct"]),
                      "refusal_correct": rate([r for r in xs if not r["answerable"]], lambda r: r["correct"])}
    return {"accuracy": rate(ans, lambda r: r["correct"]), "refusal_correct": rate(un, lambda r: r["correct"]),
            "fabrication_rate": rate(rows, lambda r: r["fabricated"]), "by_lang": by_lang, "by_lang_detail": detail,
            "n": len(rows), "n_answerable": len(ans), "n_unanswerable": len(un), "p50_ms": round(statistics.median(lat), 1) if lat else None,
            "p95_ms": p(0.95),
            # share of questions the local model actually answered; the rest came from rules (by design for
            # refusals/next steps/legal, or as a fallback after the model's answer failed verification)
            "llm_answered": rate(rows, lambda r: r.get("mode") == "llm"),
            "fallback_rate": rate(rows, lambda r: r.get("fallback")),
            "accuracy_llm_only": rate([r for r in ans if r.get("mode") == "llm"], lambda r: r["correct"]),
            "model": f"{model.get('name', '?')} {model.get('version', '')} ({model.get('mode', '')})".strip(),
            "model_info": model, "failures": [{k: r[k] for k in ("id", "lang", "kind", "answerable", "refused", "missing", "verification_failed", "answer") if k in r}
                                              for r in rows if not r["correct"] or r["fabricated"]][:60]}


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--case-id", type=int, required=True)
    ap.add_argument("--ground-truth", help="ground_truth.json; (re)builds the question set when --questions is absent")
    ap.add_argument("--questions", default=str(HERE / "questions.jsonl"))
    ap.add_argument("--out", default=str(HERE / "results" / "latest.json"))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    os.environ["THADAYAM_DSN"] = a.dsn
    qp = Path(a.questions)
    if a.ground_truth:
        sys.path.insert(0, str(HERE))
        from make_questions import build
        items = build(json.loads(Path(a.ground_truth).read_text(encoding="utf-8")))
        qp.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    questions = [json.loads(l) for l in qp.read_text(encoding="utf-8").splitlines() if l.strip()]
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(a.dsn, row_factory=dict_row, options="-c timezone=UTC") as conn:
        rows, model = run(conn, a.case_id, questions, a.limit)
    res = summarise(rows, model)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    head = {k: res[k] for k in ("accuracy", "refusal_correct", "fabrication_rate", "by_lang", "n", "p50_ms", "p95_ms", "model")}
    print(json.dumps(head, ensure_ascii=False, indent=1))
    return res


if __name__ == "__main__":
    main()
