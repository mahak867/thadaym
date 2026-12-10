// Investigation Room event bus. Tiny, typed, and strictly fire-and-forget: emitting an event
// must never block, delay or break the real UI, so listeners are invoked from a macrotask and
// every listener call is isolated in try/catch. The room only ever replays events the app
// really emitted (chat tool calls, scans, parses, documents, audit verification).
import type { ChatMessage } from '../types';

export interface ParsedFile { name: string; record_type: string; rows_ok: number; rows_rejected: number }

export type RoomEvent =
  | { type: 'scan'; files: number }
  | { type: 'parse'; files: ParsedFile[] }
  | { type: 'question'; text: string; lang: string }
  | { type: 'tool'; tool: string; params?: Record<string, unknown> }
  | { type: 'verify'; checked: number; passed: number; failed: unknown[] }
  | { type: 'answer'; lang: string }
  | { type: 'refusal' }
  | { type: 'legal' }
  | { type: 'document'; title: string; kind: string }
  | { type: 'audit_verify'; ok: boolean; checked: number }
  | { type: 'error'; message: string };

export interface StampedEvent { id: number; ts: number; ev: RoomEvent }
type Listener = (e: StampedEvent) => void;

const listeners = new Set<Listener>();
const hist: StampedEvent[] = [];
let seq = 0;
const HIST_MAX = 60;

export const roomBus = {
  emit(ev: RoomEvent): void {
    try {
      const s: StampedEvent = { id: ++seq, ts: Date.now(), ev };
      hist.push(s); if (hist.length > HIST_MAX) hist.shift();
      setTimeout(() => {
        for (const l of [...listeners]) { try { l(s); } catch (e) { console.warn('room listener failed', e); } }
      }, 0);
    } catch (e) { console.warn('room emit failed', e); }
  },
  subscribe(fn: Listener): () => void { listeners.add(fn); return () => { listeners.delete(fn); }; },
  history(): StampedEvent[] { return hist.slice(); },
  /** Events that happened within the last `ms` milliseconds (used to catch a freshly mounted room up). */
  recent(ms: number): StampedEvent[] { const cut = Date.now() - ms; return hist.filter(h => h.ts >= cut); },
};
export const emitRoom = (ev: RoomEvent) => roomBus.emit(ev);

// ---------- tool -> agent mapping ----------
export type AgentId =
  | 'lead' | 'intake' | 'parser' | 'call' | 'money' | 'link' | 'checker' | 'legal' | 'clerk' | 'auditor';

const CALL_TOOLS = ['number_profile', 'top_contacts', 'calls_in_window', 'busiest_days', 'first_last_calls', 'unique_vs_repeat',
  'call_forwarding', 'night_activity', 'activity_spikes', 'imei_history', 'sims_on_imei', 'tower_path'];
const MONEY_TOOLS = ['account_summary', 'txn_search', 'rapid_credit_debit', 'round_amounts', 'calls_near_transactions', 'money_trail'];
const LINK_TOOLS = ['caf_lookup', 'ip_sessions', 'ip_cross_match', 'cross_case_matches', 'links'];

export function toolAgent(tool: string): AgentId {
  if (MONEY_TOOLS.includes(tool)) return 'money';
  if (LINK_TOOLS.includes(tool)) return 'link';
  if (CALL_TOOLS.includes(tool)) return 'call';
  return 'call'; // unknown tools default to the call analyst
}

// [English, Tamil]
const TOOL_LABEL: Record<string, [string, string]> = {
  number_profile: ['Number profile…', 'எண் விவரம்…'],
  top_contacts: ['Top contacts…', 'முக்கிய தொடர்புகள்…'],
  calls_in_window: ['Calls in window…', 'நேர வரம்பு அழைப்புகள்…'],
  busiest_days: ['Busiest days…', 'அதிக அழைப்பு நாட்கள்…'],
  first_last_calls: ['First & last calls…', 'முதல்/கடைசி அழைப்பு…'],
  unique_vs_repeat: ['Unique vs repeat…', 'புதிய / மீண்டும்…'],
  call_forwarding: ['Call forwarding…', 'அழைப்புத் திருப்பம்…'],
  night_activity: ['Night activity…', 'இரவு நடவடிக்கை…'],
  activity_spikes: ['Activity spikes…', 'திடீர் உயர்வுகள்…'],
  imei_history: ['IMEI history…', 'IMEI வரலாறு…'],
  sims_on_imei: ['SIMs on IMEI…', 'IMEI-இல் சிம்கள்…'],
  tower_path: ['Tower path…', 'கோபுரப் பாதை…'],
  account_summary: ['Account summary…', 'கணக்கு சுருக்கம்…'],
  txn_search: ['Searching transactions…', 'பரிமாற்றத் தேடல்…'],
  rapid_credit_debit: ['Rapid credit/debit…', 'விரைவு வரவு/செலவு…'],
  round_amounts: ['Round amounts…', 'வட்டத் தொகைகள்…'],
  calls_near_transactions: ['Calls near payments…', 'பணப்பரிமாற்றம் அருகே அழைப்புகள்…'],
  money_trail: ['Tracing money trail…', 'பணப் பாதை தடம்…'],
  caf_lookup: ['CAF lookup…', 'CAF தேடல்…'],
  ip_sessions: ['IP sessions…', 'IP அமர்வுகள்…'],
  ip_cross_match: ['IP cross-match…', 'IP ஒப்பீடு…'],
  cross_case_matches: ['Cross-case matches…', 'வழக்குகளிடை பொருத்தம்…'],
  links: ['Linking entities…', 'தொடர்புகளை இணைக்கிறது…'],
};
export function toolLabel(tool: string, lang: 'ta' | 'en'): string {
  const l = TOOL_LABEL[tool];
  if (l) return l[lang === 'ta' ? 1 : 0];
  const h = tool.replace(/_/g, ' ');
  return h.charAt(0).toUpperCase() + h.slice(1) + '…';
}

const trunc = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s);

/** Human-readable one-line description of an event for the activity feed. */
export function describeEvent(ev: RoomEvent, lang: 'ta' | 'en'): string {
  const ta = lang === 'ta';
  switch (ev.type) {
    case 'scan': return ta ? `கோப்புறை ஸ்கேன்: ${ev.files} கோப்புகள் (SHA-256 ✓)` : `Folder scanned: ${ev.files} files (SHA-256 ✓)`;
    case 'parse': {
      const ok = ev.files.reduce((s, f) => s + f.rows_ok, 0); const rej = ev.files.reduce((s, f) => s + f.rows_rejected, 0);
      return ta ? `${ev.files.length} கோப்புகள் பகுக்கப்பட்டன · ${ok} வரிகள் ✓ · ${rej} நிராகரிப்பு` : `${ev.files.length} files parsed · ${ok} rows ✓ · ${rej} rejected`;
    }
    case 'question': return (ta ? 'கேள்வி: ' : 'Question: ') + trunc(ev.text, 60);
    case 'tool': return (ta ? 'கருவி: ' : 'Tool: ') + toolLabel(ev.tool, lang).replace(/…$/, '');
    case 'verify': return ta ? `சரிபார்க்கப்பட்டது ${ev.passed}/${ev.checked}${ev.failed.length ? ' · ' + ev.failed.length + ' தோல்வி' : ''}` : `Verified ${ev.passed}/${ev.checked}${ev.failed.length ? ' · ' + ev.failed.length + ' failed' : ''}`;
    case 'answer': return ta ? 'பதில் தயார்' : 'Answer ready';
    case 'refusal': return ta ? 'பதிவுகளில் இல்லை — பதில் மறுக்கப்பட்டது' : 'Not in the records — answer declined';
    case 'legal': return ta ? 'சட்டப் பிரிவுகள் சரிபார்ப்பு' : 'Legal sections checked';
    case 'document': return (ta ? 'ஆவணம் தயார்: ' : 'Document ready: ') + trunc(ev.title, 50);
    case 'audit_verify': return ev.ok ? (ta ? `தணிக்கைச் சங்கிலி சரி (${ev.checked})` : `Audit chain intact (${ev.checked})`) : (ta ? 'தணிக்கைச் சங்கிலி உடைந்துள்ளது' : 'Audit chain BROKEN');
    case 'error': return (ta ? 'பிழை: ' : 'Error: ') + trunc(ev.message, 60);
  }
}

// ---------- emit helpers used by the screens ----------
const TA_RE = /[஀-௿]/; const LATIN_RE = /[A-Za-z]/;
export function detectLang(s: string): string {
  const ta = TA_RE.test(s); const la = LATIN_RE.test(s);
  return ta && la ? 'mixed' : ta ? 'ta' : 'en';
}
const LEGAL_RE = /\bBNSS\b|\bBSA\b|\bBNS\b|\bIT Act\b|\bS\.\s?\d+|\bSection\s+\d+|பிரிவு/;

/** Called by ChatTab with the real API response: tool calls, verification, then answer or refusal. Never throws. */
export function emitChatResponse(r: ChatMessage & { tool_calls?: { tool: string; params?: Record<string, unknown> }[] }): void {
  try {
    for (const c of r.tool_calls || []) if (c && c.tool) emitRoom({ type: 'tool', tool: String(c.tool), params: c.params });
    const v = r.verification;
    if (v && v.checked > 0) emitRoom({ type: 'verify', checked: v.checked, passed: v.passed, failed: v.failed || [] });
    if (LEGAL_RE.test(r.content || '')) emitRoom({ type: 'legal' });
    // No citations = nothing in the records backs the answer -> refusal. (A guidance reply that still passed
    // fact-verification, e.g. "open the Documents tab", is an answer, not a refusal.)
    const noCites = (r.citations || []).length === 0;
    if (noCites && !(v && v.checked > 0)) emitRoom({ type: 'refusal' });
    else emitRoom({ type: 'answer', lang: r.lang || detectLang(r.content || '') });
  } catch (e) { console.warn('emitChatResponse failed', e); }
}

// Dev-only hook so the animation can be exercised from the browser console / Playwright. Not part of production builds.
if (import.meta.env.DEV) (window as unknown as { __roomBus?: typeof roomBus }).__roomBus = roomBus;
