/* eslint-disable @typescript-eslint/no-explicit-any */
// Thadayam "Investigation Room" canvas engine.
// Adapted from ai-dev-engine (MIT, Mahak Fahad) — the voxel-isometric agent office, re-themed as a
// Tamil Nadu Police Cyber Crime Wing office. All API-key / provider / WebSocket plumbing of the original
// is removed; the engine is driven only by typed events from ./events (real app activity).
import { toolAgent, toolLabel, type AgentId, type RoomEvent } from './events';

export type RoomLang = 'ta' | 'en';
export interface EngineOpts {
  /** Small variant for the chat side panel: half-resolution canvas, name tags only for active agents. */
  mini?: boolean;
  lang?: RoomLang;
  /** Render static frames and only update while an event is being played. */
  reducedMotion?: boolean;
}

// ── geometry ─────────────────────────────────────────────────────────────────
const LW = 624, LH = 380, GW = 28, GH = 20, OX = 276, OY = 75, WH = 44;
const iso = (x: number, y: number, z?: number): [number, number] => [OX + (x - y) * 12, OY + (x + y) * 6 - (z || 0) * 1.5];
const pick = <T,>(a: T[]): T => a[Math.floor(Math.random() * a.length)];
function shade(h: string, f: number) {
  const n = parseInt(h.slice(1), 16);
  const m = (v: number) => Math.max(0, Math.min(255, Math.round(f < 0 ? v * (1 + f) : v + (255 - v) * f)));
  return '#' + ((1 << 24) | (m(n >> 16) << 16) | (m((n >> 8) & 255) << 8) | m(n & 255)).toString(16).slice(1);
}
function poly(c: CanvasRenderingContext2D, pts: [number, number][], fill: string) {
  c.beginPath(); c.moveTo(pts[0][0], pts[0][1]); for (let i = 1; i < pts.length; i++) c.lineTo(pts[i][0], pts[i][1]); c.closePath(); c.fillStyle = fill; c.fill();
}
function box(c: CanvasRenderingContext2D, x: number, y: number, w: number, d: number, h: number, z: number, top: string, left?: string, right?: string) {
  const A = iso(x, y, z + h), B = iso(x + w, y, z + h), C = iso(x + w, y + d, z + h), D = iso(x, y + d, z + h), Cb = iso(x + w, y + d, z), Db = iso(x, y + d, z), Bb = iso(x + w, y, z);
  poly(c, [D, C, Cb, Db], left || shade(top, -.2)); poly(c, [B, C, Cb, Bb], right || shade(top, -.38)); poly(c, [A, B, C, D], top);
}
const wallY = (c: CanvasRenderingContext2D, x1: number, x2: number, z1: number, z2: number, col: string) => poly(c, [iso(x1, 0, z1), iso(x2, 0, z1), iso(x2, 0, z2), iso(x1, 0, z2)], col);
const wallX = (c: CanvasRenderingContext2D, y1: number, y2: number, z1: number, z2: number, col: string) => poly(c, [iso(0, y1, z1), iso(0, y2, z1), iso(0, y2, z2), iso(0, y1, z2)], col);
const px = (c: CanvasRenderingContext2D, p: [number, number], col: string) => { c.fillStyle = col; c.fillRect(Math.round(p[0]), Math.round(p[1]), 1, 1); };
function rr(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
}
const easeBack = (x: number) => { x = Math.min(1, Math.max(0, x)); const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); };

// ── fonts: pixel font for Latin only; Tamil always uses the Tamil stack ───────
const PIX = '"Pixelify Sans", ui-monospace, monospace';
const MONO = '"IBM Plex Mono", ui-monospace, monospace';
const TA_STACK = '"Noto Sans Tamil","Latha","Nirmala UI",sans-serif';
const TA_RE = /[஀-௿]/;
const hasTa = (s: string) => TA_RE.test(s);
/** CSS font shorthand: Tamil text (or mixed) gets the Tamil stack at +1px; Latin gets the pixel/mono font. */
const fnt = (s: string, size: number, weight: number, fam: 'pix' | 'mono') =>
  hasTa(s) ? `${weight >= 500 ? 600 : 400} ${Math.round(size + 1)}px ${TA_STACK}` : `${weight} ${Math.round(size)}px ${fam === 'pix' ? PIX : MONO}`;

type Txt = string | { en: string; ta: string };

// ── rooms ────────────────────────────────────────────────────────────────────
interface Room { id: string; en: string; ta: string; x0: number; x1: number; y0: number; y1: number; c1: string; c2: string; edge: string; floor: 'carpet' | 'tile' | 'wood' | 'metal' }
const ROOMS: Room[] = [
  { id: 'brief', en: 'BRIEFING', ta: 'விளக்க அறை', x0: 0, x1: 9, y0: 0, y1: 8, c1: '#2c3a66', c2: '#32426f', edge: '#d8c288', floor: 'carpet' },
  { id: 'analysis', en: 'ANALYSIS FLOOR', ta: 'ஆய்வுத் தளம்', x0: 9, x1: 19, y0: 0, y1: 8, c1: '#2a3a66', c2: '#304172', edge: '#60a5fa', floor: 'tile' },
  { id: 'review', en: 'REVIEW DESK', ta: 'சரிபார்ப்பு மேசை', x0: 19, x1: 24, y0: 0, y1: 8, c1: '#22464b', c2: '#284f54', edge: '#2dd4bf', floor: 'carpet' },
  { id: 'legal', en: 'LEGAL CELL', ta: 'சட்டப் பிரிவு', x0: 24, x1: 28, y0: 0, y1: 8, c1: '#40303f', c2: '#483545', edge: '#e0a3b8', floor: 'carpet' },
  { id: 'locker', en: 'EVIDENCE LOCKER', ta: 'சான்று அறை', x0: 0, x1: 9, y0: 8, y1: 14, c1: '#3d3b2b', c2: '#454331', edge: '#d4b86a', floor: 'tile' },
  { id: 'records', en: 'RECORDS ROOM', ta: 'பதிவறை', x0: 0, x1: 9, y0: 14, y1: 20, c1: '#2d4430', c2: '#334b35', edge: '#97c459', floor: 'wood' },
  { id: 'dispatch', en: 'DISPATCH', ta: 'அனுப்புதல் பிரிவு', x0: 9, x1: 19, y0: 8, y1: 20, c1: '#4a3a30', c2: '#524136', edge: '#f0997b', floor: 'wood' },
  { id: 'server', en: 'SERVER ROOM · AUDIT VAULT', ta: 'சேவையக அறை · தணிக்கைப் பெட்டகம்', x0: 19, x1: 28, y0: 8, y1: 20, c1: '#23252e', c2: '#292b35', edge: '#f59e0b', floor: 'metal' },
];
const roomAt = (x: number, y: number) => ROOMS.find(r => x >= r.x0 && x < r.x1 && y >= r.y0 && y < r.y1) || ROOMS[0];
const VDOOR: Record<number, number[]> = { 9: [3, 4, 13, 14], 19: [3, 4, 13, 14], 24: [3, 4] };
const HDOOR = [6, 7, 13, 14, 15, 22, 23];

// ── agents ───────────────────────────────────────────────────────────────────
interface AgentDef { id: AgentId; en: string; ta: string; room: string; seat: [number, number]; shirt: string; hair: string; skin: string; acc: string; hat?: string }
const AGENT_DEFS: AgentDef[] = [
  { id: 'lead', en: 'Case Lead', ta: 'வழக்குத் தலைவர்', room: 'brief', seat: [2, 4], shirt: '#35509a', hair: '#1f1a17', skin: '#e0ac69', acc: 'cap' },
  { id: 'intake', en: 'Intake Clerk', ta: 'பதிவு எழுத்தர்', room: 'locker', seat: [3, 11], shirt: '#c2a56b', hair: '#5a3a1a', skin: '#f1c27d', acc: 'none' },
  { id: 'parser', en: 'Records Parser', ta: 'பதிவுப் பகுப்பாய்வாளர்', room: 'records', seat: [3, 17], shirt: '#8fae6a', hair: '#2c1b10', skin: '#c68642', acc: 'glasses' },
  { id: 'call', en: 'Call Analyst', ta: 'அழைப்பு ஆய்வாளர்', room: 'analysis', seat: [11, 3], shirt: '#3d8fe0', hair: '#1f1a17', skin: '#ffdbac', acc: 'headset' },
  { id: 'money', en: 'Money-Trail Analyst', ta: 'பணப் பாதை ஆய்வாளர்', room: 'analysis', seat: [15, 3], shirt: '#e0a030', hair: '#7a4a2a', skin: '#c68642', acc: 'tie' },
  { id: 'link', en: 'Link Analyst', ta: 'தொடர்பு ஆய்வாளர்', room: 'analysis', seat: [11, 6], shirt: '#9a6fd8', hair: '#e6e1d3', skin: '#8d5524', acc: 'glasses' },
  { id: 'checker', en: 'Fact Checker', ta: 'உண்மை சரிபார்ப்பாளர்', room: 'review', seat: [20, 3], shirt: '#1d9e75', hair: '#2c1b10', skin: '#f1c27d', acc: 'glasses' },
  { id: 'legal', en: 'Legal Advisor', ta: 'சட்ட ஆலோசகர்', room: 'legal', seat: [25, 3], shirt: '#b04a5a', hair: '#a0522d', skin: '#ffdbac', acc: 'tie' },
  { id: 'clerk', en: 'Document Clerk', ta: 'ஆவண எழுத்தர்', room: 'dispatch', seat: [10, 11], shirt: '#d8d0b8', hair: '#8a8a8a', skin: '#e0ac69', acc: 'beanie', hat: '#c2a56b' },
  { id: 'auditor', en: 'Auditor', ta: 'தணிக்கையாளர்', room: 'server', seat: [21, 12], shirt: '#7c8499', hair: '#111111', skin: '#c68642', acc: 'hat' },
];

interface Act { t: 'goto' | 'wait' | 'say' | 'fn' | 'face'; to?: [number, number]; d?: number; until?: number; text?: Txt; kind?: string; f?: () => void; right?: boolean; back?: boolean; idle?: boolean }
interface Bub { text: Txt; start: number; until: number; kind: string }
interface Ag extends AgentDef {
  x: number; y: number; path: [number, number][]; queue: Act[]; cur: Act | null; status: 'idle' | 'working' | 'done' | 'error';
  sitting: boolean; back: boolean; right: boolean; phase: number; v: number; bubble: Bub | null; emote: { icon: string; col: string; start: number; until: number } | null;
  seed: number; nextIdle: number; jump: number; shake: number; carry: false | 'doc' | 'box'; busyIdle: boolean; doneAt: number; hold: number;
  sx: number; sy: number; fy: number;
}

const STAGES_EN = ['SCAN', 'PARSE', 'ANALYSE', 'VERIFY', 'DRAFT'];
const STAGES_TA = ['ஸ்கேன்', 'பகுப்பு', 'ஆய்வு', 'சரிபார்ப்பு', 'ஆவணம்'];
const KX = (k: number) => 9.4 + k * 1.9, KW = 1.7;
const SMALL: Txt[] = [
  { en: 'tea?', ta: 'தேநீர்?' }, { en: 'any update?', ta: 'ஏதேனும் தகவல்?' }, { en: 'file please', ta: 'கோப்பு வேண்டும்' },
  { en: 'long shift', ta: 'நீண்ட பணிநேரம்' }, { en: 'good morning', ta: 'காலை வணக்கம்' }, { en: 'pair later?', ta: 'பிறகு பார்க்கலாமா?' },
];
const REPLY: Txt[] = [{ en: 'sure', ta: 'சரி' }, { en: 'soon', ta: 'விரைவில்' }, { en: 'yep', ta: 'ஆம்' }, { en: 'later', ta: 'பிறகு' }];
const COFFEE: [number, number] = [16, 9], RACK_SPOT: [number, number] = [23, 11], LOCKER_SPOT: [number, number] = [1, 11], SHELF_SPOT: [number, number] = [1, 16];
const WB_SPOT: [number, number] = [4, 1], DISPATCH_SPOT: [number, number] = [14, 10];
const LOUNGE_SPOTS: [number, number][] = [[16, 12], [11, 17], [12, 17], [10, 13], [15, 15], [6, 6], [22, 7], [25, 6]];

export class OfficeEngine {
  private api: ReturnType<typeof build>;
  constructor(canvas: HTMLCanvasElement, opts: EngineOpts = {}) { this.api = build(canvas, opts); }
  start() { this.api.start(); }
  stop() { this.api.stop(); }
  destroy() { this.api.destroy(); }
  dispatch(ev: RoomEvent) { this.api.dispatch(ev); }
  setLang(l: RoomLang) { this.api.setLang(l); }
  setPaused(p: boolean) { this.api.setPaused(p); }
  /** Host (IntersectionObserver) tells the engine whether the canvas is on screen; offscreen = no rendering. */
  setVisible(v: boolean) { this.api.setVisible(v); }
  setReducedMotion(r: boolean) { this.api.setReduced(r); }
  zoomIn() { this.api.zoom(.5); }
  zoomOut() { this.api.zoom(-.5); }
  resetView() { this.api.resetView(); }
}

function build(cv: HTMLCanvasElement, opts: EngineOpts) {
  const mini = !!opts.mini;
  const S = mini ? 1 : 2;
  const FK = mini ? 1.6 : 1; // overlay text scale (the mini canvas is shown at roughly half size)
  let lang: RoomLang = opts.lang || 'ta';
  let reduced = !!opts.reducedMotion;
  cv.width = LW * S; cv.height = LH * S;
  const ctx = cv.getContext('2d')!;
  const lo = document.createElement('canvas'); lo.width = LW; lo.height = LH; const g = lo.getContext('2d')!;
  const st = document.createElement('canvas'); st.width = LW; st.height = LH; const sg = st.getContext('2d')!;
  const txt = (x: Txt) => (typeof x === 'string' ? x : x[lang]);

  // ── furniture ──
  const blocked = new Set<string>(); const OBJ: { key: number; draw: (c: CanvasRenderingContext2D, t: number) => void }[] = []; const DESKS: Record<string, { owner: AgentId | null; x: number; y: number; lamp: boolean }> = {};
  const block = (x: number, y: number) => blocked.add(x + ',' + y);
  const addObj = (o: { key: number; draw: (c: CanvasRenderingContext2D, t: number) => void }) => { OBJ.push(o); return o; };
  const dist = (a: { x: number; y: number }, p: [number, number]) => Math.hypot(a.x - p[0], a.y - p[1]);
  const rack = { mode: 'idle' as 'idle' | 'busy' | 'pass' | 'fail', until: 0 };

  const AG: Ag[] = []; const AGM = {} as Record<AgentId, Ag>;
  AGENT_DEFS.forEach((d, i) => {
    const a: Ag = { ...d, x: d.seat[0], y: d.seat[1], path: [], queue: [], cur: null, status: 'idle', sitting: true, back: true, right: true, phase: 0, v: 0, bubble: null, emote: null,
      seed: i * 1.7, nextIdle: performance.now() + 3000 + Math.random() * 9000, jump: 0, shake: 0, carry: false, busyIdle: Math.random() < .4, doneAt: 0, hold: 0, sx: 0, sy: 0, fy: 0 };
    AG.push(a); AGM[d.id] = a;
  });
  const deskOn = (d: { owner: AgentId | null; x: number; y: number }) => { const a = d.owner ? AGM[d.owner] : null; return !!(a && a.sitting && (a.status === 'working' || a.busyIdle) && dist(a, a.seat) < .1); };

  function addDesk(x: number, y: number, owner: AgentId | null) {
    block(x, y); block(x + 1, y);
    const d = { owner, x, y, lamp: true }; DESKS[owner || ('spare' + x + y)] = d;
    addObj({ key: x + 1 + y + .5, draw: (c, t) => {
      box(c, x + .08, y + .14, .1, .7, 6, 0, '#5d4226'); box(c, x + 1.82, y + .14, .1, .7, 6, 0, '#5d4226');
      box(c, x + .18, y + .14, 1.64, .08, 5, 1, '#7a5530');
      box(c, x + .03, y + .08, 1.94, .84, 1.4, 6, '#c79a63', '#a37748', '#86603a');
      poly(c, [iso(x + .03, y + .86, 7.4), iso(x + 1.97, y + .86, 7.4), iso(x + 1.97, y + .92, 7.4), iso(x + .03, y + .92, 7.4)], '#dab27c');
      box(c, x + .92, y + .24, .16, .16, 2, 7.4, '#15162a');
      box(c, x + .5, y + .2, 1, .14, 6.5, 9, '#20223a', '#2a2d4a', '#161828');
      const on = deskOn(d), a = owner ? AGM[owner] : null;
      poly(c, [iso(x + .56, y + .34, 9.6), iso(x + 1.44, y + .34, 9.6), iso(x + 1.44, y + .34, 14.9), iso(x + .56, y + .34, 14.9)], on ? '#16324a' : (a ? '#232b4a' : '#1c1d30'));
      if (on) {
        const cols = ['#7fd4ff', '#a5f3c4', '#fde68a', '#f9a8d4', '#7fd4ff'];
        for (let i = 0; i < 5; i++) {
          const len = .2 + (((i * 7 + ((t * 2 + x) | 0)) % 5) * .12), z = 13.9 - i * .95, ind = (i % 3) * .08;
          poly(c, [iso(x + .62 + ind, y + .34, z), iso(x + .62 + ind + len, y + .34, z), iso(x + .62 + ind + len, y + .34, z + .5), iso(x + .62 + ind, y + .34, z + .5)], cols[i]);
        }
        if (((t * 2) | 0) % 2) px(c, iso(x + 1.34, y + .34, 10.3), '#ffffff');
      } else if (a) px(c, iso(x + 1.36, y + .34, 10), '#4ade80');
      box(c, x + .62, y + .55, .62, .2, .5, 7.4, '#3a3d58'); box(c, x + 1.32, y + .6, .1, .12, .5, 7.4, '#cfd3e6');
      box(c, x + .18, y + .5, .14, .14, 1.8, 7.4, owner ? '#f4f1e8' : '#8b90b8');
      if (owner) { box(c, x + 1.52, y + .42, .3, .34, .4, 7.4, '#f4f1e8'); box(c, x + 1.56, y + .4, .3, .34, .4, 7.8, '#dfe3f3'); }
      if (d.lamp) { box(c, x + .22, y + .2, .08, .08, 6, 7.4, '#aab0c8'); box(c, x + .12, y + .16, .3, .2, 1.6, 13.4, on ? '#fde68a' : '#8a7a3a'); }
    } });
  }
  const addChair = (x: number, y: number) => addObj({ key: x + y + .95, draw: c => {
    box(c, x + .2, y + .3, .6, .08, .8, 0, '#15162a'); box(c, x + .46, y + .2, .08, .6, .8, 0, '#15162a');
    box(c, x + .44, y + .44, .12, .12, 2.4, .8, '#2a2c44');
    box(c, x + .2, y + .24, .6, .52, 1.6, 3.2, '#4a5078');
    box(c, x + .22, y + .7, .56, .1, 6.5, 4.8, '#586092'); box(c, x + .16, y + .34, .06, .34, 2.4, 4.8, '#2a2c44'); box(c, x + .78, y + .34, .06, .34, 2.4, 4.8, '#2a2c44');
  } });
  const rackLed = (i: number, r: number, k: number, t: number) => {
    const h = Math.sin(i * 12.9 + r * 78.2 + k * 37.7) * 43758.5 % 1;
    if (rack.mode === 'busy') return ((t * 9 + h * 10) | 0) % 3 === 0 ? '#fbbf24' : (((t * 5 + h * 7) | 0) % 2 ? '#4ade80' : '#1c3a28');
    if (rack.mode === 'pass') return '#4ade80';
    if (rack.mode === 'fail') return ((t * 4) | 0) % 2 ? '#f87171' : '#3a1c1c';
    return ((t * 1.3 + h * 5) | 0) % 4 === 0 ? '#4ade80' : '#1c3a28';
  };
  const addRack = (x: number, y: number, i: number) => { block(x, y); addObj({ key: x + y + 1, draw: (c, t) => {
    box(c, x + .08, y + .08, .84, .84, 33, 0, '#2e3046', '#22243a', '#181a28');
    box(c, x + .14, y + .14, .72, .72, 1, 33, '#1a1c2a');
    for (let v = 0; v < 3; v++) poly(c, [iso(x + .24 + v * .2, y + .24, 34), iso(x + .36 + v * .2, y + .24, 34), iso(x + .36 + v * .2, y + .76, 34), iso(x + .24 + v * .2, y + .76, 34)], '#0e0f18');
    poly(c, [iso(x + .16, y + .92, 3), iso(x + .84, y + .92, 3), iso(x + .84, y + .92, 31), iso(x + .16, y + .92, 31)], '#14151f');
    for (let r = 0; r < 8; r++) {
      poly(c, [iso(x + .2, y + .92, 4.6 + r * 3.3), iso(x + .8, y + .92, 4.6 + r * 3.3), iso(x + .8, y + .92, 6.6 + r * 3.3), iso(x + .2, y + .92, 6.6 + r * 3.3)], '#232538');
      for (let k = 0; k < 3; k++) { const p = iso(x + .26 + k * .14, y + .92, 6 + r * 3.3); c.fillStyle = rackLed(i, r, k, t); c.fillRect(Math.round(p[0]), Math.round(p[1]), 2, 1); }
      px(c, iso(x + .74, y + .92, 5.8 + r * 3.3), '#3d4160');
    }
    poly(c, [iso(x + .92, y + .5, 2), iso(x + .92, y + .56, 2), iso(x + .92, y + .56, 31), iso(x + .92, y + .5, 31)], rack.mode === 'busy' ? '#fbbf24' : rack.mode === 'fail' ? '#f87171' : '#2dd4bf');
  } }); };
  const addPlant = (x: number, y: number) => { block(x, y); const big = (x * 7 + y * 3) % 2 === 0; addObj({ key: x + y + 1, draw: (c, t) => {
    box(c, x + .3, y + .3, .4, .4, 4.5, 0, '#c2703f', '#a65c33', '#8a4a28'); box(c, x + .26, y + .26, .48, .48, 1.2, 4.5, '#d98452');
    const sway = Math.round(Math.sin(t * 1.2 + x) * .6), p = iso(x + .5, y + .5, big ? 17 : 13); const X = p[0] + sway, Y = p[1];
    c.fillStyle = '#2f6f33'; c.beginPath(); c.ellipse(X, Y + 3, 7, 5, 0, 0, 7); c.fill();
    c.fillStyle = '#3f8f3a'; c.beginPath(); c.ellipse(X - 2, Y, 5, 5, 0, 0, 7); c.fill(); c.beginPath(); c.ellipse(X + 3, Y + 1, 4, 4, 0, 0, 7); c.fill();
    c.fillStyle = '#62c462'; c.fillRect(X - 4, Y - 3, 3, 2); c.fillRect(X + 2, Y - 2, 2, 2); c.fillRect(X - 1, Y - 5, 2, 2);
    if (big) { c.fillStyle = '#3f8f3a'; c.beginPath(); c.ellipse(X, Y - 5, 4, 4, 0, 0, 7); c.fill(); c.fillStyle = '#7ad67a'; c.fillRect(X - 1, Y - 8, 2, 2); }
  } }); };

  // layout
  addDesk(2, 3, 'lead'); addDesk(5, 3, null);
  addDesk(11, 2, 'call'); addDesk(15, 2, 'money'); addDesk(11, 5, 'link'); addDesk(15, 5, null);
  addDesk(20, 2, 'checker'); addDesk(25, 2, 'legal');
  addDesk(3, 10, 'intake'); addDesk(3, 16, 'parser');
  addDesk(10, 10, 'clerk'); addDesk(21, 11, 'auditor');
  ([[2, 4], [5, 4], [11, 3], [15, 3], [11, 6], [15, 6], [20, 3], [25, 3], [3, 11], [3, 17], [10, 11], [21, 12]] as [number, number][]).forEach(([x, y]) => addChair(x, y));
  // verification table (review desk)
  for (let x = 21; x < 23; x++) for (let y = 5; y < 7; y++) block(x, y);
  addObj({ key: 22 + 6, draw: c => { box(c, 21.9, 5.9, .2, .2, 5, 0, '#2c4a4e'); box(c, 21.1, 5.1, 1.8, 1.8, 1.4, 5, '#5d949a'); box(c, 21.3, 6.2, .4, .5, .5, 6.4, '#f87171'); box(c, 21.4, 5.4, .5, .6, .5, 6.4, '#f4f1e8'); box(c, 22.1, 5.3, .5, .6, .5, 6.4, '#f4f1e8'); box(c, 22.2, 6.2, .4, .4, .5, 6.4, '#4ade80'); } });
  // evidence lockers (steel, khaki trim, numbered LEDs)
  for (let y = 10; y < 14; y++) { block(0, y); addObj({ key: y + 1, draw: (c, t) => {
    box(c, 0, y, 1, 1, 18, 0, '#7d8570', '#69705e', '#555b4c');
    for (let k = 0; k < 2; k++) { poly(c, [iso(1, y + .1 + k * .45, 3), iso(1, y + .45 + k * .45, 3), iso(1, y + .45 + k * .45, 15), iso(1, y + .1 + k * .45, 15)], '#4c5244'); px(c, iso(1, y + .38 + k * .45, 9), ((t * 1.5 + y + k) | 0) % 3 ? '#4ade80' : '#1c3a28'); px(c, iso(1, y + .2 + k * .45, 16), '#d4b86a'); }
  } }); }
  // records shelves
  for (let y = 15; y < 19; y++) { block(0, y); addObj({ key: y + 1, draw: c => {
    box(c, 0, y, 1, 1, 22, 0, '#7a5530', '#6a4a2a', '#5a3f24');
    const cols = ['#e24b4a', '#60a5fa', '#fbbf24', '#97c459', '#d8c288']; for (let s = 0; s < 3; s++) for (let k = 0; k < 4; k++) px(c, iso(1, y + .15 + k * .22, 4 + s * 6), cols[(y + s + k) % 5]);
  } }); }
  // law shelf (legal cell)
  for (let y = 2; y < 6; y++) { block(27, y); addObj({ key: 27 + y + 1, draw: c => {
    box(c, 27.05, y + .05, .9, .9, 20, 0, '#5a3f48', '#4a3239', '#3a262c');
    const cols = ['#e0a3b8', '#d8c288', '#9aa0c3', '#c2703f']; for (let s = 0; s < 3; s++) for (let k = 0; k < 4; k++) px(c, iso(28, y + .12 + k * .22, 4 + s * 6), cols[(y + s + k) % 4]);
  } }); }
  // dispatch / break area
  block(17, 9); addObj({ key: 17 + 9 + 1, draw: (c, t) => { box(c, 17.15, 9.15, .7, .7, 12, 0, '#3a3d55'); px(c, iso(17.5, 9.85, 9), '#f87171');
    if (spotTaken(COFFEE)) for (let i = 0; i < 3; i++) px(c, iso(17.5, 9.6, 14 + ((t * 6 + i * 3) % 8)), 'rgba(255,255,255,.6)'); } });
  block(17, 12); addObj({ key: 17 + 12 + 1, draw: c => { box(c, 17.2, 12.2, .6, .6, 9, 0, '#cfd6e6'); box(c, 17.25, 12.25, .5, .5, 5, 9, '#7fb6e8'); } });
  for (let x = 10; x < 13; x++) block(x, 18);
  addObj({ key: 11.5 + 18.5, draw: c => { box(c, 10, 18.1, 3, .8, 4, 0, '#c9684f'); box(c, 10, 18.62, 3, .3, 10, 0, '#b85a44'); box(c, 10, 18.1, .3, .8, 8, 0, '#b85a44'); box(c, 12.7, 18.1, .3, .8, 8, 0, '#b85a44');
    for (let k = 0; k < 3; k++) box(c, 10.34 + k * .8, 18.14, .74, .5, 1.6, 4, '#e08a6e'); box(c, 10.4, 18.4, .4, .2, 3.5, 5.6, '#d8c288'); box(c, 12.2, 18.4, .4, .2, 3.5, 5.6, '#35509a'); } });
  block(13, 18); addObj({ key: 13 + 18 + 1, draw: c => { box(c, 13.35, 18.35, .3, .3, 1, 0, '#2a2c44'); box(c, 13.46, 18.46, .08, .08, 20, 1, '#aab0c8'); box(c, 13.25, 18.25, .5, .5, 5, 21, '#ffd591', '#f5b95e', '#e0a047'); } });
  block(18, 10); addObj({ key: 18 + 10 + 1, draw: (c, t) => { box(c, 18.1, 10.1, .8, .8, 26, 0, '#3b3f7a', '#2c2f63', '#22244d');
    poly(c, [iso(18.16, 10.9, 7), iso(18.62, 10.9, 7), iso(18.62, 10.9, 23), iso(18.16, 10.9, 23)], '#9fd0ff');
    const cols = ['#f87171', '#fbbf24', '#4ade80', '#f9a8d4']; for (let r = 0; r < 4; r++) for (let k = 0; k < 3; k++) { const q = iso(18.2 + k * .14, 10.9, 20.5 - r * 3.6); c.fillStyle = cols[(r + k) % 4]; c.fillRect(Math.round(q[0]), Math.round(q[1]), 2, 3); }
    poly(c, [iso(18.68, 10.9, 12), iso(18.84, 10.9, 12), iso(18.84, 10.9, 22), iso(18.68, 10.9, 22)], '#15162a'); px(c, iso(18.76, 10.9, 20), ((t * 2) | 0) % 2 ? '#4ade80' : '#1c3a28');
    poly(c, [iso(18.16, 10.9, 2), iso(18.84, 10.9, 2), iso(18.84, 10.9, 5), iso(18.16, 10.9, 5)], '#15162a'); } });
  // hash scanner (evidence locker) and dispatch printer
  const addPrinter = (x: number, y: number) => { block(x, y); addObj({ key: x + y + 1, draw: (c, t) => { box(c, x + .1, y + .1, .8, .8, 8, 0, '#8a8fa8'); box(c, x + .14, y + .14, .72, .72, 4, 8, '#e8e9f6', '#c9cde0', '#aab0c8');
    box(c, x + .24, y + .5, .5, .42, .5, 10, '#f4f1e8'); px(c, iso(x + .8, y + .9, 10.5), ((t * 1.5) | 0) % 3 ? '#4ade80' : '#1c3a28'); } }); };
  addPrinter(7, 11); addPrinter(14, 9);
  for (let x = 13; x < 15; x++) for (let y = 12; y < 14; y++) block(x, y);
  addObj({ key: 14 + 13, draw: c => { box(c, 13.2, 12.2, .14, .14, 4, 0, '#5d4226'); box(c, 14.66, 12.2, .14, .14, 4, 0, '#5d4226'); box(c, 13.2, 13.66, .14, .14, 4, 0, '#5d4226'); box(c, 14.66, 13.66, .14, .14, 4, 0, '#5d4226');
    box(c, 13.1, 12.1, 1.8, 1.8, 1.4, 4, '#b08a5c'); box(c, 13.5, 12.5, .3, .3, 2, 5.4, '#f4f1e8'); box(c, 14.1, 13.1, .5, .36, .5, 5.4, '#35509a'); box(c, 14.14, 12.4, .3, .3, 1, 5.4, '#62c462'); } });
  [[8, 9], [18, 17], [9, 19], [8, 1], [18, 1], [8, 13]].forEach(([x, y]) => addPlant(x, y));
  // server racks / audit vault
  let ri = 0; for (const x of [24, 26]) for (const y of [10, 12, 14, 16]) addRack(x, y, ri++);
  // glass partitions
  const glassV = (X: number, ymax: number) => { for (let y = 0; y < ymax; y++) if (!VDOOR[X].includes(y)) addObj({ key: X + y + .5, draw: c => {
    poly(c, [iso(X, y, 0), iso(X, y + 1, 0), iso(X, y + 1, 15), iso(X, y, 15)], 'rgba(150,170,255,.10)');
    const a = iso(X, y, 15), b = iso(X, y + 1, 15);
    c.strokeStyle = 'rgba(205,215,255,.45)'; c.lineWidth = 1; c.beginPath(); c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); c.stroke();
    if (y % 2 === 0) box(c, X - .04, y - .04, .08, .08, 15.5, 0, '#8f96c4');
    const h1 = iso(X, y + .25, 11), h2 = iso(X, y + .6, 6); c.strokeStyle = 'rgba(255,255,255,.14)'; c.beginPath(); c.moveTo(h1[0], h1[1]); c.lineTo(h2[0], h2[1]); c.stroke();
  } }); };
  glassV(9, GH); glassV(19, GH); glassV(24, 8);
  for (let x = 0; x < GW; x++) if (!HDOOR.includes(x)) addObj({ key: x + 8 + .5, draw: c => {
    poly(c, [iso(x, 8, 0), iso(x + 1, 8, 0), iso(x + 1, 8, 15), iso(x, 8, 15)], 'rgba(150,170,255,.10)');
    const a = iso(x, 8, 15), b = iso(x + 1, 8, 15); c.strokeStyle = 'rgba(205,215,255,.45)'; c.lineWidth = 1; c.beginPath(); c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); c.stroke();
    if (x % 2 === 0) box(c, x - .04, 7.96, .08, .08, 15.5, 0, '#8f96c4');
    const h1 = iso(x + .3, 8, 11), h2 = iso(x + .65, 8, 6); c.strokeStyle = 'rgba(255,255,255,.14)'; c.beginPath(); c.moveTo(h1[0], h1[1]); c.lineTo(h2[0], h2[1]); c.stroke();
  } });

  // ── static layer: floor and walls ──
  function drawStatic() {
    const c = sg; c.clearRect(0, 0, LW, LH);
    const line = (p: [number, number], q: [number, number], col: string) => { c.strokeStyle = col; c.lineWidth = 1; c.beginPath(); c.moveTo(p[0], p[1]); c.lineTo(q[0], q[1]); c.stroke(); };
    const rnd = (x: number, y: number, k: number) => { const v = Math.sin(x * 127.1 + y * 311.7 + k * 74.7) * 43758.5453; return v - Math.floor(v); };
    for (let x = 0; x < GW; x++) for (let y = 0; y < GH; y++) {
      const r = roomAt(x, y), T: [number, number][] = [iso(x, y), iso(x + 1, y), iso(x + 1, y + 1), iso(x, y + 1)];
      if (r.floor === 'wood') {
        const base = r.id === 'dispatch' ? '#5a4334' : '#3a5238';
        poly(c, T, shade(base, (rnd(x, y, 1) - .5) * .14));
        line(iso(x, y + .5), iso(x + 1, y + .5), 'rgba(0,0,0,.16)'); line(iso(x, y), iso(x + 1, y), 'rgba(0,0,0,.16)');
        const sx = x + .2 + rnd(x, y, 2) * .6; line(iso(sx, y), iso(sx, y + .5), 'rgba(0,0,0,.18)');
        const sx2 = x + .2 + rnd(x, y, 3) * .6; line(iso(sx2, y + .5), iso(sx2, y + 1), 'rgba(0,0,0,.18)');
        line(iso(x, y + .04), iso(x + 1, y + .04), 'rgba(255,255,255,.04)');
      } else if (r.floor === 'metal') {
        poly(c, T, (x + y) % 2 ? '#262832' : '#2b2d38');
        line(T[0], T[1], 'rgba(255,255,255,.07)'); line(T[0], T[3], 'rgba(255,255,255,.07)'); line(T[1], T[2], 'rgba(0,0,0,.3)'); line(T[3], T[2], 'rgba(0,0,0,.3)');
        if ((x + y) % 3 === 0) for (let v = 0; v < 4; v++) line(iso(x + .25, y + .3 + v * .14), iso(x + .75, y + .3 + v * .14), 'rgba(0,0,0,.45)');
        else { px(c, iso(x + .12, y + .12), '#4a4d5e'); px(c, iso(x + .88, y + .88), '#4a4d5e'); }
      } else if (r.floor === 'tile') {
        poly(c, T, shade((x + y) % 2 ? r.c1 : r.c2, (rnd(x, y, 1) - .5) * .06));
        line(T[0], T[1], 'rgba(200,200,255,.10)'); line(T[0], T[3], 'rgba(200,200,255,.10)'); line(iso(x + .2, y + .3), iso(x + .5, y + .3), 'rgba(255,255,255,.05)');
      } else {
        poly(c, T, shade((x + y) % 2 ? r.c1 : r.c2, (rnd(x, y, 1) - .5) * .05));
        for (let k = 0; k < 5; k++) px(c, iso(x + rnd(x, y, k + 4), y + rnd(x, y, k + 9)), k % 2 ? 'rgba(255,255,255,.07)' : 'rgba(0,0,0,.16)');
      }
    }
    // rugs
    const rug = (x0: number, y0: number, x1: number, y1: number, a: string, b2: string, d: number) => {
      poly(c, [iso(x0, y0), iso(x1, y0), iso(x1, y1), iso(x0, y1)], a); poly(c, [iso(x0 + .25, y0 + .25), iso(x1 - .25, y0 + .25), iso(x1 - .25, y1 - .25), iso(x0 + .25, y1 - .25)], b2);
      poly(c, [iso(x0 + .5, y0 + .5), iso(x1 - .5, y0 + .5), iso(x1 - .5, y1 - .5), iso(x0 + .5, y1 - .5)], a);
      const mx = (x0 + x1) / 2, my = (y0 + y1) / 2; poly(c, [iso(mx, my - d), iso(mx + d, my), iso(mx, my + d), iso(mx - d, my)], b2);
    };
    rug(12.5, 10.5, 16.8, 15.5, '#7a3f52', '#c98a6a', 1.1); rug(20.2, 4.2, 23.8, 7.8, '#1c5a5f', '#3fa6a0', .7); rug(1.6, 5.4, 7.4, 7.6, '#1f2f66', '#b7a066', .6);
    for (const [a, b2] of [[1, 3.6], [4.4, 7]]) poly(c, [iso(0, a + .2), iso(0, b2 - .2), iso(5, b2 + 1.6), iso(5, a + 2)], 'rgba(150,195,255,.08)');
    for (const [w, al] of [[1.6, .10], [.8, .14], [.3, .18]] as [number, number][]) { poly(c, [iso(0, 0), iso(GW, 0), iso(GW, w), iso(0, w)], `rgba(0,0,0,${al})`); poly(c, [iso(0, 0), iso(w, 0), iso(w, GH), iso(0, GH)], `rgba(0,0,0,${al})`); }
    for (const k of blocked) { const [bx, by] = k.split(',').map(Number); poly(c, [iso(bx + .1, by + .25), iso(bx + 1.25, by + .25), iso(bx + 1.25, by + 1.2), iso(bx + .1, by + 1.2)], 'rgba(0,0,0,.2)'); }
    for (let x = 0; x < GW; x++) poly(c, [iso(x, GH), iso(x + 1, GH), iso(x + 1, GH, -6), iso(x, GH, -6)], shade(roomAt(x, GH - 1).c1, -.45));
    for (let y = 0; y < GH; y++) poly(c, [iso(GW, y), iso(GW, y + 1), iso(GW, y + 1, -6), iso(GW, y, -6)], shade(roomAt(GW - 1, y).c1, -.6));
    for (const r of ROOMS) {
      poly(c, [iso(r.x0 + .1, r.y1 - .22), iso(r.x1 - .1, r.y1 - .22), iso(r.x1 - .1, r.y1 - .05), iso(r.x0 + .1, r.y1 - .05)], r.edge + 'cc');
      poly(c, [iso(r.x1 - .22, r.y0 + .1), iso(r.x1 - .05, r.y0 + .1), iso(r.x1 - .05, r.y1 - .1), iso(r.x1 - .22, r.y1 - .1)], r.edge + '66');
    }
    // walls (navy) with khaki trim
    wallY(c, 0, GW, 0, WH, '#2a2d4d'); wallX(c, 0, GH, 0, WH, '#22253f');
    wallY(c, 0, GW, 0, 3, '#1d1e33'); wallX(c, 0, GH, 0, 3, '#1a1b2e');
    poly(c, [iso(0, 0, WH), iso(GW, 0, WH), iso(GW, -.35, WH), iso(-.35, -.35, WH)], '#41466f');
    poly(c, [iso(0, 0, WH), iso(0, GH, WH), iso(-.35, GH, WH), iso(-.35, -.35, WH)], '#3a3e66');
    poly(c, [iso(GW, 0, 0), iso(GW, -.35, 0), iso(GW, -.35, WH), iso(GW, 0, WH)], '#1b1c30');
    poly(c, [iso(0, GH, 0), iso(-.35, GH, 0), iso(-.35, GH, WH), iso(0, GH, WH)], '#18192b');
    wallY(c, 0, GW, 3, 3.8, '#8a7b4e'); wallX(c, 0, GH, 3, 3.8, '#756a45');
    wallY(c, 0, GW, 26, 40, 'rgba(255,255,255,.025)'); wallX(c, 0, GH, 26, 40, 'rgba(255,255,255,.02)');
    for (let x = 1; x < GW; x += 2) poly(c, [iso(x, 0, 3.8), iso(x + .06, 0, 3.8), iso(x + .06, 0, 40), iso(x, 0, 40)], '#26274280');
    for (let y = 1; y < GH; y += 2) poly(c, [iso(0, y, 3.8), iso(0, y + .06, 3.8), iso(0, y + .06, 40), iso(0, y, 40)], '#1f203880');
    wallY(c, 0, GW, 40, 41.5, '#8a7b4e'); wallX(c, 0, GH, 40, 41.5, '#756a45');
    wallY(c, 0, GW, 41.5, 43, '#3a3e66'); wallX(c, 0, GH, 41.5, 43, '#33375a');
    // police sign frame on the left wall (navy board, khaki border, two text rows drawn live)
    wallX(c, 8.3, 19.3, 28.6, 40.4, '#8a7b4e'); wallX(c, 8.45, 19.15, 29.2, 39.8, '#13204a');
    wallX(c, 8.45, 19.15, 39.2, 39.8, '#1c2d68'); wallX(c, 8.45, 19.15, 29.2, 29.8, '#0c1634');
    // windows (briefing room)
    for (const [a, b] of [[1, 3.6], [4.4, 7]]) {
      wallX(c, a - .08, b + .08, 13.2, 36.8, '#2f3156'); wallX(c, a, b, 14, 36, '#565b8c'); wallX(c, a + .2, b - .2, 16, 34, '#5f95cf'); wallX(c, a + .2, b - .2, 16, 24, '#86b8e6'); wallX(c, a + .2, b - .2, 16, 19, '#b7d6f2');
      const m = (a + b) / 2; wallX(c, m - .05, m + .05, 16, 34, '#565b8c'); wallX(c, a + .2, b - .2, 24.6, 25.4, '#565b8c');
      poly(c, [iso(0, a - .1, 13.2), iso(0, b + .1, 13.2), iso(.3, b + .1, 13.2), iso(.3, a - .1, 13.2)], '#7479ad');
      poly(c, [iso(0, a + .3, 30), iso(0, a + .9, 33.5), iso(0, a + 1, 33.5), iso(0, a + .4, 30)], 'rgba(255,255,255,.35)');
    }
    // posters (evidence locker + records) hung lower so the sign has room
    const zo = -8;
    wallX(c, 9.5, 11.7, 17.4 + zo, 34.6 + zo, '#15162a'); wallX(c, 9.6, 11.6, 18 + zo, 34 + zo, '#6a5fd0'); wallX(c, 9.6, 11.6, 18 + zo, 24 + zo, '#4a43a8'); wallX(c, 10.2, 11, 25 + zo, 31 + zo, '#d8c288'); wallX(c, 9.8, 11.4, 19.5 + zo, 21 + zo, '#c9c4f5');
    wallX(c, 12.9, 15.5, 19.4 + zo, 34.6 + zo, '#15162a'); wallX(c, 13, 15.4, 20 + zo, 34 + zo, '#2a6f8a'); wallX(c, 13, 15.4, 20 + zo, 25 + zo, '#1f5a72'); poly(c, [iso(0, 13.3, 25 + zo), iso(0, 14, 31 + zo), iso(0, 14.6, 27 + zo), iso(0, 15.1, 30 + zo), iso(0, 15.4, 25 + zo)], '#9fe1cb'); wallX(c, 14.6, 15, 30.5 + zo, 32.5 + zo, '#fde68a');
    // wall shelf above whiteboard, AC, fire extinguisher
    wallY(c, 2.4, 5.8, 36.4, 39.6, '#d6d9ea'); wallY(c, 2.4, 5.8, 36.4, 37, '#9aa0c3'); for (let v = 0; v < 6; v++) wallY(c, 2.7 + v * .5, 3 + v * .5, 37.6, 38, '#8a8fb0');
    poly(c, [iso(2.4, 0, 39.6), iso(5.8, 0, 39.6), iso(5.8, .3, 39.6), iso(2.4, .3, 39.6)], '#eceef8');
    wallY(c, 27.2, 27.8, 14, 26, '#e24b4a'); wallY(c, 27.3, 27.7, 16, 18, '#f4f1e8');
    // whiteboard (briefing), stage board (5 pipeline columns), verification panel
    wallY(c, 1.4, 7.2, 12, 35, '#9aa0c3'); wallY(c, 1.6, 7, 13, 34, '#f3f4fa'); wallY(c, 1.6, 7, 13, 14, '#dfe2f0');
    poly(c, [iso(1.6, 0, 12), iso(7, 0, 12), iso(7, .25, 12), iso(1.6, .25, 12)], '#c9cde0'); box(c, 2, .02, .3, .1, .8, 12, '#e24b4a'); box(c, 2.5, .02, .3, .1, .8, 12, '#35509a');
    wallY(c, 9.1, 18.9, 12, 38, '#0d0e1a'); wallY(c, 9.25, 18.75, 13, 37, '#181a2d');
    wallY(c, 20.2, 26.8, 12, 38, '#0d0e1a'); wallY(c, 20.35, 26.65, 13, 37, '#132027');
    poly(c, [iso(9.1, -.3, 38), iso(18.9, -.3, 38), iso(18.9, 0, 38), iso(9.1, 0, 38)], '#2b2e4c');
    poly(c, [iso(20.2, -.3, 38), iso(26.8, -.3, 38), iso(26.8, 0, 38), iso(20.2, 0, 38)], '#2b2e4c');
    wallY(c, 7.6, 8.4, 29, 36, '#e8e9f6'); // clock
  }

  // ── office state ──
  const office = {
    stageCount: [0, 0, 0, 0, 0], stage: -1, stageAt: 0, notes: 0, ver: null as null | { checked: number; passed: number },
    fx: [] as any[], confetti: [] as any[], busyUntil: 0,
  };
  const timers: { at: number; fn: () => void }[] = [];
  const later = (ms: number, fn: () => void) => { timers.push({ at: performance.now() + ms, fn }); };
  const spotTaken = (p: [number, number]) => AG.some(a => a.path.length === 0 && dist(a, p) < .3);
  const busyReal = (a: Ag) => a.queue.some(q => !q.idle) || !!(a.cur && !a.cur.idle);

  function canMove(ax: number, ay: number, bx: number, by: number) {
    if (bx < 0 || by < 0 || bx >= GW || by >= GH) return false;
    if (blocked.has(bx + ',' + by)) return false;
    if (ax !== bx) { const X = Math.max(ax, bx); if (VDOOR[X] && !VDOOR[X].includes(ay) && !(X === 24 && ay >= 8)) return false; }
    if (ay !== by) { const Y = Math.max(ay, by); if (Y === 8 && !HDOOR.includes(ax)) return false; }
    return true;
  }
  function findPath(sx: number, sy: number, tx: number, ty: number): [number, number][] {
    sx = Math.round(sx); sy = Math.round(sy);
    if (sx === tx && sy === ty) return [];
    const prev = new Map<string, [number, number] | null>(), q: [number, number][] = [[sx, sy]], k = (x: number, y: number) => x + ',' + y; prev.set(k(sx, sy), null);
    while (q.length) {
      const [x, y] = q.shift()!; if (x === tx && y === ty) break;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const nx = x + dx, ny = y + dy, nk = k(nx, ny); if (!prev.has(nk) && canMove(x, y, nx, ny)) { prev.set(nk, [x, y]); q.push([nx, ny]); } }
    }
    if (!prev.has(k(tx, ty))) return [];
    const out: [number, number][] = []; let c: [number, number] | null | undefined = [tx, ty];
    while (c && !(c[0] === sx && c[1] === sy)) { out.unshift(c); c = prev.get(k(c[0], c[1])); }
    return out;
  }
  function near(b: Ag): [number, number] {
    const [bx, by] = b.seat; const seats = new Set(AG.map(o => o.seat.join(',')));
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [1, 1], [-1, 1], [2, 0], [-2, 0], [0, 2]]) { const x = bx + dx, y = by + dy; if (x >= 0 && y >= 0 && x < GW && y < GH && !blocked.has(x + ',' + y) && !seats.has(x + ',' + y)) return [x, y]; }
    return [bx, by + 1];
  }
  const enqueue = (a: Ag, acts: Act[], idle?: boolean) => { acts.forEach(x => { x.idle = !!idle; a.queue.push(x); }); };
  function clearIdle(a: Ag) { a.queue = a.queue.filter(q => !q.idle); if (a.cur && a.cur.idle) { a.cur = null; a.path = a.path.slice(0, 1); } }
  const bubble = (a: Ag, text: Txt, ms?: number, kind?: string) => { const n = performance.now(); a.bubble = { text, start: n, until: n + (ms || 3500), kind: kind || 'talk' }; };
  const emote = (a: Ag, icon: string, col: string, ms?: number) => { const n = performance.now(); a.emote = { icon, col, start: n, until: n + (ms || 1800) }; };
  const faceTo = (a: Ag, b: { x: number; y: number }) => { const dx = b.x - a.x, dy = b.y - a.y; a.right = (dx - dy) >= 0; a.back = (dx + dy) < 0; };
  function sparkle(a: Ag, col: string) { const p = iso(a.x + .5, a.y + .5, 22); for (let i = 0; i < 10; i++) office.confetti.push({ floor: p[1] + 60, x: p[0] + (Math.random() - .5) * 8, y: p[1], vx: (Math.random() - .5) * 50, vy: -20 - Math.random() * 45, c: i % 3 ? col : '#ffffff', life: .5 + Math.random() * .5 }); }

  function startAction(a: Ag, q: Act, now: number) {
    if (q.t === 'goto') {
      if (reduced) { a.x = q.to![0]; a.y = q.to![1]; a.path = []; a.sitting = dist(a, a.seat) < .05; if (a.sitting) { a.back = true; a.right = true; } }
      else { a.path = findPath(a.x, a.y, q.to![0], q.to![1]); a.sitting = false; }
    } else if (q.t === 'wait') q.until = now + (reduced ? Math.min(q.d || 0, 500) : q.d || 0);
    else if (q.t === 'say') bubble(a, q.text || '', q.d, q.kind);
    else if (q.t === 'fn') q.f!();
    else if (q.t === 'face') { a.right = !!q.right; a.back = !!q.back; }
  }
  function updateAgent(a: Ag, dt: number, now: number) {
    if (a.jump > 0) a.jump -= dt; if (a.shake > 0) a.shake -= dt;
    if (a.status === 'done' && a.doneAt && now - a.doneAt > 7000) a.status = 'idle';
    if (a.path.length) {
      const [tx, ty] = a.path[0]; const dx = tx - a.x, dy = ty - a.y, d = Math.hypot(dx, dy);
      const fast = steps.length > 3 ? 1.25 : 1;
      const tv = ((a.path.length === 1 && d < .7) ? 1.7 : 3.9) * fast; a.v += (tv - a.v) * Math.min(1, dt * 7); const sp = a.v * dt;
      a.phase += dt * (a.v / 3.3); a.sitting = false;
      if (Math.abs(dx - dy) > .01) a.right = (dx - dy) > 0; a.back = (dx < -.01 || dy < -.01);
      if (d <= sp) { a.x = tx; a.y = ty; a.path.shift(); if (!a.path.length) a.v = 0; } else { a.x += dx / d * sp; a.y += dy / d * sp; }
      return;
    }
    if (a.cur) { if (!(a.cur.t === 'wait' ? now >= (a.cur.until || 0) : true)) return; a.cur = null; }
    if (a.queue.length) { a.cur = a.queue.shift()!; startAction(a, a.cur, now); return; }
    if (a.hold > now) return; // the Case Lead stays at the whiteboard while an answer is pending
    if (dist(a, a.seat) < .05) { if (!a.sitting) { a.sitting = true; a.back = true; a.right = true; } }
    else { enqueue(a, [{ t: 'goto', to: a.seat }], true); return; }
    if (now > a.nextIdle) scheduleIdle(a, now);
  }
  function scheduleIdle(a: Ag, now: number) {
    a.nextIdle = now + 7000 + Math.random() * 14000;
    if (reduced || now < office.busyUntil || steps.length) return; // idle wandering only while no real event is playing
    if (AG.filter(o => o.path.length || o.queue.length).length >= 3) { a.busyIdle = Math.random() < .5; return; }
    const r = Math.random();
    if (r < .28 && !spotTaken(COFFEE)) {
      enqueue(a, [{ t: 'goto', to: COFFEE }, { t: 'face', right: true, back: true }, { t: 'wait', d: 2200 }, { t: 'say', text: pick<Txt>([{ en: 'tea time', ta: 'தேநீர் நேரம்' }, { en: 'coffee', ta: 'காபி' }]), d: 2200 }, { t: 'wait', d: 1500 }, { t: 'goto', to: a.seat }], true);
    } else if (r < .55) {
      const b = pick(AG.filter(o => o !== a));
      enqueue(a, [{ t: 'goto', to: near(b) }, { t: 'fn', f: () => faceTo(a, b) }, { t: 'say', text: pick(SMALL), d: 2600 },
        { t: 'fn', f: () => later(1100, () => { if (!steps.length) bubble(b, pick(REPLY), 2200); }) }, { t: 'wait', d: 3400 }, { t: 'goto', to: a.seat }], true);
    } else if (r < .72) {
      enqueue(a, [{ t: 'goto', to: pick(LOUNGE_SPOTS) }, { t: 'wait', d: 3500 + Math.random() * 3000 }, { t: 'goto', to: a.seat }], true);
    } else a.busyIdle = !a.busyIdle;
  }

  // ── choreography: queue of steps, each played in order (~1-1.5 s) ──
  interface Step { ev: RoomEvent; run: (force: boolean) => number | 'wait'; tries: number; at: number }
  const steps: Step[] = []; let nextAt = 0;
  const stageHit = (k: number, reset = false) => {
    if (reset) for (let i = k; i < 5; i++) office.stageCount[i] = 0;
    office.stage = k; office.stageAt = performance.now(); office.stageCount[k]++;
  };
  /** Make agent `a` do something at its desk: walk to seat if needed, show a bubble, then optionally deliver to `to`. */
  function deskWork(a: Ag, text: Txt, o: { kind?: string; wait?: number; deliver?: Ag | null; flyOnly?: boolean; doneText?: Txt } = {}) {
    clearIdle(a);
    const acts: Act[] = [];
    if (dist(a, a.seat) > .05 || a.path.length) acts.push({ t: 'goto', to: a.seat });
    acts.push({ t: 'fn', f: () => { a.status = 'working'; a.back = true; a.right = true; bubble(a, text, (o.wait || 1100) + 400, o.kind || 'work'); } });
    acts.push({ t: 'wait', d: o.wait || 1100 });
    const to = o.deliver;
    if (to && o.flyOnly) acts.push({ t: 'fn', f: () => { office.fx.push({ type: 'doc', from: [a.x, a.y], to: [to.x, to.y], start: performance.now(), dur: 650 }); } });
    else if (to) {
      acts.push({ t: 'fn', f: () => { a.carry = 'doc'; } }, { t: 'goto', to: near(to) });
      acts.push({ t: 'fn', f: () => { a.carry = false; faceTo(a, to); faceTo(to, a); office.fx.push({ type: 'doc', from: [a.x, a.y], to: [to.x, to.y], start: performance.now(), dur: 650 }); bubble(to, { en: 'Received', ta: 'பெற்றேன்' }, 1300, 'talk'); } });
      acts.push({ t: 'wait', d: 600 }, { t: 'goto', to: a.seat });
    }
    if (!o.flyOnly) acts.push({ t: 'fn', f: () => { a.status = 'done'; a.doneAt = performance.now(); if (o.doneText) bubble(a, o.doneText, 1800, 'ok'); } });
    enqueue(a, acts);
  }
  const snip = (s: string, n: number) => { s = s.replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
  const num = (n: number) => n.toLocaleString('en-IN');

  function makeStep(ev: RoomEvent): Step['run'] {
    switch (ev.type) {
      case 'scan': return () => {
        const a = AGM.intake; stageHit(0, true); office.ver = null;
        office.stageCount[0] = Math.min(4, Math.max(1, ev.files));
        clearIdle(a);
        enqueue(a, [{ t: 'goto', to: LOCKER_SPOT }, { t: 'face', right: true, back: true },
          { t: 'fn', f: () => { a.status = 'working'; office.fx.push({ type: 'mark', x: LOCKER_SPOT[0], y: LOCKER_SPOT[1], start: performance.now(), dur: 900 }); bubble(a, { en: `${ev.files} files · SHA-256 ✓`, ta: `${ev.files} கோப்புகள் · SHA-256 ✓` }, 2600, 'ok'); } },
          { t: 'wait', d: 1500 }, { t: 'fn', f: () => { a.status = 'done'; a.doneAt = performance.now(); sparkle(a, '#d4b86a'); } }, { t: 'goto', to: a.seat }]);
        return 1500;
      };
      case 'parse': return () => {
        const a = AGM.parser; stageHit(1); office.stageCount[1] = Math.min(4, Math.max(1, ev.files.length));
        const ok = ev.files.reduce((s, f) => s + f.rows_ok, 0), rej = ev.files.reduce((s, f) => s + f.rows_rejected, 0);
        clearIdle(a);
        enqueue(a, [{ t: 'goto', to: SHELF_SPOT }, { t: 'fn', f: () => { a.carry = 'box'; a.status = 'working'; } }, { t: 'goto', to: a.seat },
          { t: 'fn', f: () => { a.carry = false; bubble(a, { en: `${ev.files.length} files · ${num(ok)} rows ✓${rej ? ' · ' + num(rej) + ' ✗' : ''}`, ta: `${ev.files.length} கோப்புகள் · ${num(ok)} வரிகள் ✓${rej ? ' · ' + num(rej) + ' ✗' : ''}` }, 2800, rej ? 'work' : 'ok'); } },
          { t: 'wait', d: 1400 }, { t: 'fn', f: () => { a.status = 'done'; a.doneAt = performance.now(); sparkle(a, '#97c459'); } }]);
        return 1700;
      };
      case 'question': return () => {
        const a = AGM.lead; stageHit(2, true); office.ver = null; office.notes++; clearIdle(a);
        a.hold = performance.now() + 120000;
        enqueue(a, [{ t: 'goto', to: WB_SPOT }, { t: 'face', right: true, back: true },
          { t: 'fn', f: () => { a.status = 'working'; bubble(a, '“' + snip(ev.text, 34) + '”', 3600, 'talk'); } }, { t: 'wait', d: 900 }]);
        return 1500;
      };
      case 'tool': return force => {
        const id = toolAgent(ev.tool), a = AGM[id];
        if (!force && busyReal(a)) return 'wait';
        stageHit(2);
        const pendingSame = steps.some(s => s !== cur && s.ev.type === 'tool' && toolAgent(s.ev.tool) === id);
        deskWork(a, { en: toolLabel(ev.tool, 'en'), ta: toolLabel(ev.tool, 'ta') }, { deliver: AGM.checker, flyOnly: pendingSame, wait: 1000 });
        return 1100;
      };
      case 'verify': return force => {
        const a = AGM.checker; if (!force && busyReal(a)) return 'wait';
        stageHit(3); clearIdle(a);
        const failed = Math.max(ev.failed.length, ev.checked - ev.passed);
        const ps = Math.min(ev.passed, 6), fs = Math.min(failed, 3);
        office.ver = { checked: ev.checked, passed: ev.passed };
        const acts: Act[] = [];
        if (dist(a, a.seat) > .05 || a.path.length) acts.push({ t: 'goto', to: a.seat });
        acts.push({ t: 'fn', f: () => { a.status = 'working'; a.back = true; a.right = true; } });
        const stamp = (ok: boolean) => ({ t: 'fn' as const, f: () => { emote(a, ok ? '✓' : '✗', ok ? '#4ade80' : '#f87171', 420); a.jump = .22; office.fx.push({ type: 'stamp', x: a.seat[0] + 1, y: a.seat[1] - .25, col: ok ? '#4ade80' : '#f87171', start: performance.now(), dur: 700 }); } });
        for (let i = 0; i < ps; i++) acts.push(stamp(true), { t: 'wait', d: 330 });
        for (let i = 0; i < fs; i++) acts.push(stamp(false), { t: 'wait', d: 330 });
        const bad = failed > 0;
        acts.push({ t: 'fn', f: () => { bubble(a, bad ? { en: `Check failed ${ev.passed}/${ev.checked}`, ta: `சரிபார்ப்பு தோல்வி ${ev.passed}/${ev.checked}` } : { en: `Verified ${ev.passed}/${ev.checked}`, ta: `சரிபார்க்கப்பட்டது ${ev.passed}/${ev.checked}` }, 2600, bad ? 'err' : 'ok'); a.status = bad ? 'error' : 'done'; a.doneAt = performance.now(); if (bad) a.shake = .5; sparkle(a, bad ? '#f87171' : '#4ade80'); } }, { t: 'wait', d: 700 });
        enqueue(a, acts);
        return Math.min(3800, 900 + (ps + fs) * 330);
      };
      case 'answer': return () => {
        const a = AGM.lead; a.hold = 0; office.stageAt = performance.now(); office.stage = 3; clearIdle(a);
        enqueue(a, [{ t: 'fn', f: () => { bubble(a, { en: 'Answer ready', ta: 'பதில் தயார்' }, 2600, 'ok'); a.status = 'done'; a.doneAt = performance.now(); a.jump = .6; sparkle(a, '#4ade80'); } }, { t: 'wait', d: 900 }]);
        return 1400;
      };
      case 'refusal': return () => {
        const a = AGM.checker; AGM.lead.hold = 0; clearIdle(a); office.stageAt = performance.now(); office.stage = 3; office.ver = null;
        const acts: Act[] = []; if (dist(a, a.seat) > .05) acts.push({ t: 'goto', to: a.seat });
        acts.push({ t: 'fn', f: () => { bubble(a, { en: 'Not in the records', ta: 'பதிவுகளில் இல்லை' }, 3000, 'work'); emote(a, '!', '#fbbf24', 1500); a.status = 'done'; a.doneAt = performance.now(); } }, { t: 'wait', d: 900 });
        enqueue(a, acts);
        return 1400;
      };
      case 'legal': return force => {
        const a = AGM.legal; if (!force && busyReal(a)) return 'wait';
        deskWork(a, { en: 'Checking sections…', ta: 'பிரிவுகளைச் சரிபார்க்கிறது…' }, { wait: 1100 });
        return 1200;
      };
      case 'document': return force => {
        const a = AGM.clerk; if (!force && busyReal(a)) return 'wait';
        stageHit(4); clearIdle(a);
        enqueue(a, [{ t: 'fn', f: () => { a.status = 'working'; a.carry = 'doc'; } }, { t: 'goto', to: DISPATCH_SPOT }, { t: 'face', right: true, back: true },
          { t: 'fn', f: () => { a.carry = false; office.fx.push({ type: 'stamp', x: DISPATCH_SPOT[0] + .6, y: DISPATCH_SPOT[1] - .5, col: '#d8c288', start: performance.now(), dur: 900 }); a.jump = .25;
            bubble(a, { en: 'Stamped: ' + snip(ev.title, 26), ta: 'முத்திரை: ' + snip(ev.title, 26) }, 3000, 'ok'); sparkle(a, '#d8c288'); } },
          { t: 'wait', d: 1500 }, { t: 'fn', f: () => { a.status = 'done'; a.doneAt = performance.now(); } }, { t: 'goto', to: a.seat }]);
        return 1600;
      };
      case 'audit_verify': return force => {
        const a = AGM.auditor; if (!force && busyReal(a)) return 'wait';
        clearIdle(a);
        enqueue(a, [{ t: 'fn', f: () => { a.status = 'working'; } }, { t: 'goto', to: RACK_SPOT }, { t: 'face', right: true, back: true },
          { t: 'fn', f: () => { rack.mode = 'busy'; rack.until = 0; bubble(a, { en: 'Verifying chain…', ta: 'சங்கிலியைச் சரிபார்க்கிறது…' }, 1500, 'work'); } }, { t: 'wait', d: 1300 },
          { t: 'fn', f: () => {
            rack.mode = ev.ok ? 'pass' : 'fail'; rack.until = performance.now() + 5000;
            bubble(a, ev.ok ? { en: `Chain intact ✓ ${num(ev.checked)}`, ta: `சங்கிலி சரி ✓ ${num(ev.checked)}` } : { en: 'Chain BROKEN ✗', ta: 'சங்கிலி உடைந்துள்ளது ✗' }, 3200, ev.ok ? 'ok' : 'err');
            a.status = ev.ok ? 'done' : 'error'; a.doneAt = performance.now(); if (!ev.ok) a.shake = .6; sparkle(a, ev.ok ? '#4ade80' : '#f87171'); } },
          { t: 'wait', d: 1200 }, { t: 'goto', to: a.seat }]);
        return 2000;
      };
      case 'error': return () => {
        const a = AGM.lead; a.hold = 0; clearIdle(a);
        enqueue(a, [{ t: 'fn', f: () => { a.status = 'error'; a.shake = .6; a.doneAt = performance.now(); bubble(a, snip(ev.message, 48), 3600, 'err'); emote(a, '✗', '#f87171', 1500); sparkle(a, '#f87171'); } }, { t: 'wait', d: 800 }]);
        return 1400;
      };
    }
  }
  let cur: Step | null = null;
  function tickSched(now: number) {
    if (!steps.length || now < nextAt) return;
    const s = steps[0]; cur = s;
    const force = now - s.at > 4500 || s.tries > 30;
    const r = s.run(force); cur = null;
    if (r === 'wait') { s.tries++; nextAt = now + 150; return; }
    steps.shift();
    const mult = steps.length > 8 ? .5 : steps.length > 4 ? .75 : 1;
    nextAt = now + (reduced ? 250 : r * mult);
    office.busyUntil = nextAt + 1500;
  }

  // ── rendering ──
  function drawChar(c: CanvasRenderingContext2D, a: Ag, t: number) {
    const p = iso(a.x + .5, a.y + .5); const fx = Math.round(p[0]); let fy = Math.round(p[1]); let shx = 0;
    const R = (x: number, y: number, w: number, h: number, col: string) => { c.fillStyle = col; c.fillRect(fx + x + shx, fy + y, w, h); };
    const walking = a.path.length > 0;
    c.fillStyle = 'rgba(0,0,0,.32)'; c.beginPath(); c.ellipse(fx, fy, 7, 3, 0, 0, 7); c.fill();
    const wf = walking ? ((a.phase * 9) | 0) % 4 : 0; let bob = walking ? wf % 2 : 0; if (a.jump > 0) bob = Math.round(Math.abs(Math.sin(t * 9 + a.seed)) * 5);
    fy -= bob;
    shx = a.shake > 0 ? Math.round(Math.sin(t * 50) * 1.5) : 0;
    const sit = a.sitting && !walking, back = a.back, right = a.right, e = right ? 1 : 0;
    const pants = a.acc === 'cap' ? '#1b2a52' : '#2e3050', pd = '#1f2038', sd = shade(a.shirt, -.28), sl = shade(a.shirt, .2), skd = shade(a.skin, -.2), hd = shade(a.hair, -.35), hl = shade(a.hair, .25), ink = '#16161f';
    if (!sit) { const l1 = wf === 1 ? 2 : 0, l2 = wf === 3 ? 2 : 0;
      R(-4, -7, 3, 7 - l1, pants); R(1, -7, 3, 7 - l2, pants); R(-1, -7, 1, 5, pd);
      R(right ? -4 : -5, -1 - l1, 4, 1, '#0e0f1c'); R(right ? 1 : 0, -1 - l2, 4, 1, '#0e0f1c');
    } else { fy += 3; R(-5, -6, 10, 3, pants); R(-5, -4, 10, 1, pd); }
    R(-5, -15, 10, 9, a.shirt); R(right ? 3 : -5, -15, 2, 9, sd); R(right ? -5 : 4, -15, 1, 8, sl); R(-5, -7, 10, 1, sd);
    const typing = sit && (a.status === 'working' || a.busyIdle), up = typing && (((t * 10 + a.seed) | 0) % 2);
    const la = typing ? (up ? -1 : 0) : 0, ra = typing ? (up ? 0 : -1) : 0, sw = wf === 1 ? 1 : wf === 3 ? -1 : 0;
    R(-7, -14 + la + sw, 2, 4, sd); R(-7, -10 + la + sw, 2, 2, a.skin); R(5, -14 + ra - sw, 2, 4, sd); R(5, -10 + ra - sw, 2, 2, a.skin);
    if (a.carry === 'doc') { R(right ? 6 : -10, -15, 4, 6, '#f4f1e8'); R(right ? 7 : -9, -13, 2, 1, '#9aa0c3'); R(right ? 7 : -9, -11, 2, 1, '#9aa0c3'); }
    else if (a.carry === 'box') { R(right ? 5 : -11, -17, 6, 7, '#b98d55'); R(right ? 5 : -11, -17, 6, 1, '#d6b27a'); R(right ? 7 : -9, -14, 2, 1, '#7a5a30'); }
    if (!back) R(-2, -15, 4, 1, sl);
    R(-1, -16, 3, 1, skd);
    if (!walking && ((t * .9 + a.seed) % 2) < 1) fy -= 1;
    R(-4, -24, 8, 8, a.skin); R(right ? 3 : -4, -23, 1, 7, skd);
    if (back) { R(-4, -25, 8, 8, a.hair); R(-4, -18, 8, 1, hd); R(-3, -25, 3, 1, hl); }
    else {
      R(-4, -25, 8, 3, a.hair); R(right ? -4 : 3, -22, 1, 3, a.hair); R(-3, -25, 3, 1, hl);
      const blink = ((t * 0.7 + a.seed) % 4) < .08; if (!blink) { R(-2 + e, -20, 1, 2, ink); R(1 + e, -20, 1, 2, ink); } else { R(-2 + e, -19, 1, 1, ink); R(1 + e, -19, 1, 1, ink); }
      R(-1 + e, -17, 2, 1, skd);
    }
    if (a.acc === 'hat') { R(-5, -26, 10, 2, '#f2c14e'); R(-3, -28, 6, 2, '#f2c14e'); R(-3, -28, 4, 1, '#ffe08a'); R(-5, -25, 10, 1, '#c99a2e'); }
    else if (a.acc === 'beanie') { R(-4, -27, 8, 3, a.hat || '#c2a56b'); R(-4, -24, 8, 1, shade(a.hat || '#c2a56b', -.3)); R(-1, -29, 2, 2, shade(a.hat || '#c2a56b', .35)); }
    else if (a.acc === 'cap') { R(-5, -26, 10, 2, '#22366b'); R(-4, -29, 8, 3, '#2d4a94'); R(-4, -29, 4, 1, '#4a6cc4'); R(-5, -25, 10, 1, '#0e1430'); if (!back) R(-1, -27, 2, 2, '#e8c14a'); }
    else if (a.acc === 'headset') { R(-5, -22, 1, 4, ink); R(4, -22, 1, 4, ink); R(-4, -26, 8, 1, ink); if (!back) R(right ? 3 : -5, -18, 2, 1, ink); }
    if (a.acc === 'glasses' && !back) { R(-3 + e, -21, 7, 1, '#2a2a3a'); R(-3 + e, -20, 3, 2, '#cfe0ff'); R(1 + e, -20, 3, 2, '#cfe0ff'); R(-2 + e, -19, 1, 1, ink); R(2 + e, -19, 1, 1, ink); }
    if (a.acc === 'tie' && !back) { R(-1, -14, 2, 6, '#e24b4a'); R(-1, -15, 2, 1, '#ffffff'); }
    if (a.acc === 'cap' && !back) { R(-4, -13, 2, 2, '#e8c14a'); } // chest badge
    if (a.status === 'working' && sit && back && ((t * 3 + a.seed) | 0) % 5 === 0) R(right ? 6 : -8, -27, 2, 2, 'rgba(255,255,255,.7)');
    a.sx = fx; a.sy = fy; a.fy = Math.round(p[1]);
  }

  function wallText(text: string, w: number, z: number, size: number, color: string, wall: 'x' | 'y', weight: number) {
    const p = wall === 'x' ? iso(0, w, z) : iso(w, 0, z);
    ctx.save(); ctx.translate(p[0] * S, p[1] * S); ctx.transform(1, wall === 'x' ? -.5 : .5, 0, 1, 0, 0);
    ctx.font = fnt(text, size * (S / 2) * 1, weight, 'pix'); ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = color; ctx.fillText(text, 0, 0); ctx.restore();
  }
  function wrap(c: CanvasRenderingContext2D, text: string, maxW: number) {
    const words = text.split(/\s+/); const lines: string[] = []; let curL = '';
    for (const w of words) { const tst = curL ? curL + ' ' + w : w; if (c.measureText(tst).width > maxW && curL) { lines.push(curL); curL = w; if (lines.length === 2) break; } else curL = tst; }
    if (lines.length < 2 && curL) lines.push(curL);
    if (lines.length === 2 && words.join(' ').length > lines.join(' ').length) { let l = lines[1]; while (c.measureText(l + '…').width > maxW && l.length > 1) l = l.slice(0, -1); lines[1] = l + '…'; }
    return lines;
  }
  const STATUS_COL: Record<string, string> = { working: '#fbbf24', done: '#4ade80', error: '#f87171', idle: '#666c93' };

  function drawIcon(c: CanvasRenderingContext2D, icon: string, r: number) {
    c.strokeStyle = '#0e0f1d'; c.lineWidth = Math.max(2, r * .24); c.lineCap = 'round'; c.lineJoin = 'round';
    if (icon === '✓') { c.beginPath(); c.moveTo(-r * .45, r * .05); c.lineTo(-r * .1, r * .42); c.lineTo(r * .5, -r * .38); c.stroke(); }
    else if (icon === '✗') { c.beginPath(); c.moveTo(-r * .38, -r * .38); c.lineTo(r * .38, r * .38); c.moveTo(r * .38, -r * .38); c.lineTo(-r * .38, r * .38); c.stroke(); }
    else { c.fillStyle = '#0e0f1d'; c.font = `600 ${Math.round(r * 1.3)}px ${MONO}`; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(icon, 0, 1); }
  }

  function drawWallLive(c: CanvasRenderingContext2D, t: number, now: number) {
    // sticky notes on the briefing whiteboard: one per question the officer actually asked
    const cols = ['#fbbf24', '#f9a8d4', '#86efac', '#93c5fd'];
    for (let i = 0; i < Math.min(office.notes, 14); i++) { const col = i % 7, row = (i / 7) | 0; const x = 1.9 + col * .72, z = 25 - row * 7; poly(c, [iso(x, 0, z), iso(x + .5, 0, z), iso(x + .5, 0, z + 5), iso(x, 0, z + 5)], cols[i % 4]); }
    c.fillStyle = '#35509a'; for (let i = 0; i < 3; i++) { const p = iso(2 + i * 1.6, 0, 16); c.fillRect(p[0], p[1], 6, 1); c.fillRect(p[0] + 2, p[1] + 3, 5, 1); }
    // stage board: SCAN -> PARSE -> ANALYSE -> VERIFY -> DRAFT
    for (let k = 0; k < 5; k++) {
      const x = KX(k), w = KW; const n = office.stageCount[k];
      const curS = k === office.stage && now - office.stageAt < 4500, done = n > 0 && !curS;
      poly(c, [iso(x, 0, 14), iso(x + w, 0, 14), iso(x + w, 0, 29), iso(x, 0, 29)], curS ? '#2a2a3f' : '#1f2136');
      poly(c, [iso(x, 0, 29.5), iso(x + w, 0, 29.5), iso(x + w, 0, 36.6), iso(x, 0, 36.6)], done ? '#1f4a33' : curS ? '#5a4514' : '#262842');
      const cn = Math.min(4, n);
      for (let i = 0; i < cn; i++) {
        const z = 25 - i * 3.1, last = i === cn - 1; const col = done ? '#4ade80' : curS ? (last && ((t * 3) | 0) % 2 ? '#fde68a' : '#fbbf24') : '#565a80';
        poly(c, [iso(x + .14, 0, z), iso(x + w - .14, 0, z), iso(x + w - .14, 0, z + 2.4), iso(x + .14, 0, z + 2.4)], col);
        px(c, iso(x + .3, 0, z + 1.4), '#1b1c2e'); px(c, iso(x + .5, 0, z + 1.4), '#1b1c2e');
      }
      if (curS) poly(c, [iso(x, 0, 14), iso(x + w, 0, 14), iso(x + w, 0, 14.8), iso(x, 0, 14.8)], '#fbbf24');
    }
    // verification panel (right wall)
    poly(c, [iso(20.8, 0, 15), iso(26.2, 0, 15), iso(26.2, 0, 17), iso(20.8, 0, 17)], '#0b151a');
    const v = office.ver;
    if (v && v.checked > 0) { const w = 5.4 * v.passed / v.checked; poly(c, [iso(20.8, 0, 15), iso(20.8 + w, 0, 15), iso(20.8 + w, 0, 17), iso(20.8, 0, 17)], v.passed === v.checked ? '#4ade80' : '#f87171'); }
    // clock hands
    const d = new Date(), cx = 8, cz = 32.5; const hA = (d.getHours() % 12 + d.getMinutes() / 60) / 12 * Math.PI * 2, mA = d.getMinutes() / 60 * Math.PI * 2;
    px(c, iso(cx + Math.sin(hA) * .12, 0, cz + Math.cos(hA) * 1.6), '#1d1e33'); px(c, iso(cx + Math.sin(mA) * .25, 0, cz + Math.cos(mA) * 2.6), '#1d1e33');
    for (const [a, b] of [[1, 3.6], [4.4, 7]]) { const span = b - a - .6; const off = ((t * .15) % span); px(c, iso(0, a + .3 + off, 30), '#ffffff'); px(c, iso(0, a + .45 + off, 30), '#ffffff'); px(c, iso(0, a + .38 + off, 31), '#ffffff'); }
  }

  function drawOverlay(now: number) {
    const c = ctx;
    if (!mini) {
      // room labels
      c.textAlign = 'center'; c.textBaseline = 'middle';
      for (const r of ROOMS) {
        const label = lang === 'ta' ? r.ta : r.en; c.font = fnt(label, 16, 600, 'pix');
        const p = iso((r.x0 + r.x1) / 2, r.y1 - .8); const w = c.measureText(label).width + 16;
        c.fillStyle = 'rgba(10,11,22,.66)'; rr(c, p[0] * S - w / 2, p[1] * S - 11, w, 22, 11); c.fill(); c.strokeStyle = r.edge + '66'; c.lineWidth = 1; c.stroke(); c.fillStyle = r.edge; c.fillText(label, p[0] * S, p[1] * S + 1);
      }
      // signs, stage labels, verification panel
      wallText('TN POLICE · CYBER CRIME WING', 13.8, 36.6, 12, '#e8d49a', 'x', 600);
      wallText('சைபர் குற்றப் பிரிவு', 13.8, 31.8, 12, '#f4e6b8', 'x', 600);
      const SL = lang === 'ta' ? STAGES_TA : STAGES_EN;
      SL.forEach((n, k) => { const done = office.stageCount[k] > 0 && !(k === office.stage && now - office.stageAt < 4500), curS = k === office.stage && now - office.stageAt < 4500;
        wallText(n, KX(k) + KW / 2, lang === 'ta' ? (k % 2 ? 31.2 : 34.8) : 33.2, lang === 'ta' ? 9 : 10, done ? '#86efac' : curS ? '#fde68a' : '#8b90b8', 'y', 600); });
      wallText(lang === 'ta' ? 'சரிபார்ப்பு' : 'VERIFIED', 23.5, 33.8, 12, '#7fb6c4', 'y', 600);
      const v = office.ver, ok = v && v.passed === v.checked;
      wallText(v ? `${v.passed}/${v.checked}` : '--', 23.5, 26.5, 30, !v ? '#2f4a55' : ok ? '#4ade80' : '#f87171', 'y', 600);
      wallText(v ? (lang === 'ta' ? 'உண்மைகள் சரிபார்ப்பு' : 'facts checked') : (lang === 'ta' ? 'காத்திருக்கிறது' : 'awaiting a verified answer'), 23.5, 20.5, 9, '#6f93a0', 'y', 400);
    }
    // tags and bubbles (lower characters draw on top); room labels are obstacles for them
    const order = [...AG].sort((a, b) => b.sy - a.sy); const placed: { x: number; y: number; w: number; h: number }[] = [];
    if (!mini) for (const r of ROOMS) { const label = lang === 'ta' ? r.ta : r.en; c.font = fnt(label, 16, 600, 'pix'); const p = iso((r.x0 + r.x1) / 2, r.y1 - .8); const w = c.measureText(label).width + 16; placed.push({ x: p[0] * S - w / 2, y: p[1] * S - 11, w, h: 22 }); }
    c.textAlign = 'left'; c.textBaseline = 'middle';
    for (const a of order) {
      const hasB = !!(a.bubble && a.bubble.until > now), hasE = !!(a.emote && a.emote.until > now);
      if (mini && a.status === 'idle' && !hasB && !hasE) continue;
      const hx = a.sx * S; let hy = Math.max((a.sy - 32) * S, 14 * FK);
      const name = lang === 'ta' ? a.ta : a.en; c.font = fnt(name, 14 * FK, 500, 'mono');
      const th = Math.round(21 * FK), tw = c.measureText(name).width + 22 * FK;
      for (let i = 0; i < 4; i++) { const hit = placed.find(p => hx - tw / 2 < p.x + p.w && hx + tw / 2 > p.x && hy - th / 2 < p.y + p.h && hy + th / 2 > p.y); if (!hit) break; hy = hit.y - th * .62; }
      placed.push({ x: hx - tw / 2, y: hy - th / 2, w: tw, h: th });
      c.fillStyle = 'rgba(12,13,26,.88)'; rr(c, hx - tw / 2, hy - th / 2, tw, th, th / 2); c.fill(); c.strokeStyle = a.shirt + 'cc'; c.lineWidth = 1; c.stroke();
      c.fillStyle = STATUS_COL[a.status] || '#666c93'; c.beginPath(); c.arc(hx - tw / 2 + 8 * FK, hy, 3.5 * FK, 0, 7); c.fill();
      c.fillStyle = '#e8e9f6'; c.fillText(name, hx - tw / 2 + 15 * FK, hy + 1);
      if (hasB) {
        const bt = txt(a.bubble!.text); c.font = fnt(bt, 15 * FK, 400, 'mono');
        const lh = Math.round(19 * FK), lines = wrap(c, bt, (mini ? 300 : 250)); const bw = Math.max(...lines.map(l => c.measureText(l).width)) + 18 * FK, bh = lines.length * lh + 10 * FK;
        const bx = Math.max(4, Math.min(LW * S - bw - 4, hx - bw / 2)); let by = hy - th / 2 - 5 * FK - bh; let below = false;
        for (let i = 0; i < 6; i++) { const hit = placed.find(p => bx < p.x + p.w && bx + bw > p.x && by < p.y + p.h && by + bh > p.y); if (!hit) break; by = hit.y - bh - 4; }
        if (by < 3) { by = hy + th / 2 + 6 * FK; below = true; } // no room above (top of the room): hang the bubble under the tag
        placed.push({ x: bx, y: by, w: bw, h: bh });
        const pop = easeBack((now - a.bubble!.start) / 200), fade = Math.min(1, (a.bubble!.until - now) / 250);
        c.save(); c.globalAlpha = Math.max(0, fade); c.translate(hx, by + bh); c.scale(pop, pop); c.translate(-hx, -(by + bh));
        const k = a.bubble!.kind, border = k === 'err' ? '#f87171' : k === 'ok' ? '#4ade80' : k === 'work' ? '#fbbf24' : a.shirt;
        c.save(); c.shadowColor = 'rgba(0,0,0,.45)'; c.shadowBlur = 10; c.shadowOffsetY = 3; c.fillStyle = '#f6f6fb'; rr(c, bx, by, bw, bh, 8 * FK); c.fill(); c.restore();
        c.strokeStyle = border; c.lineWidth = 2; rr(c, bx, by, bw, bh, 8 * FK); c.stroke();
        if (!below) { c.fillStyle = '#f6f6fb'; c.beginPath(); c.moveTo(hx - 5 * FK, by + bh - 1); c.lineTo(hx + 5 * FK, by + bh - 1); c.lineTo(hx, Math.min(by + bh + 7 * FK, hy - th / 2)); c.fill(); }
        c.fillStyle = '#1b1c2e'; c.textBaseline = 'middle'; lines.forEach((l, i) => c.fillText(l, bx + 9 * FK, by + 5 * FK + lh / 2 + i * lh));
        c.restore();
      } else if (hasE) {
        const pop = easeBack((now - a.emote!.start) / 220), fade = Math.min(1, (a.emote!.until - now) / 300), ey = hy - th - 6 * FK - Math.min(8, (now - a.emote!.start) / 60);
        c.save(); c.globalAlpha = Math.max(0, fade); c.translate(hx, ey); c.scale(pop, pop); c.fillStyle = a.emote!.col; c.beginPath(); c.arc(0, 0, 11 * FK, 0, 7); c.fill();
        drawIcon(c, a.emote!.icon, 11 * FK); c.restore(); c.textAlign = 'left';
      }
    }
  }

  function glow(x: number, y: number, z: number, r: number, rgb: string, al: number, flat?: boolean) {
    r = r * S / 2; const p = iso(x, y, z), X = p[0] * S, Y = p[1] * S; ctx.save(); ctx.translate(X, Y); if (flat) ctx.scale(1, .5);
    const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, r); gr.addColorStop(0, `rgba(${rgb},${al})`); gr.addColorStop(1, `rgba(${rgb},0)`); ctx.fillStyle = gr; ctx.fillRect(-r, -r, 2 * r, 2 * r); ctx.restore();
  }
  let backdrop: HTMLCanvasElement | null = null;
  function drawBackdrop() {
    if (!backdrop) {
      backdrop = document.createElement('canvas'); backdrop.width = cv.width; backdrop.height = cv.height; const b = backdrop.getContext('2d')!;
      const gr = b.createRadialGradient(cv.width * .5, cv.height * .45, 60 * S / 2, cv.width * .5, cv.height * .5, cv.width * .7); gr.addColorStop(0, '#1a2140'); gr.addColorStop(.55, '#111428'); gr.addColorStop(1, '#090a14');
      b.fillStyle = gr; b.fillRect(0, 0, cv.width, cv.height);
      for (let i = 0; i < 110; i++) { const v = Math.sin(i * 91.7) * 43758.5, u = Math.sin(i * 33.3) * 12543.1; const x = (v - Math.floor(v)) * cv.width, y = (u - Math.floor(u)) * cv.height; b.fillStyle = `rgba(190,200,255,${.05 + (i % 5) * .03})`; b.fillRect(x, y, i % 7 ? 1 : 2, i % 7 ? 1 : 2); }
      const c0 = iso(GW / 2 + 1.2, GH / 2 + 1.2, -14); b.save(); b.translate(c0[0] * S, c0[1] * S); b.scale(1, .5);
      const sh = b.createRadialGradient(0, 0, 80 * S / 2, 0, 0, 620 * S / 2); sh.addColorStop(0, 'rgba(0,0,0,.6)'); sh.addColorStop(1, 'rgba(0,0,0,0)'); b.fillStyle = sh; b.fillRect(-640 * S, -640 * S, 1280 * S, 1280 * S); b.restore();
    }
    ctx.drawImage(backdrop, 0, 0);
  }
  function drawLighting(t: number) {
    ctx.save(); ctx.globalCompositeOperation = 'lighter';
    for (const r of ROOMS) glow((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, 0, r.id === 'server' ? 150 : 230, r.id === 'dispatch' ? '255,214,170' : '225,230,255', r.id === 'server' ? .03 : .06, true);
    glow(2.6, 4.6, 0, 190, '150,195,255', .10, true); glow(0, 2.3, 25, 70, '170,210,255', .14); glow(0, 5.7, 25, 70, '170,210,255', .14);
    for (const k in DESKS) { const d = DESKS[k]; if (deskOn(d)) { glow(d.x + 1, d.y + .5, 12, 62, '110,200,255', .30); glow(d.x + 1, d.y + 1.3, 0, 70, '110,200,255', .10, true); if (d.lamp) glow(d.x + .27, d.y + .26, 14, 34, '255,220,140', .35); } }
    const rm = rack.mode, rc = rm === 'busy' ? '251,191,36' : rm === 'fail' ? '248,113,113' : '74,222,128', ra = rm === 'busy' ? .16 + .08 * Math.sin(t * 8) : rm === 'idle' ? .07 : .24;
    glow(25.5, 13.6, 14, 230, rc, ra); glow(25.5, 14.5, 0, 230, rc, ra * .6, true);
    glow(13.5, 18.5, 23, 120, '255,196,120', .34); glow(13.6, 18.8, 0, 170, '255,196,120', .16, true); glow(18.4, 10.9, 15, 70, '150,200,255', .22);
    glow(0, 13.8, 36, 150, '232,212,154', .10);
    const v = office.ver; if (v && v.checked > 0) glow(23.5, 0, 25, 150, v.passed === v.checked ? '74,222,128' : '248,113,113', .14);
    if (office.stage >= 0 && performance.now() - office.stageAt < 4500) glow(KX(office.stage) + KW / 2, 0, 24, 80, '251,191,36', .12);
    ctx.globalCompositeOperation = 'source-over';
    for (let i = 0; i < 16; i++) { const ph = (t * .05 + i * .137) % 1, y0 = 1.2 + ((i * 2.3) % 5.6), p = iso(.3 + ph * 4.4, y0 + ph * 1.4, 22 - ph * 20 + Math.sin(t * .8 + i) * 2); ctx.fillStyle = `rgba(210,230,255,${.28 * Math.sin(ph * Math.PI)})`; ctx.fillRect(p[0] * S, p[1] * S, 2, 2); }
    ctx.restore();
  }
  function drawVignette() {
    const vg = ctx.createRadialGradient(cv.width / 2, cv.height * .5, cv.height * .45, cv.width / 2, cv.height * .5, cv.width * .72); vg.addColorStop(0, 'rgba(6,7,16,0)'); vg.addColorStop(1, 'rgba(6,7,16,.55)'); ctx.fillStyle = vg; ctx.fillRect(0, 0, cv.width, cv.height);
  }

  // ── camera ──
  const cam = { z: 1, x: 0, y: 0, tz: 1, tx: 0, ty: 0 };
  const clampCam = () => { cam.tz = Math.max(1, Math.min(3, cam.tz)); cam.tx = Math.min(0, Math.max(cv.width * (1 - cam.tz), cam.tx)); cam.ty = Math.min(0, Math.max(cv.height * (1 - cam.tz), cam.ty)); };
  function zoomAt(cx: number, cy: number, nz: number) { nz = Math.max(1, Math.min(3, nz)); const wx = (cx - cam.tx) / cam.tz, wy = (cy - cam.ty) / cam.tz; cam.tz = nz; cam.tx = cx - wx * nz; cam.ty = cy - wy * nz; clampCam(); kick(); }

  // ── frame ──
  let lastT = performance.now(), lastDraw = 0, raf = 0, started = false, paused = false, visible = true, destroyed = false;
  const minGap = mini ? 1000 / 24 : 1000 / 40;
  const active = () => started && !paused && visible && !document.hidden && !destroyed;
  function hasWork(now: number) {
    return steps.length > 0 || timers.length > 0 || now < office.busyUntil || office.fx.length > 0 || office.confetti.length > 0 || Math.abs(cam.tz - cam.z) > .002 || Math.abs(cam.tx - cam.x) > .5 || Math.abs(cam.ty - cam.y) > .5
      || AG.some(a => a.path.length > 0 || a.queue.length > 0 || a.cur || (a.bubble && a.bubble.until > now) || (a.emote && a.emote.until > now) || a.jump > 0 || a.shake > 0)
      || (rack.until > 0);
  }
  function render(now: number, dt: number, advance = true) {
    const t = now / 1000;
    if (advance) {
      for (let i = timers.length - 1; i >= 0; i--) if (now >= timers[i].at) { const f = timers[i].fn; timers.splice(i, 1); try { f(); } catch (e) { console.warn(e); } }
      tickSched(now);
      if (dt > 0) AG.forEach(a => updateAgent(a, dt, now));
      if (rack.until && now > rack.until && rack.mode !== 'busy') { rack.mode = 'idle'; rack.until = 0; }
    }
    g.clearRect(0, 0, LW, LH); g.drawImage(st, 0, 0); drawWallLive(g, t, now);
    const items: { k: number; d: (c: CanvasRenderingContext2D, t: number) => void }[] = OBJ.map(o => ({ k: o.key, d: o.draw }));
    AG.forEach(a => items.push({ k: a.x + a.y + 1.02, d: (c, tt) => drawChar(c, a, tt) }));
    items.sort((p, q) => p.k - q.k).forEach(it => it.d(g, t));
    office.confetti = office.confetti.filter(p => (p.life -= dt) > 0);
    for (const p of office.confetti) { if (p.y > p.floor) { p.vy = 0; p.vx = 0; } else p.vy += 60 * dt; p.x += p.vx * dt; p.y += p.vy * dt; g.fillStyle = p.c; g.fillRect(Math.round(p.x), Math.round(p.y), 2, 2); }
    office.fx = office.fx.filter(f => now - f.start < f.dur);
    for (const f of office.fx) {
      const k = (now - f.start) / f.dur;
      if (f.type === 'doc') {
        const e2 = k * k * (3 - 2 * k), x = f.from[0] + (f.to[0] - f.from[0]) * e2 + .5, y = f.from[1] + (f.to[1] - f.from[1]) * e2 + .5, q = iso(x, y, 14 + Math.sin(k * Math.PI) * 12);
        g.fillStyle = 'rgba(0,0,0,.25)'; const sh = iso(x, y, 0); g.fillRect(Math.round(sh[0]) - 2, Math.round(sh[1]), 4, 2);
        g.fillStyle = '#f4f1e8'; g.fillRect(Math.round(q[0]) - 2, Math.round(q[1]) - 3, 5, 6); g.fillStyle = '#9aa0c3'; g.fillRect(Math.round(q[0]) - 1, Math.round(q[1]) - 1, 3, 1); g.fillRect(Math.round(q[0]) - 1, Math.round(q[1]) + 1, 3, 1);
      } else if (f.type === 'mark') {
        const w = .5 - .3 * k; g.strokeStyle = `rgba(232,212,154,${1 - k})`; g.lineWidth = 1; g.beginPath();
        const P = [iso(f.x + .5, f.y + .5 - w), iso(f.x + .5 + w, f.y + .5), iso(f.x + .5, f.y + .5 + w), iso(f.x + .5 - w, f.y + .5)]; g.moveTo(P[0][0], P[0][1]); P.slice(1).forEach(q => g.lineTo(q[0], q[1])); g.closePath(); g.stroke();
      } else if (f.type === 'stamp') {
        const drop = k < .25 ? 8 * (1 - k / .25) : 0, p = iso(f.x, f.y, 8 + drop), al = k < .6 ? 1 : 1 - (k - .6) / .4;
        g.globalAlpha = al; g.fillStyle = '#f4f1e8'; g.fillRect(Math.round(p[0]) - 5, Math.round(p[1]) - 2, 10, 5); g.fillStyle = f.col; g.fillRect(Math.round(p[0]) - 3, Math.round(p[1]) - 1, 6, 3);
        if (drop > 0) { g.fillStyle = '#3a3d58'; g.fillRect(Math.round(p[0]) - 2, Math.round(p[1]) - 7, 4, 5); } g.globalAlpha = 1;
      }
    }
    const ck = Math.min(1, dt * 9); if (dt === 0) { cam.z = cam.tz; cam.x = cam.tx; cam.y = cam.ty; } else { cam.z += (cam.tz - cam.z) * ck; cam.x += (cam.tx - cam.x) * ck; cam.y += (cam.ty - cam.y) * ck; }
    clampCam();
    ctx.setTransform(1, 0, 0, 1, 0, 0); drawBackdrop();
    ctx.setTransform(cam.z, 0, 0, cam.z, Math.round(cam.x), Math.round(cam.y));
    ctx.imageSmoothingEnabled = false; ctx.drawImage(lo, 0, 0, LW * S, LH * S);
    drawLighting(t); drawOverlay(now);
    ctx.setTransform(1, 0, 0, 1, 0, 0); drawVignette();
  }
  function loop(now: number) {
    raf = 0;
    if (!active()) return;
    if (now - lastDraw >= minGap - 2) {
      const dt = Math.min(.05, (now - lastT) / 1000); lastT = now; lastDraw = now;
      render(now, dt);
    }
    // reduced motion: keep looping only while a real event is being played; otherwise stay on the static frame
    if (reduced && !hasWork(now)) return;
    raf = requestAnimationFrame(loop);
  }
  function kick() {
    if (destroyed || !started) return;
    if (active()) { if (!raf) { lastT = performance.now(); raf = requestAnimationFrame(loop); } return; }
    if (visible && !document.hidden) renderOnce(); // paused: refresh the frozen frame (language / zoom change)
  }
  function renderOnce() { if (!destroyed) { try { render(performance.now(), 0, false); } catch (e) { console.warn(e); } } }
  const onVis = () => { if (!document.hidden) kick(); };
  document.addEventListener('visibilitychange', onVis);

  // ── pointer: drag to pan when zoomed, double-click / ctrl+wheel to zoom ──
  const toWorld = (e: { clientX: number; clientY: number }) => { const r = cv.getBoundingClientRect(); return { cx: (e.clientX - r.left) * (cv.width / r.width), cy: (e.clientY - r.top) * (cv.height / r.height) }; };
  let drag: { x: number; y: number; tx: number; ty: number } | null = null;
  const onDown = (e: PointerEvent) => { const w = toWorld(e); drag = { x: w.cx, y: w.cy, tx: cam.tx, ty: cam.ty }; try { cv.setPointerCapture(e.pointerId); } catch { /* ignore */ } };
  const onMove = (e: PointerEvent) => { if (!drag) { cv.style.cursor = cam.tz > 1 ? 'grab' : 'default'; return; } const w = toWorld(e); if (cam.tz > 1) { cam.tx = drag.tx + (w.cx - drag.x); cam.ty = drag.ty + (w.cy - drag.y); clampCam(); cam.x = cam.tx; cam.y = cam.ty; cv.style.cursor = 'grabbing'; kick(); } };
  const onUp = () => { drag = null; };
  const onDbl = (e: MouseEvent) => { const w = toWorld(e); zoomAt(w.cx, w.cy, cam.tz > 1.4 ? 1 : 2); };
  const onWheel = (e: WheelEvent) => { if (!(e.ctrlKey || e.metaKey)) return; e.preventDefault(); const w = toWorld(e); zoomAt(w.cx, w.cy, cam.tz * (e.deltaY < 0 ? 1.2 : 1 / 1.2)); };
  if (!mini) { cv.addEventListener('pointerdown', onDown); cv.addEventListener('pointermove', onMove); cv.addEventListener('pointerup', onUp); cv.addEventListener('dblclick', onDbl); cv.addEventListener('wheel', onWheel, { passive: false }); cv.style.touchAction = 'none'; }

  drawStatic();
  // fonts: make sure canvas text uses the bundled faces as soon as they are ready
  const FONT_SPECS = ['600 15px "Pixelify Sans"', '400 14px "IBM Plex Mono"', '500 13px "IBM Plex Mono"', '400 14px "Noto Sans Tamil"', '600 14px "Noto Sans Tamil"'];
  if (document.fonts) Promise.all(FONT_SPECS.map(f => document.fonts.load(f, 'AaசைTN').catch(() => null))).then(() => { if (started && !raf) kick(); });

  return {
    start() { if (started) return; started = true; renderOnce(); kick(); },
    stop() { started = false; if (raf) { cancelAnimationFrame(raf); raf = 0; } },
    destroy() {
      destroyed = true; started = false; if (raf) cancelAnimationFrame(raf); raf = 0; document.removeEventListener('visibilitychange', onVis);
      cv.removeEventListener('pointerdown', onDown); cv.removeEventListener('pointermove', onMove); cv.removeEventListener('pointerup', onUp); cv.removeEventListener('dblclick', onDbl); cv.removeEventListener('wheel', onWheel);
    },
    dispatch(ev: RoomEvent) {
      if (destroyed) return;
      if (steps.length > 80) steps.splice(0, steps.length - 60);
      steps.push({ ev, run: makeStep(ev), tries: 0, at: performance.now() });
      kick();
    },
    setLang(l: RoomLang) { lang = l; kick(); },
    setPaused(p: boolean) { paused = p; if (!p) kick(); },
    setVisible(v: boolean) { visible = v; if (v) kick(); },
    setReduced(r: boolean) { reduced = r; kick(); },
    zoom(d: number) { zoomAt(cv.width / 2, cv.height / 2, cam.tz + d); },
    resetView() { cam.tz = 1; cam.tx = 0; cam.ty = 0; kick(); },
  };
}
