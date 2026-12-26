// The panels of a person: the data as the server keeps it, every change of it, and the tabs beside Inicio.
import {icon, small} from './base.js';

const MAX = 20;
const tight = () => innerWidth <= 860;

export function createPanels(kit, redraw) {
  const {L, esc, $} = kit;
  let data = null, pending = 0, chain = Promise.resolve(), editing = null, lastClick = [0, 0], starting = false;
  const stored = () => +localStorage.getItem('ontagio-panel') || 0;
  let chosen = stored();

  // What the server says is taken over only when nothing of ours is still on its way.
  function load(from) {
    if (!from || pending) return;
    data = from;
    if (!data.panels.length && !starting) { starting = true; send({action: 'start'}).finally(() => { starting = false; }); }
  }
  // One change after the other, in the order in which they were made.
  function send(body) {
    pending++;
    const done = chain.then(() => kit.api('desk', body)).then(
      d => { pending--; if (!pending) { data = d; kit.keep(d); redraw(); } return d; },
      e => { pending--; kit.fail(e); if (!pending) kit.refresh().catch(() => {}); });
    chain = done;
    return done;
  }
  const all = () => data?.panels || [], shown = () => all().filter(p => p.open);
  const get = id => all().find(p => p.id === id);
  const current = () => shown().find(p => p.id === chosen) || shown()[0];
  const name = p => p?.name || 'Panel';
  const free = () => { const used = new Set([...all(), ...(data?.bin || [])].map(name)); let n = all().length + 1; while (used.has('Panel ' + n)) n++; return 'Panel ' + n; };
  const full = () => all().length >= MAX && (kit.toast(L(`Puedes tener ${MAX} paneles como máximo.`, `You can have at most ${MAX} panels.`)), true);

  function choose(id) {
    const p = get(id);
    if (!p) return;
    chosen = id; localStorage.setItem('ontagio-panel', id);
    if (!p.open) { p.open = true; send({action: 'open', id}); }
    redraw();
  }
  function add() {
    if (full()) return;
    const wanted = free();
    send({action: 'new', name: wanted}).then(d => { if (d?.new) { choose(d.new); rename(d.new); } });
  }
  function duplicate(id) {
    const p = get(id);
    if (!p || full()) return;
    send({action: 'duplicate', id, name: (name(p) + L(' (copia)', ' (copy)')).slice(0, 24)}).then(d => { if (d?.new) choose(d.new); });
  }
  function close(id) {
    if (shown().length < 2) return;
    const p = get(id); p.open = false;
    send({action: 'close', id}); redraw();
    kit.undo(L('Panel cerrado. No se borra nada.', 'Panel closed. Nothing is deleted.'), () => choose(id));
  }
  function remove(id) {
    if (all().length < 2) return;
    const p = get(id), was = current()?.id;
    data.panels = all().filter(x => x !== p);
    if (!shown().length) data.panels[0].open = true;
    send({action: 'delete', id}); redraw();
    kit.undo(L(`Panel «${name(p)}» en la papelera`, `Panel “${name(p)}” moved to the bin`), () => send({action: 'restore', id}).then(() => choose(was)));
  }
  function reset(id) {
    const before = {w: get(id).w, ic: get(id).ic};
    send({action: 'reset', id});
    kit.undo(L('Panel restaurado', 'Panel restored'), () => { save(id, before); });
  }
  // w: the widgets, ic: the shortcuts. Shown at once, then stored.
  function save(id, parts) {
    const p = get(id);
    if (!p) return;
    Object.assign(p, structuredClone(parts));
    send({action: 'layout', id, ...parts}); redraw();
  }
  function prefs(parts) { Object.assign(data, parts); send({action: 'prefs', ...parts}); redraw(); }

  // --- renaming, inside the tab
  // at: in the tab, or on the card in Mis cosas (a closed panel has no tab).
  function rename(id, at = 'bar') {
    const p = get(id);
    if (!p) return;
    editing = {id, at, text: name(p)};
    redraw();
    const input = $('#ostabname');
    input?.focus(); input?.select();
  }
  // keep false: Esc. An empty name keeps the old one.
  function renamed(keep) {
    if (!editing) return;
    const {id, text} = editing, p = get(id), value = text.trim();
    editing = null;
    if (p && keep && value && value !== name(p)) { p.name = p.ready && value === 'Panel' ? '' : value; send({action: 'rename', id, name: p.name}); }
    setTimeout(redraw, 0);          // a click that ended the typing still finds its button
  }

  function tabs() {
    const now = current();
    return `<div class="ptabs" id="ostabs" role="group" aria-label="${L('Paneles', 'Panels')}">${shown().map(p => {
      const on = p === now;
      if (editing?.id === p.id && editing.at === 'bar') return `<input id="ostabname" class="tabname" maxlength="24" value="${esc(editing.text)}" aria-label="${L('Nombre del panel', 'Panel name')}">`;
      if (tight() && !on) return '';
      return `<span class="ptab ${on ? 'on' : ''}"><button type="button" id="ostab-${p.id}" data-os="tab" data-v="${p.id}" aria-current="${on}"><span>${esc(name(p))}</span></button>${on ? `<button type="button" class="tbm" id="ostabm" data-os="tabmenu" data-v="${p.id}" aria-haspopup="true" aria-label="${esc(L('Opciones del panel', 'Panel options') + ' ' + name(p))}">${icon('chev')}</button>` : ''}</span>`;
    }).join('')}${tight() ? '' : `<button type="button" class="tr" id="ostabnew" data-os="tabnew" aria-label="${L('Nuevo panel', 'New panel')}" title="${L('Nuevo panel', 'New panel')}">${icon('plus')}</button>`}</div>`;
  }
  // The menu of a panel: [action, icon, text]
  function menu(id, mine) {
    const p = get(id);
    if (!p) return [];
    const others = tight() && !mine ? [...shown().map(q => ['tab', q === current() ? 'check' : 'desktop', name(q), q.id]), ['tabnew', 'plus', L('Nuevo panel', 'New panel')]] : [];
    return [...others, mine && ['panel', 'desktop', L('Abrir', 'Open')], ['tabren', 'file', L('Cambiar nombre', 'Rename')], ['tabdup', 'copy', L('Duplicar', 'Duplicate')], ['tabexport', 'down', L('Exportar', 'Export')],
      p.open && shown().length > 1 && ['tabclose', 'min', L('Cerrar. No se borra', 'Close. It is not deleted')], p.ready && ['tabreset', 'undo', L('Restaurar panel', 'Restore panel')],
      all().length > 1 && ['tabdel', 'bin', L('Mover a la papelera', 'Move to the bin')]].filter(Boolean);
  }
  function click(id) {
    const [last, at] = lastClick, two = last === id && Date.now() - at < 450 && !small();
    lastClick = two ? [0, 0] : [id, Date.now()];
    if (two) rename(id); else choose(id);
  }
  function restore(id) { if (!full()) send({action: 'restore', id}).then(() => choose(id)); }
  function purge(id) { send({action: 'purge', id}); }
  function reset_() { data = null; editing = null; pending = 0; chain = Promise.resolve(); chosen = stored(); }

  return {restore, purge, editingAt: at => editing?.at === at ? editing.id : 0, typedText: () => editing?.text || '', load, send, get, all, shown, current, name, choose, click, add, duplicate, close, remove, reset, save, prefs, rename, renamed, tabs, menu,
    typed: text => { if (editing) editing.text = text; }, editing: () => !!editing, data: () => data, forget: reset_};
}
