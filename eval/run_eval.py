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
  citation_correctness  share of citations (over all answered, non-refused questions) that resolve to a real row of the stated
                    table and case (file, sheet, row/page match) AND whose row contains at least one non-count fact
                    (phone, account, IMEI, IP, date, time, amount, reference) of the answer line(s) carrying its [n] marker
  answers_fully_cited  share of answered, non-refused questions in which every phone/account/IMEI/IP/date/time/amount/
                    reference literal in the text is found in the union of the rows the answer cites. Bare counts and
                    section numbers are excluded (they are computed by the database / code, not copied from a row),
                    as is the crime number echoed in the answer.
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


_CITE_TABLES = {"cdr", "ipdr", "caf", "bank_txn"}   # row tables; evidence_files and cases (case record) are handled separately
_MARK_RE = re.compile(r"\[(\d+(?:\s*[,\-–]\s*\d+)*)\]")


def _marks(line: str) -> set[int]:
    out: set[int] = set()
    for m in _MARK_RE.finditer(line):
        body = m.group(1)
        rng = re.fullmatch(r"\s*(\d+)\s*[\-–]\s*(\d+)\s*", body)
        if rng:
            out.update(range(int(rng[1]), int(rng[2]) + 1))
        else:
            out.update(int(n) for n in re.findall(r"\d+", body))
    return out


def _row_facts(row: dict) -> list[str]:
    facts = []
    for k, v in row.items():
        if v is None or k in ("id", "case_id", "file_id"):
            continue
        facts.append(str(v))
    return facts


def _literals(text: str, facts: list[str]) -> set[tuple[str, str]]:
    """(kind, value) literals of `text` that are backed by `facts` (count literals excluded)."""
    from thadayam.agent.verifier import verify
    allv = {(f["kind"], f["value"]) for f in verify(text, [], [])["failed"]}
    bad = {(f["kind"], f["value"]) for f in verify(text, [{"facts": facts}], [])["failed"]}
    return {x for x in allv - bad if x[0] != "count"}


def _all_literals(text: str) -> set[tuple[str, str]]:
    from thadayam.agent.verifier import verify
    return {(f["kind"], f["value"]) for f in verify(text, [], [])["failed"] if f["kind"] != "count"}


def check_citations(conn, case_id: int, res: dict) -> dict:
    """Resolve every citation of an answer against the database and test that its row supports the text it is attached to."""
    text, cites = res["content"], res.get("citations") or []
    crime = (conn.execute("SELECT crime_no FROM cases WHERE id=%s", (case_id,)).fetchone() or {}).get("crime_no") or ""
    text_nc = text.replace(crime, " ") if crime else text
    lines = [l for l in text_nc.splitlines() if l.strip()]
    detail, rowfacts = [], {}
    for i, c in enumerate(cites, 1):
        t, rid = c.get("table"), c.get("row_id")
        d = {"n": i, "table": t, "row_id": rid, "resolved": False, "supported": False, "reason": None}
        row = None
        if t in _CITE_TABLES and isinstance(rid, int):
            # the row must exist; a row of ANOTHER case is a legitimate cross-case citation (FR-2) and is flagged, not rejected
            row = conn.execute(f"SELECT t.*, f.rel_path AS _file FROM {t} t JOIN evidence_files f ON f.id=t.file_id WHERE t.id=%s", (rid,)).fetchone()
            if row is not None:
                d["cross_case"] = row["case_id"] != case_id
        elif t == "evidence_files" and isinstance(rid, int):
            row = conn.execute("SELECT e.*, e.rel_path AS _file FROM evidence_files e WHERE e.id=%s AND e.case_id=%s", (rid, case_id)).fetchone()
        elif t == "cases" and rid == case_id:
            row = conn.execute("SELECT c.*, 'case record ' || c.crime_no AS _file FROM cases c WHERE c.id=%s", (rid,)).fetchone()
        if row is None:
            d["reason"] = "row not found in the stated table (or case record)"
        else:
            same = row["_file"] == c.get("file") and row.get("sheet") == c.get("sheet") \
                and row.get("row_no") == c.get("row_no") and row.get("page_no") == c.get("page_no")
            if not same:
                d["reason"] = "file/sheet/row/page of citation does not match the row"
            else:
                d["resolved"] = True
                facts = _row_facts({k: v for k, v in row.items() if k != "_file"})
                rowfacts[i] = facts
                seg = " ".join(l for l in lines if i in _marks(l))
                if not seg:
                    d["reason"] = "citation not referenced by any [n] marker in the text"
                else:
                    ok = _literals(_MARK_RE.sub(" ", seg), facts)
                    if ok:
                        d["supported"] = True
                    else:
                        d["reason"] = "cited row contains none of the facts on its line" if _all_literals(_MARK_RE.sub(" ", seg)) \
                            else "its line states no checkable fact (phone/account/date/time/amount/IP)"
        detail.append(d)
    # whole-answer check: every non-count literal must be backed by some cited (resolved) row
    union = [f for fl in rowfacts.values() for f in fl]
    body = _MARK_RE.sub(" ", text_nc)
    lits = _all_literals(body)
    unbacked = sorted(lits - _literals(body, union)) if lits else []
    return {"n_citations": len(cites), "n_resolved": sum(d["resolved"] for d in detail), "n_supported": sum(d["supported"] for d in detail), "n_cross_case": sum(bool(d.get("cross_case")) for d in detail),
            "fully_cited": not unbacked, "unbacked": [f"{k}:{v}" for k, v in unbacked][:12], "n_literals": len(lits),
            "bad": [d for d in detail if not d["supported"]][:8]}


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
        if not r["refused"]:
            r["cit"] = check_citations(conn, case_id, res)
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
    ansd = [r for r in rows if "cit" in r]                         # answered (non-refused) questions
    n_c = sum(r["cit"]["n_citations"] for r in ansd)
    n_res = sum(r["cit"]["n_resolved"] for r in ansd)
    n_sup = sum(r["cit"]["n_supported"] for r in ansd)
    cit = {"citation_correctness": round(n_sup / n_c, 4) if n_c else None,
           "citations_resolved": round(n_res / n_c, 4) if n_c else None,
           "citations_total": n_c, "citations_cross_case": sum(r["cit"]["n_cross_case"] for r in ansd), "citations_supported": n_sup,
           "answers_fully_cited": rate(ansd, lambda r: r["cit"]["fully_cited"]),
           "answers_checked": len(ansd),
           "answers_without_citations": sum(1 for r in ansd if r["cit"]["n_citations"] == 0),
           "citation_failures": [{"id": r["id"], "bad": r["cit"]["bad"], "unbacked": r["cit"]["unbacked"]}
                                 for r in ansd if r["cit"]["bad"] or not r["cit"]["fully_cited"]][:40]}
    return {**cit, "accuracy": rate(ans, lambda r: r["correct"]), "refusal_correct": rate(un, lambda r: r["correct"]),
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
    ap.add_argument("--md", help="also write a markdown summary to this path")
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
    head = {k: res[k] for k in ("accuracy", "refusal_correct", "fabrication_rate", "citation_correctness", "answers_fully_cited", "by_lang", "n", "p50_ms", "p95_ms", "model")}
    if a.md:
        pct = lambda v: "n/a" if v is None else f"{v * 100:.1f}%"  # noqa: E731
        Path(a.md).write_text(
            f"# Eval summary ({Path(a.questions).name})\n\n| Metric | Value |\n|---|---|\n"
            f"| Accuracy | {pct(res['accuracy'])} |\n| Correct refusal | {pct(res['refusal_correct'])} |\n| Fabrication rate | {pct(res['fabrication_rate'])} |\n"
            f"| Citation correctness | {pct(res['citation_correctness'])} ({res['citations_supported']}/{res['citations_total']} citations; "
            f"{pct(res['citations_resolved'])} resolve) |\n| Answers fully cited | {pct(res['answers_fully_cited'])} (of {res['answers_checked']} answered) |\n"
            f"| p50 / p95 latency | {res['p50_ms']} / {res['p95_ms']} ms |\n", encoding="utf-8")
    print(json.dumps(head, ensure_ascii=False, indent=1))
    return res


if __name__ == "__main__":
    main()
