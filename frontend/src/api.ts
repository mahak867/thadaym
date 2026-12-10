import type { Citation } from './types';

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

export const api = {
  get: <T>(p: string) => raw('GET', p).then(r => parse<T>(r)),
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
