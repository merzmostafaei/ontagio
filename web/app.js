import {createScene, services} from './scene.js';
import {createLanding} from './os/landing.js';
import {RULE, KIND, SEV, VERDICT, AGENT, CASE, FIELD, WATCH, loadWatch} from './words.js';
import people from './parts/people.js';
import alerts from './parts/alerts.js';
import soc from './parts/soc.js';
import agents from './parts/agents.js';
import mcp from './parts/mcp.js';
import response from './parts/response.js';
import plans from './parts/plans.js';
import wazuh from './parts/wazuh.js';
import backups from './parts/backups.js';
import serviceGuide from './parts/services.js';
import {createDesk} from './os/desk.js';
import {createTeam} from './os/team.js';
import {createBodies} from './os/wbody.js';

const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
// Names of hosts, services and people come from outside: everything goes through esc() before it becomes HTML.
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
let lang = localStorage.getItem('ontagio-lang') === 'en' ? 'en' : 'es';
const textsIn = code => (es, en) => code === 'en' ? en : es;
const L = (es, en) => textsIn(lang)(es, en);
let chosenHere = false;          // the language was chosen on the sign-in page
// A visitor who opens the bare address signed out sees the first page once; who had already entered in this tab does not.
// The helper of Claude Code opens the console with its code; the question comes after the sign-in. The code does not stay in the address.
let pairing = /^#claude=([A-Z0-9]{8})$/.exec(location.hash)?.[1];
if (pairing) history.replaceState(null, '', location.pathname);
let arriving = !pairing && !location.hash && !sessionStorage.getItem('ontagio-entered');
const landing = createLanding({L, lang: () => lang, onEnter: () => { sessionStorage.setItem('ontagio-entered', '1'); $('#login').hidden = false; $('#email')?.focus(); }});
let S = null, sec = 'panel', scene, grid, timer, offset = 0, hidden = [], layoutReady = false;
const now = () => Date.now() / 1000 + offset;
// The classic dashboard stays until the new interface is accepted; the choice is kept in this browser.
const classic = localStorage.getItem('ontagio-ui') === 'classic';
let desk = null;
// The desktop's own data as the server answered last: a poll that left before a change must not bring the old one back.
let deskSeq = 0;
function setClassic(on) { localStorage.setItem('ontagio-ui', on ? 'classic' : 'os'); location.hash = ''; location.reload(); }

async function api(path, body) {
  let r;
  try { r = await fetch('/api/' + path, body ? {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Ontagio': '1'}, body: JSON.stringify(body)} : {}); }
  catch { throw Error('offline'); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && !path.startsWith('login')) { showLogin(); throw Error('signed_out'); }
  if (!r.ok) throw Error(d.error || 'failed');
  return d;
}
const ERR = {
  offline: ['Sin conexión con Ontagio', 'No connection to Ontagio'], bad_login: ['Email o contraseña incorrectos', 'Wrong e-mail or password'],
  too_many: ['Demasiados intentos. Espera 10 minutos.', 'Too many attempts. Wait 10 minutes.'], signed_out: ['La sesión ha terminado', 'Your session has ended'],
  signin_expired: ['Este inicio de sesión ha caducado o se ha cancelado. Empieza otra vez.', 'This sign-in expired or was cancelled. Start again.'],
  signin_denied: ['Han respondido «No, no soy yo». Inicio de sesión bloqueado.', 'The answer was “No, it\'s not me”. Sign-in blocked.'],
  wrong_code: ['El código no es correcto', 'The code is not right'], wait_a_little: ['Espera 30 segundos antes de pedir otro', 'Wait 30 seconds before asking for another'],
  too_many_mails: ['Demasiados mensajes. Prueba más tarde.', 'Too many messages. Try later.'], bad_password: ['La contraseña no es correcta', 'The password is not right'],
  password_short: ['La contraseña necesita 12 caracteres o más', 'The password needs 12 characters or more'], bad_email: ['Ese email no es válido', 'That e-mail is not valid'],
  totp_required: ['Tu cuenta necesita la app de autenticación', 'Your account needs the authenticator app'],
  open_incident: ['Este ticket tiene un caso de brecha abierto. Ciérralo primero.', 'This ticket has an open breach case. Finish it first.'],
  bad_aware_at: ['Indica una hora válida, no futura', 'Enter a valid time, not in the future'], reason_needed: ['Escribe el motivo (mínimo 10 letras)', 'Write the reason (10 letters or more)'],
  busy: ['Ahora hay mucho trabajo y no se ha hecho nada. Prueba en unos segundos. Si escribiste un código, puede que ya no valga: usa el siguiente.', 'It is busy right now and nothing was done. Try again in a few seconds. If you typed a code, it may be used up: take the next one.'],
  not_allowed: ['Tu cuenta no tiene permiso para esto', 'Your account may not do this'],
  why_needed: ['Escribe por qué', 'Write why'], not_a_worker: ['Esa persona no puede trabajar en alertas', 'That person cannot work on alerts'], already_l3: ['Ya está en L3', 'It is already at L3'], not_passed: ['Esta alerta no se puede devolver', 'This alert cannot be sent back'], bad_limit: ['Ese límite no vale', 'That limit is not valid'],
  not_suggested: ['Algo ha cambiado en una de estas alertas. No se ha cerrado ninguna: míralas otra vez.', 'Something changed in one of these alerts. None was closed: look at them again.'],
  name_needed: ['Falta el nombre', 'The name is missing'], name_long: ['El nombre es demasiado largo (24 como máximo)', 'The name is too long (24 at most)'],
  last_panel: ['El último panel no se puede borrar', 'The last panel cannot be deleted'], last_open_panel: ['Siempre hay un panel abierto', 'One panel is always open'],
  too_many_panels: ['Puedes tener 20 paneles como máximo.', 'You can have at most 20 panels.'], bad_layout: ['Eso no se puede guardar', 'That cannot be saved'], not_dismissed: ['Este caso ya está abierto', 'This case is already open'], already_breach: ['Este ticket ya tuvo un caso de brecha', 'This ticket already had a breach case'],
};
const fail = e => { if (e.message !== 'signed_out') toast(ERR[e.message] ? L(...ERR[e.message]) : L('No se ha podido hacer', 'It could not be done') + `: ${e.message}`); };
const after = (p, msg) => p.then(async () => { if (msg) toast(msg); await refresh(true); }).catch(fail);
let toastTimer;
function toast(m) { const t = $('#toast'); t.textContent = m; t.style.opacity = 1; t.style.transform = 'translateX(-50%)'; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.style.opacity = 0; }, 3200); }

// --- words
const STEP = {open: ['abierto', 'opened'], save: ['borrador guardado', 'draft saved'], approve: ['aprobado', 'approved'], notified: ['notificado', 'notified'], dismiss: ['no se notifica', 'not notifiable'], reopen: ['reabierto', 'reopened'], imported: ['importado', 'imported']};
const w = (table, k) => Object.hasOwn(table, k) ? esc(L(table[k][0], table[k][1])) : esc(k);
const pill = (table, k) => `<span class="pill2 ${table[k]?.[2] || ''}">● ${w(table, k)}</span>`;
const loc = (code = lang) => code === 'en' ? 'en-GB' : 'es-ES';
const date = (t, code) => t ? new Date(t * 1000).toLocaleString(loc(code), {dateStyle: 'short', timeStyle: 'short'}) : '—';
function ago(t) {
  if (!t) return L('nunca', 'never');
  const s = Math.max(0, now() - t), [n, u] = s < 60 ? [s, 's'] : s < 3600 ? [s / 60, 'min'] : s < 172800 ? [s / 3600, 'h'] : [s / 86400, L('días', 'days')];
  return s < 5 ? L('ahora', 'now') : L(`hace ${Math.floor(n)} ${u}`, `${Math.floor(n)} ${u} ago`);
}
function clock(deadline) {
  const r = deadline - now(), a = Math.abs(r), p = n => String(Math.floor(n)).padStart(2, '0');
  return (r < 0 ? '−' : '') + `${p(a / 3600)}:${p(a / 60 % 60)}:${p(a % 60)}`;
}
const clockEl = c => `<span class="mono" data-deadline="${c.deadline}">${clock(c.deadline)}</span>`;
// Names come from the server as an e-mail, or as one of these words.
const WHO = {rules: ['reglas', 'rules'], local: ['comando local', 'local command'], ai: ['IA', 'AI'], staff: ['Ontagio', 'Ontagio'], unknown: ['desconocido', 'unknown']};
// Somebody whose personal data were erased comes as "deleted-" and the number that the records keep.
function whoText(n, L = textsIn(lang)) { const gone = /^deleted-(\d+)$/.exec(n || ''); return !n ? '—' : gone ? L(`Usuario eliminado (${gone[1]})`, `Deleted user (${gone[1]})`) : WHO[n] ? L(...WHO[n]) : n; }
const who = n => esc(whoText(n));
const F = (id, label, type = 'text', more = '') => `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="${type}" required ${more}></div>`;
const PW = () => F('acPw', L('Tu contraseña actual', 'Your current password'), 'password', 'autocomplete="current-password"');
const CODE = () => F('acCode', L('Código de la app o de recuperación', 'Code from the app or a recovery code'), 'text', 'autocomplete="one-time-code" maxlength="20"');
const openCases = () => S.incidents.filter(i => ['open', 'approved'].includes(i.status)).sort((a, b) => a.deadline - b.deadline);
const openTickets = () => S.tickets.filter(t => t.stage !== 'closed');
const active = () => S.agents.filter(a => a.status === 'active');
const frow = (k, v) => `<div class="frow"><span>${k}</span><b>${v}</b></div>`;
const stat = (l, n, d = '', cls = '') => `<div class="card stat" style="padding:11px"><div class="l">${l}</div><div class="n mono ${cls}">${n}</div><div class="d muted">${d}</div></div>`;
const empty = t => `<div class="empty">${t}</div>`;
const noAgents = () => PARTS[0].addFirst();
const subject = t => t.data.src_ip || (t.data.port ? `:${t.data.port}${t.data.process ? ' ' + t.data.process : ''}` : t.data.service) || '';

// --- navigation
const SECS = {
  panel: ['◎', 'Dashboard', 'Dashboard', 'Tu red, vigilada en tiempo real', 'Your network, watched in real time'],
  agentes: ['⤓', 'Servicios', 'Services', 'Conecta y vigila tus servicios', 'Connect and watch your services'],
  vpn: ['⇄', 'Conexión VPN', 'VPN connection', 'Cómo viajan los datos del agente', 'How the agent\'s data travels'],
  incidentes: ['⚠', 'Incidentes · AEPD', 'Incidents · AEPD', 'Casos de brecha y plazo de 72 h', 'Breach cases and the 72 h deadline'],
  tickets: ['▤', 'Tickets', 'Tickets', 'Las alertas, por nivel', 'The alerts, by level'],
  guia: ['✦', 'Guía & IA', 'Guide & AI', 'Cómo empezar', 'How to start'],
  ajustes: ['⚙', 'Ajustes', 'Settings', 'Tu cuenta y registro de actividad', 'Your account and activity log'],
  dispositivos: ['▣', 'Mis dispositivos', 'My devices', 'Navegadores recordados', 'Remembered browsers'],
};
// What an account does not see. The server decides what it may change; this only keeps the page honest.
function allowed(k) {
  if (!PAGES[k] && k !== 'panel') return false;
  if (k === 'respuesta') return S.demo;                                   // a simulation: shown only with invented data
  if (S.user.role === 'analyst') return !['ajustes', 'planes', 'ia', 'personas'].includes(k);
  return true;
}
const listed = k => allowed(k) && !(classic ? k === 'alertas' || k === 'cuenta' && allowed('ajustes') : false);
function shell() {
  document.documentElement.lang = lang;
  $('#nav').innerHTML = `<div class="grp">${L('Cliente', 'Client')}</div>` + Object.entries(SECS).filter(([k]) => listed(k)).map(([k, v]) =>
    `<button data-sec="${k}" class="${k === sec ? 'on' : ''}" ${k === sec ? 'aria-current="page"' : ''}><span class="ic">${v[0]}</span>${L(v[1], v[2])}</button>`).join('');
  $('#secTitle').textContent = L(SECS[sec][1], SECS[sec][2]); $('#secSub').textContent = L(SECS[sec][3], SECS[sec][4]);
  $$('#lang button').forEach(b => b.classList.toggle('on', b.dataset.l === lang));
  $('#logout').title = L('Cerrar sesión', 'Sign out'); $('#logout').setAttribute('aria-label', $('#logout').title);
}
function opened(k) { if (k === 'dispositivos') { devices = null; loadDevices(); } PARTS.forEach(p => p.onOpen?.(k)); }
function go(k) {
  if (!SECS[k] || !allowed(k)) return;
  if (!classic) return desk.open(k);
  sec = k; $('#side').classList.remove('open'); opened(k); shell(); render(true); $('#content').scrollTop = 0;
}

// --- dashboard
const bar = (label, p) => `<div style="font-size:11px;margin-bottom:7px">${esc(label)} <span class="mono">${p}%</span><div style="height:4px;background:#182028;border-radius:3px;margin-top:3px"><div style="height:100%;width:${p}%;background:${p >= 90 ? 'var(--alert)' : 'linear-gradient(90deg,var(--teal),var(--cyan))'};border-radius:3px"></div></div></div>`;
// The numbers come from the server, which computes the score with them (rules.py).
function scoreNote() {
  const p = S.score_rules, text = L(
    `Empieza en 100 y resta por cada alerta abierta: baja ${p.low}, media ${p.medium}, alta ${p.high}, crítica ${p.critical}. Resta ${p.silent} por cada servidor sin señal (su alerta no cuenta dos veces). Las alertas que parecen ya terminadas no restan. Nunca baja de 0. No la calcula ninguna IA.`,
    `It starts at 100 and takes away for each open alert: low ${p.low}, medium ${p.medium}, high ${p.high}, critical ${p.critical}. It takes away ${p.silent} for each silent server (its alert is not counted twice). Alerts that look already finished take nothing away. It never goes below 0. No AI computes it.`);
  return `<details class="how"><summary title="${text}" aria-label="${L('¿Cómo se calcula la puntuación por reglas?', 'How is the score by rules calculated?')}">ⓘ</summary><p>${text}</p></details>`;
}
const WIDGETS = {
  map: {title: ['Red / mapa', 'Network / map'], at: [0, 0, 8, 6]},
  stats: {title: ['Métricas', 'Metrics'], at: [8, 0, 4, 3], html: () => {
    const c = openCases().length, n = S.agents.reduce((a, x) => a + services(x).length + 1, 0);
    return `<div class="grid g2 tight">${stat(L('Puntuación por reglas', 'Score by rules'), S.score === null ? '—' : S.score, `${S.score === null ? L('sin servicios', 'no services') : L('de 100', 'of 100')} ${scoreNote()}`, S.score === null ? '' : S.score < 60 ? 'warn' : 'ok')}
      ${stat(L('Eventos sospechosos', 'Suspicious events'), S.suspicious.toLocaleString(loc()), L('últimas 24 h', 'last 24 h'))}
      ${stat(L('Nodos', 'Nodes'), n, `${new Set(S.agents.map(a => a.platform)).size} ${L('plataformas', 'platforms')}`)}
      ${stat(L('Incidentes', 'Incidents'), c, c ? L('brecha — AEPD', 'breach — AEPD') : L('sin brechas abiertas', 'no open breaches'), c ? 'warn' : '')}</div>`; }},
  threat: {title: ['Amenazas / AEPD', 'Threats / AEPD'], at: [8, 3, 4, 3], html: () => {
    const c = openCases()[0];
    if (c) return `<div class="l warn" style="font-size:10.5px;text-transform:uppercase;letter-spacing:.07em">${L('Brecha', 'Breach')} · AEPD · #${c.number}</div><div class="cd">${clockEl(c)}</div>
      <div class="faint" style="text-align:center;font-size:10px;text-transform:uppercase;letter-spacing:.1em">${L('para notificar', 'left to notify')}</div>
      ${frow(L('Origen', 'Source'), esc(c.data.src_ip || c.data.service || '—'))}<div class="frow"><span>${L('Datos que faltan', 'Missing data')}</span><span class="pend">${c.missing.length}</span></div>
      <button class="btn sm" data-case="${c.number}" style="width:100%;justify-content:center;margin-top:8px">${L('Revisar', 'Review')}</button>`;
    return `<div style="text-align:center;padding-top:14px"><div class="mono" style="font-size:28px;font-weight:600">${S.sources}</div><div class="muted" style="font-size:11px">${L('direcciones sospechosas en 24 h', 'suspicious addresses in 24 h')}</div></div>`; }},
  analytics: {title: ['Actividad 24 h', 'Activity, 24 h'], at: [0, 6, 5, 3], html: () => {
    const max = Math.max(1, ...S.hours.map(h => h.n)), total = S.hours.reduce((a, h) => a + h.n, 0);
    return total ? `<div class="hbars" role="img" aria-label="${total} ${L('eventos en 24 horas', 'events in 24 hours')}">${S.hours.map((h, i) => `<div title="${23 - i ? L(`hace ${23 - i} h`, `${23 - i} h ago`) : L('última hora', 'last hour')}: ${h.n} (${h.s} ${L('sospechosos', 'suspicious')})"><i class="s" style="height:${h.s / max * 100}%"></i><i style="height:${(h.n - h.s) / max * 100}%"></i></div>`).join('')}</div>
      <div class="muted" style="font-size:11px;margin-top:5px"><span class="warn">■</span> ${L('sospechosos', 'suspicious')} &nbsp;<span class="ok">■</span> ${L('normales', 'normal')} &nbsp;· ${L('máx.', 'max')} ${max}/h</div>` : empty(L('Sin eventos en 24 horas.', 'No events in 24 hours.')); }},
  ai: {title: ['Detección (reglas)', 'Detection (rules)'], at: [5, 6, 4, 3], html: () => {
    const o = openTickets(), n = (...s) => o.filter(t => s.includes(t.severity)).length, by = {};
    o.forEach(t => { by[t.rule] = (by[t.rule] || 0) + t.count; });
    return `<div class="grid g2" style="gap:8px;margin-bottom:10px;grid-template-columns:1fr 1fr">${stat(L('Riesgo alto', 'High risk'), n('high', 'critical'), '', n('high', 'critical') ? 'warn' : '')}${stat(L('Medio', 'Medium'), n('medium'))}</div>
      ${Object.entries(by).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([r, c]) => frow(w(RULE, r), `<span class="mono">${c}</span>`)).join('') || empty(L('Ninguna regla se ha activado.', 'No rule has fired.'))}`; }},
  tk: {title: ['Tickets', 'Tickets'], at: [9, 6, 3, 3], html: () => [...S.tickets].sort(urgent).slice(0, 8).map(t =>
    `<div class="frow"><span>#${t.number} ${w(RULE, t.rule)}</span>${t.stage === 'closed' ? `<span class="faint">${L('cerrado', 'closed')}</span>` : `<span class="pill2 ${t.stage === 'L3' ? 'badge-warn' : 'badge-ok'}">${t.stage}</span>`}</div>`).join('') || empty(L('Sin tickets.', 'No tickets.'))},
  tree: {title: ['Árbol de activos', 'Asset tree'], at: [0, 9, 5, 4], html: tree},
  find: {title: ['Informe · hallazgos', 'Report · findings'], at: [5, 9, 7, 4], html: () => {
    const t = openTickets().sort(urgent)[0];
    if (!t) return empty(L('No hay ningún ticket abierto. Aquí verás los datos del más grave.', 'No open ticket. The facts of the most serious one appear here.'));
    return findings(t) + `<button class="btn ghost sm" data-ticket="${t.number}" style="margin-top:8px">${L('Abrir ticket', 'Open ticket')}</button>`; }},
  logs: {title: ['Flujo de eventos', 'Event stream'], at: [0, 13, 12, 3], extra: true, html: () => S.events.slice(0, 30).map(e =>
    `<div class="frow"><span class="mono ${e.suspicious ? 'warn' : ''}">${w(KIND, e.kind)} · ${esc(e.agent)}${e.src_ip ? ' · ' + esc(e.src_ip) : ''}</span><span class="faint">${ago(e.ts)}</span></div>`).join('') || empty(L('Sin eventos.', 'No events.'))},
};
// A word that a log sent. Ours have a name in watch.json; any other is shown as it came, as text, with a warning. A model never sees those.
const known = (list, word) => !word || Object.hasOwn(WATCH[list], word);
const fromLog = (list, word) => known(list, word) ? esc(L(...(WATCH[list][word].name || WATCH[list][word]))) : `<span class="mono">«${esc(word)}»</span>`;
const UNVERIFIED = () => L('Texto entre « »: viene del registro y no está comprobado. Lo puede escribir quien ataca.', 'Text in « »: it comes from the log and is not verified. Whoever attacks can write it.');
function findings(t) {
  return frow(L('Hallazgo', 'Finding'), `#${t.number} ${w(RULE, t.rule)}`) + frow(L('Servidor', 'Server'), esc(t.agent)) +
    (t.data.src_ip ? frow(L('Dirección de origen', 'Source address'), `<span class="mono warn">${esc(t.data.src_ip)}</span>`) : '') + (t.data.known_bad ? `<p class="cap warn" data-known-bad style="margin:6px 0">${L('Esta dirección está en una lista pública de direcciones usadas en ataques.', 'This address is on a public list of addresses used in attacks.')}</p>` : '') +
    (t.data.service ? frow(L('Servicio', 'Service'), esc(t.data.service)) : '') + (t.data.port ? frow(L('Puerto', 'Port'), `<span class="mono">${t.data.port}</span>`) : '') +
    (t.data.process ? frow(L('Proceso', 'Process'), `<span class="mono">${esc(t.data.process)}</span>`) : '') + (t.data.percent ? frow(L('Uso', 'Use'), t.data.percent + '%') : '') +
    (t.data.type ? frow(L('Tipo de aviso', 'Type of report'), fromLog('events', t.data.type)) : '') + (t.data.reason ? frow(L('Motivo', 'Reason'), fromLog('reasons', t.data.reason)) : '') +
    (known('events', t.data.type) && known('reasons', t.data.reason) ? '' : `<p class="cap warn" data-unverified style="margin:6px 0">${UNVERIFIED()}</p>`) +
    (t.data.amount ? frow(L('Cantidad en 10 minutos', 'Number within 10 minutes'), t.data.amount.toLocaleString()) : '') +
    (t.data.failures ? frow(L('Fallos antes de entrar', 'Failures before sign-in'), t.data.failures) : '') +
    frow(L('Eventos', 'Events'), `<span class="mono">${t.count}</span>`) + frow(L('Primero / último', 'First / last'), `${date(t.first_ts)} / ${date(t.last_ts)}`) +
    frow(L('Gravedad', 'Severity'), w(SEV, t.severity)) + (t.verdict ? frow(L('Decisión', 'Decision'), w(VERDICT, t.verdict)) : '');
}
// What happened, why it matters for this service, and what to do next: in plain words from watch.json.
function explain(t) {
  const x = WATCH.rules.find(r => r.id === t.rule); if (!x) return '';
  const has = S.services.each[t.agent_id]?.has || [], items = WATCH.groups.flatMap(g => g.items).filter(i => has.includes(i.id) && [...(x.for || []), ...(x.higher || [])].includes(i.id));
  const part = (title, text) => `<p style="margin:0 0 8px"><b>${title}</b><br>${text}</p>`;
  return `<div class="note" id="explain" style="margin-bottom:12px">${part(L('Qué ha pasado', 'What happened'), esc(L(...x.what)))}${part(L('Por qué importa', 'Why it matters'), esc(L(...x.why)) + (items.length ? ' ' + L('Este servicio tiene', 'This service has') + ': ' + items.map(i => esc(L(...i.name))).join(', ') + '.' : ''))}${part(L('Qué hacer ahora', 'What to do now'), esc(L(...x.next)))}</div>
    ${t.data.review && t.stage !== 'closed' ? `<div class="note amber" id="review" style="margin-bottom:12px"><b>${L('Puede ser una fuga de datos.', 'This may be a data leak.')}</b> ${L('Has dicho que este servicio guarda datos personales, de salud o financieros. Que lo revise hoy una persona. Ontagio no decide si es una brecha, y el plazo de 72 horas no empieza hasta que tú lo confirmes abajo.', 'You said that this service keeps personal, health or financial data. Let a person look at it today. Ontagio does not decide whether it is a breach, and the 72 hours do not begin until you confirm it below.')}</div>` : ''}`;
}
const urgent = (a, b) => (a.stage === 'closed') - (b.stage === 'closed') || 'critical high medium low'.indexOf(a.severity) - 'critical high medium low'.indexOf(b.severity) || b.last_ts - a.last_ts;
const openNodes = new Set();
function tree() {
  if (!S.agents.length) return noAgents();
  const node = (id, label, dot, kids, first) => {
    const open = first ? !openNodes.has(id) : openNodes.has(id);
    return `<li class="${kids && !open ? 'col' : ''}"><div class="tnode">${kids ? `<button data-node="${esc(id)}" aria-expanded="${open}" aria-label="${esc(label)}">${open ? '▾' : '▸'}</button>` : '<span class="tw">·</span>'}${dot ? `<span class="dot2 d-${dot}"></span>` : ''}<span>${esc(label)}</span></div>${kids ? `<ul>${kids}</ul>` : ''}</li>`;
  };
  return `<div class="tree"><ul>${S.agents.map(a => {
    const s = a.snapshot, leaf = (l, d) => node('', l, d), id = 'a' + a.id;
    return node(id, `${a.name} · ${a.platform}`, a.status === 'active' ? 'ok' : 'warn',
      node(id + 's', L('Servicios', 'Services'), '', services(a).map(x => leaf(x.name, x.up === null ? '' : x.up ? 'ok' : 'warn')).join('') || leaf('—')) +
      node(id + 'n', L('Red', 'Network'), '', (s.ports || []).map(p => leaf(`:${p.port} ${p.proto} ${p.process} ${p.public ? L('· público', '· public') : L('· local', '· local')}`)).join('') || leaf('—')) +
      node(id + 'd', L('Discos', 'Drives'), '', (s.disks || []).map(d => leaf(`${d.mount} ${d.percent}%`, d.percent >= 90 ? 'warn' : 'ok')).join('') || leaf('—')) +
      leaf(`CPU ${s.cpu ?? '—'}% · RAM ${s.ram ?? '—'}%`), true);
  }).join('')}</ul></div>`;
}
const PRESETS = {
  triage: {map: [0, 0, 8, 6], tk: [8, 0, 4, 3], ai: [8, 3, 4, 3], stats: [0, 6, 6, 3], analytics: [6, 6, 6, 3], tree: [0, 9, 12, 4]},
  incidente: {map: [0, 0, 7, 6], threat: [7, 0, 5, 3], find: [7, 3, 5, 5], tk: [0, 6, 7, 3], logs: [0, 9, 12, 4]},
  ejecutiva: {stats: [0, 0, 7, 3], threat: [7, 0, 5, 3], map: [0, 3, 8, 5], ai: [8, 3, 4, 5], analytics: [0, 8, 12, 3]},
};
function buildGrid() {
  grid = GridStack.init({column: 12, cellHeight: 70, margin: 7, float: false, handle: '.grip', resizable: {handles: 'e,s,se'}, columnOpts: {breakpoints: [{w: 620, c: 1}, {w: 992, c: 6}]}}, $('.grid-stack'));
  applyLayout(S.layout?.items || Object.fromEntries(Object.entries(WIDGETS).filter(([, x]) => !x.extra).map(([k, x]) => [k, x.at])));
  grid.float(!!S.layout?.free);
  grid.on('dragstop resizestop', save);
  layoutReady = true;
}
function addWidget(k, [x, y, ww, h]) {
  const el = document.createElement('div');
  el.className = 'grid-stack-item'; el.dataset.w = k;
  for (const [a, v] of Object.entries({id: k, x, y, w: ww, h})) if (v !== undefined) el.setAttribute('gs-' + a, v);
  el.innerHTML = `<div class="grid-stack-item-content"><div class="widget ${k === 'map' ? 'map' : ''}"><div class="whead"><span class="grip" aria-hidden="true">⠿</span><span class="wt"></span>${k === 'map' ? '<div class="seg" id="viewSeg"></div>' : ''}
    <span class="tools">${k === 'map' ? '' : '<button data-ex>⇩</button>'}<button data-mx>⤢</button><button data-rm>×</button></span></div><div class="wbody ${k === 'map' ? 'flush' : ''}"></div></div></div>`;
  if (k === 'map') {
    $('.wbody', el).innerHTML = `<div id="holder"><canvas id="c"></canvas><div id="labels"></div></div><div class="stageHead"><h2 id="stageTitle"></h2><div class="pill" id="stagePill"><span class="d"></span><span></span></div></div>
      <div id="zoomc"><button class="zb" data-zoom=".82">+</button><button class="zb" data-zoom="1.22">−</button></div><div class="hint"></div>`;
  }
  grid.el.appendChild(el); grid.makeWidget(el);
  if (k === 'map') { scene = createScene($('#holder')); if (!scene) $('.hint', el).textContent = 'WebGL —'; }
}
function applyLayout(items) {
  // The saved layout is only trusted for known widgets and numbers.
  const good = Object.entries(items).filter(([k, v]) => WIDGETS[k] && Array.isArray(v) && v.length === 4 && v.every(Number.isInteger));
  hidden = Object.keys(WIDGETS).filter(k => !good.some(([g]) => g === k));
  $$('.grid-stack-item').forEach(el => { if (el.dataset.w !== 'map' || hidden.includes('map')) removeWidget(el); });
  grid.batchUpdate();
  for (const [k, v] of good) { const el = $(`.grid-stack-item[data-w="${k}"]`); if (el) grid.update(el, {x: v[0], y: v[1], w: v[2], h: v[3]}); else addWidget(k, v); }
  grid.batchUpdate(false);
}
function removeWidget(el) { if (el.dataset.w === 'map') { scene?.run(false); scene = null; } grid.removeWidget(el, true); }
let saveTimer;
function save() {
  if (!layoutReady || grid.getColumn() !== 12) return;          // never keep the narrow-screen version
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const items = Object.fromEntries(grid.getGridItems().map(el => { const n = el.gridstackNode; return [n.id, [n.x, n.y, n.w, n.h]]; }));
    api('layout', {layout: {items, free: !!grid.getFloat()}}).catch(fail);
  }, 500);
}
let mapView = 'world';
function renderPanel(full) {
  if (!grid) buildGrid();
  if (full) $('#dashtools').innerHTML = `${S.agents.length || S.user.role !== 'customer' ? '' : `<button class="btn sm" data-svc="new">＋ ${L('Añade tu primer servicio', 'Add your first service')}</button>`}<button class="btn ghost sm" data-act="add" aria-expanded="false">＋ ${L('Añadir widget', 'Add widget')}</button>
    <div class="seg">${[['triage', 'Triage', 'Triage'], ['incidente', 'Incidente', 'Incident'], ['ejecutiva', 'Ejecutiva', 'Executive']].map(p => `<button data-preset="${p[0]}">${L(p[1], p[2])}</button>`).join('')}</div>
    <button class="btn ghost sm" data-act="pdf">⇩ ${L('Exportar panel', 'Export board')}</button><button class="btn ghost sm" data-act="mode">${L('Modo', 'Mode')}: ${grid.getFloat() ? L('Libre', 'Free') : L('Mosaico', 'Tiles')}</button>
    <span class="faint" style="font-size:11px;margin-left:auto">${L('se guarda solo', 'saves itself')}</span><div class="addmenu" id="addmenu">${hidden.map(k => `<button data-add="${k}">＋ ${L(...WIDGETS[k].title)}</button>`).join('') || `<div class="empty" style="padding:8px">${L('Ya están todos.', 'All are on the board.')}</div>`}</div>`;
  for (const el of $$('.grid-stack-item')) {
    const k = el.dataset.w, x = WIDGETS[k];
    $('.wt', el).textContent = L(...x.title);
    for (const [s, t] of [['ex', L('Exportar CSV', 'Export CSV')], ['mx', L('Ampliar o reducir', 'Enlarge or shrink')], ['rm', L('Quitar', 'Remove')]]) { const b = $(`[data-${s}]`, el); if (b) { b.title = t; b.setAttribute('aria-label', t); } }
    if (k !== 'map') { put($('.wbody', el), x.html()); continue; }
    const hot = new Set(S.tickets.filter(t => t.stage !== 'closed' && ['high', 'critical'].includes(t.severity) || t.verdict === 'breach' && t.stage !== 'closed').map(t => `${t.agent_id}:${t.data.service === 'host' ? t.data.process || 'host' : t.data.service}`));
    put($('#viewSeg'), [['world', L('Mundo', 'World')], ['graph', L('Red interna', 'Internal network')]].map(v => `<button data-view="${v[0]}" class="${v[0] === mapView ? 'on' : ''}">${v[1]}</button>`).join(''));
    const bad = hot.size, none = !active().length;
    $('#stageTitle').textContent = mapView === 'world' ? L('A dónde van tus datos', 'Where your data goes') : L('Red interna', 'Internal network');
    const p = $('#stagePill'); p.lastElementChild.textContent = none ? L('sin servicios activos', 'no active services') : bad ? bad === 1 ? L('1 servicio en alerta', '1 service in alert') : L(`${bad} servicios en alerta`, `${bad} services in alert`) : L('sin alertas graves', 'no serious alerts');
    p.style.color = p.style.borderColor = none ? 'var(--muted)' : bad ? 'var(--alert)' : ''; p.firstElementChild.style.background = none ? 'var(--muted)' : bad ? 'var(--alert)' : '';
    if (scene) { $('.hint', el).textContent = mapView === 'world' ? L('destinos declarados en el agente · arrastra para girar', 'destinations declared in the agent · drag to turn') : L('un punto en movimiento = eventos en 24 h', 'a moving dot = events in 24 h'); scene.setData(S.agents.filter(a => a.status !== 'waiting'), hot); scene.setView(mapView); }
    $$('.zb', el).forEach((b, i) => b.setAttribute('aria-label', i ? L('Alejar', 'Zoom out') : L('Acercar', 'Zoom in')));
  }
  scene?.run(true);
}
// Replace only what changed, so a refresh does not move the scroll or drop the focus.
function put(el, html) { if (el._html !== html) { const y = el.scrollTop; el.innerHTML = html; el._html = html; el.scrollTop = y; } }

// --- the other sections
const acct = (a, l) => `<button type="button" class="btn ghost sm" data-acct="${a}">${l}</button>`;
let devices = null;
async function loadDevices() { try { devices = await api('devices'); render(true); } catch (e) { fail(e); } }
const securityCard = () => `<div class="card"><h3>${L('Seguridad y datos', 'Security and data')}</h3>${frow(L('Sesión', 'Session'), L('12 horas', '12 hours'))}${frow(L('Segundo paso', 'Second step'), `<span id="factor">${S.user.totp ? L('app de autenticación', 'authenticator app') : L('aprobación por email', 'approval by e-mail')}</span>`)}${frow(L('Eventos guardados', 'Events kept'), L('30 días', '30 days'))}${frow(L('Tickets, casos y registro', 'Tickets, cases and log'), L('sin borrado automático', 'no automatic deletion'))}
      <div class="row" style="margin-top:12px">${acct('password', L('Cambiar contraseña', 'Change password'))}${acct('email', L('Cambiar email', 'Change e-mail'))}${S.user.totp ? acct('recovery', L('Códigos de recuperación nuevos', 'New recovery codes')) + (S.user.role === 'customer' ? acct('totp-off', L('Quitar la app', 'Remove the app')) : '') : acct('totp-start', L('Usar app de autenticación', 'Use an authenticator app'))}</div></div>`;
const interfaceButton = () => `<button type="button" class="btn ghost sm" data-ui="${classic ? 'os' : 'classic'}" style="margin-top:14px">${classic ? L('Probar la interfaz nueva', 'Try the new interface') : L('Interfaz clásica', 'Classic interface')}</button>`;
const PAGES = {
  cuenta: () => securityCard() + interfaceButton(),
  alertas: () => {
    const list = openTickets().sort(urgent);
    return list.length ? `<div class="alist">${list.map(t => `<button type="button" class="kc" data-ticket="${t.number}"><div class="ti">#${t.number} ${w(RULE, t.rule)}</div><div class="me" style="flex-wrap:wrap"><span class="sev ${SEV[t.severity][2]}"></span>${w(SEV, t.severity)} · ${t.stage} · ${esc(t.agent)} · ${esc(subject(t))} · ${ago(t.last_ts)}</div></button>`).join('')}</div>` : empty(L('Ninguna alerta abierta.', 'No open alert.'));
  },
  dispositivos: () => `<div class="note" style="margin-bottom:14px">${L('En estos navegadores no pedimos el segundo paso durante 30 días. Quita los que no reconozcas: también se cierra su sesión.', 'These browsers skip the second step for 30 days. Remove any you do not recognise: it is signed out as well.')}</div>
    <div class="card scroll"><h3>${L('Mis dispositivos', 'My devices')}</h3>${!devices ? empty('…') : devices.length ? `<table><thead><tr><th>${L('Navegador', 'Browser')}</th><th>${L('Dispositivo', 'Device')}</th><th>${L('Aprobado', 'Approved')}</th><th>${L('Último uso', 'Last used')}</th><th>${L('Caduca', 'Expires')}</th><th></th></tr></thead><tbody>${devices.map(d =>
      `<tr><td>${esc(d.browser)}${d.here ? ` <span class="pill2 badge-ok">${L('este', 'this one')}</span>` : ''}</td><td>${esc(d.device)}</td><td>${date(d.created)}</td><td>${date(d.last_used)}</td><td>${date(d.expires)}</td><td><button class="btn ghost sm" data-device="${d.id}">${L('Quitar', 'Remove')}</button></td></tr>`).join('')}</tbody></table>` : empty(L('Ningún dispositivo recordado.', 'No remembered device.'))}</div>`,
  incidentes: () => {
    const o = openCases();
    return `<div class="grid g3" style="margin-bottom:14px">${stat(L('Casos abiertos', 'Open cases'), o.length, '', o.length ? 'warn' : '')}${stat(L('Plazo más próximo', 'Next deadline'), o[0] ? clockEl(o[0]) : '—', 'RGPD · art. 33', o[0] ? 'warn' : '')}
      ${stat(L('Notificados (año)', 'Notified (year)'), S.incidents.filter(i => i.notified_at && new Date(i.notified_at * 1000).getFullYear() === new Date().getFullYear()).length)}</div>
      ${o.map(c => `<div class="card" style="border-color:rgba(247,145,58,.35);margin-bottom:14px"><h3 class="warn">${L('Caso', 'Case')} #${c.number} — ${L('Posible brecha de datos personales', 'Possible personal data breach')}</h3>
        <p class="cap">${w(RULE, c.rule)} · ticket #${c.ticket}</p><div class="grid g2"><div>${frow(L('Hora de conocimiento', 'Time of awareness'), date(c.aware_at))}${frow(L('Fin del plazo de 72 h', 'End of the 72 h'), date(c.deadline))}
        ${['data_types', 'subjects'].map(k => c.fields[k] ? frow(w(FIELD, k), esc(c.fields[k])) : `<div class="frow"><span>${w(FIELD, k)}</span><span class="pend">${L('PENDIENTE', 'PENDING')}</span></div>`).join('')}</div>
        <div><div class="note amber">${L('El borrador lo revisa y aprueba una persona. <b>Ontagio no envía nada a la AEPD.</b>', 'A person reviews and approves the draft. <b>Ontagio sends nothing to the AEPD.</b>')}</div>
        <div class="row" style="margin-top:12px"><span class="cd">${clockEl(c)}</span>${pill(CASE, c.status)}<button class="btn sm" data-case="${c.number}">${L('Revisar borrador', 'Review draft')}</button></div></div></div></div>`).join('')}
      <div class="card scroll"><h3>${L('Historial', 'History')}</h3>${S.incidents.length ? `<table><thead><tr><th>${L('Caso', 'Case')}</th><th>${L('Origen', 'Source')}</th><th>${L('Estado', 'State')}</th><th>${L('Conocido', 'Known since')}</th><th></th></tr></thead><tbody>${S.incidents.map(c =>
        `<tr><td class="mono">#${c.number}</td><td>${w(RULE, c.rule)}</td><td>${pill(CASE, c.status)}</td><td>${date(c.aware_at)}</td><td><button class="btn ghost sm" data-case="${c.number}">${L('Abrir', 'Open')}</button></td></tr>`).join('')}</tbody></table>`
        : empty(L('Sin casos. Un caso se abre cuando tú marcas un ticket como brecha de datos personales.', 'No cases. A case opens when you mark a ticket as a personal data breach.'))}</div>`; },
  tickets: () => {
    const col = (stage, title, cls, by, byCls) => { const list = S.tickets.filter(t => t.stage === stage).sort(stage === 'closed' ? () => 0 : urgent).slice(0, 40);
      return `<div class="kcol"><div class="kh">${cls ? `<span class="sev ${cls}"></span>` : ''}${title}${by ? ` <span class="by ${byCls}">${by}</span>` : ''}</div>${list.map(t => `<button class="kc" data-ticket="${t.number}" ${t.verdict === 'breach' && stage !== 'closed' ? 'style="border-color:rgba(247,97,90,.35)"' : ''}><div class="ti">#${t.number} ${w(RULE, t.rule)}</div><div class="me" style="flex-wrap:wrap"><span class="sev ${SEV[t.severity][2]}"></span>${w(SEV, t.severity)} · ${esc(t.agent)} · ${esc(subject(t))} · ${t.count} ${L('ev.', 'ev.')}${t.verdict ? ` <span class="tag3 ${VERDICT[t.verdict]?.[2] || ''}">${w(VERDICT, t.verdict)}</span>` : ''}</div></button>`).join('') || empty('—')}</div>`; };
    const r = l => { const p = S.soc.people.find(x => x.id === S.soc.levels.find(x => x.level === l).person); return p ? esc(p.name) : ''; };
    return `<div class="note" style="margin-bottom:14px">${L('Las reglas de detección crean los tickets y les dan un nivel. Ninguno se cierra solo. Lo grave va directo a <b class="hl">L3, una persona</b>. Solo una persona decide si algo es una brecha.', 'Detection rules create the tickets and give them a level. None closes by itself. Serious ones go straight to <b class="hl">L3, a person</b>. Only a person decides that something is a breach.')} <button type="button" class="btn ghost sm" data-sec="soc" style="margin-left:8px">${L('Quién trabaja en ellos', 'Who works on them')}${Object.keys(S.soc.suggested).length ? ` · ${Object.keys(S.soc.suggested).length} ${L('por confirmar', 'to confirm')}` : ''}</button></div>
      <div class="kan">${col('L1', 'L1 · Triage', 's-b', r('L1'), 'hum')}${col('L2', L('L2 · Investigación', 'L2 · Investigation'), 's-m', r('L2'), 'hum')}${col('L3', L('L3 · Respuesta', 'L3 · Response'), 's-c', r('L3'), 'hum')}${col('closed', L('Cerrado', 'Closed'), '')}</div>`; },
  guia: () => {
    const step = (n, t, s) => `<div class="step"><div class="num">${n}</div><div><div class="t">${t}</div><div class="s">${s}</div></div></div>`;
    return `<div class="card" style="margin-bottom:14px"><h3>${L('Cómo empezar en 4 pasos', 'Start in 4 steps')}</h3>
      ${step(1, L('Añade un servicio', 'Add a service'), L('En <b class="hl">Servicios</b>, di cómo se llama, qué tiene, qué sistema usa y qué registros se pueden leer.', 'In <b class="hl">Services</b>, say its name, what it has, its system and which logs may be read.'))}
      ${step(2, L('Pega un comando en su servidor', 'Paste one command on its server'), L('Antes de cambiar nada enseña lo que va a hacer y pregunta.', 'Before it changes anything it shows what it will do and asks.'))}
      ${step(3, L('Sigue los pasos en Ontagio', 'Follow the steps in Ontagio'), L('Ontagio comprueba cada paso. Si algo falla, dice por qué y cómo arreglarlo.', 'Ontagio checks each step. If something fails, it says why and how to fix it.'))}
      ${step(4, L('Mira que dice «Conectado»', 'See that it says “Connected”'), L('Desde ese momento, si el servicio deja de dar señal, Ontagio te avisa.', 'From then on Ontagio tells you when the service stops sending.'))}
      ${S.user.role !== 'customer' ? '' : `<button class="btn sm" data-svc="new" style="margin-top:10px">＋ ${L('Añadir servicio', 'Add a service')}</button>`}</div>`; },
  ajustes: () => !allowed('ajustes') ? '' : `<div class="grid g2"><form class="card" id="settings"><h3>${L('Cuenta', 'Account')}</h3><div class="field"><label for="fOrg">${L('Empresa', 'Company')}</label><input id="fOrg" value="${esc(S.org.name)}" maxlength="100" required></div>
      <div class="field"><label>Email</label><div class="mono">${esc(S.user.email)}</div></div><div class="field"><label for="fDpo">${L('Contacto DPO (para la AEPD)', 'DPO contact (for the AEPD)')}</label><input id="fDpo" value="${esc(S.org.dpo)}" maxlength="200" placeholder="dpo@…"></div><button class="btn sm">${L('Guardar', 'Save')}</button></form>
    ${securityCard()}</div>
    <div class="card scroll" style="margin-top:14px"><h3>${L('Registro de actividad', 'Activity log')}</h3><table><tbody>${S.audit.map(a => `<tr><td class="faint">${date(a.ts)}</td><td>${who(a.actor)}</td><td class="mono">${esc(a.action)}</td><td class="mono">${esc(a.target)}</td></tr>`).join('')}</tbody></table></div>${interfaceButton()}`,
};

// --- the parts that live in files of their own (web/parts/). What each may export is described in parts/README.md.
const state = () => S;
const kit = {L, $, $$, esc, api, toast, fail, after, dialog: (...a) => dialog(...a), closeDialog: () => dlg.close(), state, lang: () => lang, w, pill, who, date, ago, stat, frow, empty, F, PW, CODE, RULE, SEV, render: () => render(true), refresh: () => refresh(true), go, download, fromLog, unverified: UNVERIFIED};
kit.agents = agents(kit);          // the SOC page shows its agents too
const PARTS = [serviceGuide, soc, () => kit.agents, people, alerts, mcp, response, plans, wazuh, backups].map(make => make(kit));
for (const p of PARTS) { Object.assign(SECS, p.sections); Object.assign(PAGES, p.pages); }
const cards = k => PARTS.map(p => (k === 'guia' && S.user.role === 'analyst' ? '' : p.cards?.[k]?.()) || '').join('');       // the guide carries the MCP keys
const pageHtml = k => `<section class="sec on">${PARTS.map(p => p.top?.(k) || '').join('')}${PAGES[k]()}${cards(k)}</section>`;

Object.assign(SECS, {cuenta: ['⚿', 'Mi cuenta', 'My account', 'Contraseña y segundo paso', 'Password and second step'], alertas: ['!', 'Alertas', 'Alerts', 'Las alertas abiertas', 'The open alerts']});
const logout = () => api('logout', {}).then(showLogin).catch(fail);
// The language is the person's, kept on the server; the browser remembers it for the sign-in page.
function setLang(l) {
  lang = l; localStorage.setItem('ontagio-lang', lang);
  if (!S) return step ? showStep() : showLogin();
  if (S.desk) S.desk.lang = l;
  deskSeq++; api('desk', {action: 'lang', lang: l}).then(d => { deskSeq++; S.desk = d; }).catch(fail);
  if (classic) shell();
  render(true);
}
function followLang() {
  if (!S.desk || S.desk.lang === lang || !['es', 'en'].includes(S.desk.lang)) return;
  lang = S.desk.lang; localStorage.setItem('ontagio-lang', lang); document.documentElement.lang = lang;
  if (classic) shell();
}
// The new interface: Equipo and the contents of the widgets. The rows of the team replace the table of the SOC page there.
const team = createTeam({L, esc, $, state, api, toast: m => toast(m), fail: e => fail(e), agents: kit.agents, socCards: () => kit.socCards(), refresh: () => refresh(true),
  undo: (m, f) => desk.undo(m, f), dragging: v => desk.hold(v)});
const bodies = createBodies({L, esc, state, lang: () => lang, w, RULE, SEV, ago, clockEl, urgent, empty, frow, team, allowed, FACT: FIELD, agents: {of: l => kit.agents.of(l), place: l => kit.agents.place(l), position: (l, n) => kit.agents.position(l, n)},
  classic: k => WIDGETS[k === 'detect' ? 'ai' : k].html()});
const deskPage = k => k === 'soc' ? `<section class="sec on">${PARTS.map(p => p.top?.(k) || '').join('')}${team.page()}</section>` : pageHtml(k);
if (!classic) desk = createDesk({bodies, L, esc, $, $$, state, lang: () => lang, setLang, allowed, page: deskPage, opened, ticket: n => openTicket(n), breach: n => caseDialog(n), rule: r => Object.hasOwn(RULE, r) ? L(RULE[r][0], RULE[r][1]) : r,
  classic: setClassic, logout, api, dialog: (t, h) => dialog(t, h), dlg: $('#dlg'), agents: kit.agents, toast: m => toast(m), fail: e => fail(e), refresh: () => refresh(), who: a => who(a), date: t => date(t), keep: d => { deskSeq++; S.desk = d; }});

// --- dialogs
const dlg = $('#dlg');
function dialog(title, html) { dlg.innerHTML = `<div class="exphead"><b>${title}</b><button class="btn ghost sm" data-act="close" style="margin-left:auto" aria-label="${L('Cerrar', 'Close')}">×</button></div>${html}`; if (!dlg.open) dlg.showModal(); }
// Tickets older than the list of the page, opened from the search.
const older = new Map();
async function openTicket(n) {
  if (!S.tickets.some(t => t.number === n)) { try { older.set(n, await api('tickets/' + n)); } catch (e) { fail(e); return; } }
  ticketDialog(n);
}
function ticketDialog(n) {
  const t = S.tickets.find(x => x.number === n) || older.get(n); if (!t) return;
  const b = (a, l, ghost = 'ghost') => `<button class="btn ${ghost} sm" data-tact="${a}" data-n="${n}">${l}</button>`;
  const local = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  dialog(`Ticket #${n} · ${w(RULE, t.rule)}`, explain(t) + findings(t) + frow(L('Nivel', 'Level'), t.stage === 'closed' ? `${L('cerrado por', 'closed by')} ${who(t.closed_by)} · ${date(t.closed_at)}` : t.stage) +
    (t.incident ? `<button class="btn sm" data-case="${t.incident}" style="margin-top:10px">${L('Ver caso', 'See case')} #${t.incident}</button>` : '') +
    (t.comments.length ? `<div id="comments" style="margin-top:12px"><b>${L('Comentarios de Ontagio', 'Comments from Ontagio')}</b>${t.comments.map(c => `<p class="note" style="margin:6px 0;white-space:pre-wrap"><span class="faint">${date(c.ts)}</span>\n${esc(c.text)}</p>`).join('')}</div>` : '') +
    PARTS.map(p => p.ticket?.(t) || '').join('') +
    (t.stage === 'closed' || !S.soc.works ? '' : `<div class="row" style="margin-top:14px">${b('resolved', L('Cerrar: resuelto', 'Close: resolved'))}${b('false_positive', L('Falsa alarma', 'False alarm'))}${t.verdict ? '' : b('risk', L('Marcar como riesgo', 'Mark as risk'))}</div><p class="cap" style="margin-top:8px">${L('«Falsa alarma» cierra solo esta alerta. La regla sigue activa y avisará si vuelve a pasar.', '“False alarm” closes only this alert. The rule stays on and will tell you if it happens again.')}</p>`) +
    (t.incident || !S.soc.mine ? '' : `<div class="note amber" style="margin-top:14px"><b>${L('¿Hay datos personales afectados?', 'Are personal data affected?')}</b><p style="margin:6px 0">${L('Abre un caso de brecha. El plazo de 72 h cuenta desde el momento en que tu empresa lo supo.', 'Open a breach case. The 72 h count from the moment your company knew about it.')}${t.stage === 'closed' ? ' ' + L('El ticket sigue cerrado; el caso se abre igual.', 'The ticket stays closed; the case is opened all the same.') : ''}</p>
      <div class="field"><label for="aware">${L('¿Cuándo lo supisteis? (hora de este equipo)', 'When did you know? (time on this computer)')}</label><input type="datetime-local" id="aware" value="${local}" max="${local}"></div>${b('breach', L('Abrir caso de brecha', 'Open breach case'), '')}</div>`));
}
let pdfLang = 'es';          // the PDF of a case: in Spanish for the AEPD, whatever the language of the page, unless a person chooses English
function caseDialog(n) {
  const c = S.incidents.find(x => x.number === n); if (!c) return;
  const live = ['open', 'approved'].includes(c.status), long = ['nature', 'consequences', 'measures'];
  dialog(`${L('Caso', 'Case')} #${n} · ${L('borrador art. 33 RGPD', 'GDPR Art. 33 draft')}`, `<div class="row" style="margin-bottom:10px">${pill(CASE, c.status)}${live ? `<span class="cd">${clockEl(c)}</span>` : ''}</div>
    ${frow(L('Hora de conocimiento', 'Time of awareness'), date(c.aware_at))}${c.approved_at ? frow(L('Aprobado', 'Approved'), `${who(c.approved_by)} · ${date(c.approved_at)}`) : ''}${c.notified_at ? frow(L('Notificado', 'Notified'), date(c.notified_at)) : ''}${c.dismiss_reason ? frow(L('Motivo para no notificar', 'Reason not to notify'), esc(c.dismiss_reason)) : ''}
    ${c.missing.length ? `<div class="frow"><span>${L('Pendiente', 'Pending')}</span><span class="pend" style="text-align:right">${c.missing.map(k => w(FIELD, k)).join(', ')}</span></div>` : ''}
    <form id="caseForm" data-n="${n}" style="margin-top:12px">${Object.keys(c.fields).map(k => `<div class="field"><label for="f_${k}">${w(FIELD, k)}</label>${long.includes(k) ? `<textarea id="f_${k}" maxlength="4000" ${live ? '' : 'readonly'}>${esc(c.fields[k])}</textarea>` : `<input id="f_${k}" maxlength="4000" value="${esc(c.fields[k])}" ${live ? '' : 'readonly'}>`}</div>`).join('')}
    <div class="row">${live ? `<button class="btn sm">${L('Guardar borrador', 'Save draft')}</button>` : ''}<button type="button" class="btn ghost sm" data-cact="pdf" data-n="${n}">⤓ PDF</button>
      <select id="pdfLang" class="btn ghost sm" aria-label="${L('Idioma del PDF', 'Language of the PDF')}"><option value="en" ${pdfLang === 'en' ? 'selected' : ''}>${L('PDF en inglés', 'PDF in English')}</option><option value="es" ${pdfLang === 'es' ? 'selected' : ''}>${L('PDF en español', 'PDF in Spanish')}</option></select>
      ${c.status === 'open' ? `<button type="button" class="btn ghost sm" data-cact="approve" data-n="${n}">${L('Aprobar', 'Approve')}</button>` : ''}${c.status === 'approved' ? `<button type="button" class="btn ghost sm" data-cact="notified" data-n="${n}">${L('Ya lo he notificado a la AEPD', 'I have notified the AEPD')}</button>` : ''}</div>
      <p class="cap" style="margin-top:8px">${L('El idioma cambia los títulos del PDF. Los textos de los campos salen tal cual, sin traducir. Los agentes los preparan en español para la AEPD; escribe los tuyos también en español.', 'The language changes the headings of the PDF. The texts in the fields are printed as they are, not translated. Agents prepare them in Spanish for the AEPD; write yours in Spanish too.')}</p></form>
    ${PARTS.map(p => p.incident?.(c) || '').join('')}
    <details id="history"><summary class="muted">${L('Historial del caso (no se puede cambiar)', 'Case history (cannot be changed)')}</summary>${c.history.map(h => `<div class="frow"><span>${date(h.ts)} · ${w(STEP, h.action)}${h.note ? ': ' + esc(h.note) : ''}</span><span>${who(h.by)}</span></div>`).join('')}</details>
    ${live ? `<p class="cap" style="margin-top:12px">${L('Ontagio no envía nada: la notificación la presentas tú en la sede electrónica de la AEPD. Puedes notificar con datos pendientes y completarlos después (art. 33.4).', 'Ontagio sends nothing: you file the notification yourself at the AEPD online office. You may notify with pending data and complete it later (Art. 33(4)).')}</p>
      <details><summary class="muted">${L('No hay que notificar', 'It does not have to be notified')}</summary><div class="field" style="margin-top:8px"><label for="reason">${L('Motivo (queda documentado, art. 33.5)', 'Reason (it is documented, Art. 33(5))')}</label><textarea id="reason"></textarea></div><button class="btn ghost sm" data-cact="dismiss" data-n="${n}">${L('Cerrar sin notificar', 'Close without notifying')}</button></details>` : ''}
    ${c.status === 'dismissed' && S.user.role === 'customer' ? `<details id="reopen" style="margin-top:12px"><summary class="muted">${L('¿Fue un error? Reabrir el caso', 'Was it a mistake? Reopen the case')}</summary><p class="cap">${L(`Las 72 h no se han parado: cuentan desde la misma hora de conocimiento y terminan el ${date(c.deadline)}. El borrador debe aprobarse otra vez.`, `The 72 h never stopped: they count from the same time of awareness and end on ${date(c.deadline)}. The draft must be approved again.`)}</p><div class="field"><label for="reason">${L('Motivo (queda en el historial)', 'Reason (it stays in the history)')}</label><textarea id="reason" maxlength="4000"></textarea></div><button class="btn ghost sm" data-cact="reopen" data-n="${n}">${L('Reabrir', 'Reopen')}</button></details>` : ''}`);
}
// --- account
const recoveryHtml = codes => `<div class="note amber">${L('<b>Guarda estos códigos ahora</b>, fuera de este equipo. No se vuelven a mostrar. Cada uno sirve una vez si pierdes la app.', '<b>Keep these codes now</b>, away from this computer. They are not shown again. Each works once if you lose the app.')}</div><pre class="code" id="recovery" style="margin:12px 0">${codes.join('\n')}</pre>`;
const qrHtml = r => `<p class="cap">${L('Escanea esta imagen con tu app de autenticación, o escribe la clave.', 'Scan this picture with your authenticator app, or type the key.')}</p><div style="text-align:center"><img src="${r.picture}" alt="QR" width="190" height="190" style="border-radius:8px"></div><pre class="code" id="secret" style="margin:10px 0">${esc(r.secret)}</pre>`;
function acctDialog(a) {
  const T = {password: L('Cambiar contraseña', 'Change password'), email: L('Cambiar email', 'Change e-mail'), 'totp-start': L('Usar app de autenticación', 'Use an authenticator app'), 'totp-off': L('Quitar la app', 'Remove the app'), recovery: L('Códigos de recuperación nuevos', 'New recovery codes')};
  const extra = {password: F('acNew', L('Contraseña nueva (12 caracteres o más)', 'New password (12 characters or more)'), 'password', 'autocomplete="new-password" minlength="12"'), email: F('acMail', L('Email nuevo', 'New e-mail'), 'email') + (S.user.totp ? CODE() : ''), 'totp-off': CODE(), recovery: CODE()}[a] || '';
  dialog(T[a], `<form id="acctForm" data-a="${a}">${extra}${PW()}<button class="btn sm">${L('Continuar', 'Continue')}</button></form>`);
}
async function acctSend(f) {
  const a = f.dataset.a, v = id => $('#' + id)?.value, r = await api('account/' + a, {password: v('acPw'), new: v('acNew'), email: v('acMail'), code: v('acCode')});
  if (a === 'totp-start') return dialog(L('Usar app de autenticación', 'Use an authenticator app'), `${qrHtml(r)}<form id="acctForm" data-a="totp-confirm">${F('acCode', L('Código de 6 cifras de la app', '6-digit code from the app'), 'text', 'inputmode="numeric" autocomplete="one-time-code" maxlength="6"')}${PW()}<button class="btn sm">${L('Activar', 'Switch on')}</button></form>`);
  await refresh(true);
  if (r.recovery) return dialog(L('Códigos de recuperación', 'Recovery codes'), recoveryHtml(r.recovery));
  dlg.close(); toast(a === 'email' ? L('Te hemos escrito a la dirección nueva. Confírmala allí.', 'We wrote to the new address. Confirm it there.') : L('Hecho', 'Done'));
}

// --- files
function download(name, text, type) { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], {type})); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
// A cell that begins with = + - @ would run as a formula in a spreadsheet.
const csv = rows => '\ufeff' + rows.map(r => r.map(c => `"${String(c).replace(/^[=+\-@\t]/, "'$&").replace(/"/g, '""')}"`).join(',')).join('\r\n');
function rowsOf(el) {
  const t = x => x.textContent.replace(/\s+/g, ' ').trim();
  return [...$$('.stat', el).map(s => [t($('.l', s)), t($('.n', s))]), ...$$('.frow', el).map(f => [t(f.firstElementChild), t(f.lastElementChild)]), ...$$('.hbars>div', el).map(d => [d.title.split(': ')[0], d.title.split(': ')[1]]), ...$$('.tnode', el).map(n => [t(n), ''])];
}
function pdf(name, title, blocks, code = lang) {
  const L = textsIn(code);
  const d = new window.jspdf.jsPDF(); let y = 20;
  const line = (text, size, bold) => { d.setFont('helvetica', bold ? 'bold' : 'normal'); d.setFontSize(size); for (const l of d.splitTextToSize(String(text).replace(/[●▸▾·−]/g, m => m === '−' ? '-' : m === '·' ? '·' : ''), 180)) { if (y > 280) { d.addPage(); y = 20; } d.text(l, 15, y); y += size * .5; } };
  if (S.demo) line(L('DEMO: datos inventados', 'DEMO: invented data'), 12, true);
  line(title, 15, true); y += 2; line(`${S.org.name} · ${new Date().toLocaleString(loc(code))}`, 9); y += 4;
  for (const [h, t] of blocks) { line(h, 10, true); if (t) line(t, 10); y += 3; }
  d.save(name);
}
function casePdf(c, code) {
  const L = textsIn(code), when = t => date(t, code), by = whoText(c.approved_by, L);
  const pend = L('PENDIENTE', 'PENDING');
  pdf(`ontagio-${L('caso', 'case')}-${c.number}.pdf`, L(`Borrador de notificación a la AEPD (art. 33 RGPD) · caso #${c.number}`, `Draft notification to the AEPD (GDPR Art. 33) · case #${c.number}`), [
    [L('Estado', 'State'), c.status === 'dismissed' ? L('NO SE NOTIFICA. Motivo: ', 'NOT NOTIFIED. Reason: ') + c.dismiss_reason : c.approved_at ? L(`Aprobado por ${by}, ${when(c.approved_at)}`, `Approved by ${by}, ${when(c.approved_at)}`) : L('BORRADOR SIN APROBAR', 'DRAFT, NOT APPROVED')],
    [L('Responsable', 'Controller'), S.org.name], [L('Contacto DPO', 'DPO contact'), S.org.dpo || pend], [L('Hora de conocimiento', 'Time of awareness'), when(c.aware_at)], [L('Fin del plazo de 72 h', 'End of the 72 h'), when(c.deadline)],
    ...Object.keys(c.fields).map(k => [L(...FIELD[k]), c.fields[k] || pend])], code);
}

// --- events
document.addEventListener('click', e => {
  const q = s => e.target.closest(s); let b;
  const menu = $('#addmenu'); if (menu && !q('[data-act=add]')) { menu.classList.remove('open'); $('[data-act=add]')?.setAttribute('aria-expanded', 'false'); }
  if (b = q('[data-ui]')) return setClassic(b.dataset.ui === 'classic');
  if (PARTS.some(p => p.onClick?.(e, q))) return;
  if (b = q('[data-sec]')) go(b.dataset.sec);
  else if (b = q('[data-l]')) { if (!S) chosenHere = true; setLang(b.dataset.l); }
  else if (q('#burger')) $('#side').classList.toggle('open');
  else if (q('#logout')) logout();
  else if (b = q('[data-view]')) { mapView = b.dataset.view; renderPanel(); }
  else if (b = q('[data-zoom]')) scene?.zoom(+b.dataset.zoom);
  else if (b = q('[data-node]')) { const id = b.dataset.node; openNodes.has(id) ? openNodes.delete(id) : openNodes.add(id); if (classic) renderPanel(); else render(false); $(`[data-node="${id}"]`)?.focus(); }
  else if (b = q('[data-ex]')) { const i = b.closest('.grid-stack-item'); download(`ontagio-${i.dataset.w}.csv`, csv(rowsOf($('.wbody', i))), 'text/csv'); }
  else if (b = q('[data-mx]')) { b.closest('.widget').classList.toggle('max'); }
  else if (b = q('[data-rm]')) { const i = b.closest('.grid-stack-item'); hidden.push(i.dataset.w); removeWidget(i); save(); renderPanel(true); }
  else if (b = q('[data-add]')) { const k = b.dataset.add; hidden = hidden.filter(x => x !== k); const [, , ww, h] = WIDGETS[k].at; addWidget(k, [undefined, undefined, ww, h]); save(); renderPanel(true); }
  else if (b = q('[data-preset]')) { applyLayout(PRESETS[b.dataset.preset]); save(); renderPanel(true); }
  else if (b = q('[data-case]')) caseDialog(+b.dataset.case);
  else if (b = q('[data-ticket]')) ticketDialog(+b.dataset.ticket);
  else if (b = q('[data-tact]')) {
    const body = {action: b.dataset.tact}, n = b.dataset.n;
    if (body.action === 'breach') { const v = $('#aware').value; if (!v) return fail(Error('bad_aware_at')); body.aware_at = new Date(v).getTime() / 1000; }
    api('tickets/' + n, body).then(async r => { dlg.close(); await refresh(true); if (r.incident) { go('incidentes'); caseDialog(r.incident); } else toast(L('Hecho', 'Done')); }).catch(fail);
  } else if (b = q('[data-cact]')) {
    const n = +b.dataset.n, a = b.dataset.cact, c = S.incidents.find(x => x.number === n);
    const dirty = $('#caseForm') && Object.keys(c.fields).some(k => $('#f_' + k).value.trim() !== c.fields[k]);
    if (dirty && a !== 'dismiss') return toast(L('Guarda primero los cambios', 'Save your changes first'));
    if (a === 'pdf') return casePdf(c, pdfLang = $('#pdfLang').value);
    api('incidents/' + n, {action: a, reason: $('#reason')?.value}).then(async () => { await refresh(true); caseDialog(n); toast(L('Hecho', 'Done')); }).catch(fail);
  }
  else if (b = q('[data-acct]')) acctDialog(b.dataset.acct);
  else if (b = q('[data-device]')) api(`devices/${b.dataset.device}/remove`, {}).then(loadDevices).catch(fail);
  else if (b = q('[data-step]')) stepAction(b.dataset.step);
  else if (b = q('[data-act]')) ({
    add: () => { const o = menu.classList.toggle('open'); b.setAttribute('aria-expanded', o); }, close: () => dlg.close(),
    mode: () => { grid.float(!grid.getFloat()); save(); renderPanel(true); },
    pdf: () => pdf('ontagio-panel.pdf', L('Ontagio · resumen del panel', 'Ontagio · board summary'), $$('.grid-stack-item').filter(i => i.dataset.w !== 'map').map(i => [L(...WIDGETS[i.dataset.w].title), rowsOf($('.wbody', i)).map(r => r.filter(Boolean).join(': ')).join('\n')])),
  })[b.dataset.act]?.();
});
document.addEventListener('input', e => PARTS.some(p => p.onInput?.(e.target)));
document.addEventListener('change', e => PARTS.some(p => p.onChange?.(e.target)));
document.addEventListener('submit', e => {
  e.preventDefault(); const f = e.target;
  if (PARTS.some(p => p.onSubmit?.(f))) return;
  if (f.id === 'loginForm') { const b = $('button', f); b.disabled = true; api('login', {email: $('#email').value, password: $('#password').value, lang}).then(nextStep).catch(fail).finally(() => { b.disabled = false; }); }
  if (f.id === 'codeForm') api(step.step === 'setup' ? 'login/setup' : 'login/verify', {code: $('#code').value}).then(nextStep).catch(stepFail);
  if (f.id === 'forgotForm') api('forgot', {email: $('#email').value, lang}).then(() => { showLogin(); toast(L('Si la cuenta existe, te hemos enviado un enlace.', 'If the account exists, we sent you a link.')); }).catch(fail);
  if (f.id === 'acctForm') acctSend(f).catch(fail);
  if (f.id === 'settings') after(api('settings', {org: $('#fOrg').value, dpo: $('#fDpo').value}), L('Guardado', 'Saved'));
  if (f.id === 'caseForm') { const n = +f.dataset.n, c = S.incidents.find(x => x.number === n); api('incidents/' + n, {action: 'save', fields: Object.fromEntries(Object.keys(c.fields).map(k => [k, $('#f_' + k).value]))}).then(async () => { await refresh(true); caseDialog(n); toast(L('Guardado', 'Saved')); }).catch(fail); }
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') $('.widget.max')?.classList.remove('max'); });

// --- refresh
let renderedPage = '';
function render(full) {
  if (!classic) return desk.render(full);
  if (!allowed(sec)) { sec = 'panel'; shell(); }
  $('#sec-panel').classList.toggle('on', sec === 'panel'); $('#content').hidden = sec === 'panel';
  $('#footOrg').textContent = S.org.name; $('#ava').textContent = S.org.name.slice(0, 1).toUpperCase(); $('#footPlan').textContent = S.user.email; $('#demo').hidden = !S.demo;
  const st = $('#status'), silent = S.agents.filter(a => a.status === 'silent').length, l3 = S.tickets.filter(t => t.stage === 'L3').length, bad = silent || l3;
  st.className = 'pill2 ' + (!S.agents.length ? '' : bad ? 'badge-warn' : 'badge-ok');
  st.textContent = '● ' + (!S.agents.length ? L('Sin servicios', 'No services') : l3 ? L(`${l3} para revisar`, `${l3} to review`) : silent ? L(`${silent} sin señal`, `${silent} silent`) : L('Operativo', 'Operational'));
  if (sec === 'panel') return renderPanel(full);
  scene?.run(false);
  const c = $('#content');
  if (!full && c.contains(document.activeElement) && document.activeElement.matches('input,textarea')) return;      // somebody is typing
  const html = pageHtml(sec);
  if (html !== renderedPage || full) { c.innerHTML = html; renderedPage = html; }
}
async function refresh(full) { const seq = deskSeq, got = await api('state'); if (seq !== deskSeq && S) got.desk = S.desk; S = got; followLang(); offset = S.now - Date.now() / 1000; render(full); }
function poll() { clearTimeout(timer); timer = setTimeout(async () => { try { if (!document.hidden) { await refresh(); desk?.offline(false); } } catch (e) { if (e.message === 'signed_out') return; if (!classic) desk.offline(true); const st = $('#status'); st.className = 'pill2 badge-warn'; st.textContent = '● ' + L('Sin conexión', 'No connection'); } if (S) poll(); }, 5000); }
setInterval(() => { if (S) $$('[data-deadline]').forEach(el => { el.textContent = clock(+el.dataset.deadline); }); }, 1000);
function showLogin() {
  S = null; clearTimeout(timer); scene?.run(false); if (dlg.open) dlg.close();
  if (grid) { grid.destroy(true); grid = scene = null; layoutReady = false; const d = document.createElement('div'); d.className = 'grid-stack'; $('.gsbox').replaceChildren(d); }
  desk?.reset(); $('#app').hidden = true; const l = $('#login'); l.hidden = false; document.documentElement.lang = lang;
  if (arriving) { arriving = false; landing.show(); }
  if (landing.shown()) { l.hidden = true; landing.draw(); }
  step = null; clearTimeout(waiting);
  l.innerHTML = `<form class="card" id="loginForm">${loginHead()}<p class="cap" style="margin:14px 0">${L('Seguridad y cumplimiento para productos con IA', 'Security and compliance for products with AI')}</p><div class="field"><label for="email">Email</label><input id="email" type="email" autocomplete="username" required></div>
    <div class="field"><label for="password">${L('Contraseña', 'Password')}</label><input id="password" type="password" autocomplete="current-password" required></div><button class="btn" style="width:100%;justify-content:center">${L('Entrar', 'Sign in')}</button>
    <p style="text-align:center;margin:12px 0 0"><button type="button" class="linkbtn" data-step="forgot">${L('He olvidado mi contraseña', 'I forgot my password')}</button></p></form>`;
}
// --- the second step
let step = null, waiting;
const loginHead = () => `<div class="row" style="justify-content:space-between"><div class="logo" style="padding:0"><span class="m">O</span>Ontagio</div><div class="seg langseg">${['es', 'en'].map(x => `<button type="button" data-l="${x}" class="${x === lang ? 'on' : ''}">${x.toUpperCase()}</button>`).join('')}</div></div>`;
async function nextStep(r) {
  if (r.signed_in) {
    clearTimeout(waiting);
    if (r.recovery) { step = {step: 'recovery', codes: r.recovery}; return showStep(); }
    step = null; return start();
  }
  if (r.step) { step = {...step, ...r}; showStep(); }
}
function stepFail(e) { if (['signin_expired', 'signin_denied'].includes(e.message)) showLogin(); fail(e); }
function poller() {
  clearTimeout(waiting);
  waiting = setTimeout(async () => {
    if (step?.step !== 'email') return;
    try { const r = await api('login/status', {}); if (r.signed_in) return nextStep(r); } catch (e) { if (e.message !== 'offline') return stepFail(e); }
    poller();
  }, 2000);
}
function showStep() {
  const wide = 'style="width:100%;justify-content:center"', again = `<p style="text-align:center;margin:12px 0 0"><button type="button" class="linkbtn" data-step="restart">${L('Empezar otra vez', 'Start again')}</button></p>`;
  const code = (label, more) => `<form id="codeForm"><div class="field"><label for="code">${label}</label><input id="code" autocomplete="one-time-code" required autofocus ${more}></div><button class="btn" ${wide}>${L('Continuar', 'Continue')}</button></form>`;
  const body = {
    email: () => `<h3 style="margin-top:16px">${L('¿Eres tú? Mira tu correo', 'Is this you? Check your e-mail')}</h3><p class="cap">${L('Abre el mensaje, pulsa el enlace y escribe este número:', 'Open the message, follow the link and type this number:')}</p>
      <div class="mono" id="number" style="font-size:52px;font-weight:700;text-align:center;color:var(--teal);letter-spacing:.08em">${esc(step.number)}</div><p class="cap" style="text-align:center;margin:8px 0 14px" role="status">${L('Esperando tu respuesta… 10 minutos', 'Waiting for your answer… 10 minutes')}</p>
      <div class="row" style="justify-content:center"><button class="btn ghost sm" data-step="link">${L('Enviar otra vez', 'Send again')}</button><button class="btn ghost sm" data-step="code">${L('Prefiero un código', 'I prefer a code')}</button></div>`,
    code: () => `<h3 style="margin-top:16px">${L('Escribe el código', 'Type the code')}</h3><p class="cap">${L('Te hemos enviado un código de 6 cifras. Vale 10 minutos.', 'We sent you a 6-digit code. It works for 10 minutes.')}</p>${code(L('Código', 'Code'), 'inputmode="numeric" maxlength="7"')}<div class="row" style="justify-content:center;margin-top:10px"><button class="btn ghost sm" data-step="code">${L('Enviar otro código', 'Send another code')}</button></div>`,
    totp: () => `<h3 style="margin-top:16px">${L('App de autenticación', 'Authenticator app')}</h3>${code(L('Código de 6 cifras, o un código de recuperación', '6-digit code, or a recovery code'), 'maxlength="20"')}`,
    setup: () => `<h3 style="margin-top:16px">${L('Registra tu app de autenticación', 'Register your authenticator app')}</h3><p class="cap">${L('Esta cuenta la necesita siempre. Escribe el código de registro que mostró el comando local.', 'This account always needs it. Type the setup code that the local command showed.')}</p>${code(L('Código de registro', 'Setup code'), 'maxlength="20"')}`,
    enroll: () => `<h3 style="margin-top:16px">${L('Registra tu app de autenticación', 'Register your authenticator app')}</h3>${qrHtml(step)}${code(L('Código de 6 cifras de la app', '6-digit code from the app'), 'inputmode="numeric" maxlength="7"')}`,
    recovery: () => `<h3 style="margin-top:16px">${L('Códigos de recuperación', 'Recovery codes')}</h3>${recoveryHtml(step.codes)}<button class="btn" ${wide} data-step="enter">${L('Ya los he guardado', 'I have kept them')}</button>`,
    forgot: () => `<h3 style="margin-top:16px">${L('Contraseña nueva', 'New password')}</h3><p class="cap">${L('Te enviamos un enlace. El segundo paso seguirá haciendo falta.', 'We send you a link. The second step is still needed.')}</p><form id="forgotForm"><div class="field"><label for="email">Email</label><input id="email" type="email" autocomplete="username" required></div><button class="btn" ${wide}>${L('Enviar', 'Send')}</button></form>`,
  }[step.step]();
  $('#login').innerHTML = `<div class="card">${loginHead()}${body}${step.step === 'recovery' ? '' : again}</div>`;
  if (step.step === 'email') poller();
}
function stepAction(a) {
  if (a === 'restart') showLogin();
  if (a === 'forgot') { step = {step: 'forgot'}; showStep(); }
  if (a === 'enter') { step = null; start().catch(fail); }
  if (a === 'link' || a === 'code') api('login/' + a, {}).then(r => { toast(L('Enviado', 'Sent')); return nextStep(r); }).catch(stepFail);
}
async function start() { S = await api('state'); arriving = false; landing.hide(); if (!WATCH.rules.length) await loadWatch(); if (chosenHere) { chosenHere = false; setLang(lang); } else followLang(); offset = S.now - Date.now() / 1000; $('#login').hidden = true; $('#login').innerHTML = ''; $('#app').hidden = !classic; if (classic) shell(); render(true); poll(); if (pairing) { kit.agents.pair(pairing); pairing = null; } }
start().catch(e => { if (e.message !== 'signed_out') { showLogin(); fail(e); } });
