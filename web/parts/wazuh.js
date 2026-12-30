// What the Wazuh of this computer reported, and whether it runs. Only for looking: tickets come from the rules (server/ontagio/wazuh.py).
const ABOUT = {file: ['Archivos', 'Files'], malware: ['Programas sospechosos', 'Suspicious programs'], agent: ['Agente de Wazuh', 'Wazuh agent'], other: ['Otros', 'Others']};
const RULE = {550: ['Archivo cambiado', 'File changed'], 553: ['Archivo borrado', 'File deleted'], 554: ['Archivo nuevo', 'New file'], 501: ['Agente conectado por primera vez', 'Agent connected for the first time'], 503: ['Agente en marcha', 'Agent started'],
  504: ['Agente sin conexión', 'Agent disconnected'], 505: ['Agente retirado', 'Agent removed'], 506: ['Agente parado', 'Agent stopped']};
const CHANGED = {size: ['tamaño', 'size'], permission: ['permisos', 'rights'], uid: ['dueño', 'owner'], user_name: ['dueño', 'owner'], gid: ['grupo', 'group'], group_name: ['grupo', 'group'], mtime: ['fecha', 'date'], md5: ['contenido', 'content'], sha1: ['contenido', 'content'], sha256: ['contenido', 'content'], symbolic_path: ['enlace', 'link']};

export default kit => {
  const {L, $, esc, api, fail, state, date, empty, stat, frow, w} = kit;
  const s = () => state().wazuh, none = {agent: null, about: '', level: 0, q: ''};
  let want = {...none}, list = null, more = false, turn = 0, wait = 0;
  // The answer to an older question must not replace a newer one.
  const load = (before = null) => { const mine = ++turn; return api('wazuh', {...want, before}).then(r => { if (mine !== turn) return; list = before ? [...list, ...r.alerts] : r.alerts; more = r.more; draw(); }).catch(fail); };
  const draw = () => { const box = $('#wzList'); if (box) box.innerHTML = rows(); };

  const what = a => [...new Set(a.changed.filter(c => CHANGED[c]).map(c => L(...CHANGED[c])))].join(', ');
  const weight = n => n >= 7 ? 'badge-warn' : '';
  const rows = () => list === null ? empty('…') : !list.length ? empty(Object.keys(none).some(k => want[k] !== none[k]) ? L('Nada coincide con el filtro', 'Nothing fits the filter') : L('Wazuh aún no ha avisado de nada', 'Wazuh has not reported anything yet')) :
    `<table><thead><tr>${[L('Hora', 'Time'), L('Servicio', 'Service'), L('Qué pasó', 'What happened'), L('Nivel', 'Level'), L('Regla', 'Rule')].map(x => `<th>${x}</th>`).join('')}</tr></thead><tbody>${list.map(a =>
      `<tr data-wz="${a.id}"><td class="faint">${date(a.ts)}</td><td>${esc(a.agent)}</td><td><b>${RULE[a.rule] ? L(...RULE[a.rule]) : esc(a.title)}</b>${a.path ? `<br><span class="mono" style="overflow-wrap:anywhere">${esc(a.path)}</span>` : ''}${what(a) ? `<br><small class="mut">${L('Cambió', 'Changed')}: ${what(a)}</small>` : ''}</td>
        <td><span class="pill2 ${weight(a.level)}">${a.level}</span></td><td class="mono">${a.rule}</td></tr>`).join('')}</tbody></table>${more ? `<button type="button" class="btn ghost sm" data-wzdo="more" style="margin-top:10px">${L('Ver más antiguos', 'Show older ones')}</button>` : ''}`;

  const cmd = text => `<pre class="code" style="margin:6px 0">${text}</pre>`;
  const connect = () => `${L('En el dispositivo (Linux), y pega después el código nuevo en Servicios → «Conectar otra vez»:', 'On the device (Linux), and then paste the new code in Services → “Connect again”:')}${cmd('sudo ontagio-agent update\nsudo ontagio-agent code')}`;
  function health() {
    const x = s();
    if (!x.on) return `<div class="note amber" id="wzState" data-state="off"><b>${L('Wazuh no está instalado en el ordenador de Ontagio.', 'Wazuh is not installed on the computer of Ontagio.')}</b> ${L('Por eso no llega nada, aunque tus dispositivos estén conectados. En este ordenador:', 'That is why nothing arrives, although your devices are connected. On this computer:')}${cmd('cd ~/ontagio && sudo ./deploy/laptop/install.sh')}${connect()}</div>`;
    if (!x.runs) return `<div class="note amber" id="wzState" data-state="stopped"><b>${L('Wazuh no contesta.', 'Wazuh does not answer.')}</b> ${L('Lo de abajo es lo que llegó antes. En el ordenador de Ontagio:', 'What stands below came before. On the computer of Ontagio:')}${cmd('sudo systemctl restart ontagio-manager ontagio-intake\nsudo journalctl -u ontagio-manager -u ontagio-intake -n 30')}</div>`;
    if (!x.reads) return `<div class="note amber" id="wzState" data-state="waiting"><b>${L('Wazuh está arrancando.', 'Wazuh is starting.')}</b> ${L('La primera vez tarda unos minutos. Si sigue así:', 'The first time takes a few minutes. If it stays like this:')}${cmd('sudo journalctl -u ontagio-manager -n 30')}</div>`;
    if (!x.devices.length) return `<div class="note amber" id="wzState" data-state="nobody"><b>${L('Wazuh funciona, pero ningún dispositivo lo usa.', 'Wazuh works, but no device uses it.')}</b> ${connect()}</div>`;
    return `<div class="note" id="wzState" data-state="ok"><b class="ok">${L('Wazuh funciona.', 'Wazuh works.')}</b> ${L('Vigila los archivos del sistema de', 'It watches the system files of')} ${x.devices.map(d => `<b>${esc(d.name)}</b> (${d.last ? `${L('último aviso', 'last report')} ${date(d.last)}` : L('sin avisos todavía', 'no reports yet')})`).join(', ')}.</div>`;
  }
  const opt = (v, text, now) => `<option value="${v}" ${String(now ?? '') === String(v) ? 'selected' : ''}>${text}</option>`;
  const page = () => { const x = s(), n = k => x.week[k] || 0;
    return `${health()}<div class="grid g4" style="margin:14px 0" id="wzWeek">${Object.keys(ABOUT).map(k => stat(w(ABOUT, k), n(k), L('últimos 7 días', 'last 7 days'))).join('')}</div>
    <div class="card scroll"><div class="row wzbar" style="flex-wrap:wrap;gap:8px;margin-bottom:12px"><input id="wzQ" type="search" maxlength="80" value="${esc(want.q)}" placeholder="${L('Buscar un archivo o una regla', 'Search a file or a rule')}" aria-label="${L('Buscar', 'Search')}" style="flex:1;min-width:180px">
      <select id="wzAgent" aria-label="${L('Servicio', 'Service')}" style="width:auto">${opt('', L('Todos los servicios', 'All services'), want.agent)}${x.devices.map(d => opt(d.id, esc(d.name), want.agent)).join('')}</select>
      <select id="wzAbout" aria-label="${L('Tipo', 'Kind')}" style="width:auto">${opt('', L('Todo', 'Everything'), want.about)}${Object.keys(ABOUT).map(k => opt(k, w(ABOUT, k), want.about)).join('')}</select>
      <select id="wzLevel" aria-label="${L('Nivel', 'Level')}" style="width:auto">${opt(0, L('Cualquier nivel', 'Any level'), want.level)}${opt(7, L('7 o más', '7 or more'), want.level)}${opt(12, L('12 o más', '12 or more'), want.level)}</select>
      <button type="button" class="btn ghost sm" data-wzdo="again">${L('Actualizar', 'Refresh')}</button></div><div id="wzList">${rows()}</div></div>
    <p class="cap" style="margin-top:12px">${L('El nivel es de Wazuh, de 0 a 16. Solo se guarda el título, la ruta de los archivos del sistema y qué cambió: nunca el contenido, los usuarios ni las líneas del registro. Las entradas por SSH, puertos y servicios los mira el agente de Ontagio y están en Alertas. Una actualización del sistema cambia muchos archivos a la vez: es normal.',
      'The level is Wazuh\'s, from 0 to 16. Only the title, the path of system files and what changed are kept: never the content, the users or lines of a log. Sign-ins by SSH, ports and services are watched by Ontagio\'s own agent and stand in Alerts. An update of the system changes many files at once: that is normal.')}</p>`; };

  return {
    sections: {wazuh: ['◫', 'Wazuh', 'Wazuh', 'Cambios en los archivos del sistema', 'Changes of system files']},
    pages: {wazuh: page},
    onOpen: k => { if (k === 'wazuh') { list = null; load(); } },
    onClick: (e, q) => { const b = q('[data-wzdo]'); if (!b) return false; if (b.dataset.wzdo === 'more') load(list.at(-1).id); else { kit.refresh(); load(); } return true; },
    onChange: el => { const k = {wzAgent: 'agent', wzAbout: 'about', wzLevel: 'level', wzQ: 'q'}[el.id]; if (!k) return false;
      if (k === 'q') return true;           // the typing itself does it
      want[k] = k === 'about' ? el.value : k === 'agent' ? (el.value ? +el.value : null) : +el.value; load(); return true; },
    onInput: el => { if (el.id !== 'wzQ') return false; want.q = el.value; clearTimeout(wait); wait = setTimeout(load, 250); return true; },
  };
};
