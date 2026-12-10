import type { Citation, LinksResponse, MoneyTrail, RowResponse, TowerPoint } from './types';

export class ApiError extends Error {
  status: number; body: unknown;
  constructor(status: number, message: string, body?: unknown) { super(message); this.status = status; this.body = body; }
}

let token: string | null = sessionStorage.getItem('thadayam.token');
type Hooks = { onLocked?: () => void; onUnauthorized?: () => void; onUnavailable?: (m: string) => void };
const hooks: Hooks = {};
export function setHooks(h: Hooks) { Object.assign(hooks, h); }
export function setToken(t: string | null) {
  token = t;
  if (t) sessionStorage.setItem('thadayam.token', t); else sessionStorage.removeItem('thadayam.token');
}
export function getToken() { return token; }

const BASE = '/api';

async function raw(method: string, path: string, body?: unknown, isForm = false): Promise<Response> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = 'Bearer ' + token;
  let payload: BodyInit | undefined;
  if (body !== undefined) {
    if (isForm) payload = body as FormData;
    else { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  }
  let res: Response;
  try { res = await fetch(BASE + path, { method, headers, body: payload }); }
  catch { throw new ApiError(0, 'NETWORK'); }
  if (res.status === 423) hooks.onLocked?.();
  if (res.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/unlock')) hooks.onUnauthorized?.();
  return res;
}

async function parse<T>(res: Response): Promise<T> {
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('json') ? await res.json().catch(() => null) : await res.text().catch(() => '');
  if (!res.ok) {
    const d = data as { detail?: unknown } | null;
    const msg = typeof d?.detail === 'string' ? d.detail : typeof data === 'string' && data ? data.slice(0, 200) : 'HTTP ' + res.status;
    if (res.status === 503) hooks.onUnavailable?.(msg);
    throw new ApiError(res.status, msg, data);
  }
  return data as T;
}

// ---- Adapters: the real backend's wire format -> the shapes the screens consume (see types.ts) ----
type Obj = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const isoTs = (s?: string | null) => (typeof s === 'string' ? s.replace(' ', 'T') : s ?? undefined);

function adaptLinks(d: Obj): LinksResponse {
  return {
    nodes: (d.nodes || []).map((n: Obj) => ({ ...n, kind: String(n.kind || '').toLowerCase() })),
    edges: (d.edges || []).map((e: Obj) => ({ ...e, citations: e.citations || (e.cite ? [e.cite] : e._cite ? [e._cite] : []) })),
    matches: (d.matches || []).map((m: Obj) => ({ ...m, citations: m.citations || m._cites || (m._cite ? [m._cite] : []) })),
  };
}
function adaptMoney(d: Obj): MoneyTrail {
  return {
    summary: d.summary, roots: d.roots,
    nodes: (d.nodes || []).map((n: Obj) => ({
      ...n, account: n.cash_out ? undefined : n.account || n.id,
      holder: n.holder || (n.cash_out ? 'CASH-OUT' : undefined), bank: n.bank || (n.cash_out ? String(n.id).replace('CASH-OUT:', '') : undefined),
    })),
    edges: (d.edges || []).map((e: Obj) => ({
      ...e, source: e.source ?? e.from, target: e.target ?? e.to, amount: Number(e.amount), ts: isoTs(e.ts),
      delay_min: e.delay_min ?? e.minutes_since_credit ?? null, citation: e.citation || e._cite,
    })),
  };
}
function adaptTowers(d: Obj[]): TowerPoint[] {
  return d.map(p => ({ ...p, ts: isoTs(p.ts || p.from_ts) as string, citation: p.citation || p._cite }) as TowerPoint);
}
function adaptRow(d: Obj): RowResponse {
  const c = d.citation || {};
  return { ...d, file: d.file || (c.file_sha256 ? { rel_path: c.file, sha256: c.file_sha256 } : null) } as RowResponse;
}
function adapt(path: string, data: unknown): unknown {
  if (!data || typeof data !== 'object') return data;
  const p = path.split('?')[0];
  if (/^\/cases\/\d+\/links$/.test(p)) return adaptLinks(data as Obj);
  if (/^\/cases\/\d+\/money-trail$/.test(p)) return adaptMoney(data as Obj);
  if (/^\/cases\/\d+\/towers$/.test(p) && Array.isArray(data)) return adaptTowers(data as Obj[]);
  if (/^\/cases\/\d+\/rows\//.test(p)) return adaptRow(data as Obj);
  return data;
}

export const api = {
  get: <T>(p: string) => raw('GET', p).then(r => parse<T>(r)).then(d => adapt(p, d) as T),
  post: <T>(p: string, b?: unknown) => raw('POST', p, b ?? {}).then(r => parse<T>(r)),
  patch: <T>(p: string, b: unknown) => raw('PATCH', p, b).then(r => parse<T>(r)),
  form: <T>(p: string, f: FormData) => raw('POST', p, f, true).then(r => parse<T>(r)),
  async blob(method: 'GET' | 'POST', p: string): Promise<{ blob: Blob; filename: string }> {
    const res = await raw(method, p, method === 'POST' ? {} : undefined);
    if (!res.ok) { await parse(res); }
    const cd = res.headers.get('content-disposition') || '';
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    return { blob: await res.blob(), filename: m ? decodeURIComponent(m[1]) : '' };
  },
};

export function rowUrl(caseId: number, c: Citation) { return `/cases/${caseId}/rows/${c.table}/${c.row_id}`; }
