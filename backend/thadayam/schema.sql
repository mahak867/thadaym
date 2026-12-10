-- Thadayam schema (PostgreSQL 16). Single local database, no server mode.
-- Every parsed row keeps (file_id, sheet, row_no/page_no) so any answer can cite it.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
  id            SERIAL PRIMARY KEY,
  username      TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,                       -- bcrypt
  role          TEXT NOT NULL CHECK (role IN ('IO','ADMIN')),
  full_name     TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
  token         TEXT PRIMARY KEY,
  user_id       INT NOT NULL REFERENCES users(id),
  computer_name TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen     TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked        BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);  -- e.g. inactivity_minutes=30, txn_call_window_minutes=30, rapid_out_minutes=60

CREATE TABLE IF NOT EXISTS cases (
  id            SERIAL PRIMARY KEY,
  crime_no      TEXT NOT NULL UNIQUE,
  incident_date DATE,
  station       TEXT,
  district      TEXT,
  description   TEXT,
  folder_path   TEXT NOT NULL,                       -- chosen by the IO, exactly one
  status        TEXT NOT NULL DEFAULT 'OPEN',
  created_by    INT REFERENCES users(id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- FR-3/FR-4: one row per file found in the case folder
CREATE TABLE IF NOT EXISTS evidence_files (
  id            SERIAL PRIMARY KEY,
  case_id       INT NOT NULL REFERENCES cases(id),
  rel_path      TEXT NOT NULL,
  size_bytes    BIGINT NOT NULL,
  sha256        TEXT NOT NULL,                       -- raw bytes, first read
  file_kind     TEXT NOT NULL,                       -- CSV|XLSX|XLS|PDF_TEXT|PDF_SCANNED|IMAGE|TEXT|UNSUPPORTED
  record_type   TEXT NOT NULL DEFAULT 'OTHER',       -- CDR|IPDR|CAF|BANK|OTHER (officer may correct)
  layout        TEXT,                                -- YAML map id used, e.g. airtel_cdr_v1
  status        TEXT NOT NULL DEFAULT 'READY',       -- READY|NEEDS_OCR|UNSUPPORTED|PARSED|FAILED
  status_reason TEXT,
  rows_read     INT, rows_ok INT, rows_rejected INT,
  first_read_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  parsed_at     TIMESTAMPTZ,
  UNIQUE (case_id, rel_path)
);

CREATE TABLE IF NOT EXISTS rejected_rows (
  id        BIGSERIAL PRIMARY KEY,
  file_id   INT NOT NULL REFERENCES evidence_files(id),
  sheet     TEXT,
  row_no    INT,
  page_no   INT,
  raw       TEXT,
  reason    TEXT NOT NULL
);

-- FR-5.1 CDR
CREATE TABLE IF NOT EXISTS cdr (
  id          BIGSERIAL PRIMARY KEY,
  case_id     INT NOT NULL REFERENCES cases(id),
  file_id     INT NOT NULL REFERENCES evidence_files(id),
  sheet       TEXT, row_no INT NOT NULL,
  target_no   TEXT NOT NULL,          -- the number whose CDR this is (normalised 10 digits)
  other_no    TEXT,                   -- B-party (normalised when Indian mobile)
  call_type   TEXT NOT NULL,          -- MO|MT|SMS_MO|SMS_MT|FWD|DATA
  start_ts    TIMESTAMP NOT NULL,     -- local IST, naive
  duration_s  INT,
  imei        TEXT, imsi TEXT,
  cell_id     TEXT, tower_addr TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION,
  fwd_to      TEXT,
  operator    TEXT
);
CREATE INDEX IF NOT EXISTS cdr_case_target ON cdr(case_id, target_no, start_ts);
CREATE INDEX IF NOT EXISTS cdr_other ON cdr(other_no);
CREATE INDEX IF NOT EXISTS cdr_imei ON cdr(imei);

-- FR-5.2 IPDR
CREATE TABLE IF NOT EXISTS ipdr (
  id          BIGSERIAL PRIMARY KEY,
  case_id     INT NOT NULL REFERENCES cases(id),
  file_id     INT NOT NULL REFERENCES evidence_files(id),
  sheet       TEXT, row_no INT NOT NULL,
  msisdn      TEXT,
  src_ip      TEXT, src_port INT,
  public_ip   TEXT, public_port INT,   -- NAT details where present
  dst_ip      TEXT, dst_port INT,
  start_ts    TIMESTAMP, end_ts TIMESTAMP,
  bytes_up    BIGINT, bytes_down BIGINT,
  imei        TEXT, cell_id TEXT
);
CREATE INDEX IF NOT EXISTS ipdr_case ON ipdr(case_id, msisdn, start_ts);

-- FR-5.3 CAF (subscriber)
CREATE TABLE IF NOT EXISTS caf (
  id            BIGSERIAL PRIMARY KEY,
  case_id       INT NOT NULL REFERENCES cases(id),
  file_id       INT NOT NULL REFERENCES evidence_files(id),
  sheet TEXT, row_no INT, page_no INT,
  msisdn        TEXT NOT NULL,
  name          TEXT, father_or_spouse TEXT, dob DATE,
  address       TEXT,
  id_type       TEXT, id_number TEXT,
  iccid         TEXT, imei_at_activation TEXT,
  activation_date DATE,
  operator      TEXT, circle TEXT
);
CREATE INDEX IF NOT EXISTS caf_msisdn ON caf(msisdn);

-- FR-5.4 bank statements
CREATE TABLE IF NOT EXISTS bank_txn (
  id            BIGSERIAL PRIMARY KEY,
  case_id       INT NOT NULL REFERENCES cases(id),
  file_id       INT NOT NULL REFERENCES evidence_files(id),
  sheet TEXT, row_no INT, page_no INT,
  bank          TEXT,
  account_no    TEXT NOT NULL,        -- account the statement belongs to
  holder_name   TEXT,
  txn_ts        TIMESTAMP NOT NULL,   -- date + time if available (time may be 00:00 when absent)
  has_time      BOOLEAN NOT NULL DEFAULT FALSE,
  narration     TEXT,
  debit         NUMERIC(14,2) NOT NULL DEFAULT 0,
  credit        NUMERIC(14,2) NOT NULL DEFAULT 0,
  balance       NUMERIC(14,2),
  counterparty  TEXT,                 -- account no / UPI VPA / name parsed from narration
  utr_or_ref    TEXT,
  mode          TEXT                  -- UPI|IMPS|NEFT|RTGS|ATM|CASH|CARD|OTHER
);
CREATE INDEX IF NOT EXISTS bank_case_acct ON bank_txn(case_id, account_no, txn_ts);
CREATE INDEX IF NOT EXISTS bank_counterparty ON bank_txn(counterparty);

-- FR-2.4 cross-case: normalised identifiers seen in each case (filled after parsing)
CREATE TABLE IF NOT EXISTS identifiers (
  id        BIGSERIAL PRIMARY KEY,
  case_id   INT NOT NULL REFERENCES cases(id),
  kind      TEXT NOT NULL,            -- PHONE|IMEI|ACCOUNT|UPI|IP|NAME|IFSC
  value     TEXT NOT NULL,
  src_table TEXT NOT NULL, src_row_id BIGINT NOT NULL,
  file_id   INT NOT NULL REFERENCES evidence_files(id),
  UNIQUE (case_id, kind, value, src_table, src_row_id)
);
CREATE INDEX IF NOT EXISTS identifiers_kv ON identifiers(kind, value);

-- FR-11 chat memory (per case, never shared)
CREATE TABLE IF NOT EXISTS chat_messages (
  id          BIGSERIAL PRIMARY KEY,
  case_id     INT NOT NULL REFERENCES cases(id),
  user_id     INT REFERENCES users(id),
  role        TEXT NOT NULL CHECK (role IN ('user','assistant','summary')),
  lang        TEXT,                    -- ta|en|mixed
  content     TEXT NOT NULL,
  citations   JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{table,row_id,file,sheet,row_no,page_no}]
  verification JSONB,                  -- {"checked":n,"passed":n,"failed":[...]}
  model_name  TEXT, model_version TEXT, model_sha256 TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- FR-12 templates + generated documents (versioned, never overwritten)
CREATE TABLE IF NOT EXISTS templates (
  id          SERIAL PRIMARY KEY,
  name        TEXT NOT NULL,
  doc_kind    TEXT NOT NULL CHECK (doc_kind IN ('REPORT','LETTER','EMAIL')),
  lang        TEXT NOT NULL DEFAULT 'en',
  file_path   TEXT NOT NULL,           -- .docx (docxtpl) or .txt (email)
  fields      JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_by  INT REFERENCES users(id),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS generated_docs (
  id          SERIAL PRIMARY KEY,
  case_id     INT NOT NULL REFERENCES cases(id),
  template_id INT REFERENCES templates(id),
  doc_kind    TEXT NOT NULL,
  title       TEXT NOT NULL,
  version     INT NOT NULL,
  out_paths   JSONB NOT NULL,          -- {"docx": "...", "pdf": "...", "txt": "..."}
  sha256      JSONB NOT NULL,          -- per output path
  author_id   INT REFERENCES users(id),
  model_name  TEXT, model_version TEXT, model_sha256 TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (case_id, title, version)
);

-- FR-13 append-only, hash-chained audit log
CREATE TABLE IF NOT EXISTS audit_log (
  id            BIGSERIAL PRIMARY KEY,
  ts            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  user_id       INT,
  username      TEXT,
  computer_name TEXT,
  action        TEXT NOT NULL,         -- LOGIN, LOGOUT, CASE_OPEN, FOLDER_ASSIGN, SCAN, PARSE, OCR, QUERY, DOC_GENERATE, EXPORT, ...
  case_id       INT,
  detail        JSONB NOT NULL DEFAULT '{}'::jsonb,   -- includes source file refs
  prev_hash     TEXT NOT NULL,
  row_hash      TEXT NOT NULL
);

CREATE OR REPLACE FUNCTION audit_block_mutation() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only';
END; $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_no_update ON audit_log;
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_block_mutation();
