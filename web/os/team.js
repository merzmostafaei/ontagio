// Who does L1, L2 and L3, and the two positions beside them: the rows of the widget "Equipo de agentes" and of the Equipo app. One owner per level: a person, or one agent
// while a person still decides. Every move is the same request as before; the server says what is allowed.
import {icon, small, follow} from './base.js';

export function createTeam(c) {
  const {L, esc, $, state, api, toast, agents} = c;
  const LEVELS = {L1: ['Triaje: ¿es real o ruido?', 'Triage: real or noise?'], L2: ['Investigación: qué pasó', 'Investigation: what happened'], L3: ['Decisión final y respuesta', 'Final decision and response'],
    AEPD: ['Casos de brecha, las 72 h y los textos', 'Breach cases, the 72 h and the texts'], LEAD: ['Mira todo el trabajo y decide qué va primero', 'Looks at all the work and decides what goes first']};
  const ERR = {wrong_level: ['Este agente es de otro puesto', 'This agent is for another position'], not_tried: ['Pruébalo antes', 'Try it first'], agent_stopped: ['El agente no está activo', 'The agent is not active'],
    agent_disabled: ['Ontagio desactivó este agente', 'Ontagio disabled this agent'], not_a_worker: ['Esa persona no puede trabajar en alertas', 'That person cannot work on alerts'], no_connection_chosen: ['Elige antes un modelo', 'Choose a model first']};
  const soc = () => state().soc, cat = () => state().catalog, person = id => soc().people.find(p => p.id === id);
  const may = () => soc().mine, posts = () => state().duties.positions, find = level => [...soc().levels, ...posts()].find(l => l.level === level);
  const install = id => cat().installs.find(i => i.id === id), agentName = i => cat().versions[i.version_id]?.name || '', agentLevel = i => cat().versions[i.version_id]?.level;
  const personName = p => p ? p.id === state().user.id ? L('Tú', 'You') : p.name : L('nadie', 'nobody');

  const chip = (key, from, face, name, sub, cls = '') => `<span class="chip ${cls}" data-chip="${key}" data-from="${from}" ${may() ? 'tabindex="0"' : ''}>${face}<span><b>${esc(name)}</b><small>${sub}</small></span></span>`;
  const human = p => `<span class="face hu" aria-hidden="true">${esc((p?.name || '?').slice(0, 1).toUpperCase())}</span>`, robot = () => `<span class="face" aria-hidden="true">${icon('ai')}</span>`;
  const personChip = (p, from, sub) => chip('p:' + p?.id, from, human(p), personName(p), sub);
  // The apps of an agent: drag one onto the level to give it, back to the side or ✕ to take it away.
  const appChip = (a, from, name, sub) => chip('app:' + a, from, `<span class="face apface" aria-hidden="true">${icon('globe')}</span>`, name, sub, 'apchip');
  const appsRow = (l, i) => !agents.canApps(i) && !i.apps.length ? '' : `<div class="apps" data-apps="${i.id}"><span class="mut">Apps</span>${i.apps.map(a => `<span class="appx">${appChip(a, l.level, agents.appName(a), L('puede buscar', 'may look up'))}${may() ? `<button type="button" class="btn ghost sm" data-ag="appOff" data-n="${i.id}" data-app="${a}" aria-label="${L('Quitar', 'Remove')} ${esc(agents.appName(a))}">✕</button>` : ''}</span>`).join('')}${agents.canApps(i) ? `<button type="button" class="btn ghost sm" data-ag="apps" data-n="${i.id}">+ App</button>` : ''}</div>`;
  function owner(l, compact) {
    const a = agents.of(l.level), p = person(l.person);
    if (!a.chosen) return personChip(p, l.level, L('Persona', 'Person'));
    const i = install(a.chosen);
    return chip('a:' + i.id, l.level, robot(), agentName(i), a.state(i)) + (compact ? '' : `<span class="decides" data-jobs>${agents.jobs(i)} · ${agents.where(i)}</span>${may() ? `<button type="button" class="btn ghost sm" data-ag="settings" data-n="${i.id}">${L('Ajustes', 'Settings')}</button>` : ''}`) + `<span class="decides">${L('Decide', 'Decides')}: <b>${esc(personName(p))}</b></span>` + (compact ? '' : appsRow(l, i));
  }
  const count = l => l.level === 'LEAD' ? `${l.open} ${l.open === 1 ? L('alerta espera demasiado', 'alert waits too long') : L('alertas esperan demasiado', 'alerts wait too long')}` : l.level === 'AEPD' ? `${l.open} ${l.open === 1 ? L('caso abierto', 'open case') : L('casos abiertos', 'open cases')}` : `${l.open} ${l.open === 1 ? L('abierta', 'open') : L('abiertas', 'open')}`;
  const rows = (compact, list = soc().levels) => list.map(l => `<div class="lvl" data-lvl="${l.level}"><div class="lvh"><span class="lid">${agents.place(l.level)}</span>${compact ? '' : `<span class="mut">${L(...LEVELS[l.level])}</span>`}<span class="mut n">${count(l)}</span></div>
      <div class="lvm">${owner(l, compact)}</div>${compact || !may() ? '' : `<button type="button" class="btn ghost sm" data-ag="build" data-n="${l.level}">✦ ${L('Crear agente', 'Make an agent')}</button><label class="lvs"><span class="mut">${L('Cambiar', 'Change')}</span><select data-team-level="${l.level}" aria-label="${L('Quién hace', 'Who does')} ${agents.place(l.level)}">${options(l)}</select></label>`}</div>`).join('');
  function options(l) {
    const a = agents.of(l.level);
    return soc().people.map(p => `<option value="p:${p.id}" ${!a.chosen && p.id === l.person ? 'selected' : ''}>${esc(p.name)} · ${esc(p.email)}</option>`).join('') +
      a.choices.map(i => `<option value="a:${i.id}" ${a.chosen === i.id ? 'selected' : ''}>✦ ${esc(agentName(i))}</option>`).join('');
  }
  // Who and what is free: every person, and every agent that has no level now.
  function available() {
    const taken = new Set(Object.values(cat().assigned)), free = cat().installs.filter(i => !taken.has(i.id));
    return `<aside class="avail" data-pal>${may() ? `<button type="button" class="btn sm" data-ag="build" data-n="">✦ ${L('Crear mi agente', 'Make my agent')}</button>` : ''}<h3>${L('Disponibles', 'Available')}</h3>${soc().people.map(p => personChip(p, '', esc(p.email))).join('')}
      ${free.map(i => `<div class="freeag">${chip('a:' + i.id, '', robot(), agentName(i), `${agents.place(agentLevel(i))} · ${agents.of(agentLevel(i)).state(i)}`)}${i.tried_at ? '' : agents.tryButtons(i)}</div>`).join('')}
      ${may() ? `<h3>Apps</h3>${agents.appList().map(a => appChip(a.id, '', a.name, a.about)).join('')}` : ''}
      ${may() ? `<p class="mut">${L('Arrastra una app a un agente de L1, L2 o L3 para que pueda buscar antes de responder.', 'Drag an app onto an agent of L1, L2 or L3, so that it can look things up before it answers.')} ${L('Arrastra una tarjeta a un nivel, o usa el menú del nivel. Un agente solo vale para su nivel, y después de probarlo.', 'Drag a card onto a level, or use the menu of the level. An agent fits only its own level, and only after its test.')}</p>` : ''}</aside>`;
  }
  const page = () => `<div class="team"><div id="soc" class="levels">${rows(false)}<h3 style="margin:14px 0 2px">${L('Otros puestos', 'Other positions')}</h3>${rows(false, posts())}</div>${available()}</div>${c.socCards()}`;

  // --- moving, always with a way back
  const now = level => { const a = agents.of(level); return a.chosen ? {agent: a.chosen} : {user: find(level).person}; };
  const send = (level, who) => api('soc/levels/' + level, who).then(async () => { await c.refresh(); return true; }, e => { if (ERR[e.message]) toast(L(...ERR[e.message])); else c.fail(e); c.refresh().catch(() => {}); return false; });
  function giveApp(level, a) {
    const chosen = agents.of(level).chosen;
    if (chosen) agents.giveApp(chosen, a); else toast(L('Ahí trabaja una persona. Pon antes un agente en ese nivel.', 'A person works there. Put an agent on that level first.'));
  }
  async function give(level, key) {
    if (key.startsWith('app:')) return giveApp(level, key.slice(4));
    const [kind, id] = key.split(':'), before = now(level), who = kind === 'a' ? {agent: +id} : {user: +id};
    if (JSON.stringify(before) === JSON.stringify(who)) return;
    if (await send(level, who)) c.undo(L(`Cambiado: ${agents.place(level)}`, `Changed: ${agents.place(level)}`), () => send(level, before));
  }
  // Dropped back to the available: the level goes to its person again.
  function release(from, key) {
    if (key.startsWith('app:')) agents.takeApp(agents.of(from).chosen, key.slice(4));
    else if (key.startsWith('a:')) give(from, 'p:' + find(from).person);
    else toast(L('Cada nivel tiene siempre a alguien. Pon a otra persona en su lugar.', 'A level always has somebody. Put somebody else in that place.'));
  }
  document.addEventListener('change', e => { const level = e.target.dataset?.teamLevel; if (level) give(level, e.target.value); });
  document.addEventListener('pointerdown', e => {
    const card = e.target.closest('#os [data-chip]');
    if (e.button || !card || small() || !may()) return;
    e.preventDefault(); e.stopPropagation();
    const key = card.dataset.chip, from = card.dataset.from, x0 = e.clientX, y0 = e.clientY;
    let ghost = null, hot = null, to = null;
    follow(e, q => {
      if (!ghost && Math.hypot(q.clientX - x0, q.clientY - y0) < 6) return;
      if (!ghost) { ghost = card.cloneNode(true); ghost.removeAttribute('data-chip'); ghost.id = 'oschip'; $('#os').append(ghost); c.dragging(true); }
      ghost.style.left = q.clientX + 8 + 'px'; ghost.style.top = q.clientY + 8 + 'px';
      hot?.classList.remove('dok');
      const under = document.elementFromPoint(q.clientX, q.clientY), lv = under?.closest('[data-lvl]'), pal = under?.closest('[data-pal]');
      hot = lv || (from ? pal : null); to = lv ? lv.dataset.lvl : pal && from ? '' : null;
      hot?.classList.add('dok');
    }, q => {
      if (!ghost) return;
      ghost.remove(); hot?.classList.remove('dok'); c.dragging(false);
      if (q.type !== 'pointerup' || to === null) return;
      if (to === '') release(from, key); else if (to !== from) give(to, key);
    });
  }, true);

  return {rows: () => `<div class="levels sm">${rows(true)}</div>`, page};
}
