// Response console, dry-run only. Nothing here or on the server is ever carried out.
const STATUS = {waiting: ['espera aprobación', 'waiting for approval', 'badge-warn'], simulated: ['simulada', 'simulated', 'badge-ok'], refused: ['rechazada', 'refused', ''], expired: ['caducada', 'expired', ''], withdrawn: ['retirada', 'withdrawn', '']};
const PARAM = {address: ['Dirección', 'Address'], user: ['Cuenta del servidor', 'Account on the server'], service: ['Servicio', 'Service'], keep: ['Dirección que conserva el acceso SSH (la tuya)', 'Address that keeps SSH access (yours)'], key: ['Clave', 'Key']};
const KEY = {agent: ['Clave del agente de Ontagio', 'Key of the Ontagio agent'], ssh_host: ['Claves SSH del servidor', 'SSH keys of the server']};
const MSG = {
  address_bad: ['Escribe una sola dirección IP válida, sin red ni nombre.', 'Type one valid IP address, not a network or a name.'],
  address_loopback: ['Esa dirección es el propio servidor. Bloquearla pararía sus servicios.', 'That address is the server itself. Blocking it would stop its services.'],
  address_private: ['Esa dirección es de una red privada: podrías dejar fuera a tu propia red o a tu VPN.', 'That address belongs to a private network: you could shut out your own network or VPN.'],
  address_ontagio: ['Esa dirección es la de Ontagio. Bloquearla te dejaría sin vigilancia.', 'That address is Ontagio itself. Blocking it would leave you without monitoring.'],
  address_yours: ['Esa es la dirección desde la que estás conectado ahora. Te quedarías fuera.', 'That is the address you are connected from now. You would be locked out.'],
  user_bad: ['Ese nombre de cuenta no es válido: minúsculas, números, - y _.', 'That account name is not valid: small letters, numbers, - and _.'],
  user_root: ['No se cierran las sesiones de root: podrías quedarte sin acceso al servidor.', 'Sessions of root are not ended: you could lose access to the server.'],
  service_unknown: ['El agente de ese servidor no conoce ese servicio.', 'The agent of that server does not know that service.'],
  service_unsafe: ['El nombre de ese servicio tiene caracteres peligrosos en una orden. No se prepara nada con él.', 'The name of that service has characters that are dangerous in a command. Nothing is prepared with it.'],
  server_unknown: ['Ese servidor ya no está conectado a Ontagio.', 'That server is no longer connected to Ontagio.'], ticket_closed: ['El ticket está cerrado.', 'The ticket is closed.'],
  too_many_waiting: ['Ya hay demasiadas solicitudes esperando. Decide antes sobre ellas.', 'Too many requests are waiting. Decide on them first.'], not_allowed: ['Tu cuenta solo puede mirar.', 'Your account can only look.'],
  own_request: ['Otra persona de tu empresa tiene que aprobar tu solicitud.', 'Another person of your company has to approve your request.'], already_decided: ['Ya se decidió sobre esta solicitud.', 'This request was already decided.'],
  request_withdrawn: ['Se retiró al desactivar a la persona que la pidió. Haz una nueva.', 'It was withdrawn when the person who asked was deactivated. Make a new one.'],
  request_expired: ['La solicitud ha caducado. Haz una nueva.', 'The request has expired. Make a new one.'], request_changed: ['Algo ha cambiado desde la solicitud. Haz una nueva.', 'Something changed since the request. Make a new one.'],
};

export default kit => {
  const {L, esc, api, state, toast, fail, dialog, w, pill, who, date, frow, empty, F, PW, CODE, $} = kit;
  let actions = null;                   // the catalogue: the same for everybody, so it is loaded once
  const mine = () => state().response, name = a => esc(actions?.[a]?.[kit.lang()].name || a);
  const load = async () => actions ||= await api('responses/catalogue');
  const oops = e => { const box = $('#rsError'); if (!MSG[e.message] || !box) return fail(e); box.textContent = L(...MSG[e.message]); box.hidden = false; };
  const errorBox = '<div class="note amber" id="rsError" role="alert" style="margin:10px 0" hidden></div>';
  const banner = `<div class="note amber" style="margin-bottom:14px">`;
  const sim = () => `${banner}<b>${L('SIMULACIÓN', 'SIMULATION')}</b> · ${L('No se ha cambiado nada en tu servidor. Ontagio no puede ejecutar órdenes: si quieres hacerlo, lo haces tú con los pasos que te damos.', 'Nothing was changed on your server. Ontagio cannot run commands: if you want it done, you do it yourself with the steps we give you.')}</div>`;
  const table = list => list.length ? `<table><thead><tr><th>#</th><th>${L('Acción', 'Action')}</th><th>${L('Servidor', 'Server')}</th><th>Ticket</th><th>${L('Estado', 'State')}</th><th>${L('Pedida', 'Requested')}</th><th></th></tr></thead><tbody>${list.map(r =>
    `<tr><td class="mono">${r.number}</td><td>${name(r.action)}<div class="faint mono">${esc(r.params.key ? L(...KEY[r.params.key]) : Object.values(r.params).join(' '))}</div></td><td>${esc(r.server)}</td><td class="mono">#${r.ticket}</td><td>${pill(STATUS, r.status)}</td><td>${date(r.created)}<div class="faint">${who(r.requester)}</div></td><td><button class="btn ghost sm" data-rsopen="${r.number}">${L('Ver', 'See')}</button></td></tr>`).join('')}</tbody></table>`
    : empty(L('Ninguna solicitud todavía.', 'No requests yet.'));

  async function choose(n) {
    await load();
    dialog(`${L('Preparar respuesta', 'Prepare a response')} · ticket #${n}`, sim() + Object.keys(actions).map(a =>
      `<button class="kc" data-rspick="${a}" data-n="${n}" style="width:100%;text-align:left;margin-bottom:8px"><div class="ti">${name(a)}</div><div class="me">${esc(actions[a][kit.lang()].effect)}</div></button>`).join(''));
  }
  function form(a, n) {
    const S = state(), t = S.tickets.find(x => x.number === n), text = actions[a][kit.lang()];
    const pick = (id, label, inner) => `<div class="field"><label for="${id}">${label}</label><select id="${id}" required>${inner}</select></div>`;
    const servers = S.agents.map(x => `<option value="${x.id}" ${x.id === t?.agent_id ? 'selected' : ''}>${esc(x.name)}</option>`).join('');
    const services = S.agents.map(x => `<optgroup label="${esc(x.name)}">${(x.snapshot.services || []).map(s => `<option value="${x.id}|${esc(s.name)}" ${x.id === t?.agent_id && s.name === t.data.service ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</optgroup>`).join('');
    const label = k => L(...PARAM[k]), field = {
      address: () => F('rsParam', label('address'), 'text', `maxlength="45" autocomplete="off" value="${esc(t?.data.src_ip || '')}"`), user: () => F('rsParam', label('user'), 'text', 'maxlength="32" autocomplete="off"'),
      keep: () => F('rsParam', label('keep'), 'text', 'maxlength="45" autocomplete="off"'), key: () => pick('rsParam', label('key'), Object.keys(KEY).map(k => `<option value="${k}">${L(...KEY[k])}</option>`).join('')), service: () => pick('rsParam', label('service'), services),
    }[actions[a].params[0]]();
    dialog(name(a), `${sim()}<p class="cap">${esc(text.effect)} <b>${L('Riesgo', 'Risk')}:</b> ${esc(text.risk)}</p><form id="rsForm" data-a="${a}" data-n="${n}">${a === 'restart_service' ? '' : pick('rsAgent', L('Servidor', 'Server'), servers)}${field}${errorBox}
      <button class="btn sm">${L('Ver qué se haría', 'See what would be done')}</button></form>`);
  }
  async function ask(f) {
    const a = f.dataset.a, value = $('#rsParam').value, cut = value.indexOf('|'), service = a === 'restart_service';
    const r = await api(`tickets/${f.dataset.n}/responses`, {action: a, agent: +(service ? value.slice(0, cut) : $('#rsAgent').value), params: {[actions[a].params[0]]: service ? value.slice(cut + 1) : value.trim()}});
    await kit.refresh(); await open(r.number);
  }
  async function open(n) {
    await load();
    const r = await api('responses/' + n), p = r.preview, x = p[kit.lang()], me = mine(), waiting = r.status === 'waiting', approve = !r.mine || me.alone && !r.needs_second;
    const code = (title, list) => list.length ? `<h3 style="margin-top:14px">${title}</h3><pre class="code" style="overflow-x:auto">${esc(list.join('\n'))}</pre>` : '';
    dialog(`${L('Respuesta', 'Response')} #${n} · ${name(r.action)}`, `${sim()}<div class="row" style="margin-bottom:10px">${pill(STATUS, r.status)}</div><p id="rsWhat"><b>${esc(x.what)}</b></p>
      <p class="cap">${esc(x.effect)} <b>${L('Riesgo', 'Risk')}:</b> ${esc(x.risk)}</p>${frow(L('Pedida por', 'Requested by'), `${who(r.requester)} · ${date(r.created)}`)}
      ${r.decider ? frow(r.status === 'simulated' ? L('Aprobada por', 'Approved by') : L('Rechazada por', 'Refused by'), `${who(r.decider)} · ${date(r.decided_at)}`) : frow(L('Caduca', 'Expires'), date(r.expires))}
      ${r.self_approved ? `<p class="cap">${L('La aprobó la misma persona que la pidió, porque es la única cuenta que puede aprobar en tu empresa.', 'The person who asked also approved it, because it is the only account that can approve in your company.')}</p>` : ''}
      <h3 style="margin-top:14px">${L('Para hacerlo tú a mano', 'To do it yourself by hand')}</h3>${x.steps.length ? `<ol class="cap" style="padding-left:18px">${x.steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>` : ''}${code(L('Órdenes (Ontagio no las ejecuta)', 'Commands (Ontagio does not run them)'), p.commands)}
      <h3 style="margin-top:14px">${L('Cómo deshacerlo', 'How to undo it')}</h3><p class="cap">${esc(x.undo)}</p>${code(L('Órdenes', 'Commands'), p.undo_commands)}
      ${waiting && me.may ? `<form id="rsDecide" data-n="${n}" data-hash="${esc(r.hash)}" data-d="${approve ? 'approve' : 'refuse'}" style="margin-top:14px">${approve ? '' : `<div class="note">${L(...MSG.own_request)}${me.alone ? ` ${L('Ahora no hay nadie más que pueda. Rechaza esta solicitud y haz una nueva si aún hace falta.', 'Right now nobody else can. Refuse this request and make a new one if it is still needed.')}` : ''}</div>`}
        ${PW()}${state().user.totp ? CODE() : ''}${errorBox}<div class="row">${approve ? `<button class="btn sm" data-rsd="approve">${L('Aprobar la simulación', 'Approve the simulation')}</button>` : ''}<button class="btn ghost sm" data-rsd="refuse">${L('Rechazar', 'Refuse')}</button></div></form>` : ''}`);
  }
  async function decide(f) {
    const d = f.dataset;
    await api('responses/' + d.n, {decision: d.d, hash: d.hash, password: $('#acPw').value, code: $('#acCode')?.value});
    await kit.refresh(); await open(+d.n); toast(d.d === 'approve' ? L('Simulada. No se ha cambiado nada en tu servidor.', 'Simulated. Nothing was changed on your server.') : L('Rechazada', 'Refused'));
  }
  return {
    // A simulation: in real use (not the demo) neither the page nor the buttons are shown.
    sections: {respuesta: ['⛨', 'Respuesta', 'Response', 'Simulación: no se ejecuta nada', 'Simulation: nothing is carried out']},
    pages: {respuesta: () => `${sim()}<div class="card" style="margin-bottom:14px"><h3>${L('Cómo funciona', 'How it works')}</h3><p class="cap" style="margin:0">${L('Abre un ticket y pulsa «Preparar respuesta». Verás qué se haría, el riesgo y cómo deshacerlo. Después una persona lo aprueba o lo rechaza con su contraseña. Si en tu empresa puede aprobar más de una persona, tiene que ser otra.', 'Open a ticket and choose “Prepare a response”. You see what would be done, the risk and how to undo it. Then a person approves or refuses it with their password. If more than one person in your company can approve, it has to be somebody else.')} ${L(`Las solicitudes caducan a los ${mine().minutes} minutos.`, `Requests expire after ${mine().minutes} minutes.`)}</p></div>
      <div class="card scroll"><h3>${L('Solicitudes', 'Requests')}</h3>${table(mine().requests)}</div>`},
    ticket: t => { if (!state().demo) return ''; const list = mine().requests.filter(r => r.ticket === t.number), can = mine().may && t.stage !== 'closed' && state().agents.length;
      return !can && !list.length ? '' : `<div class="row" style="margin-top:10px">${can ? `<button class="btn ghost sm" data-rsnew="${t.number}">${L('Preparar respuesta (simulación)', 'Prepare a response (simulation)')}</button>` : ''}${list.slice(0, 5).map(r => `<button class="btn ghost sm" data-rsopen="${r.number}">${L('Respuesta', 'Response')} #${r.number} · ${w(STATUS, r.status)}</button>`).join('')}</div>`; },
    onOpen: k => { if (k === 'respuesta' && !actions) load().then(kit.render).catch(fail); },
    onClick: (e, q) => { let b;
      if (b = q('[data-rsd]')) b.form.dataset.d = b.dataset.rsd;            // the form is sent right after this
      else if (b = q('[data-rsnew]')) choose(+b.dataset.rsnew).catch(fail);
      else if (b = q('[data-rspick]')) form(b.dataset.rspick, +b.dataset.n);
      else if (b = q('[data-rsopen]')) open(+b.dataset.rsopen).catch(fail);
      return !!b; },
    onSubmit: f => { const go = {rsForm: ask, rsDecide: decide}[f.id]; if (!go) return false; const box = $('#rsError'); if (box) box.hidden = true; go(f).catch(oops); return true; },
  };
};
