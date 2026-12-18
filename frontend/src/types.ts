export type Role = 'IO' | 'ADMIN';
export interface User { id: number; username: string; role: Role; full_name?: string }
export interface Citation {
  table: 'cdr' | 'ipdr' | 'caf' | 'bank_txn' | 'evidence_files' | 'cases';
  row_id: number;
  /** Aggregate citation: every row a stated total adds up. */
  row_ids?: number[];
  file: string;
  sheet?: string | null;
  row_no?: number | null;
  page_no?: number | null;
}
export interface CaseSummary {
  id: number; crime_no: string; station?: string; district?: string; status: string;
  updated_at?: string; file_count?: number; last_activity?: string;
  incident_date?: string; description?: string; folder_path?: string;
}
export type FileStatus = 'READY' | 'NEEDS_OCR' | 'UNSUPPORTED' | 'PARSED' | 'FAILED';
export type RecordType = 'CDR' | 'IPDR' | 'CAF' | 'BANK' | 'OTHER';
export interface EvidenceFile {
  id: number; rel_path: string; size_bytes: number; sha256: string; file_kind?: string;
  record_type: RecordType; layout?: string | null; status: FileStatus; status_reason?: string | null;
  rows_read?: number | null; rows_ok?: number | null; rows_rejected?: number | null;
}
export interface CaseDetail extends CaseSummary { files: EvidenceFile[] }
export interface ImportSummary {
  file_id: number; rel_path: string; record_type: string; layout?: string | null;
  rows_read: number; rows_ok: number; rows_rejected: number;
  rejected_sample?: { row_no?: number | null; page_no?: number | null; reason: string }[];
  warnings?: string[];
}
export interface RejectedRow { id?: number; sheet?: string | null; row_no?: number | null; page_no?: number | null; raw?: string | null; reason: string }
export interface Verification { checked: number; passed: number; failed: unknown[] }
export interface ChatMessage {
  id: number | string; role: 'user' | 'assistant' | 'summary'; content: string; lang?: string | null;
  citations?: Citation[]; verification?: Verification | null;
  model?: { name?: string; version?: string } | null;
  model_name?: string | null; model_version?: string | null; created_at?: string;
}
export interface RowResponse {
  row: Record<string, unknown>; citation: Citation;
  file?: { rel_path?: string; sha256?: string } | null;
}
export interface LinkNode { id: string; kind: 'case' | 'phone' | 'imei' | 'account' | 'ip'; label?: string; case_id?: number; name?: string; holder?: string; bank?: string; district?: string; shared_with?: string[]; has_statement?: boolean }
export interface LinkEdge { source: string; target: string; label?: string; kind?: string; weight?: number; citations?: Citation[] }
export interface LinkMatch {
  kind: string; value: string; other_case?: { id?: number; crime_no: string };
  citations?: Citation[]; note?: string;
}
export interface LinksResponse { nodes: LinkNode[]; edges: LinkEdge[]; matches: LinkMatch[] }
export interface MoneyNode { id: string; cash_out?: boolean; account?: string; holder?: string; bank?: string; layer?: number; role?: string }
export interface MoneyEdge {
  layer?: number; source: string; target: string; amount: number; ts?: string; delay_min?: number | null;
  mode?: string; citation?: Citation; citations?: Citation[];
}
export interface MoneySummary { first_layer_total?: number | string; first_layer_cash?: number | string; [k: string]: unknown }
export interface MoneyTrail { nodes: MoneyNode[]; edges: MoneyEdge[]; summary?: MoneySummary; roots?: string[] }
export interface TowerPoint { ts: string; to_ts?: string; events?: number; cell_id?: string; tower_addr?: string; lat: number; lon: number; citation?: Citation }
export interface Suggestion { text: string; text_ta?: string; finding?: string; finding_ta?: string; citations?: Citation[] }
export interface Template { id: number; name: string; doc_kind: string; lang: string; fields?: (string | { name: string; label?: string; label_ta?: string; required?: boolean })[] }
export interface GeneratedDoc {
  id: number; title: string; version: number; doc_kind: string; author?: string; author_id?: number;
  created_at: string; model_name?: string | null; sha256?: Record<string, string>; out_paths?: Record<string, string>;
}
export interface ModelInfo { name: string; version: string; sha256: string; backend: string; available: boolean }
export interface EvalResult {
  accuracy: number; refusal_correct: number; fabrication_rate: number;
  by_lang?: Record<string, number | { accuracy?: number; n?: number }>; n: number; p50_ms: number;
  model?: { name?: string; version?: string } | string;
}
export interface AuditRow { id: number; ts: string; username?: string; computer_name?: string; action: string; case_id?: number | null; detail?: unknown }
