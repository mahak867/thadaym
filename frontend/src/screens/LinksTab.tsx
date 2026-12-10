import { useEffect, useMemo, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import { api } from '../api';
import { useI18n, type TKey } from '../i18n';
import { Empty, ErrorBox, Spinner, useLoad } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { Citation, LinkEdge, LinkMatch, LinkNode, LinksResponse } from '../types';

const ORANGE = '#e8710a';
const STYLE: Record<string, { shape: cytoscape.Css.NodeShape; color: string; key: TKey }> = {
  case: { shape: 'round-rectangle', color: '#fff1dc', key: 'k_other_case' },
  phone: { shape: 'ellipse', color: '#1b6fb8', key: 'k_phone' },
  imei: { shape: 'diamond', color: '#c8710a', key: 'k_imei' },
  account: { shape: 'rectangle', color: '#17703f', key: 'k_account' },
  ip: { shape: 'hexagon', color: '#7a3fa0', key: 'k_ip' },
};
const MATCH_KEY: Record<string, TKey> = { imei: 'k_imei', account: 'k_account', phone: 'k_phone', ip: 'k_ip', name: 'k_name' };
const matchKind = (m: LinkMatch): TKey => MATCH_KEY[m.kind.toLowerCase()] ?? 'k_case';

const caseId_ = (m: LinkMatch) => m.other_case?.crime_no || (m as unknown as { other_crime_no?: string }).other_crime_no || '?';

/** Find the graph node a cross-case match refers to (identifier value, or holder/subscriber name for NAME matches). */
function matchNode(nodes: LinkNode[], m: LinkMatch): LinkNode | undefined {
  const k = m.kind.toLowerCase(), v = m.value.trim().toUpperCase();
  if (k === 'name') return nodes.find(n => (n.holder || n.name || '').toUpperCase() === v);
  return nodes.find(n => n.kind === k && (n.label || n.id.replace(/^[A-Z]+:/, '')).toUpperCase() === v);
}

const TOP_CONTACTS = 8;

/** Focused investigation subgraph: targets + top contacts + devices + statement/shared accounts + other cases. */
function buildFocus(data: LinksResponse) {
  const byId = new Map(data.nodes.map(n => [n.id, n]));
  const callsOut = new Map<string, number>();
  data.edges.forEach(e => { if (e.kind === 'CALL') callsOut.set(e.source, (callsOut.get(e.source) || 0) + 1); });
  const phones = data.nodes.filter(n => n.kind === 'phone');
  let targets = phones.filter(n => (callsOut.get(n.id) || 0) >= 20).map(n => n.id);
  if (targets.length === 0) targets = phones.sort((a, b) => (callsOut.get(b.id) || 0) - (callsOut.get(a.id) || 0)).slice(0, 3).map(n => n.id);
  const T = new Set(targets);
  const keep = new Set<string>(targets);
  const key = new Set<string>(targets);
  // top contacts per target by call count
  for (const t of targets) {
    data.edges.filter(e => e.kind === 'CALL' && (e.source === t || e.target === t))
      .sort((a, b) => (b.weight || 0) - (a.weight || 0)).slice(0, TOP_CONTACTS)
      .forEach(e => keep.add(e.source === t ? e.target : e.source));
  }
  // devices / IPs used by targets
  data.edges.forEach(e => { if ((e.kind === 'USES_IMEI' || e.kind === 'USES_IP') && T.has(e.source)) { keep.add(e.target); key.add(e.target); } });
  // statement accounts + anything with a cross-case match
  data.nodes.forEach(n => { if (n.kind === 'account' && n.has_statement) { keep.add(n.id); key.add(n.id); } if (n.shared_with?.length) { keep.add(n.id); key.add(n.id); } });
  const shared = new Set<string>(data.nodes.filter(n => n.shared_with?.length).map(n => n.id));
  const extraNodes: LinkNode[] = [], extraEdges: LinkEdge[] = [];
  data.matches.forEach(m => {
    const n = matchNode(data.nodes, m);
    if (!n) return;
    keep.add(n.id); key.add(n.id); shared.add(n.id);
    const cid = 'CASE:' + caseId_(m);
    if (!extraNodes.some(x => x.id === cid)) extraNodes.push({ id: cid, kind: 'case', label: caseId_(m) });
    extraEdges.push({ source: n.id, target: cid, kind: 'MATCH', label: m.kind.toUpperCase() === 'NAME' ? 'name' : 'match', citations: m.citations || [] });
  });
  const nodes = [...[...keep].map(id => byId.get(id)!).filter(Boolean), ...extraNodes];
  const ids = new Set(nodes.map(n => n.id));
  const edges = [...data.edges.filter(e => ids.has(e.source) && ids.has(e.target)), ...extraEdges];
  return { nodes, edges, shared, key, targets: T };
}


/** Deterministic layout: a ring of contacts per target on a grid, and an evidence column (shared ids, other case, accounts) on the right. */
function seedPositions(g: { nodes: LinkNode[]; edges: LinkEdge[]; targets: Set<string>; shared: Set<string> }, Wi: number, Hi: number) {
  const pos = new Map<string, { x: number; y: number }>();
  const tg = [...g.targets];
  const cols = Math.ceil(tg.length / 2), rows = tg.length > 1 ? 2 : 1;
  const gw = Wi * 0.76, cw = gw / cols, ch = Hi / rows;
  const centre = new Map<string, { x: number; y: number }>();
  tg.forEach((id, i) => { const c = { x: (i % cols + 0.5) * cw, y: (Math.floor(i / cols) + 0.5) * ch }; centre.set(id, c); pos.set(id, c); });
  const nb = new Map<string, Map<string, number>>();
  g.edges.forEach(e => {
    const [a, b] = g.targets.has(e.source) ? [e.source, e.target] : g.targets.has(e.target) ? [e.target, e.source] : ['', ''];
    if (!a || g.targets.has(b)) return;
    if (!nb.has(b)) nb.set(b, new Map());
    nb.get(b)!.set(a, (nb.get(b)!.get(a) || 0) + (e.weight || 1));
  });
  const ring = new Map<string, string[]>();
  const colTop: LinkNode[] = [], colCase: LinkNode[] = [], colAcc: LinkNode[] = [];
  g.nodes.forEach(n => {
    if (g.targets.has(n.id)) return;
    const m = nb.get(n.id);
    if (n.kind === 'case') colCase.push(n);
    else if (n.kind === 'account' || !m) colAcc.push(n);
    else if (m.size > 1 && n.kind !== 'phone') colTop.push(n);
    else { const t = [...m.entries()].sort((a, b) => b[1] - a[1])[0][0]; if (!ring.has(t)) ring.set(t, []); ring.get(t)!.push(n.id); }
  });
  ring.forEach((ids, t) => {
    const c = centre.get(t)!, rx = Math.min(cw * 0.36, 105), ry = Math.min(ch * 0.34, 105);
    ids.forEach((id, i) => { const a = (2 * Math.PI * i) / ids.length - Math.PI / 2, f = ids.length > 8 && i % 2 ? 1.22 : 1; pos.set(id, { x: c.x + rx * f * Math.cos(a), y: c.y + ry * f * Math.sin(a) }); });
  });
  const col = [...colTop, ...colCase, ...colAcc];
  const step = Math.min(88, (Hi - 70) / Math.max(1, col.length - 1));
  const y0 = (Hi - step * (col.length - 1)) / 2;
  col.forEach((n, i) => pos.set(n.id, { x: Wi - (Wi - gw) / 2 + (n.kind === 'account' ? 0 : -6), y: y0 + i * step }));
  return pos;
}

function buildFull(data: LinksResponse) {
  const f = buildFocus(data);
  return { nodes: data.nodes.concat(f.nodes.filter(n => n.kind === 'case')), edges: data.edges.concat(f.edges.filter(e => e.kind === 'MATCH')), shared: f.shared, key: f.key, targets: f.targets };
}

export default function LinksTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n();
  const { data, error, loading, reload } = useLoad(() => api.get<LinksResponse>(`/cases/${caseId}/links`), [caseId]);
  const box = useRef<HTMLDivElement>(null);
  const [sel, setSel] = useState<{ title: string; cites: Citation[] } | null>(null);
  const [full, setFull] = useState(false);
  const [boxH, setBoxH] = useState(460);
  useEffect(() => {
    const fit = () => { const top = box.current?.getBoundingClientRect().top; if (top) setBoxH(Math.max(420, Math.round(window.innerHeight - top - 14 + window.scrollY))); };
    fit(); window.addEventListener('resize', fit); return () => window.removeEventListener('resize', fit);
  }, [data]);
  const g = useMemo(() => (data ? (full ? buildFull(data) : buildFocus(data)) : null), [data, full]);

  useEffect(() => {
    if (!g || !box.current || g.nodes.length === 0) return;
    const nodeLabel = (n: LinkNode) => {
      const who = n.holder || n.name;
      const id = n.label || n.id;
      return who && n.kind !== 'case' ? `${who}\n${id}` : id;
    };
    const ids = new Set(g.nodes.map(n => n.id));
    const Wb = box.current.clientWidth, Hb = box.current.clientHeight, Wi = Wb, Hi = Hb;
    const seed = full ? null : seedPositions(g, Wi, Hi);
    const cy = cytoscape({
      container: box.current,
      elements: [
        ...g.nodes.map(n => ({ data: { id: n.id, label: nodeLabel(n), kind: n.kind, shared: g.shared.has(n.id) ? 1 : 0, key: g.key.has(n.id) || n.kind === 'case' ? 1 : 0, target: g.targets.has(n.id) ? 1 : 0 }, classes: g.targets.has(n.id) ? 'tgt' : '', ...(seed?.get(n.id) ? { position: { ...seed.get(n.id)! } } : {}) })),
        ...g.edges.filter(e => ids.has(e.source) && ids.has(e.target)).map((e, i) => ({
          data: { id: 'e' + i, source: e.source, target: e.target, label: full || e.kind === 'MATCH' || (e.kind !== 'CALL' && e.kind !== 'TXN') || (e.kind === 'CALL' && (e.weight || 0) < 50) ? '' : e.label || '', kind: e.kind || '', w: Math.max(1.5, Math.min(7, 1 + Math.log2((e.weight || 1) + 1) * 0.7)), cites: e.citations || [] },
        })),
      ],
      style: [
        { selector: 'node', style: { label: 'data(label)', 'font-size': full ? 11 : 12, 'text-valign': 'bottom', 'text-margin-y': 4, 'text-wrap': 'wrap', 'text-max-width': full ? '130px' : '175px', 'text-background-color': '#fff', 'text-background-opacity': 0.8, 'text-background-padding': '1px', width: 30, height: 30, color: '#17202e', 'border-width': 2, 'border-color': '#fff', 'min-zoomed-font-size': full ? 9 : 0 } },
        ...Object.entries(STYLE).map(([k, s]) => ({ selector: `node[kind = "${k}"]`, style: { shape: s.shape, 'background-color': s.color } })),
        ...(full ? [{ selector: 'node[key = 0]', style: { 'text-opacity': 0 } }] : []),
        { selector: 'node.tgt', style: { width: 48, height: 48, 'font-size': 13, 'font-weight': 700, 'border-color': '#0b1f3a', 'border-width': 3 } },
        { selector: 'node[kind = "case"]', style: { width: 120, height: 36, shape: 'round-rectangle', 'background-color': '#fff1dc', 'border-color': ORANGE, 'border-width': 3, 'border-style': 'dashed', 'text-valign': 'center', 'text-margin-y': 0, 'text-background-opacity': 0, 'font-weight': 700, 'font-size': 11.5, 'text-max-width': '116px', color: '#7a3b00' } },
        { selector: 'node[shared = 1][kind != "case"]', style: { 'border-color': ORANGE, 'border-width': 5, 'underlay-color': ORANGE, 'underlay-opacity': 0.25, 'underlay-padding': 7, width: 38, height: 38 } },
        { selector: 'edge', style: { width: 'data(w)', 'line-color': '#b3bccb', 'curve-style': 'bezier', label: 'data(label)', 'font-size': 10, color: '#3b475b', 'text-background-color': '#fff', 'text-background-opacity': 0.9, 'text-background-padding': '2px', 'min-zoomed-font-size': 8 } },
        { selector: 'edge[kind = "TXN"]', style: { 'line-color': '#7fb99a', 'target-arrow-shape': 'triangle', 'target-arrow-color': '#7fb99a', 'arrow-scale': 0.9 } },
        { selector: 'edge[kind = "USES_IMEI"], edge[kind = "USES_IP"]', style: { 'line-color': '#d9b98a', 'line-style': 'dotted' } },
        { selector: 'edge[kind = "MATCH"]', style: { 'line-color': ORANGE, 'line-style': 'dashed', width: 3.5, 'target-arrow-shape': 'triangle', 'target-arrow-color': ORANGE, 'line-dash-pattern': [8, 5] } },
        { selector: 'edge:selected', style: { 'line-color': '#0b1f3a', width: 5 } },
        { selector: 'node:selected', style: { 'border-color': '#0b1f3a', 'border-width': 5 } },
      ] as cytoscape.StylesheetStyle[],
      layout: full
        ? { name: 'cose', animate: false, padding: 20, nodeRepulsion: () => 9000, idealEdgeLength: () => 60, nodeOverlap: 20, gravity: 0.6, numIter: 1200, randomize: true, componentSpacing: 60 } as cytoscape.LayoutOptions
        : { name: 'preset', padding: 24 } as cytoscape.LayoutOptions,
    });
    cy.fit(undefined, 20);
    if (full) { const z = cy.zoom(); if (z > 1.2) cy.zoom(1.2), cy.center(); }
    cy.on('tap', 'edge', ev => { const d = ev.target.data(); setSel({ title: d.kind === 'MATCH' ? `${cy.getElementById(d.source).data('label').replace('\n', ' · ')} → ${cy.getElementById(d.target).data('label')}` : d.label || `${d.source} → ${d.target}`, cites: d.cites }); });
    cy.on('tap', 'node', ev => {
      const d = ev.target.data();
      const cites = g.edges.filter(e => e.source === d.id || e.target === d.id).flatMap(e => e.citations || []);
      setSel({ title: String(d.label).replace('\n', ' · '), cites });
    });
    return () => cy.destroy();
  }, [g, full, boxH]);

  const MatchNote = ({ m }: { m: LinkMatch }) => m.kind.toLowerCase() === 'name' ? <span className="chip-weak">{t('name_weak')}</span> : null;

  return (
    <div className="page">
      {error && <ErrorBox error={error} onRetry={reload} />}
      {loading && !data && <Spinner label={t('loading')} />}
      {data && g && (
        <>
          <div className="banners compact">
            {data.matches.map((m, i) => (
              <div className="banner" key={i}>
                <span>⚠</span>
                <span>{t('match_label', { kind: t(matchKind(m)), case: caseId_(m) })}: <code>{m.value}</code> <MatchNote m={m} /></span>
                <span className="spacer" />
                {m.citations?.[0] && <button className="btn btn-sm" onClick={() => openSource(m.citations![0])}>{t('source_row')}</button>}
              </div>))}
          </div>
          <div className="viz-split">
            <div>
              <div className="legend" style={{ marginBottom: 8 }}>
                <b>{t('legend')}:</b>
                {Object.entries(STYLE).map(([k, s]) => <span key={k}><i style={{ background: s.color, borderColor: k === 'case' ? ORANGE : s.color, borderStyle: k === 'case' ? 'dashed' : 'solid', borderRadius: s.shape === 'ellipse' ? '50%' : s.shape === 'diamond' ? 0 : 2, transform: s.shape === 'diamond' ? 'rotate(45deg) scale(.8)' : s.shape === 'hexagon' ? 'scale(.9)' : undefined }} />{t(s.key)}</span>)}
                <span><i style={{ background: '#fff', borderColor: ORANGE, borderRadius: '50%', boxShadow: `0 0 0 3px ${ORANGE}44` }} />{t('shared_id')}</span>
                <span className="spacer" style={{ flex: 1 }} />
                <span className="muted small">{g.nodes.filter(n => n.kind !== 'case').length} / {data.nodes.length} {t('nodes_shown')}</span>
                <button className={'btn btn-sm' + (full ? '' : ' btn-primary')} onClick={() => { setSel(null); setFull(f => !f); }}>{full ? t('focus_view') : t('full_network')}</button>
              </div>
              {g.nodes.length === 0 ? <Empty>{t('none')}</Empty> : <div ref={box} className="svg-box" style={{ height: boxH, overflow: 'hidden' }} />}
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
                    <tr key={i}><td><b>{t(matchKind(m))}</b><br /><code>{m.value}</code><div><MatchNote m={m} /></div></td><td>{caseId_(m)}</td></tr>))}</tbody></table>)}
              </div>
            </div>
          </div>
        </>)}
    </div>
  );
}
