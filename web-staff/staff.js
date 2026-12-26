// The app of Ontagio's own staff. Its server is server/ontagio/staff.py; the customer's console serves only the folder web/. words.js and the styles come from there.
import {RULE, KIND, SEV, VERDICT, AGENT, CASE, FIELD, WATCH, loadWatch} from './words.js';

const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
// Names of companies, servers and people come from outside: everything goes through esc() before it becomes HTML.
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
let lang = localStorage.getItem('ontagio-lang') === 'en' ? 'en' : 'es';
const L = (es, en) => lang === 'en' ? en : es;
let S = null, sec = 'panel', C = null, G = null, step = null, timer, offset = 0, awake = true;          // C: the company that is open
const now = () => Date.now() / 1000 + offset;

// Our header with a GET tells the server that a person is here. A page left alone does not send it, and is signed out after 30 minutes.
for (const e of ['pointerdown', 'pointermove', 'keydown', 'wheel']) document.addEventListener(e, () => { awake = true; }, {passive: true});
async function api(path, body) {
  let r;
  const head = body || awake ? {'X-Ontagio': '1'} : {}; awake = false;
  try { r = await fetch('/api/' + path, body ? {method: 'POST', headers: {...head, 'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {headers: head}); }
  catch { throw Error('offline'); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && !path.startsWith('login')) { showLogin(); throw Error('signed_out'); }
  if (!r.ok) throw Error(d.error || 'failed');
  return d;
}
const ERR = {
  offline: ['Sin conexión con Ontagio', 'No connection to Ontagio'], bad_login: ['Email o contraseña incorrectos', 'Wrong e-mail or password'],
  too_many: ['Demasiados intentos. Espera 10 minutos.', 'Too many attempts. Wait 10 minutes.'], signin_expired: ['Este inicio de sesión ha caducado. Empieza otra vez.', 'This sign-in expired. Start again.'],
  wrong_code: ['El código no es correcto, o ya se ha usado. Espera al siguiente.', 'The code is not right, or it was already used. Wait for the next one.'], bad_password: ['La contraseña no es correcta', 'The password is not right'],
  password_short: ['La contraseña necesita 12 caracteres o más', 'The password needs 12 characters or more'], busy: ['Ahora hay mucho trabajo y no se ha hecho nada. Prueba en unos segundos. Si escribiste un código, puede que ya no valga: usa el siguiente.', 'It is busy right now and nothing was done. Try again in a few seconds. If you typed a code, it may be used up: take the next one.'],
  not_allowed: ['Tu función no permite esto', 'Your role does not allow this'], not_found: ['No existe, o ya no tienes acceso', 'It does not exist, or you no longer have access'],
  text_needed: ['Escribe un comentario', 'Write a comment'], too_big: ['Demasiado largo', 'Too long'], ticket_closed: ['Este ticket ya está cerrado', 'This ticket is already closed'], already_l3: ['Ya está en L3', 'It is already in L3'],
  is_breach: ['La empresa lo ha marcado como brecha: solo ella puede cerrarlo', 'The company marked it as a breach: only the company can close it'],
  is_risk: ['La empresa lo ha marcado como riesgo: solo ella puede cerrarlo', 'The company marked it as a risk: only the company can close it'],
  confirmation_needed: ['La frase no es exactamente esa', 'The sentence is not exactly that'], last_admin: ['Es el último admin activo de Ontagio', 'This is the last active admin of Ontagio'],
  last_customer: ['Es la última persona de la empresa que decide. Desactiva la empresa entera, o que añadan a otra.', 'This is the last person of the company who decides. Deactivate the whole company, or let them add another one.'],
  already_deactivated: ['Ya estaba desactivada', 'It was already deactivated'], still_active: ['Primero hay que desactivar la cuenta', 'The account must be deactivated first'], already_erased: ['Ya estaba borrada', 'It was already erased'],
  already_decided: ['Ya no se puede: el estado ha cambiado. Mira otra vez.', 'No longer possible: the state has changed. Look again.'], note_needed: ['Escribe el motivo', 'Write the reason'], second_person: ['Ya lo has aprobado. Hace falta otra persona.', 'You approved it already. Another person is needed.'],
  already_assigned: ['Ya estaba asignada', 'Already assigned'], not_staff: ['No es una persona activa del equipo', 'Not an active person of the staff'], sees_all: ['Un operador ya ve todas las empresas', 'An operator already sees all companies'],
};
const fail = e => { if (e.message !== 'signed_out') toast(ERR[e.message] ? L(...ERR[e.message]) : L('No se ha podido hacer', 'It could not be done') + `: ${e.message}`); };
let toastTimer;
function toast(m) { const t = $('#toast'); t.textContent = m; t.style.opacity = 1; t.style.transform = 'translateX(-50%)'; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.style.opacity = 0; }, 3500); }

// --- words and small pieces
const ROLE = {staff: ['Soporte L1/L2', 'Support L1/L2'], operator: ['Operador', 'Operator'], admin: ['Admin', 'Admin'], customer: ['decide', 'decides'], viewer: ['solo mira', 'only looks']};
const STATE = {active: ['activa', 'active', 'badge-ok'], invited: ['invitada', 'invited', 'badge-warn'], gone: ['desactivada', 'deactivated', ''], erased: ['borrada', 'erased', '']};
const REVIEW = {submitted: ['recibido', 'submitted', ''], checking: ['comprobando', 'checking', ''], waiting: ['por revisar', 'to review', 'badge-warn'], approved: ['aprobado', 'approved', 'badge-ok'], rejected: ['rechazado', 'rejected', ''], disabled: ['desactivado', 'disabled', '']};
const PAY = {mismatch: ['El pago no coincide con lo pedido', 'The payment does not match the order'], unknown_checkout: ['Pago sin pedido conocido', 'Payment for an unknown order'], second_payment: ['Segundo pago: hay que devolverlo a mano', 'Second payment: somebody must give it back by hand']};
const w = (table, k) => Object.hasOwn(table, k) ? esc(L(table[k][0], table[k][1])) : esc(k);
const pill = (table, k) => `<span class="pill2 ${table[k]?.[2] || ''}">● ${w(table, k)}</span>`;
const date = t => t ? new Date(t * 1000).toLocaleString(lang === 'en' ? 'en-GB' : 'es-ES', {dateStyle: 'short', timeStyle: 'short'}) : '—';
function ago(t) {
  if (!t) return L('nunca', 'never');
  const s = Math.max(0, now() - t), [n, u] = s < 60 ? [s, 's'] : s < 3600 ? [s / 60, 'min'] : s < 172800 ? [s / 3600, 'h'] : [s / 86400, L('días', 'days')];
  return L(`hace ${Math.floor(n)} ${u}`, `${Math.floor(n)} ${u} ago`);
}
function clock(deadline) { const r = deadline - now(), a = Math.abs(r), p = n => String(Math.floor(n)).padStart(2, '0'); return (r < 0 ? '−' : '') + `${p(a / 3600)}:${p(a / 60 % 60)}:${p(a % 60)}`; }
const clockEl = t => `<span class="mono warn" data-deadline="${t}">${clock(t)}</span>`;
const who = n => n === 'customer' ? L('la empresa', 'the company') : n === 'rules' ? L('reglas', 'rules') : esc(n);
const frow = (k, v) => `<div class="frow"><span>${k}</span><b>${v}</b></div>`;
const stat = (l, n, d = '', cls = '') => `<div class="card stat"><div class="l">${l}</div><div class="n mono ${cls}">${n}</div><div class="d muted">${d}</div></div>`;
const empty = t => `<div class="empty">${t}</div>`;
const table = (id, head, lines) => `<table id="${id}"><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${lines.join('')}</tbody></table>`;
const F = (id, label, type = 'text', more = '') => `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="${type}" required ${more}></div>`;
const PROOF = () => F('pw', L('Tu contraseña', 'Your password'), 'password', 'autocomplete="current-password"') + F('code', L('Código de la app', 'Code from the app'), 'text', 'autocomplete="one-time-code" maxlength="20"');
const B = (act, label, data = '', cls = 'ghost') => `<button type="button" class="btn ${cls} sm" data-act="${act}" ${data}>${label}</button>`;
const sum = f => S.companies.reduce((a, c) => a + f(c), 0), open = (c, ...s) => s.reduce((a, k) => a + (c.open[k] || 0), 0), ALL = ['critical', 'high', 'medium', 'low'];
const status = p => p.erased_at ? 'erased' : p.deactivated_at ? 'gone' : p.joined_at === null ? 'invited' : 'active';

// --- pages
const SECS = {
  panel: ['◎', 'Resumen', 'Overview', 'Solo números. Abrir una empresa queda escrito en su registro.', 'Numbers only. Opening a company is written in its log.'],
  empresas: ['▤', 'Empresas', 'Companies', 'Quién mira qué, y cerrar una empresa', 'Who looks where, and closing a company', 'admin'],
  equipo: ['☺', 'Equipo', 'Staff', 'Las cuentas de Ontagio', 'Ontagio\'s own accounts', 'admin'],
  avisos: ['⚠', 'Avisos', 'Notices', 'Pagos y alertas que alguien debe mirar', 'Payments and alerts that somebody should look at', 'admin'],
  agentes: ['✦', 'Agentes de IA', 'AI agents', 'Revisar lo que se ofrece en el catálogo', 'Review what is offered in the catalog', 'admin'],
  cuenta: ['⚙', 'Mi cuenta', 'My account', 'Contraseña y códigos', 'Password and codes'],
};
const PAGES = {
  panel: () => {
    const next = S.companies.filter(c => c.deadline).sort((a, b) => a.deadline - b.deadline)[0], a = S.ages, operator = S.user.role === 'operator';
    return `<div class="grid ${operator ? 'g4' : 'g3'}" style="margin-bottom:14px">${stat(L('Tickets abiertos', 'Open tickets'), sum(c => open(c, ...ALL)), L(`${a.day} de hoy · ${a.week} de esta semana · ${a.older} más viejos`, `${a.day} today · ${a.week} this week · ${a.older} older`))}
      ${stat(L('Altos y críticos', 'High and critical'), sum(c => open(c, 'high', 'critical')), '', sum(c => open(c, 'high', 'critical')) ? 'warn' : '')}${stat(L('Agentes sin señal', 'Silent agents'), sum(c => c.silent), '', sum(c => c.silent) ? 'warn' : '')}
      ${operator ? stat(L('Relojes de 72 h', '72 h clocks'), sum(c => c.cases), next ? `${clockEl(next.deadline)} ${esc(next.name)}` : L('ninguno', 'none'), next ? 'warn' : '') : ''}</div>
      <div class="card scroll"><h3>${L('Empresas', 'Companies')}</h3>${S.companies.length ? table('companies', [L('Empresa', 'Company'), ...ALL.map(k => w(SEV, k)), L('El más viejo', 'Oldest'), L('Sin señal', 'Silent'), ...(operator ? ['72 h'] : []), ''], S.companies.map(c =>
        `<tr><td><b>${esc(c.name)}</b></td>${ALL.map(k => `<td class="mono ${c.open[k] && k !== 'low' && k !== 'medium' ? 'warn' : ''}">${c.open[k] || '—'}</td>`).join('')}<td>${c.oldest ? ago(c.oldest) : '—'}</td><td class="mono ${c.silent ? 'warn' : ''}">${c.silent || '—'}</td>${operator ? `<td>${c.deadline ? clockEl(c.deadline) : '—'}</td>` : ''}<td>${B('open', L('Abrir', 'Open'), `data-n="${c.id}"`)}</td></tr>`))
        : empty(S.user.role === 'admin' ? L('No tienes ninguna empresa asignada. Un admin gestiona cuentas; no ve tickets si no está asignado.', 'No company is assigned to you. An admin manages accounts; no tickets without an assignment.') : L('Aún no tienes ninguna empresa. Un admin te las asigna.', 'You have no company yet. An admin assigns them.'))}</div>`; },
  empresa: () => {
    const col = (stage, title) => { const list = C.tickets.filter(t => t.stage === stage).slice(0, 40); return `<div class="kcol"><div class="kh">${title}</div>${list.map(t => `<button class="kc" data-act="ticket" data-n="${t.number}"><div class="ti">#${t.number} ${w(RULE, t.rule)}</div><div class="me" style="flex-wrap:wrap"><span class="sev ${SEV[t.severity][2]}"></span>${w(SEV, t.severity)} · ${esc(t.agent)} · ${ago(t.last_ts)}${t.comments.length ? ` · ✎ ${t.comments.length}` : ''}${t.verdict ? ` <span class="tag3 ${VERDICT[t.verdict]?.[2] || ''}">${w(VERDICT, t.verdict)}</span>` : ''}</div></button>`).join('') || empty('—')}</div>`; };
    return `<div class="row" style="margin-bottom:14px">${B('back', '← ' + L('Volver', 'Back'))}</div>
      ${C.cases ? `<div class="card scroll" style="margin-bottom:14px"><h3>${L('Casos de brecha (solo lectura)', 'Breach cases (read only)')}</h3>${C.cases.length ? table('cases', [L('Caso', 'Case'), L('Origen', 'Source'), L('Estado', 'State'), L('Conocido', 'Known since'), '72 h', ''], C.cases.map(c =>
        `<tr><td class="mono">#${c.number}</td><td>${w(RULE, c.rule)}</td><td>${pill(CASE, c.status)}</td><td>${date(c.aware_at)}</td><td>${['open', 'approved'].includes(c.status) ? clockEl(c.deadline) : '—'}</td><td>${B('case', L('Leer', 'Read'), `data-n="${c.number}"`)}</td></tr>`)) : empty(L('Sin casos.', 'No cases.'))}</div>` : ''}
      <div class="kan" style="margin-bottom:14px">${col('L1', 'L1')}${col('L2', 'L2')}${col('L3', 'L3')}${col('closed', L('Cerrado', 'Closed'))}</div>
      <div class="grid g2"><div class="card scroll"><h3>${L('Agentes', 'Agents')}</h3>${C.agents.length ? table('agents', ['Host', L('Estado', 'State'), L('Última señal', 'Last signal'), 'CPU / RAM', L('Servicios caídos', 'Services down')], C.agents.map(a =>
        `<tr><td class="mono">${esc(a.name)}</td><td>${pill(AGENT, a.status)}</td><td>${ago(a.last_seen)}</td><td class="mono">${esc(a.snapshot.cpu ?? '—')} / ${esc(a.snapshot.ram ?? '—')}%</td><td>${(a.snapshot.services || []).filter(s => s.up === false).map(s => esc(s.name)).join(', ') || '—'}</td></tr>`)) : empty(L('Sin agentes.', 'No agents.'))}</div>
      <div class="card" id="events"><h3>${L('Eventos', 'Events')}</h3><div style="max-height:320px;overflow:auto">${C.events.map(e => `<div class="frow"><span class="mono ${e.suspicious ? 'warn' : ''}">${w(KIND, e.kind)} · ${esc(e.agent)}${e.src_ip ? ' · ' + esc(e.src_ip) : ''}</span><span class="faint">${ago(e.ts)}</span></div>`).join('') || empty(L('Sin eventos.', 'No events.'))}</div></div></div>`; },
  empresas: () => `<div class="note" style="margin-bottom:14px">${L('Un admin da y quita acceso, pero no ve los tickets de una empresa si no está asignado también. Cada cambio queda en el registro de la empresa.', 'An admin gives and takes access, but does not see a company\'s tickets unless also assigned. Every change is in the company\'s log.')}</div>
    <div class="card scroll">${table('orgs', [L('Empresa', 'Company'), 'Plan', L('Personas', 'People'), L('Desde', 'Since'), L('Asignadas', 'Assigned'), ''], S.admin.companies.map(o =>
      `<tr><td><b>${esc(o.name)}</b> <span class="faint mono">${esc(o.slug)}</span>${o.deactivated_at ? ' ' + pill(STATE, 'gone') : ''}</td><td>${o.ontagio ? '—' : esc(o.plan)}</td><td class="mono">${o.people}</td><td>${date(o.created)}</td><td>${o.assigned.map(n => esc(S.admin.staff.find(p => p.id === n)?.email ?? n)).join('<br>') || '—'}</td>
      <td class="row">${o.deactivated_at ? '' : B('assign', L('Acceso', 'Access'), `data-n="${o.id}"`)}${B('members', L('Personas', 'People'), `data-n="${o.id}"`)}</td></tr>`))}</div>`,
  equipo: () => `<div class="card scroll">${table('staff', ['Email', L('Nombre', 'Name'), L('Función', 'Role'), L('Estado', 'State'), ''], S.admin.staff.map(p => personRow(p, true)))}
    <p class="cap" style="margin:12px 0 0">${L('Una cuenta nueva del equipo se crea solo en el servidor, con', 'A new staff account is made only on the server, with')} <span class="mono">add-staff</span>. ${L('Su código de registro se muestra allí una vez.', 'Its setup code is shown there once.')}</p></div>`,
  avisos: () => { const name = n => esc(S.admin.companies.find(o => o.id === n)?.name ?? '—'); return `<div class="grid g2"><div class="card scroll"><h3>${L('Pagos (90 días)', 'Payments (90 days)')}</h3><p class="cap">${L('Desde aquí no se cambia nada: ni planes ni dinero.', 'Nothing can be changed from here: no plans and no money.')}</p>${S.admin.payments.length ? table('payments', [L('Cuándo', 'When'), L('Empresa', 'Company'), L('Qué', 'What'), ''], S.admin.payments.map(p =>
      `<tr><td>${date(p.ts)}</td><td>${name(p.org_id)}</td><td class="warn">${w(PAY, p.what)}</td><td class="mono faint">${esc(p.target)}</td></tr>`)) : empty(L('Nada.', 'Nothing.'))}</div>
    <div class="card scroll"><h3>${L('Alertas que no llegaron (7 días)', 'Alerts that did not arrive (7 days)')}</h3>${S.admin.failed_alerts.length ? table('failed', [L('Empresa', 'Company'), L('Cuántas', 'How many'), L('Última', 'Last')], S.admin.failed_alerts.map(a => `<tr><td>${name(a.org_id)}</td><td class="mono warn">${a.n}</td><td>${date(a.last)}</td></tr>`)) : empty(L('Ninguna.', 'None.'))}</div></div>`; },
  agentes: () => !G ? empty('…') : `<div class="note ${G.second_approval ? '' : 'amber'}" style="margin-bottom:14px">${G.second_approval ? L('Hacen falta dos personas para aprobar; quien lo creó no cuenta.', 'Two people must approve; the creator does not count.') : L('Ahora basta una persona, también si es su propio agente; queda anotado. <b>Antes del primer cliente real, activa catalog.second_approval.</b>', 'One person is enough for now, also for an own agent; it is recorded. <b>Switch on catalog.second_approval before the first real customer.</b>')}</div>
    <div class="card scroll">${table('versions', [L('Agente', 'Agent'), L('Nivel', 'Level'), L('Creador', 'Creator'), L('Origen', 'Source'), L('Estado', 'State'), L('Avisos', 'Reports'), ''], G.versions.map(v => `<tr><td><b>${esc(v.name || '—')}</b> ${v.version ? 'v' + esc(v.version) : ''}</td><td>${v.level || '—'}</td><td>${esc(v.creator || '—')}</td><td class="mono">${esc(v.repo)} <span class="faint">${esc(v.commit.slice(0, 10))}</span></td>
      <td>${pill(REVIEW, v.state)}</td><td class="mono ${v.reports.length ? 'warn' : ''}">${v.reports.length || '—'}</td><td>${B('review', L('Ver', 'See'), `data-n="${v.id}"`)}</td></tr>`))}</div>`,
  cuenta: () => `<div class="card" style="max-width:560px"><h3>${esc(S.user.name)}</h3>${frow('Email', esc(S.user.email))}${frow(L('Función', 'Role'), w(ROLE, S.user.role))}${frow(L('Sesión', 'Session'), L('8 horas; 30 minutos sin uso', '8 hours; 30 minutes without use'))}${frow(L('Segundo paso', 'Second step'), L('app de autenticación, siempre', 'authenticator app, always'))}
    <div class="row" style="margin-top:12px">${B('password', L('Cambiar contraseña', 'Change password'))}${B('recovery', L('Códigos de recuperación nuevos', 'New recovery codes'))}</div></div>`,
};
const personRow = (p, staff) => { const st = status(p), gone = st === 'erased'; return `<tr><td>${gone ? L(`Usuario eliminado (${p.id})`, `Deleted user (${p.id})`) : esc(p.email)}</td><td>${gone ? '—' : esc(p.name)}${p.id === S.user.id ? ` <span class="pill2 badge-ok">${L('tú', 'you')}</span>` : ''}</td><td>${w(ROLE, p.role)}</td><td>${pill(STATE, st)}</td>
  <td>${st === 'active' || st === 'invited' ? B('endperson', L('Desactivar', 'Deactivate'), `data-n="${p.id}"`) : st === 'gone' ? B('erase', L('Borrar datos', 'Erase data'), `data-n="${p.id}"`) : ''}</td></tr>`; };

// --- windows
const dlg = $('#dlg');
let M = null;               // the people of a company, while that window is open
function dialog(title, html) { dlg.innerHTML = `<div class="exphead"><b>${title}</b><button class="btn ghost sm" data-act="close" style="margin-left:auto" aria-label="${L('Cerrar', 'Close')}">×</button></div>${html}`; if (!dlg.open) dlg.showModal(); }
function ticketDialog(n) {
  const t = C.tickets.find(x => x.number === n); if (!t) return;
  const b = (a, l) => B('do', l, `data-do="${a}" data-n="${n}"`), d = t.data;
  dialog(`#${n} · ${w(RULE, t.rule)}`, `${frow(L('Gravedad', 'Severity'), w(SEV, t.severity))}${frow(L('Servidor', 'Server'), esc(t.agent))}${d.src_ip ? frow(L('Dirección de origen', 'Source address'), `<span class="mono warn">${esc(d.src_ip)}</span>`) : ''}${d.service ? frow(L('Servicio', 'Service'), esc(d.service)) : ''}${d.port ? frow(L('Puerto', 'Port'), esc(d.port)) : ''}${d.process ? frow(L('Proceso', 'Process'), esc(d.process)) : ''}
    ${frow(L('Eventos', 'Events'), t.count)}${frow(L('Primero / último', 'First / last'), `${date(t.first_ts)} / ${date(t.last_ts)}`)}${frow(L('Nivel', 'Level'), t.stage === 'closed' ? `${L('cerrado por', 'closed by')} ${who(t.closed_by)} · ${date(t.closed_at)}` : t.stage)}${t.verdict ? frow(L('Decisión', 'Decision'), w(VERDICT, t.verdict)) : ''}
    ${t.stage === 'closed' ? '' : `<div class="row" style="margin-top:12px">${t.verdict ? `<div class="note amber">${L(...ERR[t.verdict === 'breach' ? 'is_breach' : 'is_risk'])}.</div>` : b('resolved', L('Cerrar: resuelto', 'Close: resolved')) + b('false_positive', L('Cerrar: falso positivo', 'Close: false positive'))}${t.stage === 'L3' ? '' : b('escalate', L('Subir a L3', 'Raise to L3'))}</div>`}
    <div id="comments" style="margin-top:14px">${t.comments.map(c => `<p class="note" style="margin:6px 0;white-space:pre-wrap"><span class="faint">${date(c.ts)} · ${who(c.by)}</span>\n${esc(c.text)}</p>`).join('')}</div>
    <form id="commentForm" data-n="${n}"><div class="field"><label for="text">${L('Comentario. <b>La empresa lo lee.</b> No escribas nombres ni datos personales.', 'Comment. <b>The company reads it.</b> Write no names and no personal data.')}</label><textarea id="text" maxlength="2000" required></textarea></div><button class="btn sm">${L('Comentar', 'Comment')}</button></form>
    <p class="cap" style="margin-top:12px">${L('Si hay datos personales afectados, lo decide la empresa en su consola. Aquí no se abre ni se envía ningún caso.', 'Whether personal data are affected is decided by the company in its console. No case is opened or sent from here.')}</p>`);
}
function caseDialog(n) {
  const c = C.cases.find(x => x.number === n); if (!c) return;
  dialog(`${L('Caso', 'Case')} #${n} · ${L('solo lectura', 'read only')}`, `<div class="row" style="margin-bottom:10px">${pill(CASE, c.status)}${['open', 'approved'].includes(c.status) ? `<span class="cd">${clockEl(c.deadline)}</span>` : ''}</div>
    ${frow('Ticket', '#' + c.ticket)}${frow(L('Hora de conocimiento', 'Time of awareness'), date(c.aware_at))}${frow(L('Fin de las 72 h', 'End of the 72 h'), date(c.deadline))}${c.approved_at ? frow(L('Aprobado', 'Approved'), date(c.approved_at)) : ''}${c.notified_at ? frow(L('Notificado', 'Notified'), date(c.notified_at)) : ''}${c.dismiss_reason ? frow(L('Motivo para no notificar', 'Reason not to notify'), esc(c.dismiss_reason)) : ''}
    ${Object.entries(c.fields).map(([k, v]) => `<div style="margin-top:10px"><div class="muted" style="font-size:11.5px">${w(FIELD, k)}</div><div style="white-space:pre-wrap">${v ? esc(v) : `<span class="pend">${L('PENDIENTE', 'PENDING')}</span>`}</div></div>`).join('')}
    <div class="note" style="margin-top:14px">${L('Solo la empresa puede cambiar, aprobar o notificar este caso. Si el reloj corre, avísala.', 'Only the company can change, approve or notify this case. If the clock is running, tell them.')}</div>`);
}
function reviewDialog(n) {
  const v = G.versions.find(x => x.id === n), a = v.content, forms = v.state === 'waiting' ? [['approve', L('Aprobar', 'Approve')], ['reject', L('Rechazar', 'Reject')]] : v.state === 'approved' ? [['disable', L('Desactivar para todos', 'Disable for everybody')]] : [];
  dialog(`${esc(v.name || v.repo)} ${v.version ? 'v' + esc(v.version) : ''}`, `${frow(L('Estado', 'State'), pill(REVIEW, v.state))}${frow(L('Origen', 'Source'), `<span class="mono">${esc(v.repo)}</span>`)}${frow('Commit', `<span class="mono" style="word-break:break-all">${esc(v.commit)}</span>`)}${frow('SHA-256', `<span class="mono" style="word-break:break-all">${esc(v.sha256 || '—')}</span>`)}${v.note ? frow(L('Nota', 'Note'), esc(v.note)) : ''}
    ${a ? `${frow(L('Nivel', 'Level'), esc(a.level))}${frow(L('Pide ver', 'Asks to see'), a.tools.map(esc).join(', '))}${frow(L('Modelo', 'Model'), `${esc(a.model.size)} · ${a.model.context}`)}<b style="display:block;margin-top:10px">${L('Instrucciones', 'Instructions')}</b><pre class="code" id="job" style="white-space:pre-wrap">${esc(a.instructions)}</pre>` : ''}
    ${v.decisions.map(d => `<div class="frow"><span>${date(d.ts)} · ${esc(d.by)} · ${esc(d.action)}${d.creator ? ` · <b class="warn">${L('es su creador', 'is its creator')}</b>` : ''}</span><span>${esc(d.note)}</span></div>`).join('')}${v.reports.map(r => `<p class="note" style="white-space:pre-wrap"><span class="faint">${date(r.ts)} · ${L('aviso de un usuario', 'report of a user')}</span>\n${esc(r.text)}</p>`).join('')}
    ${forms.length ? `<form id="reviewForm" data-n="${n}" style="margin-top:12px"><p class="cap">${v.state === 'waiting' ? L('Lee las instrucciones enteras. ¿Hacen lo que dicen? ¿Intentan sacar datos, dar órdenes a personas o engañar? Una revisión baja el riesgo; no garantiza nada.', 'Read all the instructions. Do they do what they say? Do they try to get data out, give people orders or deceive? A review lowers the risk; it guarantees nothing.') : L('Deja de trabajar enseguida en todas las empresas. No se puede deshacer; hace falta una versión nueva.', 'It stops working at once in all companies. It cannot be undone; a new version is needed.')}</p>
      <div class="field"><label for="what">${L('Decisión', 'Decision')}</label><select id="what">${forms.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></div><div class="field"><label for="note">${L('Motivo. Lo leen las empresas.', 'Reason. The companies read it.')}</label><textarea id="note" maxlength="500" required></textarea></div>
      ${v.state === 'waiting' ? `<label class="cap" style="display:flex;gap:8px;margin-bottom:10px"><input type="checkbox" id="creator"> ${L('Este agente lo he creado yo', 'I am the creator of this agent')}</label>` : ''}${PROOF()}<button class="btn sm">${L('Guardar la decisión', 'Save the decision')}</button></form>` : ''}`);
}
const loadAgents = async () => { G = await api('admin/agents'); if (sec === 'agentes') draw(true); };
function assignDialog(n) {
  const o = S.admin.companies.find(x => x.id === n), free = S.admin.staff.filter(p => !p.deactivated_at && p.role !== 'operator' && !o.assigned.includes(p.id));
  dialog(`${L('Acceso a', 'Access to')} ${esc(o.name)}`, `${o.assigned.map(u => `<div class="frow"><span>${esc(S.admin.staff.find(p => p.id === u)?.email ?? u)}</span>${B('unassign', L('Quitar', 'Remove'), `data-n="${n}" data-u="${u}"`)}</div>`).join('') || empty(L('Nadie asignado. Los operadores ven todas las empresas.', 'Nobody assigned. Operators see all companies.'))}
    ${free.length || o.assigned.length ? `<form id="assignForm" data-n="${n}" style="margin-top:14px"><p class="cap">${L('Para dar o quitar acceso hacen falta tu contraseña y un código.', 'Giving or removing access needs your password and a code.')}</p>${PROOF()}${free.length ? `<div class="field"><label for="person">${L('Dar acceso a', 'Give access to')}</label><select id="person">${free.map(p => `<option value="${p.id}">${esc(p.email)} · ${w(ROLE, p.role)}</option>`).join('')}</select></div><button class="btn sm">${L('Asignar', 'Assign')}</button>` : ''}</form>` : ''}`);
}
const membersDialog = () => dialog(esc(M.name), `<div class="scroll">${table('members', ['Email', L('Nombre', 'Name'), L('Permiso', 'Permission'), L('Estado', 'State'), ''], M.people.map(p => personRow(p)))}</div>
  ${M.ontagio || M.deactivated_at ? '' : `<div style="margin-top:16px">${B('endcompany', L('Desactivar la empresa entera…', 'Deactivate the whole company…'))}</div>`}`);
// Something that cannot be undone: what happens, a typed sentence, password and code.
const danger = (id, n, title, points, sentence, button, more = '') => dialog(title, `${more}<ul class="cap" style="padding-left:18px;line-height:1.8">${points.map(p => `<li>${p}</li>`).join('')}</ul>
  <form id="${id}" data-n="${n}">${F('typed', `${L('Escribe', 'Type')}: <b class="mono">${esc(sentence)}</b>`, 'text', 'autocomplete="off"')}${PROOF()}<button class="btn sm">${button}</button></form>`);
const person = n => S.admin.staff.find(p => p.id === n) || M?.people.find(p => p.id === n);
function endPerson(n) {
  const p = person(n), staff = ['staff', 'operator', 'admin'].includes(p.role);
  danger('endPersonForm', n, L('Desactivar cuenta', 'Deactivate account'), [L('Se cierra su sesión ahora y no podrá volver a entrar.', 'The session ends now and the person cannot sign in again.'),
    staff ? L('Terminan todas sus asignaciones a empresas.', 'All assignments to companies end.') : L('Dejan de valer sus claves para la IA. Se retiran sus solicitudes que esperan.', 'The keys for the AI stop working. Requests that still wait are withdrawn.'), L('Los registros se conservan. No se puede deshacer.', 'The records are kept. It cannot be undone.')],
  `deactivate user ${n}`, L('Desactivar', 'Deactivate'), `<p><b>${esc(p.name)}</b> · ${esc(p.email)}</p>`);
}
function erasePerson(n) {
  const p = person(n);
  danger('eraseForm', n, L('Borrar datos personales', 'Erase personal data'), [L('El nombre y el email se borran para siempre. El número y los registros se conservan.', 'Name and e-mail are erased for ever. The number and the records stay.'), L('Las copias de seguridad de antes aún los tienen.', 'Backups from before still have them.')],
    `erase user ${n}`, L('Borrar', 'Erase'), `<p><b>${esc(p.name)}</b> · ${esc(p.email)}</p>`);
}
function endCompany() {
  const left = M.cases_left;
  danger('endCompanyForm', M.id, `${L('Desactivar', 'Deactivate')} ${esc(M.name)}`, [L('Todas sus personas dejan de entrar, para siempre.', 'All its people are signed out for good.'), L('Dejan de valer las claves de sus agentes y de su IA.', 'The keys of its agents and of its AI stop working.'),
    L('Paran sus alertas, también los avisos de las 72 h.', 'Its alerts stop, also the reminders of the 72 hours.'), L('Tickets, casos y registros se conservan. No se puede deshacer.', 'Tickets, cases and records stay. It cannot be undone.')], `deactivate company ${M.slug}`, L('Desactivar la empresa', 'Deactivate the company'),
  `<div class="note ${left.n ? 'amber' : ''}" id="casesLeft">${left.n ? L(`<b>Casos de brecha sin terminar: ${left.n}.</b> Fin de las 72 h del más antiguo:`, `<b>Breach cases not finished: ${left.n}.</b> End of the 72 h of the oldest:`) + ` ${date(left.deadline)} (${clockEl(left.deadline)}). ` + L('Termínalos antes con la empresa.', 'Finish them with the company first.') : L('No hay casos de brecha abiertos.', 'No open breach cases.')}</div>`);
}
const accountDialog = a => dialog(a === 'password' ? L('Cambiar contraseña', 'Change password') : L('Códigos de recuperación nuevos', 'New recovery codes'), `<form id="acctForm" data-a="${a}">${a === 'password' ? F('fresh', L('Contraseña nueva (12 caracteres o más)', 'New password (12 characters or more)'), 'password', 'autocomplete="new-password" minlength="12"') + F('pw', L('Tu contraseña actual', 'Your current password'), 'password', 'autocomplete="current-password"') : PROOF()}<button class="btn sm">${L('Continuar', 'Continue')}</button></form>`);
const recoveryHtml = codes => `<div class="note amber">${L('<b>Guarda estos códigos ahora</b>, fuera de este equipo. No se vuelven a mostrar. Cada uno sirve una vez si pierdes la app.', '<b>Keep these codes now</b>, away from this computer. They are not shown again. Each works once if you lose the app.')}</div><pre class="code" id="recovery" style="margin:12px 0">${codes.map(esc).join('\n')}</pre>`;

// --- what the buttons do
const proof = () => ({password: $('#pw')?.value, code: $('#code')?.value, typed: $('#typed')?.value});
const openCompany = async n => { C = await api('companies/' + n); sec = 'empresa'; draw(true); };
const members = async n => { M = await api('admin/companies/' + n); membersDialog(); };
const ACTS = {
  open: b => openCompany(b.dataset.n), back: () => go('panel'), close: () => dlg.close(), ticket: b => ticketDialog(+b.dataset.n), case: b => caseDialog(+b.dataset.n),
  do: async b => { await api(`companies/${C.id}/tickets/${b.dataset.n}`, {action: b.dataset.do}); await openCompany(C.id); dlg.close(); toast(L('Hecho', 'Done')); },
  assign: b => assignDialog(+b.dataset.n), members: b => members(b.dataset.n), endperson: b => endPerson(+b.dataset.n), erase: b => erasePerson(+b.dataset.n), endcompany: endCompany,
  unassign: async b => { await api(`admin/companies/${b.dataset.n}/unassign/${b.dataset.u}`, proof()); await refresh(true); assignDialog(+b.dataset.n); toast(L('Acceso quitado', 'Access removed')); },
  review: b => reviewDialog(+b.dataset.n),
  password: () => accountDialog('password'), recovery: () => accountDialog('recovery'), restart: () => showLogin(), enter: () => { step = null; return start(); },
};
const FORMS = {
  loginForm: async () => nextStep(await api('login', {email: $('#email').value, password: $('#password').value, lang})),
  codeForm: async () => { try { await nextStep(await api(step.step === 'setup' ? 'login/setup' : 'login/verify', {code: $('#code').value})); } catch (e) { if (e.message === 'signin_expired') showLogin(); throw e; } },
  commentForm: async f => { await api(`companies/${C.id}/tickets/${f.dataset.n}`, {action: 'comment', text: $('#text').value}); await openCompany(C.id); ticketDialog(+f.dataset.n); },
  assignForm: async f => { await api(`admin/companies/${f.dataset.n}/assign/${$('#person').value}`, proof()); await refresh(true); assignDialog(+f.dataset.n); toast(L('Asignada', 'Assigned')); },
  reviewForm: async f => { const v = G.versions.find(x => x.id === +f.dataset.n), r = await api('admin/agents/' + v.id, {...proof(), action: $('#what').value, note: $('#note').value, creator: $('#creator')?.checked, sha256: v.sha256}); await loadAgents(); dlg.close(); toast(r.approvals !== undefined ? L('Anotado. Falta otra persona.', 'Recorded. Another person is needed.') : L('Hecho', 'Done')); },
  endPersonForm: async f => { await api(`admin/users/${f.dataset.n}/deactivate`, proof()); await done(); },
  eraseForm: async f => { await api(`admin/users/${f.dataset.n}/erase`, proof()); await done(); },
  endCompanyForm: async f => { const r = await api(`admin/companies/${f.dataset.n}/deactivate`, proof()); await done(); toast(L(`Desactivada: ${r.people} personas, ${r.agents} agentes. Casos sin terminar: ${r.cases}`, `Deactivated: ${r.people} people, ${r.agents} agents. Cases not finished: ${r.cases}`)); },
  acctForm: async f => { const r = await api('account/' + f.dataset.a, {...proof(), new: $('#fresh')?.value}); if (r.recovery) dialog(L('Códigos de recuperación', 'Recovery codes'), recoveryHtml(r.recovery)); else { dlg.close(); toast(L('Hecho', 'Done')); } },
};
async function done() { dlg.close(); M = null; await refresh(true); toast(L('Hecho', 'Done')); }
document.addEventListener('click', e => {
  const q = s => e.target.closest(s); let b;
  if (b = q('[data-l]')) { lang = b.dataset.l; localStorage.setItem('ontagio-lang', lang); if (S) draw(true); else if (step) showStep(); else showLogin(); }
  else if (b = q('[data-sec]')) go(b.dataset.sec);
  else if (q('#burger')) $('#side').classList.toggle('open');
  else if (q('#logout')) api('logout', {}).then(showLogin).catch(fail);
  else if (b = q('[data-act]')) { b.disabled = true; Promise.resolve().then(() => ACTS[b.dataset.act](b)).catch(fail).finally(() => { b.disabled = false; }); }
});
document.addEventListener('submit', e => {
  e.preventDefault(); const f = e.target, b = $('button:not([type=button])', f); if (!b) return; b.disabled = true;
  FORMS[f.id](f).catch(fail).finally(() => { b.disabled = false; });
});

// --- frame and refresh
function go(k) { sec = k; C = null; if (k === 'agentes') loadAgents().catch(fail); $('#side').classList.remove('open'); draw(true); $('#content').scrollTop = 0; refresh().catch(fail); }
let drawn = '';
function draw(full) {
  document.documentElement.lang = lang;
  $$('.langseg button').forEach(b => b.classList.toggle('on', b.dataset.l === lang));
  const on = sec === 'empresa' ? 'panel' : sec, v = SECS[on];
  $('#mark').textContent = L('equipo', 'staff'); $('#demo').hidden = !S.demo; $('#meMail').textContent = S.user.email; $('#meRole').textContent = L(...ROLE[S.user.role]);
  $('#nav').innerHTML = `<div class="grp">${L('Interno', 'Internal')}</div>` + Object.entries(SECS).filter(([, x]) => !x[5] || x[5] === S.user.role).map(([k, x]) => `<button data-sec="${k}" class="${k === on ? 'on' : ''}" ${k === on ? 'aria-current="page"' : ''}><span class="ic">${x[0]}</span>${L(x[1], x[2])}</button>`).join('');
  $('#title').textContent = sec === 'empresa' ? C.name : L(v[1], v[2]); $('#sub').textContent = sec === 'empresa' ? L('La empresa ve en su registro que Ontagio ha mirado.', 'The company sees in its log that Ontagio looked.') : L(v[3], v[4]);
  $('#logout').title = L('Cerrar sesión', 'Sign out'); $('#logout').setAttribute('aria-label', $('#logout').title);
  const n = sum(c => open(c, 'high', 'critical')), st = $('#status'); st.className = 'pill2 ' + (n ? 'badge-warn' : 'badge-ok'); st.textContent = '● ' + (n ? L(`${n} graves`, `${n} serious`) : L('Sin graves', 'None serious'));
  const html = PAGES[sec](); if (full || html !== drawn) { $('#content').innerHTML = html; drawn = html; }
}
async function refresh(full) {
  S = await api('state'); offset = S.now - Date.now() / 1000;
  if (SECS[sec]?.[5] && SECS[sec][5] !== S.user.role) sec = 'panel';           // the role was changed meanwhile
  draw(full);
}
function poll() { clearTimeout(timer); timer = setTimeout(async () => { try { if (!document.hidden) await refresh(); } catch (e) { if (e.message === 'signed_out') return; const st = $('#status'); st.className = 'pill2 badge-warn'; st.textContent = '● ' + L('Sin conexión', 'No connection'); } if (S) poll(); }, 15000); }
setInterval(() => { if (S) $$('[data-deadline]').forEach(el => { el.textContent = clock(+el.dataset.deadline); }); }, 1000);

// --- signing in: password and app, always both
const head = () => `<div class="row" style="justify-content:space-between"><div class="logo" style="padding:0"><span class="m">O</span>Ontagio <span class="pill2 badge-warn">${L('equipo', 'staff')}</span></div><div class="seg langseg">${['es', 'en'].map(x => `<button type="button" data-l="${x}" class="${x === lang ? 'on' : ''}">${x.toUpperCase()}</button>`).join('')}</div></div>`;
const full = 'style="width:100%;justify-content:center"';
function showLogin() {
  S = C = M = G = step = null; sec = 'panel'; clearTimeout(timer); if (dlg.open) dlg.close(); $('#content').innerHTML = drawn = ''; dlg.innerHTML = '';
  $('#app').hidden = true; $('#login').hidden = false; document.documentElement.lang = lang;
  $('#login').innerHTML = `<form class="card" id="loginForm">${head()}<p class="cap" style="margin:14px 0">${L('Solo para el equipo de Ontagio.', 'Only for Ontagio\'s own staff.')}</p>${F('email', 'Email', 'email', 'autocomplete="username"')}${F('password', L('Contraseña', 'Password'), 'password', 'autocomplete="current-password"')}<button class="btn" ${full}>${L('Entrar', 'Sign in')}</button></form>`;
}
function nextStep(r) {
  if (!r.signed_in) { step = {...step, ...r}; return showStep(); }
  if (r.recovery) { step = {step: 'recovery', codes: r.recovery}; return showStep(); }
  step = null; return start();
}
function showStep() {
  const code = (label, more = 'maxlength="20"') => `<form id="codeForm">${F('code', label, 'text', `autocomplete="one-time-code" autofocus ${more}`)}<button class="btn" ${full}>${L('Continuar', 'Continue')}</button></form>`;
  const body = {
    totp: () => `<h3 style="margin-top:16px">${L('App de autenticación', 'Authenticator app')}</h3>${code(L('Código de 6 cifras, o un código de recuperación', '6-digit code, or a recovery code'))}`,
    setup: () => `<h3 style="margin-top:16px">${L('Registra tu app de autenticación', 'Register your authenticator app')}</h3><p class="cap">${L('Escribe el código de registro que mostró el comando en el servidor. Vale 24 horas.', 'Type the setup code that the command on the server showed. It works for 24 hours.')}</p>${code(L('Código de registro', 'Setup code'))}`,
    enroll: () => `<h3 style="margin-top:16px">${L('Registra tu app de autenticación', 'Register your authenticator app')}</h3><p class="cap">${L('Escanea esta imagen con tu app, o escribe la clave.', 'Scan this picture with your app, or type the key.')}</p><div style="text-align:center"><img src="${esc(step.picture)}" alt="QR" width="190" height="190" style="border-radius:8px"></div><pre class="code" id="secret" style="margin:10px 0">${esc(step.secret)}</pre>${code(L('Código de 6 cifras de la app', '6-digit code from the app'), 'inputmode="numeric" maxlength="7"')}`,
    recovery: () => `<h3 style="margin-top:16px">${L('Códigos de recuperación', 'Recovery codes')}</h3>${recoveryHtml(step.codes)}<button class="btn" ${full} data-act="enter">${L('Ya los he guardado', 'I have kept them')}</button>`,
  }[step.step]();
  $('#login').innerHTML = `<div class="card">${head()}${body}${step.step === 'recovery' ? '' : `<p style="text-align:center;margin:12px 0 0"><button type="button" class="linkbtn" data-act="restart">${L('Empezar otra vez', 'Start again')}</button></p>`}</div>`;
}
async function start() { if (!WATCH.rules.length) await loadWatch(); await refresh(true); $('#login').hidden = true; $('#login').innerHTML = ''; $('#app').hidden = false; poll(); }
start().catch(e => { if (e.message !== 'signed_out') { showLogin(); fail(e); } });
