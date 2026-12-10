# Running Thadayam

Thadayam runs entirely on one laptop. Nothing leaves the machine and the server only listens on `127.0.0.1`.

## Requirements
- Python 3.12+
- PostgreSQL 16 on the same machine
- LibreOffice (`soffice`) for DOCX to PDF conversion
- A font with Tamil glyphs for Tamil PDFs (for example Noto Sans Tamil, Latha, or FreeSerif)
- Optional: `pip install pywebview` for a native window

## One-time setup
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
createdb -h /tmp -p 5433 -U postgres thadayam      # or point THADAYAM_DSN at your own database
cd backend
python -m thadayam.seed                            # creates tables, demo users, settings, built-in templates
```
Demo users: `io.kumar` / `Thadayam@2026` (IO) and `admin` / `Admin@2026` (ADMIN). Change both passwords after the first login.

## Run
```bash
cd backend
python -m thadayam.main            # http://127.0.0.1:8765  (init_db + seed run on startup)
# or, from the repository root, as a desktop window:
python desktop.py
```
The frontend (`frontend/dist`) is served at `/` when it has been built. For development run `npm run dev` in `frontend/`; the API allows CORS only from `http://127.0.0.1:5173` and `http://localhost:5173`.

## Environment variables
| Variable | Default | Meaning |
|---|---|---|
| `THADAYAM_DSN` | `host=/tmp port=5433 dbname=thadayam user=postgres` | PostgreSQL connection |
| `THADAYAM_PORT` | `8765` | HTTP port (always bound to 127.0.0.1) |
| `THADAYAM_DATA` | `~/.thadayam` | Where uploaded templates are stored |
| `THADAYAM_LLM` | `none` | LLM backend (`none`, `ollama`, `llamacpp`) |

## Tests
```bash
cd backend
python -m pytest tests -q          # creates and drops thadayam_test_c
```

## Notes
- Documents are written to `<case folder>/_thadayam_output/<title>/v<N>/` and never overwritten.
- Access logging is off, so no case data is written to log files.
- Settings (`inactivity_minutes`, `txn_call_window_minutes`, `rapid_out_minutes`) live in the `settings` table.
- Built-in letter templates are programmatically generated into `backend/thadayam/docs/builtin_templates/`. Edit those `.docx` files or upload your own under Templates; use Jinja fields such as `{{ operator_name }}`. Fields named `opt_...` are optional.
