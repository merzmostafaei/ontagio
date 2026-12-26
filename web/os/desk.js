// The desktop of SOC OS: bottom bar, Start menu and app windows. The pages inside the windows are those of app.js.
// Addresses: /#tickets opens that window on the desktop; /#pantalla-tickets shows that app alone (for another screen).

const P = {
  dashboard: 'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z', alerts: 'M12 4a5 5 0 0 0-5 5v4l-2 3h14l-2-3V9a5 5 0 0 0-5-5zM10 19a2 2 0 0 0 4 0',
  tickets: 'M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z', incidents: 'M12 3l8 3v6c0 4.5-3.3 7.6-8 9-4.7-1.4-8-4.5-8-9V6zM12 8v4.5M12 16v.1',
  hosts: 'M4 5h16v6H4zM4 13h16v6H4zM7.5 8h.1M7.5 16h.1M12 8h5M12 16h5', vpn: 'M8 11V8a4 4 0 0 1 8 0v3M5 11h14v9H5zM12 14.5v2',
  console: 'M4 5h16v14H4zM7.5 9.5l3 2.5-3 2.5M12.5 15H16', ai: 'M12 3v3M7 6h10a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM9.5 10.5v1.5M14.5 10.5v1.5M8 20.5h8M2.5 10v3M21.5 10v3',
  guide: 'M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zM12 6.5v13', settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  soc: 'M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20c0-3.5 2.5-6 6-6s6 2.5 6 6M16 6a3 3 0 0 1 0 6M18 14c2 1 3 3 3 6', plans: 'M4 7h16v11H4zM4 11h16',
  people: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM5 21c0-4 3-7 7-7s7 3 7 7', devices: 'M3 5h13v10H3zM7 19h6M18 9h3v11h-3z', account: 'M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L20 20', x: 'M5 5l14 14M19 5L5 19', min: 'M5 12h14', max: 'M5 5h14v14H5z', rest: 'M8 8V4h12v12h-4M4 8h12v12H4z',
  check: 'M5 12.5l4.5 4.5L19 7.5', globe: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18', out: 'M10 5H5v14h14v-5M14 4h6v6M20 4l-9 9', power: 'M12 3v9M7 6a8 8 0 1 0 10 0',
};
export const icon = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[n]}"/></svg>`;
const tile = n => `<span class="tile">${icon(n)}</span>`;

// id is the address; page is the section of app.js that fills the window.
export const APPS = [
  {id: 'alerts', page: 'alertas', name: ['Alertas', 'Alerts'], dock: true},
  {id: 'tickets', page: 'tickets', name: ['Tickets', 'Tickets'], dock: true, w: 1060},
  {id: 'incidents', page: 'incidentes', name: ['Incidentes', 'Incidents'], dock: true},
  {id: 'hosts', page: 'agentes', name: ['Equipos', 'Devices'], dock: true},
  {id: 'vpn', page: 'vpn', name: ['VPN', 'VPN'], dock: true},
  {id: 'console', page: 'respuesta', name: ['Consola', 'Console'], dock: true, note: ['simulación', 'simulation']},
  {id: 'ai', page: 'ia', name: ['IA', 'AI'], dock: true},
  {id: 'guide', page: 'guia', name: ['Guía', 'Guide'], dock: true},
  {id: 'soc', page: 'soc', name: ['Mesa SOC', 'SOC desk']},
  {id: 'settings', page: 'ajustes', name: ['Ajustes', 'Settings']},
  {id: 'plans', page: 'planes', name: ['Plan', 'Plan']},
  {id: 'people', page: 'personas', name: ['Personas', 'People']},
  {id: 'devices', page: 'dispositivos', name: ['Mis dispositivos', 'My devices']},
  {id: 'account', page: 'cuenta', name: ['Mi cuenta', 'My account']},
];
const MIN_W = 320, MIN_H = 200, RZ = ['n', 'e', 's', 'w', 'ne', 'nw', 'se', 'sw'].map(d => `<div class="rz" data-r="${d}"></div>`).join('');
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const small = () => innerWidth <= 600;
const norm = s => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');

export function createDesk(kit) {
  const {L, esc, $, $$, state} = kit;
  const root = $('#os'), desktop = $('#osdesk'), wins = $('#oswins'), bar = $('#osbar'), pop = $('#ospop'), snap = $('#ossnap');
  let open = [], menu = '', query = '', z = 1, alone = null, routed = false, offline = false;
  const app = id => APPS.find(a => a.id === id), shown = a => kit.allowed(a.page), name = a => L(...a.name);
  const top = () => open.filter(w => !w.min).sort((a, b) => b.z - a.z)[0];
  const win = id => open.find(w => w.id === id);
  const serious = () => state().tickets.filter(t => t.stage !== 'closed' && ['high', 'critical'].includes(t.severity));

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
    el.innerHTML = `<header tabindex="0">${icon(w.id)}<h2 id="wt-${w.id}"></h2><button type="button" data-os="min">${icon('min')}</button><button type="button" data-os="max" class="mx"></button><button type="button" data-os="close" class="cx">${icon('x')}</button></header><div class="bd"></div>${RZ}`;
    el.setAttribute('aria-labelledby', `wt-${w.id}`);
    w.el = el; wins.appendChild(el);
  }
  // A window keeps its element, so that a refresh does not move its scroll, and one window never redraws another.
  function fill(w, force) {
    const a = app(w.id), body = $('.bd', w.el), title = name(a) + (a.note ? ` · ${L(...a.note)}` : '');
    $('h2', w.el).textContent = title;
    $('header', w.el).setAttribute('aria-label', `${title}. ${L('Flechas para mover, Mayús y flechas para cambiar el tamaño', 'Arrows move it, Shift and arrows resize it')}`);
    for (const [act, es, en] of [['min', 'Minimizar', 'Minimise'], ['max', w.max ? 'Restaurar' : 'Maximizar', w.max ? 'Restore' : 'Maximise'], ['close', 'Cerrar', 'Close']]) $(`[data-os=${act}]`, w.el).setAttribute('aria-label', L(es, en));
    $('[data-os=max]', w.el).innerHTML = icon(w.max ? 'rest' : 'max');
    if (w.min) return;
    const html = kit.page(a.page);
    if (!force && body.contains(document.activeElement) && document.activeElement.matches('input,textarea,select')) return;      // somebody is typing
    if (html === w.html && !force) return;
    const y = body.scrollTop; body.innerHTML = html; w.html = html; body.scrollTop = y;
  }
  function focus(w, silent) {
    const was = top();
    w.min = 0; if (was !== w) w.z = ++z;
    place(w);
    if (was !== w && !silent) kit.opened(app(w.id).page);
  }
  function show(id) {
    const a = app(id);
    if (!a || !shown(a)) return;
    menu = '';
    if (alone && alone !== id) return;
    let w = win(id);
    if (!w) {
      const {W, H} = area(), n = open.length % 5, width = Math.min(W - 24, Math.max(560, Math.min(a.w || 920, W * .74))), height = Math.min(H - 16, Math.max(380, H * .84));
      w = {id, w: width, h: height, x: clamp((W - width) / 2 + n * 28 - 40, 8, Math.max(8, W - width - 8)), y: clamp((H - height) / 2 + n * 22 - 30, 6, Math.max(6, H - height - 6)), z: ++z, alone: alone === id};
      open.push(w); build(w); place(w);
      kit.opened(a.page);
      w.el.classList.add('pop-in');
    } else focus(w);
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

  // --- the bar
  function drawBar() {
    const s = state(), t = top(), n = serious().length, alerts = s.tickets.filter(x => x.stage !== 'closed').length;
    const dock = APPS.filter(a => shown(a) && (alone ? a.id === alone : a.dock || win(a.id) && a.id !== 'settings'));          // Ajustes has its own button
    const now = new Date(), loc = kit.lang() === 'en' ? 'en-GB' : 'es-ES';
    const html = `<div class="l">${alone ? `<span class="logo">O</span><b class="scn">${esc(name(app(alone)))}</b>` : `<button type="button" id="ostart" data-os="menu" data-v="start" aria-expanded="${menu === 'start'}" aria-label="${L('Inicio', 'Start')}"><span class="logo">O</span><span class="lg">${L('Inicio', 'Start')}</span></button>`}</div>
      <div class="c">${dock.map(a => `<button type="button" class="dk ${win(a.id) ? 'on' : ''} ${t?.id === a.id ? 'top' : ''}" id="dk-${a.id}" data-os="dock" data-v="${a.id}" title="${esc(name(a))}">${tile(a.id)}<span>${esc(name(a))}</span>${a.id === 'alerts' && alerts ? `<b class="bdg ${n ? '' : 'calm'}">${alerts}</b>` : ''}</button>`).join('')}</div>
      <div class="r">${s.demo ? '<span class="demo" id="osdemo">DEMO</span>' : ''}${offline ? `<span class="off" role="status">${L('Sin conexión', 'No connection')}</span>` : ''}
        <button type="button" class="tr al ${n ? '' : 'none'}" id="osal" data-os="dock" data-v="alerts" aria-label="${n} ${L('alertas graves', 'serious alerts')}">${icon(n ? 'alerts' : 'check')}${n ? `<b>${n}</b>` : ''}<span class="lg">${n ? L('graves', 'serious') : L('en calma', 'all calm')}</span></button>
        <button type="button" class="tr ln" data-l="${kit.lang() === 'es' ? 'en' : 'es'}" title="${kit.lang() === 'es' ? 'English' : 'Español'}">${kit.lang().toUpperCase()}</button>
        ${kit.allowed('ajustes') && !alone ? `<button type="button" class="tr st" id="osset" data-os="dock" data-v="settings" aria-label="${L('Ajustes', 'Settings')}" title="${L('Ajustes', 'Settings')}">${icon('settings')}</button>` : ''}
        <button type="button" class="tr" id="osacc" data-os="menu" data-v="account" aria-expanded="${menu === 'account'}" aria-label="${L('Mi cuenta', 'My account')}"><span class="av">${esc(s.org.name.slice(0, 1).toUpperCase())}</span></button>
        <span class="tr clk" id="osclk"><b>${now.toLocaleTimeString(loc, {hour: '2-digit', minute: '2-digit'})}</b>${now.toLocaleDateString(loc, {day: 'numeric', month: 'short'})}</span>
        ${alone ? '' : `<button type="button" id="ospeek" data-os="peek" aria-label="${L('Mostrar el escritorio', 'Show the desktop')}" title="${L('Mostrar el escritorio', 'Show the desktop')}"></button>`}</div>`;
    if (bar._html === html) return;
    const focused = document.activeElement?.id, inside = bar.contains(document.activeElement);
    bar.innerHTML = html; bar._html = html;
    if (inside && focused) $('#' + focused)?.focus();
  }

  // --- Start menu and account menu
  function results() {
    const q = norm(query.trim()), has = s => norm(s).includes(q), s = state();
    const apps = APPS.filter(a => shown(a) && (!q || has(name(a))));
    const alerts = q ? s.tickets.filter(t => has(`#${t.number} ${kit.rule(t.rule)} ${t.agent}`)).slice(0, 8) : [];
    const hosts = q ? s.agents.filter(a => has(a.name)).slice(0, 8) : [];
    return (apps.length ? `<h3>${L('Aplicaciones', 'Apps')}</h3><div class="gal">${apps.map(a => `<button type="button" data-os="open" data-v="${a.id}">${tile(a.id)}<span>${esc(name(a))}${a.note ? `<small>${L(...a.note)}</small>` : ''}</span></button>`).join('')}</div>` : '') +
      (alerts.length ? `<h3>${L('Alertas', 'Alerts')}</h3>${alerts.map(t => `<button type="button" class="item" data-os="ticket" data-v="${t.number}">${tile('alerts')}<span>#${t.number} ${esc(kit.rule(t.rule))} · ${esc(t.agent)}</span></button>`).join('')}` : '') +
      (hosts.length ? `<h3>${L('Equipos', 'Devices')}</h3>${hosts.map(a => `<button type="button" class="item" data-os="open" data-v="hosts">${tile('hosts')}<span class="mono">${esc(a.name)}</span></button>`).join('')}` : '') ||
      `<p class="mut">${L('Sin resultados', 'No results')}</p>`;
  }
  function drawMenu() {
    if (menu === pop._menu && kit.lang() === pop._lang) return;
    pop._menu = menu; pop._lang = kit.lang();
    if (!menu) { pop.innerHTML = ''; return; }
    if (menu === 'start') {
      pop.innerHTML = `<div class="pop start" role="dialog" aria-label="${L('Inicio', 'Start')}"><label class="srch">${icon('search')}<input id="osq" autocomplete="off" aria-label="${L('Buscar', 'Search')}" placeholder="${L('Busca aplicaciones, alertas o equipos', 'Search apps, alerts or devices')}" value="${esc(query)}"></label><div class="scr" id="osres">${results()}</div></div>`;
      if (!small()) $('#osq').focus();
    } else {
      const s = state(), item = (act, v, ic, text) => `<button type="button" class="item" data-os="${act}" data-v="${v}">${icon(ic)}${text}</button>`;
      pop.innerHTML = `<div class="pop acc" role="dialog" aria-label="${L('Mi cuenta', 'My account')}"><div><b>${esc(s.org.name)}</b><div class="mut">${esc(s.user.email)}</div></div><div>
        ${['settings', 'account', 'devices', 'plans'].map(app).filter(a => shown(a) && !(a.id === 'account' && kit.allowed('ajustes'))).map(a => item('open', a.id, a.id, esc(name(a)))).join('')}
        ${item('classic', '', 'dashboard', L('Interfaz clásica', 'Classic interface'))}${item('logout', '', 'power', L('Cerrar sesión', 'Sign out'))}</div></div>`;
      $('button', pop).focus();
    }
  }
  function chrome() { drawBar(); drawMenu(); remember(); }

  function render(force) {
    root.hidden = false; document.documentElement.lang = kit.lang();
    if (!routed) { routed = true; route(); }
    open.filter(w => !shown(app(w.id))).forEach(w => close(w.id));
    const t = top();
    open.forEach(w => { fill(w, force && w === t); place(w); });
    pop._lang = null;                     // the menu is drawn again in the right language and with the newest numbers
    if (menu === 'start' && $('#osres')) { pop._lang = kit.lang(); $('#osres').innerHTML = results(); }
    chrome();
  }

  // --- events
  const acts = {
    menu: v => { menu = menu === v ? '' : v; query = ''; chrome(); if (!menu) $(v === 'start' ? '#ostart' : '#osacc')?.focus(); },
    open: v => show(v), ticket: v => { menu = ''; chrome(); kit.ticket(+v); },
    dock: v => { const w = win(v); if (w && !w.min && top() === w && !w.alone) minimise(v); else show(v); },
    min: (v, el) => minimise(el.closest('.win').dataset.app), close: (v, el) => close(el.closest('.win').dataset.app),
    max: (v, el) => { const w = win(el.closest('.win').dataset.app); w.max = !w.max; w.snap = null; focus(w); fill(w); chrome(); },
    peek: () => { const seen = open.filter(w => !w.min); if (seen.length) { seen.forEach(w => { w.peek = 1; w.min = 1; place(w); }); } else open.forEach(w => { if (w.peek) { w.min = 0; delete w.peek; place(w); fill(w); } }); chrome(); },
    classic: () => kit.classic(true), logout: () => kit.logout(),
  };
  root.addEventListener('click', e => {
    const b = e.target.closest('[data-os]');
    if (b) acts[b.dataset.os]?.(b.dataset.v, b);
    else if (menu && !e.target.closest('.pop')) { menu = ''; chrome(); }
  });
  root.addEventListener('input', e => { if (e.target.id === 'osq') { query = e.target.value; $('#osres').innerHTML = results(); } });
  root.addEventListener('pointerdown', e => { const el = e.target.closest('.win'); if (!el) return; const w = win(el.dataset.app); if (top() !== w) { focus(w); fill(w); chrome(); } }, true);
  root.addEventListener('dblclick', e => { const h = e.target.closest('.win>header'); if (h && !e.target.closest('button') && !small() && !win(h.parentNode.dataset.app).alone) acts.max('', h); });

  document.addEventListener('keydown', e => {
    if (root.hidden || document.querySelector('dialog[open]')) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && !alone) { e.preventDefault(); menu = 'start'; query = ''; pop._menu = null; chrome(); $('#osq').focus(); return; }
    if (e.key === 'Escape' && menu) { const from = menu === 'start' ? '#ostart' : '#osacc'; menu = ''; chrome(); $(from)?.focus(); return; }
    if (e.key === 'Enter' && e.target.id === 'osq') { $('#osres [data-os]')?.click(); return; }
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
    if (root.hidden) return;
    const {W, H} = area();
    open.forEach(w => { w.snap = null; w.w = Math.min(w.w, W); w.h = Math.min(w.h, H); w.x = clamp(w.x, 0, W - w.w); w.y = clamp(w.y, 0, H - w.h); place(w); });
  });
  addEventListener('hashchange', () => { if (!root.hidden && state()) { route(); render(); } });
  setInterval(() => { if (!root.hidden && state()) drawBar(); }, 5000);

  return {
    render, open: page => { const a = APPS.find(x => x.page === page); if (a) show(a.id); },
    offline: v => { offline = v; if (state()) drawBar(); },
    reset() { open.forEach(w => w.el.remove()); open = []; menu = ''; routed = false; alone = null; bar.innerHTML = pop.innerHTML = ''; bar._html = null; pop._menu = null; root.hidden = true; },
  };
}
