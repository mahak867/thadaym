import { useMemo, useState, type FormEvent } from 'react';
import { api, ApiError } from '../api';
import { useI18n } from '../i18n';
import { useAuth } from '../auth';
import { Chip, Empty, ErrorBox, Field, HashCell, Spinner, useLoad, useToast } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { GeneratedDoc, Template } from '../types';
import { fmtDT, saveBlob } from '../util';
import { emitRoom } from '../room/events';

const fname = (f: string | { name: string; label?: string }) => (typeof f === 'string' ? f : f.name);
const flabel = (f: string | { name: string; label?: string; label_ta?: string }, ta = false) => (typeof f === 'string' ? f : (ta && f.label_ta) || f.label || f.name);

export default function DocsTab({ caseId, detail }: CaseCtx) {
  const { t, lang } = useI18n(); const toast = useToast(); const { user } = useAuth();
  const tpls = useLoad(() => api.get<Template[]>('/templates'), []);
  const docs = useLoad(() => api.get<GeneratedDoc[]>(`/cases/${caseId}/documents`), [caseId]);
  const [tid, setTid] = useState<number | ''>('');
  const [title, setTitle] = useState('');
  const [fields, setFields] = useState<Record<string, string>>({});
  const [missing, setMissing] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const tpl = useMemo(() => tpls.data?.find(x => x.id === tid), [tpls.data, tid]);
  const names = useMemo(() => [...(tpl?.fields || []).map(fname), ...missing.filter(m => !(tpl?.fields || []).map(fname).includes(m))], [tpl, missing]);

  const pick = (v: string) => { setTid(v ? Number(v) : ''); setMissing([]); setFields({}); const x = tpls.data?.find(a => a.id === Number(v)); if (x && !title) setTitle(x.name + ' - ' + detail.crime_no.replace(/\//g, '-')); };

  const gen = async (e: FormEvent) => {
    e.preventDefault(); if (tid === '') return; setBusy(true);
    try {
      const clean = Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== ''));
      await api.post(`/cases/${caseId}/documents`, { template_id: tid, title, fields: clean });
      setMissing([]); docs.reload(); toast.push('ok', '✓ ' + title);
      if (/BNSS|BSA|BNS\b|S\.\s?\d+|பிரிவு/.test(tpl?.name || '')) emitRoom({ type: 'legal' });
      emitRoom({ type: 'document', title, kind: tpl?.doc_kind || '' });
    } catch (x) {
      if (x instanceof ApiError && x.status === 422 && (x.body as { missing_fields?: string[] })?.missing_fields) setMissing((x.body as { missing_fields: string[] }).missing_fields);
      else toast.error(x);
    } finally { setBusy(false); }
  };
  const dl = async (d: GeneratedDoc, fmt: string) => {
    try { const r = await api.blob('GET', `/documents/${d.id}/download?fmt=${fmt}`); saveBlob(r.blob, r.filename || `${d.title}_v${d.version}.${fmt}`); } catch (x) { toast.error(x); }
  };
  const pack = async () => {
    try { const r = await api.blob('POST', `/cases/${caseId}/evidence-pack`); saveBlob(r.blob, r.filename || `evidence-pack-${detail.crime_no.replace(/\//g, '-')}.zip`); } catch (x) { toast.error(x); }
  };

  return (
    <div className="page">
      <div className="viz-split" style={{ gridTemplateColumns: '1fr 1fr' }}>
        <div className="card card-pad">
          <h3>{t('docs_generate')}</h3>
          <form onSubmit={gen}>
            <Field label={t('template')}>
              <select value={tid} onChange={e => pick(e.target.value)} required>
                <option value="">—</option>
                {tpls.data?.map(x => <option key={x.id} value={x.id}>{x.name} ({x.doc_kind} · {x.lang.toUpperCase()})</option>)}
              </select></Field>
            <Field label={t('doc_title')}><input type="text" required value={title} onChange={e => setTitle(e.target.value)} /></Field>
            {missing.length > 0 && <div className="note note-warn" role="alert" style={{ marginBottom: 10 }}>{t('missing_fields')}</div>}
            {names.map(n => {
              const isMissing = missing.includes(n);
              return <Field key={n} label={(tpl?.fields || []).map(f => [fname(f), flabel(f, lang === 'ta')]).find(([k]) => k === n)?.[1] || n}>
                <input type="text" value={fields[n] || ''} required={isMissing} autoFocus={isMissing && n === missing[0]} onChange={e => setFields(s => ({ ...s, [n]: e.target.value }))}
                  style={isMissing ? { borderColor: '#c8710a', background: '#fff9ee' } : undefined} /></Field>;
            })}
            <button className="btn btn-primary" disabled={busy || tid === ''}>{busy ? t('loading') : t('generate')}</button>
          </form>
        </div>
        <div>
          <div className="card card-pad" style={{ marginBottom: 14 }}>
            <h3>{t('docs_templates')}</h3>
            {tpls.error && <ErrorBox error={tpls.error} onRetry={tpls.reload} />}
            {tpls.loading && !tpls.data && <Spinner label={t('loading')} />}
            <ul style={{ margin: '0 0 12px', paddingLeft: 18 }}>
              {tpls.data?.map(x => <li key={x.id}>{x.name} <Chip>{x.doc_kind}</Chip> <Chip tone="info">{x.lang.toUpperCase()}</Chip></li>)}
            </ul>
            <UploadTemplate onDone={tpls.reload} />
          </div>
          <div className="card card-pad">
            <h3>{t('evidence_pack')}</h3>
            <p className="muted small" style={{ margin: '0 0 10px' }}>{t('evidence_pack_hint')}</p>
            <button className="btn btn-accent" onClick={pack}>⬇ {t('evidence_pack')}</button>
          </div>
        </div>
      </div>

      <h3 style={{ margin: '22px 0 10px' }}>{t('docs_generated')}</h3>
      {docs.error && <ErrorBox error={docs.error} onRetry={docs.reload} />}
      <div className="card table-wrap">
        {docs.data && docs.data.length === 0 ? <Empty>{t('no_docs')}</Empty> : (
          <table className="tbl"><thead><tr><th>{t('doc_title')}</th><th>{t('version')}</th><th>{t('author')}</th><th>{t('created')}</th><th>{t('sha256')}</th><th>{t('download')}</th></tr></thead>
            <tbody>{docs.data?.map(d => {
              const fmts = Object.keys(d.out_paths || d.sha256 || { pdf: 1, docx: 1 });
              const firstHash = d.sha256 ? Object.values(d.sha256)[0] : undefined;
              return (
                <tr key={d.id}><td className="wrapcell"><b>{d.title}</b><div className="muted small">{d.doc_kind}</div></td><td>v{d.version}</td><td>{d.author || (d.author_id === user?.id ? user?.full_name || user?.username : `#${d.author_id}`)}</td><td>{fmtDT(d.created_at)}</td>
                  <td><HashCell hash={firstHash} /></td>
                  <td><div className="row">{fmts.map(f => <button key={f} className="btn btn-sm" onClick={() => dl(d, f)}>{f.toUpperCase()}</button>)}</div></td></tr>);
            })}</tbody></table>)}
      </div>
    </div>
  );
}

function UploadTemplate({ onDone }: { onDone: () => void }) {
  const { t } = useI18n(); const toast = useToast();
  const [name, setName] = useState(''); const [kind, setKind] = useState('LETTER'); const [lang, setLang] = useState('en'); const [file, setFile] = useState<File | null>(null); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); if (!file) return; setBusy(true);
    const fd = new FormData(); fd.append('file', file); fd.append('name', name); fd.append('doc_kind', kind); fd.append('lang', lang);
    try { await api.form('/templates', fd); toast.push('ok', '✓ ' + name); setName(''); setFile(null); onDone(); } catch (x) { toast.error(x); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} style={{ borderTop: '1px solid var(--border)', paddingTop: 12 }}>
      <b className="small">{t('upload_template')}</b>
      <div className="row" style={{ margin: '8px 0' }}>
        <input type="text" required placeholder={t('template_name')} value={name} onChange={e => setName(e.target.value)} />
        <select className="inline" value={kind} onChange={e => setKind(e.target.value)} aria-label={t('doc_kind')}><option>LETTER</option><option>REPORT</option><option>EMAIL</option></select>
        <select className="inline" value={lang} onChange={e => setLang(e.target.value)} aria-label={t('language')}><option value="en">EN</option><option value="ta">TA</option></select>
      </div>
      <div className="row">
        <input type="file" accept=".docx,.txt" onChange={e => setFile(e.target.files?.[0] || null)} aria-label={t('choose_file')} />
        <button className="btn" disabled={!file || busy}>{t('upload')}</button>
      </div>
    </form>
  );
}
