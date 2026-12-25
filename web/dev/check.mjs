// Opens the console in Chrome: demo mode first, then a real server with the real agent and an invented Lab log.
//   node web/dev/check.mjs        pictures go to web/dev/shots/. One part only: check.mjs board/cases/real
import {spawn, spawnSync} from 'node:child_process';
import {createHmac} from 'node:crypto';
import {appendFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root = fileURLToPath(new URL('../..', import.meta.url)), shots = join(root, 'web/dev/shots'), py = join(root, '.venv/bin/python');
mkdirSync(shots, {recursive: true});
const tmp = mkdtempSync(join(tmpdir(), 'ontagio-check-')), kids = [];
let failed = 0;
const t0 = Date.now(), check = (n, ok, d = '') => { if (!ok) failed++; console.log(`${ok ? "ok  " : "FAIL"} ${((Date.now() - t0) / 1000).toFixed(1).padStart(5)} ${n}${ok ? "" : " " + d}`); };
function start(args, env = {}, cwd = join(root, 'server')) {
  const k = spawn(py, args, {cwd, env: {...process.env, ...env}}); k.out = '';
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
  const d = start(['-m', 'ontagio', 'serve', '--demo', '--port', String(port)]);
  await until(`demo starts (${port})`, async () => (await fetch(`http://localhost:${port}/healthz`)).ok);
  const pw = /demo@example\.com\s+(\S+)/.exec(d.out)[1], mails = async () => { await new Promise(r => setTimeout(r, 300)); return (await (await fetch(`http://localhost:${port}/demo/mail.json`)).json())[0].text; };
  return {pw, mails};
}
async function board(browser) {
  const {pw, mails} = await demoServer(18091);
  const p = await open(browser, 18091, wide);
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
  const {pw, mails} = await demoServer(18093); let p = await open(browser, 18093, wide, false), dl; await login(p, 'demo@example.com', pw, mails);
  for (const s of ['agentes', 'vpn', 'incidentes', 'tickets', 'guia', 'ajustes', 'planes']) { await p.click(`[data-sec=${s}]`); await p.waitForTimeout(80); await p.screenshot({path: join(shots, s + '.png')}); }
  await p.click('[data-sec=incidentes]'); await p.click('.card [data-case="1"]');
  await p.fill('#f_measures', 'Clave cambiada <b>x</b>'); await p.click('#caseForm button.btn:not([type=button])');
  await until('the draft is saved', async () => (await p.textContent('#toast')).includes('Guardado') && await p.inputValue('#f_measures') === 'Clave cambiada <b>x</b>');
  await p.click('[data-cact=approve]'); await until('a person approves', async () => p.isVisible('[data-cact=notified]'));
  await p.screenshot({path: join(shots, 'case.png')});
  dl = p.waitForEvent('download'); await p.click('[data-cact=pdf]');
  const file = readFileSync(await (await dl).path()); writeFileSync(join(shots, 'case.pdf'), file);
  check('PDF', file.subarray(0, 5).toString() === '%PDF-');
  await p.click('[data-act=close]');
  await p.click('[data-sec=dispositivos]'); await until('my devices', async () => (await p.textContent('#content')).includes('Chrome'));
  await p.screenshot({path: join(shots, 'devices.png')});
  await p.click('[data-sec=ajustes]'); await p.click('[data-acct=totp-start]'); await p.fill('#acPw', pw); await p.click('#acctForm button.btn'); await p.waitForSelector('#dlg img');
  check('the QR picture loads', await p.evaluate(() => document.querySelector('#dlg img').naturalWidth > 100));
  await p.screenshot({path: join(shots, 'totp.png')});
  await p.fill('#acCode', totp(await p.textContent('#secret'))); await p.fill('#acPw', pw); await p.click('#acctForm button.btn'); await p.waitForSelector('#recovery');
  check('ten recovery codes', (await p.textContent('#recovery')).trim().split('\n').length === 10);
  const spare = (await p.textContent('#recovery')).trim().split('\n');
  await p.click('[data-act=close]'); await p.click('[data-sec=incidentes]'); await p.click('#lang [data-l=en]');
  check('English', (await p.textContent('#nav')).includes('Settings') && (await p.textContent('#content')).includes('Open cases'));
  await p.context().close();
  p = await open(browser, 18093, {width: 390, height: 800}, false); await first(p, 'demo@example.com', pw); await p.waitForSelector('#codeForm');
  check('with the app on, no e-mail step', !(await p.isVisible('#number')));
  await p.fill('#code', spare[0]); await p.click('#codeForm button.btn'); await p.waitForSelector('#app:not([hidden])'); await p.waitForTimeout(900);
  await p.screenshot({path: join(shots, 'phone.png')});
  check('no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await p.context().close();
}
async function real(browser) {
  const env = {ONTAGIO_DATA: join(tmp, 'data')}, mail = 'check@ontagio.local', pass = 'only for this check';
  const made = spawnSync(py, ['-c', `import sys; sys.argv=['x','serve','--port','1']\nfrom pathlib import Path\nfrom ontagio import db,auth\nimport os,time\nf=Path(os.environ['ONTAGIO_DATA']); f.mkdir()\nc=db.connect(f/'ontagio.db')\nc.execute("INSERT INTO orgs(slug,name,created) VALUES('c','Check',0)")\nc.execute("INSERT INTO users(org_id,email,name,pw,created) VALUES(1,?,'c',?,0)",('${mail}',auth.hash_password('${pass}')))`], {cwd: join(root, 'server'), env: {...process.env, ...env}});
  if (made.status) throw Error(String(made.stderr));
  start(['-m', 'ontagio', 'serve', '--port', '18092'], env);
  await until('the real server starts', async () => (await fetch('http://localhost:18092/healthz')).ok);
  const box = join(tmp, 'data/mail'), p = await open(browser, 18092, wide); await login(p, mail, pass, async () => { await new Promise(r => setTimeout(r, 400)); return readFileSync(join(box, readdirSync(box).sort().at(-1)), 'utf8'); });
  check('no demo mark, no invented numbers', !(await p.isVisible('#demo')) && (await p.textContent('[data-w=stats]')).includes('sin agentes'));
  await p.screenshot({path: join(shots, 'real-empty.png')});
  await p.click('[data-sec=agentes]'); await p.click('[data-act=newagent]');
  await p.fill('#aName', 'laptop'); await p.fill('#aPlat', 'Ximeron Lab'); await p.click('#agentForm .btn'); await p.waitForSelector('#cfg');
  const cfg = JSON.parse(await p.textContent('#cfg')), lab = join(tmp, 'lab.log');
  writeFileSync(lab, '');
  Object.assign(cfg, {every_seconds: 5, logs: [{file: lab, parser: 'lab', service: 'lab'}], services: [{name: 'console', url: 'http://localhost:18092/healthz'}], location: {label: 'ES', lat: 40.4, lon: -3.7}, destinations: [{label: 'Google', lat: 37.4, lon: -122.1}]});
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
const guard = async f => { const b = await chrome(f !== cases); try { await f(b); } catch (e) { check(f.name, false, e.stack); } await b.close(); };
const parts = {board, cases, real}, only = process.argv[2];
await Promise.all(Object.entries(parts).filter(([k]) => !only || k === only).map(async ([k, f]) => { const t = Date.now(); await guard(f); console.log(`     ${k}: ${((Date.now() - t) / 1000).toFixed(1)} s`); }));
kids.forEach(k => k.kill()); rmSync(tmp, {recursive: true});
check('no page errors and no outside requests', !problems.length, problems.slice(0, 6).join(' | '));
process.exit(failed ? 1 : 0);
