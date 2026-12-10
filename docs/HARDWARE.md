# Thadayam hardware and software requirements

FR-15 asks for a stated minimum hardware specification. Thadayam runs entirely on one computer: the app, the PostgreSQL database and, if used, the local language model. No server and no internet connection are needed.

## Requirements

| | **Minimum** (rules mode) | **Recommended** (with local model) |
|---|---|---|
| CPU | 4 cores, x86-64, 2015 or later (Intel Core i5 6th gen / AMD Ryzen 3 or better) | 8 cores (Intel Core i7 10th gen / Ryzen 7 or better), AVX2 |
| RAM | 8 GB | 16 GB |
| Free disk | 10 GB SSD | 25 GB SSD |
| GPU | Not needed | Not needed. An NVIDIA GPU with 8 GB or more VRAM makes the model 5–10× faster |
| Display | 1366×768 | 1920×1080 |
| OS | Windows 10/11 64-bit, or Ubuntu 22.04+ | same |
| Network | None. The app works fully offline; the server listens on 127.0.0.1 only | same |

**Rules mode** is the default: answers come from deterministic tools and templates, with no language model. **Local-model mode** is optional: an openly licensed model running on the same machine phrases the answers (see `MODEL_CARD.md`).

## Where the numbers come from

Measured on the development machine (4-core CPU, 15 GB RAM, no GPU) with the synthetic demo data loaded (two cases, about 26,000 parsed rows and identifiers):

| Component | Measured | Planned for |
|---|---|---|
| Thadayam backend (Python, FastAPI) | 215 MB RAM | 300 MB |
| PostgreSQL 16, all processes | 230 MB RAM | 500 MB (larger caches for big cases) |
| Desktop window (system WebView) | about 300 MB RAM (typical) | 400 MB |
| LibreOffice, during DOCX→PDF conversion only | about 300 MB RAM (typical), a few seconds | 400 MB |
| Database on disk, demo cases | 16 MB | about 60 MB per case of 100,000 CDR rows plus statements |
| Application install (Python environment, built frontend) | 285 MB | 1 GB including LibreOffice |
| 100,000-row CDR parse | 6.9 s | well under FR-16's "a few minutes" |
| Chat answer, rules mode | 12 ms median, 25 ms 95th percentile | |

That totals about 1.5 GB in use alongside the operating system, which is why 8 GB is the minimum.

**Local model:** a 7-billion-parameter model at 4-bit quantisation (Qwen2.5-7B-Instruct, Q4_K_M) is a 4.7 GB file and needs about 6 GB of RAM while loaded. On an 8-core CPU, expect roughly 5–10 words per second, so a typical answer takes 10–30 seconds. With 8 GB of RAM in total, use rules mode or a 3-billion-parameter model instead. We have not yet benchmarked these local-model figures on our own hardware; they are typical published figures for this model size, and the model comparison will replace them with measured ones.

## Software installed with Thadayam

- PostgreSQL 16, local, with data encrypted at rest where the OS supports it (BitLocker on Windows, LUKS on Ubuntu)
- Python 3.11 or later, with the packages in `requirements.txt`
- LibreOffice 7 or later, headless, for PDF output of letters and reports
- Optional: Ollama or llama.cpp, with one model file, for local-model mode
- Fonts: Noto Sans Tamil (or another Unicode Tamil font) for Tamil screens and documents

## Scaling notes

- Larger cases grow the database linearly; analysis queries use indexes on case, number, IMEI, account and time.
- Many concurrent cases are fine: each case is isolated by its case id, and only the active case is queried.
- A shared multi-user server is out of scope (FR-14: a desktop app with no server). For a unit, each officer's workstation runs its own instance.
