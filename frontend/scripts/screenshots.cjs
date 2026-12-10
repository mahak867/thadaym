// Usage: VITE_MOCK=1 npx vite --port 5173 &  then  node scripts/screenshots.cjs
const { chromium } = require('playwright');
const OUT = __dirname + '/../screenshots/';
const BASE = process.env.BASE || 'http://127.0.0.1:5173';
(async () => {
  const browser = await chromium.launch();
  const errors = [];
  for (const lang of ['ta', 'en']) {
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: 1, acceptDownloads: true });
    await ctx.addInitScript(l => localStorage.setItem('thadayam.lang', l), lang);
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(lang + ' pageerror ' + e.message));
    page.on('console', m => { if (m.type() === 'error') errors.push(lang + ' console ' + m.text()); });
    const shot = async n => { await page.waitForTimeout(350); await page.screenshot({ path: `${OUT}${lang}-${n}.png` }); };
    await page.goto(BASE + '/');
    await shot('01-login');
    await page.fill('input[autocomplete=username]', 'io.senthil'); await page.fill('input[type=password]', 'x'); await page.click('button.btn-primary');
    await page.waitForSelector('table.tbl'); await shot('02-cases');
    await page.click('text=CCW/CBE/2026/0451'); await page.waitForSelector('text=airtel_cdr'); await shot('03-files');
    await page.check('thead input[type=checkbox]');
    await page.click('.toolbar .btn-accent'); await page.waitForSelector('.modal'); await shot('04-parse-confirm');
    await page.click('.modal-foot .btn-accent'); await page.waitForSelector('.sum-card'); await page.mouse.wheel(0, 2000); await shot('05-import-summary');
    await page.click('.sum-card .btn-sm >> nth=0');
    await page.waitForSelector('.drawer table', { timeout: 3000 }); await shot('06-rejected-drawer');
    await page.keyboard.press('Escape');
    await page.click('.tabs >> a:nth-child(2)'); await page.waitForSelector('.msg-assistant');
    await page.click('.prompt-chip >> nth=1'); await page.waitForSelector('.msgs .spinner-row'); await shot('07-chat-loading');
    await page.waitForSelector('.msgs .spinner-row', { state: 'detached', timeout: 8000 }); await page.waitForTimeout(300);
    await shot('08-chat-answer');
    await page.click('.msg-assistant >> nth=-1 >> .cite >> nth=0'); await page.waitForSelector('.drawer dl'); await shot('09-chat-source-drawer');
    await page.keyboard.press('Escape');
    for (const [i, tab, name, sel] of [[3, 'money', '10-money', 'svg .medge'], [4, 'links', '11-links', 'canvas'], [5, 'towers', '12-towers', null], [6, 'next', '13-next', '.sug'], [7, 'docs', '15-docs', 'select']]) {
      await page.click(`.tabs >> a:nth-child(${i})`);
      if (tab === 'towers') { await page.click('.toolbar .btn-sm >> nth=0'); await page.waitForSelector('svg circle'); }
      else await page.waitForSelector(sel, { timeout: 8000 });
      await page.waitForTimeout(500); await shot(name);
      if (tab === 'money') { await page.click('svg .medge >> nth=7'); await page.waitForSelector('.drawer dl'); await shot('10b-money-source'); await page.keyboard.press('Escape'); }
    }
    await page.selectOption('.card select >> nth=0', { index: 1 }); await page.click('form .btn-primary >> nth=0');
    await page.waitForSelector('.note-warn'); await shot('16-docs-missing-fields');
    for (const inp of await page.$$('form input[required]')) { if (!(await inp.inputValue())) await inp.fill('9843012345'); }
    await page.click('form .btn-primary >> nth=0'); await page.waitForSelector('text=/v1/'); await shot('17-docs-generated');
    await page.click('.nav a:nth-child(2)'); await page.waitForSelector('.tile'); await shot('18-system');
    await page.evaluate(() => fetch('/api/_mock/set?lock=1'));
    await page.goto(BASE + '/cases'); await page.waitForSelector('.lock', { timeout: 5000 }); await shot('19-lock');
    await page.fill('.lock input[type=password]', 'x'); await page.click('.lock .btn-primary'); await page.waitForSelector('.lock', { state: 'detached' });
    await page.evaluate(() => fetch('/api/_mock/set?eval=0'));
    await page.goto(BASE + '/system'); await page.waitForSelector('text=/No evaluation|மதிப்பீடு நடத்தப்படவில்லை/'); await shot('20-system-no-eval');
    await page.evaluate(() => fetch('/api/_mock/set?eval=1'));
    await page.click('.userbox .btn'); await page.waitForSelector('input[autocomplete=username]');
    await page.fill('input[autocomplete=username]', 'admin'); await page.fill('input[type=password]', 'x'); await page.click('button.btn-primary');
    await page.waitForSelector('.nav a'); await page.click('.nav a:nth-child(1)'); await page.waitForSelector('table.tbl'); await shot('21-admin-audit');
    await page.click('.toolbar .btn-primary'); await page.waitForSelector('.verify-banner'); await shot('22-admin-verify');
    await page.click('.tabs-sub button >> nth=1'); await page.waitForSelector('table.tbl'); await shot('23-admin-users');
    await page.click('.tabs-sub button >> nth=2'); await shot('24-admin-export');
    await ctx.close();
  }
  await browser.close();
  console.log(errors.length ? errors.join('\n') : 'no console errors');
})().catch(e => { console.error(e); process.exit(1); });
