// Opens the console in Chrome: demo mode first, then a real server with the real agent and an invented log.
//   node web/dev/check.mjs        pictures go to web/dev/shots/. One part only: check.mjs board/cases/soc/agents/real/staff
// Seven servers share one throw-away PostgreSQL cluster. CHECK_PORT: first of the seven ports (18091).
// Whatever happens, everything that it starts is stopped and its folder removed; after LIMIT seconds it gives up.
import {spawn, spawnSync} from 'node:child_process';
import {createHmac} from 'node:crypto';
import {appendFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root = fileURLToPath(new URL('../..', import.meta.url)), shots = join(root, 'web/dev/shots'), py = join(root, '.venv/bin/python');
mkdirSync(shots, {recursive: true});
const tmp = mkdtempSync(join(existsSync('/dev/shm') ? '/dev/shm' : tmpdir(), 'ontagio-check-')), kids = [], browsers = [], LIMIT = 200;
const BOARD = +(process.env.CHECK_PORT || 18091), REAL = BOARD + 1, CASES = BOARD + 2, STAFF = BOARD + 3, INSIDE = BOARD + 4, SOC = BOARD + 5, AGENTS = BOARD + 6;
const own = {ONTAGIO_DATA: join(tmp, 'data'), ONTAGIO_CONFIG: join(tmp, 'settings.local.json'), ONTAGIO_PG_FAST: '1'};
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
const chrome = map => chromium.launch({executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: map ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : ['--disable-gpu']});
const problems = [];
async function open(browser, port, size, map = true) {
  const ctx = await browser.newContext({viewport: size, reducedMotion: 'reduce', acceptDownloads: true}), p = await ctx.newPage();
  if (!map) await p.addInitScript(() => { const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...a) { return /webgl/.test(kind) ? null : get.call(this, kind, ...a); }; });
  p.on('pageerror', e => problems.push('page: ' + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/status of 40[01] /.test(m.text()) && (map || !/WebGL/.test(m.text()))) problems.push(m.text()); });
  p.on('request', r => { if (!r.url().startsWith(`http://localhost:${port}`) && !/^(blob|data):/.test(r.url())) problems.push('outside request ' + r.url()); });
  await p.goto(`http://localhost:${port}`); return p;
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
  await p.waitForSelector('#app:not([hidden])'); await other.close();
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
  await p.click('[data-sec=dispositivos]'); await until('my devices', async () => (await p.textContent('#content')).includes('Chrome'));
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
  await login(p, 'demo@example.com', pw, mails); await p.click('[data-sec=ia]'); check('two agents of ours, not tried yet', await p.locator('[data-install]').count() === 2 && /sin probar[^]*sin probar/.test(await text())); await pic('start');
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
  await p.click('[data-install="1"] [data-ag=remove]'); await p.click('[data-ag=removeYes]'); await until('removed', async () => await p.locator('[data-install]').count() === 1);
  await p.click('[data-sec=soc]'); check('the level is mine again', (await text('#soc tr[data-level=L1]')).includes('una persona')); await p.click('[data-sec=incidentes]'); await p.click('#content [data-case]:visible'); await p.click('#dora summary'); check('DORA: not legally checked, no deadline', /no revisado por un abogado/.test(await text('#dora')) && !(await p.locator('#dora [data-deadline]').count()));
  await p.fill('#d_cause', 'Una <b>clave</b>'); await p.click('#doraForm button'); await until('DORA notes are saved', async () => (await text('#toast')).includes('Guardado')); await p.locator('#dlg').screenshot({path: join(shots, 'agents-dora.png')}); await p.click('[data-act=close]');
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
const guard = async f => { const b = await chrome(![cases, soc, agents].includes(f)); browsers.push(b); try { await f(b); } catch (e) { check(f.name, false, e.stack); } await b.close(); };
const parts = {board, cases, soc, agents, real, staff}, only = process.argv[2];
await Promise.all(Object.entries(parts).filter(([k]) => !only || k === only).map(async ([k, f]) => { const t = Date.now(); await guard(f); console.log(`     ${k}: ${((Date.now() - t) / 1000).toFixed(1)} s`); }));
check('no page errors and no outside requests', !problems.length, problems.slice(0, 6).join(' | '));
await finish(failed ? 1 : 0);
