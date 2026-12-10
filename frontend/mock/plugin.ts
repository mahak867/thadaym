// Dev-only mock of the Thadayam HTTP API (see CONTRACTS.md). Enabled with VITE_MOCK=1.
import type { Plugin } from 'vite';
import type { IncomingMessage, ServerResponse } from 'node:http';
import * as D from './data';

type Dict = Record<string, unknown>;

export function mockApiPlugin(): Plugin {
  const files = JSON.parse(JSON.stringify(D.FILES_A)) as Dict[];
  const docs: Dict[] = [];
  const templates = [...D.TEMPLATES] as Dict[];
  const chat = [...D.CHAT_HISTORY] as Dict[];
  const cases: Dict[] = [D.CASE_A, D.CASE_B];
  const users: Dict[] = [
    { id: 1, username: 'io.senthil', role: 'IO', full_name: 'Insp. R. Senthilnathan' },
    { id: 2, username: 'admin', role: 'ADMIN', full_name: 'System Administrator' },
  ];
  const state = { locked: false, eval: true };
  const actions = ['LOGIN', 'CASE_OPEN', 'SCAN', 'PARSE', 'QUERY', 'QUERY', 'DOC_GENERATE', 'EXPORT', 'LOGOUT'];
  const audit = Array.from({ length: 47 }, (_, i) => ({ id: 47 - i, ts: new Date(Date.UTC(2026, 11, 9, 10, 0) - i * 11 * 60000).toISOString(), username: i % 9 === 8 ? 'admin' : 'io.senthil', computer_name: 'TNP-CBE-LT-014', action: actions[(47 - i) % actions.length], case_id: 1,
    detail: { file: 'telecom/airtel_cdr_9843012345.csv', sha256: '9f2c…a41e' } }));

  const send = (res: ServerResponse, code: number, body: unknown, headers: Record<string, string> = {}) => {
    const isBuf = Buffer.isBuffer(body); const isStr = typeof body === 'string';
    res.statusCode = code;
    res.setHeader('Content-Type', isBuf ? 'application/octet-stream' : isStr ? 'text/plain; charset=utf-8' : 'application/json');
    for (const [k, v] of Object.entries(headers)) res.setHeader(k, v);
    res.end(isBuf || isStr ? body : JSON.stringify(body));
  };
  const readBody = (req: IncomingMessage) => new Promise<string>(r => { const c: Buffer[] = []; req.on('data', d => c.push(d)); req.on('end', () => r(Buffer.concat(c).toString('utf8'))); });
  const wait = (ms: number) => new Promise(r => setTimeout(r, ms));

  return {
    name: 'thadayam-mock-api',
    configureServer(server) {
      server.middlewares.use('/api', async (req, res) => {
        const url = new URL(req.url || '/', 'http://x'); const path = url.pathname; const m = req.method || 'GET';
        const raw = m === 'GET' ? '' : await readBody(req);
        let body: Dict = {}; try { body = raw && raw.startsWith('{') ? JSON.parse(raw) : {}; } catch { /* multipart */ }
        const auth = (req.headers.authorization || '').replace('Bearer ', '');
        const role = auth === 'mock-admin' ? 'ADMIN' : auth === 'mock-io' ? 'IO' : null;
        const q = (k: string) => url.searchParams.get(k) || '';

        // test controls
        if (path === '/_mock/set') { if (q('lock')) state.locked = q('lock') === '1'; if (q('eval')) state.eval = q('eval') === '1'; return send(res, 200, state); }
        if (path === '/auth/login' && m === 'POST') {
          if (body.password === 'wrong' || !body.username) return send(res, 401, { detail: 'Invalid credentials' });
          const isAdmin = String(body.username).startsWith('admin');
          return send(res, 200, { token: isAdmin ? 'mock-admin' : 'mock-io', user: isAdmin ? users[1] : users[0], inactivity_minutes: 30 });
        }
        if (!role) return send(res, 401, { detail: 'Not authenticated' });
        if (path === '/auth/unlock') { if (body.password === 'wrong') return send(res, 401, { detail: 'bad password' }); state.locked = false; return send(res, 200, { ok: true }); }
        if (state.locked) return send(res, 423, { detail: 'Session locked' });
        if (path === '/auth/ping' || path === '/auth/logout') return send(res, 200, { ok: true });
        if (path === '/me') return send(res, 200, role === 'ADMIN' ? users[1] : users[0]);
        if (path === '/system/model') return send(res, 200, { name: 'Qwen2.5-7B-Instruct (Q4_K_M)', version: '2.5.0-thadayam.1', sha256: 'b7d64a1f0c2e93d85e7a41c6f09b2d3ea8c5174f60b9d2e1a37c58f4960d1e2b', backend: 'llamacpp', available: true });
        if (path === '/system/health') return send(res, 200, { status: 'ok' });
        if (path === '/system/eval') {
          if (!state.eval) return send(res, 404, { detail: 'No evaluation run yet' });
          return send(res, 200, { accuracy: 0.917, refusal_correct: 0.95, fabrication_rate: 0.008, n: 120, p50_ms: 3420,
            by_lang: { ta: { accuracy: 0.9, n: 45 }, en: { accuracy: 0.94, n: 45 }, mixed: { accuracy: 0.9, n: 30 } }, model: { name: 'Qwen2.5-7B-Instruct (Q4_K_M)', version: '2.5.0' } });
        }
        if (path.startsWith('/admin')) {
          if (role !== 'ADMIN') return send(res, 403, { detail: 'Admin only' });
          if (path === '/admin/users') { if (m === 'POST') { const u = { id: users.length + 1, username: body.username, role: body.role, full_name: body.full_name }; users.push(u); return send(res, 200, u); } return send(res, 200, users); }
          if (path === '/admin/audit') { const lim = Number(q('limit') || 20), off = Number(q('offset') || 0); const a = q('action'); const list = audit.filter(x => !a || x.action === a); return send(res, 200, { items: list.slice(off, off + lim), total: list.length }); }
          if (path === '/admin/audit/verify') { await wait(500); return send(res, 200, { ok: true, checked: audit.length, broken_at: null }); }
          if (path === '/admin/audit/export') return send(res, 200, 'id,ts,username,action\n' + audit.map(a => `${a.id},${a.ts},${a.username},${a.action}`).join('\n'), { 'Content-Disposition': 'attachment; filename="audit-log.csv"', 'Content-Type': 'text/csv' });
          if (/anonymised-export$/.test(path)) return send(res, 200, Buffer.from('PK\u0005\u0006' + '\0'.repeat(18)), { 'Content-Disposition': 'attachment; filename="case-1-anonymised.zip"' });
          return send(res, 404, { detail: 'not found' });
        }
        if (path === '/templates' && m === 'GET') return send(res, 200, templates);
        if (path === '/templates' && m === 'POST') {
          const f = (n: string) => new RegExp(`name="${n}"\\r\\n\\r\\n([^\\r]*)`).exec(raw)?.[1] || '';
          const t = { id: templates.length + 1, name: f('name') || 'Uploaded template', doc_kind: f('doc_kind') || 'LETTER', lang: f('lang') || 'en', fields: [] }; templates.push(t); return send(res, 200, t);
        }
        if (role === 'ADMIN') return send(res, 403, { detail: 'Admin cannot access case data' });
        const dl = /^\/documents\/(\d+)\/download$/.exec(path);
        if (dl) { const fmt = q('fmt') || 'pdf'; return send(res, 200, Buffer.from(fmt === 'pdf' ? '%PDF-1.4\n% mock document\n' : 'mock document'), { 'Content-Disposition': `attachment; filename="notice_v1.${fmt}"` }); }
        if (path === '/cases' && m === 'GET') return send(res, 200, cases.map(c => ({ ...c, file_count: c.id === 1 ? files.length : 4 })));
        if (path === '/cases' && m === 'POST') { const c = { ...body, id: cases.length + 1, status: 'OPEN', updated_at: new Date().toISOString() }; cases.push(c); return send(res, 200, c); }
        const mm = /^\/cases\/(\d+)(?:\/(.*))?$/.exec(path);
        if (!mm) return send(res, 404, { detail: 'not found' });
        const id = Number(mm[1]); const sub = mm[2] || ''; const c = cases.find(x => x.id === id);
        if (!c) return send(res, 404, { detail: 'case not found' });
        const cf = id === 1 ? files : [];
        if (sub === '') return send(res, 200, { ...c, file_count: cf.length, files: cf });
        if (sub === 'scan') { await wait(600); return send(res, 200, cf); }
        let pm: RegExpExecArray | null;
        if ((pm = /^files\/(\d+)$/.exec(sub)) && m === 'PATCH') { const f = cf.find(x => x.id === Number(pm![1])); if (f) f.record_type = body.record_type; return send(res, 200, f); }
        if ((pm = /^files\/(\d+)\/rejected$/.exec(sub))) return send(res, 200, D.rejected(Number(pm[1])));
        if (sub === 'parse') {
          await wait(900); const ids = (body.file_ids as number[]) || [];
          for (const f of cf) if (ids.includes(f.id as number)) f.status = 'PARSED';
          return send(res, 200, D.summaries(ids));
        }
        if ((pm = /^rows\/(\w+)\/(\d+)$/.exec(sub))) {
          const row = D.ROWS.get(`${pm[1]}:${pm[2]}`); if (!row) return send(res, 404, { detail: 'row not found' });
          const { _file_id, ...fields } = row as Dict; const ct = D.cite(pm[1], Number(pm[2])); const f = D.FILES_A.find(x => x.id === _file_id);
          return send(res, 200, { row: fields, citation: ct, file: f ? { rel_path: f.rel_path, sha256: f.sha256 } : null });
        }
        if (sub === 'chat' && m === 'GET') return send(res, 200, chat);
        if (sub === 'chat' && m === 'POST') {
          await wait(1800); const a = D.answer(String(body.question || ''));
          chat.push({ id: chat.length + 1, role: 'user', content: body.question }, a); return send(res, 200, a);
        }
        if (sub === 'links') return send(res, 200, id === 1 ? D.LINKS : { nodes: [], edges: [], matches: [] });
        if (sub === 'money-trail') {
          const acc = q('account'); if (!acc) return send(res, 200, { nodes: D.NODES, edges: D.EDGES });
          const reach = new Set([acc]); let ch = true; while (ch) { ch = false; for (const e of D.EDGES) if (reach.has(e.source) && !reach.has(e.target)) { reach.add(e.target); ch = true; } }
          const nodes = D.NODES.filter(n => reach.has(n.id)); const base = Math.min(...nodes.map(n => n.layer));
          return send(res, 200, { nodes: nodes.map(n => ({ ...n, layer: n.layer - base })), edges: D.EDGES.filter(e => reach.has(e.source)) });
        }
        if (sub === 'towers') {
          return send(res, 200, D.TOWERS.map(([ts, cell_id, tower_addr, lat, lon, rid]) => ({ ts, cell_id, tower_addr, lat, lon, citation: D.cite('cdr', rid) })));
        }
        if (sub === 'suggestions') return send(res, 200, D.SUGGESTIONS);
        if (sub === 'documents' && m === 'GET') return send(res, 200, docs.filter(d => d.case_id === id));
        if (sub === 'documents' && m === 'POST') {
          const t = templates.find(x => x.id === body.template_id) as { fields?: { name: string }[]; doc_kind: string } | undefined;
          const need = (t?.fields || []).map(f => f.name); const given = (body.fields || {}) as Dict;
          const required = need.filter(n => ['target_number', 'from_date', 'to_date', 'account_no'].includes(n));
          const missing = required.filter(n => !given[n]);
          if (missing.length) return send(res, 422, { missing_fields: missing });
          const version = docs.filter(d => d.title === body.title).length + 1;
          const d = { id: docs.length + 1, case_id: id, title: body.title, version, doc_kind: t?.doc_kind, author: 'io.senthil', created_at: new Date().toISOString(),
            out_paths: t?.doc_kind === 'EMAIL' ? { txt: 'x' } : { docx: 'x', pdf: 'x' }, sha256: t?.doc_kind === 'EMAIL' ? { txt: '5ad1e4c9b27f08d36e1a4b9c70f2d58e3a61b4c97d0f82e5a13c6b9d40e7f215' } : { docx: 'c41b7e90a35d68f2b0e9147d3c58a6f1920e4b7d83a5c06f1e9d2b47a80c35e6', pdf: '8e0d3a72f5b149c6e2a7d03b91f4c85e6a2d7b30c9e145f8a6b02d73e91c4f5a' } };
          docs.push(d); return send(res, 200, d);
        }
        if (sub === 'evidence-pack') return send(res, 200, Buffer.from('PK\u0005\u0006' + '\0'.repeat(18)), { 'Content-Disposition': 'attachment; filename="evidence-pack.zip"' });
        return send(res, 404, { detail: 'not found' });
      });
    },
  };
}
