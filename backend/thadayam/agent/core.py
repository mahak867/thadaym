"""`agent.answer`: route -> run tools -> answer (LLM with verification, or deterministic templates) -> store + audit."""
from __future__ import annotations

import json
import re
import time

from .. import analysis, audit
from ..analysis import ToolError, call_tool, collect_cites
from ..analysis.common import Facts, collect_facts
from . import templates as T
from .context import CaseContext, build_context
from .lang import answer_lang, detect_lang
from .legal_advice import legal as legal_fn
from .llm import SYSTEM_PROMPT, LLMClient, LLMUnavailable, get_client
from .memory import load_history, maybe_summarise
from .router import Plan, route
from .suggest import suggestions as suggestions_fn
from .verifier import verify

# tools whose empty result means the asked-about entity is not in the case (=> refusal)
ENTITY_TOOLS = {"number_profile", "top_contacts", "busiest_days", "first_last_calls", "unique_vs_repeat", "imei_history", "caf_lookup",
                "account_summary", "tower_path", "tower_districts", "ip_sessions", "sims_on_imei_imei", "last_known_location"}
# detector tools: an empty result is a real finding ("none found") when the dataset they scan exists
SCAN_NEEDS = {"call_forwarding": ["CDR"], "activity_spikes": ["CDR"], "sims_on_imei": ["CDR"], "txn_search": ["BANK"], "rapid_credit_debit": ["BANK"],
              "round_amounts": ["BANK"], "calls_near_transactions": ["CDR", "BANK"], "money_trail": ["BANK"], "ip_cross_match": ["IPDR"],
              "cross_case_matches": [], "calls_in_window": ["CDR"], "night_activity": ["CDR"], "calls_between": ["CDR"],
              "victim_summary": ["BANK"], "mule_accounts": ["BANK"], "account_flows": ["BANK"], "case_info": [], "related_numbers": ["CDR"],
              "file_inventory": []}
MAX_ROWS_TO_LLM = 25


def is_empty(res: dict, datasets: set[str]) -> bool:
    """True when a tool result means 'not in the case records' (as opposed to a genuine zero finding)."""
    s, tool = res["summary"], res["tool"]
    if s.get("found"):
        return False
    if s.get("cdr_source") == "none" or s.get("entity_known") is False:
        return True
    if tool == "sims_on_imei" and s.get("mode") == "imei":
        return True
    if tool in ENTITY_TOOLS:
        return True
    need = SCAN_NEEDS.get(tool)
    if need is not None:
        return not all(d in datasets for d in need)
    return s.get("cdr_source") not in ("own_cdr", "b_party")


def _overview(conn, case_id: int) -> dict:
    return call_tool(conn, case_id, "case_overview", {})


def _datasets(ov: dict) -> set[str]:
    return {r["dataset"] for r in ov["rows"]}


def _run(conn, case_id: int, calls: list[dict]) -> list[dict]:
    out = []
    for c in calls:
        try:
            out.append(call_tool(conn, case_id, c["tool"], c["params"]))
        except ToolError:
            continue
    return out


def _entity_strings(plan: Plan, question: str) -> list[str]:
    e = plan.entities
    vals = [*e.get("phones", []), *e.get("accounts", []), *e.get("imeis", []), *e.get("ips", []), *e.get("dates", [])]
    vals += [v for t in (e.get("times") or []) for v in [t]]
    return vals


def _extra_facts(conn, case_id: int, plan: Plan) -> list:
    f = Facts()
    f.value(T.MAXR)  # row cap printed in "(first N of M rows listed)"
    for v in _entity_strings(plan, ""):
        f.value(v)
    if plan.entities.get("defaulted_number"):
        f.value(plan.entities["defaulted_number"])
    row = conn.execute("SELECT crime_no FROM cases WHERE id=%s", (case_id,)).fetchone()
    if row:
        f.value(row["crime_no"])
    if plan.date_note:
        f.value(plan.date_note["start"])
        f.value(plan.date_note["end"])
    return f.as_list()


def _summary_calls(ov: dict) -> list[dict]:
    calls = [{"tool": "money_trail", "params": {}}, {"tool": "rapid_credit_debit", "params": {}}, {"tool": "sims_on_imei", "params": {}},
             {"tool": "call_forwarding", "params": {}}, {"tool": "cross_case_matches", "params": {}}]
    nums = ov["summary"].get("cdr_numbers") or []
    if nums:
        calls.append({"tool": "night_activity", "params": {"number": nums[0]["number"]}})
    return calls


# ----------------------------------------------------------------------------- template path
def template_answer(conn, case_id: int, plan: Plan, lang: str, question: str = "") -> dict:
    """Deterministic answer. Returns {"text","citations","results","refused","reason","tool_calls"}."""
    ov = _overview(conn, case_id)
    ents = [e for e in _entity_strings(plan, question) if re.search(r"\d{6,}|\.", e)][:3]

    def refusal(reason: str) -> dict:
        text, cites = T.render_refusal(lang, reason, ov, ents)
        return {"text": text, "citations": cites, "results": [ov], "refused": True, "reason": reason, "tool_calls": []}

    if plan.refuse:
        if plan.refuse == "document":
            return {**refusal("document"), "refused": True}
        return refusal(plan.refuse)
    if plan.clarify:
        return {"text": T.render_clarify(lang, plan.clarify, ov), "citations": [], "results": [ov], "refused": False, "reason": "clarify", "tool_calls": []}
    if plan.intent == "next_steps":
        items = suggestions_fn(conn, case_id)
        text, cites = T.render_suggestions(items, lang)
        return {"text": text, "citations": cites, "results": [{"tool": "suggestions", "facts": collect_facts([[i["facts"] for i in items], len(items)]), "summary": {}, "rows": []}],
                "refused": False, "reason": None, "tool_calls": [{"tool": "suggestions", "params": {}}]}
    if plan.intent == "legal":
        res = legal_fn(conn, case_id, "")
        text, cites = T.render_legal(res, lang)
        return {"text": text, "citations": cites, "results": [{"tool": "legal", "facts": res["facts"], "summary": {}, "rows": []}],
                "refused": False, "reason": None, "tool_calls": [{"tool": "legal", "params": {}}]}
    calls = plan.calls
    if plan.intent == "case_summary":
        calls = plan.calls + _summary_calls(ov)
    results = _run(conn, case_id, calls)
    ds = _datasets(ov)
    live = [r for r in results if not is_empty(r, ds)]
    if not live:
        return {**refusal("no_data"), "tool_calls": [{"tool": r["tool"], "params": r["params"]} for r in results]}
    text, cites = T.render_results(live, lang, plan.date_note)
    if plan.intent == "case_summary":
        head = T.Renderer(lang).L("Structured case summary (from the uploaded records; findings are indicators for the IO to verify):",
                                  "வழக்கின் கட்டமைக்கப்பட்ட சுருக்கம் (பதிவேற்றிய பதிவுகளிலிருந்து; கண்டுபிடிப்புகள் விசாரணை அதிகாரி சரிபார்க்க வேண்டிய குறிகாட்டிகள்):")
        text = head + "\n\n" + text
    if plan.entities.get("defaulted_number") and text.strip():
        text = T.render_default_note(lang, plan.entities["defaulted_number"]) + "\n\n" + text
    if not text.strip():
        return {**refusal("no_data"), "tool_calls": [{"tool": r["tool"], "params": r["params"]} for r in results]}
    return {"text": text, "citations": cites, "results": live, "refused": False, "reason": None,
            "tool_calls": [{"tool": r["tool"], "params": r["params"]} for r in results]}


# ----------------------------------------------------------------------------- LLM path
def _payload(res: dict, reg: T.Renderer) -> str:
    def clean(o):
        if isinstance(o, dict):
            d, cites = {}, []
            for k, v in o.items():
                if k in ("_cite", "_cite_other"):
                    cites.append(v)
                elif k == "_cites":
                    cites += v
                elif not k.startswith("_"):
                    d[k] = clean(v)
            if cites:
                d["cite"] = reg.c(*cites).strip()
            return d
        if isinstance(o, list):
            return [clean(x) for x in o]
        return o

    body = {"tool": res["tool"], "params": res["params"], "summary": clean(res["summary"]), "rows": clean(res["rows"][:MAX_ROWS_TO_LLM]), "rows_total": len(res["rows"])}
    return json.dumps(body, ensure_ascii=False, default=str)


def _renumber(text: str, cites: list[dict]) -> tuple[str, list[dict]]:
    """Keep only cited registry entries and renumber markers 1..n in order of first use."""
    order: dict[int, int] = {}

    def sub(m):
        nums = []
        for n in re.findall(r"\d+", m.group(0)):
            i = int(n)
            if 1 <= i <= len(cites):
                order.setdefault(i, len(order) + 1)
                nums.append(order[i])
        return "".join(f"[{n}]" for n in nums)

    text = re.sub(r"\[\d+(?:\s*[,\-–]\s*\d+)*\]", sub, text)
    return text, [cites[i - 1] for i in sorted(order, key=order.get)]


def llm_answer(conn, case_id: int, llm: LLMClient, question: str, history: list[dict], lang: str, extra: list) -> dict | None:
    """Tool-calling answer with verification and one regeneration. Returns None when the model made no tool call.

    Raises LLMUnavailable on transport failure. The returned dict has `verification` (final) and `results`.
    """
    reg = T.Renderer(lang)
    results: list[dict] = []

    def run_tool(name: str, args: dict) -> str:
        try:
            res = call_tool(conn, case_id, name, args)
        except (ToolError, TypeError, ValueError) as e:
            return json.dumps({"error": str(e)})
        results.append(res)
        return _payload(res, reg)

    msgs = [{"role": "system", "content": SYSTEM_PROMPT + f"\nAnswer language: {'Tamil' if lang == 'ta' else 'English'}."}]
    for h in history[-6:]:
        if h["role"] in ("user", "assistant"):
            msgs.append({"role": h["role"], "content": h["content"]})
        elif h["role"] == "summary":
            msgs.append({"role": "system", "content": "Earlier conversation (summary):\n" + h["content"]})
    msgs.append({"role": "user", "content": question})
    out = llm.converse(msgs, analysis.tool_schemas(), run_tool)
    if not results:
        return None
    text = out["content"]
    ver = verify(text, results, extra)
    regenerated = False
    if ver["failed"]:
        regenerated = True
        bad = ", ".join(f"{f['value']} ({f['kind']})" for f in ver["failed"][:12])
        msgs = out["messages"] + [{"role": "assistant", "content": text},
                                  {"role": "user", "content": f"Verification failed. These values are not in the tool results: {bad}. Rewrite the answer using only values "
                                                              "that appear in the tool results, keep the citation markers, and do not compute anything. If the information is not available, say it is not in the case records."}]
        again = llm.converse(msgs, analysis.tool_schemas(), run_tool, max_rounds=2)
        text = again["content"]
        ver = verify(text, results, extra)
    if not re.search(r"\[\d+\]", text) and reg.citations:
        text += "\n" + "".join(f"[{i}]" for i in range(1, min(3, len(reg.citations)) + 1))
    text, cites = _renumber(text, reg.citations)
    return {"text": text, "citations": cites, "results": results, "verification": ver, "regenerated": regenerated,
            "tool_calls": out["calls"]}


# ----------------------------------------------------------------------------- public API
def answer(conn, case_id: int, user: dict | None, question: str, llm: LLMClient | None = None) -> dict:
    """Answer one question about one case; store both chat messages; audit QUERY.

    Returns {"id","content","lang","citations","verification","tool_calls","model", ...}. Extra keys: `refused`,
    `intent`, `mode` ("template"|"llm"), `latency_ms`.
    """
    t0 = time.perf_counter()
    llm = llm or get_client()
    lang = detect_lang(question)
    alang = answer_lang(question)
    ctx: CaseContext = build_context(conn, case_id)
    history = load_history(conn, case_id)
    plan = route(question, history, ctx)
    extra = _extra_facts(conn, case_id, plan)
    rules_info = LLMClient("none").model_info()
    info, mode, fallback = rules_info, "template", False
    out: dict | None = None

    if llm.active and plan.refuse not in ("sensitive", "document", "opinion", "fabricate") and not plan.clarify and not plan.entities.get("sensitive_caf") \
            and plan.intent not in ("next_steps", "legal", "case_summary"):
        try:
            if llm.available():
                r = llm_answer(conn, case_id, llm, question, history, alang, extra)
                if r and not r["verification"]["failed"]:
                    out = {"text": r["text"], "citations": r["citations"], "results": r["results"], "refused": False, "reason": None,
                           "tool_calls": r["tool_calls"], "verification": r["verification"]}
                    info, mode = llm.model_info(), "llm"
                else:
                    fallback = True
            else:
                fallback = True
        except LLMUnavailable:
            fallback = True
    if out is None:
        out = template_answer(conn, case_id, plan, alang, question)
        if plan.intent == "current_location" and not re.search(r"last (known|seen|recorded)|கடைசியாக|kadaisiya", question, re.I):
            out["refused"] = True  # declines the live location; the last historic tower is context, not an answer
        out["verification"] = verify(out["text"], out["results"], extra)
    ver = out["verification"]
    model = {**info, "mode": mode, "fallback": fallback, "configured_backend": llm.backend}

    conn.execute("INSERT INTO chat_messages (case_id,user_id,role,lang,content) VALUES (%s,%s,'user',%s,%s)", (case_id, (user or {}).get("id"), lang, question))
    row = conn.execute(
        """INSERT INTO chat_messages (case_id,user_id,role,lang,content,citations,verification,model_name,model_version,model_sha256)
           VALUES (%s,%s,'assistant',%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s) RETURNING id""",
        (case_id, (user or {}).get("id"), lang, out["text"], json.dumps(out["citations"], ensure_ascii=False), json.dumps(ver, ensure_ascii=False),
         info["name"], info["version"], info["sha256"])).fetchone()
    files = sorted({c["file"] for c in out["citations"]})
    audit.log(conn, "QUERY", user=user, case_id=case_id, detail={
        "question": question[:500], "message_id": row["id"], "tools": [c["tool"] for c in out["tool_calls"]], "files": files,
        "refused": out["refused"], "verification_failed": len(ver["failed"]), "model": f"{info['name']} {info['version']}", "mode": mode})
    maybe_summarise(conn, case_id, user)
    return {"id": row["id"], "content": out["text"], "lang": lang, "citations": out["citations"], "verification": ver,
            "tool_calls": out["tool_calls"], "model": model, "refused": out["refused"], "intent": plan.intent, "mode": mode,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
