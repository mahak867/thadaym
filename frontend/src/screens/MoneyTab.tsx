import { useMemo, useState } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Drawer, Empty, ErrorBox, Spinner, useLoad } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { Citation, MoneyEdge, MoneyNode, MoneyTrail } from '../types';
import { fmtDT, inr } from '../util';

const NW = 184, GAP = 196, PADX = 24, PADY = 30, VGAP = 28;

interface Placed extends MoneyNode { x: number; y: number; h: number; layer: number }
type E = MoneyEdge & { _i: number; n: number; total: number; firstDelay: number | null; parts: MoneyEdge[] };

/** Many parallel transfers between the same two accounts become ONE edge (count, total, first delay, underlying list). */
function aggregate(edges: MoneyEdge[]): MoneyEdge[] {
  const m = new Map<string, MoneyEdge[]>();
  edges.forEach(e => { const k = e.source + '\u0001' + e.target; (m.get(k) ?? m.set(k, []).get(k)!).push(e); });
  return [...m.values()].map(parts => {
    parts.sort((a, b) => (a.ts || '').localeCompare(b.ts || ''));
    const delays = parts.map(p => p.delay_min).filter((d): d is number => d != null);
    return { ...parts[0], amount: parts.reduce((s, p) => s + Number(p.amount), 0), delay_min: delays.length ? Math.min(...delays) : null, parts } as MoneyEdge & { parts: MoneyEdge[] };
  });
}

/** Minutes -> "42 min" / "5.3 h" / "15.4 days". */
function fmtDelay(min: number, u: { m: string; h: string; d: string }): string {
  if (min < 90) return `${Math.round(min * 10) / 10} ${u.m}`;
  if (min < 48 * 60) return `${(min / 60).toFixed(1)} ${u.h}`;
  return `${(min / 1440).toFixed(1)} ${u.d}`;
}

function layout(trail: MoneyTrail) {
  const nodes = new Map(trail.nodes.map(n => [n.id, n]));
  const edges: E[] = aggregate(trail.edges.filter(e => nodes.has(e.source) && nodes.has(e.target))).map((e, i) => {
    const parts = (e as unknown as { parts: MoneyEdge[] }).parts;
    return { ...e, _i: i, n: parts.length, total: Number(e.amount), firstDelay: e.delay_min ?? null, parts };
  });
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
    const h = Math.min(200, Math.max(78, 22 * Math.max(nOut.get(n.id) || 0, nIn.get(n.id) || 0) + 36));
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
  const [open, setOpen] = useState<E | null>(null);
  const all = useLoad(() => api.get<MoneyTrail>(`/cases/${caseId}/money-trail`), [caseId]);
  const sel = useLoad(() => account ? api.get<MoneyTrail>(`/cases/${caseId}/money-trail?account=${encodeURIComponent(account)}`) : Promise.resolve(null), [caseId, account]);
  const trail = account ? sel.data : all.data;
  const options = (all.data?.nodes || []).filter(n => !n.cash_out);
  const L = useMemo(() => (trail ? layout(trail) : null), [trail]);
  const err = all.error || sel.error; const loading = all.loading || sel.loading;
  // money leaving the victim account: transfers to other accounts vs the victim's own cash withdrawals
  const first = L ? L.edges.filter(e => (L.placed.get(e.source)?.layer || 0) === 0) : [];
  const sentByVictim = trail?.summary?.first_layer_total != null ? Number(trail.summary.first_layer_total) : first.filter(e => !L!.placed.get(e.target)?.cash_out).reduce((s, e) => s + e.total, 0);
  const cashByVictim = trail?.summary?.first_layer_cash != null ? Number(trail.summary.first_layer_cash) : first.filter(e => L!.placed.get(e.target)?.cash_out).reduce((s, e) => s + e.total, 0);
  const rawCount = trail ? trail.edges.length : 0;
  const units = { m: t('mins'), h: t('hrs'), d: t('days_u') };
  const edgeLabel = (e: E) => e.n > 1 ? `${t('n_transfers', { n: e.n })} · ${inr(e.total)}` : `${inr(e.total)}${e.firstDelay != null ? ' · +' + fmtDelay(e.firstDelay, units) : ''}`;
  const edgeSub = (e: E) => (e.n > 1 && e.firstDelay != null ? t('first_plus', { d: fmtDelay(e.firstDelay, units) }) : '');
  const onEdge = (e: E) => { if (e.n > 1) setOpen(e); else { const c = cite(e); if (c) openSource(c); } };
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
        {L && <span><b>{t('transfers')}:</b> {rawCount} &nbsp; <b>{t('sent_by_victim')}:</b> {inr(sentByVictim)}{cashByVictim > 0 && <> &nbsp; <b>{t('cash_by_victim')}:</b> {inr(cashByVictim)}</>}</span>}
      </div>
      <div className="note" style={{ marginBottom: 10 }}>{t('money_hint')}</div>
      {err && <ErrorBox error={err} onRetry={() => { all.reload(); sel.reload(); }} />}
      {loading && !trail && <Spinner label={t('loading')} />}
      {trail && L && L.placed.size === 0 && <Empty>{t('none')}</Empty>}
      {trail && L && L.placed.size > 0 && (
        <div className="svg-box">
          <svg width={L.width} height={L.height} role="img" aria-label={t('money_title')} style={{ display: 'block' }}>
            <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#5a667c" /></marker></defs>
            {Array.from({ length: L.maxL + 1 }, (_, l) => (
              <text key={l} x={PADX + l * (NW + GAP) + NW / 2} y={14} textAnchor="middle" fontSize="12" fontWeight="700" fill="#66728a">
                {l === 0 ? t('layer_victim') : l === L.maxL && L.maxL > 1 && [...L.placed.values()].filter(n => n.layer === l).every(n => n.cash_out) ? t('layer_cash') : `${t('layer_n')} ${l}`}
              </text>))}
            {(() => { const taken: { x: number; y: number; w: number; h: number }[] = []; return L.edges.map(e => {
              const s = L.placed.get(e.source)!, d = L.placed.get(e.target)!;
              const x1 = s.x + NW, x2 = d.x, ya = L.y1.get(e._i)!, yb = L.y2.get(e._i)!, dx = (x2 - x1) * 0.5;
              const label = edgeLabel(e), sub = edgeSub(e);
              const w = Math.max(label.length, sub.length) * 7.3 + 16, hh = sub ? 31 : 18, mx = (x1 + x2) / 2;
              let my = (ya + yb) / 2;
              for (let k = 0; k < 6 && taken.some(q => Math.abs(q.x - mx) < (q.w + w) / 2 && Math.abs(q.y - my) < (q.h + hh) / 2 + 2); k++) my += hh + 3;
              taken.push({ x: mx, y: my, w, h: hh });
              const sw = Math.max(1.6, Math.min(9, 1 + Math.sqrt(e.total / 100000) * 0.9));
              const path = `M${x1},${ya} C${x1 + dx},${ya} ${x2 - dx},${yb} ${x2},${yb}`;
              return (
                <g key={e._i} className="medge" style={{ cursor: 'pointer' }} tabIndex={0} role="button"
                  aria-label={label} onClick={() => onEdge(e)} onKeyDown={ev => { if (ev.key === 'Enter' || ev.key === ' ') onEdge(e); }}>
                  <title>{label}{e.ts && e.n === 1 ? ' · ' + fmtDT(e.ts) : ''}{e.mode && e.n === 1 ? ' · ' + e.mode : ''}</title>
                  <path d={path} fill="none" stroke={open === e ? '#c8710a' : '#8b97ad'} strokeOpacity=".85" strokeWidth={sw} markerEnd="url(#arr)" />
                  <path d={path} fill="none" stroke="transparent" strokeWidth="16" />
                  <rect x={mx - w / 2} y={my - hh / 2} width={w} height={hh} rx={5} fill="#fff" stroke="#c9d1de" />
                  <text x={mx} y={my + (sub ? -3 : 4)} textAnchor="middle" fontSize="12" fontWeight="700" fill="#9a5504">{label}</text>
                  {sub && <text x={mx} y={my + 11} textAnchor="middle" fontSize="11" fill="#66728a">{sub}</text>}
                </g>);
            }); })()}
            {[...L.placed.values()].map(n => {
              const first = n.layer === 0, last = n.layer === L.maxL && L.maxL > 0;
              const stroke = first ? '#b3261e' : last ? '#c8710a' : '#274b7a';
              return (
                <g key={n.id}>
                  <rect x={n.x} y={n.y} width={NW} height={n.h} rx={8} fill={first ? '#fdeeed' : last ? '#fdf1e0' : '#eaf0fa'} stroke={stroke} strokeWidth="2.2" />
                  {n.cash_out ? (
                    <>
                      <text x={n.x + 10} y={n.y + n.h / 2 - 4} fontSize="14" fontWeight="800" fill="#7a3b00">{t('layer_cash')}</text>
                      <text x={n.x + 10} y={n.y + n.h / 2 + 14} fontSize="11.5" fill="#66728a" fontFamily="ui-monospace, monospace">{t('from_acct')} {trunc(n.bank, 16)}</text>
                    </>
                  ) : (
                    <>
                      <text x={n.x + 10} y={n.y + n.h / 2 - 10} fontSize="12.5" fontWeight="800" fill="#0b1f3a">{trunc(n.holder || t('no_stmt'), 20)}</text>
                      <text x={n.x + 10} y={n.y + n.h / 2 + 6} fontSize="12" fill="#3b475b">{trunc(n.bank || '', 24)}</text>
                      <text x={n.x + 10} y={n.y + n.h / 2 + 21} fontSize="11.5" fill="#66728a" fontFamily="ui-monospace, monospace">{trunc(n.account || n.id, 22)}</text>
                    </>)}
                  <title>{n.holder} · {n.bank} · {n.account}</title>
                </g>);
            })}
          </svg>
        </div>)}
      {open && L && (
        <Drawer wide onClose={() => setOpen(null)} title={`${L.placed.get(open.source)?.holder || open.source} → ${L.placed.get(open.target)?.cash_out ? t('layer_cash') : L.placed.get(open.target)?.holder || open.target}`}>
          <div className="muted" style={{ marginBottom: 8 }}><b>{edgeLabel(open)}</b> · {t('transfers_list')}</div>
          <table className="tbl"><thead><tr><th>#</th><th>{t('time')}</th><th style={{ textAlign: 'right' }}>₹</th><th></th><th></th></tr></thead>
            <tbody>{open.parts.map((p, i) => { const c = cite(p); return (
              <tr key={i}><td>{i + 1}</td><td style={{ whiteSpace: 'nowrap' }}>{fmtDT(p.ts)}</td><td style={{ textAlign: 'right', fontWeight: 700 }}>{inr(p.amount)}</td>
                <td className="small muted">{p.mode || ''}{p.delay_min != null ? ' · +' + fmtDelay(p.delay_min, units) : ''}</td>
                <td>{c && <button className="btn btn-sm" onClick={() => openSource(c)}>{t('source_row')} · {c.file.split('/').pop()}:{c.row_no ?? c.row_id}</button>}</td></tr>); })}</tbody></table>
        </Drawer>)}
    </div>
  );
}
