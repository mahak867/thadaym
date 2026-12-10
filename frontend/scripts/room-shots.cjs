// Usage: VITE_MOCK=1 npx vite --port 5173 &  then  node scripts/room-shots.cjs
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
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(lang + ' console ' + m.type() + ' ' + m.text()); });
    const shot = async n => { await page.waitForTimeout(300); await page.screenshot({ path: `${OUT}room-${lang}-${n}.png` }); };
    await page.goto(BASE + '/');
    await page.fill('input[autocomplete=username]', 'io.senthil'); await page.fill('input[type=password]', 'x'); await page.click('button.btn-primary');
    await page.waitForSelector('table.tbl');
    await page.click('text=CCW/CBE/2026/0451'); await page.waitForSelector('text=airtel_cdr');
    // chat tab with mini room
    await page.click('.tabs >> a:nth-child(2)'); await page.waitForSelector('.mini-room-canvas');
    await page.waitForTimeout(1500); await shot('01-chat-mini-idle');
    await page.click('.prompt-chip >> nth=1');
    await page.waitForTimeout(1800); await shot('02-chat-mini-working');
    await page.waitForSelector('.msgs .spinner-row', { state: 'detached', timeout: 10000 });
    await page.waitForTimeout(2600); await shot('03-chat-mini-answer');
    // room tab idle
    await page.click('.tabs >> a:nth-child(8)'); await page.waitForSelector('.room-canvas');
    await page.waitForTimeout(500);
    await page.reload(); await page.waitForSelector('.room-canvas'); await page.waitForTimeout(1500); await shot('04-room-idle');
    // go to chat, send question, come back to the room mid-animation
    await page.click('.tabs >> a:nth-child(2)'); await page.waitForSelector('.mini-room-canvas');
    await page.click('.prompt-chip >> nth=3');
    await page.waitForTimeout(2300);
    await page.click('.tabs >> a:nth-child(8)'); await page.waitForSelector('.room-canvas');
    await page.waitForTimeout(1600); await shot('05-room-working');
    await page.waitForTimeout(1500); await shot('06-room-working2');
    await page.waitForTimeout(3500); await shot('07-room-after');
    await ctx.close();
  }
  console.log('ERRORS', JSON.stringify(errors, null, 1));
  await browser.close();
})();
