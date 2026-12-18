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
                    (phone, account, IMEI, IP, date, time, amount, reference) of the answer line(s) carrying its [n] marker, or
                    whose line quotes verbatim a text value of the row (a name, address, file path: lines that state only a
                    count and a name have no numeric fact to compare), or whose line states a total equal to the sum of the
                    citation's rows (see below)
  answers_fully_cited  share of answered, non-refused questions in which every phone/account/IMEI/IP/date/time/amount/
                    reference literal in the text is found in the union of the rows the answer cites. Bare counts and
                    section numbers are excluded (they are computed by the database / code, not copied from a row),
                    as is the crime number echoed in the answer. Three honest exceptions, each checked, not assumed:
                    (1) a literal that is an echoed tool parameter (the window "01:00-04:00" or the floor "10,000" the user or the
                    tool applied) is a query input, not a claim about the evidence; (2) a masked ID (XXXXXXXX8494) is backed when its
                    last 4 digits are those of the id_number of a cited CAF row; (3) a computed TOTAL is backed only when it equals
                    the sum of the amounts (credit+debit, or credits only, or debits only) of the bank rows cited ON THAT LINE. A
                    citation may carry `row_ids` (an aggregate citation: one marker for the rows that were summed); every row id is
                    resolved and must belong to the case, so a total can never be backed by rows that do not add up.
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
        if isinstance(v, str):    # numbers embedded in text fields (a case description "...lost Rs 38,00,000", a CAF address) are in the row too
            facts += [t.rstrip(",.") for t in re.findall(r"\d[\d,]*(?:\.\d+)?", v)]
    return facts


def _quotes(seg: str, facts: list[str]) -> bool:
    """The line quotes, verbatim, a text value (5+ characters, with a letter: a name, address, file path, status) of the cited row."""
    low = seg.casefold()
    return any(len(f) >= 5 and re.search(r"[A-Za-z]", f) and f.casefold() in low for f in facts)


def _literals(text: str, facts: list[str]) -> set[tuple[str, str]]:
    """(kind, value) literals of `text` that are backed by `facts` (count literals excluded)."""
    from thadayam.agent.verifier import verify
    allv = {(f["kind"], f["value"]) for f in verify(text, [], [])["failed"]}
    bad = {(f["kind"], f["value"]) for f in verify(text, [{"facts": facts}], [])["failed"]}
    return {x for x in allv - bad if x[0] != "count"}


def _all_literals(text: str) -> set[tuple[str, str]]:
    from thadayam.agent.verifier import verify
    return {(f["kind"], f["value"]) for f in verify(text, [], [])["failed"] if f["kind"] != "count"}


_MASKED = re.compile(r"^[Xx*#\u2022]{4,}(\d{4})$")
_AMT_DIGITS = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _amount_value(lit: str):
    from decimal import Decimal
    m = _AMT_DIGITS.search(lit)
    return Decimal(m.group(0).replace(",", "").rstrip(".")) if m else None


def _line_sums(rows: list[dict]) -> set:
    """Amounts a total on a line may legitimately equal: sums of the cited bank rows (credit+debit, credits, debits)."""
    from decimal import Decimal
    out = set()
    if rows:
        for k in (lambda r: r["credit"] + r["debit"], lambda r: r["credit"], lambda r: r["debit"]):
            out.add(sum((Decimal(k(r)) for r in rows), Decimal(0)).normalize())
    return {x for x in out if x != 0}


def check_citations(conn, case_id: int, res: dict) -> dict:
    """Resolve every citation of an answer against the database and test that its row supports the text it is attached to."""
    from thadayam.analysis.common import collect_facts
    text, cites = res["content"], res.get("citations") or []
    crime = (conn.execute("SELECT crime_no FROM cases WHERE id=%s", (case_id,)).fetchone() or {}).get("crime_no") or ""
    text_nc = text.replace(crime, " ") if crime else text
    lines = [l for l in text_nc.splitlines() if l.strip()]
    echo = collect_facts([c.get("params") for c in res.get("tool_calls") or []])   # query inputs echoed by the answer (window, floor, dates asked)
    detail, rowfacts, rowsets, last4 = [], {}, {}, set()
    for i, c in enumerate(cites, 1):
        t, rid = c.get("table"), c.get("row_id")
        d = {"n": i, "table": t, "row_id": rid, "resolved": False, "supported": False, "reason": None}
        row, extra_rows = None, []
        if t in _CITE_TABLES and isinstance(rid, int):
            # the row must exist; a row of ANOTHER case is a legitimate cross-case citation (FR-2) and is flagged, not rejected
            row = conn.execute(f"SELECT t.*, f.rel_path AS _file FROM {t} t JOIN evidence_files f ON f.id=t.file_id WHERE t.id=%s", (rid,)).fetchone()
            if row is not None:
                d["cross_case"] = row["case_id"] != case_id
            ids = c.get("row_ids")
            if row is not None and ids:                       # aggregate citation: every summed row must exist in this case
                got = conn.execute(f"SELECT t.* FROM {t} t WHERE t.id = ANY(%s) AND t.case_id=%s", (list(ids), case_id)).fetchall()
                if t != "bank_txn" or len(got) != len(set(ids)) or rid not in set(ids):
                    row = None
                    d["reason"] = "aggregate citation: row_ids do not all resolve in this case"
                else:
                    extra_rows = got
        elif t == "evidence_files" and isinstance(rid, int):
            row = conn.execute("SELECT e.*, e.rel_path AS _file FROM evidence_files e WHERE e.id=%s AND e.case_id=%s", (rid, case_id)).fetchone()
        elif t == "cases" and rid == case_id:
            row = conn.execute("SELECT c.*, 'case record ' || c.crime_no AS _file FROM cases c WHERE c.id=%s", (rid,)).fetchone()
        if row is None:
            d["reason"] = d["reason"] or "row not found in the stated table (or case record)"
        else:
            same = row["_file"] == c.get("file") and row.get("sheet") == c.get("sheet") \
                and row.get("row_no") == c.get("row_no") and row.get("page_no") == c.get("page_no")
            if not same:
                d["reason"] = "file/sheet/row/page of citation does not match the row"
            else:
                d["resolved"] = True
                facts = _row_facts({k: v for k, v in row.items() if k != "_file"})
                for x in extra_rows:
                    facts += _row_facts(dict(x))
                rowfacts[i] = facts
                rowsets[i] = extra_rows or ([row] if t == "bank_txn" else [])
                if t == "caf" and row.get("id_number"):
                    last4.add(re.sub(r"\D", "", str(row["id_number"]))[-4:])
                seg = " ".join(l for l in lines if i in _marks(l))
                if not seg:
                    d["reason"] = "citation not referenced by any [n] marker in the text"
                else:
                    segb = _MARK_RE.sub(" ", seg)
                    ok = _literals(segb, facts)
                    if not ok and rowsets[i]:                 # a total on the line equal to the sum of this citation's rows
                        ok = {x for x in _all_literals(segb) if x[0] == "amount" and _amount_value(x[1]) in _line_sums(rowsets[i])}
                    if ok or _quotes(segb, facts):
                        d["supported"] = True
                    else:
                        d["reason"] = "cited row contains none of the facts on its line" if _all_literals(segb) \
                            else "its line states no checkable fact (phone/account/date/time/amount/IP)"
        detail.append(d)
    # whole-answer check, line by line: every non-count literal must be backed by a cited (resolved) row, be an echoed
    # query parameter, be a masked ID whose last 4 digits match a cited CAF row, or be a total equal to the sum of the bank rows cited on its line
    union = [f for fl in rowfacts.values() for f in fl] + echo
    unbacked, n_lits = set(), 0
    for l in lines:
        body = _MARK_RE.sub(" ", l)
        lits = _all_literals(body)
        if not lits:
            continue
        n_lits += len(lits)
        bad = lits - _literals(body, union)
        if bad:
            on_line = {j for j in _marks(l) if j in rowsets}
            rws = {r["id"]: r for j in on_line for r in rowsets[j]}.values()
            sums = _line_sums(list(rws))                      # rows cited on the line, together ...
            for j in on_line:
                sums |= _line_sums(rowsets[j])                # ... or one citation's rows (an aggregate citation)
            for k, v in list(bad):
                m = _MASKED.match(v)
                if m and m.group(1) in last4:
                    bad.discard((k, v))
                elif k == "amount" and _amount_value(v) in sums:
                    bad.discard((k, v))
        unbacked |= bad
    unbacked = sorted(unbacked)
    return {"n_citations": len(cites), "n_resolved": sum(d["resolved"] for d in detail), "n_supported": sum(d["supported"] for d in detail), "n_cross_case": sum(bool(d.get("cross_case")) for d in detail),
            "n_unreferenced": sum(1 for d in detail if d["reason"] == "citation not referenced by any [n] marker in the text"),
            "fully_cited": not unbacked, "unbacked": [f"{k}:{v}" for k, v in unbacked][:12], "n_literals": n_lits,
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
           "citations_unreferenced": sum(r["cit"]["n_unreferenced"] for r in ansd),   # returned with the answer but never marked in its text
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
