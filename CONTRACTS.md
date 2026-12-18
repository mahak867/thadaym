# Thadayam build contracts

Thadayam is an offline Tamil/English investigation copilot for Tamil Nadu Police
(TN Police Hackathon 2026, PS1). It meets the functional requirements FR-1..FR-16 in
`docs/requirements_summary.md`. Everything runs on one laptop. There are no external
network calls at runtime.

## Ground rules (all modules)
- Python 3.12+, package `backend/thadayam`, venv at `/home/user/thadayam/.venv`.
- DB: PostgreSQL 16 on unix socket `/tmp` port 5433, db `thadayam`, user `postgres`.
  `thadayam.db` provides `connect()`, `get_conn()`, `init_db()` and `get_setting()`.
  Schema: `backend/thadayam/schema.sql`. Do NOT change existing columns. Adding a
  table or column is allowed only if you also note it in your report.
- Use `thadayam.audit.log(conn, ACTION, user=..., case_id=..., detail=...)` for every
  action listed in FR-13.1.
- Never modify, rename or delete files in a case folder. Open originals read-only.
- **Citations everywhere.** A citation is a dict:
  `{"table": "cdr"|"ipdr"|"caf"|"bank_txn", "row_id": int, "file": rel_path, "sheet": str|None, "row_no": int|None, "page_no": int|None}`
  A citation of a computed total (e.g. the sum of 30 transfers) may carry `"row_ids": [int]`, the ids of every `bank_txn` row that was added up (the
  primary `row_id` is one of them): one marker, and the total can be re-added from the listed rows.
- **The LLM never computes.** Counts, totals, rankings, time windows and joins are SQL/Python.
- Phone normalisation: Indian mobiles become the last 10 digits (`[6-9]\d{9}`). Others are
  stored as given, stripped of spaces.
- Timestamps: naive local IST `TIMESTAMP` values.
- Tests: pytest under `backend/tests/`. Use a fresh database per test session.
  Name it `thadayam_test_<module>` and create and drop it in a conftest fixture, with
  `THADAYAM_DSN` overridden via env before importing.
- Code must be clean, typed where cheap, with docstrings on public functions. No
  placeholder TODOs in shipped paths.

## Module ownership and public functions

### A. intake + parsers + synthetic data (`thadayam/intake/`, `thadayam/parsers/`, `synthdata/`)
- `intake.scan(conn, case_id, user) -> list[dict]`: walks `cases.folder_path`,
  skipping `_thadayam_output/`. Hashes raw bytes (sha256), detects `file_kind`,
  guesses `record_type` and `layout`, and upserts `evidence_files`. Status is one of
  READY / NEEDS_OCR / UNSUPPORTED. Audit `SCAN`.
- `intake.set_record_type(conn, case_id, file_id, record_type, user) -> dict`
- `intake.parse(conn, case_id, file_ids, user) -> list[ImportSummary]`
  `ImportSummary = {file_id, rel_path, record_type, layout, rows_read, rows_ok, rows_rejected, rejected_sample:[{row_no,page_no,reason}], warnings:[str]}`.
  Rejected rows go to `rejected_rows` with a reason, never dropped silently. One bad
  file must not stop the batch. Re-parsing a file replaces that file's rows. Audit
  `PARSE` with file refs. After parsing, it calls `identifiers.rebuild(conn, case_id)`.
- `identifiers.rebuild(conn, case_id)`: fills `identifiers` (PHONE, IMEI, ACCOUNT,
  UPI, IP) from cdr, ipdr, caf and bank_txn.
- Layout maps: `thadayam/parsers/maps/*.yaml`, one per operator or bank layout.
  Each holds a column mapping, a date format and detection hints. The officer can edit
  them without changing code.
- `synthdata/generate.py --out DIR --seed N`: writes TWO case folders plus
  `ground_truth.json`. It plants a scenario (see below).
- Optional FR-6 OCR: `intake.ocr_available()` returns False when tesseract is missing.

### B. analysis tools + agent + verifier + eval (`thadayam/analysis/`, `thadayam/agent/`, `eval/`)
- Each tool is `fn(conn, case_id, **params) -> ToolResult`, where
  `ToolResult = {"tool": str, "params": dict, "summary": dict, "rows": [dict + "_cite": Citation], "facts": [str]}`.
  `facts` holds every literal value (phones, IMEIs, accounts, amounts, dates, counts,
  names) that the answer may state. The registry is `analysis.TOOLS: dict[name, (fn, json_schema, description_en)]`.
- `agent.answer(conn, case_id, user, question) -> dict`
  `{"id", "content", "lang": "ta"|"en"|"mixed", "citations": [Citation], "verification": {"checked","passed","failed":[...]}, "tool_calls": [{"tool","params"}], "model": {...}}`.
  It stores the user and assistant messages in `chat_messages` and audits `QUERY`.
- `agent.suggestions(conn, case_id) -> list[{"text","finding","citations"}]` (FR-9)
- `agent.legal(conn, case_id, question) -> dict` (FR-10; only when asked, always marked advisory)
- `analysis.links(conn, case_id) -> {"nodes","edges","matches"}`. Cross-case matches
  come from `identifiers`.
- `analysis.money_trail(conn, case_id, account=None, start_ts=None) -> {"nodes","edges"}`
- `analysis.tower_path(conn, case_id, number) -> list[...]`
- `thadayam/agent/llm.py`: `LLMClient` with backends `none` (rule router + templates,
  always works), `ollama` (http://127.0.0.1:11434) and `llamacpp` (OpenAI-compatible
  http://127.0.0.1:8080/v1). The backend is chosen by env `THADAYAM_LLM`. It exposes
  `model_info() -> {"name","version","sha256","backend","available"}`.
- `verifier.verify(answer_text, tool_results) -> {"checked","passed","failed"}`.
  Every phone, IMEI, account, amount, date, time and count in the answer must appear in
  the tool facts. If verification fails: regenerate once, then fall back to the
  deterministic template answer.
- `eval/run_eval.py`: runs a question set from `eval/questions.jsonl` and writes
  `eval/results/latest.json`
  (`{accuracy, refusal_correct, fabrication_rate, by_lang:{ta,en,mixed}, n, p50_ms, model}`).

### C. auth + cases + documents + legal reference + API (`thadayam/auth.py`, `cases.py`, `docs/`, `api.py`)
- bcrypt passwords. Role checks are enforced in FastAPI dependencies (server side).
  ADMIN gets 403 on chat, parse, scan and document generation. The inactivity lock
  defaults to 30 minutes (`settings.inactivity_minutes`). A locked session returns
  HTTP 423 until `POST /api/auth/unlock`.
- Documents: docxtpl `.docx` templates produce DOCX, converted to PDF with
  `soffice --headless --convert-to pdf`. Emails are `.txt` only and are never sent.
  Output goes to `<case folder>/_thadayam_output/<title>/v<N>/`. Each output is hashed
  and logged `DOC_GENERATE`. Missing mandatory fields return HTTP 422
  `{"missing_fields": [...]}`.
  REPORT kind always includes the case number, source files with SHA-256, the
  generating user, the timestamp, the model name, version and hash, and the
  disclaimer "This document is a processed extract. Original files are preserved
  unaltered." LETTER and EMAIL kinds include the case number, user and timestamp only.
- Built-in templates (seeded):
  1. Telecom data request, BNSS S.94 (EN and TA)
  2. Bank account freeze / KYC request (EN and TA)
  3. Case report (EN)
  4. BSA S.63 electronic evidence certificate, Part A (EN)
  5. Email draft to nodal officer (EN)
- Legal reference: `thadayam/legal/provisions.json`. A curated list of BNS, IT Act,
  PMLA, BNSS and BSA provisions relevant to cyber fraud, each with section, title,
  a one-line plain summary in EN and TA, and when it applies.

### D. frontend (`frontend/`, React + Vite + TypeScript)
Talks only to the API below. All labels in Tamil and English (toggle). Build output
goes to `frontend/dist`, which FastAPI serves at `/`.

## HTTP API (JSON; header `Authorization: Bearer <token>`)
```
POST /api/auth/login {username,password} -> {token, user:{id,username,role,full_name}, inactivity_minutes}
POST /api/auth/logout
POST /api/auth/ping                -> 200 | 423 locked
POST /api/auth/unlock {password}
GET  /api/me
GET  /api/system/model            -> {name,version,sha256,backend,available}
GET  /api/system/eval             -> eval/results/latest.json or 404
GET  /api/system/health
# IO only
GET  /api/cases                   -> [{id,crime_no,station,district,status,updated_at,file_count,last_activity}]
POST /api/cases {crime_no,incident_date,station,district,description,folder_path}
GET  /api/cases/{id}              -> case + files[]
POST /api/cases/{id}/scan         -> files[]
PATCH /api/cases/{id}/files/{fid} {record_type}
POST /api/cases/{id}/parse {file_ids}           -> ImportSummary[]
GET  /api/cases/{id}/files/{fid}/rejected       -> rejected rows
GET  /api/cases/{id}/rows/{table}/{row_id}      -> {row, citation}
GET  /api/cases/{id}/chat                       -> messages[]
POST /api/cases/{id}/chat {question}            -> assistant message (agent.answer)
GET  /api/cases/{id}/links                      -> analysis.links
GET  /api/cases/{id}/money-trail?account=&start_ts=
GET  /api/cases/{id}/towers?number=
GET  /api/cases/{id}/suggestions
GET  /api/templates ; POST /api/templates (multipart: file, name, doc_kind, lang)
POST /api/cases/{id}/documents {template_id,title,fields} -> doc | 422 {missing_fields}
GET  /api/cases/{id}/documents
GET  /api/documents/{doc_id}/download?fmt=pdf|docx|txt
POST /api/cases/{id}/evidence-pack              -> zip (manifest with hashes + S.63 Part A)
# ADMIN only
GET/POST /api/admin/users
GET  /api/admin/audit?limit=&offset=&action=
GET  /api/admin/audit/verify      -> audit.verify_chain
GET  /api/admin/audit/export      -> CSV
POST /api/admin/cases/{id}/anonymised-export -> zip with PII masked (FR-15.6)
```

## Demo scenario (synthetic, planted by `synthdata`)
Case A: `CCW/CBE/2026/0451`, Coimbatore, investment fraud, ₹38,00,000.
- Victim account (SBI) pays ₹38L in 6 UPI/IMPS transfers to mule A1 (Indian Bank).
  Each credit reaches A1, then is moved onward within 5 to 20 minutes, split to mules
  B1 (IOB) and B2 (Canara), then to C1 (a round-amount ₹49,000-style cash-out
  pattern). We provide statements for victim, A1, B1, B2.
- Suspect number S (Airtel CDR + Jio CDR for S2). S calls A1-holder's number
  2–5 minutes before several transfers. Night activity 01:00–04:00. Call forwarding
  from S to S2 on two days.
- SIM box: IMEI X is used with 23 different SIMs across the CDRs.
- CAF for S: name, address, ID. The address mismatches tower locations, which feeds
  a "verify CAF address" suggestion.
- IPDR for S: sessions to a few IPs. One public IP is also present in Case B.
Case B: `CCW/TPR/2026/0112`, Tiruppur, task-scam. It shares IMEI X, mule account B1
and one public IP with Case A.
Messiness: 2 CDR layouts, 3 bank layouts (one text PDF), 37-ish malformed rows (bad
dates, missing numbers), 1 "scanned" PDF (image only, needs OCR), 1 unsupported file.
`ground_truth.json` records every planted fact (top contacts with counts, night-call
counts, the mule chain with amounts and timestamps, the IMEI and SIM count, shared
identifiers, rejected-row counts per file) so tests and eval can check answers
exactly.
