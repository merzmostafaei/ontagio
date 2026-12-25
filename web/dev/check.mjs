// Opens the console in Chrome: demo mode first, then a real server with the real agent and an invented Lab log.
//   node web/dev/check.mjs        pictures go to web/dev/shots/
import {spawn, spawnSync} from 'node:child_process';
import {appendFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root = fileURLToPath(new URL('../..', import.meta.url)), shots = join(root, 'web/dev/shots'), py = join(root, '.venv/bin/python');
mkdirSync(shots, {recursive: true});
const tmp = mkdtempSync(join(tmpdir(), 'ontagio-check-')), kids = [];
let failed = 0;
const check = (n, ok, d = '') => { if (!ok) failed++; console.log(`${ok ? 'ok  ' : 'FAIL'} ${n}${ok ? '' : ' ' + d}`); };
function start(args, env = {}, cwd = join(root, 'server')) {
  const k = spawn(py, args, {cwd, env: {...process.env, ...env}}); k.out = '';
  k.stdout.on('data', d => { k.out += d; }); k.stderr.on('data', d => { k.out += d; }); kids.push(k); return k;
}
const until = async (n, fn, ms = 12000) => { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn().catch(() => 0); if (v) { check(n, true); return v; } await new Promise(r => setTimeout(r, 150)); } check(n, false, 'timeout'); };
const browser = await chromium.launch({executablePath: process.env.CHROME || '/usr/bin/google-chrome', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
const problems = [];
async function open(port, size) {
  const ctx = await browser.newContext({viewport: size, reducedMotion: 'reduce', acceptDownloads: true}), p = await ctx.newPage();
  p.on('pageerror', e => problems.push('page: ' + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/401/.test(m.text())) problems.push(m.text()); });
  p.on('request', r => { if (!r.url().startsWith(`http://localhost:${port}`) && !/^(blob|data):/.test(r.url())) problems.push('outside request ' + r.url()); });
  await p.goto(`http://localhost:${port}`); return p;
}
async function login(p, mail, pw) { await p.fill('#email', mail); await p.fill('#password', pw); await p.click('#loginForm button.btn'); await p.waitForSelector('#app:not([hidden])'); }
const wide = {width: 1440, height: 900};
// The two parts are independent and share one browser.
async function demo() {
  const d = start(['-m', 'ontagio', 'serve', '--demo', '--port', '18091']);
  await until('demo starts', async () => (await fetch('http://localhost:18091/healthz')).ok);
  const pw = /demo@ontagio\.local\s+(\S+)/.exec(d.out)[1];
  let p = await open(18091, wide);
  await p.screenshot({path: join(shots, 'login.png')});
  await p.fill('#email', 'demo@ontagio.local'); await p.fill('#password', 'wrong'); await p.click('#loginForm button.btn');
  await until('wrong password is refused', async () => (await p.textContent('#toast')).includes('incorrectos'));
  await login(p, 'demo@ontagio.local', pw);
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
  let dl = p.waitForEvent('download'); await p.click('[data-w=tk] [data-ex]');
  check('CSV', readFileSync(await (await dl).path(), 'utf8').includes('#1'));
  for (const s of ['agentes', 'vpn', 'incidentes', 'tickets', 'guia', 'ajustes', 'planes']) { await p.click(`[data-sec=${s}]`); await p.waitForTimeout(80); await p.screenshot({path: join(shots, s + '.png')}); }
  await p.click('[data-sec=incidentes]'); await p.click('.card [data-case="1"]');
  await p.fill('#f_measures', 'Clave cambiada <b>x</b>'); await p.click('#caseForm button.btn:not([type=button])');
  await until('the draft is saved', async () => (await p.textContent('#toast')).includes('Guardado') && await p.inputValue('#f_measures') === 'Clave cambiada <b>x</b>');
  await p.click('[data-cact=approve]'); await until('a person approves', async () => p.isVisible('[data-cact=notified]'));
  await p.screenshot({path: join(shots, 'case.png')});
  dl = p.waitForEvent('download'); await p.click('[data-cact=pdf]');
  const file = readFileSync(await (await dl).path()); writeFileSync(join(shots, 'case.pdf'), file);
  check('PDF', file.subarray(0, 5).toString() === '%PDF-');
  await p.click('[data-act=close]'); await p.click('#lang [data-l=en]');
  check('English', (await p.textContent('#nav')).includes('Settings') && (await p.textContent('#content')).includes('Open cases'));
  await p.context().close();
  p = await open(18091, {width: 390, height: 800}); await login(p, 'demo@ontagio.local', pw); await p.waitForTimeout(900);
  await p.screenshot({path: join(shots, 'phone.png')});
  check('no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await p.context().close(); d.kill();
}
async function real() {
  const env = {ONTAGIO_DATA: join(tmp, 'data')}, mail = 'check@ontagio.local', pass = 'only for this check';
  const made = spawnSync(py, ['-c', `import sys; sys.argv=['x','serve','--port','1']\nfrom pathlib import Path\nfrom ontagio import db,auth\nimport os,time\nf=Path(os.environ['ONTAGIO_DATA']); f.mkdir()\nc=db.connect(f/'ontagio.db')\nc.execute("INSERT INTO orgs(slug,name,created) VALUES('c','Check',0)")\nc.execute("INSERT INTO users(org_id,email,name,pw,created) VALUES(1,?,'c',?,0)",('${mail}',auth.hash_password('${pass}')))`], {cwd: join(root, 'server'), env: {...process.env, ...env}});
  if (made.status) throw Error(String(made.stderr));
  start(['-m', 'ontagio', 'serve', '--port', '18092'], env);
  await until('the real server starts', async () => (await fetch('http://localhost:18092/healthz')).ok);
  const p = await open(18092, wide); await login(p, mail, pass);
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
const guard = f => f().catch(e => check(f.name, false, e.stack));
await Promise.all([guard(demo), guard(real)]);
await browser.close(); kids.forEach(k => k.kill()); rmSync(tmp, {recursive: true});
check('no page errors and no outside requests', !problems.length, problems.slice(0, 6).join(' | '));
process.exit(failed ? 1 : 0);
