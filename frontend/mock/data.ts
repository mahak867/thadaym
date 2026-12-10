// Realistic synthetic demo data for the dev-only mock API (VITE_MOCK=1).
export type Row = Record<string, unknown>;

export const S = '9843012345', S2 = '9843067890', A1PH = '9751123456';
export const IMEI_X = '356938035643809';
export const CASE_A = { id: 1, crime_no: 'CCW/CBE/2026/0451', incident_date: '2026-03-14', station: 'Coimbatore City Cyber Crime PS', district: 'Coimbatore', status: 'OPEN',
  description: 'Investment fraud via fake trading app; victim R. Meenakshi lost ₹38,00,000.', folder_path: '/home/io/cases/CCW-CBE-2026-0451', updated_at: '2026-12-09T16:42:00', last_activity: '2026-12-09T16:42:00' };
export const CASE_B = { id: 2, crime_no: 'CCW/TPR/2026/0112', incident_date: '2026-02-02', station: 'Tiruppur Cyber Crime PS', district: 'Tiruppur', status: 'OPEN',
  description: 'Part-time task scam.', folder_path: '/home/io/cases/CCW-TPR-2026-0112', updated_at: '2026-12-04T11:05:00', last_activity: '2026-12-04T11:05:00' };

const sha = (n: number) => Array.from({ length: 64 }, (_, i) => '0123456789abcdef'[(n * 7 + i * 13 + (i * i) % 11) % 16]).join('');

export const FILES_A = [
  { id: 11, rel_path: 'telecom/airtel_cdr_9843012345.csv', size_bytes: 8421377, record_type: 'CDR', file_kind: 'CSV', layout: 'airtel_cdr_v2', status: 'READY' },
  { id: 12, rel_path: 'telecom/jio_cdr_9843067890.xlsx', size_bytes: 2310452, record_type: 'CDR', file_kind: 'XLSX', layout: 'jio_cdr_v1', status: 'READY' },
  { id: 13, rel_path: 'telecom/caf_9843012345_airtel.pdf', size_bytes: 412880, record_type: 'CAF', file_kind: 'PDF_TEXT', layout: 'airtel_caf_v1', status: 'READY' },
  { id: 14, rel_path: 'telecom/ipdr_9843012345.csv', size_bytes: 15733210, record_type: 'IPDR', file_kind: 'CSV', layout: 'ipdr_generic', status: 'READY' },
  { id: 15, rel_path: 'bank/sbi_victim_meenakshi.pdf', size_bytes: 698421, record_type: 'BANK', file_kind: 'PDF_TEXT', layout: 'sbi_pdf_v1', status: 'READY' },
  { id: 16, rel_path: 'bank/indianbank_A1_senthil.xlsx', size_bytes: 188224, record_type: 'BANK', file_kind: 'XLSX', layout: 'indianbank_v1', status: 'READY' },
  { id: 17, rel_path: 'bank/iob_B1_arun.csv', size_bytes: 92114, record_type: 'BANK', file_kind: 'CSV', layout: 'iob_csv_v1', status: 'READY' },
  { id: 18, rel_path: 'bank/canara_B2_vignesh.csv', size_bytes: 80231, record_type: 'BANK', file_kind: 'CSV', layout: 'canara_csv_v1', status: 'READY' },
  { id: 19, rel_path: 'complaint/scanned_complaint_copy.pdf', size_bytes: 3920411, record_type: 'OTHER', file_kind: 'PDF_SCANNED', status: 'NEEDS_OCR', status_reason: 'Image-only PDF (no text layer). Start OCR to read it.' },
  { id: 20, rel_path: 'misc/whatsapp_export.zip', size_bytes: 55102312, record_type: 'OTHER', file_kind: 'UNSUPPORTED', status: 'UNSUPPORTED', status_reason: 'ZIP archives are not supported. Extract it into the case folder first.' },
].map(f => ({ ...f, sha256: sha(f.id) }));

export function summaries(ids: number[]) {
  const stats: Record<number, [number, number, number, string[]]> = {
    11: [100000, 99963, 37, ['3 rows had a 2-digit year; read as 20xx']], 12: [18240, 18231, 9, []], 13: [1, 1, 0, ['Address on CAF differs from tower region (informational)']],
    14: [240118, 240118, 0, []], 15: [212, 212, 0, ['Transaction times missing on 14 rows; date only']], 16: [431, 431, 0, []], 17: [188, 186, 2, []], 18: [164, 164, 0, []],
  };
  return ids.filter(i => stats[i]).map(i => {
    const f = FILES_A.find(x => x.id === i)!; const [r, ok, rej, w] = stats[i];
    return { file_id: i, rel_path: f.rel_path, record_type: f.record_type, layout: f.layout, rows_read: r, rows_ok: ok, rows_rejected: rej, warnings: w,
      rejected_sample: Array.from({ length: Math.min(rej, 3) }, (_, k) => ({ row_no: 1204 + k * 311, reason: 'Unparseable date' })) };
  });
}
export function rejected(fileId: number) {
  const reasons = ['Unparseable date "31-02-2026 25:10"', 'Missing B-party number', 'Duration is not a number', 'Unparseable date "00-00-0000"', 'Missing call type'];
  const n = fileId === 11 ? 37 : fileId === 12 ? 9 : 2;
  return Array.from({ length: n }, (_, i) => ({ row_no: 1204 + i * 217, sheet: fileId === 12 ? 'CDR' : null, reason: reasons[i % reasons.length], raw: `${S},${9000000000 + i * 7919},MO,${31 - (i % 3)}-02-2026 25:1${i % 10},abc,${IMEI_X}` }));
}

// ---- money trail ----
export const ACC = { V: '30112233445', A1: '6612998877', B1: '412300556677', B2: '1209101044821', C1: '3921008877665' };
export const NODES = [
  { id: ACC.V, account: ACC.V, holder: 'R. Meenakshi (victim)', bank: 'State Bank of India', layer: 0 },
  { id: ACC.A1, account: ACC.A1, holder: 'K. Senthil Kumar', bank: 'Indian Bank', layer: 1 },
  { id: ACC.B1, account: ACC.B1, holder: 'M. Arun Prasad', bank: 'Indian Overseas Bank', layer: 2 },
  { id: ACC.B2, account: ACC.B2, holder: 'S. Vignesh', bank: 'Canara Bank', layer: 2 },
  { id: ACC.C1, account: ACC.C1, holder: 'P. Ravi (cash-out)', bank: 'Union Bank of India', layer: 3 },
];
const mk = (a: string, b: string, amt: number, ts: string, delay: number | null, mode: string, rowId: number, file: string, rowNo: number) =>
  ({ source: a, target: b, amount: amt, ts, delay_min: delay, mode, citation: { table: 'bank_txn', row_id: rowId, file, sheet: null, row_no: rowNo, page_no: null } });
export const EDGES = [
  mk(ACC.V, ACC.A1, 800000, '2026-03-14T10:12:00', null, 'UPI', 5001, 'bank/sbi_victim_meenakshi.pdf', 41),
  mk(ACC.V, ACC.A1, 700000, '2026-03-14T10:40:00', null, 'IMPS', 5002, 'bank/sbi_victim_meenakshi.pdf', 42),
  mk(ACC.V, ACC.A1, 600000, '2026-03-14T11:25:00', null, 'UPI', 5003, 'bank/sbi_victim_meenakshi.pdf', 43),
  mk(ACC.V, ACC.A1, 600000, '2026-03-14T13:02:00', null, 'IMPS', 5004, 'bank/sbi_victim_meenakshi.pdf', 44),
  mk(ACC.V, ACC.A1, 550000, '2026-03-14T15:48:00', null, 'UPI', 5005, 'bank/sbi_victim_meenakshi.pdf', 45),
  mk(ACC.V, ACC.A1, 550000, '2026-03-14T16:30:00', null, 'IMPS', 5006, 'bank/sbi_victim_meenakshi.pdf', 46),
  mk(ACC.A1, ACC.B1, 1250000, '2026-03-14T10:26:00', 14, 'IMPS', 5101, 'bank/indianbank_A1_senthil.xlsx', 88),
  mk(ACC.A1, ACC.B2, 650000, '2026-03-14T10:58:00', 18, 'IMPS', 5102, 'bank/indianbank_A1_senthil.xlsx', 89),
  mk(ACC.A1, ACC.B1, 600000, '2026-03-14T11:41:00', 16, 'UPI', 5103, 'bank/indianbank_A1_senthil.xlsx', 90),
  mk(ACC.A1, ACC.B2, 600000, '2026-03-14T13:12:00', 10, 'IMPS', 5104, 'bank/indianbank_A1_senthil.xlsx', 91),
  mk(ACC.A1, ACC.B1, 550000, '2026-03-14T16:03:00', 15, 'IMPS', 5105, 'bank/indianbank_A1_senthil.xlsx', 92),
  mk(ACC.A1, ACC.B2, 550000, '2026-03-14T16:41:00', 11, 'UPI', 5106, 'bank/indianbank_A1_senthil.xlsx', 93),
  mk(ACC.B1, ACC.C1, 490000, '2026-03-14T11:02:00', 36, 'IMPS', 5201, 'bank/iob_B1_arun.csv', 57),
  mk(ACC.B1, ACC.C1, 490000, '2026-03-14T12:10:00', 29, 'IMPS', 5202, 'bank/iob_B1_arun.csv', 58),
  mk(ACC.B2, ACC.C1, 490000, '2026-03-14T13:30:00', 32, 'UPI', 5301, 'bank/canara_B2_vignesh.csv', 31),
  mk(ACC.B2, ACC.C1, 490000, '2026-03-14T17:05:00', 24, 'UPI', 5302, 'bank/canara_B2_vignesh.csv', 32),
];

// ---- rows ----
export const ROWS = new Map<string, Row>();
const ROW_FILE: Record<string, number> = { 'bank/sbi_victim_meenakshi.pdf': 15, 'bank/indianbank_A1_senthil.xlsx': 16, 'bank/iob_B1_arun.csv': 17, 'bank/canara_B2_vignesh.csv': 18 };
for (const e of EDGES) {
  const c = e.citation; const s = NODES.find(n => n.id === e.source)!, t = NODES.find(n => n.id === e.target)!;
  ROWS.set(`bank_txn:${c.row_id}`, { id: c.row_id, bank: s.bank, account_no: s.account, holder_name: s.holder, txn_ts: e.ts, debit: e.amount, credit: 0, narration: `${e.mode}/${t.holder}/${t.account}/UTR${4120000000 + c.row_id}`, counterparty: t.account, utr_or_ref: 'UTR' + (4120000000 + c.row_id), mode: e.mode, _file_id: ROW_FILE[c.file] });
}
const nightCalls = [[601, '2026-03-14T02:14:00', 212], [602, '2026-03-14T02:51:00', 96], [603, '2026-03-14T03:22:00', 301], [604, '2026-03-15T02:05:00', 58], [605, '2026-03-15T03:40:00', 187], [606, '2026-03-15T03:58:00', 44], [607, '2026-03-16T01:47:00', 133]] as const;
for (const [id, ts, d] of nightCalls) ROWS.set(`cdr:${id}`, { id, target_no: S, other_no: A1PH, call_type: 'MO', start_ts: ts, duration_s: d, imei: IMEI_X, imsi: '404940123456789', cell_id: '404-94-1203-44721', tower_addr: 'Ukkadam, Coimbatore', lat: 10.9925, lon: 76.9614, operator: 'Airtel', _file_id: 11 });
ROWS.set('caf:701', { id: 701, msisdn: S, name: 'Kumaravel Natarajan', father_or_spouse: 'S. Natarajan', dob: '1991-06-02', address: '14, Periyar Street, Thudiyalur, Coimbatore 641034', id_type: 'Aadhaar', id_number: 'XXXX-XXXX-4821', iccid: '8991400012345678901', imei_at_activation: IMEI_X, activation_date: '2025-11-03', operator: 'Airtel', circle: 'Tamil Nadu', _file_id: 13 });
ROWS.set('ipdr:801', { id: 801, msisdn: S, src_ip: '10.44.2.19', public_ip: '103.77.42.18', public_port: 41822, dst_ip: '172.217.31.206', dst_port: 443, start_ts: '2026-03-14T02:09:11', end_ts: '2026-03-14T02:31:50', bytes_up: 842211, bytes_down: 11200877, imei: IMEI_X, _file_id: 14 });
export const FILE_OF_ROW: Record<string, string> = {
  'cdr': 'telecom/airtel_cdr_9843012345.csv', 'caf': 'telecom/caf_9843012345_airtel.pdf', 'ipdr': 'telecom/ipdr_9843012345.csv',
};
export function cite(table: string, id: number): Record<string, unknown> {
  const row = ROWS.get(`${table}:${id}`);
  const fileId = (row?._file_id as number) || 11; const f = FILES_A.find(x => x.id === fileId)!;
  return { table, row_id: id, file: f.rel_path, sheet: null, row_no: 100 + (id % 900), page_no: f.file_kind.startsWith('PDF') ? 1 : null };
}

// ---- links ----
const simNums = Array.from({ length: 23 }, (_, i) => '98' + String(40100000 + i * 9137).slice(0, 8));
export const LINKS = {
  nodes: [
    { id: 'case:A', kind: 'case', label: CASE_A.crime_no }, { id: 'case:B', kind: 'case', label: CASE_B.crime_no },
    { id: 'phone:' + S, kind: 'phone', label: S }, { id: 'phone:' + S2, kind: 'phone', label: S2 }, { id: 'phone:' + A1PH, kind: 'phone', label: A1PH },
    { id: 'imei:' + IMEI_X, kind: 'imei', label: IMEI_X },
    ...[ACC.A1, ACC.B1, ACC.B2, ACC.C1].map(a => ({ id: 'acct:' + a, kind: 'account', label: a })),
    { id: 'ip:103.77.42.18', kind: 'ip', label: '103.77.42.18' },
    ...simNums.slice(0, 8).map(n => ({ id: 'phone:' + n, kind: 'phone', label: n })),
  ],
  edges: [
    { source: 'case:A', target: 'phone:' + S, label: 'suspect', citations: [cite('caf', 701)] },
    { source: 'case:A', target: 'phone:' + S2 },
    { source: 'phone:' + S, target: 'phone:' + S2, label: 'call forwarding ×2', citations: [cite('cdr', 601)] },
    { source: 'phone:' + S, target: 'phone:' + A1PH, label: '7 night calls', citations: [cite('cdr', 601), cite('cdr', 602), cite('cdr', 603)] },
    { source: 'phone:' + S, target: 'imei:' + IMEI_X, label: 'used', citations: [cite('cdr', 601)] },
    { source: 'imei:' + IMEI_X, target: 'case:B', label: 'also in', citations: [cite('cdr', 604)] },
    { source: 'case:A', target: 'acct:' + ACC.A1 }, { source: 'acct:' + ACC.A1, target: 'acct:' + ACC.B1, label: '₹24,00,000', citations: [cite('bank_txn', 5101)] },
    { source: 'acct:' + ACC.A1, target: 'acct:' + ACC.B2, label: '₹18,00,000', citations: [cite('bank_txn', 5102)] },
    { source: 'acct:' + ACC.B1, target: 'acct:' + ACC.C1, label: '₹9,80,000', citations: [cite('bank_txn', 5201)] },
    { source: 'acct:' + ACC.B2, target: 'acct:' + ACC.C1, label: '₹9,80,000', citations: [cite('bank_txn', 5301)] },
    { source: 'acct:' + ACC.B1, target: 'case:B', label: 'also in', citations: [cite('bank_txn', 5201)] },
    { source: 'phone:' + S, target: 'ip:103.77.42.18', label: 'IPDR', citations: [cite('ipdr', 801)] },
    { source: 'ip:103.77.42.18', target: 'case:B', label: 'also in', citations: [cite('ipdr', 801)] },
    ...simNums.slice(0, 8).map(n => ({ source: 'phone:' + n, target: 'imei:' + IMEI_X, label: 'SIM', citations: [cite('cdr', 601)] })),
  ],
  matches: [
    { kind: 'IMEI', value: IMEI_X, other_case: { id: 2, crime_no: CASE_B.crime_no }, citations: [cite('cdr', 604)], note: '23 SIMs used in this handset (SIM-box pattern)' },
    { kind: 'ACCOUNT', value: ACC.B1, other_case: { id: 2, crime_no: CASE_B.crime_no }, citations: [cite('bank_txn', 5201)] },
    { kind: 'IP', value: '103.77.42.18', other_case: { id: 2, crime_no: CASE_B.crime_no }, citations: [cite('ipdr', 801)] },
  ],
};

export const TOWERS: [string, string, string, number, number, number][] = [
  ['2026-03-14T00:42:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 601],
  ['2026-03-14T02:14:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 601],
  ['2026-03-14T08:30:00', '404-94-1180-31002', 'Gandhipuram, Coimbatore', 11.0183, 76.9725, 602],
  ['2026-03-14T10:05:00', '404-94-1180-31088', 'RS Puram, Coimbatore', 11.0074, 76.9498, 602],
  ['2026-03-14T13:15:00', '404-94-1155-20771', 'Peelamedu, Coimbatore', 11.0270, 77.0230, 603],
  ['2026-03-14T18:40:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 603],
  ['2026-03-15T02:05:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 604],
  ['2026-03-15T09:20:00', '404-94-1190-50412', 'Singanallur, Coimbatore', 10.9988, 77.0306, 605],
  ['2026-03-15T12:10:00', '404-94-1177-12005', 'Saibaba Colony, Coimbatore', 11.0296, 76.9441, 605],
  ['2026-03-15T15:55:00', '404-94-1177-12090', 'Thudiyalur, Coimbatore', 11.0791, 76.9348, 606],
  ['2026-03-15T22:30:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 607],
  ['2026-03-16T01:47:00', '404-94-1203-44721', 'Ukkadam, Coimbatore', 10.9925, 76.9614, 607],
];

export const SUGGESTIONS = [
  { text: 'Request the CDR of 9751123456 (A1 holder’s number) for 12–16 March 2026.', finding: 'S called this number 7 times between 01:00 and 04:00, several minutes before transfers to A1.', citations: [cite('cdr', 601), cite('cdr', 603)] },
  { text: 'Verify the CAF address of 9843012345 with a field visit.', finding: 'CAF address (Thudiyalur) is ~14 km from the tower where all night activity was recorded (Ukkadam).', citations: [cite('caf', 701), cite('cdr', 602)] },
  { text: 'Issue a bank freeze / KYC request for Union Bank account 3921008877665 (C1).', finding: 'Layer-2 accounts forwarded ₹39,20,000 in round amounts of ₹4,90,000 within 24–36 minutes of credit.', citations: [cite('bank_txn', 5201), cite('bank_txn', 5301)] },
  { text: 'Send a handset (IMEI) enquiry to Airtel and Jio for IMEI 356938035643809.', finding: 'This IMEI was used with 23 different SIMs — a possible SIM-box. The same IMEI appears in Case CCW/TPR/2026/0112.', citations: [cite('cdr', 604)] },
];

export const TEMPLATES = [
  { id: 1, name: 'Telecom data request (BNSS S.94)', doc_kind: 'LETTER', lang: 'en', fields: [{ name: 'operator', label: 'Operator' }, { name: 'target_number', label: 'Target number' }, { name: 'from_date', label: 'From date' }, { name: 'to_date', label: 'To date' }] },
  { id: 2, name: 'தொலைத்தொடர்பு தரவு கோரிக்கை (BNSS பிரிவு 94)', doc_kind: 'LETTER', lang: 'ta', fields: [{ name: 'operator', label: 'நிறுவனம்' }, { name: 'target_number', label: 'இலக்கு எண்' }, { name: 'from_date', label: 'தொடக்க தேதி' }, { name: 'to_date', label: 'முடிவு தேதி' }] },
  { id: 3, name: 'Bank account freeze / KYC request', doc_kind: 'LETTER', lang: 'en', fields: [{ name: 'bank', label: 'Bank' }, { name: 'account_no', label: 'Account number' }] },
  { id: 4, name: 'Case report', doc_kind: 'REPORT', lang: 'en', fields: [] },
  { id: 5, name: 'BSA S.63 certificate (Part A)', doc_kind: 'REPORT', lang: 'en', fields: [{ name: 'device_description', label: 'Device description' }] },
  { id: 6, name: 'Email draft to nodal officer', doc_kind: 'EMAIL', lang: 'en', fields: [{ name: 'nodal_officer', label: 'Nodal officer' }] },
];

export const CHAT_HISTORY = [
  { id: 1, role: 'user', content: 'Who is the account holder of 9843012345?', created_at: '2026-12-09T16:30:00' },
  { id: 2, role: 'assistant', lang: 'en', content: 'According to the CAF, 9843012345 (Airtel, Tamil Nadu circle) was registered to Kumaravel Natarajan, s/o S. Natarajan, at 14 Periyar Street, Thudiyalur, Coimbatore, activated on 03-11-2025 [1]. This is an indicator for you to verify against the original CAF.',
    citations: [cite('caf', 701)], verification: { checked: 5, passed: 5, failed: [] }, model_name: 'Qwen2.5-7B-Instruct (Q4_K_M)', model_version: '2.5.0', created_at: '2026-12-09T16:30:08' },
];
export function answer(q: string) {
  const model = { name: 'Qwen2.5-7B-Instruct (Q4_K_M)', version: '2.5.0' };
  const ta = /[஀-௿]/.test(q);
  if (/2 am|4 am|night|இரவு|தொடர்பு/i.test(q) && !/money|பணம்/i.test(q)) {
    return { id: Date.now(), role: 'assistant', lang: ta ? 'ta' : 'en', model,
      content: ta
        ? 'சந்தேக நபர் எண் 9843012345 அதிகாலை 02:00 முதல் 04:00 வரையிலான நேரத்தில் 9751123456 என்ற எண்ணை 12-03-2026 முதல் 16-03-2026 வரை 7 முறை அழைத்துள்ளார் [1][2][3]. மிக நீண்ட அழைப்பு 14-03-2026 அன்று 03:22 மணிக்கு 301 வினாடிகள் நீடித்தது [3]. இந்த எண் A1 கணக்கு வைத்திருப்பவருடையது. இது சரிபார்க்க வேண்டிய ஒரு குறிகாட்டி மட்டுமே.'
        : 'The suspect number 9843012345 called 9751123456 7 times between 02:00 and 04:00 across 14–16 March 2026 [1][2][3]. The longest call was on 14-03-2026 at 03:22, lasting 301 seconds [3]. This number belongs to the holder of account A1. This is an indicator for you to verify.',
      citations: [cite('cdr', 601), cite('cdr', 602), cite('cdr', 603)], verification: { checked: 6, passed: 6, failed: [] },
      tool_calls: [{ tool: 'calls_in_window', params: { number: '9843012345', from: '02:00', to: '04:00' } }, { tool: 'top_contacts', params: { number: '9843012345', n: 5 } }, { tool: 'caf_lookup', params: { number: '9751123456' } }] };
  }
  if (/money|பணம்|trail|funds/i.test(q)) {
    return { id: Date.now(), role: 'assistant', lang: ta ? 'ta' : 'en', model,
      content: ta
        ? 'பாதிக்கப்பட்டவரின் SBI கணக்கிலிருந்து 14-03-2026 அன்று 6 பரிமாற்றங்களில் ₹38,00,000 A1 (இந்தியன் வங்கி, K. செந்தில் குமார்) கணக்குக்குச் சென்றது [1][2]. ஒவ்வொரு தொகையும் 10 முதல் 18 நிமிடங்களுக்குள் B1 (IOB) மற்றும் B2 (கனரா) கணக்குகளுக்கு மாற்றப்பட்டது [3]. பின்னர் C1 கணக்கிலிருந்து ₹4,90,000 வீதம் பணமாக எடுக்கப்பட்டது [4].'
        : 'The victim’s SBI account sent ₹38,00,000 to A1 (Indian Bank, K. Senthil Kumar) in 6 transfers on 14-03-2026 [1][2]. Each credit was moved on to B1 (IOB) and B2 (Canara) within 10–18 minutes [3], and then to C1 in round amounts of ₹4,90,000 [4].',
      citations: [cite('bank_txn', 5001), cite('bank_txn', 5006), cite('bank_txn', 5101), cite('bank_txn', 5201)], verification: { checked: 8, passed: 8, failed: [] },
      tool_calls: [{ tool: 'account_summary', params: { account: 'SBI-VICTIM' } }, { tool: 'rapid_credit_debit', params: { window_min: 20 } }, { tool: 'round_amounts', params: {} }, { tool: 'money_trail', params: { account: 'A1' } }] };
  }
  if (/next|அடுத்த/i.test(q)) {
    return { id: Date.now(), role: 'assistant', lang: ta ? 'ta' : 'en', model,
      content: ta ? 'முதலில் 9751123456 எண்ணின் CDR-ஐக் கோருங்கள் [1]. பின்னர் 9843012345 CAF முகவரியை நேரில் சரிபார்க்கவும் [2].' : 'First, request the CDR of 9751123456 [1]. Then verify the CAF address of 9843012345 on the ground [2]. See the Next steps tab for all suggestions.',
      citations: [cite('cdr', 601), cite('caf', 701)], verification: { checked: 4, passed: 4, failed: [] },
      tool_calls: [{ tool: 'cross_case_matches', params: {} }, { tool: 'caf_lookup', params: { number: '9843012345' } }, { tool: 'tower_path', params: { number: '9843012345' } }] };
  }
  if (/notice|letter|airtel/i.test(q)) {
    return { id: Date.now(), role: 'assistant', lang: 'en', model, content: 'I can prepare a BNSS S.94 notice to Airtel for 9843012345. Open the Documents tab, choose “Telecom data request”, and fill the dates. Nothing is sent automatically.', citations: [], verification: { checked: 1, passed: 1, failed: [] }, tool_calls: [] };
  }
  return { id: Date.now(), role: 'assistant', lang: ta ? 'ta' : 'en', model, content: ta ? 'இந்தக் கேள்விக்கான தரவு வழக்கு கோப்புகளில் இல்லை. எனவே ஊகிக்க மாட்டேன்.' : 'This information is not present in the case data, so I will not guess.', citations: [], verification: { checked: 0, passed: 0, failed: [] }, tool_calls: [{ tool: 'txn_search', params: { query: q.slice(0, 40) } }] };
}
