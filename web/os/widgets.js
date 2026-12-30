// The floating widgets of the panel: move, resize from 8 sides, bring to front, snap to edges, fill an empty gap, drag from Inicio,
// remove with undo. Positions are kept as fractions of the free area, so a layout fits every screen size.
import {icon, tile, clamp, small, follow} from './base.js';

const M = 5, MINW = 190, MINH = 120;
const RZ = ['n', 'e', 's', 'w', 'ne', 'nw', 'se', 'sw'].map(d => `<div class="rz" data-r="${d}"></div>`).join('');
const byPlace = (a, b) => a.y - b.y || a.x - b.x;
const hit = (a, b) => a.x < b.x + b.w - 3 && b.x < a.x + a.w - 3 && a.y < b.y + b.h - 3 && b.y < a.y + a.h - 3;
const round = v => Math.round(clamp(v, 0, 1) * 1e5) / 1e5;

// edges click into line with the desktop and with the neighbours
function magnet(r, l, sides, W, H) {
  const near = (v, to) => { let best = null; for (const q of to) if (Math.abs(q - v) <= 10 && (best === null || Math.abs(q - v) < Math.abs(best - v))) best = q; return best; };
  const X = [0, W, ...l.flatMap(o => [o.x, o.x + o.w])], Y = [0, H, ...l.flatMap(o => [o.y, o.y + o.h])];
  let q;
  if (!sides) {
    if ((q = near(r.x, X)) !== null) r.x = q; else if ((q = near(r.x + r.w, X)) !== null) r.x = q - r.w;
    if ((q = near(r.y, Y)) !== null) r.y = q; else if ((q = near(r.y + r.h, Y)) !== null) r.y = q - r.h;
    return r;
  }
  if (sides.includes('e') && (q = near(r.x + r.w, X)) !== null && q - r.x >= MINW) r.w = q - r.x;
  if (sides.includes('w') && (q = near(r.x, X)) !== null && r.x + r.w - q >= MINW) { r.w += r.x - q; r.x = q; }
  if (sides.includes('s') && (q = near(r.y + r.h, Y)) !== null && q - r.y >= MINH) r.h = q - r.y;
  if (sides.includes('n') && (q = near(r.y, Y)) !== null && r.y + r.h - q >= MINH) { r.h += r.y - q; r.y = q; }
  return r;
}
// the largest empty rectangle, around the pointer if given
function gap(l, W, H, x, y) {
  const marks = (v, max) => [...new Set([0, max, ...v.map(Math.round)])].filter(q => q >= 0 && q <= max).sort((a, b) => a - b);
  const X = marks(l.flatMap(o => [o.x, o.x + o.w]), W), Y = marks(l.flatMap(o => [o.y, o.y + o.h]), H);
  let best = null;
  for (const a of X) for (const b of X) {
    if (b - a < MINW || x !== undefined && (a > x || b < x)) continue;
    for (const c of Y) for (const d of Y) {
      if (d - c < MINH || y !== undefined && (c > y || d < y) || best && (b - a) * (d - c) <= best.w * best.h) continue;
      const r = {x: a, y: c, w: b - a, h: d - c};
      if (!l.some(o => hit(o, r))) best = r;
    }
  }
  return best;
}

export function createWidgets(c) {
  const {L, esc, $, panels, bodies} = c;
  const layer = $('#osgrid'), drop = $('#osdrop');
  let busy = false, full = null, z = 1, noteTimer = 0;
  const els = new Map();
  const size = () => ({W: layer.clientWidth, H: layer.clientHeight});
  const items = () => panels.current()?.w || [];
  const usable = id => bodies[id] && bodies[id].show();
  const shown = () => items().filter(i => usable(i.id));
  const has = id => items().some(i => i.id === id);
  const px = r => { const {W, H} = size(), w = Math.min(W, Math.max(MINW, r.w * W)), h = Math.min(H, Math.max(MINH, r.h * H)); return {id: r.id, x: clamp(r.x * W, 0, W - w), y: clamp(r.y * H, 0, Math.max(0, H - h)), w, h}; };
  const rects = but => shown().filter(o => o.id !== but).map(px);
  // Where shortcuts stand at the left, their column is not an empty gap: the ready panel leaves the same room.
  const column = () => panels.current()?.ic.some(i => !i.c) ? [{x: 0, y: 0, w: Math.max(small() ? 0 : $('#osics .sc')?.offsetWidth || 0, size().W * .08), h: size().H}] : [];
  const lay = (el, r) => Object.assign(el.style, {left: r.x + M + 'px', top: r.y + M + 'px', width: r.w - 2 * M + 'px', height: r.h - 2 * M + 'px'});
  const save = (list, p = panels.current()) => panels.save(p.id, {w: list});
  // r in pixels; prev: the size from before a snap, given back when it is dragged away.
  function put(id, r, prev) {
    const {W, H} = size(), list = items().map(i => ({...i})), found = list.find(i => i.id === id) || (list.push({id}), list.at(-1));
    z = Math.max(z, ...list.map(i => i.z || 0)) + 1;
    Object.assign(found, {x: round(r.x / W), y: round(r.y / H), w: round(r.w / W), h: round(r.h / H), z});
    if (prev) found.prev = {w: round(prev.w / W), h: round(prev.h / H)}; else delete found.prev;
    save(list);
  }
  const zone = r => { drop.hidden = !r; if (r) lay(drop, r); };
  function edge(x, y) {
    const {W, H} = size(), l = x < 12, r = x > W - 12;
    if (l || r) { const w = W / 2, q = y < H * .22 ? 0 : y > H * .78 ? 1 : -1; return {x: l ? 0 : w, y: q === 1 ? H / 2 : 0, w, h: q < 0 ? H : H / 2}; }
    return y < 6 ? {x: 0, y: 0, w: W, h: H} : null;
  }
  // what a drop at the pointer does: snap to an edge, fill the gap under it, or null: stay where it floats
  function landing(r, x, y, l) {
    const e = edge(x, y);
    if (e) return e;
    if (l.some(o => x >= o.x && x <= o.x + o.w && y >= o.y && y <= o.y + o.h)) return null;
    const {W, H} = size(), g = gap([...l, ...column()], W, H, x, y);
    return g && g.w * g.h <= 3.2 * r.w * r.h ? g : null;
  }
  const flash = id => { const el = els.get(id); if (!el) return; if (small()) el.scrollIntoView({block: 'nearest'}); el.classList.add('new'); setTimeout(() => el.classList.remove('new'), 1200); };

  function add(id) {
    if (!has(id)) {
      const {W, H} = size(), [w, h] = bodies[id].size, l = rects(id);
      let g = small() ? null : gap([...l, ...column()], W, H);
      if (g && g.w * g.h > 3.2 * w * h) g = {x: g.x, y: g.y, w: Math.min(w, g.w), h: Math.min(h, g.h)};
      const n = l.length % 5 * 26;
      put(id, g || {x: clamp((W - w) / 2 + n - 50, 0, W), y: clamp((H - h) / 2 + n - 50, 0, H), w: Math.min(w, W), h: Math.min(h, H)});
    }
    flash(id);
  }
  function remove(id) {
    const p = panels.current(), before = items();
    if (full === id) full = null;
    save(before.filter(i => i.id !== id), p);
    c.undo(L('Widget quitado', 'Widget removed'), () => save(before, p));
  }
  const toggleFull = id => { full = full === id ? null : id; draw(); };
  function front(id) {
    const list = items(), o = list.find(i => i.id === id), top = Math.max(0, ...list.map(i => i.z || 0));
    if (o && (o.z || 0) < top) save(list.map(i => i.id === id ? {...i, z: top + 1} : i));
  }

  function build(id) {
    const el = document.createElement('section');
    el.className = 'w'; el.dataset.w = id;
    el.innerHTML = `<header tabindex="0" id="wh-${id}"><span class="grip" aria-hidden="true"></span><b></b>${c.canAsk(id) ? `<button type="button" data-os="wask" data-v="${id}">✦</button>` : ''}<button type="button" data-os="wfull" data-v="${id}"></button><button type="button" data-os="wrm" data-v="${id}">${icon('x')}</button></header><div class="wb"></div>${RZ}`;
    layer.append(el); els.set(id, el);
    return el;
  }
  function draw() {
    if (busy) return;
    const list = [...shown()].sort(byPlace), keep = new Set(list.map(i => i.id));
    for (const [id, el] of els) if (!keep.has(id)) { bodies[id].detach?.(); el.remove(); els.delete(id); }
    let before = null;
    for (const item of list) {
      const b = bodies[item.id], el = els.get(item.id) || build(item.id), name = L(...b.name), big = full === item.id && !small(), r = big ? {x: 0, y: 0, ...(({W, H}) => ({w: W, h: H}))(size())} : px(item);
      lay(el, r); el.style.zIndex = big ? 999 : Math.min(998, item.z || 1);
      el.classList.toggle('fu', big);
      el.classList.toggle('crit', item.id === 'crit' && !!el.querySelector('.big.warn'));
      el.setAttribute('aria-label', name);
      const head = el.firstChild;
      head.setAttribute('aria-label', `${name}. ${L('Flechas para mover, Mayús y flechas para cambiar el tamaño', 'Arrows move it, Shift and arrows resize it')}`);
      const title = head.children[1];
      if (title.textContent !== name) title.textContent = name;
      if (b.app && c.canOpen(b.app)) { title.dataset.os = 'open'; title.dataset.v = b.app; title.title = L('Abrir', 'Open'); }
      const max = head.querySelector('[data-os=wfull]'), rm = head.querySelector('[data-os=wrm]'), ask = head.querySelector('[data-os=wask]');
      if (ask) { ask.title = L('Preguntar a la IA', 'Ask AI'); ask.setAttribute('aria-label', `${ask.title}: ${name}`); }
      max.setAttribute('aria-label', `${big ? L('Reducir', 'Shrink') : L('Ampliar', 'Expand')} ${name}`); max.title = big ? L('Reducir', 'Shrink') : L('Ampliar', 'Expand');
      if (max.dataset.ic !== String(big)) { max.innerHTML = icon(big ? 'rest' : 'max'); max.dataset.ic = String(big); }
      rm.setAttribute('aria-label', `${L('Quitar', 'Remove')} ${name}`); rm.title = L('Quitar', 'Remove');
      const body = el.children[1], typing = body.contains(document.activeElement) && document.activeElement.matches('input,textarea,select');
      const html = b.html(item);
      if (body._html !== html && !(typing && body._lang === c.lang())) { const y = body.scrollTop; body.innerHTML = html; body._html = html; body._lang = c.lang(); body.scrollTop = y; }
      b.attach?.(body);
      el.classList.toggle('crit', item.id === 'crit' && !!body.querySelector('.big.warn'));
      // the order in the page is the order of reading, which a phone shows
      if (before ? before.nextSibling !== el : layer.firstElementChild !== el) if (!el.contains(document.activeElement)) layer.insertBefore(el, before ? before.nextSibling : layer.firstElementChild);
      before = el;
    }
    const empty = $('#osempty');
    empty.hidden = !!(list.length || panels.current()?.ic.length || !panels.current());
    if (!empty.hidden) empty.innerHTML = `<b>${L('Panel vacío', 'Empty panel')}</b><p class="mut">${small() ? L('Abre Inicio y toca un widget.', 'Open Start and tap a widget.') : L('Arrastra aquí aplicaciones y widgets desde Inicio.', 'Drag apps and widgets here from Start.')}</p><button type="button" class="btn sm" data-os="menu" data-v="start">${L('Abrir Inicio', 'Open Start')}</button>`;
  }

  // --- a widget from Inicio in hand, on its way to the panel
  function carry(id) {
    const {W, H} = size(), was = has(id) ? px(items().find(i => i.id === id)) : null;
    const [w, h] = was ? [was.w, was.h] : [Math.min(bodies[id].size[0], W * .6), Math.min(bodies[id].size[1], H * .6)];
    const ghost = document.createElement('div');
    ghost.id = 'osghost'; ghost.className = 'card_'; ghost.textContent = L(...bodies[id].name); document.body.append(ghost);
    let over = false, r = null, to = null;
    return {
      move(q, isOver) {
        over = isOver;
        const b = layer.getBoundingClientRect();
        if (!over) { zone(null); Object.assign(ghost.style, {left: q.clientX - 60 + 'px', top: q.clientY - 20 + 'px', width: '', height: ''}); return; }
        const x = q.clientX - b.left, y = q.clientY - b.top, l = rects(id);
        r = {w: Math.max(MINW, Math.min(w, W)), h: Math.max(MINH, Math.min(h, H))};
        r.x = clamp(x - r.w / 2, 0, W - r.w); r.y = clamp(y - 20, 0, H - r.h);
        to = landing(r, x, y, l);
        if (!to) magnet(r, l, '', W, H);
        Object.assign(ghost.style, {left: b.left + r.x + M + 'px', top: b.top + r.y + M + 'px', width: r.w - 2 * M + 'px', height: r.h - 2 * M + 'px'});
        zone(to);
      },
      drop() { ghost.remove(); zone(null); if (!over) return false; put(id, to || r, to ? r : null); flash(id); return true; },
      cancel() { ghost.remove(); zone(null); },
    };
  }

  // --- move and resize
  layer.addEventListener('pointerdown', e => {
    const el = e.target.closest('.w');
    if (e.button || !el || small()) return;
    const id = el.dataset.w, rz = e.target.closest('.rz'), body = e.target.closest('.wb');
    const item = items().find(i => i.id === id);
    if (el.classList.contains('fu') || !rz && (e.target.closest('button,input,textarea,select,a,label,summary,canvas,[data-chip]') || body && e.target === body && (e.offsetX > body.clientWidth || e.offsetY > body.clientHeight))) { front(id); return; }
    const {W, H} = size(), o = px(item), l = rects(id), x0 = e.clientX, y0 = e.clientY;
    const at = q => { const b = layer.getBoundingClientRect(); return [q.clientX - b.left, q.clientY - b.top]; };
    const [sx] = at(e);
    let r = {...o}, to = null, moved = false, from = o;
    follow(e, q => {
      const dx = q.clientX - x0, dy = q.clientY - y0, [x, y] = at(q);
      if (!moved && Math.hypot(dx, dy) < 4) return;
      if (!moved) {
        moved = busy = true; el.style.zIndex = 999; el.classList.add('drag');
        if (!rz && item.prev) {           // dragged away: the size from before comes back under the pointer
          from = {...o, w: Math.min(W, item.prev.w * W), h: Math.min(H, item.prev.h * H)};
          from.x = clamp(sx - from.w * (sx - o.x) / o.w, 0, W - from.w);
        }
      }
      if (rz) {
        const d = rz.dataset.r;
        r = {...o};
        if (d.includes('e')) r.w = clamp(o.w + dx, MINW, W - o.x);
        if (d.includes('s')) r.h = clamp(o.h + dy, MINH, H - o.y);
        if (d.includes('w')) { r.x = clamp(o.x + dx, 0, o.x + o.w - MINW); r.w = o.x + o.w - r.x; }
        if (d.includes('n')) { r.y = clamp(o.y + dy, 0, o.y + o.h - MINH); r.h = o.y + o.h - r.y; }
        magnet(r, l, d, W, H);
      } else {
        r = {...from, x: clamp(from.x + dx, 0, W - from.w), y: clamp(from.y + dy, 0, H - from.h)};
        const own = x >= o.x && x <= o.x + o.w && y >= o.y && y <= o.y + o.h;
        to = edge(x, y) || (own ? null : landing(r, x, y, [...l, o]));
        if (!to) magnet(r, l, '', W, H);
        zone(to);
      }
      lay(el, r);
    }, q => {
      zone(null); el.classList.remove('drag'); busy = false;
      if (!moved) { front(id); return; }
      c.eat();
      if (q.type === 'pointerup') put(id, to || r, to ? from : null); else draw();
    });
    e.preventDefault();
  });
  layer.addEventListener('dblclick', e => { const h = e.target.closest('.w>header'); if (h && !e.target.closest('button,b[data-os]') && !small()) toggleFull(h.parentNode.dataset.w); });
  layer.addEventListener('keydown', e => {
    if (e.key === 'Escape' && full) { full = null; draw(); return; }
    const d = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
    if (!d || !e.target.matches('.w>header') || small()) return;
    e.preventDefault();
    const id = e.target.parentNode.dataset.w, {W, H} = size(), r = px(items().find(i => i.id === id));
    if (e.shiftKey) { r.w = clamp(r.w + d[0] * 24, MINW, W - r.x); r.h = clamp(r.h + d[1] * 24, MINH, H - r.y); }
    else { r.x = clamp(r.x + d[0] * 24, 0, W - r.w); r.y = clamp(r.y + d[1] * 24, 0, H - r.h); }
    put(id, r);
  });
  // The note is kept a moment after the typing stops.
  layer.addEventListener('input', e => {
    if (!e.target.matches('[data-note]')) return;
    const p = panels.current(), text = e.target.value;
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => { const at = panels.get(p.id); if (at) panels.save(p.id, {w: at.w.map(i => i.id === 'note' ? {...i, text} : i)}); }, 700);
  });

  return {draw, add, remove, has, carry, toggleFull, usable, reset() { els.forEach((el, id) => { bodies[id].detach?.(); el.remove(); }); els.clear(); full = null; busy = false; }, hold: v => { busy = v; if (!v) draw(); }};
}
