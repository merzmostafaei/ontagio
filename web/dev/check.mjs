// Opens the console in Chrome (BROWSER=firefox: in Firefox): demo mode first, then a real server with the real agent and an invented log.
//   node web/dev/check.mjs        pictures go to web/dev/shots/. One part only: check.mjs board/cases/soc/agents/real/staff/os/team
// The parts before "os" use the classic dashboard: the pages are the same ones that the windows of the new interface show.
// Nine servers share one throw-away PostgreSQL cluster. CHECK_PORT: first of the nine ports (18091).
// Whatever happens, everything that it starts is stopped and its folder removed; after LIMIT seconds it gives up.
import {spawn, spawnSync} from 'node:child_process';
import {createHmac} from 'node:crypto';
import {appendFileSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium, firefox} from 'playwright-core';

const root = fileURLToPath(new URL('../..', import.meta.url)), shots = join(root, 'web/dev/shots'), py = join(root, '.venv/bin/python');
mkdirSync(shots, {recursive: true});
const tmp = mkdtempSync(join(existsSync('/dev/shm') ? '/dev/shm' : tmpdir(), 'ontagio-check-')), kids = [], browsers = [], LIMIT = 300;
const BOARD = +(process.env.CHECK_PORT || 18091), REAL = BOARD + 1, CASES = BOARD + 2, STAFF = BOARD + 3, INSIDE = BOARD + 4, SOC = BOARD + 5, AGENTS = BOARD + 6, OS = BOARD + 7, TEAM = BOARD + 8;
const own = {ONTAGIO_DATA: join(tmp, 'data'), ONTAGIO_CONFIG: join(tmp, 'settings.local.json'), ONTAGIO_PG_FAST: '1', ONTAGIO_NO_DOWNLOADS: '1'};
const ended = k => k.exitCode !== null || k.signalCode !== null;
let ending;
function finish(code) {             // once: browsers, programs (10 seconds each before force), the database, the folder
  return ending ||= (async () => {
    await Promise.all(browsers.map(b => b.close().catch(() => 0)));
    await Promise.all(kids.map(async k => { if (ended(k)) return; k.kill(); for (let i = 0; i < 100 && !ended(k); i++) await new Promise(r => setTimeout(r, 100)); if (!ended(k)) k.kill('SIGKILL'); }));
    const last = spawnSync(py, ['-m', 'ontagio', 'stop'], {cwd: join(root, 'server'), env: {...process.env, ...own}, timeout: 40000, encoding: 'utf8'});
    if (existsSync(join(tmp, 'data/pg/postmaster.pid'))) { console.log('FAIL the database did not stop: ' + last.stdout + last.stderr); code = 1; } else rmSync(tmp, {recursive: true});
    process.exit(code);
  })();
}
for (const s of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(s, () => finish(130));
setTimeout(() => { console.log(`FAIL not finished after ${LIMIT} seconds`); finish(1); }, LIMIT * 1000).unref();
let failed = 0;
const t0 = Date.now(), check = (n, ok, d = '') => { if (!ok) failed++; console.log(`${ok ? "ok  " : "FAIL"} ${((Date.now() - t0) / 1000).toFixed(1).padStart(5)} ${n}${ok ? "" : " " + d}`); };
function start(args, env = {}, cwd = join(root, 'server')) {
  const k = spawn(py, args, {cwd, env: {...process.env, ...own, ...env}}); k.out = '';
  k.stdout.on('data', d => { k.out += d; }); k.stderr.on('data', d => { k.out += d; }); kids.push(k); return k;
}
const until = async (n, fn, ms = 12000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn().catch(() => 0); if (v) { check(n, true); return v; } await new Promise(r => setTimeout(r, 150)); } check(n, false, 'timeout'); };
// One browser per part, so that the software-drawn map of one does not hold up the others.
// BROWSER=firefox: the same checks in Playwright's Firefox (once: npx playwright-core install firefox).
const FIREFOX = process.env.BROWSER === 'firefox';
const chrome = map => FIREFOX ? firefox.launch() : chromium.launch({executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: map ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : ['--disable-gpu']});
const problems = [];
async function open(browser, port, size, map = true, ui = 'classic', enter = true) {
  const ctx = await browser.newContext({viewport: size, reducedMotion: 'reduce', acceptDownloads: true}), p = await ctx.newPage();
  if (ui === 'classic') await p.addInitScript(() => { localStorage.setItem('ontagio-ui', 'classic'); });
  if (!map) await p.addInitScript(() => { const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...a) { return /webgl/.test(kind) ? null : get.call(this, kind, ...a); }; });
  p.on('pageerror', e => problems.push('page: ' + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/status of 40[01] /.test(m.text()) && (map || !/WebGL/.test(m.text()))) problems.push(m.text()); });
  p.on('request', r => { if (!r.url().startsWith(`http://localhost:${port}`) && !/^(blob|data):/.test(r.url())) problems.push('outside request ' + r.url()); });
  await p.goto(`http://localhost:${port}`);
  if (!enter) return p;
  await p.waitForSelector('#enter:visible, #email:visible'); if (await p.isVisible('#enter')) await p.click('#enter');
  return p;
}
const first = async (p, mail, pw) => { await p.fill('#email', mail); await p.fill('#password', pw); await p.click('#loginForm button.btn'); };
const linkIn = text => /http:\/\/localhost\S+\/link#\S+/.exec(text)[0];
// Password, then the link from the message in ANOTHER browser, then the number.
async function login(p, mail, pw, lastMail, shot) {
  await first(p, mail, pw); await p.waitForSelector('#number');
  const number = (await p.textContent('#number')).trim(), other = await p.context().browser().newContext({viewport: {width: 390, height: 800}}), q = await other.newPage();
  await q.goto(linkIn(await lastMail())); await q.waitForSelector('#yes');
  if (shot) { await p.screenshot({path: join(shots, 'login-number.png')}); await q.screenshot({path: join(shots, 'link.png')}); check('opening the link lets nobody in', await p.isVisible('#number') && !(await p.isVisible('#app'))); }
  await q.fill('#number', number); await q.click('#yes button'); await q.waitForSelector('#done');
  await p.waitForSelector('#app:not([hidden]), #os:not([hidden])'); await other.close();
}
function totp(secret) {
  const bits = [...secret.trim()].map(c => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join(''), key = Buffer.from(bits.match(/.{8}/g).map(b => parseInt(b, 2)));
  const step = Buffer.alloc(8); step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const h = createHmac('sha1', key).update(step).digest(), at = h[19] & 15; return String((h.readUInt32BE(at) & 0x7fffffff) % 1e6).padStart(6, '0');
}
const wide = {width: 1440, height: 900};
// The parts are independent; each has its own server and browser.
async function demoServer(port) {
  const d = start(['-m', 'ontagio', 'serve', '--demo', '--port', String(port)], {ONTAGIO_DB: `ontagio_demo_${port}`});
  await until(`demo starts (${port})`, async () => (await fetch(`http://localhost:${port}/healthz`)).ok, 30000);
  const pw = /demo@example\.com\s+(\S+)/.exec(d.out)[1], mails = async () => { await new Promise(r => setTimeout(r, 300)); return (await (await fetch(`http://localhost:${port}/demo/mail.json`)).json())[0].text; };
  return {pw, mails};
}
async function board(browser) {
  const {pw, mails} = await demoServer(BOARD);
  const p = await open(browser, BOARD, wide);
  await p.screenshot({path: join(shots, 'login.png')});
  await p.fill('#email', 'demo@example.com'); await p.fill('#password', 'wrong'); await p.click('#loginForm button.btn');
  await until('wrong password is refused', async () => (await p.textContent('#toast')).includes('incorrectos'));
  await login(p, 'demo@example.com', pw, mails, true);
  await p.waitForTimeout(1200);
  await p.screenshot({path: join(shots, 'panel.png')});
  check('demo mark', await p.isVisible('#demo'));
  check('eight widgets', await p.locator('.grid-stack-item').count() === 8);
  const box = await p.locator('#holder canvas').boundingBox(), body = await p.locator('.widget.map .wbody').boundingBox();
  check('the map fills its widget', Math.abs(box.width - body.width) < 3 && Math.abs(box.height - body.height) < 3);
  check('the metrics fit', await p.evaluate(() => { const b = document.querySelector('[data-w=stats] .wbody'); return b.scrollHeight <= b.clientHeight; }));
  await p.click('[data-view=graph]'); await p.waitForTimeout(500);
  await p.locator('.widget.map').screenshot({path: join(shots, 'graph.png')});
  await p.evaluate(() => { document.querySelector('#sec-panel').scrollTop = 9999; }); await p.waitForTimeout(200);
  await p.screenshot({path: join(shots, 'panel-bottom.png')});
  await p.evaluate(() => { document.querySelector('#sec-panel').scrollTop = 0; });
  await p.click('[data-w=stats] [data-rm]');
  check('a widget can be removed', await p.locator('.grid-stack-item').count() === 7);
  await p.click('[data-act=add]'); await p.click('[data-add=stats]');
  check('and added again', await p.locator('[data-w=stats]').count() === 1);
  const saved = p.waitForResponse(r => r.url().endsWith('/api/layout') && r.request().postData().includes('logs'));
  await p.click('[data-preset=incidente]'); await saved;
  await p.reload(); await p.waitForSelector('.grid-stack-item');
  check('the layout is remembered', await p.locator('.grid-stack-item').count() === 5);
  await p.click('[data-w=threat] [data-mx]'); await p.waitForTimeout(100);
  check('enlarge', (await p.locator('.widget.max').boundingBox()).width > 1000);
  await p.keyboard.press('Escape');
  const dl = p.waitForEvent('download'); await p.click('[data-w=tk] [data-ex]');
  check('CSV', readFileSync(await (await dl).path(), 'utf8').includes('#1'));
  await p.context().close();
}
async function cases(browser) {
  const {pw, mails} = await demoServer(CASES); let p = await open(browser, CASES, wide, false), dl; await login(p, 'demo@example.com', pw, mails);
  for (const s of ['agentes', 'vpn', 'incidentes', 'tickets', 'guia', 'ajustes', 'planes']) { await p.click(`[data-sec=${s}]`); await p.waitForTimeout(80); await p.screenshot({path: join(shots, s + '.png')}); }
  check('the plans page is a test, and says what is only planned', (await p.textContent('#billingTest')).includes('no se cobra nada') && /Plazos DORA \(no revisados por un abogado\)\s*previsto/.test(await p.textContent('#content')));
  await p.click('[data-plan=dora]'); await p.fill('#acPw', pw); await p.click('#billForm button.btn'); await p.waitForSelector('[data-r=paid]');
  check('the test payment page', (await p.textContent('.demo')).includes('TEST') && (await p.textContent('#amount')).includes('390')); await p.screenshot({path: join(shots, 'billing-test.png')});
  await p.click('[data-r=paid]'); await p.waitForSelector('#done'); await p.click('a[href="/"]'); await p.waitForSelector('#app:not([hidden])'); await p.click('[data-sec=planes]');
  check('paid: the plan changed', /Plan actual\s*DORA/.test(await p.textContent('#billing')) && (await p.textContent('#billing')).includes('activa') && (await p.textContent('#billingHistory')).includes('Pago recibido'));
  await p.click('[data-bill=cancel]'); await p.fill('#acPw', pw); await p.click('#billForm button.btn'); await until('cancelled at the end of the period', async () => (await p.textContent('#billing')).includes('Sigue activa hasta'));
  await p.click('#lang [data-l=en]'); check('the plans in English', /DORA deadlines \(not legally checked\)\s*planned/.test(await p.textContent('#content')) && /Current plan\s*DORA/.test(await p.textContent('#billing')) && (await p.textContent('#content')).includes('Payment received')); await p.screenshot({path: join(shots, 'billing-en.png')}); await p.click('#lang [data-l=es]');
  await p.click('[data-sec=guia]'); await p.click('[data-mcp=new]'); await p.fill('#mcpName', 'IA <b>x</b>'); await p.fill('#acPw', pw); await p.click('#mcpForm button.btn'); await p.waitForSelector('#mcpToken');
  const key = await p.textContent('#mcpToken'), ask = () => fetch(`http://localhost:${CASES}/mcp`, {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + key, 'MCP-Protocol-Version': '2025-11-25'},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'get_overview'}})});
  check('an AI can read with its key', (await (await ask()).json()).result.structuredContent.live_breach_cases === 1);
  await p.click('[data-act=close]'); await p.click('[data-sec=tickets]'); await p.click('[data-sec=guia]');
  await until('the page shows what the AI read', async () => (await p.textContent('#mcpCalls')).includes('Estado general') && (await p.textContent('#mcpKeys')).includes('IA <b>x</b>'));
  check('the key is not shown again', !(await p.content()).includes(key));
  await p.screenshot({path: join(shots, 'mcp.png'), fullPage: true}); await p.locator('#mcp').screenshot({path: join(shots, 'mcp-card.png')});
  await p.click('#mcpKeys [data-mcp=revoke]'); await p.click('#dlg [data-mcp=yes]'); await until('the key is revoked', async () => (await p.textContent('#mcpKeys')).includes('anulada') && (await ask()).status === 401);
  await p.click('[data-sec=tickets]'); await p.click('.kan .kc:has-text("Nuevo puerto")'); await p.click('[data-tact=resolved]'); await until('a ticket is closed', async () => p.locator('.kcol:nth-child(4) .kc:has-text("Nuevo puerto")').count());
  await p.click('.kcol:nth-child(4) .kc:has-text("Nuevo puerto")'); check('a closed ticket still has the breach form, and nothing else', (await p.textContent('#dlg')).includes('El ticket sigue cerrado') && await p.locator('#dlg [data-tact]').count() === 1);
  await p.locator('#dlg').screenshot({path: join(shots, 'ticket-closed-breach.png')}); await p.click('[data-tact=breach]'); await p.waitForSelector('#caseForm'); await p.click('[data-act=close]'); await p.click('[data-sec=tickets]');
  check('the case is open, the ticket stays closed', /brecha/.test(await p.textContent('.kcol:nth-child(4) .kc:has-text("Nuevo puerto")')));
  await p.click('[data-sec=incidentes]'); await p.click('.card [data-case="1"]');
  await p.fill('#f_measures', 'Clave cambiada <b>x</b>'); await p.click('#caseForm button.btn:not([type=button])');
  await until('the draft is saved', async () => (await p.textContent('#toast')).includes('Guardado') && await p.inputValue('#f_measures') === 'Clave cambiada <b>x</b>');
  await p.click('[data-cact=approve]'); await until('a person approves', async () => p.isVisible('[data-cact=notified]'));
  check('the case history names the person', /borrador guardado[^]*demo@example.com/.test(await p.textContent('#history')));
  await p.screenshot({path: join(shots, 'case.png')});
  dl = p.waitForEvent('download'); await p.click('[data-cact=pdf]');
  const file = readFileSync(await (await dl).path()); writeFileSync(join(shots, 'case.pdf'), file);
  check('PDF', file.subarray(0, 5).toString() === '%PDF-');
  await p.click('[data-act=close]'); await p.click('[data-l=en]'); await p.click('.card [data-case="1"]'); check('in English too, the PDF is in Spanish unless a person changes it', await p.inputValue('#pdfLang') === 'es' && (await p.textContent('#dlg')).includes('GDPR Art. 33 draft'));
  const report = async code => { await p.selectOption('#pdfLang', code); const d = p.waitForEvent('download'); await p.click('[data-cact=pdf]'); return readFileSync(await (await d).path()).toString('latin1'); };
  const inSpanish = await report('es'), inEnglish = await report('en'); await p.locator('#dlg').screenshot({path: join(shots, 'case-language.png')});
  check('the PDF of a case in Spanish', inSpanish.includes('Aprobado por') && inSpanish.includes('Posibles consecuencias') && !/Approved by|PENDING|Nature of/.test(inSpanish));
  check('the PDF of a case in English', inEnglish.includes('Approved by') && inEnglish.includes('Nature of the breach') && !/Aprobado|PENDIENTE|Naturaleza/.test(inEnglish));
  await p.selectOption('#pdfLang', 'es'); await p.click('[data-cact=pdf]'); await p.click('[data-act=close]'); await p.click('[data-l=es]'); await p.click('.card [data-case="1"]');
  const pdfState = async () => { const d = p.waitForEvent('download'); await p.click('[data-cact=pdf]'); return readFileSync(await (await d).path()).toString('latin1'); };
  await p.click('summary:has-text("No hay que notificar")'); await p.fill('#reason', 'Era una prueba nuestra'); await p.click('[data-cact=dismiss]');
  await until('a case is dismissed', async () => p.locator('#reopen').count()); check('the PDF says that it is not notified', (await pdfState()).includes('NO SE NOTIFICA'));
  await p.click('#reopen summary'); await p.locator('#dlg').screenshot({path: join(shots, 'case-reopen.png')});
  await p.fill('#reason', 'Fue un error de Marta'); await p.click('[data-cact=reopen]');
  await until('a case dismissed by mistake is open again and must be approved again', async () => p.isVisible('[data-cact=approve]') && /reabierto: Fue un error de Marta/.test(await p.textContent('#history')) && /Era una prueba nuestra/.test(await p.textContent('#history')));
  check('its clock goes on, and the PDF is a draft again', (await p.locator('#dlg .cd').count()) === 1 && (await pdfState()).includes('BORRADOR SIN APROBAR'));
  await p.click('[data-act=close]');
  await p.click('[data-sec=tickets]'); await p.click('.kan [data-ticket]:has-text("SIP")'); await p.click('[data-rsnew]'); await p.click('[data-rspick=block_address]');
  check('the form knows the address and says simulation', await p.inputValue('#rsParam') === '198.51.100.23' && (await p.textContent('#dlg')).includes('SIMULACIÓN'));
  await p.fill('#rsParam', '127.0.0.1'); await p.click('#rsForm button.btn'); await until('a dangerous address is refused with the reason', async () => (await p.textContent('#rsError')).includes('propio servidor'));
  const no = problems.findIndex(x => /status of 400/.test(x)); if (no >= 0) problems.splice(no, 1);           // the browser reports that one refusal
  await p.fill('#rsParam', '198.51.100.23'); await p.click('#rsForm button.btn'); await p.waitForSelector('#rsDecide');
  check('the preview shows the commands', (await p.textContent('#dlg pre')).includes('198.51.100.23 drop'));
  await p.screenshot({path: join(shots, 'response.png')});
  await p.fill('#acPw', pw); await p.click('[data-rsd=approve]'); await until('approved is only simulated', async () => /simulada/.test(await p.textContent('#dlg .pill2')) && (await p.textContent('#dlg')).includes('No se ha cambiado nada'));
  await p.click('[data-act=close]'); await p.click('[data-sec=respuesta]'); await until('the response page', async () => (await p.textContent('#content')).includes('Bloquear una dirección'));
  await p.screenshot({path: join(shots, 'response-page.png')});
  await p.click('#lang [data-l=en]'); await p.click('[data-rsopen]'); await p.waitForSelector('#rsWhat');
  check('the response in English', (await p.textContent('#dlg')).includes('SIMULATION') && (await p.textContent('#rsWhat')).includes('would be blocked')); await p.screenshot({path: join(shots, 'response-en.png')});
  await p.click('[data-act=close]'); await p.click('#lang [data-l=es]');
  await people(p, pw, mails);
  await p.click('[data-sec=dispositivos]'); await until('my devices', async () => (await p.textContent('#content')).includes(FIREFOX ? 'Firefox' : 'Chrome'));
  await p.screenshot({path: join(shots, 'devices.png')});
  await p.click('[data-sec=ajustes]'); await p.selectOption('#alMail', '1'); await p.selectOption('#alMin', 'medium');
  await until('a choice not saved yet survives a refresh', async () => { await p.waitForResponse(r => r.url().endsWith('/api/state')); await p.waitForTimeout(200); return await p.inputValue('#alMin') === 'medium'; });
  await p.click('#alertForm button.btn:not([type=button])'); await until('alerts are switched on', async () => (await p.textContent('#toast')).includes('Guardado'));
  await p.click('[data-alert=test]'); await until('a test alert arrives in the invented mailbox', async () => (await mails()).includes('Mensaje de prueba') && (await p.textContent('#alerts')).includes('enviado'), 15000);
  check('no Telegram without a bot', (await p.textContent('#alerts')).includes('aún no tiene bot'));
  await p.locator('#alerts').screenshot({path: join(shots, 'alerts.png')});
  await p.click('[data-acct=totp-start]'); await p.fill('#acPw', pw); await p.click('#acctForm button.btn'); await p.waitForSelector('#dlg img');
  check('the QR picture loads', await p.evaluate(() => document.querySelector('#dlg img').naturalWidth > 100));
  await p.screenshot({path: join(shots, 'totp.png')});
  await p.fill('#acCode', totp(await p.textContent('#secret'))); await p.fill('#acPw', pw); await p.click('#acctForm button.btn'); await p.waitForSelector('#recovery');
  check('ten recovery codes', (await p.textContent('#recovery')).trim().split('\n').length === 10);
  const spare = (await p.textContent('#recovery')).trim().split('\n');
  await p.click('[data-act=close]'); await p.click('[data-sec=incidentes]'); await p.click('#lang [data-l=en]');
  check('English', (await p.textContent('#nav')).includes('Settings') && (await p.textContent('#content')).includes('Open cases'));
  await p.context().close();
  p = await open(browser, CASES, {width: 390, height: 800}, false); await first(p, 'demo@example.com', pw); await p.waitForSelector('#codeForm');
  check('with the app on, no e-mail step', !(await p.isVisible('#number')));
  await p.fill('#code', spare[0]); await p.click('#codeForm button.btn'); await p.waitForSelector('#app:not([hidden])'); await p.waitForTimeout(900);
  await p.screenshot({path: join(shots, 'phone.png')});
  check('no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await p.context().close();
}
// Who works on the alerts: levels, passing on, closing several with one click.
async function soc(browser) {
  const {pw, mails} = await demoServer(SOC), p = await open(browser, SOC, wide, false); await login(p, 'demo@example.com', pw, mails);
  await p.click('[data-sec=soc]'); check('all three levels are mine at first', await p.locator('#soc tbody tr').count() === 3 && await p.locator('#soc option:checked:has-text("(yo)")').count() === 3);
  await p.screenshot({path: join(shots, 'soc.png'), fullPage: true});
  check('what recovered is suggested, nothing serious', /Servicio caído[^]*Ya funciona otra vez/.test(await p.textContent('#socClose')) && !/crítico|alto/.test(await p.textContent('#socClose')));
  await p.click('#socClose button.btn:not([type=button])'); await until('one click closes the suggested ones', async () => (await p.textContent('#toast')).includes('Cerradas: 1') && !(await p.locator('#socClose').count()));
  await p.click('[data-sec=tickets]'); await p.screenshot({path: join(shots, 'soc-tickets.png')}); await p.click('.kc:has-text("Errores repetidos")');
  await p.click('#socPass >> xpath=../summary'); await p.click('#socPass button.btn'); await until('a reason is needed', async () => (await p.textContent('#toast')).includes('por qué'));
  const no = problems.findIndex(x => /status of 400/.test(x)); if (no >= 0) problems.splice(no, 1);
  await p.fill('#socWhy', 'Muchos <b>errores</b>'); await p.locator('#dlg').screenshot({path: join(shots, 'soc-pass.png')}); await p.click('#socPass button.btn');
  await until('L1 passes it to L2', async () => p.locator('.kcol:nth-child(2) .kc:has-text("Errores repetidos")').count());
  await p.click('.kc:has-text("Errores repetidos")'); check('with the reason and the way it went', /<b>errores<\/b>[^]*demo@example.com · L1 → L2/.test(await p.textContent('#socBox'))); await p.click('[data-act=close]');
  await p.click('#lang [data-l=en]'); await p.click('[data-sec=soc]'); check('the SOC page in English', (await p.textContent('#soc')).includes('Investigates, connects related events')); await p.screenshot({path: join(shots, 'soc-en.png'), fullPage: true});
  await p.setViewportSize({width: 390, height: 800}); await p.waitForTimeout(100); check('SOC: no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await p.context().close();
}
// AI agents with an invented model: try, give a level, what it said, pause; the forms for a model; a draft for a case.
async function agents(browser) {
  const {pw, mails} = await demoServer(AGENTS), p = await open(browser, AGENTS, wide, false), text = async (s = '#content') => p.textContent(s), pic = (n, full = true) => p.screenshot({path: join(shots, `agents-${n}.png`), fullPage: full});
  await login(p, 'demo@example.com', pw, mails); await p.click('[data-sec=ia]'); check('four agents of ours, not tried yet', await p.locator('[data-install]').count() === 4 && /sin probar[^]*sin probar/.test(await text())); await pic('start');
  check('no level before the trial', await p.locator('[data-ag=assign]').count() === 0);
  await p.click('[data-install="1"] [data-ag=try]'); await until('the trial shows its answers', async () => await p.locator('[data-install="1"] [data-ag=assign]').count() && /Se esperaba/.test(await text('[data-install="1"]')), 20000); await pic('tried');
  check('invented answers say so', (await text('[data-tries="1"]')).includes('INVENTADO'));
  await p.click('[data-install="1"] [data-ag=sent]'); await p.waitForSelector('#agSent'); check('what was sent can be read, with stand-ins', /ADDRESS-1|SERVICE-1/.test(await text('#agSent')) && !(await text('#agSent')).includes('203.0.113')); await p.click('[data-act=close]');
  await p.click('[data-sec=soc]'); check('only agents of the own level are offered', await p.locator('[data-soc-level=L1] optgroup option').count() === 1 && await p.locator('[data-soc-level=L2] optgroup').count() === 0);
  await p.selectOption('[data-soc-level=L1]', 'ai:1'); await until('the agent has level L1', async () => (await text('#soc tr[data-level=L1]')).includes('trabajando')); await pic('soc');
  await p.click('[data-sec=tickets]'); await until('it looked at the open alert', async () => { await p.click('.kc:has-text("Errores repetidos")'); const ok = await p.locator('#agentBox').count() && (await text('#agentBox')).includes('Parece falsa alarma'); if (!ok) { await p.click('[data-act=close]'); await p.waitForTimeout(1500); } return ok; }, 30000);
  check('a person decides', (await text('#agentBox')).includes('Decide una persona') && await p.isVisible('[data-soc-confirm]')); await p.locator('#dlg').screenshot({path: join(shots, 'agents-ticket.png')});
  await p.click('[data-soc-confirm]'); await until('one click closes it', async () => p.locator('.kcol:nth-child(4) .kc:has-text("Errores repetidos")').count());
  await p.click('[data-sec=ia]'); await p.click('[data-install="1"] [data-ag=pause]'); await until('paused', async () => (await text('[data-install="1"]')).includes('en pausa')); await p.click('[data-install="1"] [data-ag=resume]'); await until('and at work again', async () => (await text('[data-install="1"]')).includes('trabajando'));
  await p.click('#agCatalog [data-ag=about]'); check('creator, version, permissions, review date and the honest sentence', /Creador[^]*Versión[^]*Revisado[^]*Qué puede ver[^]*no garantiza/.test(await text('#dlg'))); await p.locator('#dlg').screenshot({path: join(shots, 'agents-about.png')}); await p.click('[data-act=close]');
  await p.click('[data-install="1"] [data-ag=remove]'); await p.click('[data-ag=removeYes]'); await until('removed', async () => await p.locator('[data-install]').count() === 3);
  await p.click('[data-sec=soc]'); check('the level is mine again', (await text('#soc tr[data-level=L1]')).includes('una persona')); await p.click('[data-sec=incidentes]'); await p.click('#content [data-case]:visible'); await p.click('#dora summary'); check('DORA: not legally checked, no deadline', /no revisado por un abogado/.test(await text('#dora')) && !(await p.locator('#dora [data-deadline]').count()));
  await p.fill('#d_cause', 'Una <b>clave</b>'); await p.click('#doraForm button'); await until('DORA notes are saved', async () => (await text('#toast')).includes('Guardado')); await p.locator('#dlg').screenshot({path: join(shots, 'agents-dora.png')}); await p.click('[data-act=close]');
  // an own agent for L3: the wish, what it cannot do, the text, and the trial
  await p.click('[data-sec=ia]'); await p.click('#agMaker [data-ag=build]'); await p.fill('#agTitle', 'Guardia <i>propia</i>'); await p.selectOption('#agPost', 'L3'); await p.fill('#agWish', 'Mira los casos graves y bloquea <b>al atacante</b>'); await p.locator('#dlg').screenshot({path: join(shots, 'agents-build.png')}); await p.click('#agBuild button');
  const over = () => p.waitForSelector('#agTrial[data-over] [data-ag=accept]', {timeout: 30000});
  await over(); const asked = await text('#dlg'); check('written and tested, then it says what it can and cannot do and asks', /Guardia <i>propia<\/i>[^]*Prueba pasada[^]*Qué puede hacer[^]*✓[^]*Qué no puede hacer en L3[^]*✗[^]*bloquear[^]*¿Lo aceptas para L3\?/.test(asked), asked.slice(0, 600)); await p.locator('#dlg').screenshot({path: join(shots, 'agents-written.png')});
  check('nothing works before the yes', !(await text('[data-install="5"]')).includes('trabajando'));
  await p.click('#dlg summary:has-text("cambiar su texto")'); await p.fill('#agMyName', 'Guardia <i>dos</i>'); await p.click('#agMake button'); await until('the changed one is tested', async () => await p.isVisible('#agTrial[data-over] [data-ag=accept]') && (await text('#dlg')).includes('Guardia <i>dos</i>'), 30000);
  check('a changed text is tested again, in the place of the first', await p.locator('[data-install="5"]').count() === 0 && /Guardia <i>dos<\/i>[^]*tu empresa/.test(await text('[data-install="6"]')));
  await p.click('#dlg [data-ag=accept]'); await until('accepted: it has L3', async () => !(await p.isVisible('#dlg')) && (await text('[data-install="6"]')).includes('trabajando'));
  check('nothing to report to Ontagio about an own agent', !(await p.locator('[data-install="6"] [data-ag=report]').count())); await pic('own');
  await p.click('[data-sec=soc]'); check('the level has it', (await text('#soc tr[data-level=L3]')).includes('Guardia <i>dos</i>')); await p.click('[data-sec=ia]');
  await p.click('#lang [data-l=en]'); await p.click('[data-sec=ia]'); check('the page in English', (await text()).includes('It cannot close, block, change or send anything')); await pic('en');
  await p.setViewportSize({width: 390, height: 800}); await p.waitForTimeout(100); check('agents: no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await pic('phone'); await p.context().close();
}
// Inviting a colleague, who chooses a password in another browser; then the account is deactivated.
async function people(p, pw, mails) {
  await p.click('[data-sec=personas]'); await p.click('#people [data-people=end]'); check('the last person who decides cannot be deactivated', !(await p.isVisible('#personEnd')) && (await p.textContent('#dlg')).includes('última persona'));
  await p.click('[data-act=close]'); await p.click('[data-people=new]'); await p.fill('#peName', 'Eva <b>x</b>'); await p.fill('#peMail', 'eva@example.com'); await p.fill('#acPw', pw);
  await p.locator('#dlg').screenshot({path: join(shots, 'person-new.png')}); await p.click('#personForm button.btn');
  await until('the invited person is in the list', async () => /Eva <b>x<\/b>[^]*invitada/.test(await p.textContent('#people')));
  const other = await p.context().browser().newContext({viewport: {width: 390, height: 800}}), q = await other.newPage();
  await q.goto(linkIn(await mails())); await q.waitForSelector('#pw'); check('the invitation says for which company', (await q.textContent('#box')).includes('Demo S.L.'));
  await q.screenshot({path: join(shots, 'invitation.png')});
  await q.fill('#p1', 'a password of her own'); await q.fill('#p2', 'a password of her own'); await q.click('#pw button'); await q.waitForSelector('#done'); await other.close();
  await until('and is active after choosing a password', async () => /Eva[^]*solo mira[^]*activa/.test(await p.textContent('#people tr:nth-child(2)')));
  await p.click('#people tr:nth-child(2) [data-people=end]'); await p.locator('#dlg').screenshot({path: join(shots, 'person-end.png')});
  await p.fill('#acPw', pw); await p.click('#personEnd button.btn'); await until('deactivated', async () => /Eva[^]*desactivada/.test(await p.textContent('#people')));
  await p.click('#lang [data-l=en]'); check('people in English', /deactivated/.test(await p.textContent('#people'))); await p.screenshot({path: join(shots, 'people.png')}); await p.click('#lang [data-l=es]');
}
async function real(browser) {
  const mail = 'check@ontagio.local', pass = 'only for this check', env = {ONTAGIO_DB: 'ontagio_check'};
  const maker = start(['-c', `import asyncio, os
from pathlib import Path
from ontagio import pg, signin
from ontagio.db import DB
from ontagio.__main__ import add_user, server_key
c = pg.Cluster(Path(os.environ['ONTAGIO_DATA']), fast=True).start()
c.prepare('ontagio_check')
keys = server_key(c, 'ontagio_check', c.folder)          # as add-user does: only while there is nobody
async def go():
    db = await DB(c, 'ontagio_check').open()
    await add_user(db, 'Check', '${mail}', 'Check', '${pass}')
    op = await add_user(db, 'Ontagio', 'op@ontagio.local', 'Op', '${pass}', 'operator')
    async with db.door() as con:
        print('SETUP', await signin.setup_code(con, keys, op))
    await db.close()
asyncio.run(go())
c.stop_if_idle()`], env);
  while (!ended(maker)) await new Promise(r => setTimeout(r, 50));
  if (maker.exitCode) throw Error(maker.out);
  start(['-m', 'ontagio', 'serve', '--port', String(REAL)], env);
  await until('the real server starts', async () => (await fetch(`http://localhost:${REAL}/healthz`)).ok, 30000);
  const box = join(tmp, 'data/mail'), p = await open(browser, REAL, wide); await login(p, mail, pass, async () => { await new Promise(r => setTimeout(r, 400)); return readFileSync(join(box, readdirSync(box).sort().at(-1)), 'utf8'); });
  check('no demo mark, no invented numbers', !(await p.isVisible('#demo')) && (await p.textContent('[data-w=stats]')).includes('sin servicios'));
  await p.screenshot({path: join(shots, 'real-empty.png')});
  // The guide, as a person goes it. The installer itself is tried in a container (docs/laptop.md); here its last steps are done by hand.
  const log = join(tmp, 'shop.log'); writeFileSync(log, '');
  check('an empty account shows the way', (await p.textContent('#dashtools')).includes('Añade tu primer servicio'));
  const connect = async (name, file, has, shot) => {
    await p.click('[data-sec=agentes]'); await p.click('#content [data-svc=new]');
    await p.fill('#svName', name); await p.click('[data-svc=system][data-id=windows]'); await p.click('[data-svc=system][data-id=linux]'); check(`${name}: the name stays when the system changes`, await p.inputValue('#svName') === name);
    for (const h of has) await p.check(`[data-has=${h}]`); await p.uncheck('#svSsh'); await p.click('#svcForm button.btn:not([type=button])'); await until('without a log it says so', async () => (await p.textContent('#toast')).includes('al menos un registro'));
    await p.click('[data-svc=addLog]'); await p.fill('[data-k=name]', 'shop.log'); await p.click('#svcForm button.btn:not([type=button])'); await until('a short path is refused', async () => (await p.textContent('#toast')).includes('completa'));
    await p.fill('[data-k=name]', file); if (shot) await p.screenshot({path: join(shots, 'service-form.png')});
    await p.click('#svcForm button.btn:not([type=button])'); await p.waitForSelector('#svcCommand'); await until(`${name}: says what it will watch and what not yet`, async () => (await p.locator('#svcWatch [data-state=listening]').count()) > 0 && (await p.locator('#svcWatch details[data-state=needs]').count()) > 0);
    if (shot) await p.screenshot({path: join(shots, 'service-command.png')});
    const words = (await p.textContent('#svcCommand')).split(' ontagio ')[1].split(' '), o = Object.fromEntries(words.flatMap((w, i) => w.startsWith('--') ? [[w.slice(2), words[i + 1]]] : []));
    const conf = join(tmp, name + '.json'); writeFileSync(conf, JSON.stringify({url: `http://localhost:${REAL}`, every_seconds: 5, logs: [{file, parser: 'app', service: name}], services: [{name: 'console', url: `http://localhost:${REAL}/healthz`}], location: {label: 'ES', lat: 40.4, lon: -3.7}, destinations: [{label: 'Google', lat: 37.4, lon: -122.1}]}));
    const prog = join(root, 'agent/ontagio_agent.py'), one = spawnSync('python3', ['-B', prog, 'enroll', conf], {input: o.token + '\n', encoding: 'utf8'}); check(`${name}: signs in with the one-time token`, one.stdout.includes('Connected as: ' + name), one.stdout + one.stderr);
    const run = start(['-B', prog, 'run', conf], {}, tmp);
    await until(`${name}: the page goes on by itself`, async () => await p.locator('[data-step-name=test]').count() === 1, 12000); if (shot) await p.screenshot({path: join(shots, 'service-check.png')});
    spawnSync('python3', ['-B', prog, 'test', conf]);
    await until(`${name}: Connected`, async () => (await p.textContent('#svcDone')).includes('Conectado'), 12000); if (shot) await p.screenshot({path: join(shots, 'service-done.png')});
    await p.click('[data-svc=finish]'); await p.waitForSelector('#svcEvents'); return run;
  };
  const agent = await connect('shop', log, ['accounts', 'personal'], true), second = await connect('other', join(tmp, 'other.log'), ['iot']);
  let text = '{"event": "session_start", "user": "SECRET"}\n';
  for (let i = 0; i < 12; i++) text += `{"event": "login_failed", "user": "SECRET", "src_ip": "203.0.113.9"}\n`;
  text += '{"ontagio": 1, "type": "access.other_user", "reason": "order_of_somebody_else", "src_ip": "203.0.113.9", "text": "SECRET"}\n{"ontagio": 1, "type": "call.spam"}\n';
  appendFileSync(log, text); appendFileSync(join(tmp, 'other.log'), '{"ontagio": 1, "type": "device.unknown"}\n');
  await p.click('[data-sec=agentes]');
  check('both services in the list', await p.locator('#svcList tbody tr').count() === 2); await p.screenshot({path: join(shots, 'services.png')});
  await p.click('[data-sec=tickets]');
  await until('refused sign-ins become a ticket', async () => (await p.textContent('#content')).includes('Muchos inicios de sesión rechazados'), 15000);
  await until('the most important alert comes first, for personal data as critical', async () => /datos de otro usuario/.test(await p.textContent('.kcol:nth-child(3) .kc >> nth=0')) && (await p.textContent('.kcol:nth-child(3) .kc >> nth=0')).includes('crítico'), 15000);
  await p.click('.kc:has-text("datos de otro usuario")'); check('it says what, why and what next, and asks for a person', (t => ['Qué ha pasado', 'Por qué importa', 'Cuentas de usuario', 'Qué hacer ahora', 'order_of_somebody_else'].every(x => t.includes(x)))(await p.textContent('#dlg')) && (await p.textContent('#review')).includes('72 horas'));
  await p.locator('#dlg').screenshot({path: join(shots, 'alert.png')}); await p.click('[data-act=close]'); check('no case was opened by a rule', await p.evaluate(async () => (await (await fetch('/api/state')).json()).incidents.length === 0));
  // The other program on the same database: an operator writes, and the company reads it.
  start(['-m', 'ontagio', 'serve-staff', '--port', String(INSIDE)], env);
  await until('the staff app starts beside the console', async () => (await fetch(`http://localhost:${INSIDE}/healthz`)).ok, 30000);
  const q = await open(browser, INSIDE, wide); await enrol(q, 'op@ontagio.local', pass, /SETUP (\S+)/.exec(maker.out)[1]);
  await q.click('tr:has-text("Check") [data-act=open]'); await q.click('.kc:has-text("Muchos inicios")'); await q.fill('#text', 'Mirado: <b>nada raro</b>'); await q.click('#commentForm button');
  await until('the operator comments', async () => (await q.textContent('#comments')).includes('<b>nada raro</b>')); await q.context().close();
  await p.reload(); await p.waitForSelector('#app:not([hidden])'); await p.click('[data-sec=tickets]'); await p.click('.kc:has-text("Muchos inicios")');
  const said = await p.textContent('#comments'); check('the company reads it, from Ontagio, without a name', said.includes('Comentarios de Ontagio') && said.includes('<b>nada raro</b>') && !(await p.content()).includes('op@ontagio'));
  await p.locator('#dlg').screenshot({path: join(shots, 'ticket-comment.png')}); await p.click('[data-act=close]');
  check('and that Ontagio looked', /Ontagio\s*staff\.view/.test(await p.evaluate(async () => (await (await fetch('/api/state')).json()).audit.map(a => a.actor + ' ' + a.action).join('\n'))));
  await p.click('[data-sec=panel]'); await p.waitForTimeout(600); await p.screenshot({path: join(shots, 'real-agent.png')});
  const st = await p.evaluate(async () => (await fetch('/api/state')).text());
  check('no private text from the log', !st.includes('SECRET') && JSON.parse(st).agents[0].snapshot.ports.length > 0);
  check('the agent has no complaints', agent.out === '', agent.out);
  await p.click('[data-sec=agentes]'); await p.click('tr:has-text("shop") [data-svc=open]'); await until('its own events and alerts', async () => (await p.textContent('#svcEvents')).includes('203.0.113.') && (await p.textContent('#svcTickets')).includes('Muchos inicios')); await p.screenshot({path: join(shots, 'service.png'), fullPage: true});
  await until('a suggestion, not a tick', async () => (await p.textContent('#svcSuggest')).includes('Llamadas de voz') && !(await p.textContent('#svcHas')).includes('Llamadas')); await p.click('[data-svc=yes][data-item=voice]'); await until('one click ticks it', async () => (await p.textContent('#svcHas')).includes('Llamadas de voz') && !(await p.locator('#svcSuggest').count()));
  await p.click('#content [data-svc=has]'); await p.uncheck('#dlg [data-has=accounts]'); await p.check('#dlg [data-has=uploads]'); await p.fill('#dlg #svOther', 'mesas'); await p.locator('#dlg').screenshot({path: join(shots, 'service-has.png')}); await p.click('#svcHasForm button.btn'); await until('the ticks change, and the rules follow', async () => (await p.textContent('#svcHas')).includes('Subida de archivos') && await p.locator('#svcWatch [data-rule=upload_dangerous]').count() === 1 && await p.locator('#svcWatch [data-rule=other_user_data]').count() === 0);
  await p.click('#svcWatch details[data-rule=upload_dangerous] summary'); await p.screenshot({path: join(shots, 'service-watch.png'), fullPage: true}); await p.locator('#svcWatch').screenshot({path: join(shots, 'service-watch-card.png')});
  await p.click('[data-svc=remove]'); await p.locator('#dlg').screenshot({path: join(shots, 'service-remove.png')}); await p.click('[data-svc=removeYes]');
  await until('one is removed, the other stays', async () => await p.locator('#svcList tbody tr').count() === 1 && (await p.textContent('#svcList')).includes('other'));
  await until('the removed one is refused', async () => agent.out.includes('unknown_agent'), 15000);
  await until('the other still sends', async () => (await p.textContent('#svcList')).includes('● activo') && second.out.replace(/can(?:not)? read[^\n]*\n/g, '') === '', 8000);
  await p.click('[data-sec=tickets]'); check('its past stays', (await p.textContent('#content')).includes('Muchos inicios'));
  // Connecting a model. Nothing leaves: the first stops at the missing yes, the second at an address that is never allowed.
  const toast = async (n, t) => until(n, async () => (await p.textContent('#toast')).includes(t)), fill = async v => { for (const [k, x] of Object.entries(v)) await p.fill('#' + k, x); };
  await p.click('[data-sec=ia]'); await p.click('[data-ag=connect][data-n=anthropic]'); check('Claude: where the data goes, and the price', (await p.textContent('#agTo')) === 'api.anthropic.com' && /0[.]1 USD/.test(await p.textContent('#agPrice')));
  await fill({agKey: 'sk-ant-api-x', agLimit: '5', acPw: pass}); await p.click('#agConnect button.btn:not([type=button])'); await toast('no sending without a yes', 'Marca que estás de acuerdo'); await p.locator('#dlg').screenshot({path: join(shots, 'agents-connect.png')}); await p.click('[data-act=close]');
  await p.click('[data-ag=connect][data-n=openai]'); await fill({agName: 'x', agUrl: 'http://192.168.7.7:11434/v1', agModel: 'tiny', agLimit: '100000', acPw: pass}); await p.check('#agYes'); check('own model: the exact address, a limit in tokens', (await p.textContent('#agTo')) === '192.168.7.7:11434' && (await p.textContent('#agUnit')) === 'tokens' && await p.isChecked('#agYes'));
  await p.fill('#agUrl', 'http://127.0.0.1:8090/v1'); await p.click('#agModel'); check('another address needs another yes', !(await p.isChecked('#agYes'))); await p.check('#agYes'); await p.click('#agConnect button.btn:not([type=button])'); await toast('an address of Ontagio itself is refused', 'no está permitida'); await p.locator('#dlg').screenshot({path: join(shots, 'agents-connect-own.png')}); await p.click('[data-act=close]');
  await p.click('#agOffer summary'); await p.fill('#agLink', 'https://example.com/a/b'); await p.click('#agOfferForm button'); await toast('only links to GitHub', 'https://github.com/persona');
  await p.click('#app [data-l=en]'); await p.click('[data-sec=agentes]'); await p.click('#content [data-svc=new]'); check('the guide in English', (await p.textContent('#svcForm')).includes('What do you want to watch?')); await p.setViewportSize({width: 390, height: 800}); await p.waitForTimeout(200); await p.screenshot({path: join(shots, 'service-form-phone.png'), fullPage: true});
}
// Staff app: password, then the setup code from the server, then the authenticator app. Gives the recovery codes.
async function enrol(p, mail, pw, setup, shot) {
  const send = async code => { await p.fill('#code', code); await p.click('#codeForm button.btn'); };
  await first(p, mail, pw); await p.waitForSelector('#code'); await send(setup); await p.waitForSelector('#secret');
  if (shot) await p.screenshot({path: join(shots, 'staff-enrol.png')});
  await send(totp(await p.textContent('#secret'))); await p.waitForSelector('#recovery');
  const codes = (await p.textContent('#recovery')).trim().split('\n'); await p.click('[data-act=enter]'); await p.waitForSelector('#app:not([hidden])'); return codes;
}
async function staff(browser) {
  const d = start(['-m', 'ontagio', 'serve-staff', '--demo', '--port', String(STAFF)], {ONTAGIO_DB: `ontagio_demo_${STAFF}`}), text = async (p, s = '#content') => p.textContent(s), pic = (p, n) => p.screenshot({path: join(shots, `staff-${n}.png`)});
  await until('the staff demo starts', async () => (await fetch(`http://localhost:${STAFF}/healthz`)).ok, 30000);
  const pw = /password for all three: (\S+)/.exec(d.out)[1], setup = r => new RegExp(`${r}@example\\.com\\s+(\\S+)`).exec(d.out)[1], en = p => p.click('#app [data-l=en]'), es = p => p.click('#app [data-l=es]');
  // operator
  let p = await open(browser, STAFF, wide); await pic(p, 'login'); await p.click('#login [data-l=en]'); check('staff sign-in in English', (await text(p, '#login')).includes('Only for')); await p.click('#login [data-l=es]');
  await enrol(p, 'operator@example.com', pw, setup('operator'), true); await pic(p, 'operator');
  check('operator: all companies, with the 72 h clock', /Demo Norte[^]*Demo Sur/.test(await text(p, '#companies')) && await p.locator('#companies [data-deadline]').count() === 2 && !(await p.isVisible('[data-sec=empresas]')));
  await en(p); check('operator in English', (await text(p)).includes('72 h clocks') && (await text(p, '#nav')).includes('My account')); await pic(p, 'operator-en'); await es(p);
  await p.click('tr:has-text("Demo Norte") [data-act=open]'); await p.waitForSelector('#cases'); await pic(p, 'company');
  await p.click('#cases [data-act=case]'); check('a case is read only', (await text(p, '#dlg')).includes('solo lectura') && await p.locator('#dlg input, #dlg textarea, #dlg form').count() === 0 && await p.locator('#dlg button').count() === 1); await pic(p, 'case'); await p.click('#dlg [data-act=close]');
  await p.click('.kan .kc:not(:has-text("brecha")) >> nth=0'); await p.fill('#text', 'Visto <b>x</b>'); await p.click('#commentForm button'); await until('comment', async () => (await text(p, '#comments')).includes('Visto <b>x</b>')); await pic(p, 'ticket');
  await p.click('[data-do=resolved]'); await until('closed', async () => (await text(p, '#toast')).includes('Hecho') && (await p.locator('.kcol:nth-child(4) .kc:has-text("✎ 1")').count()) === 1);
  await en(p); await p.click('.kan .kc:has-text("breach")'); check('a breach cannot be closed here', !(await p.isVisible('[data-do=resolved]')) && (await text(p, '#dlg')).includes('only the company can close it')); await pic(p, 'breach-en'); await p.click('#dlg [data-act=close]'); await p.context().close();
  // staff
  p = await open(browser, STAFF, wide); await enrol(p, 'staff@example.com', pw, setup('staff'));
  check('staff: only the assigned company, no clock', !(await text(p)).includes('Demo Sur') && (await text(p, '#companies')).includes('Demo Norte') && !(await text(p)).includes('72')); await pic(p, 'staff');
  await en(p); await p.click('[data-act=open]'); await p.waitForSelector('#agents'); check('staff in English, without cases', (await text(p)).includes('Services down') && !(await p.isVisible('#cases'))); await pic(p, 'staff-en');
  await p.click('.kan .kcol:nth-child(1) .kc, .kan .kcol:nth-child(2) .kc'); await p.click('[data-do=escalate]'); await until('raised to L3', async () => (await text(p, '#toast')).includes('Done')); await p.context().close();
  // admin
  p = await open(browser, STAFF, wide); const codes = await enrol(p, 'admin@example.com', pw, setup('admin')), prove = async () => { await p.fill('#pw', pw); await p.fill('#code', codes.pop()); };
  check('admin: no tickets without an assignment', (await text(p)).includes('no ve tickets si no está asignado') && !(await p.isVisible('#companies')));
  await p.click('[data-sec=empresas]'); await pic(p, 'admin'); await p.click('tr:has-text("Demo Sur") [data-act=assign]'); await p.selectOption('#person', {label: 'staff@example.com · Soporte L1/L2'}); await prove(); await p.locator('#dlg').screenshot({path: join(shots, 'staff-assign.png')}); await p.click('#assignForm button.btn:not([type=button])');
  await until('assigned', async () => /staff@example\.com/.test(await text(p, 'tr:has-text("Demo Sur")')));
  await prove(); await p.click('#dlg [data-act=unassign]'); await until('and removed', async () => !/staff@example\.com/.test(await text(p, 'tr:has-text("Demo Sur")')) && (await text(p, '#dlg')).includes('Nadie asignado')); await p.click('#dlg [data-act=close]');
  await p.click('tr:has-text("Demo Norte") [data-act=members]'); await p.waitForSelector('#members'); await p.click('[data-act=endcompany]'); check('open cases are shown first', /sin terminar: [1-9]/.test(await text(p, '#casesLeft'))); await p.locator('#dlg').screenshot({path: join(shots, 'staff-end-company.png')}); await p.click('#dlg [data-act=close]');
  await p.click('[data-sec=equipo]'); await p.click('#staff tr:has-text("operator@") [data-act=endperson]'); const n = /deactivate user (\d+)/.exec(await text(p, '#dlg'))[1]; await p.fill('#typed', `deactivate user ${n}`); await prove(); await p.locator('#dlg').screenshot({path: join(shots, 'staff-end-person.png')}); await p.click('#endPersonForm button.btn');
  await until('a colleague is deactivated', async () => /operator@[^]*desactivada/.test(await text(p, '#staff')));
  await p.click('[data-sec=agentes]'); await p.waitForSelector('#versions'); check('one agent waits for a review', /Vigía \(demo\)[^]*por revisar/.test(await text(p, '#versions'))); await p.click('#versions tr:has-text("Vigía") [data-act=review]'); check('with all its instructions', (await text(p, '#job')).length > 100);
  await p.fill('#note', 'Leído entero'); await p.check('#creator'); await prove(); await p.locator('#dlg').screenshot({path: join(shots, 'staff-review.png')}); await p.click('#reviewForm button'); await until('approved, and that it was the creator is kept', async () => /Vigía \(demo\)[^]*aprobado/.test(await text(p, '#versions'))); await pic(p, 'agents');
  await p.click('#versions tr:has-text("Vigía") [data-act=review]'); check('the decision can be read', (await text(p, '#dlg')).includes('es su creador')); await p.fill('#note', 'Prueba de parada'); await prove(); await p.click('#reviewForm button'); await until('disabled for everybody', async () => /Vigía \(demo\)[^]*desactivado/.test(await text(p, '#versions')));
  await en(p); await pic(p, 'people-en'); await p.click('[data-sec=avisos]'); check('notices in English', (await text(p)).includes('Nothing can be changed from here')); await pic(p, 'notices-en'); await p.click('[data-sec=empresas]'); check('admin in English', (await text(p)).includes('An admin gives and takes access'));
  await p.setViewportSize({width: 390, height: 800}); await p.waitForTimeout(100); await pic(p, 'phone'); check('staff app: no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}
// Drag with a real mouse from one point to another.
async function drag(p, from, to) { await p.mouse.move(from[0], from[1]); await p.mouse.down(); await p.mouse.move((from[0] + to[0]) / 2, (from[1] + to[1]) / 2, {steps: 4}); await p.mouse.move(to[0], to[1], {steps: 4}); await p.mouse.up(); }
const boxOf = (p, sel) => p.locator(sel).boundingBox();
const near = (a, b) => Math.abs(a - b) <= 2;
const win = id => `#os .win[data-app=${id}]`;
const W = id => `#os .w[data-w=${id}]`;
const stored = p => p.evaluate(async () => (await (await fetch('/api/state')).json()).desk);
// The floating widgets, the team and Mis cosas, in the demo, at the wide size; then dragging in narrower windows.
async function widgetsCheck(p, pic, inicio) {
  await p.click('#ostab-' + (await stored(p)).panels[0].id); await p.waitForSelector(W('squad'));
  check('without 3D, Red interna gives the same facts as a list', (await p.textContent(`${W('net')} .netlist`)).includes('voz-demo') && await p.isVisible(`${W('net')} .netlist li`));
  check('the first panel has its widgets', (await p.$$eval('#os .w', all => all.map(e => e.dataset.w).sort())).join() === 'crit,feed,net,squad,tk');
  await pic('widgets');
  let b = await boxOf(p, W('tk')), c;
  const grab = async id => { const r = await boxOf(p, `${W(id)} header .grip`); return [r.x + 3, r.y + 6]; };
  await p.click(`${W('crit')} [data-os=wrm]`); check('remove a widget', await p.locator(W('crit')).count() === 0);
  await p.click('#osundo [data-os=undo]'); await p.waitForSelector(W('crit')); check('and take it back', true);
  await p.click(`${W('net')} [data-os=wrm]`); await p.click(`${W('feed')} [data-os=wrm]`); await p.click(`${W('crit')} [data-os=wrm]`);
  b = await boxOf(p, W('tk'));
  let at = await grab('tk'); await drag(p, at, [at[0] + 420, at[1] - 40]); c = await boxOf(p, W('tk'));
  check('a widget moves by its title', Math.abs(c.x - b.x - 420) <= 12 && Math.abs(c.y - b.y + 40) <= 12, JSON.stringify([b, c]));
  // every side and corner, in the middle of free space so that nothing clicks into line
  for (const [side, fx, fy, dx, dy] of [['e', 1, .5, 40, 0], ['s', .5, 1, 0, -40], ['w', 0, .5, -40, 0], ['n', .5, 0, 0, -30], ['se', 1, 1, -30, -30], ['sw', 0, 1, -30, 30], ['ne', 1, 0, 30, -30], ['nw', 0, 0, 30, 30]]) {
    b = await boxOf(p, W('tk'));
    const h = await boxOf(p, `${W('tk')} .rz[data-r=${side}]`), from = [h.x + h.width / 2, h.y + h.height / 2];
    await drag(p, from, [from[0] + dx, from[1] + dy]); c = await boxOf(p, W('tk'));
    const ww = side.includes('e') ? b.width + dx : side.includes('w') ? b.width - dx : b.width, hh = side.includes('s') ? b.height + dy : side.includes('n') ? b.height - dy : b.height;
    check(`widget: resize from ${side}`, Math.abs(c.width - ww) <= 12 && Math.abs(c.height - hh) <= 12, JSON.stringify([side, b, c, ww, hh]));
  }
  b = await boxOf(p, W('tk')); at = await grab('tk'); await drag(p, at, [3, 420]); c = await boxOf(p, W('tk'));
  check('widget: the left side gives half', c.x < 10 && Math.abs(c.width - 710) <= 4, JSON.stringify(c));
  at = await grab('tk'); await drag(p, at, [700, 420]); c = await boxOf(p, W('tk'));
  check('widget: dragged away it has its size again', Math.abs(c.width - b.width) <= 4, JSON.stringify([b, c]));
  await p.click(`${W('tk')} [data-os=wfull]`); c = await boxOf(p, W('tk')); check('widget: expand', c.width > 1400, JSON.stringify(c));
  await p.click(`${W('tk')} [data-os=wfull]`); c = await boxOf(p, W('tk')); check('widget: and shrink', c.width < 900, JSON.stringify(c));
  b = c; await p.focus(`${W('tk')} header`); await p.keyboard.press('ArrowLeft'); await p.keyboard.press('Shift+ArrowUp'); c = await boxOf(p, W('tk'));
  check('widget: the keyboard moves and resizes', near(c.x, b.x - 24) && c.height <= b.height, JSON.stringify([b, c]));
  await until('the layout is kept on the server', async () => { const w = (await stored(p)).panels[0].w.find(x => x.id === 'tk'); return Math.abs(w.x * 1440 + 5 - c.x) <= 6; });
  await p.reload(); await p.waitForSelector(W('tk')); b = await boxOf(p, W('tk')); check('and comes back after a reload', near(b.x, c.x) && near(b.width, c.width), JSON.stringify([b, c]));
  // from Inicio: a click adds, a drag places
  await inicio(); await pic('start-widgets'); await p.click('#osres [data-wid=note]'); await p.keyboard.press('Escape'); await p.waitForSelector(W('note'));
  await p.fill(`${W('note')} textarea`, 'llamar a <Ana>'); await until('a note is kept with the panel', async () => (await stored(p)).panels[0].w.find(x => x.id === 'note')?.text === 'llamar a <Ana>');
  await inicio(); await p.locator('#osres [data-wid=vpn]').scrollIntoViewIfNeeded(); const card = await boxOf(p, '#osres [data-wid=vpn]');
  await drag(p, [card.x + 40, card.y + 30], [1150, 300]); await p.waitForSelector(W('vpn')); c = await boxOf(p, W('vpn'));
  check('a widget dragged from Inicio lands under the mouse', c.x <= 1150 && c.x + c.width >= 1150 && c.y <= 320 && c.y + c.height >= 300 && !(await p.isVisible('#osq')), JSON.stringify(c));
  for (const id of ['analytics', 'stats', 'threat', 'detect', 'aepd', 'queue', 'bulk', 'ai', 'tree', 'find', 'logs', 'badip', 'comply', 'lead']) { await inicio(); await p.click(`#osres [data-wid=${id}]`); await p.keyboard.press('Escape'); await p.waitForSelector(W(id)); }
  check('every widget can be put on the panel', [18, 19].includes(await p.locator('#os .w').count()), String(await p.locator('#os .w').count()));
  await pic('all-widgets');
  await p.click('#osfindb'); await p.fill('#osq', 'plazo'); await p.click('#osres [data-os=wadd]'); check('the search finds widgets', await p.locator(W('aepd')).count() === 1);
  const search = async q => { await p.click('#osfindb'); await p.fill('#osq', q); };
  await search('fuerzza bruta'); await p.waitForSelector('#osres [data-os=ticket]'); check('the search finds alerts, with a typing mistake too', (await p.textContent('#osres')).includes('Fuerza bruta'));
  await pic('search-typo');
  await p.keyboard.press('ArrowDown'); await p.keyboard.press('Enter'); await p.waitForSelector('#dlg[open] [data-tact]'); check('arrows and Enter open one', true);
  await p.click('#dlg [data-act=close]');
  await search('192.0.2'); await p.keyboard.press('Enter'); await p.waitForSelector('#dlg[open]'); check('an address, and Enter before the answer is there', (await p.textContent('#dlg')).includes('192.0.2.'));
  await p.click('#dlg [data-act=close]');
  await search('zzzz'); await until('and says when there is nothing', async () => (await p.textContent('#osres')).includes('Sin resultados')); await p.keyboard.press('Escape');
  const id = (await stored(p)).panels[0].id;
  const reset = async () => { await p.click('#ostabm'); await p.click('.pop [data-os=tabreset]'); await until('the panel as at first', async () => await p.locator('#os .w').count() === 5); };
  await reset(); check('restore the ready panel', true);
  await inicio(); await p.click('#osres [data-wid=stats]'); await p.keyboard.press('Escape'); await p.click(`${W('stats')} details.how summary`);
  check('the score says how it is calculated, in Spanish', (await p.textContent(`${W('stats')} details.how p`)).includes('Empieza en 100') && /crítica 30/.test(await p.textContent(`${W('stats')} details.how p`)));
  await reset();
  // a gap takes the widget that is dropped on it, and the one that is clicked comes to the front
  const hole = await boxOf(p, W('net'));
  await p.click(`${W('net')} [data-os=wrm]`);
  at = await grab('tk'); await drag(p, at, [hole.x + hole.width / 2, hole.y + hole.height / 2]); c = await boxOf(p, W('tk'));
  check('dropped on a gap, it fills it', Math.abs(c.x - hole.x) <= 12 && Math.abs(c.width - hole.width) <= 12, JSON.stringify([hole, c]));
  at = await grab('tk'); await drag(p, at, [at[0] + 500, at[1] - 300]);
  const depth = id => p.$eval(W(id), e => +e.style.zIndex);
  check('the one in hand is on top', await depth('tk') > await depth('squad'));
  const s0 = await boxOf(p, W('squad')); await p.mouse.click(s0.x + 250, s0.y + s0.height - 40);
  await until('a click brings a widget to the front', async () => await depth('squad') > await depth('tk'));
  await reset();
  // the team: test a ready agent, give it a level by dragging, and take it back
  await p.click(`${W('squad')} header b`); await p.waitForSelector(`${win('team')} .team`);
  await p.click(`${win('team')} [data-ag=try] >> nth=0`);
  await until('an agent is tried', async () => (await p.evaluate(async () => (await (await fetch('/api/state')).json()).catalog.installs.some(i => i.tried_at))), 20000);
  await p.click(`${win('team')} [data-os=max]`);
  const tried = await p.evaluate(async () => { const s = await (await fetch('/api/state')).json(), i = s.catalog.installs.find(x => x.tried_at); return {id: i.id, level: s.catalog.versions[i.version_id].level}; });
  const other = tried.level === 'L1' ? 'L2' : 'L1', assigned = async l => (await p.evaluate(async () => (await (await fetch('/api/state')).json()).catalog.assigned))[l] || 0;
  const move = async (from, to) => { const x = await boxOf(p, from), y = await boxOf(p, to); await drag(p, [x.x + 20, x.y + 15], [y.x + y.width / 2, y.y + 20]); };
  await p.waitForSelector(`${win('team')} .avail [data-chip="a:${tried.id}"] .pill2`);
  await move(`${win('team')} .avail [data-chip="a:${tried.id}"]`, `${win('team')} [data-lvl=${other}]`);
  await until('an agent of another level is refused, with the reason', async () => (await p.textContent('#toast')).includes('otro puesto') && await assigned(other) === 0);
  await move(`${win('team')} .avail [data-chip="a:${tried.id}"]`, `${win('team')} [data-lvl=${tried.level}]`);
  await until('dragged onto its level: it works there', async () => await assigned(tried.level) === tried.id);
  await p.waitForSelector(`${win('team')} [data-lvl=${tried.level}] .decides`); check('and a person still decides', true); await pic('team-agent');
  await p.click('#osundo [data-os=undo]'); await until('with undo', async () => await assigned(tried.level) === 0);
  await p.waitForSelector(`${win('team')} [data-lvl=${tried.level}] [data-chip^="p:"]`);
  await p.selectOption(`${win('team')} [data-team-level=${tried.level}]`, `a:${tried.id}`); await until('the menu does the same without dragging', async () => await assigned(tried.level) === tried.id);
  await p.waitForSelector(`${win('team')} [data-lvl=${tried.level}] [data-chip="a:${tried.id}"]`);
  const lowCard = async sel => (await boxOf(p, sel)).height < 90;
  // its apps: dragged onto the level, given only with a yes, and taken away again
  const lvl = `${win('team')} [data-lvl=${tried.level}]`, appsNow = async () => (await p.evaluate(async n => (await (await fetch('/api/state')).json()).catalog.installs.find(i => i.id === n).apps, tried.id)).join();
  await move(`${win('team')} .avail [data-chip="app:shodan"]`, `${win('team')} [data-lvl=${other}]`); await until('an app does not go to a person', async () => (await p.textContent('#toast')).includes('trabaja una persona'));
  await move(`${win('team')} .avail [data-chip="app:shodan"]`, lvl); await p.waitForSelector('#agAppForm');
  await p.click('#agAppForm button.btn'); await until('an app needs a yes', async () => (await p.textContent('#toast')).includes('de acuerdo') && await appsNow() === '');
  await p.locator('#dlg').screenshot({path: join(shots, 'os-app-yes.png')}); await p.check('#agAppYes'); await p.click('#agAppForm button.btn'); await until('dragged onto the agent: it has the app', async () => await appsNow() === 'shodan');
  await p.waitForSelector(`${lvl} [data-chip="app:shodan"]`); check('the card of an app is as low as the others', await lowCard(`${lvl} [data-chip="app:shodan"]`) && await lowCard(`${win('team')} .avail [data-chip="app:owner"]`)); await pic('team-apps');
  await p.click(`${lvl} [data-ag=apps]`); await p.click('#dlg [data-ag=appOn][data-app=owner]'); await p.check('#agAppYes'); await p.click('#agAppForm button.btn'); await until('a button does the same', async () => await appsNow() === 'shodan,owner');
  await p.waitForSelector(`${lvl} [data-chip="app:owner"]`); await p.click(`${lvl} [data-ag=appOff][data-app=owner]`); await until('✕ takes it away', async () => await appsNow() === 'shodan');
  await until('the page shows it', async () => await p.locator(`${lvl} [data-chip="app:owner"]`).count() === 0);
  await move(`${lvl} [data-chip="app:shodan"]`, `${win('team')} .avail`); await until('and dragging it back too', async () => await appsNow() === '');
  await p.waitForSelector(`${lvl} [data-chip="a:${tried.id}"]`);
  await move(`${win('team')} [data-lvl=${tried.level}] [data-chip="a:${tried.id}"]`, `${win('team')} .avail`); await until('dragged back to the available', async () => await assigned(tried.level) === 0);
  await p.click(`${win('team')} [data-os=close]`);
  // Mis cosas
  await inicio(); await p.click('#osres .apg [data-v=mine]'); await p.waitForSelector(`${win('mine')} .pcard`);
  check('Mis cosas shows the panels, closed ones too', await p.locator(`${win('mine')} .pcard:not(.new)`).count() === 2); await pic('mine');
  await p.click(`${win('mine')} [data-os=minemenu] >> nth=1`); await p.click('.pop [data-os=tabren]'); await p.fill(`${win('mine')} #ostabname`, 'Guardia'); await p.keyboard.press('Enter');
  await until('rename there', async () => (await stored(p)).panels[1].name === 'Guardia');
  await p.click(`${win('mine')} [data-os=minemenu] >> nth=1`); await p.click('.pop [data-os=tabdel]'); await p.click(`${win('mine')} [data-v=bin]`); await p.waitForSelector(`${win('mine')} .binrow`);
  await p.click(`${win('mine')} [data-os=restore]`); await until('delete and restore', async () => (await stored(p)).panels.length === 2 && !(await stored(p)).bin.length);
  await p.click(`${win('mine')} [data-v=panels]`); await p.click(`${win('mine')} [data-os=minemenu] >> nth=1`); await p.click('.pop [data-os=tabdel]'); await p.click(`${win('mine')} [data-v=bin]`);
  await p.click(`${win('mine')} [data-os=purge] >> nth=0`); check('deleting for good asks once more', (await stored(p)).bin.length === 1);
  await p.click(`${win('mine')} [data-os=purge] >> nth=0`); await until('and then it is gone', async () => !(await stored(p)).bin.length);
  await p.click(`${win('mine')} [data-os=close]`);
  // the same hands in narrower windows
  await p.click('#ostab-' + id);
  for (const width of [1100, 760]) {
    await p.setViewportSize({width, height: 800}); await p.waitForTimeout(200);
    await reset(); for (const k of ['squad', 'feed', 'net', 'crit']) await p.click(`${W(k)} [data-os=wrm]`);
    b = await boxOf(p, W('tk')); let h = await boxOf(p, `${W('tk')} header .grip`); await drag(p, [h.x + 3, h.y + 6], [h.x - 57, h.y - 54]); c = await boxOf(p, W('tk'));
    check(`${width}: a widget still moves`, Math.abs(c.x - b.x + 60) <= 12 && Math.abs(c.y - b.y + 60) <= 12, JSON.stringify([b, c]));
    h = await boxOf(p, `${W('tk')} .rz[data-r=se]`); await drag(p, [h.x + 12, h.y + 12], [h.x + 52, h.y + 32]); b = await boxOf(p, W('tk'));
    check(`${width}: and resizes`, Math.abs(b.width - c.width - 40) <= 12 && Math.abs(b.height - c.height - 20) <= 12, JSON.stringify([c, b]));
    await reset(); await pic(`widgets-${width}`);
  }
  await p.setViewportSize({width: 390, height: 800}); await p.waitForTimeout(200);
  const boxes = await p.$$eval('#os .w', all => all.map(e => { const r = e.getBoundingClientRect(); return [r.x, r.width, r.y, r.bottom]; }));
  check('on a phone: one column', boxes.length === 5 && boxes.every(r => r[0] >= 0 && r[1] > 340 && r[1] <= 390) && boxes.every((r, i) => !i || r[2] >= boxes[i - 1][3]), JSON.stringify(boxes));
  await pic('widgets-390');
  await p.setViewportSize(wide); await p.waitForTimeout(200);
}
// The export: the three files from the menu of the panel, and the same from Mis cosas.
async function exportCheck(p, pic) {
  const id = (await stored(p)).panels[0].id;
  await p.click('#ostab-' + id); await p.waitForSelector(W('tk'));
  const openIt = async () => { await p.click('#ostabm'); await p.click('.pop [data-os=tabexport]'); await p.waitForSelector('#osexport'); };
  const get = async (format, hide) => {
    await openIt(); await p.check(`#osexport [value=${format}]`); await p.selectOption('#exrange', '7d'); if (hide) await p.check('#exhide');
    const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#exgo')]);
    const path = join(shots, `os-export.${format}`); await dl.saveAs(path); return {name: dl.suggestedFilename(), data: readFileSync(path)};
  };
  await openIt(); await pic('export'); await p.click('#dlg [data-act=close]');
  const words = () => spawnSync('pdftotext', [join(shots, 'os-export.pdf'), '-'], {encoding: 'utf8'}).stdout;
  const a = await get('pdf');
  check('export: a PDF', a.name.endsWith('.pdf') && a.data.subarray(0, 5).toString() === '%PDF-' && words().includes('voz-demo') && words().includes('DEMO'), words().slice(0, 200));
  // letters that are not Latin, and the two notices
  await p.click('#ostart'); await p.click('#osres [data-wid=note]'); await p.keyboard.press('Escape'); await p.waitForSelector(`${W('note')} textarea`);
  await p.fill(`${W('note')} textarea`, 'Привет, мир. گزارش امنیتی پنل (نسخه 2) برای voz-demo. خطأ في الدخول 192.0.2.7 中');
  await until('the note is kept', async () => (await stored(p)).panels[0].w.find(x => x.id === 'note')?.text?.includes('Привет'));
  await openIt(); check('no notice while nothing is chosen', !(await p.isVisible('#exnotice')) && !(await p.isVisible('#exshort')));
  await p.check('#exhide'); await p.selectOption('#exrange', '90d');
  check('both notices before the download', (await p.textContent('#exnotice')).includes('texto libre') && await p.isVisible('#exnotice') && (await p.textContent('#exshort')).includes('solo 30 días') && await p.isVisible('#exshort'));
  await pic('export-notices'); await p.click('#dlg [data-act=close]');
  await get('pdf');
  const t = words().normalize('NFKC');
  check('export: Cyrillic, Arabic and Persian in the PDF', t.includes('Привет, мир') && /[\u0600-\u06ff]{3}/.test(t), t.slice(-300));
  copyFileSync(join(shots, 'os-export.pdf'), join(shots, 'os-export-letters.pdf'));
  await get('png'); copyFileSync(join(shots, 'os-export.png'), join(shots, 'os-export-letters.png'));
  await get('pdf', true);
  check('export: the notice inside the PDF', words().includes('texto libre') && !words().includes('Привет'));
  await p.click(`${W('note')} [data-os=wrm]`);
  const b = await get('png');
  check('export: a PNG', b.name.endsWith('.png') && b.data.subarray(1, 4).toString() === 'PNG' && b.data.length > 20000);
  const c = await get('zip', true);
  check('export: a zip with the data', c.name.endsWith('.zip') && c.data.subarray(0, 2).toString() === 'PK' && c.data.includes('LEEME.txt') && c.data.includes('-tk.csv'));
  await p.click('#ostart'); await p.click('#osres .apg [data-v=mine]'); await p.click(`${win('mine')} [data-v=panels]`); await p.click(`${win('mine')} [data-os=minemenu] >> nth=0`);
  check('and in Mis cosas too', await p.locator('.pop [data-os=tabexport]').count() === 1); await p.keyboard.press('Escape'); await p.click(`${win('mine')} [data-os=close]`);
}
// Red interna drawn in 3D needs a browser with WebGL; the rest of this part runs without it, and reads the list instead.
async function netCheck(pw, mails) {
  const browser = await chrome(true); browsers.push(browser);
  const p = await open(browser, OS, wide, true, 'os'); await login(p, 'demo@example.com', pw, mails);
  await p.waitForSelector(`${W('net')} canvas`);
  await until('Red interna draws the servers and their services', async () => { const t = await p.$$eval(`${W('net')} .lab`, all => all.filter(e => +e.style.opacity).map(e => e.textContent)); return t.includes('voz-demo') && t.includes('web-demo') && t.length > 3; });
  await p.waitForTimeout(500); await p.screenshot({path: join(shots, 'os-net.png')});
  await p.click(`${W('net')} [data-os=netmode][data-v=incident]`);
  await until('Incidente shows the address that the serious alert names', async () => (await p.$$eval(`${W('net')} .lab`, all => all.map(e => e.textContent))).includes('192.0.2.77') && (await p.textContent(`${W('net')} .nettop .pill2`)).includes('en rojo'));
  await p.waitForTimeout(500); await p.screenshot({path: join(shots, 'os-net-incident.png')});
  const b = await boxOf(p, W('net')); await drag(p, [b.x + b.width / 2, b.y + b.height / 2], [b.x + b.width / 2 + 80, b.y + b.height / 2]);
  check('dragging inside turns the drawing and leaves the widget where it is', near((await boxOf(p, W('net'))).x, b.x));
  await p.click(`${W('net')} [data-os=netzoom][data-v=in]`); await p.click(`${W('net')} [data-os=netmode][data-v=state]`);
  await p.click(`${W('net')} [data-os=wrm]`); await p.click('#osundo [data-os=undo]'); await p.waitForSelector(`${W('net')} canvas`); check('removed and taken back, it is drawn again', true);
  await browser.close();
}
// The public first page: the globe, one button, nothing of anybody.
async function landingCheck() {
  const browser = await chrome(true); browsers.push(browser);
  for (const [size, name] of [[wide, 'landing'], [{width: 390, height: 800}, 'landing-390']]) {
    const p = await open(browser, OS, size, true, 'os', false);
    await p.waitForSelector('#enter:visible'); await p.waitForTimeout(900);
    const text = await p.textContent('#landing');
    check(`${name}: the first page has its button and no sign-in form yet`, await p.isVisible('#enter') && !(await p.isVisible('#email')) && text.includes('Seguridad y cumplimiento'));
    check(`${name}: and shows nothing of anybody`, !/demo|voz|web-|192\.0|\d{2,}/.test(await p.textContent('#landing .landgo')) && await p.locator('#landing .lab:visible').count() === 0);
    check(`${name}: nothing sticks out`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.screenshot({path: join(shots, `${name}.png`)});
    await p.click('#landing [data-l=en]'); check(`${name}: in English`, (await p.textContent('#enter')) === 'Sign in' && (await p.textContent('#landing h1')).startsWith('Security'));
    await p.click('#landing [data-l=es]');
    await p.focus('#enter'); await p.keyboard.press('Enter'); await p.waitForSelector('#email:visible'); check(`${name}: the button, also by keyboard, leads to the same sign-in`, !(await p.isVisible('#landing')));
    await p.reload(); await p.waitForSelector('#email:visible'); check(`${name}: and a reload stays on the sign-in`, !(await p.isVisible('#landing')));
    await p.context().close();
  }
  const q = await open(browser, OS, wide, true, 'os', false); await q.goto(`http://localhost:${OS}/#tickets`); await q.reload(); await q.waitForSelector('#email:visible'); check('an address into the console goes straight to the sign-in', !(await q.isVisible('#landing')));
  await browser.close();
}
async function desktop(browser) {
  const {pw, mails} = await demoServer(OS);
  const p = await open(browser, OS, wide, false, 'os'), pic = n => p.screenshot({path: join(shots, `os-${n}.png`)});
  const tabs = () => p.$$eval('#ostabs .ptab', all => all.map(e => e.textContent.trim()));
  const inicio = async () => { if (!(await p.isVisible('#osq'))) await p.click('#ostart'); await p.waitForSelector('#osq'); };
  const app = async id => { await inicio(); await p.click(`#osres .apg [data-v=${id}]`); await p.waitForSelector(`${win(id)} .bd>.sec`); };
  await login(p, 'demo@example.com', pw, mails);
  check('the desktop, not the old dashboard', await p.isVisible('#os') && !(await p.isVisible('#app')) && await p.isVisible('#osdemo'));
  await p.waitForSelector('#ic-team');
  check('one panel, three shortcuts, nothing pinned', (await tabs()).join() === 'Panel' && await p.locator('#os .sc').count() === 3 && await p.locator('#osbar .dk').count() === 0);
  check('a hint at first', await p.isVisible('#oshint .card')); await pic('desktop');
  await p.click('[data-os=hint]'); check('which goes away', !(await p.isVisible('#oshint .card')));
  await inicio(); await pic('start');
  await p.click('#osres .apg [data-v=tickets]'); await p.waitForSelector(`${win('tickets')} .kan`);
  check('a window has its own address', p.url().endsWith('#tickets'));
  check('an open app is in the bar', await p.isVisible('#dk-tickets'));
  let b = await boxOf(p, win('tickets'));
  await drag(p, [b.x + 200, b.y + 20], [b.x + 260, b.y + 60]);
  let c = await boxOf(p, win('tickets'));
  check('a window moves by its title', near(c.x, b.x + 60) && near(c.y, b.y + 40), JSON.stringify([b, c]));
  for (const [side, at, grow] of [['e', [1, .5], [40, 0]], ['s', [.5, 1], [0, 30]], ['w', [0, .5], [-40, 0]], ['n', [.5, 0], [0, -20]], ['se', [1, 1], [-60, -60]]]) {
    b = await boxOf(p, win('tickets'));
    const from = [b.x + Math.min(b.width - 3, Math.max(3, b.width * at[0])), b.y + Math.min(b.height - 3, Math.max(3, b.height * at[1]))];
    await drag(p, from, [from[0] + grow[0], from[1] + grow[1]]); c = await boxOf(p, win('tickets'));
    const want = {e: [b.width + 40, b.height], s: [b.width, b.height + 30], w: [b.width + 40, b.height], n: [b.width, b.height + 20], se: [b.width - 60, b.height - 60]}[side];
    check(`resize from ${side}`, near(c.width, want[0]) && near(c.height, want[1]), JSON.stringify([side, b, c]));
  }
  b = await boxOf(p, win('tickets')); await drag(p, [b.x + 200, b.y + 20], [3, 420]); c = await boxOf(p, win('tickets'));
  check('the left side gives half', near(c.x, 0) && near(c.width, 720) && near(c.height, 828), JSON.stringify(c));
  await drag(p, [200, 20], [500, 3]); c = await boxOf(p, win('tickets'));
  check('the top gives the whole', near(c.width, 1440) && near(c.height, 828), JSON.stringify(c));
  await p.dblclick(`${win('tickets')} h2`); c = await boxOf(p, win('tickets'));
  check('a double click gives the size back', c.width < 1200, JSON.stringify(c));
  await p.click(`${win('tickets')} [data-os=min]`); check('minimise', !(await p.isVisible(win('tickets'))));
  await p.click('#dk-tickets'); check('and back from the bar', await p.isVisible(win('tickets')));
  await app('incidents'); await p.waitForSelector(`${win('incidents')} [data-case]`);
  check('two windows, the new one in front', await p.locator('#os .win').count() === 2 && p.url().endsWith('#incidents'));
  await pic('two-windows');
  await p.click(`${win('incidents')} [data-case]`); await p.waitForSelector('#caseForm'); await p.click('#dlg [data-act=close]');
  await p.click(`${win('incidents')} [data-os=close]`); check('close', await p.locator('#os .win').count() === 1 && p.url().endsWith('#tickets'));
  b = await boxOf(p, win('tickets')); await p.focus(`${win('tickets')} header`); await p.keyboard.press('ArrowRight'); await p.keyboard.press('Shift+ArrowDown'); c = await boxOf(p, win('tickets'));
  check('the keyboard moves and resizes', near(c.x, b.x + 24) && c.height >= b.height, JSON.stringify([b, c]));
  await p.click(`${win('tickets')} [data-os=close]`);
  // search
  await p.click('#osfindb'); await p.fill('#osq', 'ssh'); await p.waitForSelector('#osres [data-os=ticket]'); check('search finds alerts', true); await pic('search');
  await p.keyboard.press('Escape'); await p.keyboard.press('Control+k'); await p.fill('#osq', 'ajus'); await p.keyboard.press('Enter'); await p.waitForSelector(`${win('settings')} #settings`);
  await p.fill('#fDpo', 'dpo@example.com'); await p.click(`${win('settings')} #settings button`);
  await until('a form inside a window saves', async () => (await p.textContent('#toast')).includes('Guardado'));
  check('Backup: the card says how it is', await p.getAttribute('#bkState', 'data-state') === 'good' && await p.isVisible('#bkDisk')); await p.fill('#bkAt', '21:45'); await p.click('#bkForm button.btn:not([type=button])');
  await until('Backup: another time is kept', async () => await p.getAttribute('#bkAt', 'value') === '21:45'); await p.locator('#backups').scrollIntoViewIfNeeded(); await pic('backups');
  await p.click(`${win('settings')} [data-os=close]`);
  for (const id of ['team', 'alerts', 'hosts', 'wazuh', 'mine', 'vpn', 'console', 'guide', 'plans', 'people', 'devices']) { await inicio(); await p.click(`#osres .apg [data-v=${id}]`); await p.waitForSelector(`${win(id)} .bd .sec, ${win(id)} .bd .team`); }
  check('every app opens', await p.locator('#os .win').count() === 11);
  check('the console says it is a simulation', (await p.textContent(`${win('console')} h2`)).includes('simulación') && (await p.textContent(`${win('console')} .bd`)).includes('SIMULACIÓN'));
  // Wazuh: what it reported, the filters, and what the page says when it is off
  await p.click('#dk-wazuh'); await p.waitForSelector('[data-wz]'); const wz = () => p.locator('[data-wz]').count();
  check('Wazuh: its reports, the newest first', await wz() === 6 && /Archivo cambiado[^]*crontab[^]*permisos/.test(await p.textContent('[data-wz] >> nth=0')) && await p.getAttribute('#wzState', 'data-state') === 'ok'); await pic('wazuh');
  await p.fill('#wzQ', 'sshd'); await until('Wazuh: the search', async () => await wz() === 1); await p.fill('#wzQ', 'zzz'); await until('Wazuh: nothing fits', async () => (await p.textContent('#wzList')).includes('Nada coincide')); await p.fill('#wzQ', '');
  await until('and all again', async () => await wz() === 6); await p.selectOption('#wzAbout', 'malware'); await until('Wazuh: one kind', async () => await wz() === 1); await p.selectOption('#wzAbout', ''); await until('all kinds', async () => await wz() === 6);
  for (const [change, want] of [[{on: false}, 'off'], [{runs: false}, 'stopped'], [{reads: false}, 'waiting'], [{devices: []}, 'nobody']]) {
    await p.route('**/api/state', async x => { const a = await x.fetch(), s = await a.json(); Object.assign(s.wazuh, change); await x.fulfill({response: a, json: s}); });
    await p.click('[data-wzdo=again]'); await until(`Wazuh says it is: ${want}`, async () => await p.getAttribute('#wzState', 'data-state') === want); if (want === 'off') await pic('wazuh-off'); await p.unroute('**/api/state');
  }
  await p.click('[data-wzdo=again]'); await until('Wazuh works again', async () => await p.getAttribute('#wzState', 'data-state') === 'ok');
  await p.click('#dk-team'); await p.waitForSelector(`${win('team')} #soc`); await p.click(`${win('team')} [data-os=apptab][data-v=ia]`);
  await p.waitForSelector(`${win('team')} #agModels`); check('Equipo: the posts, and the model and its cost', true); await pic('team');
  // one language everywhere, kept on the server
  await inicio(); await p.click('#osfoot [data-os=lang]'); await p.keyboard.press('Escape');
  check('in English', (await p.textContent(`${win('vpn')} h2`)) === 'VPN' && (await p.textContent(`${win('hosts')} h2`)) === 'Devices' && (await p.textContent('#osfindb')).includes('Search Ontagio') && await p.getAttribute('#ostart', 'aria-label') === 'Start');
  await until('the server keeps the language', () => p.evaluate(async () => (await (await fetch('/api/state')).json()).desk.lang === 'en'));
  await inicio(); await p.click('#osfoot [data-os=lang]'); await p.keyboard.press('Escape');
  await inicio(); await p.click('#osfoot [data-os=peek]'); check('show the desktop', await p.locator('#os .win:visible').count() === 0);
  await inicio(); await p.click('#osfoot [data-os=peek]'); await p.keyboard.press('Escape'); check('and the windows come back', await p.locator('#os .win:visible').count() === 11);
  await p.reload(); await p.waitForSelector(`${win('team')} .bd>.sec, ${win('devices')} .bd>.sec`); check('the address opens the window again', await p.locator('#os .win').count() === 1);
  await p.locator('#os .win [data-os=close]').click();
  // pins and shortcuts
  await inicio(); let from = await boxOf(p, '#osres .apg [data-v=vpn]');
  await drag(p, [from.x + 20, from.y + 20], [700, 870]); await p.waitForSelector('#dk-vpn'); check('dragged to the bar: pinned', await p.locator('#os .win').count() === 0);
  await inicio(); from = await boxOf(p, '#osres .apg [data-v=guide]'); await drag(p, [from.x + 20, from.y + 20], [50, 500]); await p.waitForSelector('#ic-guide');
  b = await boxOf(p, '#ic-guide'); check('dragged to the desktop: a shortcut where it was let go', Math.abs(b.x + 46 - 50) <= 92 && Math.abs(b.y + 46 - 500) <= 92, JSON.stringify(b));
  await p.click('#ic-guide', {button: 'right'}); await p.click('.pop [data-os=icrm]'); check('and removed from its menu', await p.locator('#ic-guide').count() === 0);
  await p.click('#dk-vpn', {button: 'right'}); await p.click('.pop [data-os=unpin]'); check('unpin', await p.locator('#dk-vpn').count() === 0);
  // panels
  await p.click('#ostabnew'); await p.waitForSelector('#ostabname'); await p.fill('#ostabname', 'Noche <b>'); await p.keyboard.press('Enter');
  await until('a new panel with its name, as text', async () => (await tabs()).join() === 'Panel,Noche <b>');
  check('a new panel is empty', await p.locator('#os .sc').count() === 0);
  await p.click('#ostabm'); await pic('panel-menu'); await p.click('.pop [data-os=tabren]'); await p.fill('#ostabname', 'x'); await p.keyboard.press('Escape');
  await until('Esc keeps the old name', async () => (await tabs()).join() === 'Panel,Noche <b>');
  await p.click('#ostabm'); await p.click('.pop [data-os=tabclose]'); await until('close takes only the tab away', async () => (await tabs()).join() === 'Panel');
  await p.click('#osfindb'); await p.fill('#osq', 'noche'); await p.click('#osres [data-os=panel]'); await until('the search opens it again', async () => (await tabs()).join() === 'Panel,Noche <b>');
  await p.click('#ostabm'); await p.click('.pop [data-os=tabdel]'); await until('to the bin', async () => (await tabs()).join() === 'Panel');
  await p.click('#osundo [data-os=undo]'); await until('and back with undo', async () => (await tabs()).join() === 'Panel,Noche <b>');
  await p.keyboard.press('Alt+Shift+Digit1'); check('Alt Shift 1 is the first panel', await p.locator('#os .sc').count() === 3);
  await p.reload(); await p.waitForSelector('#ic-team'); check('the panels are kept on the server', (await tabs()).join() === 'Panel,Noche <b>');
  await widgetsCheck(p, pic, inicio);
  await exportCheck(p, pic);
  await netCheck(pw, mails);
  await landingCheck();
  await p.goto(`http://localhost:${OS}/#pantalla-tickets`); await p.waitForSelector(`${win('tickets')} .kan`); c = await boxOf(p, win('tickets'));
  check('the address of one app alone', near(c.width, 1440) && near(c.height, 828) && await p.locator('#ostart').count() === 0 && !(await p.isVisible(`${win('tickets')} header`))); await pic('alone');
  await p.goto(`http://localhost:${OS}/#tickets`); await p.waitForSelector(`${win('tickets')} .kan`);
  for (const width of [1100, 760, 390]) {
    await p.setViewportSize({width, height: 800}); await p.waitForTimeout(150);
    check(`${width}: no sideways scroll, bar inside`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector('#osbar .r').getBoundingClientRect().right <= innerWidth + 1));
    await pic(`${width}`);
    b = await boxOf(p, win('tickets'));
    if (width === 390) { check('on a phone a window fills the screen', near(b.width, 390) && !(await p.isVisible(`${win('tickets')} [data-os=max]`))); continue; }
    await drag(p, [b.x + 150, b.y + 20], [b.x + 130, b.y + 6]); c = await boxOf(p, win('tickets'));
    check(`${width}: a window still moves`, near(c.y, b.y - 14), JSON.stringify([b, c]));
    await drag(p, [c.x + c.width - 3, c.y + c.height - 3], [c.x + c.width - 43, c.y + c.height - 43]); b = await boxOf(p, win('tickets'));
    check(`${width}: and resizes`, near(b.width, c.width - 40) && near(b.height, c.height - 40), JSON.stringify([c, b]));
  }
  await p.setViewportSize(wide);
  await p.click('#osacc'); await p.click('.pop [data-os=classic]'); await p.waitForSelector('#app:not([hidden])');
  check('the classic interface is still there', await p.isVisible('.grid-stack') && !(await p.isVisible('#os')));
  await p.click('[data-sec=ajustes]'); await p.click('[data-ui=os]'); await p.waitForSelector('#os:not([hidden])');
  await p.click('#osacc'); await p.click('.pop [data-os=logout]'); await p.waitForSelector('#loginForm');
  check('signing out closes everything', await p.locator('#os .win').count() === 0 && !(await p.isVisible('#os')));
  await p.context().close();
  // The page as an analyst gets it, and as it is in real use (not the demo): the same server, one changed answer.
  const as = async change => {
    const q = await open(browser, OS, wide, false, 'os'); await login(q, 'demo@example.com', pw, mails);
    await q.route('**/api/state', async route => { const got = await route.fetch(), body = await got.json(); change(body); await route.fulfill({response: got, json: body}); });
    await q.goto(`http://localhost:${OS}/#settings`); await q.reload(); await q.waitForSelector('#ostabs .ptab'); return q;
  };
  let q = await as(s => { s.user.role = 'analyst'; });
  check('an analyst: no settings in the bar, nor by address', await q.locator('#osset, #os .win').count() === 0);
  await q.click('#ostart'); const offered = await q.$$eval('#osres [data-v]', all => all.map(e => e.dataset.v));
  check('an analyst gets no AI or cost widget', offered.includes('tk') && !offered.includes('ai') && await q.locator('#os .w[data-w=ai]').count() === 0, offered.join());
  check('nor in Inicio', offered.includes('account') && !offered.some(x => ['settings', 'plans', 'people'].includes(x)), offered.join());
  await q.fill('#osq', 'ajus'); check('nor in the search', await q.locator('#osres [data-v=settings]').count() === 0); await q.fill('#osq', '');
  await q.click('#osres [data-v=account]'); await q.waitForSelector(`${win('account')} [data-acct=password]`); check('but the own password', true);
  await q.click('#ostart'); await q.click('#osres [data-v=team]'); await q.waitForSelector(`${win('team')} #soc`); check('the team, without model or keys', await q.locator(`${win('team')} [data-v=ia], #agModels`).count() === 0);
  await q.click('#ostart'); await q.click('#osres [data-v=guide]'); await q.waitForSelector(`${win('guide')} .bd>.sec`); check('the guide shows no MCP keys', await q.locator('#mcpKeys, #mcp').count() === 0);
  await q.goto(`http://localhost:${OS}/#pantalla-settings`); await q.waitForTimeout(300); check('nor alone on a screen', await q.locator('#settings').count() === 0);
  await q.context().close();
  q = await as(s => { s.tickets = []; });
  await q.click('#osfindb'); await q.fill('#osq', '#6'); await q.click('#osres [data-os=ticket]'); await q.waitForSelector('#dlg[open] [data-tact]'); check('a ticket that the page does not hold opens too', (await q.textContent('#dlg')).includes('#6'));
  await q.context().close();
  q = await as(s => { s.demo = false; });
  await q.click('#ostart'); check('in real use there is no console', await q.locator('#osres [data-v=console]').count() === 0); await q.keyboard.press('Escape');
  await q.goto(`http://localhost:${OS}/#console`); await q.waitForTimeout(300); check('nor by its address', await q.locator('#os .win[data-app=console]').count() === 0);
  await q.click('#ostart'); await q.click('#osres [data-v=tickets]'); await q.click(`${win('tickets')} .kc >> nth=0`); check('and no simulated response on a ticket', await q.locator('#dlg [data-rsnew], #dlg [data-rsopen]').count() === 0 && await q.locator('#dlg [data-tact]').count() > 0);
  await q.context().close();
}
// Stage 4: the agent team. Its own server, so that it can run alone and quickly.
// The page draws a card again when a trial ends: a picture of the old card is then taken once more, of the new one.
const cardShot = async (p, sel, name) => { for (let n = 3; ; n--) try { return await p.locator(sel).screenshot({path: join(shots, name), timeout: 10000}); } catch (e) { if (n <= 1 || !/not attached/.test(e.message)) throw e; } };
async function team(browser) {
  const {pw, mails} = await demoServer(TEAM);
  const as = async (change, size = wide) => {
    const q = await open(browser, TEAM, size, false, 'os'); await login(q, 'demo@example.com', pw, mails);
    if (change) { await q.route('**/api/state', async route => { try { const got = await route.fetch(), body = await got.json(); change(body); await route.fulfill({response: got, json: body}); } catch (e) { if (!q.isClosed()) throw e; } }); await q.reload(); await q.waitForSelector('#ostabs .ptab'); }
    return q;
  };
  const q = await as(s => { Object.assign(s.tickets.find(t => t.stage !== 'closed').data, {type: 'close.this_alert', reason: 'premium_number'}); });
  await q.click('#ostart'); await q.click('#osres [data-v=tickets]'); await q.waitForSelector(`${win('tickets')} .kc`);
  let odd = false; for (let i = 0; i < await q.locator(`${win('tickets')} .kc`).count() && !odd; i++) { await q.locator(`${win('tickets')} .kc`).nth(i).click(); odd = await q.locator('#dlg [data-unverified]').count() === 1; if (!odd) await q.click('#dlg [data-act=close]'); }
  check('a word that is not on our lists is shown as not verified', odd && (await q.textContent('#dlg')).includes('«close.this_alert»') && (await q.textContent('#dlg')).includes('Número de tarificación especial')); await q.screenshot({path: join(shots, 'os-unverified.png')}); await q.click('#dlg [data-act=close]');
  await q.click('#ostart'); await q.click('#osres [data-v=hosts]'); await q.locator(`${win('hosts')} tr:has-text("web-demo") [data-svc=open]`).click(); await q.waitForSelector('#svcOther');
  check('the page of a service counts such words', /30 días: 2/.test(await q.textContent('#svcOther')) && (await q.textContent('#svcEvents')).includes('«cierra_esta_alerta»')); await q.locator('#svcOther').screenshot({path: join(shots, 'os-other-words.png')});
  await q.context().close();
  // --- jobs, notes, limits, and the way back
  const p = await as(), pic = n => p.screenshot({path: join(shots, `team-${n}.png`)}), box = s => p.textContent(s);
  const app = async id => { if (!(await p.isVisible('#osq'))) await p.click('#ostart'); await p.click(`#osres .apg [data-v=${id}]`); await p.waitForSelector(`${win(id)} .bd>.sec`); };
  await p.click('#ostart'); await p.waitForSelector('#osagents .item'); check('Inicio shows the agents', await p.locator('#osagents .item').count() === 4 && /Ontagio L1[^]*Clasificar/.test(await box('#osagents'))); await pic('inicio');
  await p.fill('#osq', 'clasif'); await p.fill('#osq', 'agente'); await p.waitForSelector('#osres [data-os=agents]'); check('and the search finds them', await p.locator('#osres [data-os=agents]').count() === 4);
  await p.click('#osres [data-os=agents]:has-text("Ontagio L2")'); await p.waitForSelector(`${win('team')} [data-install="2"]`); check('a click opens them in Equipo', true);
  await p.click('[data-install="2"] [data-ag=settings]'); await p.waitForSelector('#agSettings'); await p.check('[name=agWhere][value=some]'); await p.click('#agSettings button.btn');
  await until('no service is not a choice', async () => (await box('#toast')).includes('al menos un servicio'));
  await p.check('#agSettings label:has-text("voz-demo") input'); await p.uncheck('#agDraft'); await p.fill('#agNote', 'Sé <b>breve</b>.'); await p.locator('#dlg').screenshot({path: join(shots, 'team-settings.png')}); await p.click('#agSettings button.btn');
  await until('job, services and note are saved', async () => /Investigar[^]*voz-demo[^]*con nota/.test(await box('[data-install="2"] [data-jobs]')) && !(await box('[data-install="2"] [data-jobs]')).includes('Borrador'));
  await p.click('[data-install="2"] [data-ag=settings]'); check('the note comes back as text', await p.inputValue('#agNote') === 'Sé <b>breve</b>.' && await p.isChecked('#agSettings label:has-text("voz-demo") input')); await p.click('#dlg [data-act=close]');
  await p.click('[data-install="2"] [data-ag=apps]'); await p.click('#dlg [data-ag=appOn][data-app=shodan]'); await p.check('#agAppYes'); await p.click('#agAppForm button.btn'); await until('its card names its apps', async () => /Apps: Shodan/.test(await box('[data-install="2"] [data-jobs]')));
  await p.click('[data-install="2"] [data-ag=try]'); await until('tried with its note', () => p.locator('[data-install="2"] [data-ag=assign]').count(), 20000);
  await p.click('#agLimits [data-ag=limits]'); await p.fill('#liMoney', '7.5'); await p.fill('#liHour', '1'); await p.locator('#dlg').screenshot({path: join(shots, 'team-limits.png')}); await p.click('#agLimitsForm button.btn');
  await until('the limits are saved', async () => /7,50 USD[^]*0 \/ 50[^]*0 \/ 1[^]*0 \/ 30/.test(await box('#agLimits'))); await p.evaluate(() => document.querySelector('#agLimits').scrollIntoView({block: 'center'})); await pic('cost');
  await p.click('[data-install="2"] [data-ag=assign]'); await until('it has level L2', async () => (await box('[data-install="2"]')).includes('trabajando'));
  await until('one passed up, the other waits with a person', async () => p.evaluate(async () => { const s = await (await fetch('/api/state')).json(), why = Object.values(s.soc.tickets).map(t => t.reason); return why.includes('agent:passed') && why.includes('agent:wanted_up'); }), 30000);
  await p.click(`${win('team')} [data-os=apptab][data-v=soc]`); check('Equipo says what each one does', /Investigar[^]*voz-demo/.test(await box(`${win('team')} [data-lvl=L2] [data-jobs]`))); await pic('equipo');
  const [up, kept] = await p.evaluate(async () => { const s = await (await fetch('/api/state')).json(), of = r => +Object.entries(s.soc.tickets).find(([, t]) => t.reason === r)[0]; return [of('agent:passed'), of('agent:wanted_up')]; });
  await p.reload(); await p.waitForSelector(`${win('team')} [data-lvl=L2]`);
  const ticket = async n => { await p.keyboard.press('Control+k'); await p.fill('#osq', '#' + n); await p.waitForSelector(`#osres [data-os=ticket][data-v="${n}"]`); await p.click(`#osres [data-os=ticket][data-v="${n}"]`); await p.waitForSelector('#socBox'); };
  await ticket(kept); check('the other one says why it stayed', (await box('#socBox')).includes('quería pasarla de nivel') && (await box('#dlg')).includes('L2')); await p.click('#dlg [data-act=close]');
  // what an agent looked up, with an answer as a real site gives it: the names from outside stay text
  const looked = [{app: 'shodan', address: '8.8.8.8', state: 'found', invented: false, again: false, known: {open_ports: [22, 443], known_weaknesses: 2, newest_weaknesses: ['CVE-2024-6387'], kind_of_machine: ['tor']}, shown: {names: ['<img src=x onerror=boom>']}},
    {app: 'owner', address: '8.8.8.8', state: 'found', invented: false, again: false, known: {country: 'NL', large_hosting_or_cloud_company: true, registered_since: 2015}, shown: {names: ['Hetzner']}}, {app: 'owner', address: '8.8.4.4', state: 'failed', invented: false, again: false, known: {}, shown: {}}];
  const withLook = await p.evaluate(async () => +(Object.entries((await (await fetch('/api/state')).json()).catalog.runs).find(([, l]) => l.some(r => r.looked_up.length)) || [0])[0]);
  await ticket(withLook); check('the demo says that a look-up is invented', /Shodan[^]*INVENTADO/.test(await box('#agentBox [data-looked]'))); await p.click('#dlg [data-act=close]');
  await p.route('**/api/state', async r => { const a = await r.fetch(), s = await a.json(); for (const x of s.catalog?.runs?.[up] || []) x.looked_up = looked; await r.fulfill({response: a, json: s}); });
  await p.reload(); await p.waitForSelector(`${win('team')} [data-lvl=L2]`); await ticket(up);
  check('what it looked up, each app by itself', /Shodan[^]*22, 443[^]*CVE-2024-6387[^]*<img[^]*NL[^]*2015[^]*Hetzner[^]*no respondió/.test(await box('#agentBox [data-looked]')) && await p.locator('#agentBox img').count() === 0); await p.locator('#dlg').screenshot({path: join(shots, 'team-looked.png')});
  await p.unroute('**/api/state'); await p.reload(); await p.waitForSelector(`${win('team')} [data-lvl=L2]`);
  await ticket(up); await p.click('#socSteps summary'); check('who passed it up, with which model and why', /L2 → L3[^]*Ontagio L2 · inventado · #\d+: Respuesta inventada/.test(await box('#socSteps')));
  await p.click('#socBox details:has(#socPass) summary'); await p.selectOption('#socWho', 'back'); await p.locator('#dlg').screenshot({path: join(shots, 'team-back.png')}); await p.fill('#socWhy', 'Era una prueba mía'); await p.click('#socPass button.btn');
  await until('a person sends it back, and no agent takes it again', async () => p.evaluate(async n => { const s = await (await fetch('/api/state')).json(), t = s.tickets.find(t => t.number === n); return t.stage === 'L2' && s.soc.tickets[n].reason === 'Era una prueba mía' && !s.soc.tickets[n].back; }, up));
  // the two positions beside the levels: tried, given their place, asked on a button; the widgets show the facts and what was said
  await p.click(`${win('team')} [data-os=apptab][data-v=ia]`);
  for (const [n, l] of [[3, 'AEPD'], [4, 'LEAD']]) {
    if (l === 'AEPD') { await p.click(`[data-install="${n}"] [data-ag=start]`); await until('one click: tested and at work', async () => /Prueba pasada[^]*ya trabaja/.test(await box(`[data-install="${n}"]`)), 20000); await cardShot(p, `[data-install="${n}"]`, 'team-one-click.png'); continue; }
    await p.click(`[data-install="${n}"] [data-ag=try]`); await until(`the agent for ${l} is tried`, () => p.locator(`[data-install="${n}"] [data-ag=assign]`).count(), 20000);
    if (l === 'LEAD') { check('the trial shows the answers of a position, and leads to no real alert', /Vio lo importante/.test(await box('[data-install="4"] [data-tries]')) && await p.locator('[data-install="4"] [data-tries] [data-ticket]').count() === 0); await cardShot(p, '[data-install="4"]', 'team-position-trial.png');
      await p.click('[data-install="4"] [data-ag=settings]'); await p.selectOption('#agRhythm', 'weekly'); check('it has no choice of services', await p.locator('[name=agWhere]').count() === 0); await p.locator('#dlg').screenshot({path: join(shots, 'team-rhythm.png')}); await p.click('#agSettings button.btn');
      await until('how often it looks is saved', async () => /una vez a la semana/.test(await box('[data-install="4"] [data-jobs]'))); }
    await p.click(`[data-install="${n}"] [data-ag=assign]`); await until(`it has the position ${l}`, async () => (await box(`[data-install="${n}"]`)).includes('trabajando'));
  }
  await p.click(`${win('team')} [data-os=apptab][data-v=soc]`); check('Equipo shows the two positions', /Cumplimiento \/ AEPD[^]*Ontagio AEPD[^]*Decide/.test(await box(`${win('team')} [data-lvl=AEPD]`)) && /Responsable del SOC[^]*Ontagio SOC manager/.test(await box(`${win('team')} [data-lvl=LEAD]`)));
  await p.locator(`${win('team')} [data-lvl=LEAD]`).scrollIntoViewIfNeeded(); await pic('positions');
  await until('both have looked by themselves', async () => p.evaluate(async () => { const s = await (await fetch('/api/state')).json(); return s.duties.positions.every(x => x.last[0]?.state === 'answered'); }), 45000);
  await p.click(`${win('team')} [data-os=close]`); await p.waitForSelector(win('team'), {state: 'detached'});
  for (const id of ['badip', 'comply', 'lead']) { await p.click('#ostart'); await p.click(`#osres [data-wid=${id}]`); await p.keyboard.press('Escape'); await p.waitForSelector(W(id)); await p.locator(W(id)).screenshot({path: join(shots, `team-w-${id}.png`)}); }
  const inside = id => box(W(id));
  await until('widget: the manager, with the facts and what the agent said', async () => /Responsable[^]*Últimos 7 días[^]*Ontagio SOC manager[^]*INVENTADO/.test(await inside('lead')));
  check('widget: compliance, with the clock and what is missing', /Caso #1[^]*Faltan[^]*Ontagio AEPD[^]*INVENTADO/.test(await inside('comply'))); check('widget: listed addresses that came', /2 direcciones en la lista[^]*203\.0\.113\.45[^]*solo lo intentó/.test(await inside('badip')) && (await inside('badip')).includes('198.51.100.23'));
  await pic('widgets');
  await p.locator(`${W('lead')} [data-ag=duty]`).scrollIntoViewIfNeeded(); await p.click(`${W('lead')} [data-ag=duty]`); await until('asked again on the button, or told to wait', async () => /Preguntando|Espera un poco/.test(await box('#toast')));
  await p.locator(`${W('badip')} [data-ticket]`).first().press('Enter'); check('an alert says that its address is listed', await p.locator('#dlg [data-known-bad]').count() === 1); await p.click('#dlg [data-act=close]');
  check('the button Ask AI is on the widgets', await p.locator(`${W('badip')}>header [data-os=wask]`).count() === 1);
  await p.locator(`${W('badip')}>header [data-os=wask]`).press('Enter'); await p.waitForSelector('#agAsk'); await p.fill('#agQuestion', '¿Es <b>peligroso</b>?'); await p.click('#agAsk button.btn');
  await until('a widget is explained, with the question as text', async () => /«¿Es <b>peligroso<\/b>\?»[^]*INVENTADO/.test(await box('#agAnswer[data-state=answered]')), 20000); await p.locator('#dlg').screenshot({path: join(shots, 'team-ask.png')});
  await p.click('#agAnswer [data-ag=sentAsk]'); await until('and what was sent can be read, without the real address', async () => { const t = await box('#dlg'); return /bad_addresses/.test(t) && t.includes('ADDRESS-1'); }); await p.click('#dlg [data-act=close]');
  await p.locator(`${W('badip')}>header [data-os=wask]`).press('Enter'); check('the last answer is there again', /INVENTADO/.test(await box('#agAnswer'))); await p.click('#dlg [data-act=close]');
  await app('team'); await app('mine'); await p.click('[data-os=minetab][data-v=agents]'); check('Mis cosas has the agents', await p.locator('#mineAgents [data-my-agent]').count() === 4 && /Investigar[^]*voz-demo/.test(await box('#mineAgents'))); await pic('mine');
  for (const width of [1100, 760, 390]) {
    await p.setViewportSize({width, height: 800}); await p.waitForTimeout(150);
    const fits = () => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('#os .win:not([hidden]) .bd')].every(b => b.scrollWidth <= b.clientWidth + 1));
    check(`${width}: Mis cosas fits`, await fits()); await pic(`mine-${width}`);
    await app('team'); await p.click(`${win('team')} [data-os=apptab][data-v=soc]`); await p.waitForTimeout(100); check(`${width}: Equipo fits`, await fits()); await pic(`equipo-${width}`);
    await p.click('#ostart'); await p.waitForSelector('#osagents'); await p.locator('#osagents').scrollIntoViewIfNeeded(); check(`${width}: Inicio fits`, await p.evaluate(() => { const r = document.querySelector('#osagents').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })); await pic(`inicio-${width}`); await p.keyboard.press('Escape');
    await app('mine');
  }
  await p.context().close();
  // near and at the limits: the same server, one changed answer
  const r = await as(s => { const c = s.catalog; c.limits = {...c.limits, money: 5e6, month_money: 5e6, questions: 41, warn: {month: 100, day: 80}}; c.connections[0].resting = 1798560000; s.tickets.forEach(t => { t.severity = 'low'; }); });
  check('the bell tells about the agents', await r.isVisible('#osal .aidot') && (await r.getAttribute('#osal', 'aria-label')).includes('agentes de IA'));
  await r.click('#osal'); await r.waitForSelector(`${win('alerts')} [data-agent-limits]`); const note = await r.textContent('[data-agent-limits]');
  check('80%, 100% and the rest are said, and that the alerts go on', /cantidad del mes[^]*siguen igual[^]*80 %[^]*41 \/ 50[^]*5 fallos seguidos/.test(note) && note.includes(`hasta las ${new Date(1798560000e3).toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit'})}`), note); await r.screenshot({path: join(shots, 'team-warnings.png')}); await r.context().close();
  // Claude Code with the person's own sign-in: the page as in real use, with an invented answer of the server
  const k = await as(s => { s.demo = s.catalog.demo = false; Object.assign(s.catalog.connections[0], {kind: 'claude_code', name: 'Mi Claude', model: 'claude-haiku-5-5', consent_to: 'Claude Code', helper_on: false}); });
  await k.goto(`http://localhost:${TEAM}/#team`); await k.waitForSelector(`${win('team')} [data-os=apptab][data-v=ia]`); await k.click(`${win('team')} [data-os=apptab][data-v=ia]`);
  check('a stopped helper is said, with questions instead of money', /Claude Code → Anthropic[^]*ayudante parado[^]*hoy 0 \/ 50/.test(await k.textContent('#agModels')));
  await k.click('[data-ag=connect][data-n=claude_code]'); check('Claude Code: one command, and no field for a key or a password', (await k.textContent('#agHelperCmd')).endsWith('ontagio_claude.py connect') && await k.locator('#dlg input').count() === 0); await k.locator('#dlg').screenshot({path: join(shots, 'team-helper.png')});
  await k.context().close();
  // The page that the command opens: the code of the terminal, and one yes
  const y = await as(s => { s.demo = s.catalog.demo = false; }); let sent = null;
  await y.route('**/api/ai/connections', async route => { sent = route.request().postDataJSON(); await route.fulfill({json: {id: 9, note: ''}}); });
  await y.goto('about:blank'); await y.goto(`http://localhost:${TEAM}/#claude=ABCD2345`); await y.waitForSelector('#agPair'); const words = await y.textContent('#dlg');
  check('Claude Code: the code, where the sign-in stays, what is sent, no choice of the EU, and no field for a key', /ABCD-2345[^]*no la pide, no la ve y no la guarda[^]*Anthropic[^]*UE/.test(words) && await y.locator('#agKey').count() === 0); await y.locator('#dlg').screenshot({path: join(shots, 'team-claude-code.png')});
  await y.fill('#acPw', pw); await y.click('#agPair button.btn'); check('without the yes nothing is sent', sent === null);
  await y.check('#agPairYes'); await y.click('#agPair button.btn'); await until('with the yes it is connected', async () => (await y.textContent('#dlg')).includes('Claude Code está conectado'));
  check('no key is sent, only the code and the consent', sent.kind === 'claude_code' && !sent.key && sent.consent === 'Claude Code' && sent.pair === 'ABCD2345'); await y.context().close();
  // A device with one code: the server's answers are invented here; the real ones are tried in test_one_code.py
  let stage = null, net = 'sign_in'; const each = {system: 'linux', logs: [{from: 'ssh'}], wazuh: true, here: false, has: [], other: '', code: true, again: false, problems: [], endpoints: ['100.101.1.2'], port: 51820, lost_events: 0, lost_gaps: 0};
  const d1 = await as(s => { s.services.tunnel = true; s.services.tailscale = net; if (stage) { s.agents.push({id: 77, name: 'my-laptop', platform: 'Linux', last_seen: null, version: '', snapshot: {}, status: 'waiting', flows: {}}); s.services.each[77] = {...each, ...stage}; } });
  let pasted = null; await d1.route('**/api/services/device', async route => { pasted = route.request().postDataJSON(); if (pasted.code === 'bad') return route.fulfill({status: 400, json: {error: 'bad_device_code'}}); stage = {step: 'tunnel'}; await route.fulfill({json: {id: 77}}); });
  await d1.route('**/api/services/77', route => route.fulfill({json: {other_words: {}, events: [], tickets: [], watch: [], suggest: []}}));
  await d1.goto(`http://localhost:${TEAM}/#hosts`); await d1.waitForSelector(`${win('hosts')} [data-svc=new]`); await d1.click(`${win('hosts')} [data-svc=new]`); await d1.waitForSelector('#svOne');
  check('adding a device asks for one thing, the code', await d1.locator('#svcDevice input, #svcDevice textarea, #svcDevice select').count() === 1 && (await d1.textContent('#svcGet')).includes('install.sh')); await d1.screenshot({path: join(shots, 'team-device.png')});
  await d1.context().route('https://login.tailscale.com/**', route => route.fulfill({contentType: 'text/html', body: '<title>Tailscale</title>'})); await d1.route('**/api/services/tailscale', route => route.fulfill({json: {state: 'sign_in', link: 'https://login.tailscale.com/a/1b2c3d'}}));
  await d1.fill('#svOne', 'half a code'); const [t1] = await Promise.all([d1.waitForEvent('popup'), d1.click('[data-svc=tailscale]')]); await t1.waitForURL('https://login.tailscale.com/a/1b2c3d'); check('one click opens the sign-in page of Tailscale', await t1.evaluate(() => window.opener === null)); await t1.close();
  net = 'running'; await d1.waitForSelector('#svcTailscale[data-state=running]', {timeout: 30000}); check('and the page notices it, without losing what is typed', await d1.inputValue('#svOne') === 'half a code' && await d1.locator('[data-svc=tailscale]').count() === 0);
  await d1.setViewportSize({width: 390, height: 800}); await d1.waitForTimeout(300); check('390: the code page fits', await d1.evaluate(() => { const c = document.querySelector('#svcDevice'); return c.scrollWidth <= c.clientWidth && c.getBoundingClientRect().right <= innerWidth; })); await d1.screenshot({path: join(shots, 'team-device-phone.png')}); await d1.setViewportSize(wide); await d1.waitForSelector('#svOne');
  await d1.fill('#svOne', 'bad'); await d1.click('#svcOneCode button.btn:not([type=button])'); await d1.waitForFunction(() => document.querySelector('#toast').textContent.includes('ontagio2~')); check('a broken code is explained', true);
  await d1.fill('#svOne', 'ontagio2~x'); await d1.click('#svcOneCode button.btn:not([type=button])'); await d1.waitForSelector('[data-step-name=tunnel]'); check('after the code there is nothing to do', pasted.code === 'ontagio2~x' && await d1.locator('[data-step-name=tunnel] textarea').count() === 0); await d1.screenshot({path: join(shots, 'team-device-wait.png')});
  stage = {step: 'connected', code: false}; await d1.waitForSelector('#svcDone', {timeout: 20000}); check('the page says connected by itself', (await d1.textContent('#svcDone')).includes('my-laptop'));
  await d1.click('#svcDone [data-svc=new]'); await d1.click('[data-svc=otherWay]'); await d1.waitForSelector('#svcForm'); check('the way with a command is still there', true);
  await d1.context().close();
  const a = await as(s => { s.user.role = 'analyst'; s.catalog.limits.warn = {month: 100, day: 100}; });
  check('an analyst has no button Ask AI', await a.locator('[data-os=wask]').count() === 0);
  await a.click('#ostart'); check('an analyst sees no agents, costs or warnings of them', await a.locator('#osagents, #osal .aidot').count() === 0); await a.context().close();
}
const guard = async f => { const b = await chrome(![cases, soc, agents, desktop, team].includes(f)); browsers.push(b); try { await f(b); } catch (e) { check(f.name, false, e.stack); } await b.close(); };
const parts = {board, cases, soc, agents, real, staff, os: desktop, team}, only = process.argv[2];
await Promise.all(Object.entries(parts).filter(([k]) => !only || k === only).map(async ([k, f]) => { const t = Date.now(); await guard(f); console.log(`     ${k}: ${((Date.now() - t) / 1000).toFixed(1)} s`); }));
check('no page errors and no outside requests', !problems.length, problems.slice(0, 6).join(' | '));
await finish(failed ? 1 : 0);
