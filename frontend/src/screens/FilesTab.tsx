import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Chip, Drawer, Empty, ErrorBox, HashCell, Modal, Spinner, StatusChip, useLoad, useToast } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { EvidenceFile, ImportSummary, RecordType, RejectedRow } from '../types';
import { fmtBytes } from '../util';
import { emitRoom } from '../room/events';

const TYPES: RecordType[] = ['CDR', 'IPDR', 'CAF', 'BANK', 'OTHER'];

export default function FilesTab({ caseId, detail, reload }: CaseCtx) {
  const { t } = useI18n(); const toast = useToast();
  const [files, setFiles] = useState<EvidenceFile[]>(detail.files || []);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [scanning, setScanning] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [parsing, setParsing] = useState(false);
  const [sums, setSums] = useState<ImportSummary[]>([]);
  const [rej, setRej] = useState<ImportSummary | null>(null);
  useEffect(() => setFiles(detail.files || []), [detail]);

  const selectable = files.filter(f => f.status === 'READY' || f.status === 'PARSED' || f.status === 'FAILED');
  const allSel = selectable.length > 0 && selectable.every(f => sel.has(f.id));
  const toggle = (id: number) => setSel(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const scan = async () => {
    setScanning(true);
    try { const r = await api.post<EvidenceFile[]>(`/cases/${caseId}/scan`); setFiles(r); setSel(new Set()); emitRoom({ type: 'scan', files: r.length }); } catch (e) { toast.error(e); } finally { setScanning(false); }
  };
  const setType = async (f: EvidenceFile, rt: RecordType) => {
    try { await api.patch(`/cases/${caseId}/files/${f.id}`, { record_type: rt }); setFiles(a => a.map(x => x.id === f.id ? { ...x, record_type: rt } : x)); } catch (e) { toast.error(e); }
  };
  const parse = async () => {
    setParsing(true);
    try {
      const r = await api.post<ImportSummary[]>(`/cases/${caseId}/parse`, { file_ids: [...sel] });
      setSums(r); setConfirm(false); reload();
      emitRoom({ type: 'parse', files: r.map(x => ({ name: x.rel_path, record_type: x.record_type, rows_ok: x.rows_ok, rows_rejected: x.rows_rejected })) });
      const fr = await api.get<{ files: EvidenceFile[] }>(`/cases/${caseId}`); setFiles(fr.files);
    } catch (e) { toast.error(e); setConfirm(false); } finally { setParsing(false); }
  };
  const chosen = useMemo(() => files.filter(f => sel.has(f.id)), [files, sel]);

  return (
    <div className="page">
      <div className="toolbar">
        <button className="btn btn-primary" onClick={scan} disabled={scanning}>{scanning ? t('scanning') : '⟳ ' + t('scan_folder')}</button>
        <button className="btn btn-accent" disabled={sel.size === 0 || parsing} onClick={() => setConfirm(true)}>▶ {t('parse_selected')} ({sel.size})</button>
        <span className="spacer" />
        <span className="muted small">{detail.folder_path}</span>
      </div>
      <div className="note" style={{ marginBottom: 12 }}>{t('scan_note')}</div>
      <div className="card table-wrap">
        {files.length === 0 ? <Empty>{t('scan_first')}</Empty> : (
          <table className="tbl">
            <thead><tr>
              <th style={{ width: 34 }}><input type="checkbox" aria-label={t('select_all')} checked={allSel} onChange={() => setSel(allSel ? new Set() : new Set(selectable.map(f => f.id)))} /></th>
              <th>{t('file_name')}</th><th>{t('record_type')}</th><th className="num">{t('size')}</th><th>{t('status')}</th><th>{t('sha256')}</th></tr></thead>
            <tbody>
              {files.map(f => {
                const can = f.status === 'READY' || f.status === 'PARSED' || f.status === 'FAILED';
                return (
                  <tr key={f.id}>
                    <td><input type="checkbox" disabled={!can} checked={sel.has(f.id)} onChange={() => toggle(f.id)} aria-label={f.rel_path} /></td>
                    <td className="wrapcell"><b>{f.rel_path}</b>{f.layout && <div className="muted small">{t('layout')}: {f.layout}</div>}</td>
                    <td><select className="inline" value={f.record_type} onChange={e => setType(f, e.target.value as RecordType)} aria-label={t('record_type')}>
                      {TYPES.map(x => <option key={x}>{x}</option>)}</select></td>
                    <td className="num">{fmtBytes(f.size_bytes)}</td>
                    <td><StatusChip status={f.status} reason={f.status_reason} />{f.status_reason && <div className="muted small" style={{ maxWidth: 260 }}>{f.status_reason}</div>}</td>
                    <td><HashCell hash={f.sha256} /></td>
                  </tr>);
              })}
            </tbody>
          </table>)}
      </div>

      {sums.length > 0 && (
        <>
          <h3 style={{ marginTop: 22 }}>{t('import_summary')}</h3>
          <div className="summary-grid">
            {sums.map(s => (
              <div className="card sum-card" key={s.file_id}>
                <b style={{ overflowWrap: 'anywhere' }}>{s.rel_path}</b>
                <div className="row wrap" style={{ marginTop: 4 }}><Chip tone="info">{s.record_type}</Chip>{s.layout && <span className="muted small">{s.layout}</span>}</div>
                <div className="nums">
                  <div><b>{s.rows_read.toLocaleString('en-IN')}</b>{t('rows_read')}</div>
                  <div><b>{s.rows_ok.toLocaleString('en-IN')}</b>{t('rows_ok')}</div>
                  <div className="rej"><b>{s.rows_rejected.toLocaleString('en-IN')}</b>{t('rows_rejected')}</div>
                </div>
                {s.rows_rejected > 0 && <button className="btn btn-sm" onClick={() => setRej(s)}>{t('view_rejected')}</button>}
                {!!s.warnings?.length && <ul aria-label={t('warnings')}>{s.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
              </div>))}
          </div>
        </>)}

      {confirm && (
        <Modal title={t('parse_confirm_title')} onClose={() => setConfirm(false)} footer={<>
          <button className="btn" onClick={() => setConfirm(false)}>{t('cancel')}</button>
          <button className="btn btn-accent" onClick={parse} disabled={parsing}>{parsing ? t('parsing') : t('confirm') + ' (' + chosen.length + ')'}</button></>}>
          <p>{t('parse_confirm_msg')}</p>
          <ul>{chosen.map(f => <li key={f.id}><b>{f.rel_path}</b> — <Chip tone="info">{f.record_type}</Chip></li>)}</ul>
        </Modal>)}
      {rej && <RejectedDrawer caseId={caseId} s={rej} onClose={() => setRej(null)} />}
    </div>
  );
}

function RejectedDrawer({ caseId, s, onClose }: { caseId: number; s: ImportSummary; onClose: () => void }) {
  const { t } = useI18n();
  const { data, error, loading, reload } = useLoad(() => api.get<RejectedRow[]>(`/cases/${caseId}/files/${s.file_id}/rejected`), [s.file_id]);
  return (
    <Drawer wide title={`${t('rejected_rows')} · ${s.rel_path}`} onClose={onClose}>
      {loading && <Spinner label={t('loading')} />}
      {error && <ErrorBox error={error} onRetry={reload} />}
      {data && <table className="tbl"><thead><tr><th>{t('row_no')}</th><th>{t('reason')}</th><th>{t('raw')}</th></tr></thead>
        <tbody>{data.map((r, i) => <tr key={i}><td>{r.row_no ?? (r.page_no != null ? t('page_no') + ' ' + r.page_no : '—')}</td><td>{r.reason}</td><td className="wrapcell"><code>{r.raw}</code></td></tr>)}</tbody></table>}
    </Drawer>
  );
}
