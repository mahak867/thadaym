// Drives the Investigation Room with synthetic bus events (dev server only) and captures screenshots + perf.
// Usage: VITE_MOCK=1 npx vite --port 5173 &  then  node scripts/room-events.cjs
const { chromium } = require('playwright');
const OUT = __dirname + '/../screenshots/';
const BASE = process.env.BASE || 'http://127.0.0.1:5173';
(async () => {
  const browser = await chromium.launch();
  const errors = [];
  for (const lang of ['ta', 'en']) {
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: 1 });
    await ctx.addInitScript(l => localStorage.setItem('thadayam.lang', l), lang);
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(lang + ' pageerror ' + e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(lang + ' console ' + m.text()); });
    await page.goto(BASE + '/');
    await page.fill('input[autocomplete=username]', 'io.senthil'); await page.fill('input[type=password]', 'x'); await page.click('button.btn-primary');
    await page.waitForSelector('table.tbl'); await page.click('text=CCW/CBE/2026/0451'); await page.waitForSelector('text=airtel_cdr');
    await page.click('.tabs >> a:nth-child(8)'); await page.waitForSelector('.room-canvas'); await page.waitForTimeout(800);
    const shot = async n => page.screenshot({ path: `${OUT}room-${lang}-${n}.png` });
    // perf probes
    await page.evaluate(() => {
      window.__long = []; window.__frames = [];
      try { new PerformanceObserver(l => l.getEntries().forEach(e => window.__long.push(Math.round(e.duration)))).observe({ entryTypes: ['longtask'] }); } catch (e) { /* ignore */ }
      let last = performance.now(); const f = n => { window.__frames.push(n - last); last = n; requestAnimationFrame(f); }; requestAnimationFrame(f);
    });
    await page.evaluate(() => {
      const B = window.__roomBus, E = e => B.emit(e);
      E({ type: 'scan', files: 4 });
      E({ type: 'parse', files: [{ name: 'airtel_cdr.csv', record_type: 'CDR', rows_ok: 1180, rows_rejected: 12 }, { name: 'sbi.xlsx', record_type: 'BANK', rows_ok: 340, rows_rejected: 0 }] });
      E({ type: 'question', text: 'Who did the suspect call between 2 am and 4 am?', lang: 'en' });
      E({ type: 'tool', tool: 'calls_in_window', params: {} }); E({ type: 'tool', tool: 'top_contacts', params: {} });
      E({ type: 'tool', tool: 'account_summary', params: {} }); E({ type: 'tool', tool: 'caf_lookup', params: {} });
      E({ type: 'verify', checked: 6, passed: 5, failed: ['x'] });
      E({ type: 'legal' }); E({ type: 'answer', lang: 'en' });
      E({ type: 'document', title: 'Telecom data request (BNSS S.94)', kind: 'LETTER' });
      E({ type: 'audit_verify', ok: true, checked: 47 });
    });
    const marks = [['10-scan-parse', 2200], ['11-question-tools', 4500], ['12-verify', 5200], ['13-document', 5600], ['14-audit', 3000], ['15-after', 4000]];
    for (const [n, w] of marks) { await page.waitForTimeout(w); await shot(n); }
    await page.evaluate(() => window.__roomBus.emit({ type: 'refusal' }));
    await page.waitForTimeout(1200); await shot('16-refusal');
    await page.evaluate(() => window.__roomBus.emit({ type: 'audit_verify', ok: false, checked: 47 }));
    await page.waitForTimeout(2800); await shot('17-audit-broken');
    // pause + zoom
    await page.click('.room-ctl button >> nth=0'); await page.click('.room-ctl button >> nth=0'); await page.waitForTimeout(500); await shot('18-zoom');
    await page.click('.room-ctl button >> nth=3'); await page.waitForTimeout(300);
    console.log(lang, 'paused ok', await page.getAttribute('.room-ctl button >> nth=3', 'aria-pressed'));
    await page.click('.room-ctl button >> nth=3');
    // 5 s perf window during activity
    await page.evaluate(() => { window.__long = []; window.__frames = []; const B = window.__roomBus; B.emit({ type: 'question', text: 'perf', lang: 'en' }); for (const t of ['calls_in_window', 'account_summary', 'caf_lookup', 'top_contacts', 'tower_path']) B.emit({ type: 'tool', tool: t }); B.emit({ type: 'verify', checked: 4, passed: 4, failed: [] }); B.emit({ type: 'answer', lang: 'en' }); });
    await page.waitForTimeout(5000);
    const perf = await page.evaluate(() => { const f = window.__frames.slice(2); f.sort((a, b) => a - b); return { long: window.__long, n: f.length, p50: Math.round(f[f.length >> 1]), p95: Math.round(f[Math.floor(f.length * .95)]), max: Math.round(f[f.length - 1]), over50: f.filter(x => x > 50).length }; });
    console.log(lang, 'PERF', JSON.stringify(perf));
    await ctx.close();
  }
  console.log('ERRORS', JSON.stringify(errors));
  await browser.close();
})();
