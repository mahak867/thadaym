import { api } from '../api';
import { useI18n } from '../i18n';
import { Empty, ErrorBox, Spinner, useLoad } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { Suggestion } from '../types';

export default function NextTab({ caseId, openSource }: CaseCtx) {
  const { t, lang } = useI18n();
  const { data, error, loading, reload } = useLoad(() => api.get<Suggestion[]>(`/cases/${caseId}/suggestions`), [caseId]);
  return (
    <div className="page">
      <div className="page-head"><h2>{t('next_title')}</h2></div>
      <div className="note" style={{ marginBottom: 14 }}>{t('next_note')}</div>
      {error && <ErrorBox error={error} onRetry={reload} />}
      {loading && !data && <Spinner label={t('loading')} />}
      {data && data.length === 0 && <Empty>{t('none')}</Empty>}
      <div className="cards">
        {data?.map((s, i) => (
          <div className="card sug" key={i}>
            <div className="sug-text">{i + 1}. {(lang === 'ta' && s.text_ta) || s.text}</div>
            {s.finding && <div className="sug-finding"><b>{t('finding')}:</b> {(lang === 'ta' && s.finding_ta) || s.finding}</div>}
            <div className="row wrap" style={{ marginTop: 10 }}>
              {(s.citations || []).map((c, j) => <button key={j} className="cite" onClick={() => openSource(c)} title={`${c.file} · ${c.table} #${c.row_id}`}>{j + 1}</button>)}
            </div>
          </div>))}
      </div>
    </div>
  );
}
