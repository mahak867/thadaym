import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Chip, Empty, ErrorBox, Field, Spinner, useLoad, useToast } from '../components/ui';
import type { AuditRow, User } from '../types';
import { fmtDT, saveBlob } from '../util';
import { emitRoom } from '../room/events';

const ACTIONS = ['LOGIN', 'LOGOUT', 'CASE_OPEN', 'FOLDER_ASSIGN', 'SCAN', 'PARSE', 'OCR', 'QUERY', 'DOC_GENERATE', 'EXPORT'];
type Pane = 'users' | 'audit' | 'export';

export default function Admin() {
  const { t } = useI18n(); const [pane, setPane] = useState<Pane>('audit');
  return (
    <div className="page">
      <div className="page-head"><h2>{t('admin_title')}</h2></div>
      <div className="tabs-sub">
        {([['audit', 'admin_audit'], ['users', 'admin_users'], ['export', 'admin_export']] as const).map(([k, l]) =>
          <button key={k} aria-pressed={pane === k} onClick={() => setPane(k)}>{t(l)}</button>)}
      </div>
      {pane === 'users' && <Users />}
      {pane === 'audit' && <Audit />}
      {pane === 'export' && <AnonExport />}
    </div>
  );
}

function Users() {
  const { t } = useI18n(); const toast = useToast();
  const { data, error, loading, reload } = useLoad(() => api.get<User[]>('/admin/users'), []);
  const [f, setF] = useState({ username: '', password: '', full_name: '', role: 'IO' });
  const add = async (e: FormEvent) => {
    e.preventDefault();
    try { await api.post('/admin/users', f); setF({ username: '', password: '', full_name: '', role: 'IO' }); reload(); toast.push('ok', '✓'); } catch (x) { toast.error(x); }
  };
  return (
    <div className="viz-split" style={{ gridTemplateColumns: '1fr 360px' }}>
      <div className="card table-wrap">
        {error && <ErrorBox error={error} onRetry={reload} />}
        {loading && !data ? <Spinner label={t('loading')} /> : (
          <table className="tbl"><thead><tr><th>{t('username')}</th><th>{t('full_name')}</th><th>{t('role')}</th></tr></thead>
            <tbody>{data?.map(u => <tr key={u.id}><td><b>{u.username}</b></td><td>{u.full_name}</td><td><Chip tone={u.role === 'ADMIN' ? 'warn' : 'info'}>{u.role}</Chip></td></tr>)}</tbody></table>)}
      </div>
      <form className="card card-pad" onSubmit={add}>
        <h3>{t('add_user')}</h3>
        <Field label={t('username')}><input type="text" required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></Field>
        <Field label={t('full_name')}><input type="text" value={f.full_name} onChange={e => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label={t('password')}><input type="password" required autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></Field>
        <Field label={t('role')}><select value={f.role} onChange={e => setF({ ...f, role: e.target.value })}><option value="IO">IO</option><option value="ADMIN">ADMIN</option></select></Field>
        <button className="btn btn-primary">{t('create')}</button>
      </form>
    </div>
  );
}

interface Verify { ok?: boolean; valid?: boolean; checked?: number; count?: number; broken_at?: number | null }
const LIMIT = 15;

function Audit() {
  const { t } = useI18n(); const toast = useToast();
  const [action, setAction] = useState(''); const [off, setOff] = useState(0);
  const { data, error, loading, reload } = useLoad(async () => {
    const r = await api.get<AuditRow[] | { items: AuditRow[]; total?: number }>(`/admin/audit?limit=${LIMIT}&offset=${off}${action ? '&action=' + action : ''}`);
    return Array.isArray(r) ? { items: r, total: undefined as number | undefined } : { items: r.items, total: r.total };
  }, [action, off]);
  const [ver, setVer] = useState<Verify | null>(null); const [vbusy, setVbusy] = useState(false);
  useEffect(() => setOff(0), [action]);
  const verify = async () => { setVbusy(true); try { const r = await api.get<Verify>('/admin/audit/verify'); setVer(r); emitRoom({ type: 'audit_verify', ok: !!(r.ok ?? r.valid), checked: r.checked ?? r.count ?? 0 }); } catch (x) { toast.error(x); } finally { setVbusy(false); } };
  const exp = async () => { try { const r = await api.blob('GET', '/admin/audit/export'); saveBlob(r.blob, r.filename || 'audit-log.csv'); } catch (x) { toast.error(x); } };
  const ok = ver ? (ver.ok ?? ver.valid) : undefined;
  const rows = data?.items || [];
  return (
    <>
      <div className="toolbar">
        <button className="btn btn-primary" style={{ padding: '9px 20px', fontSize: 16 }} onClick={verify} disabled={vbusy}>🔗 {t('verify_chain')}</button>
        {ver && <span className={'verify-banner ' + (ok ? 'vb-ok' : 'vb-bad')} role="status">{ok ? '✓ ' + t('chain_ok') : '✗ ' + t('chain_bad')} · {t('checked_n')}: {ver.checked ?? ver.count ?? '—'}{!ok && ver.broken_at != null ? ` · #${ver.broken_at}` : ''}</span>}
        <span className="spacer" />
        <select className="inline" value={action} onChange={e => setAction(e.target.value)} aria-label={t('filter_action')}><option value="">{t('filter_action')}: {t('all')}</option>{ACTIONS.map(a => <option key={a}>{a}</option>)}</select>
        <button className="btn" onClick={exp}>⬇ {t('export_csv')}</button>
      </div>
      {error && <ErrorBox error={error} onRetry={reload} />}
      <div className="card table-wrap">
        {loading && !data ? <Spinner label={t('loading')} /> : rows.length === 0 ? <Empty>{t('none')}</Empty> : (
          <table className="tbl"><thead><tr><th>#</th><th>{t('time')}</th><th>{t('user')}</th><th>{t('computer')}</th><th>{t('action')}</th><th>{t('case_id')}</th><th>{t('detail')}</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td>{r.id}</td><td style={{ whiteSpace: 'nowrap' }}>{fmtDT(r.ts)}</td><td>{r.username}</td><td>{r.computer_name}</td><td><Chip tone="info">{r.action}</Chip></td><td>{r.case_id ?? '—'}</td>
              <td className="wrapcell"><code>{r.detail ? JSON.stringify(r.detail) : ''}</code></td></tr>)}</tbody></table>)}
      </div>
      <div className="toolbar" style={{ marginTop: 10 }}>
        <button className="btn" disabled={off === 0} onClick={() => setOff(Math.max(0, off - LIMIT))}>← {t('prev')}</button>
        <span className="muted">{off + 1}–{off + rows.length}{data?.total != null ? ` / ${data.total}` : ''}</span>
        <button className="btn" disabled={rows.length < LIMIT || (data?.total != null && off + LIMIT >= data.total)} onClick={() => setOff(off + LIMIT)}>{t('next')} →</button>
      </div>
    </>
  );
}

function AnonExport() {
  const { t } = useI18n(); const toast = useToast(); const [id, setId] = useState(''); const [busy, setBusy] = useState(false);
  const run = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true);
    try { const r = await api.blob('POST', `/admin/cases/${id}/anonymised-export`); saveBlob(r.blob, r.filename || `case-${id}-anonymised.zip`); } catch (x) { toast.error(x); } finally { setBusy(false); }
  };
  return (
    <form className="card card-pad" style={{ maxWidth: 520 }} onSubmit={run}>
      <h3>{t('admin_export')}</h3>
      <p className="muted">{t('anon_hint')}</p>
      <Field label={t('case_id')}><input type="number" min={1} required value={id} onChange={e => setId(e.target.value)} /></Field>
      <button className="btn btn-primary" disabled={busy || !id}>⬇ {t('run_export')}</button>
    </form>
  );
}
