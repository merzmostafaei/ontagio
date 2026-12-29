// The app Mis cosas: what the person made or added: panels, agents, and the bin of the panels.
import {icon, tile} from './base.js';

const DAYS = 30;

export function createMine(c) {
  const {L, esc, panels, bodies, agents, allowed} = c;
  let tab = 'panels', sure = '';
  const picture = p => `<span class="thumb" aria-hidden="true">${p.w.filter(w => bodies[w.id]).map(w => `<i style="left:${w.x * 100}%;top:${w.y * 100}%;width:${w.w * 100}%;height:${w.h * 100}%"></i>`).join('')}${p.ic.map((i, n) => `<u style="top:${6 + n * 14}px">${tile(i.k, 'xs')}</u>`).join('')}</span>`;
  function list() {
    return `<div class="mgrid">${panels.all().map(p => {
      const name = panels.name(p), editing = panels.editingAt('mine') === p.id;
      return `<div class="pcard"><button type="button" class="open" data-os="panel" data-v="${p.id}" aria-label="${esc(L('Abrir', 'Open') + ' ' + name)}">${picture(p)}</button><div class="pfoot"><span>${editing ? `<input id="ostabname" class="tabname" maxlength="24" value="${esc(panels.typedText())}" aria-label="${L('Nombre del panel', 'Panel name')}">` : `<b>${esc(name)}</b>`}<small class="mut">${p.open ? L('En la barra', 'In the bar') : L('Cerrado', 'Closed')}</small></span><button type="button" class="dots" data-os="minemenu" data-v="${p.id}" aria-label="${esc(L('Opciones del panel', 'Panel options') + ' ' + name)}">⋮</button></div></div>`;
    }).join('')}<button type="button" class="pcard new" data-os="tabnew">${icon('plus')}<span>${L('Nuevo panel', 'New panel')}</span></button></div>`;
  }
  // The agents of this company: what each one does and for which services. Everything else about them is in Equipo.
  const mayAgents = () => allowed('ia');
  const robots = () => `<div class="mgrid" id="mineAgents">${agents.all().map(i => `<div class="pcard ag" data-my-agent="${i.id}"><div class="aghead"><span class="face" aria-hidden="true">${icon('ai')}</span><span><b>${esc(agents.title(i))}</b><small class="mut">${agents.level(i)} · ${agents.jobs(i)}</small></span></div>
      <p class="mut">${agents.where(i)}</p><p>${agents.tile(i)}</p><div class="row">${agents.canTry(i) ? `<button type="button" class="btn sm" data-ag="try" data-n="${i.id}">${L('Probar', 'Try it')}</button>` : ''}<button type="button" class="btn ghost sm" data-ag="settings" data-n="${i.id}">${L('Trabajo y nota', 'Job and note')}</button></div></div>`).join('')}
      <button type="button" class="pcard new" data-os="agents">${icon('plus')}<span>${L('Añadir un agente', 'Add an agent')}</span></button></div>`;
  function bin() {
    const l = panels.data()?.bin || [], now = Date.now() / 1000;
    if (!l.length) return `<div class="empty">${L('La papelera está vacía.', 'The bin is empty.')}</div>`;
    const again = (key, text) => sure === key ? L('¿Seguro? Pulsa otra vez', 'Sure? Press again') : text;
    return `<p class="mut">${L(`Se quedan ${DAYS} días y después se borran solos. Aquí solo hay diseños de paneles: nunca alertas ni tickets.`, `They stay ${DAYS} days and are then removed by themselves. Only panel layouts are here: never alerts or tickets.`)}</p>
      ${l.map(p => { const days = Math.max(0, Math.ceil(DAYS - (now - p.deleted) / 86400)); return `<div class="binrow">${tile('mine', 'sm')}<span><b>${esc(panels.name(p))}</b><small class="mut">${days === 1 ? L('Se borra en 1 día', 'Removed in 1 day') : L(`Se borra en ${days} días`, `Removed in ${days} days`)}</small></span><button type="button" class="btn ghost sm" data-os="restore" data-v="${p.id}">${L('Restaurar', 'Restore')}</button><button type="button" class="btn ghost sm" data-os="purge" data-v="${p.id}">${again(String(p.id), L('Borrar para siempre', 'Delete for good'))}</button></div>`; }).join('')}
      <button type="button" class="btn ghost sm" data-os="purge" data-v="all" style="margin-top:12px">${again('all', L('Vaciar la papelera', 'Empty the bin'))}</button>`;
  }
  return {
    page: () => `<div class="seg apptabs"><button type="button" data-os="minetab" data-v="panels" class="${tab === 'panels' ? 'on' : ''}" aria-pressed="${tab === 'panels'}">${L('Paneles', 'Panels')} ${panels.all().length}</button>${mayAgents() ? `<button type="button" data-os="minetab" data-v="agents" class="${tab === 'agents' ? 'on' : ''}" aria-pressed="${tab === 'agents'}">${L('Agentes', 'Agents')} ${agents.all().length}</button>` : ''}<button type="button" data-os="minetab" data-v="bin" class="${tab === 'bin' ? 'on' : ''}" aria-pressed="${tab === 'bin'}">${L('Papelera', 'Bin')}</button></div><section class="sec on">${tab === 'bin' ? bin() : tab === 'agents' && mayAgents() ? robots() : list()}</section>`,
    acts: {
      minetab: v => { tab = v; sure = ''; },
      restore: v => { sure = ''; panels.restore(+v); },
      purge: v => { if (sure !== v) { sure = v; return; } sure = ''; panels.purge(v === 'all' ? v : +v); },
    },
    reset() { tab = 'panels'; sure = ''; },
  };
}
