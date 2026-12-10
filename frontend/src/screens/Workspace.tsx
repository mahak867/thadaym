import { useCallback, useState } from 'react';
import { NavLink, Navigate, Route, Routes, useParams } from 'react-router-dom';
import { api } from '../api';
import { useI18n } from '../i18n';
import { ErrorBox, Spinner, useLoad } from '../components/ui';
import SourceDrawer from '../components/SourceDrawer';
import type { CaseDetail, Citation } from '../types';
import FilesTab from './FilesTab';
import ChatTab from './ChatTab';
import MoneyTab from './MoneyTab';
import LinksTab from './LinksTab';
import TowersTab from './TowersTab';
import NextTab from './NextTab';
import DocsTab from './DocsTab';
import RoomTab from './RoomTab';

export interface CaseCtx { caseId: number; detail: CaseDetail; reload: () => void; openSource: (c: Citation) => void }

const TABS = [
  ['files', 'tab_files'], ['chat', 'tab_chat'], ['money', 'tab_money'], ['links', 'tab_links'],
  ['towers', 'tab_towers'], ['next', 'tab_next'], ['docs', 'tab_docs'], ['room', 'tab_room'],
] as const;

export default function Workspace() {
  const { t } = useI18n();
  const id = Number(useParams().id);
  const { data, error, loading, reload } = useLoad(() => api.get<CaseDetail>(`/cases/${id}`), [id]);
  const [src, setSrc] = useState<Citation | null>(null);
  const openSource = useCallback((c: Citation) => setSrc(c), []);
  if (loading && !data) return <Spinner label={t('loading')} />;
  if (error || !data) return <div className="page">{error && <ErrorBox error={error} onRetry={reload} />}</div>;
  const ctx: CaseCtx = { caseId: id, detail: data, reload, openSource };
  return (
    <>
      <div className="case-head">
        <div className="case-head-top">
          <NavLink to="/cases" className="btn btn-sm">{t('back_cases')}</NavLink>
          <span className="crime">{data.crime_no}</span>
          <span className="meta">{data.station} · {data.district}</span>
        </div>
        <nav className="tabs" aria-label="Case sections">
          {TABS.map(([p, k]) => <NavLink key={p} to={`/cases/${id}/${p}`}>{t(k)}</NavLink>)}
        </nav>
      </div>
      <Routes>
        <Route path="files" element={<FilesTab {...ctx} />} />
        <Route path="chat" element={<ChatTab {...ctx} />} />
        <Route path="money" element={<MoneyTab {...ctx} />} />
        <Route path="links" element={<LinksTab {...ctx} />} />
        <Route path="towers" element={<TowersTab {...ctx} />} />
        <Route path="next" element={<NextTab {...ctx} />} />
        <Route path="docs" element={<DocsTab {...ctx} />} />
        <Route path="room" element={<RoomTab {...ctx} />} />
        <Route path="*" element={<Navigate to="files" replace />} />
      </Routes>
      {src && <SourceDrawer caseId={id} citation={src} files={data.files || []} onClose={() => setSrc(null)} />}
    </>
  );
}
