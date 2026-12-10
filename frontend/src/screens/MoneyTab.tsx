import { useMemo, useState } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Empty, ErrorBox, Spinner, useLoad } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { Citation, MoneyEdge, MoneyNode, MoneyTrail } from '../types';
import { fmtDT, inr } from '../util';

const NW = 180, GAP = 172, PADX = 24, PADY = 24, VGAP = 44;

interface Placed extends MoneyNode { x: number; y: number; h: number; layer: number }
type E = MoneyEdge & { _i: number };

function layout(trail: MoneyTrail) {
  const nodes = new Map(trail.nodes.map(n => [n.id, n]));
  const edges: E[] = trail.edges.filter(e => nodes.has(e.source) && nodes.has(e.target)).map((e, i) => ({ ...e, _i: i }));
  // layers: explicit, else longest path from roots
  const layer = new Map<string, number>();
  const hasAll = trail.nodes.every(n => typeof n.layer === 'number');
  if (hasAll) trail.nodes.forEach(n => layer.set(n.id, n.layer as number));
  else {
    trail.nodes.forEach(n => layer.set(n.id, 0));
    for (let it = 0; it < trail.nodes.length + 1; it++) {
      let ch = false;
      for (const e of edges) { const l = (layer.get(e.source) || 0) + 1; if (l > (layer.get(e.target) || 0) && l <= trail.nodes.length) { layer.set(e.target, l); ch = true; } }
      if (!ch) break;
    }
  }
  const nOut = new Map<string, number>(), nIn = new Map<string, number>();
  edges.forEach(e => { nOut.set(e.source, (nOut.get(e.source) || 0) + 1); nIn.set(e.target, (nIn.get(e.target) || 0) + 1); });
  const cols = new Map<number, Placed[]>();
  for (const n of trail.nodes) {
    const h = Math.min(260, Math.max(78, 20 * Math.max(nOut.get(n.id) || 0, nIn.get(n.id) || 0) + 28));
    const p: Placed = { ...n, x: 0, y: 0, h, layer: layer.get(n.id) || 0 };
    if (!cols.has(p.layer)) cols.set(p.layer, []);
    cols.get(p.layer)!.push(p);
  }
  const colH = [...cols.values()].map(c => c.reduce((s, n) => s + n.h, 0) + VGAP * (c.length - 1));
  const maxH = Math.max(0, ...colH);
  const placed = new Map<string, Placed>();
  for (const [l, arr] of cols) {
    const hh = arr.reduce((s, n) => s + n.h, 0) + VGAP * (arr.length - 1);
    let y = PADY + (maxH - hh) / 2;
    for (const n of arr) { n.x = PADX + l * (NW + GAP); n.y = y; y += n.h + VGAP; placed.set(n.id, n); }
  }
  // edge slots
  const outs = new Map<string, E[]>(), ins = new Map<string, E[]>();
  edges.forEach(e => { (outs.get(e.source) ?? outs.set(e.source, []).get(e.source)!).push(e); (ins.get(e.target) ?? ins.set(e.target, []).get(e.target)!).push(e); });
  const ts = (e: E) => (e.ts ? new Date(e.ts).getTime() : e._i);
  const y1 = new Map<number, number>(), y2 = new Map<number, number>();
  outs.forEach((arr, id) => { const n = placed.get(id)!; arr.sort((a, b) => placed.get(a.target)!.y - placed.get(b.target)!.y || ts(a) - ts(b)); arr.forEach((e, i) => y1.set(e._i, n.y + (n.h * (i + 1)) / (arr.length + 1))); });
  ins.forEach((arr, id) => { const n = placed.get(id)!; arr.sort((a, b) => placed.get(a.source)!.y - placed.get(b.source)!.y || ts(a) - ts(b)); arr.forEach((e, i) => y2.set(e._i, n.y + (n.h * (i + 1)) / (arr.length + 1))); });
  const maxL = Math.max(0, ...[...placed.values()].map(p => p.layer));
  return { placed, edges, y1, y2, maxL, width: PADX * 2 + (maxL + 1) * NW + maxL * GAP, height: PADY * 2 + maxH };
}

const trunc = (s: string | undefined, n: number) => (s && s.length > n ? s.slice(0, n - 1) + '…' : s || '');

export default function MoneyTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n();
  const [account, setAccount] = useState('');
  const all = useLoad(() => api.get<MoneyTrail>(`/cases/${caseId}/money-trail`), [caseId]);
  const sel = useLoad(() => account ? api.get<MoneyTrail>(`/cases/${caseId}/money-trail?account=${encodeURIComponent(account)}`) : Promise.resolve(null), [caseId, account]);
  const trail = account ? sel.data : all.data;
  const options = (all.data?.nodes || []).filter(n => !n.cash_out);
  const L = useMemo(() => (trail ? layout(trail) : null), [trail]);
  const err = all.error || sel.error; const loading = all.loading || sel.loading;
  const total = L ? L.edges.filter(e => (L.placed.get(e.source)?.layer || 0) === 0).reduce((s, e) => s + Number(e.amount), 0) : 0;
  const cite = (e: MoneyEdge): Citation | undefined => e.citation || e.citations?.[0];

  return (
    <div className="page">
      <div className="toolbar">
        <label className="row"><b>{t('start_account')}:</b>
          <select style={{ width: 340 }} value={account} onChange={e => setAccount(e.target.value)}>
            <option value="">{t('all_accounts')}</option>
            {options.map(n => <option key={n.id} value={n.account || n.id}>{n.holder} · {n.bank} · {n.account || n.id}</option>)}
          </select></label>
        <span className="spacer" />
        {L && <span><b>{t('transfers')}:</b> {L.edges.length} &nbsp; <b>{t('total_moved')}:</b> {inr(total)}</span>}
      </div>
      <div className="note" style={{ marginBottom: 10 }}>{t('money_hint')}</div>
      {err && <ErrorBox error={err} onRetry={() => { all.reload(); sel.reload(); }} />}
      {loading && !trail && <Spinner label={t('loading')} />}
      {trail && L && L.placed.size === 0 && <Empty>{t('none')}</Empty>}
      {trail && L && L.placed.size > 0 && (
        <div className="svg-box">
          <svg width={L.width} height={L.height} role="img" aria-label={t('money_title')} style={{ display: 'block' }}>
            <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#5a667c" /></marker></defs>
            {Array.from({ length: L.maxL + 1 }, (_, l) => (
              <text key={l} x={PADX + l * (NW + GAP) + NW / 2} y={14} textAnchor="middle" fontSize="12" fontWeight="700" fill="#66728a">
                {l === 0 ? t('layer_victim') : l === L.maxL && L.maxL > 1 ? t('layer_cash') : `${t('layer_n')} ${l}`}
              </text>))}
            {L.edges.map(e => {
              const s = L.placed.get(e.source)!, d = L.placed.get(e.target)!;
              const x1 = s.x + NW, x2 = d.x, ya = L.y1.get(e._i)!, yb = L.y2.get(e._i)!, dx = (x2 - x1) * 0.5;
              const label = `${inr(e.amount)}${e.delay_min != null ? ' · +' + e.delay_min + ' min' : ''}`;
              const w = label.length * 6.6 + 12, mx = (x1 + x2) / 2, my = (ya + yb) / 2;
              const c = cite(e);
              return (
                <g key={e._i} className="medge" style={{ cursor: c ? 'pointer' : 'default' }} tabIndex={c ? 0 : -1} role="button"
                  aria-label={label} onClick={() => c && openSource(c)} onKeyDown={ev => { if (c && (ev.key === 'Enter' || ev.key === ' ')) openSource(c); }}>
                  <title>{label}{e.ts ? ' · ' + fmtDT(e.ts) : ''}{e.mode ? ' · ' + e.mode : ''}</title>
                  <path d={`M${x1},${ya} C${x1 + dx},${ya} ${x2 - dx},${yb} ${x2},${yb}`} fill="none" stroke="#7b88a0" strokeWidth="2" markerEnd="url(#arr)" />
                  <path d={`M${x1},${ya} C${x1 + dx},${ya} ${x2 - dx},${yb} ${x2},${yb}`} fill="none" stroke="transparent" strokeWidth="14" />
                  <rect x={mx - w / 2} y={my - 9} width={w} height={17} rx={4} fill="#fff" stroke="#c9d1de" />
                  <text x={mx} y={my + 4} textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#9a5504">{label}</text>
                </g>);
            })}
            {[...L.placed.values()].map(n => {
              const first = n.layer === 0, last = n.layer === L.maxL && L.maxL > 0;
              const stroke = first ? '#b3261e' : last ? '#c8710a' : '#274b7a';
              return (
                <g key={n.id}>
                  <rect x={n.x} y={n.y} width={NW} height={n.h} rx={8} fill={first ? '#fdeeed' : last ? '#fdf1e0' : '#eaf0fa'} stroke={stroke} strokeWidth="2.2" />
                  <text x={n.x + 10} y={n.y + n.h / 2 - 10} fontSize="14" fontWeight="800" fill="#0b1f3a">{trunc(n.holder, 22)}</text>
                  <text x={n.x + 10} y={n.y + n.h / 2 + 6} fontSize="12" fill="#3b475b">{trunc(n.bank, 26)}</text>
                  <text x={n.x + 10} y={n.y + n.h / 2 + 21} fontSize="11.5" fill="#66728a" fontFamily="ui-monospace, monospace">{trunc(n.account || n.id, 24)}</text>
                  <title>{n.holder} · {n.bank} · {n.account}</title>
                </g>);
            })}
          </svg>
        </div>)}
    </div>
  );
}
