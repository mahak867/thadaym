import { useEffect, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import { api } from '../api';
import { useI18n, type TKey } from '../i18n';
import { Empty, ErrorBox, Spinner, useLoad } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { Citation, LinksResponse } from '../types';

const STYLE: Record<string, { shape: cytoscape.Css.NodeShape; color: string; key: TKey }> = {
  case: { shape: 'round-rectangle', color: '#0b1f3a', key: 'k_case' },
  phone: { shape: 'ellipse', color: '#1b6fb8', key: 'k_phone' },
  imei: { shape: 'diamond', color: '#c8710a', key: 'k_imei' },
  account: { shape: 'rectangle', color: '#17703f', key: 'k_account' },
  ip: { shape: 'hexagon', color: '#7a3fa0', key: 'k_ip' },
};
const kindLabel = (k: string): TKey => (STYLE[k]?.key ?? 'k_case');

export default function LinksTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n();
  const { data, error, loading, reload } = useLoad(() => api.get<LinksResponse>(`/cases/${caseId}/links`), [caseId]);
  const box = useRef<HTMLDivElement>(null);
  const [sel, setSel] = useState<{ title: string; cites: Citation[] } | null>(null);

  useEffect(() => {
    if (!data || !box.current || data.nodes.length === 0) return;
    const ids = new Set(data.nodes.map(n => n.id));
    const cy = cytoscape({
      container: box.current,
      elements: [
        ...data.nodes.map(n => ({ data: { id: n.id, label: n.label || n.id, kind: n.kind } })),
        ...data.edges.filter(e => ids.has(e.source) && ids.has(e.target)).map((e, i) => ({ data: { id: 'e' + i, source: e.source, target: e.target, label: e.label || '', cites: e.citations || [] } })),
      ],
      style: [
        { selector: 'node', style: { label: 'data(label)', 'font-size': 12, 'text-valign': 'bottom', 'text-margin-y': 5, 'text-wrap': 'ellipsis', 'text-max-width': '150px', width: 34, height: 34, color: '#17202e', 'border-width': 2, 'border-color': '#fff' } },
        ...Object.entries(STYLE).map(([k, s]) => ({ selector: `node[kind = "${k}"]`, style: { shape: s.shape, 'background-color': s.color, ...(k === 'case' ? { width: 54, height: 34, 'font-weight': 700, 'font-size': 12 } : {}) } })),
        { selector: 'edge', style: { width: 2, 'line-color': '#9aa6bb', 'curve-style': 'bezier', label: 'data(label)', 'font-size': 10, color: '#3b475b', 'text-background-color': '#fff', 'text-background-opacity': 0.85, 'text-background-padding': '2px' } },
        { selector: 'edge:selected', style: { 'line-color': '#c8710a', width: 4 } },
        { selector: 'node:selected', style: { 'border-color': '#c8710a', 'border-width': 4 } },
      ] as cytoscape.StylesheetStyle[],
      layout: { name: 'cose', animate: false, padding: 16, nodeRepulsion: () => 14000, idealEdgeLength: () => 70, nodeOverlap: 30, gravity: 0.4, numIter: 1500, randomize: true },
      wheelSensitivity: 0.3,
    });
    cy.on('tap', 'edge', ev => { const d = ev.target.data(); setSel({ title: d.label || `${d.source} → ${d.target}`, cites: d.cites }); });
    cy.on('tap', 'node', ev => { const d = ev.target.data(); const cites = data.edges.filter(e => e.source === d.id || e.target === d.id).flatMap(e => e.citations || []); setSel({ title: d.label, cites }); });
    return () => cy.destroy();
  }, [data]);

  return (
    <div className="page">
      {error && <ErrorBox error={error} onRetry={reload} />}
      {loading && !data && <Spinner label={t('loading')} />}
      {data && (
        <>
          <div className="banners">
            {data.matches.map((m, i) => (
              <div className="banner" key={i}>
                <span>⚠</span>
                <span>{t('also_appears', { kind: t(kindLabel(m.kind.toLowerCase())), case: m.other_case?.crime_no || '?' })}: <code>{m.value}</code></span>
                <span className="spacer" />
                {m.citations?.[0] && <button className="btn btn-sm" onClick={() => openSource(m.citations![0])}>{t('source_row')}</button>}
              </div>))}
          </div>
          <div className="viz-split">
            <div>
              <div className="legend" style={{ marginBottom: 8 }}>
                <b>{t('legend')}:</b>
                {Object.entries(STYLE).map(([k, s]) => <span key={k}><i style={{ background: s.color, borderColor: s.color, borderRadius: s.shape === 'ellipse' ? '50%' : s.shape === 'diamond' ? 0 : 2, transform: s.shape === 'diamond' ? 'rotate(45deg) scale(.8)' : s.shape === 'hexagon' ? 'scale(.9)' : undefined }} />{t(s.key)}</span>)}
              </div>
              {data.nodes.length === 0 ? <Empty>{t('none')}</Empty> : <div ref={box} className="svg-box" style={{ height: 'calc(100vh - 300px)', minHeight: 360 }} />}
            </div>
            <div>
              <div className="card card-pad" style={{ marginBottom: 12 }}>
                <h3>{t('edge_citations')}</h3>
                {!sel ? <span className="muted">{t('click_edge')}</span> : (
                  <>
                    <div style={{ fontWeight: 700, marginBottom: 6 }}>{sel.title}</div>
                    {sel.cites.length === 0 ? <span className="muted">{t('none')}</span> : sel.cites.map((c, i) => (
                      <div key={i}><button className="btn btn-sm" style={{ margin: '3px 0' }} onClick={() => openSource(c)}>[{i + 1}] {c.table} #{c.row_id} · {c.file}</button></div>))}
                  </>)}
              </div>
              <div className="card card-pad">
                <h3>{t('cross_case')}</h3>
                {data.matches.length === 0 ? <span className="muted">{t('no_matches')}</span> : (
                  <table className="tbl"><tbody>{data.matches.map((m, i) => (
                    <tr key={i}><td><b>{m.kind}</b><br /><code>{m.value}</code></td><td>{m.other_case?.crime_no}</td></tr>))}</tbody></table>)}
              </div>
            </div>
          </div>
        </>)}
    </div>
  );
}
