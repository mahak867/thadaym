import { Fragment, useState } from 'react';
import { api, rowUrl } from '../api';
import { useI18n } from '../i18n';
import type { Citation, EvidenceFile, RowResponse } from '../types';
import { Drawer, ErrorBox, HashCell, Spinner, useLoad } from './ui';

export default function SourceDrawer({ caseId, citation, files, onClose }: { caseId: number; citation: Citation; files: EvidenceFile[]; onClose: () => void }) {
  const { t } = useI18n();
  const ids = citation.row_ids && citation.row_ids.length > 1 ? citation.row_ids : null;
  const [sel, setSel] = useState(citation.row_id);
  const { data, error, loading, reload } = useLoad(() => api.get<RowResponse>(rowUrl(caseId, { ...citation, row_id: sel })), [caseId, citation.table, sel]);
  const c = data?.citation || citation;
  const fileInfo = data?.file?.sha256 ? data.file : files.find(f => f.rel_path === c.file);
  const sha = (fileInfo as { sha256?: string } | undefined)?.sha256;
  return (
    <Drawer title={`${t('source_row')} · ${c.table.toUpperCase()} #${sel}`} onClose={onClose}>
      {ids && (
        <div className="card" style={{ marginBottom: 14, padding: 12 }}>
          <strong>{t('aggregate_rows').replace('{n}', String(ids.length))}</strong>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8, maxHeight: 140, overflowY: 'auto' }}>
            {ids.map(id => (
              <button key={id} type="button" className={'btn btn-sm' + (id === sel ? ' btn-primary' : '')} onClick={() => setSel(id)}>#{id}</button>
            ))}
          </div>
        </div>
      )}
      {loading && <Spinner label={t('loading')} />}
      {error && <ErrorBox error={error} onRetry={reload} />}
      {data && (
        <>
          <h4 style={{ marginBottom: 8 }}>{t('source_file')}</h4>
          <dl className="kv" style={{ marginBottom: 18 }}>
            <dt>{t('file_name')}</dt><dd>{c.file}</dd>
            {c.sheet && <><dt>{t('sheet')}</dt><dd>{c.sheet}</dd></>}
            {c.row_no != null && <><dt>{t('row_no')}</dt><dd>{c.row_no}</dd></>}
            {c.page_no != null && <><dt>{t('page_no')}</dt><dd>{c.page_no}</dd></>}
            <dt>SHA-256</dt><dd><HashCell hash={sha} /></dd>
            <dt>{t('table')}</dt><dd>{c.table}</dd>
          </dl>
          <h4 style={{ marginBottom: 8 }}>{t('fields')}</h4>
          <dl className="kv">
            {Object.entries(data.row).map(([k, v]) => (<Fragment key={k}><dt>{k}</dt><dd>{v == null || v === '' ? '—' : String(v)}</dd></Fragment>))}
          </dl>
        </>
      )}
    </Drawer>
  );
}
