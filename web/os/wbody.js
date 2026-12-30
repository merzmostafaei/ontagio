// What is inside the floating widgets. Only what the product really has; where there is nothing, the widget says so.
import {createNetView} from './netview.js';
import {icon} from './base.js';

export function createBodies(c) {
  const {L, esc, state, w, RULE, SEV, ago, clockEl, urgent, agents, team, classic, empty, frow} = c;
  const net = createNetView(c);
  const rank = {critical: 0, high: 1, medium: 2, low: 3};
  const open = () => state().tickets.filter(t => t.stage !== 'closed').sort(urgent);
  const serious = () => open().filter(t => rank[t.severity] < 2);
  const cases = () => state().incidents.filter(i => ['open', 'approved'].includes(i.status)).sort((a, b) => a.deadline - b.deadline);
  const level = s => `<span class="pill2 ${s === 'L3' ? 'badge-warn' : 'badge-ok'}">${s}</span>`;
  const item = (t, right, sub) => `<div class="wli"><button type="button" class="wt" data-ticket="${t.number}"><b>${w(RULE, t.rule)}</b><small>${sub}</small></button>${right}</div>`;

  // What the agents propose: the latest answer for each open alert, urgent ones first. Without answers, the alerts by severity.
  const PRIORITY = {critical: 0, high: 1, medium: 2, low: 3};
  function feed() {
    const s = state(), runs = s.catalog?.runs || {}, soc = s.soc;
    const list = open().map(t => ({t, r: (runs[t.number] || []).filter(x => x.state === 'answered').pop()}))
      .sort((a, b) => (!a.r - !b.r) || (PRIORITY[a.r?.priority] ?? rank[a.t.severity]) - (PRIORITY[b.r?.priority] ?? rank[b.t.severity]));
    if (!list.length) return empty(L('Ninguna alerta abierta.', 'No open alert.'));
    const real = (text, names) => esc(String(text).replace(/\b(?:ADDRESS|SERVICE|PROGRAM|DISK)-\d{1,3}\b/g, m => names?.[m] || m));
    return (list.some(x => x.r) ? '' : `<p class="wnote">${L('Ningún agente ha respondido todavía: las alertas por gravedad.', 'No agent has answered yet: the alerts by severity.')}</p>`) +
      list.slice(0, 20).map(({t, r}) => {
        const closable = soc.works && t.severity === 'low' && soc.suggested[t.number];
        const sub = r ? `✦ ${esc(s.catalog.versions[r.version_id]?.name || '')}${r.simulated ? ` · <b class="warn">${L('INVENTADO', 'INVENTED')}</b>` : ''}: ${real(r.reason, r.names)}` : `#${t.number} · ${w(SEV, t.severity)} · ${esc(t.agent)} · ${t.stage}`;
        return item(t, closable ? `<button type="button" class="btn ghost sm" data-os="wclose" data-v="${t.number}">${L('Cerrar', 'Close')}</button>` : `<button type="button" class="btn ghost sm" data-ticket="${t.number}">${L('Ver', 'See')}</button>`, sub);
      }).join('');
  }
  function ai() {
    const cat = state().catalog, used = Object.keys(cat.assigned).filter(k => cat.assigned[k]).sort();
    if (!cat.connections.length) return empty(L('Sin modelo conectado: todo lo hacen personas.', 'No model connected: people do everything.'));
    const money = n => `${(n / 1e6).toLocaleString(c.lang() === 'en' ? 'en-GB' : 'es-ES', {minimumFractionDigits: 2, maximumFractionDigits: 2})} USD`;
    return frow(L('Puestos con agente', 'Positions with an agent'), used.map(agents.place).join(', ') || L('ninguno', 'none')) + cat.connections.map(m => frow(esc(m.name), m.month_money !== null ? `${money(m.money)} / ${money(m.month_money)}` : `${m.tokens} / ${m.month_tokens} tokens`)).join('');
  }
  const note = item_ => `<textarea class="note_" data-note maxlength="1000" aria-label="${L('Nota', 'Note')}" placeholder="${L('Escribe aquí. Se guarda con el panel.', 'Write here. It is kept with the panel.')}">${esc(item_?.text || '')}</textarea>`;
  const vpn = () => {
    const s = state().services;
    if (!s.tunnel) return empty(L('En esta instalación no hay túnel: los agentes envían por HTTPS.', 'There is no tunnel in this installation: the agents send over HTTPS.'));
    return state().agents.map(a => frow(esc(a.name), s.each[a.id]?.tunnel ? `<span class="pill2 badge-ok">● ${L('abierto', 'open')}</span>` : `<span class="pill2 badge-warn">● ${L('sin respuesta', 'no answer')}</span>`)).join('') || empty(L('Ningún servicio todavía.', 'No service yet.'));
  };

  const FACT = c.FACT, mine_ = p => `<small class="mut">${L('Responsable', 'In charge')}: ${esc(state().soc.people.find(x => x.id === p.person)?.name || '—')}</small>`;
  const place = l => state().duties.positions.find(p => p.level === l);
  // The facts come from the program; what an agent says stands below them and is never needed.
  function comply() {
    const p = place('AEPD'), l = cases();
    return mine_(p) + (l.slice(0, 4).map(i => `<div class="wli"><button type="button" class="wt" data-case="${i.number}"><b>${L('Caso', 'Case')} #${i.number}</b><small>${i.missing.length ? `${L('Faltan', 'Missing')}: ${i.missing.map(k => w(FACT, k)).join(', ')}` : L('No falta ningún dato', 'Nothing is missing')}</small></button><span class="cd sm">${clockEl(i)}</span></div>`).join('') || empty(L('Ningún caso abierto.', 'No open case.'))) + agents.position('AEPD');
  }
  function lead() {
    const s = state(), d = s.duties, slow = open().filter(t => d.slow.includes(t.number));
    return `${mine_(place('LEAD'))}<div class="big ${slow.length ? 'warn' : ''}"><b>${slow.length}</b> <span>${slow.length === 1 ? L('alerta espera demasiado', 'alert waits too long') : L('alertas esperan demasiado', 'alerts wait too long')}</span></div>
      ${slow.slice(0, 5).map(t => item(t, level(t.stage), `${w(SEV, t.severity)} · ${L('abierta', 'opened')} ${ago(t.first_ts)}`)).join('')}${frow(L('Últimos 7 días', 'Last 7 days'), `${d.week.opened} ${L('nuevas', 'new')} · ${d.week.closed} ${L('cerradas', 'closed')}`)}
      ${d.noisy.map(r => frow(`${L('Mucho ruido', 'Mostly noise')}: ${w(RULE, r.rule)}`, `${r.false_alarms} / ${r.closed} ${L('falsas alarmas', 'false alarms')}`)).join('')}${agents.position('LEAD')}`;
  }
  function badip() {
    const b = state().badlist, when = b.fetched_at ? ago(b.fetched_at) : '';
    if (!b.on) return empty(L('La comprobación está apagada en los ajustes de esta instalación.', 'The check is switched off in the settings of this installation.'));
    return `<small class="mut">${b.n ? `${b.n.toLocaleString()} ${L('direcciones en la lista', 'addresses on the list')} · ${L('descargada', 'downloaded')} ${when}` : L('La lista aún no se ha descargado.', 'The list has not been downloaded yet.')}</small>${b.error ? `<p class="warn">${L('La última descarga falló; se usa la lista anterior y se intenta otra vez en una hora.', 'The last download failed; the list before is used, and it is tried again in an hour.')}</p>` : ''}
      ${b.seen.map(x => { const t = x.ticket && state().tickets.find(y => y.number === x.ticket);
        return `<div class="wli"><${t ? `button type="button" data-ticket="${t.number}"` : 'div'} class="wt"><b class="mono">${esc(x.address)}</b><small>${esc(x.agent)} · ${x.n} ${x.n === 1 ? L('vez', 'time') : L('veces', 'times')} · ${ago(x.last_ts)}${t ? ` · #${t.number}` : ''}</small></${t ? 'button' : 'div'}><span class="pill2 ${x.entered ? 'badge-warn' : ''}">${x.entered ? L('entró', 'got in') : L('solo lo intentó', 'only tried')}</span></div>`; }).join('') || (b.n ? empty(L(`Ninguna dirección de la lista en ${b.days} días.`, `No address on the list in ${b.days} days.`)) : '')}
      ${b.total > b.seen.length ? `<p class="cap">${L(`y ${b.total - b.seen.length} más`, `and ${b.total - b.seen.length} more`)}</p>` : ''}<p class="cap">${L('Se compara aquí: ninguna dirección sale. La lista puede equivocarse.', 'Compared here: no address leaves. The list can be wrong.')}</p>`;
  }

  // [name, description, app, width, height, html]
  const list = {
    net: [['Red interna', 'Internal network'], ['Servicios y flujos de cada servidor', 'Services and flows of each server'], 'hosts', 460, 320, () => '<div class="netslot"></div>'],
    squad: [['Equipo de agentes', 'Agent team'], ['Quién hace L1, L2 y L3', 'Who does L1, L2 and L3'], 'team', 620, 420, () => team.rows()],
    feed: [['Trabajo de los agentes', 'Work of the agents'], ['Lo primero, primero', 'First things first'], 'alerts', 460, 400, feed],
    stats: [['Métricas', 'Metrics'], ['Puntuación por reglas, eventos, nodos', 'Score by rules, events, nodes'], 'hosts', 360, 240, () => classic('stats')],
    threat: [['Amenazas / AEPD', 'Threats / AEPD'], ['El plazo abierto, o direcciones sospechosas', 'The open deadline, or suspicious addresses'], 'incidents', 340, 260, () => classic('threat')],
    analytics: [['Análisis de datos', 'Data analysis'], ['Eventos por hora', 'Events per hour'], 'hosts', 420, 220, () => classic('analytics')],
    detect: [['Detección (reglas)', 'Detection (rules)'], ['Alertas abiertas por regla', 'Open alerts by rule'], 'alerts', 360, 280, () => classic('detect')],
    tk: [['Tickets', 'Tickets'], ['Los abiertos más importantes', 'The most important open ones'], 'tickets', 420, 280,
      () => open().slice(0, 12).map(t => item(t, level(t.stage), `#${t.number} · ${esc(t.agent)}`)).join('') || empty(L('Sin tickets abiertos.', 'No open ticket.'))],
    crit: [['Alertas graves', 'Serious alerts'], ['Esperan a una persona', 'They wait for a person'], 'alerts', 380, 300, () => {
      const l = serious();
      return `<div class="big ${l.length ? 'warn' : ''}"><b>${l.length}</b> <span>${l.length ? l.length === 1 ? L('espera tu decisión', 'waits for your decision') : L('esperan tu decisión', 'wait for your decision') : L('nada grave abierto', 'nothing serious open')}</span></div>${l.slice(0, 8).map(t => item(t, '', `${esc(t.agent)} · ${t.stage} · ${ago(t.last_ts)}`)).join('')}`;
    }],
    aepd: [['Plazo AEPD', 'AEPD deadline'], ['72 h y datos que faltan', '72 h and missing facts'], 'incidents', 340, 220, () => cases().slice(0, 4).map(i =>
      `<div class="wli"><button type="button" class="wt" data-case="${i.number}"><b>${L('Caso', 'Case')} #${i.number}</b><small>${L('Faltan', 'Missing')}: ${i.missing.length}</small></button><span class="cd sm">${clockEl(i)}</span></div>`).join('') || empty(L('Ningún plazo abierto.', 'No deadline is running.'))],
    queue: [['Mesa SOC', 'SOC desk'], ['Quién lleva cada nivel', 'Who has each level'], 'team', 340, 220, () => { const s = state(), who = id => s.soc.people.find(p => p.id === id)?.name || '—';
      return s.soc.levels.map(l => { const a = agents.of(l.level); return frow(`${level(l.level)} ${a.chosen ? '✦ ' + a.name(a.install(a.chosen)) : esc(who(l.person))}`, `${l.open} ${l.open === 1 ? L('abierta', 'open') : L('abiertas', 'open')}`); }).join(''); }],
    bulk: [['Listas para cerrar', 'Ready to close'], ['Alertas terminadas que confirmas tú', 'Finished alerts that you confirm'], 'team', 380, 260, () => { const s = state(), l = open().filter(t => s.soc.suggested[t.number]);
      return l.map(t => item(t, s.soc.works ? `<button type="button" class="btn ghost sm" data-os="wclose" data-v="${t.number}">${L('Cerrar', 'Close')}</button>` : '', `#${t.number} · ${w(SEV, t.severity)} · ${esc(t.agent)}`)).join('') || empty(L('Nada que confirmar. Las graves nunca están aquí.', 'Nothing to confirm. Serious ones are never here.')); }],
    ai: [['IA', 'AI'], ['Qué puestos usan un agente y el gasto', 'Which positions use an agent, and the cost'], 'team', 340, 200, ai],
    vpn: [['Túneles VPN', 'VPN tunnels'], ['Estado de cada túnel', 'The state of each tunnel'], 'vpn', 340, 220, vpn],
    tree: [['Árbol de activos', 'Asset tree'], ['Servicios, puertos, discos', 'Services, ports, drives'], 'hosts', 420, 320, () => classic('tree')],
    find: [['Informe · hallazgos', 'Report · findings'], ['Los datos del ticket más grave', 'The facts of the most serious ticket'], 'tickets', 420, 320, () => classic('find')],
    logs: [['Flujo de logs', 'Log stream'], ['Lo último reconocido, sin líneas de log', 'The latest recognised facts, no log lines'], 'hosts', 560, 240, () => classic('logs')],
    badip: [['Direcciones peligrosas', 'Bad addresses'], ['Las de una lista pública que han venido', 'Those on a public list that came here'], 'alerts', 400, 300, badip],
    comply: [['Cumplimiento / AEPD', 'Compliance / AEPD'], ['Casos, 72 h, qué falta y qué propone el agente', 'Cases, 72 h, what is missing and what the agent suggests'], 'incidents', 420, 320, comply],
    lead: [['Responsable del SOC', 'SOC manager'], ['Qué espera demasiado y qué hay que decidir', 'What waits too long and what must be decided'], 'team', 420, 360, lead],
    note: [['Nota', 'Note'], ['Texto libre', 'Free text'], '', 300, 220, note],
  };
  const allowed = {ai: () => c.allowed('ia'), aepd: () => c.allowed('incidentes'), comply: () => c.allowed('incidentes')};
  const bodies = Object.fromEntries(Object.entries(list).map(([k, [name, desc, app, width, height, html]]) => [k, {name, desc, app, size: [width, height], html, show: allowed[k] || (() => true)}]));
  // The 3D view is one element that is moved in, not text that is written again; Inicio shows its icon.
  Object.assign(bodies.net, {attach: net.attach, detach: net.detach, mode: net.mode, zoom: net.zoom, preview: icon('net')});
  return bodies;
}
