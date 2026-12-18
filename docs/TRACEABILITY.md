# Requirements traceability matrix

Source: `docs/requirements_summary.md`. Statuses are strict: **Done** means implemented and covered by an automated test; **Partial** means implemented but flagged only, stubbed, untested or only partly covering the requirement; **Not done** means no implementation exists.
Paths are relative to `backend/thadayam/` unless they start with `frontend/`, `docs/` or `eval/`. Tests are in `backend/tests/` and written as `file::test`. Routes are under `/api`.

## FR-1 Auth (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Login before any case data | Done | `auth.py` (`current_user` dependency on every router), `POST /auth/login`; frontend `auth.tsx`, login screen in `App.tsx` | test_auth::test_requires_token, test_login_returns_token_user_and_limit, test_wrong_password_rejected_and_audited, test_unknown_user_rejected_and_audited |
| Two roles IO and ADMIN, enforced at backend | Done | `auth.require_io`, `auth.require_admin`; `users.role` | test_auth::test_admin_gets_403_on_io_endpoints, test_io_gets_403_on_admin_endpoints, test_403_precedes_case_lookup |
| Admin cannot chat, parse or generate documents | Done | all case, chat, parse and document routes use `require_io` (`api.py`) | test_auth::test_admin_gets_403_on_io_endpoints (19 routes incl. chat, parse, documents) |
| bcrypt passwords | Done | `auth.hash_password`, `verify_password` | test_auth::test_password_stored_as_bcrypt_not_plaintext |
| Auto-lock after configurable inactivity (default 30 min) | Done | server: `auth.py`, `settings.inactivity_minutes`, `POST /auth/ping`, `/auth/unlock`; client timer in `frontend/src/auth.tsx` | test_auth::test_lock_after_inactivity_and_unlock, test_activity_resets_inactivity_timer, test_inactivity_limit_is_configurable. The client-side timer has no test. |

## FR-2 Cases (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Unlimited cases with crime no., incident date, station, district, description | Done | `cases.py`, `POST /cases`, `GET /cases`; frontend `CaseList.tsx` | test_cases::test_create_fields_and_audit, test_crime_no_required_and_unique, test_bad_incident_date |
| One folder per case, chosen by IO, never created automatically | Done | `cases.py` folder checks; the form in `CaseList.tsx` takes a typed path (there is no native folder picker) | test_cases::test_folder_must_exist_and_is_never_created, test_folder_must_be_directory, test_folder_must_be_absolute_and_present |
| Case list with status and recent activity; reopens with full history | Partial | `GET /cases` (file count, last activity from audit), `GET /cases/{id}`, `GET /cases/{id}/chat`; `CaseList.tsx`. `cases.status` exists (OPEN/CLOSED) but no route sets it, so every case stays OPEN | test_cases::test_list_has_file_count_and_last_activity, test_last_activity_tracks_latest_audit_entry, test_get_case_with_files_audits_open; test_api::test_chat_history_endpoint |
| Chat and memory kept per case | Done | `agent/memory.py`, `chat_messages.case_id` | test_agent_answer::test_per_case_isolation |
| Common data (phone, IMEI, account, name, IP) across cases shown with case and source record | Done | `identifiers.py` (rebuilt on parse), tool `cross_case_matches`, `ip_cross_match`; frontend `LinksTab.tsx` "cross case" panel | test_intake_a::test_identifiers_present, test_cross_case_matches; test_analysis::test_cross_case_matches_cite_both_cases, test_ip_tools |

## FR-3 Intake (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Detect type: CSV, XLSX/XLS, native PDF, scanned PDF, image, text, unsupported | Done | `intake/detect.py` (`detect_kind`, `pdf_kind`) | test_intake_a::test_scan_inventory, test_scan_record_types_and_layouts; test_parsers_a::test_legacy_xls_via_libreoffice |
| Inventory table (name, record type, size, status ready / needs OCR / unsupported), then wait | Done | `intake/service.scan`, `POST /cases/{id}/scan`; frontend `FilesTab.tsx` | test_intake_a::test_scan_inventory, test_rescan_is_idempotent |
| Parse only after IO confirms; subset selectable | Done | `POST /cases/{id}/parse` with `file_ids`; confirm modal in `FilesTab.tsx` | test_intake_a::test_parse_counts_match_ground_truth, test_parse_audit_entry |
| Identify record type (CDR, IPDR, CAF, Bank, Other) and allow correction | Done | `intake/detect.guess_record`, `PATCH /cases/{id}/files/{fid}`; dropdown in `FilesTab.tsx` | test_intake_a::test_set_record_type_and_batch_survives_bad_file |
| Unsupported files reported with reason and skipped without halting batch | Done | `intake/service.parse` (per-file savepoint, status FAILED plus reason) | test_intake_a::test_parse_skips_unsupported_and_ocr, test_set_record_type_and_batch_survives_bad_file |

## FR-4 Integrity (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| SHA-256 of raw bytes on first read, stored with name, size, timestamp | Done | `intake/service.sha256_file`, `evidence_files(sha256,size_bytes,first_read_at)` | test_intake_a::test_scan_audited_with_hashes, test_parse_detects_modified_original |
| Originals never modified, renamed, re-encoded or deleted | Done by construction | files are opened `rb` only; parse re-checks the hash before reading. No OS read-only flag is set; this is enforced by code paths, not by permissions | test_intake_a::test_originals_untouched, test_parse_detects_modified_original |
| Reports carry case no., source files and hashes, user, timestamp, disclaimer | Done | `docs/generator.py`, `docs/builtin.py` (`DISCLAIMER`), `export.py` | test_docs::test_report_content, test_s63_part_a_lists_every_record_with_hash, test_uploaded_report_template_gets_integrity_block |
| Letters and emails carry case no., user and timestamp only | Done | `docs/generator.py` | test_docs::test_letter_and_email_have_only_case_user_timestamp |
| Generated documents hashed and logged | Done | `generated_docs.sha256`, audit `DOC_GENERATE` | test_docs::test_letter_has_docx_and_pdf_hashed, test_doc_generate_audit_has_hashes |
| Regeneration creates a new version, never overwrites | Done | `docs/generator._next_version`, output `v<N>/` | test_docs::test_versions_increment_and_never_overwrite, test_distinct_titles_have_own_version_sequences |

## FR-5 Parsing (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| CDR fields | Done | `parsers/cdr.py`, `maps/airtel_cdr.yaml`, `jio_cdr.yaml` (also `vi_cdr.yaml`, `bsnl_cdr.yaml`, new and untracked) | test_parsers_a::test_cdr_semicolon_cp1252_and_direction_logic; test_intake_a::test_parse_counts_match_ground_truth |
| IPDR fields (IPs, ports, session start/end, volume, public IP/NAT) | Done | `parsers/ipdr.py`, `maps/generic_ipdr.yaml` | test_intake_a::test_parse_counts_match_ground_truth, test_row_counts_in_tables |
| CAF fields from CSV, XLSX, text-layer PDF | Done | `parsers/caf.py`, `maps/generic_caf.yaml`, `generic_caf_form.yaml` | test_parsers_a::test_caf_keyvalue_text; test_intake_a::test_caf_rows |
| Bank statements CSV, XLSX, PDF, varied layouts, UPI/reference | Done | `parsers/bank.py`, `narration.py`, `layout.py`, maps `sbi_csv`, `indianbank_xlsx`, `canara_xlsx`, `iob_pdf` (more are new and untracked) | test_parsers_a::test_bank_csv_signed_balance_and_footer_rows, test_narration; test_intake_a::test_bank_layout_features, test_new_layout_by_yaml_only. Only the layouts in the synthetic data are tested; real-bank coverage is unproven |
| Every row links to source file and row/page | Done | `file_id`, `sheet`, `row_no`, `page_no` on cdr, ipdr, caf, bank_txn; `GET /cases/{id}/rows/{table}/{row}` | test_intake_a::test_row_counts_in_tables; test_api::test_row_endpoint_returns_row_and_citation |
| Import summary: rows read, rejected with reasons, warnings; rejected rows never discarded | Done | `rejected_rows` table, `GET /cases/{id}/files/{fid}/rejected`; `FilesTab.tsx` import summary | test_intake_a::test_evidence_files_updated_and_rejected_rows_stored; test_api::test_rejected_rows_endpoint |

## FR-6 OCR (Optional)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Flag files needing OCR | Done | `intake/detect.py` (NEEDS_OCR for scanned PDF and images, pages without text layer), `ocr_available()` checks for a tesseract binary | test_intake_a::test_scan_inventory, test_output_folder_skipped_and_ocr_flag |
| Local page-by-page OCR on IO's start, per-page confidence | Not done | nothing calls tesseract; no OCR route, no `OCR` audit action. NEEDS_OCR files are skipped at parse | none |
| OCR output stored separately as "processed extract (OCR)"; low-confidence fields flagged | Not done | no table or storage for OCR output | none |
| Chat answers relying on OCR say so with confidence | Not done | the chat only reports that a file needs OCR (`file_inventory` tool) | test_agent_router and test_agent_answer cover the status answer only |

## FR-7 Chat (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Free-form questions in Tamil, English or mixed, answered in the IO's language | Done (rules mode); Partial for the optional local LLM | `agent/router.py`, `agent/lang.py`, `agent/templates.py`, `POST /cases/{id}/chat`; `ChatTab.tsx`. Rules router is accurate on the synthetic set only; the model path is tested with a fake server, not a real model | test_agent_answer::test_tamil_question_tamil_answer; test_agent_router::test_router_accuracy, test_detect_lang; test_agent_llm::test_tamil_answer_language_instruction; eval/heldout_v2 |
| Answers use case data plus linked common data | Done | `analysis/*`, `cross_case_matches` | test_analysis::test_cross_case_matches_cite_both_cases |
| Every factual answer cites case, file, row or page | Done | `[n]` markers and `citations` (table, row_id, file, sheet, row_no, page_no); source drawer in the frontend. Measured by `citation_correctness` in `eval/run_eval.py` | test_agent_verifier::test_template_text_has_citations_for_data_answers; test_analysis::test_facts_cover_literals |
| Absent data: say so, never guess | Done | refusal path in `agent/core.py` (`is_empty`), `templates.render_refusal` | test_agent_answer::test_refusals, test_refusal_lists_available_data, test_caf_only_for_numbers_in_caf |
| Follow-up questions | Done | `router.route(history)` | test_agent_answer::test_followup_that_number, test_followup_without_history_defaults_to_main_number; test_agent_router::test_followup_* |

## FR-8 Analysis (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Suspect/number profile | Done | `analysis/telecom.py` `number_profile`, `calls_between` | test_analysis::test_calls_between_and_profile |
| Top contacts, busiest days, time windows, first/last call per day, unique vs repeat | Done | `top_contacts`, `busiest_days`, `calls_in_window`, `night_activity`, `first_last_calls`, `unique_vs_repeat` | test_analysis::test_top_contacts_exact, test_busiest_first_last_unique, test_night_calls_match_ground_truth_and_boundaries, test_midnight_crossing_window |
| Match calls with bank transactions, configurable window | Done | `calls_near_transactions`, setting `txn_call_window_minutes` | test_analysis::test_calls_near_transactions_matches_ground_truth |
| Match IPDR IPs with other case data | Done | `ip_sessions`, `ip_cross_match` | test_analysis::test_ip_tools |
| Call forwarding, night activity, spikes, rapid credit-then-debit, round amounts | Done | `call_forwarding`, `night_activity`, `activity_spikes`, `rapid_credit_debit` (setting `rapid_out_minutes`), `round_amounts`, `sims_on_imei` | test_analysis::test_forwarding, test_spikes_and_overview_and_links, test_rapid_credit_debit, test_rapid_window_setting, test_round_amounts, test_imei_and_simbox |
| Findings are indicators, not conclusions, each with citations | Done | `INDICATOR_NOTE_*` in `agent/templates.py`; opinion requests refused | test_agent_verifier::test_indicator_label_on_detector_answers; test_agent_answer::test_refusals |

## FR-9 Guidance (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| "What next?" suggestions from gaps with finding and source | Done | `agent/suggest.py`, `GET /cases/{id}/suggestions`; `NextTab.tsx` | test_agent_answer::test_suggestions_rules, test_suggestions_via_answer |
| Structured case summary on request | Done | `case_summary` intent in `agent/core.py` | covered by router and eval questions only; no dedicated test of the summary content |

## FR-10 Legal (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Suggest provisions only on request, advisory, subject to Legal Cell verification, tied to case facts | Done | `agent/legal_advice.py`, `legal/provisions.json`, `POST /cases/{id}/legal`, `GET /legal/provisions` | test_agent_answer::test_legal_only_when_asked_and_advisory, test_legal_function_picks_by_facts, test_legal_reads_provisions_file; test_api::test_provisions_reference_shape. The provision text is author-written reference data, not checked by a lawyer |

## FR-11 Memory (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Chat stored per case in local PostgreSQL | Done | `chat_messages` table | test_api::test_chat_history_endpoint |
| Summaries when history exceeds the limit | Done | `agent/memory.py` (deterministic summary, not model-written) | test_agent_answer::test_memory_summary_after_many_turns |
| Nothing carried between cases | Done | all queries filter by `case_id` | test_agent_answer::test_per_case_isolation; test_analysis::test_other_case_data_is_not_mixed |

## FR-12 Documents (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Requested via chat ("generate notice to Airtel") | Not done | chat refuses document requests and points to the Documents tab (`render_refusal`, reason "document"). Documents are made from `DocsTab.tsx` | test_agent_answer::test_refusals (checks the refusal only) |
| Reports, letters to operators and banks, email drafts, from reusable IO-supplied templates, English and Tamil | Done | `docs/builtin.py` (letters, report, S.63 Part A, email), `POST /templates`, `docs/generator.py` | test_docs::test_seeded_templates, test_uploaded_template_discovery_and_use, test_tamil_templates_render_in_docx_and_pdf, test_upload_rejects_bad_files |
| No unfilled placeholder; asks for missing mandatory fields | Done | `MissingFields` -> HTTP 422 with `missing_fields`; UI highlights them | test_docs::test_missing_fields_returns_422_list, test_blank_values_count_as_missing, test_no_leftover_placeholders_in_any_builtin, test_leftover_placeholder_in_value_is_rejected_and_cleaned |
| Reports and letters PDF and DOCX; emails plain text; app never sends email | Done | `docs/generator.py` (PDF via LibreOffice); there is no mail code | test_docs::test_letter_has_docx_and_pdf_hashed, test_letter_and_email_have_only_case_user_timestamp |
| Output folder per case, excluded from scans, with version, author, timestamp | Done | `<case folder>/_thadayam_output/<title>/v<N>/`, `generated_docs` | test_docs::test_title_path_traversal_stays_inside_output, test_download_and_path_confinement; test_intake_a::test_output_folder_skipped_and_ocr_flag |

## FR-13 Audit (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Log login, case access, folder assignment, scan, parse, query, document generation, export, with user, computer, timestamp, source file reference | Done | `audit.py`; actions LOGIN, LOGIN_FAILED, LOGOUT, LOCK, UNLOCK, CASE_CREATE, FOLDER_ASSIGN, CASE_OPEN, SCAN, RECORD_TYPE_SET, PARSE, QUERY, ANALYSIS, DOC_GENERATE, DOC_DOWNLOAD, EXPORT, EXPORT_ANONYMISED, TEMPLATE_UPLOAD, USER_CREATE | test_api::test_every_action_is_audited_end_to_end; test_intake_a::test_scan_audited_with_hashes, test_parse_audit_entry; test_agent_answer::test_audit_query_entry; test_auth::test_login_audit_has_computer_name |
| OCR event logged | Not done | no OCR runs, so none is logged | none |
| Append-only, tamper-evident | Done | DB trigger blocks UPDATE/DELETE/TRUNCATE; SHA-256 hash chain; `GET /admin/audit/verify` | test_api::test_audit_is_append_only_for_everyone; test_auth::test_every_audit_entry_in_chain_valid. A superuser can still drop the trigger; the chain check then detects edits |
| Admin can view and export | Done | `GET /admin/audit`, `/admin/audit/export` (CSV, injection-safe); `Admin.tsx` | test_api::test_admin_audit_listing_filter_verify_export, test_audit_export_neutralises_csv_injection |

## FR-14 Local (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Desktop app, local PostgreSQL, no server | Done | `main.py`, `desktop.py` (pywebview optional), `db.py`; `README_RUN.md` | test_api::test_main_binds_loopback_without_access_log, test_spa_static_serving |
| Local model, no external API, offline | Done | default `THADAYAM_LLM=none` (rules). Optional Ollama/llama.cpp client accepts loopback URLs only | test_agent_llm::test_loopback_only, test_env_configuration |

## FR-15 Model (Mandatory)

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Openly licensed local model; record base model, version, licence, prompts, tools | Partial | `docs/MODEL_CARD.md`, `agent/llm.py` (`SYSTEM_PROMPT`, `model_info`), `GET /system/model`. The shipped default is the rules engine, not an LLM. No LLM has been evaluated in this repository (see `eval/results/model_comparison.md`) | test_agent_llm::test_model_info_none_and_sha_cached, test_ollama_model_info_uses_server_digest, test_tool_schemas_valid |
| Works in Tamil, English, mixed | Done (rules) | as FR-7 | eval/heldout_v2, test_agent_router |
| Answers only from case data with citations; calculations by DB or code | Done | tools compute in SQL/Python; `agent/verifier.py` rejects numbers not in tool facts and falls back to templates | test_agent_verifier::test_injected_fakes_are_caught, test_template_answers_always_verify; test_agent_llm::test_fabricated_number_triggers_one_regeneration_then_ok, test_persistent_fabrication_falls_back_to_template |
| Behaviour rules enforced in config and checks, not UI | Done | router refusals (sensitive, opinion, fabricate, document), verifier, server-side roles | test_agent_llm::test_sensitive_requests_never_reach_the_model; test_agent_answer::test_refusals |
| No training on case data; anonymised export by Admin only | Done | no training code; `export.anonymised_export`, `POST /admin/cases/{id}/anonymised-export` | test_api::test_anonymised_export_admin_only, test_anonymised_export_has_no_originals_and_is_consistent, test_anonymised_key_is_per_export |
| Training and evaluation data synthetic or lawful | Done | `synthdata/`, `demo_data/`; deterministic generator | test_synth_a::test_deterministic_and_seed_sensitive, test_ground_truth_schema |
| Release name, version, SHA-256, logged per chat session and document | Partial | model name/version/sha256 stored on every assistant chat message and every generated document (`chat_messages.model_*`, `generated_docs.model_*`). In rules mode the hash is of the rules code. There is no separate application-release hash or version file | test_agent_answer::test_answer_contract_and_storage; test_docs::test_doc_generate_audit_has_hashes |
| Written model documentation | Done | `docs/MODEL_CARD.md` | none (document) |
| Pre-acceptance evaluation: accuracy, Tamil/English/mixed quality, refusal, fabrication | Done | `eval/run_eval.py`, `eval/questions.jsonl`, `heldout_questions.jsonl`, `heldout_v2_questions.jsonl`, `eval/results/`, `GET /system/eval`, `System.tsx` | test_agent_eval::test_question_set_shape, test_eval_run_scores, test_score_one_detects_missing_and_fabrication; test_api::test_eval_404_then_200 |
| Minimum hardware spec stated | Done | `docs/HARDWARE.md` | none (document) |

## FR-16 NFR

| Req | Status | Implemented in | Tests |
|---|---|---|---|
| Parse 100k-row CDR within a few minutes | Done | `intake/service._parse_one` uses COPY | test_intake_perf::test_parse_100k_row_cdr |
| Chat answers in seconds | Done (rules) | p50 about 12 ms, p95 about 23 ms in rules mode (`eval/results/latest.json`). Local LLM latency is hardware-dependent and not measured | eval only |
| Failures don't halt a batch; jobs resumable | Done | per-file transaction, per-file commit, status FAILED plus reason; re-parse replaces rows | test_intake_a::test_set_record_type_and_batch_survives_bad_file, test_reparse_replaces_rows. "Resumable" means re-run the failed files; there is no persistent job queue |
| Plain Tamil and English labels | Done | `frontend/src/i18n.tsx` (Tamil and English for every label) | none (no UI tests in the repo) |
| Encryption at rest where supported | Not done in the app | `schema.sql` enables the `pgcrypto` extension but nothing uses it. Documentation (`docs/HARDWARE.md`) asks the operator to use BitLocker or LUKS for the disk. Uploaded templates and generated documents are plain files | none |
| No connections accepted from other machines | Done | uvicorn bound to 127.0.0.1; Host-header check; CORS limited to the Vite dev origins | test_api::test_main_binds_loopback_without_access_log, test_foreign_host_header_refused, test_cors_allows_only_vite_dev_origins |
| No case data in logs outside the DB | Partial | access log off (tested). Application logging calls such as `log.warning("parse failed ...: %s", exc)` in `intake/service.py` can include exception text from a file; no test scans log output | test_api::test_main_binds_loopback_without_access_log (access log only) |

## Gaps

1. **FR-6 OCR (optional) is flagged only.** Scanned PDFs and images are detected and marked NEEDS_OCR, and parse skips them. No OCR is run, there is no per-page confidence, no "processed extract (OCR)" storage and no OCR audit event. This is the largest functional gap.
2. **FR-12 chat-requested documents.** Chat refuses "generate notice to Airtel" and sends the IO to the Documents tab. Document generation itself is complete.
3. **FR-16 encryption at rest.** Not implemented by the app. `pgcrypto` is enabled but unused. The only mitigation is the instruction in `docs/HARDWARE.md` to use disk encryption.
4. **FR-16 logs.** Only the HTTP access log is verified off. Other log lines may carry exception text from files and are untested.
5. **FR-15 model.** The default is a rules engine, so no openly licensed LLM has been run through the pre-acceptance evaluation. The LLM code path is tested only against a fake server. There is no separate application-release version and hash beyond the model/rules hash.
6. **FR-2 case status.** The `status` column exists but no route closes or reopens a case.
7. **FR-5 bank layouts.** Layout coverage is proven only for the synthetic statements; unseen real bank layouts need a YAML map each.
8. **FR-4 originals.** Protection is by code (read-only opens, hash re-check). The files are not made read-only at OS level.
9. **FR-16 UI labels and the inactivity timer in the browser** have no automated test.
10. **FR-10 legal reference data** (`legal/provisions.json`) has not been reviewed by a legal officer.
11. **Citation completeness.** `eval/run_eval.py` now measures this. Most answers that state a last-call date or time cite an example row rather than the row that holds that date, so `answers_fully_cited` is low (see the eval output).
