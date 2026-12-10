import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Empty, ErrorBox, Spinner, useToast } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { LinksResponse, TowerPoint } from '../types';
import { fmtDT } from '../util';

const W = 640, H = 460, PAD = 44;

export default function TowersTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n(); const toast = useToast();
  const [numbers, setNumbers] = useState<string[]>([]);
  const [num, setNum] = useState('');
  const [pts, setPts] = useState<TowerPoint[] | null>(null);
  const [loading, setLoading] = useState(false); const [err, setErr] = useState<Error | null>(null);
  const [hi, setHi] = useState<number | null>(null);
  const [pin, setPin] = useState<number | null>(null);
  const [day, setDay] = useState('');
  const act = hi ?? pin;

  useEffect(() => {
    api.get<LinksResponse>(`/cases/${caseId}/links`).then(l => setNumbers(l.nodes.filter(n => n.kind === 'phone').map(n => n.label || n.id))).catch(() => undefined);
  }, [caseId]);

  const load = async (n: string) => {
    if (!n) return;
    setLoading(true); setErr(null);
    try { const r = await api.get<TowerPoint[]>(`/cases/${caseId}/towers?number=${encodeURIComponent(n)}`); const sorted = [...r].sort((a, b) => a.ts.localeCompare(b.ts)); const cnt = new Map<string, number>(); sorted.forEach(p => cnt.set(p.ts.slice(0, 10), (cnt.get(p.ts.slice(0, 10)) || 0) + 1)); setDay([...cnt.keys()].sort()[0] || ''); setPin(null); setPts(sorted); }
    catch (e) { setErr(e as Error); toast.error(e); } finally { setLoading(false); }
  };

  const geo = useMemo(() => {
    if (!pts || pts.length === 0) return null;
    const lat0 = pts.reduce((s, p) => s + p.lat, 0) / pts.length;
    const k = Math.cos((lat0 * Math.PI) / 180);
    const xs = pts.map(p => p.lon * k), ys = pts.map(p => p.lat);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const span = Math.max(maxX - minX, maxY - minY, 1e-4);
    const sc = (Math.min(W, H) - 2 * PAD) / span;
    const ox = (W - (maxX - minX) * sc) / 2, oy = (H - (maxY - minY) * sc) / 2;
    const days = [...new Set(pts.map(p => p.ts.slice(0, 10)))];
    const xy = pts.map((_, i) => ({ x: ox + (xs[i] - minX) * sc, y: H - (oy + (ys[i] - minY) * sc) }));
    const gm = new Map<string, { key: string; idx: number[] }>();
    pts.forEach((p, i) => { const k = `${p.lat.toFixed(5)},${p.lon.toFixed(5)}`; if (!gm.has(k)) gm.set(k, { key: k, idx: [] }); gm.get(k)!.idx.push(i); });
    return { days, xy, groups: [...gm.values()] };
  }, [pts]);
  const vis = useMemo(() => (pts || []).map((_p, i) => i).filter(i => !day || pts![i].ts.slice(0, 10) === day), [pts, day]);
  const rank = (i: number) => vis.indexOf(i) + 1;

  return (
    <div className="page">
      <div className="toolbar">
        <b>{t('pick_number')}:</b>
        <input type="text" list="nums" style={{ width: 220 }} value={num} onChange={e => setNum(e.target.value)} placeholder={t('enter_number')} onKeyDown={e => e.key === 'Enter' && load(num)} />
        <datalist id="nums">{numbers.map(n => <option key={n} value={n} />)}</datalist>
        <button className="btn btn-primary" onClick={() => load(num)} disabled={!num || loading}>{t('show')}</button>
        {numbers.slice(0, 4).map(n => <button key={n} className="btn btn-sm" onClick={() => { setNum(n); load(n); }}>{n}</button>)}
        {geo && <label className="row"><b>{t('day')}:</b><select value={day} onChange={e => { setDay(e.target.value); setPin(null); }}><option value="">{t('all_days')}</option>{geo.days.map(d => <option key={d} value={d}>{d} ({pts!.filter(p => p.ts.startsWith(d)).length})</option>)}</select></label>}
        <span className="spacer" /><span className="muted small">{t('seq_hint')} · {t('towers_note')}</span>
      </div>
      {err && <ErrorBox error={err as never} />}
      {loading && <Spinner label={t('loading')} />}
      {!pts && !loading && <Empty>{t('enter_number')}</Empty>}
      {pts && pts.length === 0 && <Empty>{t('none')}</Empty>}
      {pts && geo && pts.length > 0 && (
        <div className="viz-split" style={{ gridTemplateColumns: `${W + 2}px 1fr` }}>
          <div className="svg-box">
            <svg width={W} height={H} style={{ display: 'block', background: '#f8fafd' }}>
              {[1, 2, 3].map(i => <line key={'h' + i} x1={0} x2={W} y1={(H / 4) * i} y2={(H / 4) * i} stroke="#e3e8f0" />)}
              {[1, 2, 3].map(i => <line key={'v' + i} y1={0} y2={H} x1={(W / 4) * i} x2={(W / 4) * i} stroke="#e3e8f0" />)}
              <defs><marker id="tarr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,1 L9,5 L0,9 z" fill="#1b6fb8" /></marker></defs>
              {day && vis.slice(1).map((vi, k) => {
                const a = geo.xy[vis[k]], p = geo.xy[vi]; const dx = p.x - a.x, dy = p.y - a.y, len = Math.hypot(dx, dy);
                if (len < 1) return null;
                const ux = dx / len, uy = dy / len, r = 9;
                return <line key={vi} x1={a.x + ux * r} y1={a.y + uy * r} x2={p.x - ux * (r + 2)} y2={p.y - uy * (r + 2)} stroke="#1b6fb8" strokeWidth="2.6" strokeOpacity=".8" markerEnd="url(#tarr)" />;
              })}
              {geo.groups.map(g => {
                const p = geo.xy[g.idx[0]]; const gv = g.idx.filter(i => vis.includes(i));
                const faint = gv.length === 0;
                const on = act != null && gv.includes(act);
                const first = day && gv.includes(vis[0]), last = day && gv.includes(vis[vis.length - 1]) && vis.length > 1;
                const rad = on ? 9 : faint ? 4.5 : 6.5 + Math.min(3, Math.log2(gv.length));
                const seq = gv.length > 12 ? gv.slice(0, 12).map(rank).join(' · ') + ' …' : gv.map(rank).join(' · ');
                const lead = gv[0] ?? g.idx[0];
                return (
                  <g key={g.key} onMouseEnter={() => setHi(lead)} onMouseLeave={() => setHi(null)} onClick={() => { setPin(lead); const c = pts[lead].citation; if (c) openSource(c); }} style={{ cursor: 'pointer' }}>
                    <circle cx={p.x} cy={p.y} r={rad + 5} fill="transparent" />
                    <circle cx={p.x} cy={p.y} r={rad} fill={faint ? '#9aa6bb' : '#1b6fb8'} fillOpacity={faint ? 0.45 : 1} stroke={first ? '#17703f' : last ? '#b3261e' : '#fff'} strokeWidth={first || last ? 3 : 2} />
                    {(first || last) && <text x={p.x} y={p.y - rad - 6} textAnchor="middle" fontSize="11.5" fontWeight="800" fill={first ? '#17703f' : '#b3261e'} stroke="#f8fafd" strokeWidth="3" paintOrder="stroke">{first && last ? '' : first ? t('start') : t('end')}</text>}
                    <title>{pts[lead].tower_addr || pts[lead].cell_id} · {(faint ? g.idx : gv).map(i => fmtDT(pts[i].ts)).join(', ')}</title>
                    {on && (
                      <g pointerEvents="none">
                        <rect x={p.x - 8 - seq.length * 3.6} y={p.y + rad + 4} width={16 + seq.length * 7.2} height={22} rx={6} fill="#0b1f3a" />
                        <text x={p.x} y={p.y + rad + 19} textAnchor="middle" fontSize="12" fontWeight="800" fill="#fff">#{seq}</text>
                      </g>)}
                  </g>);
              })}
              <text x={W - 10} y={H - 10} textAnchor="end" fontSize="11" fill="#66728a">N ↑</text>
            </svg>
          </div>
          <div className="card table-wrap" style={{ maxHeight: 'calc(100vh - 250px)' }}>
            <table className="tbl"><thead><tr><th>#</th><th>{t('time')}</th><th>{t('tower')}</th></tr></thead>
              <tbody>{pts.map((p, i) => vis.includes(i) && (
                <tr key={i} className={p.citation ? 'clickable' : ''} style={act === i ? { background: '#fdf1e0' } : undefined} onMouseEnter={() => setHi(i)} onMouseLeave={() => setHi(null)} onClick={() => p.citation && openSource(p.citation)}>
                  <td><span style={{ background: '#1b6fb8', color: '#fff', borderRadius: 10, padding: '0 7px', fontWeight: 700, fontSize: 12 }}>{rank(i)}</span></td>
                  <td style={{ whiteSpace: 'nowrap' }}>{fmtDT(p.ts)}</td><td>{p.tower_addr || p.cell_id}<div className="muted small">{p.cell_id} · {p.lat.toFixed(4)}, {p.lon.toFixed(4)}</div></td></tr>))}</tbody></table>
          </div>
        </div>)}
    </div>
  );
}
