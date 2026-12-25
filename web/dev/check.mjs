// Opens the console in Chrome: demo mode first, then a real server with the real agent and an invented Lab log.
//   node web/dev/check.mjs        pictures go to web/dev/shots/. One part only: check.mjs board/cases/real
// Three servers share one throw-away PostgreSQL cluster. CHECK_PORT: first of the three ports (18091).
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
const tmp = mkdtempSync(join(existsSync('/dev/shm') ? '/dev/shm' : tmpdir(), 'ontagio-check-')), kids = [], browsers = [], LIMIT = 140;
const BOARD = +(process.env.CHECK_PORT || 18091), REAL = BOARD + 1, CASES = BOARD + 2;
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
  p.on('console', m => { if (m.type() === 'error' && !/401/.test(m.text()) && (map || !/WebGL/.test(m.text()))) problems.push(m.text()); });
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
  check('the plans page is a test, and says what is only planned', (await p.textContent('#billingTest')).includes('no se cobra nada') && /Plazos DORA\s*previsto/.test(await p.textContent('#content')));
  await p.click('[data-plan=dora]'); await p.fill('#acPw', pw); await p.click('#billForm button.btn'); await p.waitForSelector('[data-r=paid]');
  check('the test payment page', (await p.textContent('.demo')).includes('TEST') && (await p.textContent('#amount')).includes('390')); await p.screenshot({path: join(shots, 'billing-test.png')});
  await p.click('[data-r=paid]'); await p.waitForSelector('#done'); await p.click('a[href="/"]'); await p.waitForSelector('#app:not([hidden])'); await p.click('[data-sec=planes]');
  check('paid: the plan changed', /Plan actual\s*DORA/.test(await p.textContent('#billing')) && (await p.textContent('#billing')).includes('activa') && (await p.textContent('#billingHistory')).includes('Pago recibido'));
  await p.click('[data-bill=cancel]'); await p.fill('#acPw', pw); await p.click('#billForm button.btn'); await until('cancelled at the end of the period', async () => (await p.textContent('#billing')).includes('Sigue activa hasta'));
  await p.click('#lang [data-l=en]'); check('the plans in English', /DORA deadlines\s*planned/.test(await p.textContent('#content')) && /Current plan\s*DORA/.test(await p.textContent('#billing')) && (await p.textContent('#content')).includes('Payment received')); await p.screenshot({path: join(shots, 'billing-en.png')}); await p.click('#lang [data-l=es]');
  await p.click('[data-sec=ajustes]'); check('AI help is off at first', (await p.textContent('#aiState')) === 'desactivada');
  await p.click('[data-ai-switch=on]'); await until('AI help is switched on', async () => (await p.textContent('#aiState')) === 'activada');
  await p.locator('#aiCard').screenshot({path: join(shots, 'ai-settings.png')});
  await p.click('[data-sec=tickets]');
  await until('the ticket shows a simulated suggestion', async () => {
    await p.reload(); await p.waitForSelector('#app:not([hidden])'); await p.click('[data-sec=tickets]'); await p.click('.kc:has-text("Errores repetidos")');
    return /Sugerencia de la IA\s*SIMULADO[^]*Decide una persona/.test(await p.textContent('#aiBox', {timeout: 1000})); });
  await p.click('#aiBox summary'); await p.click('[data-ai-sent]'); await until('the page shows what was sent', async () => (await p.textContent('#aiSent')).includes('service_errors'));
  await p.locator('#dlg').screenshot({path: join(shots, 'ai-ticket.png')}); await p.click('[data-act=close]');
  await p.click('#lang [data-l=en]'); await p.click('.kc:has-text("Repeated service")'); check('the suggestion in English', (await p.textContent('#aiBox')).includes('A person decides.')); await p.click('[data-act=close]');
  await p.click('[data-sec=ajustes]'); await p.locator('#aiCard').screenshot({path: join(shots, 'ai-settings-en.png')}); await p.click('#lang [data-l=es]');
  await p.click('[data-sec=guia]'); await p.click('[data-mcp=new]'); await p.fill('#mcpName', 'IA <b>x</b>'); await p.fill('#acPw', pw); await p.click('#mcpForm button.btn'); await p.waitForSelector('#mcpToken');
  const key = await p.textContent('#mcpToken'), ask = () => fetch(`http://localhost:${CASES}/mcp`, {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + key, 'MCP-Protocol-Version': '2025-11-25'},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name: 'get_overview'}})});
  check('an AI can read with its key', (await (await ask()).json()).result.structuredContent.live_breach_cases === 1);
  await p.click('[data-act=close]'); await p.click('[data-sec=tickets]'); await p.click('[data-sec=guia]');
  await until('the page shows what the AI read', async () => (await p.textContent('#mcpCalls')).includes('Estado general') && (await p.textContent('#mcpKeys')).includes('IA <b>x</b>'));
  check('the key is not shown again', !(await p.content()).includes(key));
  await p.screenshot({path: join(shots, 'mcp.png'), fullPage: true}); await p.locator('#mcp').screenshot({path: join(shots, 'mcp-card.png')});
  await p.click('#mcpKeys [data-mcp=revoke]'); await p.click('#dlg [data-mcp=yes]'); await until('the key is revoked', async () => (await p.textContent('#mcpKeys')).includes('anulada') && (await ask()).status === 401);
  await p.click('[data-sec=incidentes]'); await p.click('.card [data-case="1"]');
  await p.fill('#f_measures', 'Clave cambiada <b>x</b>'); await p.click('#caseForm button.btn:not([type=button])');
  await until('the draft is saved', async () => (await p.textContent('#toast')).includes('Guardado') && await p.inputValue('#f_measures') === 'Clave cambiada <b>x</b>');
  await p.click('[data-cact=approve]'); await until('a person approves', async () => p.isVisible('[data-cact=notified]'));
  check('the case history names the person', /borrador guardado[^]*demo@example.com/.test(await p.textContent('#history')));
  await p.screenshot({path: join(shots, 'case.png')});
  dl = p.waitForEvent('download'); await p.click('[data-cact=pdf]');
  const file = readFileSync(await (await dl).path()); writeFileSync(join(shots, 'case.pdf'), file);
  check('PDF', file.subarray(0, 5).toString() === '%PDF-');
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
from ontagio import pg
from ontagio.db import DB
from ontagio.__main__ import add_user, server_key
c = pg.Cluster(Path(os.environ['ONTAGIO_DATA']), fast=True).start()
c.prepare('ontagio_check')
server_key(c, 'ontagio_check', c.folder)          # as add-user does: only while there is nobody
async def go():
    db = await DB(c, 'ontagio_check').open()
    await add_user(db, 'Check', '${mail}', 'Check', '${pass}')
    await db.close()
asyncio.run(go())
c.stop_if_idle()`], env);
  while (!ended(maker)) await new Promise(r => setTimeout(r, 50));
  if (maker.exitCode) throw Error(maker.out);
  start(['-m', 'ontagio', 'serve', '--port', String(REAL)], env);
  await until('the real server starts', async () => (await fetch(`http://localhost:${REAL}/healthz`)).ok, 30000);
  const box = join(tmp, 'data/mail'), p = await open(browser, REAL, wide); await login(p, mail, pass, async () => { await new Promise(r => setTimeout(r, 400)); return readFileSync(join(box, readdirSync(box).sort().at(-1)), 'utf8'); });
  check('no demo mark, no invented numbers', !(await p.isVisible('#demo')) && (await p.textContent('[data-w=stats]')).includes('sin agentes'));
  await p.screenshot({path: join(shots, 'real-empty.png')});
  await p.click('[data-sec=agentes]'); await p.click('[data-act=newagent]');
  await p.fill('#aName', 'laptop'); await p.fill('#aPlat', 'Ximeron Lab'); await p.click('#agentForm .btn'); await p.waitForSelector('#cfg');
  const cfg = JSON.parse(await p.textContent('#cfg')), lab = join(tmp, 'lab.log');
  writeFileSync(lab, '');
  Object.assign(cfg, {every_seconds: 5, logs: [{file: lab, parser: 'lab', service: 'lab'}], services: [{name: 'console', url: `http://localhost:${REAL}/healthz`}], location: {label: 'ES', lat: 40.4, lon: -3.7}, destinations: [{label: 'Google', lat: 37.4, lon: -122.1}]});
  writeFileSync(join(tmp, 'agent.json'), JSON.stringify(cfg));
  const agent = start([join(root, 'agent/ontagio_agent.py'), join(tmp, 'agent.json')], {}, tmp);
  await p.click('[data-act=close]');
  await until('the agent appears as active', async () => (await p.textContent('#content')).includes('● activo'), 15000);
  let text = '2026-12-24 20:00:00,1 INFO lab.sessions start user=g:SECRET machine=m1\n';
  for (let i = 0; i < 12; i++) text += `2026-12-24 20:00:0${i % 10},1 INFO lab.http sign-in refused: SECRET\n`;
  appendFileSync(lab, text);
  await p.click('[data-sec=tickets]');
  await until('refused sign-ins become a ticket', async () => (await p.textContent('#content')).includes('Muchos inicios de sesión rechazados'), 15000);
  await p.click('[data-sec=panel]'); await p.waitForTimeout(600); await p.screenshot({path: join(shots, 'real-agent.png')});
  const st = await p.evaluate(async () => (await fetch('/api/state')).text());
  check('no private text from the log', !st.includes('SECRET') && JSON.parse(st).agents[0].snapshot.ports.length > 0);
  check('the agent has no complaints', agent.out === '', agent.out);
}
const guard = async f => { const b = await chrome(f !== cases); browsers.push(b); try { await f(b); } catch (e) { check(f.name, false, e.stack); } await b.close(); };
const parts = {board, cases, real}, only = process.argv[2];
await Promise.all(Object.entries(parts).filter(([k]) => !only || k === only).map(async ([k, f]) => { const t = Date.now(); await guard(f); console.log(`     ${k}: ${((Date.now() - t) / 1000).toFixed(1)} s`); }));
check('no page errors and no outside requests', !problems.length, problems.slice(0, 6).join(' | '));
await finish(failed ? 1 : 0);
