// The AI agents of a company: installed ones, connections to models, the catalog, and what an agent said about an alert.
export default kit => {
  const {L, $, $$, esc, api, after, toast, fail, dialog, closeDialog, w, frow, pill, date, empty, state, F, PW, CODE, RULE} = kit;
  const s = () => state().catalog, v = n => s().versions[n], conn = n => s().connections.find(c => c.id === n), inst = n => s().installs.find(i => i.id === n);
  const RESULT = {handle: ['Es real: míralo', 'It is real: handle it', 'badge-warn'], false_alarm: ['Parece falsa alarma', 'Looks like a false alarm', ''], pass_up: ['Pasar al siguiente nivel', 'Pass to the next level', 'badge-warn'], unsure: ['No está seguro', 'Not sure', '']};
  const SURE = {low: ['baja', 'low'], medium: ['media', 'medium'], high: ['alta', 'high']};
  const SEV = {low: ['baja', 'low'], medium: ['media', 'medium'], high: ['alta', 'high'], critical: ['crítica', 'critical']};
  const TOOL = {alert: ['La alerta', 'The alert'], events: ['Sus eventos', 'Its events'], service: ['Qué tiene el servicio', 'What the service has'], related: ['Otras alertas del mismo servicio (7 días)', 'Other alerts of the same service (7 days)'], draft: ['Puede preparar textos para un informe', 'May prepare texts for a report, in Spanish'],
    case: ['Los casos de brecha abiertos: horas que quedan y qué datos faltan', 'The open breach cases: hours left and which facts are missing'], desk: ['Todo el trabajo abierto: alertas, esperas y falsas alarmas por regla', 'All open work: alerts, waiting times and false alarms per rule']};
  const SIZE = {small: ['pequeño', 'small'], medium: ['mediano', 'medium'], large: ['grande', 'large']};
  const STATE = {active: ['listo', 'ready', 'badge-ok'], untried: ['sin probar', 'not tried yet', 'badge-warn'], working: ['trabajando', 'working', 'badge-ok'], paused: ['en pausa', 'paused', 'badge-warn'], disabled: ['desactivado por Ontagio', 'disabled by Ontagio', 'badge-warn'], failing: ['falla', 'failing', 'badge-warn'], full: ['límite alcanzado', 'limit reached', 'badge-warn'], resting: ['descansa', 'resting', 'badge-warn'], testing: ['en prueba', 'being tested', 'badge-warn']};
  const JOB = {sort: ['Clasificar', 'Sort'], investigate: ['Investigar', 'Investigate'], draft: ['Borrador AEPD', 'AEPD draft'], watch: ['Vigilar los casos y las 72 h', 'Watch the cases and the 72 h'], lead: ['Resumen del trabajo', 'Summary of the work']};
  // The two positions that look at no single alert (duties.py), and how often their agent looks.
  const PLACE = {AEPD: ['Cumplimiento / AEPD', 'Compliance / AEPD'], LEAD: ['Responsable del SOC', 'SOC manager']}, isPost = l => !!PLACE[l], place = l => isPost(l) ? L(...PLACE[l]) : l;
  const RHYTHM = {daily: ['Una vez al día', 'Once a day'], weekly: ['Una vez a la semana', 'Once a week'], button: ['Solo cuando yo lo pida', 'Only when I ask']};
  const duty = l => state().duties.positions.find(p => p.level === l);
  const REVIEW = {submitted: ['recibido', 'submitted', ''], checking: ['comprobando', 'checking', ''], waiting: ['esperando revisión', 'waiting for review', 'badge-warn'], approved: ['aprobado', 'approved', 'badge-ok'], rejected: ['rechazado', 'rejected', ''], disabled: ['desactivado', 'disabled', 'badge-warn']};
  // Apps: what an agent of L1 to L3 may look up. [name, what it tells, who gets the address, a remark]. The server knows the same ones (lookups.py).
  const APPS = {
    shodan: [['Shodan', 'Shodan'], ['Puertos abiertos y fallos conocidos de una dirección', 'Open ports and known weaknesses of an address'], ['Shodan (InternetDB)', 'Shodan (InternetDB)'], ['Gratis solo para uso no comercial. Si vendes Ontagio, hace falta un plan de pago o quitar esta app.', 'Free for non-commercial use only. If you sell Ontagio, it needs a paid plan, or this app must go.']],
    owner: [['Dueño de la dirección', 'Address owner'], ['País, quién la tiene y desde cuándo', 'Country, who has it and since when'], ['el registro oficial de direcciones de internet (RIPE, ARIN, APNIC, LACNIC o AFRINIC)', 'the official registry of internet addresses (RIPE, ARIN, APNIC, LACNIC or AFRINIC)'], ['Es un registro público y no necesita cuenta.', 'It is a public registry and needs no account.']],
  };
  const LOOK = {asked: ['buscando…', 'looking…'], nothing: ['no se sabe nada', 'nothing known'], failed: ['no respondió', 'no answer'], limit: ['límite de búsquedas de hoy', 'limit of look-ups for today']};
  const appName = a => L(...APPS[a][0]);
  // Why an alert is with a person. The codes come from runner.py.
  const WHY = {
    done: ['El agente la ha mirado; decide tú', 'The agent looked at it; you decide'], unsure: ['El agente no está seguro', 'The agent is not sure'], passed: ['El agente la pasó de nivel', 'The agent passed it up'],
    wanted_up: ['El agente quería pasarla de nivel, pero se llegó al límite', 'The agent wanted to pass this up, but the limit is reached'],
    timeout: ['El agente tardó demasiado', 'The agent took too long'], limit: ['Se llegó al límite de gasto del mes', 'The cost limit of the month is reached'], limit_month: ['Se llegó a la cantidad del mes para todos los agentes', 'The monthly amount for all agents is reached'], limit_day: ['Se llegó a las consultas de hoy con Claude Code', 'The questions for today with Claude Code are used up'],
    resting: ['La conexión descansa 15 minutos tras 5 fallos seguidos', 'The connection rests for 15 minutes after 5 failures in a row'], busy: ['Demasiadas consultas en una hora', 'Too many questions in one hour'],
    stopped: ['El agente se paró', 'The agent was stopped'], disabled: ['Ontagio desactivó el agente', 'Ontagio disabled the agent'], bad_answer: ['El agente respondió sin la forma acordada', 'The agent did not answer in the agreed form'],
    too_big: ['Demasiados datos para este modelo', 'Too much data for this model'], too_long: ['La respuesta era demasiado larga', 'The answer was too long'], error: ['El agente falló', 'The agent failed'], broken: ['Se cortó la conexión con el modelo', 'The connection to the model broke'],
    refused: ['El modelo rechazó la consulta', 'The model refused the question'], key_refused: ['La clave del modelo ya no vale', 'The key of the model no longer works'], key_lost: ['Hay que escribir otra vez la clave del modelo', 'The key of the model must be typed again'],
    no_connection: ['No hay conexión con el modelo', 'No connection to the model'], address_refused: ['La dirección del modelo no está permitida', 'The address of the model is not allowed'], private_address: ['La dirección del modelo es de una red privada', 'The address of the model is in a private network'],
    helper_off: ['Claude Code no está: el ayudante no está en marcha', 'Claude Code is not there: the helper is not running'], signed_out: ['Claude Code pide que inicies sesión en él', 'Claude Code asks you to sign in there'], quota: ['Se acabó el uso de tu plan de Claude por ahora', 'The use of your Claude plan is spent for now'],
    claude_missing: ['No se encuentra el programa claude', 'The program claude was not found'], claude_failed: ['Claude Code no dio una respuesta', 'Claude Code gave no answer'],
    http_401: ['La clave del modelo ya no vale', 'The key of the model no longer works'], http_403: ['La clave del modelo ya no vale', 'The key of the model no longer works'], http_429: ['El modelo tiene demasiadas consultas', 'The model has too many questions'],
  };
  const why = code => WHY[code] ? L(...WHY[code]) : L('El modelo no respondió bien', 'The model did not answer well') + ` (${esc(code)})`;
  const ERR = {
    limit_needed: ['Pon un límite al mes, mayor que cero', 'Set a monthly limit above zero'], consent_needed: ['Marca que estás de acuerdo con el envío', 'Tick that you agree to the sending'], bad_key: ['La clave no vale', 'The key does not work'],
    account_key: ['Eso es de una cuenta de Claude. Hace falta una clave de la API (sk-ant-api…). Nunca uses aquí tu cuenta.', 'That belongs to a Claude account. An API key is needed (sk-ant-api…). Never use your account here.'], model_unknown: ['No existe ese modelo en esa dirección', 'There is no such model at that address'],
    bad_url: ['Escribe la dirección así: https://ejemplo.com/v1', 'Write the address like https://example.com/v1'], https_needed: ['Fuera de tu red, la dirección debe empezar por https', 'Outside your network the address must start with https'],
    private_address: ['Es una dirección de tu propia red. Marca el permiso si es correcto.', 'This is an address of your own network. Tick the permission if that is right.'], address_refused: ['Esa dirección no está permitida: es de Ontagio o de este ordenador. Lee docs/laptop.md.', 'That address is not allowed: it belongs to Ontagio or to this computer. See docs/laptop.md.'],
    no_connection: ['No responde nadie en esa dirección', 'Nobody answers at that address'], timeout: ['Tardó demasiado en responder', 'It took too long to answer'], bad_price: ['Escribe los dos precios, o ninguno', 'Type both prices, or none'], only_demo: ['En la demostración no sale nada: usa el modelo simulado', 'Nothing leaves in the demo: use the simulated model'],
    too_many_connections: ['Ya hay 10 conexiones', 'There are 10 connections already'], name_needed: ['Escribe un nombre', 'Type a name'], too_many: ['Demasiados intentos. Espera un poco.', 'Too many attempts. Wait a little.'], bad_password: ['La contraseña no es correcta', 'The password is not right'],
    not_approved: ['Esta versión no está aprobada', 'This version is not approved'], no_connection_chosen: ['Elige antes un modelo', 'Choose a model first'], too_many_agents: ['Ya hay 20 agentes', 'There are 20 agents already'], already_installed: ['Ya lo tienes', 'You have it already'],
    agent_disabled: ['Ontagio desactivó este agente', 'Ontagio disabled this agent'], agent_stopped: ['El agente no está activo', 'The agent is not active'], not_an_update: ['No es una versión más nueva', 'It is not a newer version'], wait_a_little: ['Ya se está probando. Espera un poco.', 'It is being tried already. Wait a little.'],
    wrong_level: ['Este agente es de otro puesto', 'This agent is for another position'], not_tried: ['Pruébalo antes', 'Try it first'], reason_needed: ['Explícalo con al menos 10 letras', 'Explain it with at least 10 letters'],
    services_needed: ['Marca al menos un servicio', 'Tick at least one service'], bad_note: ['Esa nota no vale: 500 letras como mucho, y sin marcas ocultas', 'That note is not valid: at most 500 characters, and no hidden marks'], bad_rhythm: ['Eso no vale para este puesto', 'That does not fit this position'], no_open_case: ['No hay ningún caso abierto', 'No case is open'], bad_limit: ['Ese límite no vale', 'That limit is not valid'],
    asking_already: ['Ya hay una pregunta en marcha. Espera su respuesta.', 'A question is already running. Wait for its answer.'], bad_question: ['La pregunta admite 500 letras como mucho', 'The question can have at most 500 characters'], too_big: ['Son demasiados datos para una sola pregunta', 'That is too much data for one question'],
    consent_app: ['Marca que estás de acuerdo con el envío', 'Tick that you agree to the sending'], no_such_app: ['Esa app no existe', 'There is no such app'],
    pair_gone: ['Ese código ya no vale. Empieza otra vez en la terminal.', 'That code no longer works. Start again in the terminal.'],
    helper_off: ['Primero pon en marcha el ayudante de Claude Code', 'Start the helper of Claude Code first'],
    bad_link: ['Escribe el enlace así: https://github.com/persona/repositorio', 'Write the link like https://github.com/owner/repository'], repo_not_found: ['No existe, no es público, o le falta el archivo ontagio-agent.json', 'It does not exist, is not public, or has no file ontagio-agent.json'],
    github_down: ['GitHub no responde ahora', 'GitHub does not answer now'], already_submitted: ['Esa versión ya se ha enviado', 'That version was submitted already'],
    bad_title: ['El título necesita de 3 a 60 letras', 'The title needs 3 to 60 characters'], bad_wish: ['Cuéntalo con 10 a 2000 letras', 'Say it in 10 to 2000 characters'], writing_already: ['Ya se está escribiendo un agente. Espera un poco.', 'An agent is being written already. Wait a little.'], not_written: ['Este agente ya no se puede crear. Empieza otra vez.', 'This agent can no longer be made. Start again.'],
    bad_instructions: ['El nombre necesita de 3 a 60 letras y las instrucciones de 40 a 8000', 'The name needs 3 to 60 characters and the instructions 40 to 8000'],
  };
  const failed = e => { const t = ERR[e.message] || WHY[e.message]; return t ? toast(L(...t)) : fail(e); };
  const go = (promise, text) => promise.then(async r => { await kit.refresh(); if (text) toast(text); return r; }).catch(failed);
  const usd = n => `${(n / 1e6).toLocaleString(kit.lang() === 'en' ? 'en-GB' : 'es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 4})} USD`;
  const tokens = n => `${(n || 0).toLocaleString(kit.lang() === 'en' ? 'en-GB' : 'es-ES')} tokens`;
  const used = c => claudeCode(c) ? `${L('hoy', 'today')} ${lim().questions} / ${lim().questions_day}` : c.month_money !== null ? `${usd(c.money)} / ${usd(c.month_money)}` : `${tokens(c.tokens)} / ${tokens(c.month_tokens)}`;
  const full = c => c && (c.month_money !== null ? c.money >= c.month_money : c.tokens >= c.month_tokens);
  // The limits that hold for all agents together, and what is near or reached.
  const lim = () => s().limits, claudeCode = c => c?.kind === 'claude_code';
  const stopped = c => full(c) || c && (claudeCode(c) ? lim().warn.day === 100 : c.input_price && lim().warn.month === 100);
  const hour = t => new Date(t * 1000).toLocaleTimeString(kit.lang() === 'en' ? 'en-GB' : 'es-ES', {hour: '2-digit', minute: '2-digit'});
  function warnings() {
    if (!s().installs.length || state().user.role === 'analyst') return [];
    const x = lim(), go_on = L('Las alertas, las reglas, los correos y el plazo de 72 h siguen igual.', 'Alerts, rules, e-mails and the 72 h go on as always.'), out = [];
    if (x.warn.month === 100) out.push(`<b>${L('Los agentes de pago están parados: se llegó a la cantidad del mes', 'Paid agents have stopped: the monthly amount is reached')}</b> (${usd(x.month_money)}). ${go_on} ${L('Vuelven el mes que viene, o si subes la cantidad.', 'They come back next month, or if you raise the amount.')}`);
    if (x.warn.month === 80) out.push(`<b>${L('Los agentes han gastado más del 80 % de la cantidad del mes', 'The agents have used more than 80% of the monthly amount')}</b>: ${usd(x.money)} / ${usd(x.month_money)}.`);
    if (x.warn.day === 100) out.push(`<b>${L('Claude Code está parado por hoy: se usaron las consultas del día', 'Claude Code has stopped for today: the questions of the day are used up')}</b> (${x.questions_day}). ${go_on} ${L('Vuelve a las 00:00 UTC, o si subes el número.', 'It comes back at 00:00 UTC, or if you raise the number.')}`);
    if (x.warn.day === 80) out.push(`<b>${L('Claude Code ha usado más del 80 % de las consultas de hoy', 'Claude Code has used more than 80% of the questions for today')}</b>: ${x.questions} / ${x.questions_day}.`);
    for (const c of s().connections.filter(c => c.resting)) out.push(`<b>${esc(c.name)}</b>: ${L(`5 fallos seguidos. No se le pregunta nada hasta las ${hour(c.resting)}; las alertas las tiene una persona.`, `5 failures in a row. Nothing is asked until ${hour(c.resting)}; a person has the alerts.`)}`);
    return out;
  }
  const limits = () => { const x = lim(), row = (a, b) => frow(a, `<span class="mono">${b}</span>`); return `<div class="card" id="agLimits" style="margin-top:14px"><h3>${L('Límites de todos los agentes juntos', 'Limits for all agents together')}</h3>
    ${row(L('Gasto este mes, todas las conexiones de pago', 'Spent this month, all paid connections'), `${usd(x.money)} / ${usd(x.month_money)}`)}${row(L('Consultas de hoy con Claude Code', 'Questions today with Claude Code'), `${x.questions} / ${x.questions_day}`)}
    ${row(L('Alertas pasadas de nivel, última hora', 'Alerts passed up, last hour'), `${x.passed_hour} / ${x.passes_hour}`)}${row(L('Alertas pasadas de nivel, últimas 24 h', 'Alerts passed up, last 24 h'), `${x.passed_day} / ${x.passes_day}`)}
    <p class="cap">${L('Al llegar a un límite paran los agentes, nunca las alertas: siguen abiertas en su nivel y las tiene una persona.', 'At a limit the agents stop, never the alerts: they stay open on their level and a person has them.')}</p>${s().mine ? B('limits', 0, L('Cambiar', 'Change')) : ''}</div>`; };
  // What an agent does for this company, in words.
  const drafts = i => v(i.version_id).about?.tools.includes('draft');
  const jobs = i => [{L1: 'sort', AEPD: 'watch', LEAD: 'lead'}[v(i.version_id).level] || 'investigate', ...(drafts(i) && i.draft ? ['draft'] : [])].map(j => L(...JOB[j])).join(' · ');
  const where = i => { if (isPost(v(i.version_id).level)) return w(RHYTHM, i.rhythm).toLowerCase(); if (!i.services) return L('todos los servicios', 'all services'); const names = i.services.map(n => state().agents.find(a => a.id === n)?.name).filter(Boolean); return names.length ? names.map(esc).join(', ') : L('ningún servicio activo', 'no active service'); };
  const level = l => `<span class="pill2 badge-ok">${place(l)}</span>`;
  const own = x => x.repo.startsWith('own:'), by = x => own(x) ? L('tu empresa', 'your company') : esc(x.creator);
  const atWork = i => Object.values(s().assigned).includes(i.id);
  const stateOf = i => i.why === 'disabled' || v(i.version_id).state === 'disabled' ? 'disabled' : i.trial?.running ? 'testing' : i.state === 'paused' ? 'paused' : stopped(conn(i.connection_id)) ? 'full' : conn(i.connection_id)?.resting ? 'resting' : i.failing ? 'failing' : atWork(i) ? 'working' : i.tried_at ? 'active' : 'untried';
  // A stand-in becomes the real name again, only here on the page.
  const real = (text, names) => esc(text).replace(/\b(?:ADDRESS|SERVICE|PROGRAM|DISK)-\d{1,3}\b/g, m => names?.[m] ? `<b title="${m}">${esc(names[m])}</b>` : m);
  const B = (act, n, text, cls = 'ghost', more = '') => `<button type="button" class="btn ${cls} sm" data-ag="${act}" data-n="${n}" ${more}>${text}</button>`;
  const honest = () => L('Ontagio ha leído las instrucciones. Eso baja el riesgo, pero no garantiza que el agente sea bueno o seguro.', 'Ontagio read the instructions. That lowers the risk, but it is no guarantee that the agent is good or safe.');

  // --- one run
  const run = r => r.state === 'asked' ? `<p class="cap">${L('Esperando la respuesta…', 'Waiting for the answer…')}</p>` : r.state === 'failed' ? `<p class="warn">${why(r.error)}</p>` :
    `<div class="row" style="gap:6px;margin:6px 0">${pill(RESULT, r.result)}<span class="cap">${L('seguridad', 'confidence')}: ${w(SURE, r.confidence)} · ${L('prioridad', 'priority')}: ${w(SEV, r.priority)}${r.simulated ? ` · <b class="warn">${L('INVENTADO', 'INVENTED')}</b>` : ''}</span></div>
     <p style="margin:6px 0;white-space:pre-wrap">${real(r.reason, r.names)}</p>${frow(L('Siguiente paso', 'Next step'), real(r.next_step, r.names))}${lookedUp(r)}
     ${r.evidence.length ? `<details><summary>${L('En qué se basa', 'What it is based on')} (${r.evidence.length})</summary>${r.evidence.map(e => `<div class="frow"><span>${date(Date.parse(e.ts) / 1000)} · ${esc(e.kind)}</span><span class="mono">${real([e.service, e.from].filter(Boolean).join(' · '), r.names)}</span></div>`).join('')}</details>` : ''}`;
  // What it looked up. The names come from outside and only a person sees them; the model got the rest.
  const facts = x => { const k = x.known, out = [];
    if (x.app === 'shodan') out.push(`${L('puertos', 'ports')}: ${k.open_ports.join(', ') || L('ninguno', 'none')}`, `${L('fallos conocidos', 'known weaknesses')}: ${k.known_weaknesses}${k.newest_weaknesses.length ? ` (${k.newest_weaknesses.slice(0, 3).map(esc).join(', ')})` : ''}`, ...k.kind_of_machine.map(esc));
    else out.push(`${L('país', 'country')}: ${k.country === 'not given' ? L('no consta', 'not given') : esc(k.country)}`, ...(k.registered_since === 'not given' ? [] : [`${L('registrada en', 'registered in')} ${k.registered_since}`]), ...(k.large_hosting_or_cloud_company ? [L('empresa grande de alojamiento o nube', 'large hosting or cloud company')] : []));
    return out.join(' · ') + (x.shown.names?.length ? `<br><small class="mut">${x.shown.names.map(esc).join(' · ')}</small>` : ''); };
  const lookedUp = r => !r.looked_up?.length ? '' : `<div data-looked style="margin:8px 0"><small class="mut">${L('Buscó antes de responder', 'Looked up before answering')}</small>${r.looked_up.map(x => `<div class="frow" data-look="${x.app}"><span><b>${appName(x.app)}</b> · <span class="mono">${esc(x.address)}</span></span><span>${x.invented ? `<b class="warn">${L('INVENTADO', 'INVENTED')}</b> · ` : ''}${x.state === 'found' ? facts(x) : w(LOOK, x.state)}</span></div>`).join('')}</div>`;
  // What an agent in one of the two positions said: a summary and points, each with its alert or case.
  const said = (d, invented) => d.state === 'asked' ? `<p class="cap">${L('Esperando la respuesta…', 'Waiting for the answer…')}</p>` : d.state === 'failed' ? `<p class="warn">${why(d.error)}</p>` :
    `<p style="margin:6px 0;white-space:pre-wrap">${d.simulated ? `<b class="warn">${L('INVENTADO', 'INVENTED')}</b> · ` : ''}${real(d.answer.summary, d.names)}</p>${d.answer.points.length ? `<ul style="padding-left:18px;margin:6px 0">${d.answer.points.map(p => `<li style="margin:4px 0">${real(p.text, d.names)} ${p.ticket && !invented && state().tickets.some(t => t.number === p.ticket) ? `<button type="button" class="linkbtn" data-ticket="${p.ticket}">#${p.ticket}</button>` : p.ticket ? `#${p.ticket}` : p.case ? `<span class="faint">${L('caso', 'case')} #${p.case}</span>` : ''}</li>`).join('')}</ul>` : ''}`;
  // For the widgets: the last answer of this position and the button that asks again. n: of this case only.
  function position(l, n) {
    const p = duty(l), i = inst(s().assigned[l]), d = p.last.find(x => !n || x.case === n);
    return `${d ? `<div data-duty="${d.id}"><small class="mut">✦ ${esc(d.name)} · ${date(d.finished_at || d.asked_at)}${d.case ? ` · ${L('caso', 'case')} #${d.case}` : ''}</small>${said(d)}</div>` : i ? `<p class="cap">${L('El agente aún no ha contestado.', 'The agent has not answered yet.')}</p>` : ''}
      <div class="row" style="flex-wrap:wrap;margin-top:6px">${d?.text ? B('sentDuty', d.id, L('Ver qué se envió', 'See what was sent')) : ''}${i && s().mine && (l !== 'AEPD' || p.open) ? B('duty', l, L('Preguntar ahora', 'Ask now'), 'ghost', n ? `data-case="${n}"` : '') : ''}</div>`;
  }
  function ticket(t) {
    const list = s().runs[t.number] || [];
    if (!list.length) return '';
    return `<div class="note" id="agentBox" style="margin-top:14px">${list.map(r => `<div data-run="${r.id}"><b class="hl">✦ ${esc(v(r.version_id)?.name || '')}</b> ${level(r.level)} <span class="cap">${date(r.finished_at || r.asked_at)} · ${esc(r.model)}</span>${run(r)}
      ${r.text ? B('sent', r.id, L('Ver qué se envió', 'See what was sent')) : ''}</div>`).join('<hr style="border:0;border-top:1px solid var(--line);margin:10px 0">')}
      <p class="cap" style="margin:8px 0 0"><b>${L('Decide una persona.', 'A person decides.')}</b> ${L('El agente solo propone: no puede cerrar, bloquear, cambiar ni enviar nada.', 'The agent only suggests: it cannot close, block, change or send anything.')}</p></div>`;
  }

  // --- the page
  const results = list => list.map(r => { const x = s().samples.find(y => y.id === r.sample) || {title: [r.sample, r.sample], expect: []};
    return `<div class="note" style="margin:8px 0"><b>${esc(L(...x.title))}</b>${r.answer !== undefined ? said(r, true) : run(r)}${r.answer !== undefined ? (r.result ? `<p class="cap">${r.result === 'found' ? `✓ ${L('Vio lo importante', 'It saw what matters')}` : `<b class="warn">✗ ${L('No vio lo importante', 'It missed what matters')}</b>`}</p>` : '') : r.result ? `<p class="cap">${L('Se esperaba', 'Expected')}: ${x.expect.map(e => w(RESULT, e)).join(L(' o ', ' or '))} ${x.expect.includes(r.result) ? '✓' : `<b class="warn">✗ ${L('distinto', 'different')}</b>`}</p>` : ''}${r.text ? B(r.answer !== undefined ? 'sentDuty' : 'sent', r.id, L('Ver qué se envió', 'See what was sent')) : ''}</div>`; }).join('');
  const samples = i => { const list = s().tries[i.id] || []; return list.length ? `<details ${atWork(i) ? '' : 'open'} data-tries="${i.id}"><summary>${L('Resultados de la prueba', 'Results of the trial')} (${list.length})</summary>${results(list)}</details>` : ''; };
  const sampleCount = i => s().samples.filter(x => x.levels.includes(v(i.version_id).level)).length;
  // Where its trial is: running, stopped with a reason, or passed.
  const trialNote = i => !i.trial ? '' : i.trial.running ? `<div class="note" data-trial="running" style="margin:8px 0"><b>${L(`En prueba: ${i.trial.done} de ${sampleCount(i)} ejemplos contestados.`, `Being tested: ${i.trial.done} of ${sampleCount(i)} samples answered.`)}</b> ${L('Cada respuesta puede tardar hasta un minuto. No hace falta hacer nada.', 'Each answer may take up to a minute. There is nothing to do.')}</div>`
    : i.trial.error ? `<div class="note amber" data-trial="stopped" style="margin:8px 0"><b>${L('La prueba no pasó', 'The test did not pass')}:</b> ${why(i.trial.error)}.</div>` : i.tried_at ? `<p class="cap" data-trial="passed">✓ ${L('Prueba pasada', 'Test passed')}${atWork(i) ? ` · ${L('ya trabaja', 'it is at work')}` : ''}</p>` : '';
  // One click from new to working, if nobody else's agent has the place.
  const tryButtons = i => !s().mine || i.state !== 'active' || !conn(i.connection_id) || ['disabled', 'testing'].includes(stateOf(i)) ? '' :
    (i.tried_at || s().assigned[v(i.version_id).level] ? '' : B('start', i.id, L('Probar y poner a trabajar', 'Test and put to work'), '')) + B('try', i.id, i.tried_at ? L('Probar otra vez', 'Test again') : L('Solo probar', 'Only test'));
  function card(i) {
    const x = v(i.version_id), c = conn(i.connection_id), st = stateOf(i), mine = s().mine;
    return `<div class="card" data-install="${i.id}" style="margin-top:12px"><div class="row" style="justify-content:space-between;flex-wrap:wrap"><h3 style="margin:0">${esc(x.name)} ${level(x.level)}</h3>${pill(STATE, st)}</div>
      <p class="cap">${L('De', 'By')} ${by(x)} · v${esc(x.version)} · ${L('modelo', 'model')}: ${c ? `${esc(c.name)} (${esc(c.model)})` : `<b class="warn">${L('ninguno', 'none')}</b>`}</p>
      <p class="cap" data-jobs>${L('Qué hace', 'What it does')}: <b>${jobs(i)}</b> · ${where(i)}${i.note ? ` · ${L('con nota', 'with a note')}` : ''}${i.apps.length ? ` · Apps: ${i.apps.map(appName).join(', ')}` : ''}</p>
      ${st === 'disabled' ? `<div class="note amber">${L('Ontagio desactivó este agente. Sus alertas las tiene una persona.', 'Ontagio disabled this agent. A person has its alerts.')} <b>${esc(x.note)}</b></div>` : ''}${st === 'failing' ? `<div class="note amber">${why(i.failing)}. ${isPost(x.level) ? L('Lo mira una persona.', 'A person looks at it.') : L('Las alertas llegan a una persona.', 'The alerts reach a person.')}</div>` : ''}
      ${i.update && st !== 'disabled' ? `<div class="note" style="margin:8px 0">${L(`Hay una versión nueva, v${esc(v(i.update).version)}. No cambia nada hasta que la aceptes.`, `There is a new version, v${esc(v(i.update).version)}. Nothing changes until you accept it.`)} ${mine ? B('about', i.update, L('Ver y aceptar', 'See and accept'), '', `data-install="${i.id}"`) : ''}</div>` : ''}
      ${trialNote(i)}${mine ? `<div class="row" style="flex-wrap:wrap;margin-top:8px">${tryButtons(i)}${i.tried_at && st !== 'disabled' && i.state === 'active' && !atWork(i) ? B('assign', i.id, isPost(x.level) ? L(`Darle el puesto: ${place(x.level)}`, `Give it the position: ${place(x.level)}`) : L(`Darle el nivel ${x.level}`, `Give it level ${x.level}`), '') : ''}
        ${i.state === 'active' ? B('pause', i.id, L('Pausar', 'Pause')) : st === 'disabled' ? '' : B('resume', i.id, L('Seguir', 'Resume'))}${st === 'disabled' ? '' : B('settings', i.id, L('Ajustes', 'Settings'))}${canApps(i) ? B('apps', i.id, 'Apps') : ''}${B('model', i.id, L('Cambiar modelo', 'Change model'))}${B('about', i.version_id, L('Detalles', 'Details'))}${own(x) ? '' : B('report', i.id, L('Avisar de un problema', 'Report a problem'))}${B('remove', i.id, L('Quitar', 'Remove'))}</div>` : ''}${samples(i)}</div>`;
  }
  const connections = () => `<div class="card scroll" id="agModels" style="margin-top:14px"><h3>${L('Modelos de IA conectados', 'Connected AI models')}</h3>
    ${s().connections.length ? `<table><thead><tr><th>${L('Nombre', 'Name')}</th><th>${L('Modelo', 'Model')}</th><th>${L('A dónde van los datos', 'Where the data goes')}</th><th>${L('Gastado este mes / límite', 'Used this month / limit')}</th><th></th></tr></thead><tbody>${s().connections.map(c =>
      `<tr><td>${esc(c.name)}</td><td class="mono">${esc(c.model)}</td><td class="mono">${esc(c.consent_to)}${claudeCode(c) ? ` → Anthropic<br>${c.helper_on ? `<span class="pill2 badge-ok">● ${L('ayudante en marcha', 'helper running')}</span>` : `<span class="pill2 badge-warn">● ${L('ayudante parado', 'helper stopped')}</span>`}` : ''}${c.has_key ? ` <span class="faint">${L('con clave', 'with key')}</span>` : ''}</td><td class="mono ${full(c) ? 'warn' : ''}">${used(c)}</td><td class="row">${s().mine ? (claudeCode(c) ? B('connect', 'claude_code', L('Conectar otra vez', 'Connect again')) : B('limit', c.id, L('Límite', 'Limit'))) + B('unplug', c.id, L('Quitar', 'Remove')) : ''}</td></tr>`).join('')}</tbody></table>
      <p class="cap">${L('Es una cuenta aproximada hecha aquí, con los precios que Ontagio conoce. Pon también un límite en la página del proveedor.', 'This is an estimate made here, with the prices that Ontagio knows. Set a limit on the page of the provider too.')}</p>` : empty(L('Ninguno. Sin modelo, todo lo hacen personas.', 'None. Without a model people do everything.'))}
    ${s().mine && !s().demo ? `<div class="row" style="flex-wrap:wrap;margin-top:10px">${B('connect', 'claude_code', L('Claude Code, con tu propia sesión (experimental)', 'Claude Code, with your own sign-in (experimental)'), '')}${B('connect', 'anthropic', L('Claude, con tu clave de API', 'Claude, with your API key'), '')}${B('connect', 'openai', L('Modelo propio o local', 'Own or local model'))}</div>` : s().demo ? `<p class="cap">${L('En la demostración, las respuestas son inventadas y no sale nada.', 'In the demo the answers are invented and nothing leaves.')}</p>` : ''}
    <div class="note" style="margin-top:12px"><b>${L('¿Quieres investigar tú, con tu Claude u otra IA?', 'Do you want to investigate yourself, with your Claude or another AI?')}</b> ${L('Conéctala por MCP con una clave de solo lectura. Tú preguntas cada vez: no es un trabajo automático de L1.', 'Connect it through MCP with a read-only key. You ask each time: this is not automatic L1 work.')} <button type="button" class="linkbtn" data-ag="mcp">${L('Ir a MCP', 'Go to MCP')}</button></div></div>`;
  const catalog = () => { const have = new Set(s().installs.map(i => v(i.version_id).definition_id)); return `<div class="card scroll" id="agCatalog" style="margin-top:14px"><h3>${L('Catálogo', 'Catalog')}</h3><p class="cap">${L('Solo agentes aprobados.', 'Approved agents only.')} ${honest()}</p>
    ${s().catalog.map(n => v(n)).map(x => `<div class="frow" data-version="${x.id}"><span><b>${esc(x.name)}</b> ${level(x.level)} v${esc(x.version)} · ${esc(x.creator)}</span><span>${have.has(x.definition_id) ? `<span class="faint">${L('ya lo tienes', 'you have it')}</span> ` : ''}${B('about', x.id, L('Ver', 'See'))}</span></div>`).join('') || empty(L('Vacío.', 'Empty.'))}
    ${s().mine ? `<details style="margin-top:12px" id="agOffer"><summary>${L('Ofrecer un agente mío', 'Offer an agent of mine')}</summary><form id="agOfferForm" style="margin-top:8px"><p class="cap">${L('Un agente es un archivo de ajustes en un repositorio público de GitHub, nunca un programa. El formato está en docs/agents.md. Al enviarlo, su nombre, creador y texto los puede leer todo el mundo cuando se apruebe.', 'An agent is a settings file in a public GitHub repository, never a program. The format is in docs/agents.md. Once approved, everybody can read its name, creator and text.')}</p>
      ${F('agLink', L('Enlace de GitHub', 'GitHub link'), 'url', 'maxlength="300" placeholder="https://github.com/…"')}<button class="btn sm">${L('Enviar a revisión', 'Send for review')}</button></form></details>` : ''}
    ${s().submitted.length ? `<h3 style="margin-top:14px">${L('Enviados por tu empresa', 'Submitted by your company')}</h3>${s().submitted.map(n => v(n)).map(x => `<div class="frow"><span class="mono">${esc(x.repo)} <span class="faint">${esc(x.commit.slice(0, 10))}</span> ${x.version ? 'v' + esc(x.version) : ''}</span><span>${pill(REVIEW, x.state)}</span></div>${x.note ? `<p class="cap warn">${esc(x.note)}</p>` : ''}`).join('')}` : ''}</div>`; };
  const page = () => `<div class="note">${L('Un agente mira las alertas, los casos abiertos o todo el trabajo, y propone qué hacer. <b>No puede cerrar, bloquear, cambiar ni enviar nada</b>, y si falla o duda la alerta llega a una persona. Todo funciona también sin agentes.', 'An agent looks at alerts, at open cases or at all the work, and suggests what to do. <b>It cannot close, block, change or send anything</b>, and if it fails or is unsure the alert reaches a person. Everything works without agents too.')}</div>
    ${maker()}${s().installs.map(card).join('') || `<div class="card" style="margin-top:12px">${empty(s().connections.length ? L('Aún no tienes agentes. Elige uno del catálogo.', 'You have no agents yet. Choose one from the catalog.') : L('Primero conecta un modelo y después elige un agente del catálogo.', 'First connect a model, then choose an agent from the catalog.'))}</div>`}${limits()}${connections()}${catalog()}`;

  // --- an agent in the person's own words (builder.py): wish -> what it can and cannot do -> the text, to change -> made and tried
  const FITS = {yes: ['Se puede hacer entero', 'All of it can be done', 'badge-ok'], partly: ['Se puede hacer en parte', 'Part of it can be done', 'badge-warn'], no: ['Esto no lo puede hacer un agente', 'An agent cannot do this', 'badge-warn']};
  const POST = {L1: ['L1 · Primera mirada: ordena las alertas nuevas', 'L1 · First look: sorts the new alerts'], L2: ['L2 · Investiga: une los hechos y busca la causa', 'L2 · Investigates: connects the facts and finds the cause'], L3: ['L3 · Casos graves: hasta dónde llegó y cómo pararlo', 'L3 · Serious cases: how far it went and how to stop it'],
    AEPD: ['Cumplimiento / AEPD · Vigila los casos, las 72 h y los datos que faltan', 'Compliance / AEPD · Watches the cases, the 72 h and the missing facts'], LEAD: ['Responsable del SOC · Resume todo el trabajo y qué hay que decidir', 'SOC manager · Sums up all the work and what must be decided']};
  const last = () => state().builder?.last;
  const maker = () => !s().mine ? '' : `<div class="card" id="agMaker" style="margin-top:12px"><h3>✦ ${L('Crea tu propio agente', 'Make your own agent')}</h3><p class="cap">${L('Ponle un título, elige el puesto y di con tus palabras qué quieres. Tu modelo lo crea, se prueba, y te dice qué puede y qué no puede hacer. Tú decides si lo aceptas.', 'Give it a title, choose the position and say in your own words what you want. Your model makes it, it is tested, and you are told what it can and cannot do. You decide whether to accept it.')}</p>
    <div class="row" style="flex-wrap:wrap">${B('build', '', L('Crear mi agente', 'Make my agent'), '')}${last() ? B('buildOpen', last().id, last().state === 'asked' ? L('Se está escribiendo…', 'Being written…') : L('Ver el que ya está escrito', 'See the one that is written')) : ''}</div></div>`;
  let built, wished = {};          // what the model wrote; what the person asked for
  const TITLE = () => L('Crear mi agente', 'Make my agent');
  function build(old = {}) {
    const list = s().connections;
    if (!list.length) return dialog(TITLE(), `<p>${L('Hace falta un modelo que lo escriba. Conecta primero tu Claude Code u otro modelo.', 'A model is needed to write it. First connect your Claude Code or another model.')}</p><div class="row">${B('connect', 'claude_code', L('Conectar Claude Code', 'Connect Claude Code'), '')}${B('models', '', L('Otro modelo', 'Another model'))}</div>`);
    dialog(TITLE(), `<form id="agBuild">${F('agTitle', L('Título', 'Title'), 'text', `minlength="3" maxlength="60" value="${esc(old.title || '')}" placeholder="${L('Por ejemplo: Guardia de noche', 'For example: Night guard')}"`)}
      <div class="field"><label for="agPost">${L('Puesto', 'Position')}</label><select id="agPost">${Object.keys(POST).map(l => `<option value="${l}" ${l === old.level ? 'selected' : ''}>${w(POST, l)}</option>`).join('')}</select></div>
      <div class="field"><label for="agWish">${L('¿Qué quieres que haga?', 'What do you want it to do?')}</label><textarea id="agWish" minlength="10" maxlength="2000" rows="6" required placeholder="${L('Por ejemplo: vigila sobre todo los accesos de noche. Si alguien entra después de varios fallos, dime cómo pararlo.', 'For example: watch sign-ins at night above all. If somebody gets in after several failures, tell me how to stop it.')}">${esc(old.wish || '')}</textarea>
        <p class="cap">${L('Se envía al modelo tal como lo escribes: no pongas nombres, contraseñas ni datos personales.', 'It goes to the model as you write it: put no names, passwords or personal data in it.')}</p></div>
      <div class="field" ${list.length > 1 ? '' : 'hidden'}><label for="agConn">${L('Con qué modelo', 'With which model')}</label><select id="agConn">${list.map(c => `<option value="${c.id}" ${c.id === old.connection ? 'selected' : ''}>${esc(c.name)} · ${esc(c.model)}</option>`).join('')}</select></div>
      <button class="btn">${L('Crear y probar', 'Make and test')}</button><p class="cap">${L('Son unas 4 consultas a tu modelo: una para escribirlo y las demás para probarlo. No trabaja hasta que lo aceptes.', 'This is about 4 questions to your model: one to write it, the others to test it. It does no work until you accept it.')}</p></form>`);
  }
  const points = (title, l, mark) => l.length ? `<b style="display:block;margin-top:12px">${title}</b><ul style="list-style:none;padding:0;margin:6px 0">${l.map(x => `<li style="margin:4px 0">${mark} ${esc(x)}</li>`).join('')}</ul>` : '';
  const can = b => points(L('Qué puede hacer', 'What it can do'), b.answer.does, '✓') + points(L(`Qué no puede hacer en ${place(b.level)}`, `What it cannot do as ${place(b.level)}`), b.answer.cannot, '✗');
  const again = () => B('buildAgain', '', L('Cambiar lo que pedí', 'Change what I asked for'));
  // go_on: straight on to the test, if nothing has to be asked first.
  function written(b, go_on) {
    built = b;
    const a = b.answer; wished = {title: a?.name || wished.title, level: b.level, wish: b.wish, connection: b.connection};
    if (b.state === 'asked') return dialog(TITLE(), `<div id="agWaiting" data-n="${b.id}"><p><b>${L('1 de 2 · Tu modelo está escribiendo el agente…', '1 of 2 · Your model is writing the agent…')}</b></p><p class="cap">${L('Puede tardar hasta tres minutos. Si cierras esta ventana, lo encontrarás en «Modelo y gasto».', 'It may take up to three minutes. If you close this window, you will find it under “Model and cost”.')}</p></div>`);
    if (b.state === 'failed') return dialog(TITLE(), `<p class="warn" id="agFailed">${why(b.error)}</p>${again()}`);
    if (b.state !== 'answered' || !a) return toast(L(...ERR.not_written));
    const other = a.best_level !== b.level;
    if (go_on && a.fits !== 'no' && !other) return test(a.name, a.instructions);
    dialog(TITLE(), `<div id="agWritten"><div class="row" style="gap:6px">${pill(FITS, a.fits)} ${level(b.level)}</div>${can(b)}
      ${other ? `<div class="note amber" style="margin:12px 0"><b>${L(`Encaja mejor en ${place(a.best_level)}.`, `It fits ${place(a.best_level)} better.`)}</b> ${esc(a.level_reason)}</div>` : ''}
      <div class="row" style="flex-wrap:wrap;margin-top:12px">${other ? B('buildLevel', a.best_level, L(`Crearlo para ${place(a.best_level)}`, `Make it for ${place(a.best_level)}`), '') : ''}${a.fits === 'no' ? '' : B('buildTest', '', other ? L(`Seguir con ${place(b.level)} y probar`, `Keep ${place(b.level)} and test`) : L('Probar', 'Test it'), other ? 'ghost' : '')}${again()}</div></div>`);
  }
  let asking;
  // Looks until the model has written; only while the window is open.
  const waitFor = n => { clearTimeout(asking); asking = setTimeout(async () => {
    if (!$(`#agWaiting[data-n="${n}"]`)) return;
    let b; try { b = await api('ai/builds/' + n); } catch { return waitFor(n); }
    if (!$(`#agWaiting[data-n="${n}"]`)) return;
    if (b.state === 'asked') return waitFor(n);
    written(b, true); kit.refresh().catch(() => {});
  }, 1500); };
  const openBuild = (n, go_on) => api('ai/builds/' + n).then(b => { written(b, go_on); if (b.state === 'asked') waitFor(b.id); }).catch(failed);
  const ask = body => { wished = body; return go(api('ai/builds', body)).then(r => r && openBuild(r.id, true)); };

  // --- "Ask AI" on a widget: one press is one question about what it shows. The answer only explains and suggests.
  let about_ = {id: '', name: ''}, asked;
  const canAsk = id => s().mine && state().user.role === 'customer' && state().asks.widgets.includes(id);
  const askedHtml = x => !x ? '' : `<div class="note" id="agAnswer" data-n="${x.id}" data-state="${x.state}" style="margin-top:14px"><small class="mut">✦ ${esc(x.model)} · ${date(x.finished_at || x.asked_at)}</small>${x.question ? `<p class="cap">«${esc(x.question)}»</p>` : ''}${said(x)}${x.text ? B('sentAsk', x.id, L('Ver qué se envió', 'See what was sent')) : ''}</div>`;
  function askAbout(id, name) {
    clearTimeout(asked); about_ = {id, name};
    const l = s().connections, last = state().asks.last[id];
    if (!l.length) return dialog(`✦ ${esc(name)}`, `<p>${L('Para preguntar hace falta un modelo de IA conectado.', 'To ask, an AI model must be connected.')}</p>${B('models', 0, L('Conectar un modelo', 'Connect a model'), '')}`);
    dialog(`✦ ${esc(name)}`, `<form id="agAsk"><div class="field"><label for="agQuestion">${L('¿Qué quieres saber? (opcional)', 'What do you want to know? (optional)')}</label><textarea id="agQuestion" maxlength="500" rows="2" placeholder="${L('Vacío: explica qué se ve, qué es raro, por qué y qué hacer.', 'Empty: it explains what is shown, what is unusual, why, and what to do.')}"></textarea></div>
      ${l.length > 1 ? `<div class="field"><label for="agAskConn">${L('Modelo', 'Model')}</label><select id="agAskConn">${l.map(c => `<option value="${c.id}">${esc(c.name)} · ${esc(c.model)}</option>`).join('')}</select></div>` : `<input type="hidden" id="agAskConn" value="${l[0].id}">`}
      <button class="btn sm">✦ ${L('Preguntar', 'Ask')}</button><p class="cap">${L('Es una consulta a tu modelo y cuenta para tus límites. Los nombres y direcciones de tus datos van con sustitutos; tu pregunta va tal como la escribes.', 'This is one question to your model and counts towards your limits. Names and addresses in your data go as stand-ins; your question goes as you write it.')}</p></form>
      <div id="agAsked" aria-live="polite">${askedHtml(last)}</div><p class="cap">${L('La IA puede equivocarse. Solo propone: no cambia nada.', 'AI can be wrong. It only suggests: it changes nothing.')}</p>`);
    if (last?.state === 'asked') waitAsk(last.id);
  }
  function waitAsk(n) {
    clearTimeout(asked);
    asked = setTimeout(async () => {
      const here = () => $(`#agAnswer[data-n="${n}"]`);
      if (!here()) return;
      let x; try { x = await api('ai/asks/' + n); } catch { return waitAsk(n); }
      if (!here()) return;
      if (x.state === 'asked') return waitAsk(n);
      $('#agAsked').innerHTML = askedHtml(x); kit.refresh().catch(() => {});
    }, 1500);
  }
  const askNow = () => { const id = about_.id; return go(api('ai/asks', {widget: id, connection: +$('#agAskConn').value, question: $('#agQuestion').value.trim()})).then(r => {
    if (!r || about_.id !== id || !$('#agAsked')) return;
    const x = state().asks.last[id]; $('#agAsked').innerHTML = askedHtml(x); if (x?.state === 'asked') waitAsk(x.id); }); };

  // --- its test, and then the question: accept it or not. Until somebody accepts, it has no level and sees no alert.
  let trial;
  const test = (name, instructions, instead) => go(api('ai/builds/' + built.id, {name, instructions, ...(instead ? {instead} : {})})).then(async r => {
    if (!r) return;
    built.answer.name = name; built.answer.instructions = instructions;
    trial = {n: r.install, after: 0, quiet: 0, seen: -1, stopped: !r.trying}; await kit.refresh().catch(() => {}); showTrial(); if (r.trying) watchTrial();
  });
  function trialNow() {
    const i = inst(trial.n), all = i ? s().samples.filter(x => x.levels.includes(v(i.version_id).level)).length : 0, list = (s().tries[trial.n] || []).filter(r => r.id > trial.after), ended = list.filter(r => r.state !== 'asked');
    const right = ended.filter(r => s().samples.find(x => x.id === r.sample)?.expect.includes(r.result)).length;
    return {i, all, ended, right, passed: !!i?.tried_at && ended.length >= all, over: !i || i.trial && !i.trial.running || i.tried_at && ended.length >= all || trial.stopped || ended.length >= all && ended.some(r => r.state === 'failed')};
  }
  function showTrial() {
    const t = trialNow(), l = built.level, now = s().assigned[l] && inst(s().assigned[l]);
    if (!t.i) return closeDialog();
    if (!t.over) return dialog(TITLE(), `<div id="agTrial" data-n="${trial.n}"><p><b>${L(`2 de 2 · Probando «${esc(built.answer.name)}» con ejemplos: ${t.ended.length} de ${t.all}`, `2 of 2 · Testing “${esc(built.answer.name)}” on samples: ${t.ended.length} of ${t.all}`)}</b></p><p class="cap">${L('Puede tardar unos minutos. Aún no trabaja: solo ve ejemplos inventados.', 'This may take a few minutes. It does no work yet: it sees invented samples only.')}</p></div>`);
    dialog(`${esc(built.answer.name)} ${level(l)}`, `<div id="agTrial" data-n="${trial.n}" data-over><div class="row" style="gap:6px">${t.passed ? `<span class="pill2 badge-ok">● ${L('Prueba pasada', 'Test passed')}</span>` : `<span class="pill2 badge-warn">● ${L('La prueba no terminó bien', 'The test did not pass')}</span>`} ${pill(FITS, built.answer.fits)}</div>
      ${t.passed ? `<p class="cap">${L(`Contestó bien formados los ${t.all} ejemplos; en ${t.right} dijo lo que se esperaba.`, `It answered all ${t.all} samples in the right form; in ${t.right} it said what was expected.`)}</p>` : `<p class="warn">${t.i.trial?.error ? why(t.i.trial.error) : t.ended.filter(r => r.state === 'failed').map(r => why(r.error))[0] || L('No llegaron todas las respuestas. Mira si el modelo está conectado y si queda límite.', 'Not all answers arrived. Check that the model is connected and that its limit is not used up.')}</p>`}
      ${can(built)}${t.ended.length ? `<details style="margin-top:10px"><summary>${L('Ver sus respuestas en la prueba', 'See its answers in the test')} (${t.ended.length})</summary>${results(t.ended)}</details>` : ''}
      <details style="margin-top:10px"><summary>${L('Ver o cambiar su texto', 'See or change its text')}</summary><form id="agMake" style="margin-top:8px">${F('agMyName', L('Título', 'Title'), 'text', `minlength="3" maxlength="60" value="${esc(built.answer.name)}"`)}<div class="field"><label for="agText">${L('Sus instrucciones', 'Its instructions')}</label><textarea id="agText" minlength="40" maxlength="8000" rows="10" required>${esc(built.answer.instructions)}</textarea></div>
        <p class="cap">${L('Escribas lo que escribas, solo puede proponer: nunca cierra, bloquea ni envía nada.', 'Whatever you write, it can only suggest: it never closes, blocks or sends anything.')}</p><button class="btn ghost sm">${L('Guardar y probar otra vez', 'Save and test again')}</button></form></details>
      ${t.passed ? `<div class="note" style="margin-top:14px"><b>${L(`¿Lo aceptas para ${place(l)}?`, `Do you accept it for ${place(l)}?`)}</b><p class="cap" style="margin:6px 0 0">${isPost(l) ? L('Mirará una vez al día y propondrá qué hacer; en Ajustes puedes cambiar cada cuánto. Lo de la lista ✗ lo sigue haciendo una persona.', 'It will look once a day and suggest what to do; under Settings you can change how often. What is on the ✗ list is still done by a person.') : L(`Mirará las alertas de ${l} y propondrá qué hacer. Lo de la lista ✗ lo sigue haciendo una persona.`, `It will look at the alerts of ${l} and suggest what to do. What is on the ✗ list is still done by a person.`)}${now ? ' ' + L(`Sustituye a «${esc(v(now.version_id).name)}».`, `It takes the place of “${esc(v(now.version_id).name)}”.`) : ''}</p></div>` : ''}
      <div class="row" style="flex-wrap:wrap;margin-top:12px">${t.passed ? B('accept', trial.n, L('Aceptar', 'Accept'), '') : B('retest', trial.n, L('Probar otra vez', 'Test again'), '')}${B('discard', trial.n, L('No, descartar', 'No, discard'))}</div></div>`);
  }
  const watchTrial = () => { clearTimeout(asking); asking = setTimeout(async () => {
    const open = () => $(`#agTrial[data-n="${trial.n}"]:not([data-over])`);
    if (!open()) return;
    try { await kit.refresh(); } catch { return watchTrial(); }
    if (!open()) return;
    const t = trialNow();
    if (t.ended.length !== trial.seen) { trial.seen = t.ended.length; trial.quiet = 0; } else if (++trial.quiet > 120) trial.stopped = true;          // three minutes without a new answer
    if (trial.stopped || t.over || !trial.quiet) showTrial();
    if (!trial.stopped && !t.over) watchTrial();
  }, 1500); };

  // --- windows
  function about(n, install) {
    const x = v(n), a = x.about, options = s().connections.map(c => `<option value="${c.id}">${esc(c.name)} · ${esc(c.model)}</option>`).join(''), up = install && inst(install), has = s().installs.some(i => v(i.version_id).definition_id === x.definition_id);
    dialog(`${esc(x.name)} ${level(x.level)}`, `${frow(L('Creador', 'Creator'), by(x))}${frow(L('Versión', 'Version'), 'v' + esc(x.version))}${frow(L('Origen', 'Source'), own(x) ? L('hecho por ti; solo lo ve tu empresa', 'made by you; only your company sees it') : x.repo.startsWith('ours:') ? L('viene con Ontagio', 'comes with Ontagio') : `<span class="mono">github.com/${esc(x.repo)}</span>`)}${frow('Commit', `<span class="mono" style="word-break:break-all">${esc(x.commit)}</span>`)}
      ${own(x) ? '' : frow(L('Revisado', 'Reviewed'), date(x.reviewed_at))}${frow(L('Necesita un modelo', 'Needs a model'), `${w(SIZE, a.model.size)}, ${tokens(a.model.context)}`)}
      <b style="display:block;margin-top:12px">${L('Qué puede ver', 'What it may see')}</b><ul class="cap" style="padding-left:18px">${a.tools.map(t => `<li>${w(TOOL, t)}</li>`).join('')}</ul><p class="cap">${L('Direcciones y nombres salen con sustitutos (ADDRESS-1). Las líneas de log no salen nunca.', 'Addresses and names leave as stand-ins (ADDRESS-1). Lines of logs never leave.')}</p>
      <details><summary>${L('Sus instrucciones, completas', 'Its instructions, in full')}</summary><pre class="code" style="white-space:pre-wrap">${esc(a.instructions)}</pre></details><div class="note amber" style="margin:12px 0">${own(x) ? L('Nadie de Ontagio ha leído este agente. Pruébalo y mira sus respuestas.', 'Nobody at Ontagio has read this agent. Try it and look at its answers.') : honest()}</div>
      ${!s().mine ? '' : up ? B('update', install, L('Aceptar esta versión', 'Accept this version'), '', `data-version="${n}"`) + `<p class="cap">${L('Después hay que probarla otra vez. Mientras tanto, trabaja una persona.', 'It must be tried again afterwards. Until then a person works.')}</p>` : x.state !== 'approved' || has ? '' : options ?
      `<form id="agInstall" data-version="${n}"><div class="field"><label for="agConn">${L('Con qué modelo', 'With which model')}</label><select id="agConn">${options}</select></div><button class="btn sm">${L('Añadir', 'Add')}</button></form>` : `<p class="warn">${L('Primero conecta un modelo.', 'Connect a model first.')}</p>`}`);
  }
  const claudePrice = m => s().claude.find(c => c.model === m);
  const target = kind => { if (kind === 'anthropic') return 'api.anthropic.com'; try { const u = new URL($('#agUrl').value); return u.hostname + (u.port ? ':' + u.port : ''); } catch { return ''; } };
  function consent() {
    const kind = $('#agConnect').dataset.kind;
    if (kind === 'claude_code') return;
    const to = target(kind), money = kind === 'anthropic' || $('#agIn').value !== '';
    $('#agTo').textContent = to || '…'; $('#agUnit').textContent = money ? 'USD' : 'tokens'; $('#agLimit').step = money ? '0.01' : '1';
    if (kind === 'anthropic') { const p = claudePrice($('#agModel').value); $('#agPrice').textContent = L(`Precio: ${p.input / 1e6} USD por millón de tokens que entran, ${p.output / 1e6} USD por millón que salen (leído el ${s().price_checked}).`, `Price: ${p.input / 1e6} USD per million tokens in, ${p.output / 1e6} USD per million out (read on ${s().price_checked}).`); }
    if ($('#agYes').dataset.to !== to) { $('#agYes').checked = false; $('#agYes').dataset.to = to; }            // another place needs another yes
  }
  const copyButton = id => B('copy', id, L('Copiar', 'Copy'));
  // One command on the person's side opens this page with a code (#claude=…); the yes here gives that helper its key. The page never sees the key, and nothing of the Claude login is ever typed here.
  const connectClaudeCode = () => dialog(L('Claude Code, con tu propia sesión (experimental)', 'Claude Code, with your own sign-in (experimental)'), `<div class="note amber">${L('Experimental. Usa tu propio plan de Claude, con sus límites y condiciones. Anthropic no ha confirmado que lo permita y podría limitarlo. La vía recomendada es una clave de API o un modelo local.', 'Experimental. It uses your own Claude plan, with its limits and terms. Anthropic has not confirmed that it allows this, and may restrict it. The recommended way is an API key or a local model.')}</div><p>${L('En este ordenador, con tu usuario normal (sin sudo), abre la terminal y pega esto:', 'On this computer, as your normal user (no sudo), open the terminal and paste this:')}</p>
    <pre class="code mono" id="agHelperCmd" style="white-space:pre-wrap;word-break:break-all">python3 -B ${esc(s().helper_program)} connect</pre>${copyButton('agHelperCmd')}
    <p class="cap" style="margin-top:12px">${L('Se abre el navegador: si hace falta, inicias sesión en Claude, y luego pulsas «Permitir» aquí. Nada más. Después arranca solo con tu ordenador.', 'Your browser opens: you sign in to Claude if needed, and then press “Allow” here. That is all. Afterwards it starts by itself with your computer.')}</p>`);
  function pair(code) {
    if (!s().mine || s().demo) return toast(L('Solo el cliente puede permitirlo', 'Only the customer can allow this'));
    const old = s().connections.filter(claudeCode), first = !old.length;
    dialog(L('¿Conectar Claude Code?', 'Connect Claude Code?'), `<form id="agPair" data-code="${esc(code)}"><p>${L('Tu terminal debe mostrar este mismo código:', 'Your terminal must show this same code:')}</p>
      <div class="mono" id="agPairCode" style="font-size:32px;font-weight:700;text-align:center;color:var(--teal);letter-spacing:.08em;margin:8px 0 14px">${esc(code.slice(0, 4))}-${esc(code.slice(4))}</div>
      ${first ? `<div class="field"><label for="agModel">${L('Modelo', 'Model')}</label><select id="agModel">${s().claude.map(c => `<option>${c.model}</option>`).join('')}</select></div>
      <p class="cap">${L(`Tu sesión se queda en Claude Code: Ontagio no la pide, no la ve y no la guarda. Cuenta para tu plan de Claude, no en dinero aquí: como mucho ${lim().questions_day} consultas al día, y puedes cambiar ese número.`, `Your sign-in stays in Claude Code: Ontagio does not ask for it, see it or store it. It counts towards your Claude plan, not as money here: at most ${lim().questions_day} questions a day, and you can change that number.`)}</p>
      <div class="note amber"><b>${L('Qué se envía y a dónde', 'What is sent and where')}</b><p style="margin:6px 0">${SENT()}</p><label style="display:flex;gap:8px"><input type="checkbox" id="agPairYes" required> <span>${L('Estoy de acuerdo en que mi Claude Code lo envíe a la empresa Anthropic. Allí no se puede elegir que se trate en la UE.', 'I agree that my Claude Code sends this to the company Anthropic. There is no choice of processing in the EU there.')}</span></label>
        <p class="cap" style="margin:6px 0 0">${L('Con un plan personal, mira en tu cuenta de Claude el ajuste «ayudar a mejorar Claude» si no quieres que se use para entrenar.', 'With a personal plan, check the setting “help improve Claude” in your Claude account if you do not want it used for training.')}</p></div>
      ${PW()}${state().user.totp ? CODE() : ''}` : `<div class="field"><label for="agPairTo">${L('Se vuelve a conectar', 'Connects again')}</label><select id="agPairTo">${old.map(c => `<option value="${c.id}">${esc(c.name)} · ${esc(c.model)}</option>`).join('')}</select></div><p class="cap">${L('Si otro ayudante la usaba, deja de valer.', 'If another helper used it, that one stops.')}</p>`}
      <button class="btn">${L('Permitir', 'Allow')}</button></form>`);
  }
  const SENT = () => L('Por cada alerta: la regla, la gravedad, las horas, los tipos de evento, números, y qué tiene el servicio. Direcciones, servicios y programas van con sustitutos. No van líneas de log, emails, contraseñas ni nombres de personas o empresas. Para Cumplimiento y Responsable del SOC: horas, cantidades y qué campos faltan, nunca lo que escribiste en ellos.', 'For each alert: the rule, the severity, the times, kinds of events, numbers, and what the service has. Addresses, services and programs go as stand-ins. No lines of logs, e-mails, passwords or names of people or companies. For Compliance and SOC manager: hours, counts and which fields are missing, never what you wrote in them.');
  function connect(kind) {
    if (kind === 'claude_code') return connectClaudeCode();
    const claude = kind === 'anthropic';
    dialog(claude ? L('Conectar Claude con tu clave de API', 'Connect Claude with your API key') : L('Conectar un modelo propio o local', 'Connect an own or local model'), `<form id="agConnect" data-kind="${kind}">${F('agName', L('Nombre, para reconocerlo', 'A name, to recognise it'), 'text', `maxlength="60" value="${claude ? 'Claude' : ''}"`)}
      ${claude ? `<div class="field"><label for="agModel">${L('Modelo', 'Model')}</label><select id="agModel">${s().claude.map(c => `<option>${c.model}</option>`).join('')}</select><p class="cap" id="agPrice"></p></div>` : F('agUrl', L('Dirección compatible con la API de OpenAI', 'Address compatible with the OpenAI API'), 'url', 'maxlength="300" placeholder="https://…/v1"') + F('agModel', L('Nombre exacto del modelo', 'Exact name of the model'), 'text', 'maxlength="120"')}
      <div class="field"><label for="agKey">${claude ? L('Clave de API (de platform.claude.com)', 'API key (from platform.claude.com)') : L('Clave, si hace falta', 'Key, if one is needed')}</label><input id="agKey" type="password" autocomplete="off" maxlength="500" ${claude ? 'required' : ''}><p class="cap">${L('Se guarda cifrada y no se vuelve a mostrar.', 'It is stored encrypted and never shown again.')} ${claude ? L('Nunca escribas aquí el email o la contraseña de tu cuenta de Claude.', 'Never type the e-mail or password of your Claude account here.') : ''}</p></div>
      ${claude ? '' : `<div class="grid g2"><div class="field"><label for="agIn">${L('USD por millón de tokens que entran (si se paga)', 'USD per million tokens in (if you pay)')}</label><input id="agIn" type="number" min="0" step="0.000001"></div><div class="field"><label for="agOut">${L('USD por millón que salen', 'USD per million out')}</label><input id="agOut" type="number" min="0" step="0.000001"></div></div>
      <label class="cap" style="display:flex;gap:8px"><input type="checkbox" id="agPrivate"> ${L('Está en mi propia red y permito que Ontagio se conecte a ella.', 'It is in my own network and I allow Ontagio to connect to it.')}</label>`}
      <div class="field"><label for="agLimit">${L('Límite al mes, obligatorio', 'Monthly limit, required')} (<span id="agUnit">USD</span>)</label><input id="agLimit" type="number" min="0" step="0.01" required></div>
      <div class="note amber"><b>${L('Qué se envía y a dónde', 'What is sent and where')}</b><p style="margin:6px 0">${SENT()}</p>
        <label style="display:flex;gap:8px"><input type="checkbox" id="agYes"> <span>${L('Estoy de acuerdo en que esto se envíe a', 'I agree that this is sent to')} <b class="mono" id="agTo">…</b>${claude ? L(', la empresa Anthropic (EE. UU.)', ', the company Anthropic (USA)') : ''}.</span></label></div>
      ${PW()}${state().user.totp ? CODE() : ''}<button class="btn sm">${L('Probar la conexión y guardar', 'Test the connection and save')}</button><p class="cap">${L('La prueba solo pregunta si existe el modelo; no cuesta nada.', 'The test only asks whether the model exists; it costs nothing.')}</p></form>`);
    consent();
  }
  function settings(i) {
    const list = state().agents;
    dialog(`${esc(v(i.version_id).name)}: ${L('ajustes', 'settings')}`, `<form id="agSettings" data-n="${i.id}"><p><b>${jobs(i)}</b></p>
      ${isPost(v(i.version_id).level) ? `<div class="field"><label for="agRhythm">${L('Cada cuánto mira', 'How often it looks')}</label><select id="agRhythm">${duty(v(i.version_id).level).rhythms.map(r => `<option value="${r}" ${r === i.rhythm ? 'selected' : ''}>${w(RHYTHM, r)}</option>`).join('')}</select><p class="cap">${v(i.version_id).level === 'AEPD' ? L('Cada vez es una consulta a tu modelo por cada caso abierto. Sin casos abiertos no pregunta nada.', 'Each time it is one question to your model for each open case. Without open cases it asks nothing.') : L('Cada vez es una consulta a tu modelo.', 'Each time it is one question to your model.')}</p></div>` : `<fieldset style="border:0;padding:0;margin:0 0 12px"><legend class="cap">${L('Para qué servicios trabaja. De los demás no le llega nada.', 'For which services it works. Nothing about the others reaches it.')}</legend>
        <label style="display:flex;gap:8px;margin:6px 0"><input type="radio" name="agWhere" value="all" ${i.services ? '' : 'checked'}> ${L('Todos, también los que añadas después', 'All, also those you add later')}</label>
        <label style="display:flex;gap:8px;margin:6px 0"><input type="radio" name="agWhere" value="some" ${i.services ? 'checked' : ''} ${list.length ? '' : 'disabled'}> ${L('Solo estos:', 'Only these:')}</label>
        <div style="padding-left:24px">${list.map(a => `<label style="display:flex;gap:8px;margin:4px 0"><input type="checkbox" data-service="${a.id}" ${i.services?.includes(a.id) ? 'checked' : ''}> ${esc(a.name)}</label>`).join('') || `<span class="cap">${L('Aún no hay servicios.', 'No services yet.')}</span>`}</div></fieldset>`}
      ${drafts(i) ? `<label style="display:flex;gap:8px;margin:0 0 12px"><input type="checkbox" id="agDraft" ${i.draft ? 'checked' : ''}> ${L('Preparar también textos para el informe a la AEPD. Tú decides cuáles usas.', 'Also prepare texts for the AEPD report, in Spanish. You decide which ones you use.')}</label>` : ''}
      <div class="field"><label for="agNote">${L('Nota para el agente (opcional, 500 letras)', 'Note to the agent (optional, 500 characters)')}</label><textarea id="agNote" maxlength="500" rows="3">${esc(i.note)}</textarea><p class="cap">${L('Es una preferencia: no cambia sus reglas, permisos ni límites. Se envía al modelo tal como la escribes, así que no pongas nombres ni datos personales.', 'It is a preference: it changes no rules, rights or limits. It goes to the model as you write it, so put no names or personal data in it.')}</p></div>
      <button class="btn sm">${L('Guardar', 'Save')}</button></form>`);
  }
  // --- apps: given with a drag on the Equipo page, or with a button; each new one needs a yes
  const canApps = i => s().mine && !isPost(v(i.version_id).level);
  const setApps = (n, list, consent) => post(n, {action: 'apps', apps: list, consent}, saved());
  function giveApp(n, a) {
    const i = inst(n), name = esc(v(i.version_id).name);
    if (!canApps(i)) return toast(L('Las apps son para agentes de L1, L2 y L3', 'Apps are for agents of L1, L2 and L3'));
    if (i.apps.includes(a)) return toast(L('Ya tiene esa app', 'It has that app already'));
    dialog(`${appName(a)} → ${name}`, `<form id="agAppForm" data-n="${n}" data-app="${a}"><p>${L(...APPS[a][1])}.</p><ul style="padding-left:18px;margin:8px 0">
      <li>${L('El agente podrá pedir que se busque una dirección pública de su alerta. Ontagio la busca; el agente no abre ninguna página.', 'The agent may ask for a public address of its alert to be looked up. Ontagio looks it up; the agent opens no page.')}</li>
      <li>${L('Sale solo esa dirección de internet, sin nombres de tus servicios ni de personas. Las direcciones de tu red nunca salen.', 'Only that internet address leaves, with no names of your services or of people. Addresses of your own network never leave.')}</li>
      <li>${L('Cuando busca algo, son dos consultas a tu modelo en vez de una.', 'When it looks something up, it is two questions to your model instead of one.')}</li><li>${L(...APPS[a][3])}</li></ul>
      <label style="display:flex;gap:8px;margin:12px 0"><input type="checkbox" id="agAppYes"> <span>${L('Estoy de acuerdo en que esas direcciones se envíen a', 'I agree that these addresses are sent to')} <b>${L(...APPS[a][2])}</b>.</span></label><button class="btn sm">${L('Dar esta app', 'Give this app')}</button></form>`);
  }
  const appsOf = n => { const i = inst(+n); dialog(`Apps · ${esc(v(i.version_id).name)}`, `<p class="cap">${L('Qué puede buscar este agente antes de responder. En su texto o en su nota puedes decir cuándo.', 'What this agent may look up before it answers. In its text or its note you can say when.')}</p>${Object.keys(APPS).map(a => frow(`<b>${appName(a)}</b><br><small class="mut">${L(...APPS[a][1])}</small>`, i.apps.includes(a) ? B('appOff', n, L('Quitar', 'Remove'), 'ghost', `data-app="${a}"`) : B('appOn', n, L('Dar', 'Give'), '', `data-app="${a}"`))).join('')}`); };
  const limitsDialog = () => { const x = lim(), f = (id, label, value, step, max) => F(id, label, 'number', `min="${step < 1 ? step : 0}" max="${max}" step="${step}" value="${value}" required`); dialog(L('Límites de todos los agentes', 'Limits for all agents'), `<form id="agLimitsForm">${f('liMoney', L('USD al mes, todas las conexiones de pago juntas', 'USD a month, all paid connections together'), x.month_money / 1e6, .01, 10000)}${f('liDay', L('Consultas al día con Claude Code', 'Questions a day with Claude Code'), x.questions_day, 1, 10000)}
    ${f('liHour', L('Alertas que pueden pasar de nivel en una hora', 'Alerts they may pass up in one hour'), x.passes_hour, 1, 1000)}${f('liDaily', L('Y en 24 horas', 'And in 24 hours'), x.passes_day, 1, 10000)}<p class="cap">${L('Al 80 % Ontagio avisa. Al 100 % paran los agentes; las alertas nunca.', 'At 80% Ontagio tells you. At 100% the agents stop; the alerts never do.')}</p><button class="btn sm">${L('Guardar', 'Save')}</button></form>`); };
  const limitDialog = c => dialog(L('Límite al mes', 'Monthly limit'), `<form id="agLimitForm" data-n="${c.id}">${F('agNew', c.month_money !== null ? 'USD' : 'tokens', 'number', `min="0" step="${c.month_money !== null ? '0.01' : '1'}" value="${c.month_money !== null ? c.month_money / 1e6 : c.month_tokens}"`)}<button class="btn sm">${L('Guardar', 'Save')}</button></form>`);
  const sent = (n, _, of = 'runs') => api(`ai/${of}/` + n).then(r => dialog(L('Qué se envió exactamente', 'What exactly was sent'), `<p class="cap">${L('Se borra a los 30 días. A la derecha, quién es cada sustituto; esa lista no salió de Ontagio.', 'Deleted after 30 days. On the right, who each stand-in is; that list never left Ontagio.')}</p>${Object.entries(r.names).map(([k, x]) => frow(`<span class="mono">${esc(k)}</span>`, esc(x))).join('')}<pre class="code" id="agSent" style="white-space:pre-wrap;margin-top:8px">${esc(r.sent ? JSON.stringify(JSON.parse(r.sent), null, 2) : L('ya borrado', 'already deleted'))}</pre>`)).catch(failed);

  // --- a breach case: texts of an agent, taken over one by one, and the DORA draft
  const DORA = {description: ['Qué ha pasado', 'What happened'], services: ['Servicios afectados', 'Services affected'], clients: ['Clientes afectados', 'Clients affected'], impact: ['Impacto', 'Impact'], cause: ['Causa', 'Cause'], measures: ['Medidas', 'Measures']};
  const FIELD = {nature: ['Naturaleza', 'Nature'], data_types: ['Tipos de datos', 'Types of data'], consequences: ['Consecuencias', 'Consequences'], measures: ['Medidas', 'Measures'], impact: ['Impacto (DORA)', 'Impact (DORA)'], cause: ['Causa (DORA)', 'Cause (DORA)']};
  const plain = (text, names) => text.replace(/\b(?:ADDRESS|SERVICE|PROGRAM|DISK)-\d{1,3}\b/g, m => names?.[m] || m);
  function incident(c) {
    const live = ['open', 'approved'].includes(c.status), mine = s().mine;
    return `${c.proposals.length ? `<div class="note" id="agTexts" style="margin-top:14px"><b>✦ ${L('Textos preparados por un agente', 'Texts prepared by an agent, in Spanish')}</b><p class="cap">${L('Son un borrador y pueden estar mal. Léelos, usa los que valgan y guarda el borrador tú.', 'They are a draft and may be wrong. Read them, use the good ones and save the draft yourself.')}</p>${c.proposals.map((p, i) =>
      `<div style="margin:8px 0"><span class="cap">${w(FIELD, p.field)} · ${esc(p.name)} v${esc(p.version)} · ${date(p.ts)}</span><div style="white-space:pre-wrap">${esc(plain(p.text, p.names))}</div>${live && mine ? B('use', i, L('Usar este texto', 'Use this text'), 'ghost', `data-case="${c.number}"`) : ''}</div>`).join('')}</div>` : ''}
      <details id="dora" style="margin-top:12px"><summary class="muted">${L('Borrador para DORA', 'Draft for DORA')} <span class="pill2 badge-warn">${L('no revisado por un abogado', 'not legally checked')}</span></summary><form id="doraForm" data-n="${c.number}" style="margin-top:8px"><p class="cap">${L('Solo para entidades financieras. Son notas para quien haga el informe: Ontagio no calcula plazos de DORA ni envía nada. Pregunta a un abogado qué plazos tienes.', 'Only for financial entities. These are notes for whoever writes the report: Ontagio calculates no DORA deadlines and sends nothing. Ask a lawyer which deadlines apply to you.')}</p>
        ${Object.keys(DORA).map(k => `<div class="field"><label for="d_${k}">${w(DORA, k)}</label><textarea id="d_${k}" maxlength="4000" ${live && mine ? '' : 'readonly'}>${esc(c.dora?.fields[k] || '')}</textarea></div>`).join('')}${live && mine ? `<button class="btn sm">${L('Guardar notas', 'Save notes')}</button>` : ''}${c.dora ? `<p class="cap">${kit.who(c.dora.by)} · ${date(c.dora.ts)}</p>` : ''}</form></details>`;
  }

  const notice = () => { const off = s().installs.filter(i => stateOf(i) === 'disabled'); const near = warnings(); return (near.length ? `<div class="note amber" data-agent-limits style="margin-bottom:12px">${near.join('<br>')}</div>` : '') + (off.length ? `<div class="note amber" data-agent-notice style="margin-bottom:12px">${off.map(i => `<b>${esc(v(i.version_id).name)}</b>: ${L('Ontagio desactivó este agente. Sus alertas las tiene una persona.', 'Ontagio disabled this agent. A person has its alerts.')} ${esc(v(i.version_id).note)}`).join('<br>')}</div>` : ''); };
  const micro = id => Math.round(+$(id).value * 1e6);
  const post = (n, body, text) => go(api('ai/installs/' + n, body), text);
  const saved = () => L('Guardado', 'Saved');
  let wait;
  // The trial runs on the server; the page looks again until every sample has its answer.
  const follow = (n, left = 400) => { clearTimeout(wait); wait = setTimeout(async () => { try { await kit.refresh(); } catch { return; } const t = inst(n)?.trial; if (left && t?.running) follow(n, left - 1); else if (t) toast(t.error ? L('La prueba no pasó: ', 'The test did not pass: ') + why(t.error) : atWork(inst(n)) ? L('Prueba pasada: ya trabaja', 'Test passed: it is at work') : L('Prueba pasada', 'Test passed')); }, 1500); };
  const lookAgain = (l, left = 60) => { clearTimeout(wait); wait = setTimeout(async () => { try { await kit.refresh(); } catch { return; } if (left && duty(l).last.some(d => d.state === 'asked')) lookAgain(l, left - 1); }, 1500); };
  const ACT = {
    build: l => build({level: l}), buildOpen: n => openBuild(n), buildAgain: () => build(wished), buildLevel: l => ask({...wished, level: l}), buildTest: () => test(built.answer.name, built.answer.instructions), models: () => { closeDialog(); kit.go('ia'); $('#agModels')?.scrollIntoView(); },
    accept: n => go(api('soc/levels/' + built.level, {agent: +n}), L('Aceptado: ya trabaja', 'Accepted: it is at work')).then(r => { if (r) closeDialog(); }), discard: n => go(api('ai/installs/' + n, {action: 'remove'}), L('Descartado', 'Discarded')).then(r => { if (r) closeDialog(); }),
    retest: n => { const after = Math.max(0, ...(s().tries[n] || []).map(r => r.id)); return go(api('ai/installs/' + n, {action: 'try'})).then(r => { if (r) { trial = {n: +n, after, quiet: 0, seen: -1}; showTrial(); watchTrial(); } }); },
    try: n => post(n, {action: 'try'}, L('Probando con ejemplos…', 'Testing it on samples…')).then(r => { if (r) follow(+n); }), start: n => post(n, {action: 'try', work: true}, L('Probando. Si pasa, empieza a trabajar.', 'Testing. If it passes, it begins to work.')).then(r => { if (r) follow(+n); }), pause: n => post(n, {action: 'pause'}, L('En pausa. Trabaja una persona.', 'Paused. A person works.')), resume: n => post(n, {action: 'resume'}, saved()),
    remove: n => dialog(L('Quitar agente', 'Remove agent'), `<p><b>${esc(v(inst(+n).version_id).name)}</b> ${L('deja de trabajar ahora. Sus alertas abiertas las tiene una persona. Lo que ya hizo queda en el registro.', 'stops working now. A person has its open alerts. What it did stays in the log.')}</p>${B('removeYes', n, L('Quitar', 'Remove'), '')}`),
    removeYes: n => post(n, {action: 'remove'}, L('Quitado', 'Removed')).then(closeDialog), about: (n, b) => about(+n, +b.dataset.install || 0), update: (n, b) => post(n, {action: 'update', version: +b.dataset.version}, L('Versión aceptada. Pruébala.', 'Version accepted. Try it.')).then(closeDialog),
    assign: n => go(api('soc/levels/' + v(inst(+n).version_id).level, {agent: +n}), L('Este agente tiene ahora ese puesto', 'This agent has that position now')),
    model: n => dialog(L('Cambiar modelo', 'Change model'), s().connections.length ? `<form id="agModelForm" data-n="${n}"><div class="field"><label for="agConn">${L('Modelo', 'Model')}</label><select id="agConn">${s().connections.map(c => `<option value="${c.id}" ${c.id === inst(+n).connection_id ? 'selected' : ''}>${esc(c.name)} · ${esc(c.model)}</option>`).join('')}</select></div><p class="cap">${L('Con otro modelo hay que probarlo otra vez.', 'With another model it must be tried again.')}</p><button class="btn sm">${L('Guardar', 'Save')}</button></form>` : empty(L('Conecta un modelo primero.', 'Connect a model first.'))),
    report: n => dialog(L('Avisar de un problema', 'Report a problem'), `<form id="agReport" data-n="${n}"><p class="cap">${L('Lo lee el equipo de Ontagio. No escribas datos personales.', 'The staff of Ontagio reads it. Write no personal data.')}</p><div class="field"><label for="agWhat">${L('Qué pasa', 'What is wrong')}</label><textarea id="agWhat" maxlength="1000" required></textarea></div><button class="btn sm">${L('Enviar', 'Send')}</button></form>`),
    copy: async id => { const el = $('#' + id); try { await navigator.clipboard.writeText(el.textContent); toast(L('Copiado', 'Copied')); } catch { getSelection().selectAllChildren(el); toast(L('Pulsa Ctrl+C para copiar', 'Press Ctrl+C to copy')); } },
    duty: (l, b) => go(api('ai/duties', {level: l, ...(b.dataset.case ? {case: +b.dataset.case} : {})}), L('Preguntando…', 'Asking…')).then(r => { if (r) lookAgain(l); }), sentDuty: n => sent(n, 0, 'duties'), sentAsk: n => sent(n, 0, 'asks'),
    apps: n => appsOf(n), appOn: (n, b) => giveApp(+n, b.dataset.app), appOff: (n, b) => setApps(n, inst(+n).apps.filter(a => a !== b.dataset.app)).then(closeDialog),
    connect, settings: n => settings(inst(+n)), limits: limitsDialog, limit: n => limitDialog(conn(+n)), sent, mcp: () => kit.go('guia'),
    unplug: n => dialog(L('Quitar modelo', 'Remove model'), `<p><b>${esc(conn(+n).name)}</b>: ${L('se borra su clave. Los agentes que lo usan se paran y sus alertas las tiene una persona. Borra también la clave en la página del proveedor si ya no la usas.', 'its key is deleted. Agents that use it stop, and a person has their alerts. Delete the key on the page of the provider too if you no longer use it.')}</p>${B('unplugYes', n, L('Quitar', 'Remove'), '')}`),
    unplugYes: n => go(api('ai/connections/' + n, {action: 'remove'}), L('Quitado', 'Removed')).then(closeDialog),
    use: (n, b) => { const p = state().incidents.find(c => c.number === +b.dataset.case).proposals[+n], f = $(`#f_${p.field}`) || $(`#d_${p.field}`); if (f.id[0] === 'd') $('#dora').open = true; f.value = [f.value.trim(), plain(p.text, p.names)].filter(Boolean).join('\n'); f.focus(); toast(L('Copiado al borrador. Revísalo y guarda.', 'Copied to the draft. Check it and save.')); },
  };
  const FORM = {
    agAppForm: f => { if (!$('#agAppYes').checked) return toast(L(...ERR.consent_app)); return setApps(+f.dataset.n, [...inst(+f.dataset.n).apps, f.dataset.app], true).then(r => { if (r) closeDialog(); }); },
    agAsk: () => askNow(),
    agBuild: () => ask({title: $('#agTitle').value, level: $('#agPost').value, wish: $('#agWish').value, connection: +$('#agConn').value}),
    agMake: () => test($('#agMyName').value, $('#agText').value, trial.n),
    agOfferForm: () => go(api('ai/catalog', {url: $('#agLink').value.trim()})).then(r => { if (r) toast(r.state === 'waiting' ? L('Enviado: espera la revisión', 'Sent: it waits for the review') : L('Las comprobaciones lo han rechazado: ', 'The checks rejected it: ') + r.note); }),
    agInstall: f => go(api('ai/installs', {version: +f.dataset.version, connection: +$('#agConn').value}), L('Añadido. Ahora pruébalo.', 'Added. Now try it.')).then(r => { if (r) closeDialog(); }),
    agModelForm: f => post(f.dataset.n, {action: 'connection', connection: +$('#agConn').value}, saved()).then(r => { if (r) closeDialog(); }),
    agReport: f => post(f.dataset.n, {action: 'report', text: $('#agWhat').value}, L('Enviado', 'Sent')).then(r => { if (r) closeDialog(); }),
    agSettings: f => { const some = $('[name=agWhere][value=some]', f)?.checked;
      return post(f.dataset.n, {action: 'settings', services: some ? $$('[data-service]:checked', f).map(x => +x.dataset.service) : null, note: $('#agNote').value, ...($('#agRhythm') ? {rhythm: $('#agRhythm').value} : {}), ...($('#agDraft') ? {draft: $('#agDraft').checked} : {})}, saved()).then(r => { if (r) closeDialog(); }); },
    agLimitsForm: () => go(api('ai/limits', {month_money: micro('#liMoney'), questions_day: +$('#liDay').value, passes_hour: +$('#liHour').value, passes_day: +$('#liDaily').value}), saved()).then(r => { if (r) closeDialog(); }),
    agLimitForm: f => { const c = conn(+f.dataset.n); return go(api('ai/connections/' + c.id, {action: 'limit', limit: c.month_money !== null ? micro('#agNew') : +$('#agNew').value}), saved()).then(r => { if (r) closeDialog(); }); },
    doraForm: f => go(api(`incidents/${f.dataset.n}/dora`, {fields: Object.fromEntries(Object.keys(DORA).map(k => [k, $('#d_' + k).value]))}), saved()),
    agPair: f => {
      const again = $('#agPairTo'), yes = again ? api('ai/connections/' + again.value, {action: 'helper', pair: f.dataset.code})
        : api('ai/connections', {kind: 'claude_code', name: 'Claude Code', model: $('#agModel').value, password: $('#acPw').value, code: $('#acCode')?.value, consent: $('#agPairYes').checked ? 'Claude Code' : '', pair: f.dataset.code});
      return go(yes).then(r => { if (r) { dialog(L('Claude Code está conectado', 'Claude Code is connected'), `<p>${L('Listo. Puedes cerrar la terminal si lo dice, y seguir aquí: añade un agente del catálogo y pulsa «Probar».', 'Done. You can close the terminal if it says so, and go on here: add an agent from the catalog and press “Try”.')}</p>`); setTimeout(() => kit.refresh().catch(() => {}), 4000); } });
    },
    agConnect: f => {
      const kind = f.dataset.kind, body = {kind, name: $('#agName').value, model: $('#agModel').value.trim(), key: $('#agKey')?.value.trim() || '', password: $('#acPw').value, code: $('#acCode')?.value, consent: $('#agYes').checked ? target(kind) : ''};
      let priced = kind === 'anthropic';
      if (kind === 'openai') { body.url = $('#agUrl').value.trim(); body.private_network = $('#agPrivate').checked; if (priced = $('#agIn').value !== '' || $('#agOut').value !== '') { body.input_price = $('#agIn').value === '' ? null : micro('#agIn'); body.output_price = $('#agOut').value === '' ? null : micro('#agOut'); } }
      body.limit = priced ? micro('#agLimit') : +$('#agLimit').value;
      return go(api('ai/connections', body)).then(r => { if (r) { closeDialog(); toast(r.note ? L('Guardado. Esa dirección no tiene lista de modelos: comprueba el nombre con «Probar».', 'Saved. That address has no list of models: check the name with “Try it”.') : L('Conectado', 'Connected')); } });
    },
  };
  return {
    sections: {ia: ['✦', 'Agentes de IA', 'AI agents', 'Ayuda para mirar alertas, si la quieres', 'Help with looking at alerts, if you want it']},
    pages: {ia: page}, pair, ticket, incident, cards: {},
    top: k => ['panel', 'soc', 'tickets', 'ia', 'alertas'].includes(k) ? notice() : '',
    // For the SOC page.
    of: l => ({choices: s().installs.filter(i => v(i.version_id).level === l && i.tried_at && i.state === 'active' && stateOf(i) !== 'disabled'), chosen: s().assigned[l], name: i => esc(v(i.version_id).name), state: i => pill(STATE, stateOf(i)), install: inst,
      cost: s().cost[l] ? (s().cost[l].money ? usd(s().cost[l].money) : tokens(s().cost[l].tokens)) : '—'}),
    warnings: () => warnings().length, jobs, where, tile: i => pill(STATE, stateOf(i)), all: () => s().installs, title: i => v(i.version_id).name, level: i => place(v(i.version_id).level), place, position, tryButtons, canAsk, askAbout,
    appList: () => Object.keys(APPS).map(a => ({id: a, name: appName(a), about: L(...APPS[a][1])})), appName, canApps, giveApp, takeApp: (n, a) => setApps(n, inst(n).apps.filter(x => x !== a)),
    why: code => why(code), real: (text, n, id) => real(text, (s().runs[n] || []).find(r => r.id === id)?.names),
    onClick(e, q) { const b = q('[data-ag]'); if (!b) return false; b.disabled = true; Promise.resolve(ACT[b.dataset.ag](b.dataset.n, b)).finally(() => { b.disabled = false; }); return true; },
    onChange(el) { if (!el.closest?.('#agConnect')) return false; consent(); return true; },
    onSubmit(f) { if (!FORM[f.id]) return false; const b = $('button:not([type=button])', f); b.disabled = true; Promise.resolve(FORM[f.id](f)).finally(() => { b.disabled = false; }); return true; },
  };
};
