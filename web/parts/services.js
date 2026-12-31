// "Connect a service": a guide with one step at a time, and the page of each service. How far a service has come is known by the server
// (state().services.each[id].step), so the guide can be closed and goes on from the same place.
const SYSTEM = {linux: ['Linux', 'Linux'], macos: ['macOS', 'macOS'], windows: ['Windows', 'Windows']};
const FROM = {file: ['Archivo', 'File'], docker: ['Contenedor Docker', 'Docker container'], journal: ['Servicio systemd', 'systemd service']};
const PARSER = {app: ['Cualquier programa', 'Any program'], web: ['Servidor web (nginx, Apache, Caddy…)', 'Web server (nginx, Apache, Caddy…)'], asterisk: ['Asterisk', 'Asterisk']};
const EXAMPLE = {file: {linux: '/var/log/app.log', macos: '/usr/local/var/log/app.log', windows: 'C:\\app\\logs\\app.log'}, docker: 'app-web-1', journal: 'app.service'};
const ERR = {
  system_needed: ['Elige el sistema', 'Choose the system'], log_needed: ['Elige al menos un registro', 'Choose at least one log'],
  bad_path: ['La ruta debe ser completa, por ejemplo /var/log/app.log', 'The path must be complete, for example /var/log/app.log'],
  not_here: ['Este ordenador solo se puede vigilar donde funciona Ontagio, y con Linux', 'This computer can only be watched where Ontagio runs, and with Linux'],
  bad_container: ['Ese nombre de contenedor no es válido. Míralo con: docker ps', 'That container name is not valid. See it with: docker ps'],
  bad_unit: ['Ese nombre de servicio no es válido', 'That service name is not valid'],
  too_many_services: ['Tu empresa ya tiene 50 servicios', 'Your company already has 50 services'],
  bad_device_code: ['El código no está completo. Cópialo entero: empieza por ontagio2~', 'The code is not complete. Copy all of it: it begins with ontagio2~'],
  no_link: ['Tailscale no ha respondido. En la terminal de este ordenador: sudo tailscale up', 'Tailscale did not answer. In the terminal of this computer: sudo tailscale up'],
  code_used: ['Ese código ya se ha usado. En el dispositivo: sudo ontagio-agent code', 'That code was used already. On the device: sudo ontagio-agent code'],
  not_available: ['Esta instalación no usa túneles: conecta con un comando.', 'This installation uses no tunnels: connect with a command.'],
  bad_code: ['La línea no está completa. Cópiala entera: empieza por ontagio~ y es una sola línea.', 'The line is not complete. Copy all of it: it begins with ontagio~ and is one single line.'],
  code_of_other_service: ['Esta línea es de otro servicio tuyo. Comprueba que pegaste el comando de este.', 'This line belongs to another service. Check that you pasted the command of this one.'],
  code_of_old_command: ['Esta línea es de un comando anterior. Pega en el servidor el comando más reciente.', 'This line comes from an older command. Paste the newest command on the server.'],
  command_expired: ['El comando ha caducado o ya se ha usado. Crea uno nuevo.', 'The command expired or was used already. Make a new one.'],
  other_account: ['El túnel de ese servidor pertenece a otra cuenta de Ontagio.', 'The tunnel of that server belongs to another account of Ontagio.'],
  bad_address: ['Escribe una dirección IP, por ejemplo 203.0.113.7', 'Type an IP address, for example 203.0.113.7'],
  tunnel_off: ['El túnel de este ordenador no está en marcha. En este ordenador: sudo systemctl restart ontagio-tunnel', 'The tunnel of this computer is not running. On this computer: sudo systemctl restart ontagio-tunnel'],
  agent_missing: ['Falta el programa del agente en esta instalación de Ontagio.', 'The agent program is missing in this installation of Ontagio.'],
  network_full: ['No quedan direcciones libres en el túnel.', 'There are no free addresses left in the tunnel.'],
};
const PROBLEM = {
  not_found: ['no existe. Comprueba la ruta.', 'does not exist. Check the path.'], no_permission: ['el agente no tiene permiso para leerlo. Vuelve a conectar el servicio.', 'the agent may not read it. Connect the service again.'],
  no_container: ['no hay ningún contenedor con ese nombre.', 'there is no container with that name.'], no_docker: ['Docker no responde.', 'Docker does not answer.'],
  docker_driver: ['Docker no guarda ese registro en un archivo (hace falta el driver json-file).', 'Docker does not keep that log in a file (the json-file driver is needed).'], unreadable: ['no se puede leer.', 'cannot be read.'],
};
const WHY = {
  tunnel_off: ERR.tunnel_off,
  no_address: ['El servidor no conoce su propia dirección pública. Escríbela aquí: es la que usas para entrar por SSH.', 'The server does not know its own public address. Type it here: it is the one you use for SSH.'],
  behind_router: ['Ese equipo solo tiene direcciones privadas: está detrás de un router. Si está en la misma red que Ontagio, comprueba que los dos están en la misma wifi o cable. Si está en otra casa u oficina, los dos necesitan Tailscale: sudo tailscale up, y después sudo ontagio-agent code en el dispositivo. Si es un servidor en la nube, escribe aquí su dirección pública.',
    'That computer only has private addresses: it is behind a router. If it is in the same network as Ontagio, check that both use the same Wi-Fi or cable. If it is in another home or office, both need Tailscale: sudo tailscale up, and then sudo ontagio-agent code on the device. If it is a cloud server, type its public address here.'],
  no_answer: ['El servidor no contesta. Casi siempre es el cortafuegos de la nube: en el panel de tu proveedor, abre la entrada UDP del puerto que sale abajo. Si está abierto, comprueba la dirección. Algunas redes (hoteles, oficinas) bloquean UDP: prueba este ordenador en otra red.',
    'The server does not answer. It is almost always the firewall of the cloud: in the panel of your provider, allow incoming UDP on the port shown below. If it is open, check the address. Some networks (hotels, offices) block UDP: try this computer in another network.'],
};

export default ({L, $, $$, esc, api, state, toast, fail, dialog, closeDialog, refresh, render, pill, w, ago, date, stat, empty, RULE, SEV, go, fromLog, unverified}) => {
  let open = null, draft = null, adding = false, commands = {}, lineOf = {}, guided = new Set(), detail = null, busy = false, KIND = {}, AGENT = {};
  let words = {WATCH: {groups: [], events: {}, rules: []}};
  import('../words.js').then(m => { KIND = m.KIND; AGENT = m.AGENT; words = m; });
  const items = () => words.WATCH.groups.flatMap(g => g.items), named = ids => items().filter(i => ids.includes(i.id)).map(i => esc(L(...i.name))).join(', ');
  const all = () => state().agents, S = () => state().services, more = a => S().each[a.id] || {}, viewer = () => state().user.role !== 'customer';
  const oops = e => ERR[e.message] ? toast(L(...ERR[e.message])) : fail(e);
  const btn = (act, text, id = '', cls = '') => `<button type="button" class="btn ${cls} sm" data-svc="${act}" data-id="${id}">${text}</button>`;
  // The entry in the menu always leads to the list; our own buttons lead to one service or to the form.
  let ours = false;
  const here = set => { ours = true; set(); go('agentes'); ours = false; }, show = id => here(() => { open = id; draft = null; adding = false; detail = null; });
  const step = m => ['connected'].includes(m.step) ? '' : m.step;

  // --- the first step: what is it, and what may be read
  const fresh = () => ({name: '', system: 'linux', ssh: true, wazuh: true, logs: [], has: [], other: ''});
  // What the service has. Nothing is required; the list itself is in watch.json.
  const checklist = d => `<div id="svHas" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:10px 18px">${words.WATCH.groups.map(g => `<fieldset style="border:0;padding:0;margin:0;min-width:0"><legend class="faint" style="font-size:11px;text-transform:uppercase;letter-spacing:.06em;padding:0;margin-bottom:4px">${esc(L(...g.name))}</legend>
      ${g.items.map(i => `<label style="display:flex;gap:8px;align-items:flex-start;margin:5px 0"><input type="checkbox" data-has="${i.id}" style="width:auto;margin-top:3px" ${d.has.includes(i.id) ? 'checked' : ''}><span>${esc(L(...i.name))}<br><span class="faint" style="font-size:11px">${esc(L(...i.why))}</span></span></label>`).join('')}</fieldset>`).join('')}</div>
    <div class="field" style="margin-top:10px"><label for="svOther">${L('¿Algo más? (opcional)', 'Something else? (optional)')}</label><input id="svOther" maxlength="200" value="${esc(d.other)}" placeholder="${L('Por ejemplo: reservas de mesas', 'For example: table bookings')}">
      <p class="cap">${L('Para esto Ontagio aún no tiene reglas propias: solo tendrás las alertas básicas. Guardamos el texto para saber qué añadir después.', 'Ontagio has no rules of its own for this yet: you only get the basic alerts. We keep the text to know what to add later.')}</p></div>`;
  const ticked = () => ({has: $$('[data-has]').filter(x => x.checked).map(x => x.dataset.has), other: $('#svOther').value});
  function form() {
    const d = draft, opt = (t, on) => Object.keys(t).map(k => `<option value="${k}" ${k === on ? 'selected' : ''}>${L(...t[k])}</option>`).join('');
    const from = d.system === 'linux' ? FROM : {file: FROM.file, docker: FROM.docker};
    const hint = g => typeof EXAMPLE[g.from] === 'string' ? EXAMPLE[g.from] : EXAMPLE[g.from][d.system];
    return `<form id="svcForm"><div class="card" style="max-width:760px">${head(1)}<h3>${d.id ? L('Conectar otra vez', 'Connect again') : L('¿Qué quieres vigilar?', 'What do you want to watch?')}</h3>
      ${d.id ? `<p class="cap">${L('El servicio conserva su historial. Cambia aquí el sistema o los registros si hace falta.', 'The service keeps its history. Change the system or the logs here if you need to.')}</p>` : ''}
      <div class="field"><label for="svName">${L('Nombre del servicio', 'Name of the service')}</label><input id="svName" maxlength="60" required value="${esc(d.name)}" ${d.id ? 'readonly' : ''} placeholder="${L('Mi tienda', 'My shop')}"></div>
      ${d.id ? '' : `<div class="field"><label>${L('¿Qué tiene este servicio? Marca todo lo que haya. Puedes cambiarlo después.', 'What does this service have? Tick everything that applies. You can change it later.')}</label>${checklist(d)}</div>`}
      ${S().local && !d.id ? `<label class="row" style="gap:8px;margin:10px 0"><input type="checkbox" id="svHere" style="width:auto" ${d.here ? 'checked' : ''}> ${L('Es este mismo ordenador, donde funciona Ontagio', 'It is this same computer, where Ontagio runs')}</label>` : ''}
      <div class="field" id="svSystem" ${d.here ? 'hidden' : ''}><label>${L('Sistema del servidor', 'System of the server')}</label><div class="seg" role="group">${Object.keys(SYSTEM).map(k => `<button type="button" data-svc="system" data-id="${k}" class="${k === d.system ? 'on' : ''}" aria-pressed="${k === d.system}">${L(...SYSTEM[k])}</button>`).join('')}</div></div>
      <div class="field"><label>${L('¿Qué registros puede leer Ontagio?', 'Which logs may Ontagio read?')}</label>
        <label class="row" style="gap:8px;margin:6px 0"><input type="checkbox" id="svSsh" style="width:auto" ${d.ssh ? 'checked' : ''}> ${d.system === 'windows' ? L('Entradas a Windows y por SSH', 'Sign-ins to Windows and over SSH') : L('Entradas al servidor por SSH', 'Sign-ins to the server over SSH')}</label>
        ${d.logs.map((g, i) => `<div class="row" data-log="${i}" style="gap:8px;margin:6px 0"><select data-k="from" aria-label="${L('Dónde está', 'Where it is')}" style="width:auto">${opt(from, g.from)}</select>
          <input data-k="name" required maxlength="250" value="${esc(g.name)}" placeholder="${esc(hint(g))}" aria-label="${L('Ruta o nombre', 'Path or name')}" style="flex:1;min-width:180px"><select data-k="parser" aria-label="${L('Qué escribe ahí', 'What writes there')}" style="width:auto">${opt(PARSER, g.parser)}</select>
          ${btn('dropLog', '×', i, 'ghost')}</div>`).join('')}
        ${btn('addLog', `＋ ${L('Añadir el registro de un programa', 'Add the log of a program')}`, '', 'ghost')}</div>
      ${S().wazuh && !d.here ? `<label class="row" style="gap:8px;margin:10px 0"><input type="checkbox" id="svWazuh" style="width:auto" ${d.wazuh ? 'checked' : ''} ${d.id ? 'disabled' : ''}> ${L('Avisar también si cambian archivos del sistema (Wazuh, solo mira)', 'Also tell me when files of the system change (Wazuh, it only looks)')}</label>` : ''}
      <p class="cap">${L('Ontagio recibe solo el tipo de suceso, la hora, la dirección remota, la gravedad, una cantidad y un motivo en una palabra. Nunca el texto del registro, mensajes, llamadas ni contraseñas.', 'Ontagio only receives the kind of event, the time, the remote address, the severity, a number and a reason in one word. Never the text of the log, messages, calls or passwords.')}</p>
      <div class="row"><button class="btn">${L('Continuar', 'Continue')}</button>${btn('back', L('Cancelar', 'Cancel'), '', 'ghost')}</div></div></form>`;
  }
  function keep() {
    if (!$('#svcForm')) return;
    draft.name = $('#svName').value; draft.ssh = $('#svSsh').checked; if ($('#svWazuh')) draft.wazuh = $('#svWazuh').checked;
    if ($('#svHere') && (draft.here = $('#svHere').checked)) draft.system = 'linux';
    if ($('#svHas')) Object.assign(draft, ticked());
    draft.logs = $$('[data-log]').map(r => Object.fromEntries($$('[data-k]', r).map(x => [x.dataset.k, x.value])));
  }
  async function send() {
    keep();
    const d = draft, body = {name: d.name, ...(d.id ? {} : {has: d.has, other: d.other, here: !!d.here}), system: d.system, wazuh: d.wazuh, logs: [...(d.ssh ? [{from: 'ssh'}] : []), ...d.logs]};
    const r = await api(d.id ? `services/${d.id}/command` : 'services', body);
    commands[r.id] = r.command; delete lineOf[r.id]; guided.add(r.id); draft = null; open = r.id; detail = null;
    await refresh();
  }

  // --- what Ontagio watches here, and what it cannot watch yet
  const sample = t => JSON.stringify({ontagio: 1, type: t, time: new Date().toISOString().slice(0, 19) + 'Z', severity: 'high', reason: 'unusual_time'});
  const HOW = {
    wazuh: () => L('Necesita Wazuh. En este ordenador se instala con <span class="mono">sudo ./deploy/laptop/install.sh</span>; después pulsa «Conectar otra vez».', 'It needs Wazuh. On this computer it is installed with <span class="mono">sudo ./deploy/laptop/install.sh</span>; then press “Connect again”.'),
    ssh: () => L('Pulsa «Conectar otra vez» y marca las entradas al servidor por SSH.', 'Press “Connect again” and tick the sign-ins to the server over SSH.'),
    log: () => L('Pulsa «Conectar otra vez» y añade el registro de tu programa o de tu servidor web.', 'Press “Connect again” and add the log of your program or of your web server.'),
    own: x => `${x.rule === 'sip_bruteforce' ? L('Si usas Asterisk, añade su registro con «Conectar otra vez». Si no: ', 'If you use Asterisk, add its log with “Connect again”. If not: ') : ''}${L('Solo tu programa puede saberlo. Pide a quien lo hizo que escriba esta línea en su registro cuando pase, y que ese registro esté conectado como «Cualquier programa»:', 'Only your program can know this. Ask whoever made it to write this line into its log when it happens, and connect that log as “Any program”:')}
      ${x.types.map(t => `<pre class="code mono" style="white-space:pre-wrap;word-break:break-all;margin:6px 0">${esc(sample(t))}</pre>`).join('')}${x.types.length ? L('Y esta al arrancar, para que Ontagio sepa que ya puede avisar:', 'And this one when it starts, so that Ontagio knows that it can tell you:') + `<pre class="code mono" style="white-space:pre-wrap;word-break:break-all;margin:6px 0">${esc(JSON.stringify({ontagio: 1, sends: x.types}))}</pre>` : ''}`,
  };
  function summary(d) {
    if (!d?.watch) return empty('…');
    const line = x => `<span>${w(RULE, x.rule)}${x.by.length ? ` <span class="faint" style="font-size:11px">· ${named(x.by)}</span>` : ''}</span>`;
    const some = s => d.watch.filter(x => x.state === s), rows = s => some(s).map(x => `<div class="frow" data-rule="${x.rule}" data-state="${s}">${line(x)}<span class="faint">${w(SEV, x.severity)}</span></div>`).join('');
    const missing = [...some('needs')].sort((a, b) => a.basic - b.basic);
    return `<p class="ok" style="margin:0 0 4px"><b>✓ ${L('Ontagio vigila', 'Ontagio watches')} (${some('on').length})</b></p>${rows('on')}
      ${some('listening').length ? `<p style="margin:14px 0 4px"><b>◌ ${L('Lee el registro, pero aún no ha visto ninguna línea así', 'It reads the log, but has not seen such a line yet')} (${some('listening').length})</b></p>${rows('listening')}` : ''}
      ${missing.length ? `<p class="warn" style="margin:14px 0 4px"><b>! ${L('Todavía no puede vigilar', 'It cannot watch yet')} (${missing.length})</b></p>${missing.map(x => `<details data-rule="${x.rule}" data-state="needs" style="margin:4px 0"><summary>${line(x)} <span class="pill2 badge-warn">${L('necesita este registro', 'needs this log')}</span></summary><div class="cap" style="margin:6px 0 10px 16px">${HOW[x.need](x)}</div></details>`).join('')}` : ''}`;
  }
  // Words that are on no list of ours: a model reads "other" instead.
  function unknown(d) {
    const o = d?.other_words || {}, n = (o.type || 0) + (o.reason || 0);
    return n ? `<div class="note amber" id="svcOther" style="margin-top:12px"><b>${L('Palabras fuera de la lista, 30 días', 'Words that are not on the list, 30 days')}: ${n.toLocaleString()}</b> (${L('tipo', 'type')}: ${(o.type || 0).toLocaleString()} · ${L('motivo', 'reason')}: ${(o.reason || 0).toLocaleString()}).<br>${unverified()} ${L('Un modelo de IA solo ve «other». Si son palabras normales de tu programa, conviene añadirlas a la lista (docs/watch.md); si no las conoces, mira quién escribe en ese registro.', 'An AI model only sees “other”. If they are normal words of your program, add them to the list (docs/watch.md); if you do not know them, check who writes into that log.')}</div>` : '';
  }
  const watchCard = (d, more = '') => `<div class="card" style="margin-top:14px;${more}" id="svcWatch"><h3>${L('Qué vigila Ontagio aquí', 'What Ontagio watches here')}</h3>${summary(d)}</div>`;

  // --- the simple way: the device installs everything by itself and shows one code
  const GET = 'git clone https://github.com/merzmostafaei/ontagio-agent.git && ./ontagio-agent/install.sh';
  const tailscale = () => { const t = S().tailscale; return !t ? '' : `<div class="note${t === 'running' ? '' : ' amber'}" id="svcTailscale" data-state="${esc(t)}" style="margin-bottom:14px">${t === 'running' ? `✓ ${L('Listo para dispositivos en otras redes.', 'Ready for devices in other networks.')}`
    : t === 'wait' ? L('Tailscale espera: el administrador de esa cuenta debe admitir este ordenador.', 'Tailscale waits: the administrator of that account must allow this computer.')
    : t === 'none' ? `${L('¿El dispositivo está en otra red? Entonces este ordenador necesita Tailscale. En su terminal, en la carpeta de Ontagio:', 'Is the device in another network? Then this computer needs Tailscale. In its terminal, in the folder of Ontagio:')} <span class="mono">sudo ./deploy/laptop/install.sh</span>`
    : `${L('¿El dispositivo está en otra red? Entra en Tailscale una vez, con la misma cuenta que allí. En la misma red no hace falta.', 'Is the device in another network? Sign in to Tailscale once, with the same account as there. In the same network it is not needed.')}<div style="margin-top:10px"><button type="button" class="btn ghost sm" data-svc="tailscale">${L('Entrar en Tailscale', 'Sign in to Tailscale')}</button></div>`}</div>`; };
  // The page draws itself again now and then; what was pasted stays.
  const device = () => `<div class="card" style="max-width:760px" id="svcDevice"><h3>${L('Añadir un dispositivo', 'Add a device')}</h3>${tailscale()}
    <form id="svcOneCode"><div class="field"><label for="svOne">${L('Pega el código del dispositivo', 'Paste the code of the device')}</label><textarea id="svOne" required rows="3" class="mono" spellcheck="false" autocomplete="off" placeholder="ontagio2~…">${esc($('#svOne')?.value || '')}</textarea></div>
      <div class="row"><button class="btn">${L('Conectar', 'Connect')}</button>${btn('back', L('Cancelar', 'Cancel'), '', 'ghost')}</div></form>
    <div class="note" style="margin-top:16px"><b>${L('¿Aún no tienes el código?', 'No code yet?')}</b> ${L('En ese dispositivo (Linux) abre la terminal. Esto lo instala todo y muestra el código en una ventana:', 'On that device (Linux) open the terminal. This installs everything and shows the code in a window:')}
      <pre class="code mono" id="svcGet" style="white-space:pre-wrap;word-break:break-all;margin:8px 0">${esc(GET)}</pre><button type="button" class="btn ghost sm" data-svc="copyGet">${L('Copiar', 'Copy')}</button>
      <p class="cap" style="margin-bottom:0">${L('¿Ya está instalado? Allí, el icono «Connect to Ontagio», o en la terminal', 'Already installed? There, the icon “Connect to Ontagio”, or in the terminal')} <span class="mono">sudo ontagio-agent code</span></p></div>
    <p class="cap" style="margin-top:14px"><button type="button" class="linkbtn" data-svc="otherWay">${L('Otras formas: Mac, Windows, este ordenador, o elegir los registros antes', 'Other ways: Mac, Windows, this computer, or choosing the logs first')}</button></p></div>`;

  // --- the steps after it
  // A service on this same computer needs no tunnel.
  const tunnel = m => S().tunnel && !m?.here, total = m => tunnel(m) ? 4 : 3;
  const head = (n, m = draft) => `<div class="faint" style="font-size:11px;margin-bottom:6px" id="svcStep">${L(`Paso ${n} de ${total(m)}`, `Step ${n} of ${total(m)}`)}</div>`;
  const where = (here, m) => `<span class="pill2 ${here ? 'badge-ok' : 'badge-warn'}">${here ? L('Aquí, en Ontagio', 'Here, in Ontagio') : m.here ? L('En la terminal de este ordenador', 'In the terminal of this computer') : L('En el servidor de tu servicio', 'On the server of your service')}</span>`;
  const expect = t => `<div class="note" style="margin:12px 0"><b>${L('Qué deberías ver', 'What you should see')}</b><br>${t}</div>`;
  const later = `<p class="cap" style="margin-top:12px">${'%'}</p>`;
  function guide(a, m) {
    const id = a.id, end = `<div class="row" style="margin-top:14px">${btn('command', L('Crear un comando nuevo', 'Make a new command'), id, 'ghost')}${m.again ? btn('cancel', L('Dejarlo como estaba', 'Leave it as it was'), id, 'ghost') : btn('remove', L('Quitar este servicio', 'Remove this service'), id, 'ghost')}</div>
      ${later.replace('%', L('Puedes cerrar esta página y seguir más tarde desde este mismo paso.', 'You can close this page and go on later from this same step.'))}`;
    const ending = m.code ? `<div class="row" style="margin-top:14px">${btn('new', L('Pegar otro código', 'Paste another code'), '', 'ghost')}${m.again ? btn('cancel', L('Dejarlo como estaba', 'Leave it as it was'), id, 'ghost') : btn('remove', L('Quitar este dispositivo', 'Remove this device'), id, 'ghost')}</div>` : end;
    const box = (n, title, here, html) => `<div class="card" style="max-width:760px" data-step-name="${m.step}">${m.code ? '' : head(n, m)}<h3>${title}</h3>${m.code ? '' : `<p>${where(here, m)}</p>`}${html}${ending}</div>`;
    const wait = text => `<p role="status" class="ok">◌ ${text}</p>`;
    if (m.step === 'expired' && m.code) return `<div class="card" style="max-width:760px" data-step-name="expired"><h3>${L('El código ha caducado', 'The code has expired')}</h3><p class="cap">${L('El dispositivo no terminó de conectarse en 24 horas. Allí:', 'The device did not finish connecting within 24 hours. There:')} <span class="mono">sudo ontagio-agent code</span></p>${ending}</div>`;
    if (m.step === 'expired') return `<div class="card" style="max-width:760px" data-step-name="expired">${head(2, m)}<h3>${L('El comando ha caducado', 'The command has expired')}</h3><p class="cap">${L('Cada comando vale 24 horas y una sola vez. Crea uno nuevo y pégalo en el servidor.', 'Each command works for 24 hours and only once. Make a new one and paste it on the server.')}</p>${end}</div>`;
    if (m.step === 'run' && tunnel(m) && (lineOf[id] || !commands[id])) return box(3, L('Trae la línea del servidor', 'Bring the line from the server'), true,
      `<p>${L('Copia la línea que empieza por <span class="mono">ontagio~</span> en la ventana del servidor y pégala aquí. No es secreta. Deja aquella ventana abierta.', 'Copy the line that begins with <span class="mono">ontagio~</span> in the window of the server and paste it here. It is not a secret. Leave that window open.')}</p>
      <form id="svcCode" data-id="${id}"><div class="field"><label for="svLine">${L('Línea del servidor', 'Line from the server')}</label><textarea id="svLine" required rows="3" class="mono" spellcheck="false" autocomplete="off" placeholder="ontagio~…"></textarea></div><button class="btn">${L('Comprobar', 'Check')}</button></form>
      <p class="cap" style="margin-top:12px">${L('¿No ha salido ninguna línea? Si ese servidor ya tiene otro servicio en Ontagio, no hace falta: esta página sigue sola.', 'No line appeared? If that server already has another service in Ontagio, it is not needed: this page goes on by itself.')}
      ${commands[id] ? `<button type="button" class="linkbtn" data-svc="showCommand" data-id="${id}">${L('Ver el comando otra vez', 'See the command again')}</button>` : L('¿Aún no has pegado el comando? Por seguridad solo se muestra una vez: crea uno nuevo.', 'You have not pasted the command yet? For safety it is shown only once: make a new one.')}</p>`);
    if (m.step === 'run' && commands[id]) return box(2, m.here ? L('Pega este comando en la terminal', 'Paste this command in the terminal') : L('Pega este comando en el servidor', 'Paste this command on the server'), false,
      `<p>${m.here ? L('Abre la terminal de este ordenador, pega el comando y pulsa Intro. Pide tu contraseña de Linux.', 'Open the terminal of this computer, paste the command and press Enter. It asks for your Linux password.') : {linux: L('Entra en el servidor (por ejemplo con SSH), pega el comando en la terminal y pulsa Intro.', 'Open the server (for example with SSH), paste the command in the terminal and press Enter.'),
        macos: L('En ese Mac abre <b>Terminal</b>, pega el comando y pulsa Intro. Te pedirá la contraseña del Mac.', 'On that Mac open <b>Terminal</b>, paste the command and press Enter. It asks for the password of the Mac.'),
        windows: L('En ese Windows busca <b>PowerShell</b>, ábrelo con el botón derecho como <b>administrador</b>, pega el comando y pulsa Intro.', 'On that Windows computer look for <b>PowerShell</b>, open it with a right click as <b>administrator</b>, paste the command and press Enter.')}[m.system]}</p>
      <pre class="code mono" id="svcCommand" style="max-height:90px;overflow:auto;white-space:pre-wrap;word-break:break-all">${esc(commands[id])}</pre>
      <div class="row" style="margin-top:8px"><button type="button" class="btn" data-svc="copy" data-id="${id}">${L('Copiar el comando', 'Copy the command')}</button></div>
      <p class="cap">${L('Es largo porque lleva el instalador dentro. Lleva una clave de un solo uso: no lo compartas.', 'It is long because the installer is inside. It carries a one-time key: do not share it.')}</p>
      ${expect(tunnel(m) ? L('Una lista de lo que va a cambiar y la pregunta <span class="mono">Go on? [y/N]</span>. Escribe <span class="mono">y</span> y pulsa Intro. Después sale una línea que empieza por <span class="mono">ontagio~</span>.', 'A list of what will change and the question <span class="mono">Go on? [y/N]</span>. Type <span class="mono">y</span> and press Enter. Then a line appears that begins with <span class="mono">ontagio~</span>.')
        : L('Una lista de lo que va a cambiar y la pregunta <span class="mono">Go on? [y/N]</span>. Escribe <span class="mono">y</span> y pulsa Intro. Al final sale <span class="mono">DONE</span> y esta página sigue sola.', 'A list of what will change and the question <span class="mono">Go on? [y/N]</span>. Type <span class="mono">y</span> and press Enter. At the end it says <span class="mono">DONE</span> and this page goes on by itself.'))}
      ${tunnel(m) ? `<button type="button" class="btn" data-svc="haveLine" data-id="${id}">${L('Ya veo la línea', 'I see the line')} →</button>` : wait(L('Esperando al servidor…', 'Waiting for the server…'))}`);
    if (m.step === 'run') return box(2, L('Esperando al servidor', 'Waiting for the server'), false, `${wait(L('Si ya pegaste el comando, esta página sigue sola.', 'If you have pasted the command, this page goes on by itself.'))}<p class="cap">${L('Por seguridad el comando solo se muestra una vez. Si no lo tienes, crea uno nuevo.', 'For safety the command is shown only once. If you do not have it, make a new one.')}</p>`);
    const mark = (state, text) => `<div class="frow"><span>${text}</span><b class="${state === 'ok' ? 'ok' : state === 'bad' ? 'warn' : ''}">${{ok: '✓', now: '◌', bad: '!', no: '·'}[state]}</b></div>`;
    const at = ['tunnel', 'agent', 'test'].indexOf(m.step), row = (i, text) => mark(at > i ? 'ok' : at === i ? (m.why ? 'bad' : 'now') : 'no', text);
    return box(total(m), L('Ontagio lo comprueba', 'Ontagio is checking'), true, `<p role="status">${m.why ? L('Aún no funciona. Ontagio lo sigue intentando.', 'It does not work yet. Ontagio keeps trying.') : L('No tienes que hacer nada. Suele tardar menos de dos minutos.', 'You do not have to do anything. It usually takes less than two minutes.')}</p>
      ${tunnel(m) ? row(0, L('El túnel con el servidor', 'The tunnel to the server')) : ''}${row(1, L('El agente instalado y con su propia clave', 'The agent installed, with a key of its own'))}${row(2, L('Un suceso de prueba, inofensivo', 'A harmless test event'))}
      ${m.why ? `<div class="note amber" style="margin:12px 0" id="svcWhy"><b>${L('Por qué', 'Why')}</b><br>${L(...WHY[m.why])}<br><span class="mono">${L('Direcciones probadas', 'Addresses tried')}: ${esc((m.endpoints || []).join(', ') || '—')} · UDP ${esc(m.port || '')}</span></div>
        ${m.why === 'tunnel_off' ? '' : `<form id="svcAddress" data-id="${id}"><div class="field"><label for="svAddr">${L('Dirección pública del servidor', 'Public address of the server')}</label><input id="svAddr" required maxlength="60" class="mono" placeholder="203.0.113.7"></div><button class="btn sm">${L('Probar esta dirección', 'Try this address')}</button></form>`}` : ''}
      ${m.step === 'agent' ? `<p class="cap">${L('Mira la ventana del servidor: si salió un error, explica allí el motivo.', 'Look at the window of the server: if there was an error, it says why.')}</p>` : ''}`);
  }
  const done = a => `<div class="card" style="max-width:760px;text-align:center" id="svcDone" data-step-name="connected"><div style="font-size:42px" class="ok" aria-hidden="true">✓</div><h3>${L('Conectado', 'Connected')}</h3>
    <p>${L(`Ontagio ya vigila <b>${esc(a.name)}</b>. El suceso de prueba ha llegado.`, `Ontagio is now watching <b>${esc(a.name)}</b>. The test event has arrived.`)}</p>
    <div class="row" style="justify-content:center">${btn('finish', L('Ver el servicio', 'See the service'), a.id)}${btn('new', L('Añadir otro', 'Add another'), '', 'ghost')}</div></div>`;

  // --- one service, and the list
  const lost = m => m.lost_events || m.lost_gaps ? `${(m.lost_events || 0).toLocaleString()}${m.lost_gaps ? ` + ${m.lost_gaps} ${L('huecos', 'gaps')}` : ''}` : '0';
  const status = (a, m) => step(m) && !m.again ? `<span class="pill2 badge-warn">● ${L('sin terminar', 'not finished')}</span>` : pill(AGENT, a.status);
  const warnings = (a, m) => `${a.status === 'silent' ? `<div class="note amber" style="margin-bottom:14px"><b>${L('Sin señal desde', 'No signal since')} ${date(a.last_seen)}.</b> ${L('Que no haya alertas ahora no significa que todo vaya bien: Ontagio no ve este servicio. Comprueba que el servidor y su red funcionan; allí:', 'No alerts now does not mean that all is well: Ontagio cannot see this service. Check that the server and its network work; there:')} <span class="mono">${m.system === 'windows' ? '' : 'sudo '}ontagio-agent status</span></div>` : ''}
    ${m.lost_events || m.lost_gaps ? `<div class="note amber" style="margin-bottom:14px"><b>${L('Se han perdido datos', 'Data was lost')}</b> (${L('la última vez', 'last time')}: ${date(m.lost_at)}). ${L('Sucesos perdidos', 'Events lost')}: ${m.lost_events}. ${L('Huecos en registros', 'Gaps in logs')}: ${m.lost_gaps}. ${L('Suele pasar tras mucho tiempo sin conexión, o si un registro se borra antes de leerlo.', 'It usually happens after a long time without connection, or when a log is deleted before it was read.')}</div>` : ''}
    ${(m.problems || []).length ? `<div class="note amber" style="margin-bottom:14px"><b>${L('Hay registros que no se pueden leer', 'Some logs cannot be read')}</b>${m.problems.map(p => `<br><span class="mono">${esc(p.log)}</span>: ${w(PROBLEM, p.word)}`).join('')}</div>` : ''}`;
  function page(a, m) {
    const d = detail?.id === a.id ? detail : null;
    if (!d) load(a.id);
    return `<div class="row" style="margin-bottom:14px">${btn('back', `← ${L('Servicios', 'Services')}`, '', 'ghost')}<h3 style="margin:0">${esc(a.name)}</h3>${status(a, m)}</div>
      ${(d?.suggest || []).length && !viewer() ? `<div class="note" id="svcSuggest" style="margin-bottom:14px">${d.suggest.map(g => `<div class="row" style="gap:8px;margin:4px 0"><span style="flex:1;min-width:200px">${L('Los registros hacen pensar que este servicio también tiene:', 'The logs suggest that this service also has:')} <b>${named(g)}</b>. ${L('¿Es así?', 'Is that so?')}</span>${g.map(i => `<button type="button" class="btn sm" data-svc="yes" data-id="${a.id}" data-item="${i}">＋ ${named([i])}</button>`).join('')}<button type="button" class="btn ghost sm" data-svc="no" data-id="${a.id}" data-item="${g.join(' ')}">No</button></div>`).join('')}</div>` : ''}
      ${m.again && step(m) ? `<div class="note" style="margin-bottom:14px">${L('Hay una conexión nueva sin terminar.', 'A new connection is not finished.')} ${btn('guide', L('Seguir', 'Go on'), a.id)}</div>` : ''}${warnings(a, m)}
      <div class="grid g3" style="margin-bottom:14px">${stat(L('Último suceso', 'Last event'), ago(m.last_event), m.last_event ? date(m.last_event) : L('aún ninguno', 'none yet'))}${stat(L('Última señal del agente', 'Last signal of the agent'), ago(a.last_seen), `${L('versión', 'version')} ${esc(a.version || '—')}`)}
        ${stat(L('Sucesos perdidos', 'Events lost'), lost(m), m.lost_at ? date(m.lost_at) : L('ninguno', 'none'), m.lost_events || m.lost_gaps ? 'warn' : 'ok')}</div>
      <div class="card" style="margin-bottom:14px"><h3>${L('Conexión', 'Connection')}</h3><div class="frow"><span>${L('Sistema', 'System')}</span><b>${esc(a.platform)}</b></div>${tunnel(m) ? `<div class="frow"><span>${L('Túnel', 'Tunnel')}</span><b>${m.tunnel ? L('abierto', 'open') : L('sin respuesta', 'no answer')}</b></div>` : ''}
        <div class="frow"><span>${L('Lee', 'Reads')}</span><b class="mono">${(m.logs || []).map(g => g.from === 'ssh' ? 'SSH' : esc(g.name)).join(', ') || '—'}</b></div>
        ${a.version && S().version && a.version !== S().version ? `<p class="cap">${L('Hay una versión nueva del agente. En el servidor:', 'There is a new version of the agent. On the server:')} <span class="mono">${m.system === 'windows' ? '' : 'sudo '}ontagio-agent update</span></p>` : ''}
        ${viewer() ? '' : `<div class="row" style="margin-top:12px">${btn('again', L('Conectar otra vez', 'Connect again'), a.id, 'ghost')}${btn('remove', L('Quitar', 'Remove'), a.id, 'ghost')}</div>`}</div>
      <div class="card" style="margin-bottom:14px" id="svcHas"><h3>${L('Qué tiene este servicio', 'What this service has')}</h3><p>${named(m.has || []) || L('Nada marcado: solo las alertas básicas.', 'Nothing ticked: only the basic alerts.')}${m.other ? `<br><span class="faint">${L('Algo más', 'Something else')}: ${esc(m.other)} · ${L('solo alertas básicas', 'basic alerts only')}</span>` : ''}</p>${viewer() ? '' : btn('has', L('Cambiar', 'Change'), a.id, 'ghost')}</div>
      <div class="card scroll" style="margin-bottom:14px" id="svcTickets"><h3>${L('Alertas de este servicio', 'Alerts of this service')}</h3>${d ? d.tickets.length ? `<table><tbody>${d.tickets.map(t => `<tr><td class="mono">#${t.number}</td><td>${w(RULE, t.rule)}</td><td>${w(SEV, t.severity)}</td><td>${t.stage === 'closed' ? L('cerrado', 'closed') : esc(t.stage)}</td><td>${t.count}</td><td>${date(t.last_ts)}</td><td><button class="btn ghost sm" data-ticket="${t.number}">${L('Abrir', 'Open')}</button></td></tr>`).join('')}</tbody></table>` : empty(L('Ninguna.', 'None.')) : empty('…')}</div>
      <div class="card scroll" id="svcEvents"><h3>${L('Sucesos de este servicio', 'Events of this service')}</h3>${d ? d.events.length ? `<table><tbody>${d.events.map(e => `<tr><td class="faint">${date(e.ts)}</td><td class="${e.suspicious ? 'warn' : ''}">${w(KIND, e.kind)}</td><td>${esc(e.service)}</td><td class="mono">${[esc(e.src_ip), e.data.port ? ':' + e.data.port : '', e.kind === 'service.event' && e.data.type ? fromLog('events', e.data.type) : '', e.data.reason ? fromLog('reasons', e.data.reason) : ''].filter(Boolean).join(' · ')}</td></tr>`).join('')}</tbody></table>` : empty(L('Aún no ha llegado ninguno.', 'None has arrived yet.')) : empty('…')}${unknown(d)}</div>${watchCard(d)}`;
  }
  async function load(id) {
    if (busy) return;
    busy = true;
    try { const d = await api('services/' + id); if (open === id) { detail = {id, at: Date.now(), ...d}; setTimeout(render); } } catch (e) { if (open === id) { open = null; oops(e); setTimeout(render); } } finally { busy = false; }
  }
  const first = () => empty(`<p>${L('Aún no hay ningún servicio.', 'There is no service yet.')}</p>${viewer() ? '' : `<button type="button" class="btn" data-svc="new">＋ ${L('Añade tu primer servicio', 'Add your first service')}</button>`}`);
  const list = () => `${S().ready ? '' : `<div class="note amber" style="margin-bottom:14px">${L(...ERR[S().version ? 'tunnel_off' : 'agent_missing'])}</div>`}
    <div class="card scroll"><div class="row" style="margin-bottom:10px"><h3 style="flex:1;margin:0">${L('Tus servicios', 'Your services')}</h3>${all().length && !viewer() ? btn('new', `＋ ${L('Añadir servicio', 'Add a service')}`) : ''}</div>
    ${all().length ? `<table id="svcList"><thead><tr><th>${L('Servicio', 'Service')}</th><th>${L('Qué tiene', 'What it has')}</th><th>${L('Sistema', 'System')}</th><th>${L('Estado', 'State')}</th><th>${L('Último suceso', 'Last event')}</th><th>${L('Última señal', 'Last signal')}</th><th>${L('Perdidos', 'Lost')}</th><th></th></tr></thead><tbody>${all().map(a => { const m = more(a);
      return `<tr data-service="${a.id}"><td><b>${esc(a.name)}</b></td><td class="faint" style="max-width:230px;font-size:12px">${named(m.has || []) || '—'}</td><td>${esc(a.platform)}</td><td>${status(a, m)}${(m.problems || []).length ? ` <span class="pill2 badge-warn">${L('registro ilegible', 'unreadable log')}</span>` : ''}</td><td>${ago(m.last_event)}</td><td>${ago(a.last_seen)}</td><td class="${m.lost_events || m.lost_gaps ? 'warn' : ''}">${lost(m)}</td>
      <td>${btn(step(m) && !m.again ? 'guide' : 'open', step(m) && !m.again ? L('Seguir', 'Go on') : L('Abrir', 'Open'), a.id, 'ghost')}</td></tr>`; }).join('')}</tbody></table>` : first()}</div>`;
  const known = id => { if (detail?.id !== id) load(id); return detail?.id === id ? detail : null; };
  function pages() {
    if (adding) return device();
    if (draft) return form();
    const a = all().find(x => x.id === open), m = a && more(a);
    if (!a) { open = null; return list(); }
    if (guided.has(a.id) || step(m) && !m.again) {
      const back = `<div class="row" style="margin-bottom:14px">${btn('back', `← ${L('Servicios', 'Services')}`, '', 'ghost')}<b>${esc(a.name)}</b></div>`;
      guided.add(a.id);
      if (!step(m)) { delete commands[a.id]; return back + done(a) + watchCard(known(a.id), 'max-width:760px'); }
      return viewer() ? back + empty(L('Este servicio aún no está conectado.', 'This service is not connected yet.')) : back + guide(a, m) + (['run', 'expired'].includes(m.step) ? watchCard(known(a.id), 'max-width:760px') : '');
    }
    if (detail?.id === a.id && Date.now() - detail.at > 9000) load(a.id);
    return page(a, m);
  }
  const vpn = () => S().tunnel ? `<div class="note" style="margin-bottom:14px">${L('Cada servidor habla con Ontagio por un túnel WireGuard propio. Lo abre este ordenador, así que tu router no necesita ningún puerto abierto. Por el túnel solo se llega a la entrada de los agentes, nunca a este panel.', 'Each server talks to Ontagio through a WireGuard tunnel of its own. This computer opens it, so your router needs no open port. Through the tunnel only the entrance for agents can be reached, never this console.')}</div>
      <div class="card scroll"><h3>${L('Túneles', 'Tunnels')}</h3>${all().length ? `<table><tbody>${all().filter(a => tunnel(more(a))).map(a => { const m = more(a); return `<tr><td>${esc(a.name)}</td><td>${m.tunnel ? `<span class="pill2 badge-ok">● ${L('abierto', 'open')}</span>` : `<span class="pill2 badge-warn">● ${L('sin respuesta', 'no answer')}</span>`}</td><td class="mono">${esc((m.endpoints || []).join(', '))}</td></tr>`; }).join('')}</tbody></table>` : first()}</div>`
    : `<div class="card"><h3>${L('Sin túnel', 'No tunnel')}</h3><p class="cap">${L('En esta instalación los agentes envían directamente por HTTPS, con una clave propia. Tu panel no necesita VPN.', 'In this installation the agents send directly over HTTPS, with a key of their own. Your console does not need a VPN.')}</p></div>`;

  const act = {
    new: () => here(() => { adding = S().tunnel; draft = adding ? null : fresh(); open = null; }), otherWay: () => here(() => { adding = false; draft = fresh(); open = null; }), back: () => { draft = null; adding = false; open = null; render(); },
    // The page opens at the click, because a browser stops windows that open later.
    tailscale: async (_, b) => {
      const w = window.open('', '_blank'); if (w) w.opener = null; if (b) b.disabled = true;
      try { const r = await api('services/tailscale', {}); if (r.link && w) w.location.replace(r.link); else { w?.close(); if (r.link) location.assign(r.link); else await refresh(); } }
      catch (e) { w?.close(); oops(e); } finally { if (b) b.disabled = false; }
    },
    copyGet: async () => { try { await navigator.clipboard.writeText(GET); toast(L('Copiado', 'Copied')); } catch { getSelection().selectAllChildren($('#svcGet')); toast(L('Pulsa Ctrl+C para copiar', 'Press Ctrl+C to copy')); } }, open: id => show(+id), guide: id => { guided.add(+id); show(+id); },
    finish: id => { guided.delete(+id); show(+id); },
    system: id => { keep(); draft.system = id; draft.logs.forEach(g => { if (g.from === 'journal' && id !== 'linux') g.from = 'file'; }); render(); },
    addLog: () => { keep(); if (draft.logs.length < 9) draft.logs.push({from: 'file', parser: 'app', name: ''}); render(); $$('[data-log] input').at(-1)?.focus(); }, dropLog: i => { keep(); draft.logs.splice(+i, 1); render(); },
    copy: async (id, b) => { try { await navigator.clipboard.writeText(commands[id]); toast(L('Copiado', 'Copied')); } catch { getSelection().selectAllChildren($('#svcCommand')); toast(L('Pulsa Ctrl+C para copiar', 'Press Ctrl+C to copy')); } },
    haveLine: id => { lineOf[id] = true; render(); $('#svLine')?.focus(); }, showCommand: id => { delete lineOf[id]; render(); },
    has: id => { const m = S().each[id]; dialog(L('Qué tiene este servicio', 'What this service has'), `<form id="svcHasForm" data-id="${id}"><p class="cap">${L('Lo que marques añade alertas o las hace más urgentes. Las básicas están siempre activas.', 'What you tick adds alerts or makes them more urgent. The basic ones are always on.')}</p>${checklist({has: m.has, other: m.other})}<button class="btn">${L('Guardar', 'Save')}</button></form>`); },
    yes: (id, b) => api(`services/${id}/has`, {has: [...S().each[id].has, b.dataset.item]}).then(() => { detail = null; toast(L('Añadido', 'Added')); return refresh(); }).catch(oops),
    no: (id, b) => api(`services/${id}/has`, {no: b.dataset.item.split(' ')}).then(() => { detail = null; return refresh(); }).catch(oops),
    command: id => api(`services/${id}/command`, {}).then(r => { commands[id] = r.command; delete lineOf[id]; return refresh(); }).catch(oops),
    cancel: id => api(`services/${id}/cancel`, {}).then(() => { guided.delete(+id); return refresh(); }).catch(oops),
    again: id => { const m = S().each[id], logs = m.logs || []; draft = {id: +id, here: m.here, name: all().find(a => a.id === +id).name, system: m.system, wazuh: m.wazuh, ssh: !logs.length || logs.some(g => g.from === 'ssh'), logs: logs.filter(g => g.from !== 'ssh').map(g => ({...g}))}; render(); },
    remove: id => { const a = all().find(x => x.id === +id), other = all().length > 1; dialog(L('Quitar servicio', 'Remove service'), `<p>${L(`Ontagio deja de vigilar <b>${esc(a.name)}</b> ahora mismo. Sus sucesos, alertas y casos se conservan.`, `Ontagio stops watching <b>${esc(a.name)}</b> right now. Its events, alerts and cases are kept.`)}${other ? ' ' + L('Tus otros servicios no cambian.', 'Your other services do not change.') : ''}</p>
      ${more(a).enrolled || a.last_seen ? `<p class="cap">${L('Para quitar también el programa, en ese servidor:', 'To remove the program as well, on that server:')} <span class="mono">${more(a).system === 'windows' ? '' : 'sudo '}ontagio-agent uninstall ${a.id}</span></p>` : ''}${btn('removeYes', L('Quitar', 'Remove'), id)}`); },
    removeYes: id => api(`agents/${id}/revoke`, {}).then(() => { closeDialog(); guided.delete(+id); open = null; toast(L('Servicio quitado', 'Service removed')); return refresh(); }).catch(oops),
  };
  const forms = {svcOneCode: async () => { const r = await api('services/device', {code: $('#svOne').value}); guided.add(r.id); await refresh(); show(r.id); }, svcForm: send, svcHasForm: f => api(`services/${f.dataset.id}/has`, ticked()).then(() => { closeDialog(); detail = null; toast(L('Guardado. Vale desde ahora.', 'Saved. It counts from now on.')); return refresh(); }), svcCode: f => api(`services/${f.dataset.id}/code`, {code: $('#svLine').value}).then(refresh), svcAddress: f => api(`services/${f.dataset.id}/address`, {address: $('#svAddr').value}).then(refresh)};
  return {
    pages: {agentes: pages, vpn},
    onOpen: () => { if (!ours) { draft = null; adding = false; open = null; } },
    onClick: (e, q) => { const b = q('[data-svc]'); if (!b) return false; act[b.dataset.svc]?.(b.dataset.id, b); return true; },
    onChange: el => { if (el.id !== 'svHere') return false; keep(); render(); return true; },
    onSubmit: f => { const go2 = forms[f.id]; if (!go2) return false; const b = $('button:not([type=button])', f); b.disabled = true; Promise.resolve(go2(f)).catch(oops).finally(() => { b.disabled = false; }); return true; },
    addFirst: first,
  };
};
