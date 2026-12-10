import { useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { useI18n, useTx } from '../i18n';
import { Chip, Empty, ErrorBox, Field, Modal, Spinner, useLoad, useToast } from '../components/ui';
import type { CaseSummary } from '../types';
import { fmtDT } from '../util';

declare global { interface Window { pywebview?: { api?: { choose_folder?: () => Promise<string | null> } } } }

export default function CaseList() {
  const { t } = useI18n(); const tx = useTx(); const nav = useNavigate(); const toast = useToast();
  const { data, error, loading, reload } = useLoad(() => api.get<CaseSummary[]>('/cases'), []);
  const [q, setQ] = useState(''); const [open, setOpen] = useState(false);
  const rows = useMemo(() => (data || []).filter(c => `${c.crime_no} ${c.station} ${c.district}`.toLowerCase().includes(q.toLowerCase())), [data, q]);

  return (
    <div className="page">
      <div className="page-head">
        <h2>{t('cases_title')}</h2><span className="spacer" />
        <input type="search" style={{ width: 280 }} placeholder={t('search')} value={q} onChange={e => setQ(e.target.value)} aria-label={t('search')} />
        <button className="btn btn-accent" onClick={() => setOpen(true)}>＋ {t('new_case')}</button>
      </div>
      {error && <ErrorBox error={error} onRetry={reload} />}
      <div className="card table-wrap">
        {loading && !data ? <Spinner label={t('loading')} /> : rows.length === 0 ? <Empty>{t('no_cases')}</Empty> : (
          <table className="tbl">
            <thead><tr><th>{t('crime_no')}</th><th>{t('station')}</th><th>{t('district')}</th><th>{t('status')}</th><th className="num">{t('files_count')}</th><th>{t('last_activity')}</th><th /></tr></thead>
            <tbody>
              {rows.map(c => (
                <tr key={c.id} className="clickable" onClick={() => nav(`/cases/${c.id}/files`)}>
                  <td><b>{c.crime_no}</b></td><td>{c.station}</td><td>{c.district}</td>
                  <td><Chip tone={c.status === 'OPEN' ? 'info' : 'neutral'}>{tx('case_status', c.status)}</Chip></td>
                  <td className="num">{c.file_count ?? 0}</td><td>{fmtDT(c.last_activity || c.updated_at)}</td>
                  <td><button className="btn btn-sm btn-primary" onClick={e => { e.stopPropagation(); nav(`/cases/${c.id}/files`); }}>{t('open_case')} →</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {open && <NewCase onClose={() => setOpen(false)} onCreated={id => { toast.push('ok', '✓'); reload(); nav(`/cases/${id}/files`); }} />}
    </div>
  );
}

function NewCase({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const { t } = useI18n(); const toast = useToast();
  const [f, setF] = useState({ crime_no: '', incident_date: '', station: '', district: '', description: '', folder_path: '' });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF(s => ({ ...s, [k]: e.target.value }));
  const browse = async () => {
    const p = await window.pywebview?.api?.choose_folder?.();
    if (p) setF(s => ({ ...s, folder_path: p }));
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true);
    try { const c = await api.post<{ id: number }>('/cases', f); onCreated(c.id); } catch (x) { toast.error(x); } finally { setBusy(false); }
  };
  return (
    <Modal title={t('new_case')} onClose={onClose} footer={<>
      <button className="btn" type="button" onClick={onClose}>{t('cancel')}</button>
      <button className="btn btn-primary" form="newcase" disabled={busy}>{t('create')}</button></>}>
      <form id="newcase" onSubmit={submit}>
        <div className="grid2">
          <Field label={t('crime_no')}><input type="text" required value={f.crime_no} onChange={set('crime_no')} placeholder="CCW/CBE/2026/0451" /></Field>
          <Field label={t('incident_date')}><input type="date" value={f.incident_date} onChange={set('incident_date')} /></Field>
          <Field label={t('station')}><input type="text" required value={f.station} onChange={set('station')} /></Field>
          <Field label={t('district')}><input type="text" required value={f.district} onChange={set('district')} /></Field>
        </div>
        <Field label={t('description')}><textarea rows={3} value={f.description} onChange={set('description')} /></Field>
        <Field label={t('folder_path')} hint={t('folder_hint')}>
          <div className="row"><input type="text" required value={f.folder_path} onChange={set('folder_path')} placeholder="/home/io/cases/CCW-CBE-0451" />
            <button type="button" className="btn" onClick={browse}>{t('browse')}</button></div>
        </Field>
      </form>
    </Modal>
  );
}
