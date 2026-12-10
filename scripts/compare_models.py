"""Compare local language models for Thadayam's local-model mode on the same question sets (FR-15 evaluation).

Runs every question set once in rules mode (the baseline), then once per model through a local Ollama server,
and writes a comparison table to eval/results/model_comparison.md (plus .json with all the numbers).

Prerequisites (on the laptop that will run the demo):
  1. PostgreSQL running with the demo case loaded:   python scripts/demo_setup.py
  2. Ollama installed and running (https://ollama.com), listening on 127.0.0.1:11434
  3. The models pulled, or pass --pull to pull them here (several GB each, needs internet once)

Usage (from the project root, with the project's Python environment active):
  python scripts/compare_models.py --pull                      # default 4 models, 60-question sample per set
  python scripts/compare_models.py --models qwen2.5:7b-instruct qwen2.5:3b-instruct --sample 0   # all questions
  python scripts/compare_models.py --dsn "host=localhost port=5432 dbname=thadayam user=postgres" --case-id 1

On a CPU-only laptop a 7B model takes roughly 10-30 s per answer, so the full sets (509 questions) take hours
per model. The default --sample 60 draws a fixed, language-balanced sample from each set (the same questions for
every model) and takes about 30-60 minutes per model. Use --sample 0 for the final numbers.

What the columns mean
  accuracy        answerable questions answered with every expected fact, not refused, and passing the fact checker
  refusal         unanswerable questions correctly refused
  fabrication     answers stating a value that is not in the records, or answering an unanswerable question
  model answered  share of questions the model itself answered; the rest came from rules, either by design
                  (refusals, next steps, legal, case summary) or as a fallback after the model's answer failed the
                  fact checker or the model was unavailable
  fallback        share of questions where the model was asked but its answer was rejected or it did not respond
  accuracy (model only)  accuracy over the answerable questions the model itself answered: the fairest measure of
                  the model, because rules fallbacks would otherwise hide its mistakes
Everything runs on this machine. Nothing is sent to any external service.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
RESULTS = EVAL / "results" / "models"
OLLAMA = os.environ.get("THADAYAM_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_MODELS = ["qwen2.5:7b-instruct", "qwen2.5:3b-instruct", "llama3.1:8b-instruct-q4_K_M", "gemma2:9b-instruct-q4_K_M"]
SETS = {"generated": EVAL / "questions.jsonl", "heldout": EVAL / "heldout_questions.jsonl"}


def ollama_models() -> set[str] | None:
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=3) as r:
            return {m["name"] for m in json.load(r).get("models", [])}
    except OSError:
        return None


def pull(model: str) -> bool:
    print(f"  pulling {model} (one-time download) ...", flush=True)
    req = urllib.request.Request(f"{OLLAMA}/api/pull", data=json.dumps({"name": model, "stream": False}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=7200) as r:
            return json.load(r).get("status") == "success"
    except OSError as e:
        print(f"  pull failed: {e}")
        return False


def warm_up(model: str) -> float | None:
    """Load the model into memory once so the first question is not charged the load time; returns seconds taken."""
    t0 = time.perf_counter()
    req = urllib.request.Request(f"{OLLAMA}/api/generate", data=json.dumps({"model": model, "prompt": "ok", "stream": False,
                                 "options": {"num_predict": 1}}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            r.read()
        return round(time.perf_counter() - t0, 1)
    except OSError as e:
        print(f"  warm-up failed: {e}")
        return None


def sample(path: Path, n: int, seed: int = 26) -> Path:
    """Fixed, language-balanced sample (same questions for every model); n=0 means the whole set."""
    items = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not n or n >= len(items):
        return path
    rng = random.Random(seed)
    by_lang: dict[str, list] = {}
    for it in items:
        by_lang.setdefault(it["lang"], []).append(it)
    per = max(1, n // len(by_lang))
    picked = []
    for lang in sorted(by_lang):
        xs = by_lang[lang][:]
        rng.shuffle(xs)
        # keep the answerable/unanswerable mix of the full set
        un = [x for x in xs if not x["answerable"]]
        k_un = round(per * len(un) / len(xs))
        picked += un[:k_un] + [x for x in xs if x["answerable"]][: per - k_un]
    picked.sort(key=lambda x: x["id"])
    out = RESULTS / f"sample_{path.stem}_{n}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in picked), encoding="utf-8")
    return out


def run_eval(label: str, qset: Path, out: Path, env_extra: dict, dsn: str, case_id: int) -> dict | None:
    env = {**os.environ, **env_extra, "THADAYAM_DSN": dsn}
    cmd = [sys.executable, str(EVAL / "run_eval.py"), "--dsn", dsn, "--case-id", str(case_id), "--questions", str(qset), "--out", str(out)]
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(ROOT / "backend"), env=env, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0 or not out.exists():
        print(f"  {label}: FAILED\n{p.stderr[-2000:]}")
        return None
    res = json.loads(out.read_text(encoding="utf-8"))
    res["wall_minutes"] = round((time.perf_counter() - t0) / 60, 1)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def machine() -> dict:
    info = {"os": f"{platform.system()} {platform.release()}", "cpu": platform.processor() or platform.machine(),
            "cores": os.cpu_count()}
    try:
        import psutil  # type: ignore
        info["ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
    except ImportError:
        try:
            kb = int(next(l for l in open("/proc/meminfo") if l.startswith("MemTotal")).split()[1])
            info["ram_gb"] = round(kb / 2**20, 1)
        except (OSError, StopIteration):
            pass
    return info


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.1f}%"


def table(rows: list[dict], sets: list[str]) -> str:
    lines = []
    for s in sets:
        lines += [f"\n### {s} question set\n",
                  "| Model | n | Accuracy | Accuracy (model only) | Refusal | Fabrication | Tamil | English | Mixed | Model answered | Fallback | Median s | 95th pct s |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            x = r["sets"].get(s)
            if not x:
                lines.append(f"| {r['label']} | failed or skipped |" + " |" * 11)
                continue
            d = x.get("by_lang_detail", {})
            lines.append(f"| {r['label']} | {x['n']} | {pct(x['accuracy'])} | {pct(x.get('accuracy_llm_only'))} | {pct(x['refusal_correct'])} | "
                         f"{pct(x['fabrication_rate'])} | {pct(d.get('ta', {}).get('accuracy'))} | {pct(d.get('en', {}).get('accuracy'))} | "
                         f"{pct(d.get('mixed', {}).get('accuracy'))} | {pct(x.get('llm_answered'))} | {pct(x.get('fallback_rate'))} | "
                         f"{x['p50_ms'] / 1000:.1f} | {x['p95_ms'] / 1000:.1f} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    ap.add_argument("--dsn", default=os.environ.get("THADAYAM_DSN", "host=/tmp port=5433 dbname=thadayam user=postgres"))
    ap.add_argument("--case-id", type=int, default=1)
    ap.add_argument("--sample", type=int, default=60, help="questions per set (language-balanced); 0 = all")
    ap.add_argument("--sets", nargs="+", default=list(SETS), choices=list(SETS))
    ap.add_argument("--pull", action="store_true", help="pull missing models through Ollama first")
    ap.add_argument("--timeout", type=float, default=180, help="seconds allowed per model answer before falling back")
    a = ap.parse_args()

    RESULTS.mkdir(parents=True, exist_ok=True)
    qsets = {s: sample(SETS[s], a.sample) for s in a.sets if SETS[s].exists()}
    for s in a.sets:
        if s not in qsets:
            print(f"question set missing: {SETS[s]}")
    print(f"machine: {machine()}")

    rows = [{"label": "rules mode (no model)", "sets": {}}]
    print("\n== rules mode (baseline)")
    for s, q in qsets.items():
        rows[0]["sets"][s] = run_eval("rules", q, RESULTS / f"rules_{s}.json", {"THADAYAM_LLM": "none"}, a.dsn, a.case_id)

    have = ollama_models()
    if have is None:
        print(f"\nOllama is not reachable at {OLLAMA}. Start it (ollama serve) and rerun; only the rules baseline was measured.")
    for m in a.models if have is not None else []:
        print(f"\n== {m}")
        if m not in have and not (a.pull and pull(m)):
            print("  not available locally; skipped (use --pull)")
            rows.append({"label": m, "sets": {}, "skipped": True})
            continue
        load_s = warm_up(m)
        row = {"label": m, "sets": {}, "load_seconds": load_s}
        env = {"THADAYAM_LLM": "ollama", "THADAYAM_MODEL": m, "THADAYAM_OLLAMA_URL": OLLAMA, "THADAYAM_LLM_TIMEOUT": str(a.timeout)}
        for s, q in qsets.items():
            safe = m.replace(":", "_").replace("/", "_")
            row["sets"][s] = run_eval(m, q, RESULTS / f"{safe}_{s}.json", env, a.dsn, a.case_id)
            x = row["sets"][s]
            if x:
                print(f"  {s}: accuracy {pct(x['accuracy'])}, model-only {pct(x.get('accuracy_llm_only'))}, "
                      f"fabrication {pct(x['fabrication_rate'])}, model answered {pct(x.get('llm_answered'))}, {x['wall_minutes']} min")
        rows.append(row)

    md = [f"# Local model comparison\n", f"Run: {time.strftime('%Y-%m-%d %H:%M')} · machine: {machine()} · "
          f"sample: {'all questions' if not a.sample else f'{a.sample} per set, language-balanced, seed 26'} · case {a.case_id}\n",
          table(rows, list(qsets)),
          "\n\nColumn meanings are in scripts/compare_models.py. \"Accuracy (model only)\" is the fairest measure of a model: "
          "rules fallbacks are excluded so they cannot hide its mistakes. Copy the chosen model's numbers into docs/MODEL_CARD.md section 6."]
    (EVAL / "results" / "model_comparison.md").write_text("\n".join(md), encoding="utf-8")
    (EVAL / "results" / "model_comparison.json").write_text(json.dumps({"machine": machine(), "sample": a.sample, "rows": rows},
                                                                       ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwritten: {EVAL / 'results' / 'model_comparison.md'}")


if __name__ == "__main__":
    main()
