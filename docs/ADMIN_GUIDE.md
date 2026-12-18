# Thadayam: Administrator guide

Thadayam is one program plus a PostgreSQL database on a single computer. The server listens on 127.0.0.1 only, so other machines cannot connect, and it needs no internet.

## 1. Install
Requirements: Python 3.12+, PostgreSQL 16 on the same computer, LibreOffice (`soffice`, for PDF output), a Tamil-capable font (Noto Sans Tamil, Latha or FreeSerif). Minimum hardware: 4 cores, 8 GB RAM, 10 GB free SSD (see `docs/HARDWARE.md`).
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # optional: pip install pywebview
createdb -h /tmp -p 5433 -U postgres thadayam          # or set THADAYAM_DSN to your database
cd backend && python -m thadayam.seed                  # tables, demo users, settings, built-in templates
```
Turn on full-disk encryption (BitLocker on Windows, LUKS on Ubuntu). Thadayam does not encrypt data itself.

## 2. Start and stop
```bash
cd backend && python -m thadayam.main     # open http://127.0.0.1:8765
python desktop.py                         # from the repository root: native window
```
Stop with Ctrl+C. Settings by environment variable: `THADAYAM_DSN` (database), `THADAYAM_PORT` (default 8765), `THADAYAM_DATA` (uploaded templates, default `~/.thadayam`), `THADAYAM_LLM` (`none` = rules, default; `ollama` or `llamacpp` = optional local model on this computer). The access log is off, so no case data is written to log files.

## 3. Users and roles
Two roles. **IO** (விசாரணை அதிகாரி): cases, files, chat, documents. **ADMIN** (நிர்வாகி): users, audit, anonymised export, System page. These are enforced by the server: an Administrator cannot open cases, chat, parse or generate documents, and an IO cannot open Administration.
1. Sign in as `admin`. The seeded passwords are `Admin@2026` (admin) and `Thadayam@2026` (io.kumar). **Change both on first use**: create new users, then stop using the demo ones. There is no password-change screen or user-delete in this version; keep this in mind when naming accounts.
2. **Administration, Users** (நிர்வாகம், பயனர்கள்): **Add user** (பயனர் சேர்) with user name, full name, password and role.
3. The inactivity lock is the `inactivity_minutes` row of the `settings` table (default 30). Two analysis windows are also there: `txn_call_window_minutes` (30) and `rapid_out_minutes` (60). Change with `psql`, for example `UPDATE settings SET value='15' WHERE key='inactivity_minutes';`. Seeding never overwrites these values.

## 4. Audit log
**Administration, Audit log** (தணிக்கை பதிவு) shows every login, case open, folder assignment, scan, parse, question, document, export, with user, computer name, time and file reference.
- **Verify chain** (சங்கிலியைச் சரிபார்): recomputes the hash chain. "Chain intact" means no entry was changed or removed. Run it before each export and at least weekly.
- **Export CSV** (CSV ஏற்றுமதி): downloads the whole log with the hashes. The export is itself logged.
- No role can edit or delete entries: the database blocks it. If the chain check fails, stop using the machine, keep a copy of the database and report it.

## 5. Anonymised export
**Anonymised export** (அநாமதேய ஏற்றுமதி): enter the case ID and press Export to get a ZIP of the parsed rows with names, numbers and accounts replaced by pseudonyms. Pseudonyms are consistent inside one export and cannot be linked between exports. It contains no original files. Only the Administrator can do this. Case data is never used to train a model.

## 6. System page
**System** (அமைப்பு) shows the model name, version and hash in use and the last evaluation scorecard (`eval/results/latest.json`, made with `python eval/run_eval.py`). The same name, version and hash are stored with every answer and document.

## 7. Backup and restore
Case data is in the PostgreSQL database and in each case folder (originals plus `_thadayam_output`). Back up both to encrypted media that stays under your control.
```bash
pg_dump -h /tmp -p 5433 -U postgres -Fc thadayam > thadayam_$(date +%F).dump
createdb -h /tmp -p 5433 -U postgres thadayam_restored
pg_restore -h /tmp -p 5433 -U postgres -d thadayam_restored thadayam_2026-12-18.dump
```
Restore into a new database, run **Verify chain**, then switch `THADAYAM_DSN`. Also copy `~/.thadayam` (uploaded templates). Test a restore once a month.

## 8. What never leaves the machine
- No case data, questions or answers are sent to any service. There is no cloud API, telemetry or update call.
- The web server accepts local connections only; requests with a foreign Host header are refused.
- The optional language model runs locally (Ollama or llama.cpp on the same computer; non-local URLs are refused).
- Email is never sent by the app. Drafts are text for the officer to copy.
- Data leaves only by an explicit action: an officer downloads a document or evidence pack, or you export the audit CSV or an anonymised ZIP. Each is logged. Control where those files are saved.

## 9. Known limits
Scanned documents and images are flagged "Needs OCR" and not read. Files are not encrypted by Thadayam. Case status cannot be changed to Closed in this version.
