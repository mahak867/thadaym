# Thadayam model card

FR-15 asks for written model documentation: base model, version, licence, prompts, tools, release identification, how case data is protected, and a pre-acceptance evaluation. This card covers both ways Thadayam can answer.

## 1. How Thadayam answers: two modes

| | **Rules mode** (default) | **Local-model mode** (optional) |
|---|---|---|
| Setting | `THADAYAM_LLM=none` | `THADAYAM_LLM=ollama` or `llamacpp` |
| Release name | `thadayam-rules` | name of the local model, e.g. `qwen2.5:7b-instruct` |
| What it does | A deterministic router picks the analysis tools; answers are written from bilingual templates | The model chooses tools through tool calling and phrases the answer from their results |
| Needs a model file | No | Yes, on the same computer |
| Network | None | The model server must be on the same machine (127.0.0.1); any other address is refused in code |

**In both modes the language model never computes.** Every count, total, ranking, date, duration and amount comes from 25 deterministic SQL tools (section 4). Every answer, from either mode, passes through the same fact checker (section 5). If a local-model answer fails the check, the model is asked once to rewrite using only tool values. If it fails again, or the model is unavailable, Thadayam falls back to rules mode and records the fallback. In both modes, these questions are always answered by rules:
- next steps
- legal provisions
- case summary
- sensitive-data refusals
- requests to draft documents

## 2. Release identification

Every chat answer and every generated document stores the model's name, version and SHA-256 (FR-15). These are in `chat_messages.model_name/model_version/model_sha256` and in the document footer metadata.

| Mode | Name | Version | SHA-256 is computed over |
|---|---|---|---|
| Rules | `thadayam-rules` | `1.0.0` | the source of `agent/` and `analysis/` (router, templates, verifier, tools), so any code change gives a new hash |
| Ollama | model tag | tag | the model digest reported by the local Ollama server |
| llama.cpp | `THADAYAM_MODEL` label | file name | the GGUF file at `THADAYAM_MODEL_PATH` (computed once, cached) |

Current rules release: `thadayam-rules 1.0.0`, SHA-256 `5bd23468554c1581994b5cb2ea903bb6724e949d2e34b3c079876f3a00c82752` (after the v2 fixes of 10 December 2026). Any later change to the rules is recorded here with its new hash.

`GET /api/system/model` returns the active name, version, hash and backend, and the System screen shows them.

## 3. Base model for local-model mode

| | |
|---|---|
| Default | **Qwen2.5-7B-Instruct** (Alibaba Qwen team), via Ollama tag `qwen2.5:7b-instruct`, 4-bit quantised (Q4_K_M) |
| Licence | Apache 2.0 (openly licensed, commercial and government use allowed) |
| Why | Open weights; native tool calling; covers Tamil script; the 7B size runs on a CPU-only laptop at 4-bit quantisation |
| Alternatives supported | Any model served by Ollama or llama.cpp with tool calling, set via `THADAYAM_MODEL` / `THADAYAM_MODEL_PATH` |
| Fine-tuning | **None.** The model is used as released. No case data is used for training, fine-tuning or adaptation (FR-15). |

**Not yet measured:** we have not yet evaluated local-model mode. The development environment cannot reach the Ollama model registry, so the scores in section 6 are for rules mode only. A comparison of candidate models (Qwen2.5-7B, Qwen2.5-3B, Llama-3.1-8B, Gemma-2-9B) on the same question sets, run on a team laptop, is planned before the finale. Results will be added here. Until then, rules mode is the default and the configuration we stand behind.

## 4. Tools

The model sees 25 tools, defined with JSON schemas in `backend/thadayam/analysis/` (`analysis.tool_schemas()`). Each tool:
- runs parameterised SQL on the active case only, so it can never read another case;
- returns rows that each carry a citation `{table, row_id, file, sheet, row_no, page_no}`;
- returns a list of facts: every literal value in its result, which the fact checker uses.

| Group | Tools (examples) |
|---|---|
| Telecom | number profile, top contacts, calls in a time window, night activity, busiest days, first/last call per day, call forwarding, IMEI history, SIMs on one IMEI (SIM box), tower districts, tower path, pair calls |
| Subscriber | CAF lookup (ID numbers returned masked to the last 4 digits) |
| Money | account summary, money trail, rapid pass-through, round amounts, calls near transactions (optionally scoped to the victim's debits) |
| Network | cross-case matches (people-linked identifiers only: real mobile numbers, IMEIs, accounts, subscriber-side public IPs), shared IPs |
| Guidance | next-step suggestions, legal provisions (advisory) |

## 5. Prompt and enforced rules

The system prompt (`agent/llm.py`, `SYSTEM_PROMPT`) tells the model to:
1. answer only from tool results;
2. never compute, estimate, sum, count or round;
3. cite every fact with its marker, e.g. [3];
4. when the data is absent, reply exactly "This is not in the case records" / "இந்த வழக்கின் பதிவுகளில் இந்த தகவல் இல்லை" and say what data is available;
5. reply in the language of the question;
6. present patterns as indicators to verify, not conclusions of guilt;
7. use a formal register.

These rules are **also enforced in code**, not only asked for (FR-15: "enforced in configuration and checks, not the UI alone"):

| Rule | Enforced by |
|---|---|
| No invented numbers, phones, accounts, IMEIs, IPs, dates, times or amounts | `agent/verifier.py` extracts each one from the answer and checks it against the tool facts; failures are regenerated once, then fall back to rules mode |
| Answers cite sources | citation markers are renumbered against the tool citations; each opens the original row and file hash |
| Refuse sensitive requests | the router refuses personal details that are not in a CAF of the case, opinions on guilt, and requests to draft documents in chat, before any model is called |
| Aadhaar and ID numbers masked | masked inside the CAF tool, so the full number never reaches the model or the answer (Aadhaar Act s.29) |
| Offline | model URL must be loopback; the server binds to 127.0.0.1 only |
| Roles | an administrator cannot use chat, parse files or draft documents (checked in the backend, not the UI) |
| Per-case isolation | every tool takes the active case id; chat history and memory are per case |

## 6. Pre-acceptance evaluation

Runner: `eval/run_eval.py`. The numbers below are for rules mode on the synthetic demo case (seed 7). They were measured on a 4-core CPU with 15 GB RAM and no GPU.

| Question set | n | Accuracy (answerable) | Correct refusal | Fabrication rate | Tamil / English / mixed |
|---|---|---|---|---|---|
| Generated from case facts (`eval/questions.jsonl`) | 383 (312 answerable, 71 not) | 100% | 100% | 0% | 100 / 100 / 100% |
| Held-out, written without access to the code (`eval/heldout_questions.jsonl`), before router fixes | 126 (98 / 28) | 61.2% | 92.9% | 1.6% | 54.8 / 73.5 / 54.5% |
| Held-out v2, 152 fresh questions written without access to the code or earlier sets (`eval/heldout_v2_questions.jsonl`), after router fixes | 152 (117 / 35) | 76.1% | 85.7% | 2.6% | 74.4 / 74.4 / 79.5% |
| Held-out v2 re-run after fixing its failure causes (no longer independent, shown for transparency) | 152 | 93.2% | 100% | 0% | |

- **Accuracy:** the answer contains every expected value, and the verifier passes.
- **Correct refusal:** an unanswerable question is refused, and an answerable one is not.
- **Fabrication rate:** the share of answers that state a value not in the records, or that answer something unanswerable.
- **Citation correctness / answers fully cited** (generated set 100% of 2,626 citations and 99.0% of answers; held-out v2 100% of 617 and 99.1%; before the citation work, 98.8% / 17.0% and 89.5% / 30.7%): a citation counts when its row exists in the case, matches the file, sheet and row, and contains a phone, account, IMEI, IP, date, time, amount or reference of the line that carries its marker (or the line quotes a text value of the row verbatim: 0.2% / 2.3% of citations rest on this alone). An answer is fully cited when every such literal in it is found in the rows it cites. The only literals accepted without a row are (1) echoed query parameters (the time window or amount floor asked or applied), (2) a masked ID whose last 4 digits match a cited CAF row, and (3) a computed total that equals the sum of the amounts of the bank rows cited on its line: a total carries one aggregate citation (`row_ids` lists every row added up, all of them verified to belong to the case), so a sum can never be backed by rows that do not add up. The 3 remaining generated answers (and 1 held-out) are the rapid credit-to-debit totals, which are a matching of credits to debits and not a sum of rows, so they stay uncited and unbacked.
- **Latency:** median 12 ms, 95th percentile 25 ms per answer in rules mode.

We report the generated set's score, which is optimistic because the router was built alongside those templates, together with the held-out set, which shows how officers' real phrasing is handled. Both are published, and neither is reported alone.

## 7. Data

- **Development and evaluation data:** synthetic only, from `synthdata/generate.py`. Names, numbers, accounts, IMEIs and addresses are invented. No real case data, and no data from external services, was used to build, tune or evaluate the system (FR-15).
- **At runtime:** case data stays in the local PostgreSQL database. It is not sent anywhere and not used for training. An administrator can produce an anonymised export, the only data that may leave the machine.

## 8. Intended use and limits

- **Intended use:** helping an Investigating Officer navigate, question and cross-reference the records of their own case, and draft routine requests. Every output is to be verified by the officer.
- **Not for:** deciding guilt; acting on a finding without checking its cited source; legal advice (provisions are advisory, for Legal Cell verification); locating a person in real time (tower data is historic).
- **Known limits:**
  - Questions phrased far from supported patterns may be refused rather than answered: the held-out score above measures this.
  - Scanned PDFs are flagged, but OCR is not yet run.
  - Name-only cross-case matches are weak evidence and are labelled "verify".
  - Local-model mode is not yet evaluated (section 3).
