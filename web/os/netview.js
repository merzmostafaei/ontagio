// The widget "Red interna": each server, its services and the flow of records from them, drawn by the 3D view that the
// dashboard already has (scene.js). "Incidente" leaves in colour only the services with an open serious alert, and shows the
// address that the alert names. The same facts stand in a list, for who cannot see the drawing.
import {createScene, services} from '../scene.js';

export function createNetView(c) {
  const {L, esc, state} = c;
  let holder = null, scene = null, mode = 'state';
  const serious = () => state().tickets.filter(t => t.stage !== 'closed' && (['high', 'critical'].includes(t.severity) || t.verdict === 'breach'));
  const part = t => t.data.service === 'host' ? t.data.process || 'host' : t.data.service;

  function build() {
    holder = document.createElement('div');
    holder.className = 'netview';
    holder.innerHTML = '<div class="netstage"><canvas aria-hidden="true"></canvas><div class="labels" aria-hidden="true"></div></div><div class="nettop"><div class="seg" role="group"></div><span class="pill2" role="status"></span></div><div class="netzoom"><button type="button" data-os="netzoom" data-v="in">+</button><button type="button" data-os="netzoom" data-v="out">−</button></div><div class="netlist sr"></div>';
    scene = createScene(holder.firstChild);
    if (scene) scene.setView('graph', 4.2);
    else { holder.classList.add('flat'); }
  }
  function update() {
    const agents = state().agents.filter(a => a.status !== 'waiting'), list = serious(), hot = new Set(list.map(t => `${t.agent_id}:${part(t)}`));
    const incident = mode === 'incident' && list.length ? {paths: list.map(t => ({agent: t.agent_id, service: part(t), from: t.data.src_ip || ''}))} : null;
    const [seg, pill] = holder.querySelector('.nettop').children, n = agents.reduce((a, x) => a + services(x).length, 0);
    const buttons = [['state', L('Estado', 'State')], ['incident', L('Incidente', 'Incident')]].map(([k, name]) => `<button type="button" data-os="netmode" data-v="${k}" class="${mode === k ? 'on' : ''}" aria-pressed="${mode === k}">${name}</button>`).join('');
    if (seg._html !== buttons) { const had = seg.contains(document.activeElement); seg.innerHTML = seg._html = buttons; if (had) seg.querySelector('.on').focus(); }
    const text = !agents.length ? L('Ningún servidor conectado todavía', 'No server connected yet')
      : mode === 'incident' ? list.length ? L(`Alertas graves abiertas: ${list.length} · en rojo`, `Open serious alerts: ${list.length} · in red`) : L('Ningún incidente abierto', 'No incident is open')
      : `${n} ${n === 1 ? L('servicio', 'service') : L('servicios', 'services')} · ${L('un punto en movimiento = registros en 24 h', 'a moving dot = records in 24 h')}`;
    if (pill.textContent !== text) pill.textContent = text;
    pill.className = 'pill2 ' + (mode === 'incident' && list.length ? 'badge-warn' : '');
    const [plus, minus] = holder.querySelectorAll('.netzoom button');
    plus.setAttribute('aria-label', L('Acercar', 'Zoom in')); minus.setAttribute('aria-label', L('Alejar', 'Zoom out'));
    const facts = agents.map(a => `<li><b>${esc(a.name)}</b>: ${services(a).map(s => { const bad = list.filter(t => t.agent_id === a.id && part(t) === s.name);
      return esc(s.name) + (bad.length ? ` <span class="warn">(${L('alerta grave', 'serious alert')}${bad.map(t => t.data.src_ip).filter(Boolean).map(ip => ' · ' + esc(ip)).join('')})</span>` : ''); }).join(', ') || '—'}</li>`).join('');
    const box = holder.querySelector('.netlist'), html = `<ul>${facts}</ul>`;
    if (box._html !== html) box.innerHTML = box._html = html;
    holder.querySelector('.netlist').classList.toggle('sr', !!scene);
    if (scene) scene.setData(agents, hot, incident);
  }
  return {
    attach(body) {
      if (!holder) build();
      const slot = body.querySelector('.netslot');
      if (slot && holder.parentNode !== slot) slot.append(holder);
      update(); scene?.run(true);
    },
    detach() { scene?.run(false); holder?.remove(); },
    mode(v) { mode = v; },
    zoom(v) { scene?.zoom(v === 'in' ? .82 : 1.22); },
  };
}
