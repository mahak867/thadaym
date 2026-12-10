import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Empty, ErrorBox, Spinner, useToast } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { LinksResponse, TowerPoint } from '../types';
import { fmtDT } from '../util';

const DAY_COLORS = ['#1b6fb8', '#c8710a', '#17703f', '#7a3fa0', '#b3261e', '#0f766e'];
const W = 640, H = 460, PAD = 44;

export default function TowersTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n(); const toast = useToast();
  const [numbers, setNumbers] = useState<string[]>([]);
  const [num, setNum] = useState('');
  const [pts, setPts] = useState<TowerPoint[] | null>(null);
  const [loading, setLoading] = useState(false); const [err, setErr] = useState<Error | null>(null);
  const [hi, setHi] = useState<number | null>(null);

  useEffect(() => {
    api.get<LinksResponse>(`/cases/${caseId}/links`).then(l => setNumbers(l.nodes.filter(n => n.kind === 'phone').map(n => n.label || n.id))).catch(() => undefined);
  }, [caseId]);

  const load = async (n: string) => {
    if (!n) return;
    setLoading(true); setErr(null);
    try { const r = await api.get<TowerPoint[]>(`/cases/${caseId}/towers?number=${encodeURIComponent(n)}`); setPts([...r].sort((a, b) => a.ts.localeCompare(b.ts))); }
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
  const dayColor = (ts: string) => DAY_COLORS[(geo?.days.indexOf(ts.slice(0, 10)) ?? 0) % DAY_COLORS.length];

  return (
    <div className="page">
      <div className="toolbar">
        <b>{t('pick_number')}:</b>
        <input type="text" list="nums" style={{ width: 220 }} value={num} onChange={e => setNum(e.target.value)} placeholder={t('enter_number')} onKeyDown={e => e.key === 'Enter' && load(num)} />
        <datalist id="nums">{numbers.map(n => <option key={n} value={n} />)}</datalist>
        <button className="btn btn-primary" onClick={() => load(num)} disabled={!num || loading}>{t('show')}</button>
        {numbers.slice(0, 4).map(n => <button key={n} className="btn btn-sm" onClick={() => { setNum(n); load(n); }}>{n}</button>)}
        <span className="spacer" /><span className="muted small">{t('towers_note')}</span>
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
              {geo.xy.slice(1).map((p, i) => {
                const a = geo.xy[i]; const same = a.x === p.x && a.y === p.y;
                return same ? null : <line key={i} x1={a.x} y1={a.y} x2={p.x} y2={p.y} stroke={dayColor(pts[i + 1].ts)} strokeWidth="2.5" strokeOpacity=".8" />;
              })}
              {geo.groups.map(g => {
                const p = geo.xy[g.idx[0]]; const on = hi != null && g.idx.includes(hi);
                const label = g.idx.length > 5 ? g.idx.slice(0, 5).map(i => i + 1).join('·') + '…' : g.idx.map(i => i + 1).join('·');
                const w = Math.max(24, label.length * 7.2 + 12);
                const days = new Set(g.idx.map(i => pts[i].ts.slice(0, 10)));
                return (
                  <g key={g.key} onMouseEnter={() => setHi(g.idx[0])} onMouseLeave={() => setHi(null)} onClick={() => pts[g.idx[0]].citation && openSource(pts[g.idx[0]].citation!)} style={{ cursor: 'pointer' }}>
                    <rect x={p.x - w / 2} y={p.y - (on ? 12 : 10)} width={w} height={on ? 24 : 20} rx={10} fill={days.size > 1 ? '#0b1f3a' : dayColor(pts[g.idx[0]].ts)} stroke="#fff" strokeWidth="2" />
                    <text x={p.x} y={p.y + 4} textAnchor="middle" fontSize="11" fontWeight="800" fill="#fff">{label}</text>
                    <title>{pts[g.idx[0]].tower_addr || pts[g.idx[0]].cell_id} · {g.idx.map(i => fmtDT(pts[i].ts)).join(', ')}</title>
                  </g>);
              })}
              <g transform={`translate(12,${H - 14 - Math.min(geo.days.length, 6) * 18 + 14})`}>
                {(geo.days.length <= 6 ? geo.days : [geo.days[0], geo.days[geo.days.length - 1]]).map((d, i) => <g key={d} transform={`translate(0,${i * 18})`}><circle r="6" cx="6" cy="-4" fill={geo.days.length <= 6 ? DAY_COLORS[i % DAY_COLORS.length] : '#66728a'} /><text x="18" fontSize="12" fill="#3b475b">{d}{geo.days.length > 6 ? (i === 0 ? ' →' : ` (${geo.days.length} days)`) : ''}</text></g>)}
              </g>
              <text x={W - 10} y={H - 10} textAnchor="end" fontSize="11" fill="#66728a">N ↑</text>
            </svg>
          </div>
          <div className="card table-wrap" style={{ maxHeight: 'calc(100vh - 250px)' }}>
            <table className="tbl"><thead><tr><th>#</th><th>{t('time')}</th><th>{t('tower')}</th></tr></thead>
              <tbody>{pts.map((p, i) => (
                <tr key={i} className={p.citation ? 'clickable' : ''} style={hi === i ? { background: '#fdf1e0' } : undefined} onMouseEnter={() => setHi(i)} onMouseLeave={() => setHi(null)} onClick={() => p.citation && openSource(p.citation)}>
                  <td><span style={{ background: dayColor(p.ts), color: '#fff', borderRadius: 10, padding: '0 7px', fontWeight: 700, fontSize: 12 }}>{i + 1}</span></td>
                  <td style={{ whiteSpace: 'nowrap' }}>{fmtDT(p.ts)}</td><td>{p.tower_addr || p.cell_id}<div className="muted small">{p.cell_id} · {p.lat.toFixed(4)}, {p.lon.toFixed(4)}</div></td></tr>))}</tbody></table>
          </div>
        </div>)}
    </div>
  );
}
