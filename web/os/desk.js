// The desktop of SOC OS: bottom bar, Inicio, search, panels with their shortcuts, and app windows.
// The pages inside the windows are those of app.js. Addresses: /#tickets opens that window on the desktop;
// /#pantalla-tickets shows that app alone (for another screen).
import {APPS, app, icon, tile, clamp, small, norm, follow, matches} from './base.js';
import {createPanels} from './panels.js';
import {createWidgets} from './widgets.js';
import {createMine} from './mine.js';
import {createExport} from './export.js';

const MIN_W = 320, MIN_H = 200, CELL = 92, RZ = ['n', 'e', 's', 'w', 'ne', 'nw', 'se', 'sw'].map(d => `<div class="rz" data-r="${d}"></div>`).join('');

export function createDesk(kit) {
  const {L, esc, $, $$, state} = kit;
  const root = $('#os'), desktop = $('#osdesk'), wins = $('#oswins'), bar = $('#osbar'), pop = $('#ospop'), snap = $('#ossnap'), area_ = $('#osarea'), icons = $('#osics'), find = $('#osfind'), hint = $('#oshint'), back = $('#osundo');
  let open = [], menu = null, query = '', z = 1, alone = null, routed = false, offline = false, peeked = [], dragging = false, undoFn = null, undoTimer = 0;
  const shown = a => a.local || (a.tabs ? a.tabs.some(t => kit.allowed(t.page)) : kit.allowed(a.page));
  const name = a => L(...a.name);
  const top = () => open.filter(w => !w.min).sort((a, b) => b.z - a.z)[0];
  const win = id => open.find(w => w.id === id);
  const openAlerts = () => state().tickets.filter(t => t.stage !== 'closed');
  const serious = () => openAlerts().filter(t => ['high', 'critical'].includes(t.severity));
  const panels = createPanels(Object.assign({}, kit, {undo: (m, f) => offerUndo(m, f)}), () => { if (!root.hidden && state()) draw(); });
  const panel = () => panels.current();
  const robots = () => kit.allowed('ia') ? kit.agents.all() : [];
  const pins = () => (panels.data()?.pins || []).filter(k => app(k) && shown(app(k)));

  let swallow = false;
  const eat = () => { swallow = true; setTimeout(() => { swallow = false; }, 0); };          // the click that ends a drag
  const bodies = kit.bodies;
  const widgets = createWidgets({L, esc, $, panels, bodies, lang: kit.lang, eat, undo: (m, f) => offerUndo(m, f), canOpen: id => shown(app(id)), canAsk: id => kit.agents.canAsk(id)});
  const mine = createMine({L, esc, panels, bodies, agents: kit.agents, allowed: kit.allowed});
  const exporter = createExport({L, api: kit.api, dialog: kit.dialog, dlg: kit.dlg, toast: kit.toast, fail: kit.fail, lang: kit.lang, kept: () => state().export.kept});

  function offerUndo(message, fn) {
    clearTimeout(undoTimer); undoFn = fn;
    back.innerHTML = `<span>${esc(message)}</span><button type="button" data-os="undo">${L('Deshacer', 'Undo')}</button>`;
    back.classList.add('on');
    undoTimer = setTimeout(noUndo, 8000);
  }
  function noUndo() { clearTimeout(undoTimer); undoFn = null; back.classList.remove('on'); back.innerHTML = ''; }

  // --- windows
  const area = () => ({W: desktop.clientWidth, H: desktop.clientHeight});
  function place(w) {
    const {W, H} = area(), s = w.el.style;
    const r = w.max || w.alone ? [0, 0, W, H] : w.snap ? w.snap : [clamp(w.x, 80 - w.w, W - 80), clamp(w.y, 0, Math.max(0, H - 46)), Math.min(w.w, W), Math.min(w.h, H)];
    Object.assign(s, {left: r[0] + 'px', top: r[1] + 'px', width: r[2] + 'px', height: r[3] + 'px', zIndex: w.z});
    w.el.hidden = !!w.min;
    w.el.classList.toggle('full', !!(w.max || w.snap || w.alone));
    w.el.classList.toggle('alone', !!w.alone);
  }
  function build(w) {
    const el = document.createElement('section');
    el.className = 'win'; el.dataset.app = w.id; el.setAttribute('role', 'dialog');
    el.innerHTML = `<header tabindex="0">${tile(w.id, 'sm')}<h2 id="wt-${w.id}"></h2><button type="button" data-os="min">${icon('min')}</button><button type="button" data-os="max" class="mx"></button><button type="button" data-os="close" class="cx">${icon('x')}</button></header><div class="bd"></div>${RZ}`;
    el.setAttribute('aria-labelledby', `wt-${w.id}`);
    w.el = el; wins.appendChild(el);
  }
  // A window keeps its element, so that a refresh does not move its scroll, and one window never redraws another.
  const pages = a => a.local ? [] : a.tabs ? a.tabs.filter(t => kit.allowed(t.page)) : [a];
  const pageOf = w => { const list = pages(app(w.id)); return list.find(t => t.page === w.tab)?.page || list[0]?.page; };
  const inside = a => w => a.tabs ? `<div class="seg apptabs">${pages(a).map(t => `<button type="button" data-os="apptab" data-v="${t.page}" class="${t.page === pageOf(w) ? 'on' : ''}" aria-pressed="${t.page === pageOf(w)}">${esc(L(...t.name))}</button>`).join('')}</div>` : '';
  function fill(w, force) {
    const a = app(w.id), body = $('.bd', w.el), title = name(a) + (a.note ? ` · ${L(...a.note)}` : '');
    $('h2', w.el).textContent = title;
    $('header', w.el).setAttribute('aria-label', `${title}. ${L('Flechas para mover, Mayús y flechas para cambiar el tamaño', 'Arrows move it, Shift and arrows resize it')}`);
    for (const [act, es, en] of [['min', 'Minimizar', 'Minimise'], ['max', w.max ? 'Restaurar' : 'Maximizar', w.max ? 'Restore' : 'Maximise'], ['close', 'Cerrar', 'Close']]) $(`[data-os=${act}]`, w.el).setAttribute('aria-label', L(es, en));
    $('[data-os=max]', w.el).innerHTML = icon(w.max ? 'rest' : 'max');
    if (w.min) return;
    const html = a.local ? mine.page() : inside(a)(w) + kit.page(pageOf(w));
    if (!force && body.contains(document.activeElement) && document.activeElement.matches('input,textarea,select')) return;      // somebody is typing
    if (html === w.html && !force) return;
    const y = body.scrollTop; body.innerHTML = html; w.html = html; body.scrollTop = y;
  }
  function focus(w, silent) {
    const was = top();
    w.min = 0; if (was !== w) w.z = ++z;
    place(w);
    if (was !== w && !silent && pageOf(w)) kit.opened(pageOf(w));
  }
  function show(id, tab) {
    const a = app(id);
    if (!a || !shown(a)) return;
    menu = null;
    if (alone && alone !== id) return;
    let w = win(id);
    if (!w) {
      const {W, H} = area(), n = open.length % 5, width = Math.min(W - 24, Math.max(560, Math.min(a.w || 920, W * .74))), height = Math.min(H - 16, Math.max(380, H * .84));
      w = {id, w: width, h: height, x: clamp((W - width) / 2 + n * 28 - 40, 8, Math.max(8, W - width - 8)), y: clamp((H - height) / 2 + n * 22 - 30, 6, Math.max(6, H - height - 6)), z: ++z, alone: alone === id};
      w.tab = tab;
      open.push(w); build(w); place(w);
      if (pageOf(w)) kit.opened(pageOf(w));
      w.el.classList.add('pop-in');
    } else { if (tab && tab !== pageOf(w)) { w.tab = tab; kit.opened(tab); } focus(w); }
    fill(w); chrome();
    if (!w.el.contains(document.activeElement)) $('header', w.el).focus({preventScroll: true});
  }
  const close = id => { const w = win(id); if (!w) return; w.el.remove(); open = open.filter(x => x !== w); const t = top(); if (t) fill(t); chrome(); $(`#dk-${id}`)?.focus(); };
  const minimise = id => { const w = win(id); if (!w) return; w.min = 1; place(w); chrome(); $(`#dk-${id}`)?.focus(); };

  // --- addresses
  const address = () => location.hash.slice(1);
  function route() {
    const h = address(), m = /^pantalla-([a-z]+)$/.exec(h), want = app(m ? m[1] : h);
    const only = m && want && shown(want) ? want.id : null;
    if (only !== alone) { alone = only; open.forEach(w => w.el.remove()); open = []; }
    root.classList.toggle('solo', !!alone);
    if (want && shown(want)) show(want.id);
    else if (h) history.replaceState(null, '', location.pathname);
  }
  function remember() {
    if (alone) return;
    const t = top(), h = t ? '#' + t.id : location.pathname;
    if ((t ? t.id : '') !== address()) history.replaceState(null, '', h);
  }

  // --- the bar: Inicio and the panels, then what is pinned or open, then serious alerts, settings and the account
  function set(el, html) {
    if (el._html === html) return;
    const focused = document.activeElement?.id, held = el.contains(document.activeElement);
    el.innerHTML = html; el._html = html;
    if (held && focused) $('#' + focused)?.focus();
  }
  function drawBar() {
    if (panels.editing() && $('#ostabname')) return;          // the field is not replaced under the fingers
    const s = state(), t = top(), n = serious().length, all = openAlerts().length, ai = kit.allowed('ia') && kit.agents.warnings();
    const list = alone ? [alone] : [...pins(), ...open.map(w => w.id).filter(k => !pins().includes(k) && k !== 'settings')];
    set(bar, `<div class="l">${alone ? `<span class="logo">O</span><b class="scn">${esc(name(app(alone)))}</b>` : `<button type="button" id="ostart" data-os="menu" data-v="start" aria-expanded="${menu?.kind === 'start'}" aria-label="${L('Inicio', 'Start')}"><span class="logo">O</span><span class="lg">${L('Inicio', 'Start')}</span></button>${panels.tabs()}`}</div>
      <div class="c">${list.map(app).filter(a => a && shown(a)).map(a => `<button type="button" class="dk ${win(a.id) ? 'on' : ''} ${t?.id === a.id ? 'top' : ''}" id="dk-${a.id}" data-os="dock" data-v="${a.id}" data-app="${a.id}" data-ctx="${a.id}" title="${esc(name(a))}" aria-label="${esc(name(a))}">${tile(a.id)}${a.id === 'alerts' && all ? `<b class="bdg ${n ? '' : 'calm'}">${all}</b>` : ''}</button>`).join('')}</div>
      <div class="r">${s.demo ? '<span class="demo" id="osdemo">DEMO</span>' : ''}${offline ? `<span class="off" role="status">${L('Sin conexión', 'No connection')}</span>` : ''}
        <button type="button" class="tr al ${n ? '' : ai ? 'ai' : 'none'}" id="osal" data-os="open" data-v="alerts" aria-label="${n} ${L('alertas graves', 'serious alerts')}${ai ? `. ${L('Aviso sobre los agentes de IA', 'A notice about the AI agents')}` : ''}" title="${L('Alertas graves', 'Serious alerts')}${ai ? ` · ${L('aviso sobre los agentes de IA', 'a notice about the AI agents')}` : ''}">${icon(n || ai ? 'alerts' : 'check')}${n ? `<b>${n}</b>` : ''}${ai ? '<i class="aidot" aria-hidden="true">!</i>' : ''}</button>
        ${kit.allowed('ajustes') && !alone ? `<button type="button" class="tr st" id="osset" data-os="open" data-v="settings" aria-label="${L('Ajustes', 'Settings')}" title="${L('Ajustes', 'Settings')}">${icon('settings')}</button>` : ''}
        <button type="button" class="tr" id="osacc" data-os="menu" data-v="account" aria-expanded="${menu?.kind === 'account'}" aria-label="${L('Mi cuenta', 'My account')}" title="${L('Mi cuenta', 'My account')}"><span class="av">${esc(s.org.name.slice(0, 1).toUpperCase())}</span></button></div>`);
    set(find, alone ? '' : `<button type="button" id="osfindb" data-os="menu" data-v="find">${icon('search')}<span>${L('Buscar en Ontagio', 'Search Ontagio')}</span><kbd>Ctrl K</kbd></button>`);
    set(hint, alone || panels.data()?.hinted !== false ? '' : `<div class="card"><b>${L('Todo empieza en Inicio', 'Everything starts at Start')}</b><p>${small() ? L('Toca Inicio para abrir las aplicaciones.', 'Tap Start to open the apps.') : L('Ábrelo y arrastra aplicaciones al escritorio o a la barra.', 'Open it and drag apps to the desktop or the bar.')}</p><button type="button" data-os="hint">${L('Entendido', 'Got it')}</button></div>`);
  }

  // --- shortcuts on the desktop: they sit on a grid of cells
  function cells() {
    const C = Math.max(1, Math.floor(area_.clientWidth / CELL)), R = Math.max(1, Math.floor(area_.clientHeight / CELL)), used = new Set(), at = {};
    for (const i of panel()?.ic || []) {
      let c = Math.min(i.c, C - 1), r = Math.min(i.r, R - 1), n = 0;
      while (used.has(c + ',' + r) && n++ < C * R) if (++r >= R) { r = 0; c = (c + 1) % C; }
      used.add(c + ',' + r); at[i.k] = [c, r];
    }
    return {at, used, C, R};
  }
  function drawIcons() {
    if (dragging) return;
    const {at} = cells();
    set(icons, alone ? '' : (panel()?.ic || []).map(i => app(i.k)).map((a, n) => a && shown(a) ? `<button type="button" class="sc" id="ic-${a.id}" data-os="open" data-v="${a.id}" data-app="${a.id}" data-ctx="${a.id}" style="left:${at[a.id][0] * CELL}px;top:${at[a.id][1] * CELL}px">${tile(a.id, 'big')}<span>${esc(name(a))}</span></button>` : '').join(''));
  }
  // x, y: where it was dropped; without them the first free cell.
  function putIcon(k, x, y) {
    const p = panel(), rest_ = p.ic.filter(i => i.k !== k), {used: _, C, R} = cells(), taken = new Set(rest_.map(i => i.c + ',' + i.r));
    // Widgets float over the shortcuts, so a cell under a widget is taken only when there is no other.
    const boxes = [...$$('#osgrid .w')].map(el => [el.offsetLeft, el.offsetTop, el.offsetLeft + el.offsetWidth, el.offsetTop + el.offsetHeight]);
    const covered = (c, r) => boxes.some(([l, t, rt, b]) => l < (c + 1) * CELL - 8 && c * CELL + 8 < rt && t < (r + 1) * CELL - 8 && r * CELL + 8 < b);
    let best = null;
    for (let c = 0; c < C; c++) for (let r = 0; r < R; r++) {
      if (taken.has(c + ',' + r)) continue;
      const far = (covered(c, r) ? 1e6 : 0) + (x === undefined ? c * 100 + r : Math.hypot((c + .5) * CELL - x, (r + .5) * CELL - y));
      if (!best || far < best.far) best = {c, r, far};
    }
    if (best) panels.save(p.id, {ic: [...rest_, {k, c: best.c, r: best.r}]});
  }
  const hasIcon = k => panel()?.ic.some(i => i.k === k);
  const removeIcon = k => panels.save(panel().id, {ic: panel().ic.filter(i => i.k !== k)});
  const pin = (k, on) => panels.prefs({pins: on ? [...pins().filter(x => x !== k), k] : pins().filter(x => x !== k)});

  // --- Inicio, search, the account, the activity log and the menus
  // Tickets, cases, devices and addresses are asked of the server, a moment after the typing stops. What is asked for is checked
  // there: company, role, how often, how much.
  let found = null, asking = 0, enter = false;
  function ask() {
    clearTimeout(asking);
    const q = query.trim();
    if (!q) { found = null; enter = false; return; }
    asking = setTimeout(async () => {
      let got;
      try { got = await kit.api('search', {q: q.slice(0, 80)}); } catch (e) { got = {error: e.message}; }
      if (q !== query.trim()) return;
      found = {q, ...got};
      drawMenu();
      if (enter) { enter = false; $('#osres [data-os]')?.click(); }
    }, 220);
  }
  function results() {
    const q = norm(query.trim()), words = q.split(/\s+/), has = s => matches(words, s), s = state();
    const item = (act, v, ic, text, sub = '') => `<button type="button" class="item" data-os="${act}" data-v="${v}">${tile(ic, 'sm')}<span>${text}${sub ? `<small>${sub}</small>` : ''}</span></button>`;
    const group = (title, list) => list.length ? `<h3>${title}</h3>${list.slice(0, 8).join('')}` : '';
    if (!q) return group(L('Aplicaciones', 'Apps'), ['team', 'alerts', 'tickets'].map(app).filter(shown).map(a => item('open', a.id, a.id, esc(name(a))))) +
      group(L('Esperan tu decisión', 'Waiting for you'), serious().map(t => item('ticket', t.number, 'alerts', esc(kit.rule(t.rule)), `#${t.number} · ${esc(t.agent)}`)));
    const ready = found && found.q === query.trim(), d = ready && !found.error ? found : null;
    const local = group(L('Aplicaciones', 'Apps'), APPS.filter(a => shown(a) && has(`${a.name.join(' ')} ${a.also}`)).map(a => item('open', a.id, a.id, esc(name(a))))) +
      group(L('Agentes', 'Agents'), robots().filter(i => has(`${kit.agents.title(i)} agente agent ia ai ${kit.agents.level(i)}`)).map(i => item('agents', i.id, 'team', esc(kit.agents.title(i)), `${kit.agents.level(i)} · ${kit.agents.jobs(i)}`))) +
      group(L('Paneles', 'Panels'), panels.all().filter(p => has(panels.name(p) + ' panel')).map(p => item('panel', p.id, 'mine', esc(panels.name(p)), p.open ? '' : L('Cerrado', 'Closed')))) +
      group('Widgets', Object.entries(bodies).filter(([k, b]) => widgets.usable(k) && has(`${b.name.join(' ')} ${b.desc.join(' ')} widget`)).map(([k, b]) => item('wadd', k, 'mine', esc(L(...b.name)), widgets.has(k) ? L('Ya está en este panel', 'Already on this panel') : L('Añadir al panel', 'Add to the panel'))));
    const data = d ? group(L('Alertas y tickets', 'Alerts and tickets'), d.tickets.map(t => item('ticket', t.number, 'alerts', esc(kit.rule(t.rule)), `#${t.number} · ${esc(t.agent)} · ${t.stage === 'closed' ? L('cerrada', 'closed') : t.stage}`))) +
      group(L('Casos', 'Cases'), kit.allowed('incidentes') ? d.cases.map(c => item('breach', c.number, 'incidents', `${L('Caso', 'Case')} #${c.number}`, esc(kit.rule(c.rule)))) : []) +
      group(L('Equipos', 'Devices'), d.devices.map(a => item('open', 'hosts', 'hosts', `<span class="mono">${esc(a.name)}</span>`, esc(a.platform)))) +
      group(L(`Direcciones (últimos ${d.days} días)`, `Addresses (last ${d.days} days)`), d.addresses.map(a => item(a.ticket ? 'ticket' : 'open', a.ticket || 'hosts', 'vpn', `<span class="mono">${esc(a.address)}</span>`,
        `${a.events} ${a.events === 1 ? L('evento', 'event') : L('eventos', 'events')} · ${a.ticket ? `#${a.ticket}` : L('sin alerta', 'no alert')}`))) : '';
    const note = !ready ? `<p class="mut" role="status">${L('Buscando…', 'Searching…')}</p>` : found.error ? `<p class="mut" role="status">${found.error === 'too_many' ? L('Demasiadas búsquedas seguidas. Espera un momento.', 'Too many searches. Wait a moment.') : L('No se pudieron buscar alertas ni equipos.', 'Alerts and devices could not be searched.')}</p>`
      : d.more.length ? `<p class="mut">${L('Hay más resultados: escribe algo más.', 'There are more results: type a little more.')}</p>` : '';
    return local + data + note || `<p class="mut">${L('Sin resultados', 'No results')}</p>`;
  }
  function start() {
    if (query.trim()) return `<div class="res">${results()}</div>`;
    return `<section><div class="hd"><h3>${L('Aplicaciones', 'Apps')}</h3><span class="mut">${small() ? L('Toca para abrir', 'Tap to open') : L('Clic para abrir. Arrastra al escritorio o a la barra.', 'Click to open. Drag to the desktop or the bar.')}</span></div>
      <div class="apg">${APPS.filter(a => shown(a) && !(a.id === 'account' && kit.allowed('ajustes'))).map(a => `<button type="button" data-os="open" data-v="${a.id}" data-app="${a.id}" data-ctx="${a.id}">${tile(a.id, 'big')}<span>${esc(name(a))}</span>${a.note ? `<small>${L(...a.note)}</small>` : ''}</button>`).join('')}</div></section>
      ${robots().length ? `<section id="osagents"><div class="hd"><h3>${L('Agentes', 'Agents')}</h3><span class="mut">${L('Quién ayuda ahora', 'Who helps now')}</span></div><div class="agrow">${robots().map(i => `<button type="button" class="item" data-os="agents" data-v="${i.id}">${tile('team', 'sm')}<span>${esc(kit.agents.title(i))}<small>${kit.agents.level(i)} · ${kit.agents.jobs(i)}</small></span>${kit.agents.tile(i)}</button>`).join('')}</div></section>` : ''}
      <section><div class="hd"><h3>Widgets</h3><span class="mut">${small() ? L('Toca para añadir o quitar', 'Tap to add or remove') : L('Tarjetas vivas. Arrastra al panel o haz clic.', 'Live cards. Drag to the panel or click.')}</span></div>
      <div class="wg">${Object.entries(bodies).filter(([k]) => widgets.usable(k)).map(([k, b]) => `<div role="button" tabindex="0" class="wcard ${widgets.has(k) ? 'on' : ''}" data-os="wtoggle" data-v="${k}" data-wid="${k}" aria-pressed="${widgets.has(k)}" aria-label="${esc(L(...b.name))}"><div class="pv" inert>${k === 'note' ? icon('file') : b.preview || `<div class="wb">${b.html({})}</div>`}</div><b>${esc(L(...b.name))}</b><small class="mut">${widgets.has(k) ? L('En este panel', 'On this panel') : esc(L(...b.desc))}</small></div>`).join('')}</div></section>`;
  }
  const time = () => new Date().toLocaleString(kit.lang() === 'en' ? 'en-GB' : 'es-ES', {hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short'});
  const foot = () => `<button type="button" class="tr" data-os="peek" aria-label="${L('Mostrar el escritorio', 'Show the desktop')}" title="${L('Mostrar el escritorio', 'Show the desktop')}">${icon('desktop')}</button>
    ${panel()?.ready ? `<button type="button" class="tr" data-os="tabreset" data-v="${panel().id}" aria-label="${L('Restaurar panel', 'Restore panel')}" title="${L('Restaurar panel', 'Restore panel')}">${icon('undo')}</button>` : ''}
    <span class="grow"></span><button type="button" class="tr" data-os="lang">${kit.lang() === 'es' ? 'English' : 'Español'}</button>
    ${kit.allowed('ajustes') ? `<button type="button" class="tr clk" data-os="menu" data-v="log" aria-label="${L('Registro de actividad', 'Activity log')}" title="${L('Registro de actividad', 'Activity log')}"><span id="osclk">${time()}</span></button>` : `<span class="tr clk" id="osclk">${time()}</span>`}`;
  const menuItem = (act, v, ic, text) => `<button type="button" class="item" data-os="${act}" data-v="${v}">${icon(ic)}<span>${text}</span></button>`;
  function menuHtml() {
    const s = state(), k = menu.kind;
    if (k === 'start') return `<div class="pop start" role="dialog" aria-label="${L('Inicio', 'Start')}"><label class="srch">${icon('search')}<input id="osq" autocomplete="off" aria-label="${L('Buscar', 'Search')}" placeholder="${L('Buscar en Ontagio', 'Search Ontagio')}" value="${esc(query)}"></label><div class="scr" id="osres"></div><div class="foot" id="osfoot"></div></div>`;
    if (k === 'find') return `<div class="pop spot" role="dialog" aria-label="${L('Buscar', 'Search')}"><label class="srch">${icon('search')}<input id="osq" autocomplete="off" aria-label="${L('Buscar', 'Search')}" placeholder="${L('Aplicaciones, alertas, equipos, direcciones…', 'Apps, alerts, devices, addresses…')}" value="${esc(query)}"></label><div class="scr res" id="osres"></div></div>`;
    if (k === 'account') return `<div class="pop acc" role="dialog" aria-label="${L('Mi cuenta', 'My account')}"><div><b>${esc(s.org.name)}</b><div class="mut">${esc(s.user.email)}</div></div><div>
      ${['settings', 'account', 'devices', 'plans'].map(app).filter(a => shown(a) && !(a.id === 'account' && kit.allowed('ajustes'))).map(a => menuItem('open', a.id, a.id, esc(name(a)))).join('')}
      ${menuItem('lang', '', 'globe', kit.lang() === 'es' ? 'English' : 'Español')}${kit.allowed('ajustes') ? menuItem('menu', 'log', 'clock', L('Registro de actividad', 'Activity log')) : ''}
      ${menuItem('classic', '', 'desktop', L('Interfaz clásica', 'Classic interface'))}${menuItem('logout', '', 'power', L('Cerrar sesión', 'Sign out'))}</div></div>`;
    if (k === 'log') return `<div class="pop acc wide" role="dialog" aria-label="${L('Registro de actividad', 'Activity log')}"><h3>${L('Registro de actividad', 'Activity log')}</h3><div class="scr">${s.audit.map(a => `<div class="li"><span>${kit.who(a.actor)} <span class="mono">${esc(a.action)}</span> <span class="mono mut">${esc(a.target)}</span></span><span class="mut">${kit.date(a.ts)}</span></div>`).join('')}</div></div>`;
    const at = `left:${clamp(menu.x, 8, innerWidth - 270)}px;${menu.y === undefined ? '' : `bottom:auto;top:${clamp(menu.y, 8, innerHeight - 200)}px`}`;
    if (k === 'tab') return `<div class="pop ctx" role="dialog" aria-label="${L('Opciones del panel', 'Panel options')}" style="${at}">${panels.menu(menu.id, menu.mine).map(([act, ic, text, v]) => menuItem(act, v ?? menu.id, ic, esc(text))).join('')}</div>`;
    const a = app(menu.id);
    return `<div class="pop ctx" role="dialog" aria-label="${esc(name(a))}" style="${at}">${menuItem('open', a.id, a.id, L('Abrir', 'Open'))}${pins().includes(a.id) ? menuItem('unpin', a.id, 'x', L('Quitar de la barra', 'Unpin from the bar')) : menuItem('pin', a.id, 'pin', L('Anclar a la barra', 'Pin to the bar'))}${hasIcon(a.id) ? menuItem('icrm', a.id, 'x', L('Quitar del escritorio', 'Remove from the desktop')) : menuItem('icadd', a.id, 'plus', L('Poner en el escritorio', 'Put on the desktop'))}</div>`;
  }
  // The frame of a menu is made once; only what is inside its list changes while it is open, so that typing is not disturbed.
  function drawMenu() {
    const key = menu && [menu.kind, menu.id, kit.lang()].join();
    if (key !== pop._key) {
      pop._key = key;
      pop.innerHTML = menu ? menuHtml() : '';
      if (menu?.kind === 'find' || menu?.kind === 'start' && !small()) $('#osq').focus();
      else if (menu) $('button', pop)?.focus();
    }
    if (menu?.kind === 'start' || menu?.kind === 'find') set($('#osres'), menu.kind === 'start' ? start() : results());
    if (menu?.kind === 'start') set($('#osfoot'), foot());
  }
  function toggle(next) {
    menu = menu && menu.kind === next.kind && menu.id === next.id ? null : next;
    query = '';
    if (menu?.kind === 'start' && panels.data()?.hinted === false) panels.prefs({hinted: true});
  }

  function draw() {
    drawBar(); drawIcons(); widgets.draw(); drawMenu();
    const w = win('mine');
    if (w) fill(w);
  }
  function chrome() { draw(); remember(); }
  function render(full) {
    root.hidden = false;
    panels.load(state().desk);
    if (!routed) { routed = true; route(); }
    open = open.filter(w => shown(app(w.id)) || (w.el.remove(), false));
    open.forEach(w => fill(w, full));
    chrome();
  }

  const closing = new Set();
  function offerClose(n) {
    if (closing.has(n)) return;
    closing.add(n);
    const send = setTimeout(() => { closing.delete(n); kit.api('tickets/close', {numbers: [n]}).then(() => kit.refresh(), e => { kit.fail(e); kit.refresh(); }); }, 6000);
    offerUndo(L(`Se cierra la alerta #${n}`, `Alert #${n} is being closed`), () => { clearTimeout(send); closing.delete(n); });
  }
  const acts = {
    menu: (v, b) => toggle({kind: v}),
    open: v => show(v),
    agents: v => { show('team', 'ia'); if (v) $(`[data-install="${v}"]`)?.scrollIntoView({block: 'nearest'}); },
    ticket: v => { menu = null; kit.ticket(+v); },
    breach: v => { menu = null; kit.breach(+v); },
    panel: v => { menu = null; panels.choose(+v); },
    dock: v => { const w = win(v); if (w && !w.min && top() === w && !alone) minimise(v); else show(v); },
    apptab: (v, b) => { const w = win(b.closest('.win').dataset.app); w.tab = v; kit.opened(v); fill(w, true); },
    min: (v, b) => minimise(b.closest('.win').dataset.app),
    max: (v, b) => { const w = win(b.closest('.win').dataset.app); if (w.max || w.snap) { w.max = false; w.snap = null; } else w.max = true; focus(w); fill(w); },
    close: (v, b) => close(b.closest('.win').dataset.app),
    peek: () => {
      menu = null;
      const up = open.filter(w => !w.min);
      if (up.length) { peeked = up.map(w => w.id); up.forEach(w => { w.min = 1; place(w); }); }
      else open.forEach(w => { if (peeked.includes(w.id)) { w.min = 0; place(w); fill(w); } });
    },
    pin: v => { menu = null; pin(v, true); }, unpin: v => { menu = null; pin(v, false); },
    icadd: v => { menu = null; putIcon(v); }, icrm: v => { menu = null; removeIcon(v); },
    tab: v => { menu = null; panels.click(+v); },
    tabmenu: (v, b) => toggle({kind: 'tab', id: +v, x: b.getBoundingClientRect().left}),
    tabnew: () => { menu = null; panels.add(); },
    tabren: v => { const at = menu?.mine ? 'mine' : 'bar'; menu = null; drawMenu(); panels.rename(+v, at); },
    minemenu: (v, b) => { const r = b.getBoundingClientRect(); toggle({kind: 'tab', id: +v, mine: true, x: r.right - 260, y: r.bottom + 4}); },
    ...mine.acts,
    wtoggle: v => { if (widgets.has(v)) widgets.remove(v); else widgets.add(v); },
    wadd: v => { menu = null; widgets.add(v); },
    wrm: v => widgets.remove(v),
    netmode: v => { bodies.net.mode(v); widgets.draw(); },
    netzoom: v => bodies.net.zoom(v),
    wfull: v => widgets.toggleFull(v),
    wask: v => kit.agents.askAbout(v, L(...bodies[v].name)),
    // Closing from a widget: a moment to take it back, then the same request as a click in Equipo. Serious ones are never offered.
    wclose: v => offerClose(+v),
    tabdup: v => { menu = null; panels.duplicate(+v); },
    tabexport: v => { menu = null; const p = panels.get(+v); if (p) exporter.open(p.id, panels.name(p)); },
    tabclose: v => { menu = null; panels.close(+v); },
    tabreset: v => { menu = null; panels.reset(+v); },
    tabdel: v => { menu = null; panels.remove(+v); },
    lang: () => kit.setLang(kit.lang() === 'es' ? 'en' : 'es'),
    hint: () => panels.prefs({hinted: true}),
    undo: () => { const f = undoFn; noUndo(); f?.(); },
    classic: () => kit.classic(true),
    logout: () => kit.logout(),
  };

  // --- events
  document.addEventListener('click', e => {
    if (root.hidden) return;
    if (swallow) { swallow = false; return; }
    const b = e.target.closest('[data-os]');
    if (b) { acts[b.dataset.os](b.dataset.v, b); if (root.hidden || !state()) return; chrome(); }
    else if (menu && !e.target.closest('.pop')) { menu = null; chrome(); }
  });
  document.addEventListener('contextmenu', e => {
    if (root.hidden || alone) return;
    const t = e.target.closest('[id^=ostab-]'), a = e.target.closest('[data-ctx]');
    if (!t && !a) return;
    e.preventDefault();
    const at = (t || a).getBoundingClientRect();
    menu = t ? {kind: 'tab', id: +t.dataset.v, x: at.left} : {kind: 'app', id: a.dataset.ctx, x: e.clientX || at.left, y: e.clientY || at.top};
    chrome();
  });
  document.addEventListener('input', e => {
    if (e.target.id === 'osq') { query = e.target.value; enter = false; ask(); drawMenu(); }
    if (e.target.id === 'ostabname') panels.typed(e.target.value);
  });
  document.addEventListener('focusout', e => { if (e.target.id === 'ostabname' && e.target.isConnected) panels.renamed(true); });
  // Drag an app from Inicio, the bar or the desktop: a shortcut on the desktop, or a pin in the bar. Above the other handlers of a press.
  root.addEventListener('pointerdown', e => {
    const at = e.target.closest('[data-app]:not(.win)');
    if (e.button || !at || small() || alone) return;
    const k = at.dataset.app, onDesk = at.classList.contains('sc'), x0 = e.clientX, y0 = e.clientY;
    let ghost = null, to = '';
    follow(e, q => {
      if (!ghost && Math.hypot(q.clientX - x0, q.clientY - y0) < 6) return;
      if (!ghost) {
        dragging = true; root.classList.add('dragging');
        ghost = document.createElement('div'); ghost.id = 'osghost'; ghost.innerHTML = tile(k, 'big') + `<span>${esc(name(app(k)))}</span>`; document.body.append(ghost);
        $('.pop', pop)?.classList.add('fade');
      }
      ghost.style.left = q.clientX - 46 + 'px'; ghost.style.top = q.clientY - 36 + 'px';
      const under = document.elementsFromPoint(q.clientX, q.clientY).find(n => !n.closest('.pop') && n !== ghost && !ghost.contains(n));
      to = under?.closest('#osbar') ? 'bar' : under?.closest('#osdesk') && !under.closest('.win') ? 'desk' : '';
      bar.classList.toggle('drop', to === 'bar');
    }, q => {
      if (!ghost) return;
      ghost.remove(); bar.classList.remove('drop'); root.classList.remove('dragging'); dragging = false; eat();
      if (q.type !== 'pointerup' || !to) { $('.pop', pop)?.classList.remove('fade'); return; }
      menu = null;
      if (to === 'bar') pin(k, true);
      else { const b = area_.getBoundingClientRect(); putIcon(k, q.clientX - b.left, q.clientY - b.top); }
      if (to === 'desk' && !onDesk && !hasIcon(k)) putIcon(k);
      chrome();
    });
    e.preventDefault();
  });
  root.addEventListener('pointerdown', e => {
    const card = e.target.closest('[data-wid]');
    if (e.button || !card || small()) return;
    const id = card.dataset.wid, x0 = e.clientX, y0 = e.clientY;
    let held = null;
    follow(e, q => {
      if (!held && Math.hypot(q.clientX - x0, q.clientY - y0) < 6) return;
      if (!held) { held = widgets.carry(id); $('.pop', pop)?.classList.add('fade'); root.classList.add('dragging'); }
      const under = document.elementsFromPoint(q.clientX, q.clientY).find(n => !n.closest('.pop') && !n.closest('#osghost') && n.id !== 'osdrop');
      held.move(q, !!under?.closest('#osdesk') && !under.closest('.win'));
    }, q => {
      if (!held) return;
      eat(); root.classList.remove('dragging');
      if (q.type === 'pointerup') { const was = menu; menu = null; if (held.drop()) { chrome(); return; } menu = was; } else held.cancel();
      $('.pop', pop)?.classList.remove('fade'); chrome();
    });
    e.preventDefault();
  });
  root.addEventListener('pointerdown', e => { const el = e.target.closest('.win'); if (el) { const w = win(el.dataset.app); if (w && top() !== w) { focus(w); chrome(); } } });
  root.addEventListener('dblclick', e => { const h = e.target.closest('.win>header'); if (h && !e.target.closest('button') && !small() && !win(h.parentNode.dataset.app).alone) { acts.max('', h); chrome(); } });

  document.addEventListener('keydown', e => {
    if (root.hidden || document.querySelector('dialog[open]')) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && !alone) { e.preventDefault(); if (menu?.kind !== 'find') toggle({kind: 'find'}); chrome(); $('#osq').focus(); return; }
    if (e.altKey && e.shiftKey && /^Digit[1-9]$/.test(e.code) && !alone) { e.preventDefault(); const p = panels.shown()[+e.code[5] - 1]; if (p) panels.choose(p.id); return; }
    if (e.target.id === 'ostabname') { if (e.key === 'Enter' || e.key === 'Escape') { e.preventDefault(); panels.renamed(e.key === 'Enter'); } return; }
    if (e.key === 'F2' && e.target.id?.startsWith('ostab-')) { e.preventDefault(); panels.rename(+e.target.dataset.v); return; }
    if (e.key === 'Escape' && menu) { const from = {find: '#osfindb', account: '#osacc', tab: '#ostabm'}[menu.kind] || '#ostart'; menu = null; chrome(); $(from)?.focus(); return; }
    if (e.key === 'Enter' && e.target.id === 'osq') { const first = $('#osres [data-os]'); if (first) first.click(); else if (query.trim() && found?.q !== query.trim()) enter = true; return; }
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.target.closest('.pop')) {
      const list = [$('#osq'), ...$$('#ospop .item,#ospop .apg button')].filter(Boolean), i = list.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1);
      if (list.length) { e.preventDefault(); list[clamp(i, 0, list.length - 1)].focus(); }
      return;
    }
    const d = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
    if (!d || !e.target.matches('.win>header') || small()) return;
    const w = win(e.target.parentNode.dataset.app), {W, H} = area();
    if (w.alone) return;
    e.preventDefault();
    if (w.max || w.snap) { w.max = false; w.snap = null; }
    if (e.shiftKey) { w.w = clamp(w.w + d[0] * 24, MIN_W, W); w.h = clamp(w.h + d[1] * 24, MIN_H, H); }
    else { w.x = clamp(w.x + d[0] * 24, 0, Math.max(0, W - w.w)); w.y = clamp(w.y + d[1] * 24, 0, Math.max(0, H - w.h)); }
    place(w);
  });

  // Move by the title bar; a side gives half, a corner a quarter, the top all. Resize from the 4 sides and 4 corners.
  function zone(x, y) {
    const {W, H} = area(), l = x < 12, r = x > W - 12;
    if (l || r) { const w = W / 2, q = y < H * .22 ? 0 : y > H * .78 ? 1 : -1; return [l ? 0 : w, q === 1 ? H / 2 : 0, w, q < 0 ? H : H / 2]; }
    return y < 8 ? 'max' : null;
  }
  const preview = r => { snap.hidden = !r; if (r) { const {W, H} = area(), [x, y, w, h] = r === 'max' ? [0, 0, W, H] : r; Object.assign(snap.style, {left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px', zIndex: z}); } };
  root.addEventListener('pointerdown', e => {
    const el = e.target.closest('.win'), handle = e.target.closest('.rz'), head = e.target.closest('.win>header');
    if (e.button || !el || small() || !handle && (!head || e.target.closest('button'))) return;
    const w = win(el.dataset.app);
    if (w.alone) return;
    const box = () => ({x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight});
    let o = box(), sx = e.clientX, sy = e.clientY, moved = false, target = null;
    const side = handle?.dataset.r, {W, H} = area();
    const move = q => {
      const dx = q.clientX - sx, dy = q.clientY - sy;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 4) return;
      if (!moved) {
        moved = true;
        if (side) { Object.assign(w, o); w.max = false; w.snap = null; }
        else if (w.max || w.snap) {           // dragged away: the size from before comes back under the pointer
          const part = (sx - o.x) / o.w; w.max = false; w.snap = null; o = {x: sx - w.w * part, y: o.y, w: w.w, h: w.h};
        }
        root.classList.add('dragging');
      }
      if (side) {
        if (side.includes('e')) w.w = clamp(o.w + dx, MIN_W, W - o.x);
        if (side.includes('s')) w.h = clamp(o.h + dy, MIN_H, H - o.y);
        if (side.includes('w')) { w.w = clamp(o.w - dx, MIN_W, o.x + o.w); w.x = o.x + o.w - w.w; }
        if (side.includes('n')) { w.h = clamp(o.h - dy, MIN_H, o.y + o.h); w.y = o.y + o.h - w.h; }
      } else {
        w.x = o.x + dx; w.y = clamp(o.y + dy, 0, H - 46);
        const r = desktop.getBoundingClientRect(); target = zone(q.clientX - r.left, q.clientY - r.top); preview(target);
      }
      place(w);
    };
    const end = q => {
      removeEventListener('pointermove', move); removeEventListener('pointerup', end); removeEventListener('pointercancel', end);
      root.classList.remove('dragging'); preview(null);
      if (moved && !side && q.type === 'pointerup' && target) { if (target === 'max') w.max = true; else w.snap = target; }
      if (moved) { place(w); fill(w); }
    };
    e.preventDefault(); $('header', el).focus({preventScroll: true});
    addEventListener('pointermove', move); addEventListener('pointerup', end); addEventListener('pointercancel', end);
  });

  // A smaller browser window: the app windows are brought inside it, so that no corner is under the bar.
  addEventListener('resize', () => {
    if (root.hidden || !state()) return;
    const {W, H} = area();
    open.forEach(w => { w.snap = null; w.w = Math.min(w.w, W); w.h = Math.min(w.h, H); w.x = clamp(w.x, 0, W - w.w); w.y = clamp(w.y, 0, H - w.h); place(w); });
    draw();
  });
  addEventListener('hashchange', () => { if (!root.hidden && state()) { route(); render(); } });
  setInterval(() => { if (!root.hidden && state()) { const c = $('#osclk'); if (c) c.textContent = time(); } }, 5000);

  return {
    render,
    open: page => { const a = APPS.find(x => x.page === page || x.tabs?.some(t => t.page === page)); if (a) { show(a.id, page); chrome(); } },
    undo: offerUndo, hold: v => widgets.hold(v),
    offline: v => { if (offline === v) return; offline = v; if (state()) drawBar(); },
    reset() {
      open.forEach(w => w.el.remove()); open = []; menu = null; routed = false; alone = null; panels.forget(); widgets.reset(); mine.reset(); noUndo();
      for (const el of [bar, pop, icons, find, hint]) { el.innerHTML = ''; el._html = null; el._key = null; }
      root.hidden = true;
    },
  };
}
