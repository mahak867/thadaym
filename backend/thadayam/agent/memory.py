"""FR-11 per-case chat memory: last N turns plus a rolling deterministic summary stored as role='summary'."""
from __future__ import annotations

import json

KEEP_TURNS = 6          # messages (user+assistant) sent as context
SUMMARY_AFTER = 16      # summarise when this many unsummarised messages exist
SUMMARY_MAX_CHARS = 3000


def load_history(conn, case_id: int, keep: int = KEEP_TURNS) -> list[dict]:
    """[{"role","content"}] oldest first: the latest summary (as role 'summary') then the last `keep` messages."""
    summ = conn.execute("SELECT id, content, verification FROM chat_messages WHERE case_id=%s AND role='summary' ORDER BY id DESC LIMIT 1", (case_id,)).fetchone()
    rows = conn.execute("SELECT id, role, content FROM chat_messages WHERE case_id=%s AND role IN ('user','assistant') ORDER BY id DESC LIMIT %s", (case_id, keep)).fetchall()
    out = [{"role": r["role"], "content": r["content"], "id": r["id"]} for r in reversed(rows)]
    if summ:
        out.insert(0, {"role": "summary", "content": summ["content"], "id": summ["id"]})
    return out


def _line(q: str, a: str) -> str:
    first = a.strip().split("\n", 1)[0]
    return f"Q: {' '.join(q.split())[:140]} | A: {first[:160]}"


def maybe_summarise(conn, case_id: int, user: dict | None) -> int | None:
    """Fold older messages into a summary row once many accumulate. Deterministic (no model). Returns the new row id."""
    last = conn.execute("SELECT id, content, verification FROM chat_messages WHERE case_id=%s AND role='summary' ORDER BY id DESC LIMIT 1", (case_id,)).fetchone()
    covered = (last["verification"] or {}).get("covers_until_id", 0) if last else 0
    msgs = conn.execute("SELECT id, role, content FROM chat_messages WHERE case_id=%s AND role IN ('user','assistant') AND id>%s ORDER BY id", (case_id, covered)).fetchall()
    if len(msgs) < SUMMARY_AFTER:
        return None
    fold = msgs[:-KEEP_TURNS]
    lines, q = [], None
    for m in fold:
        if m["role"] == "user":
            q = m["content"]
        elif q is not None:
            lines.append(_line(q, m["content"]))
            q = None
    text = ((last["content"] + "\n") if last else "") + "\n".join(lines)
    if len(text) > SUMMARY_MAX_CHARS:
        text = text[-SUMMARY_MAX_CHARS:]
        text = text[text.find("\n") + 1:]
    row = conn.execute(
        """INSERT INTO chat_messages (case_id, user_id, role, lang, content, citations, verification)
           VALUES (%s,%s,'summary',NULL,%s,'[]'::jsonb,%s::jsonb) RETURNING id""",
        (case_id, user.get("id") if user else None, text, json.dumps({"covers_until_id": fold[-1]["id"], "turns": len(lines)}))).fetchone()
    return row["id"]
