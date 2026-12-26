// Connecting the customer's own AI: read-only keys for the MCP entrance.
export default kit => {
  const {L, $, esc, api, fail, toast, dialog, closeDialog, pill, date, empty, F, PW, CODE, state} = kit;
  let data = null;
  const load = () => api('mcp').then(d => { data = d; kit.render(); }).catch(fail);
  const STATE = {live: ['activa', 'active', 'badge-ok'], revoked: ['anulada', 'revoked', ''], expired: ['caducada', 'expired', '']};
  const RESULT = {ok: ['bien', 'ok', 'badge-ok'], not_found: ['no existe', 'not found', ''], bad_arguments: ['petición incorrecta', 'wrong request', ''],
    unknown_tool: ['herramienta desconocida', 'unknown tool', 'badge-warn'], too_many: ['demasiadas peticiones', 'too many requests', 'badge-warn'], error: ['error', 'error', 'badge-warn']};
  const TOOL = {get_overview: ['Estado general', 'Security state'], list_tickets: ['Lista de tickets', 'List of tickets'], get_ticket: ['Un ticket', 'One ticket'],
    list_breach_cases: ['Lista de casos', 'List of cases'], get_breach_case: ['Un caso', 'One case'], get_ticket_events: ['Eventos de un ticket', 'Events of a ticket'], get_service_checklist: ['Qué tiene un servicio', 'What a service has'], unknown: ['—', '—'], any: ['—', '—']};
  const ERR = {too_many_tokens: ['Tu empresa ya tiene 10 claves activas. Anula una primero.', 'Your company already has 10 active keys. Revoke one first.'],
    bad_days: ['Elige entre 1 y 365 días', 'Choose from 1 to 365 days'], not_allowed: ['Tu cuenta solo puede mirar', 'Your account can only look']};
  const failed = e => ERR[e.message] ? toast(L(...ERR[e.message])) : fail(e);
  const address = () => location.origin + '/mcp';
  const viewer = () => state().user.role !== 'customer';
  const config = () => JSON.stringify({mcpServers: {ontagio: {type: 'http', url: address(), headers: {Authorization: 'Bearer ${ONTAGIO_AI_KEY}'}}}}, null, 2);
  const th = (...names) => `<thead><tr>${names.map(n => `<th>${n}</th>`).join('')}</tr></thead>`;
  const copy = id => `<button class="btn ghost sm" data-mcp="copy" data-from="${id}">${L('Copiar', 'Copy')}</button>`;

  const tokens = () => !data.tokens.length ? empty(L('Todavía no hay claves', 'No keys yet')) :
    `<table id="mcpKeys">${th(L('Nombre', 'Name'), L('Estado', 'State'), L('Creada por', 'Made by'), L('Caduca', 'Ends'), L('Último uso', 'Last used'), '')}<tbody>${data.tokens.map(t =>
      `<tr><td>${esc(t.name)}${t.investigate ? ` <span class="pill2 badge-warn">${L('investigar', 'investigate')}</span>` : ''}</td><td>${pill(STATE, t.state)}</td><td>${kit.who(t.by)}</td><td>${date(t.expires)}</td><td>${date(t.last_used)}</td><td>${t.state === 'live' && !viewer() ? `<button class="btn ghost sm" data-mcp="revoke" data-n="${t.id}">${L('Anular', 'Revoke')}</button>` : ''}</td></tr>`).join('')}</tbody></table>`;
  const calls = () => !data.calls.length ? empty(L('Tu IA todavía no ha preguntado nada', 'Your AI has not asked anything yet')) :
    `<table id="mcpCalls">${th(L('Hora', 'Time'), L('Clave', 'Key'), L('Qué ha leído', 'What it read'), L('Resultado', 'Result'))}<tbody>${data.calls.map(c =>
      `<tr><td class="faint">${date(c.ts)}</td><td>${esc(c.name)}</td><td>${kit.w(TOOL, c.tool)}</td><td>${pill(RESULT, c.result)}</td></tr>`).join('')}</tbody></table>`;

  const card = () => `<div class="card scroll" id="mcp" style="margin-top:14px"><h3>${L('Conecta tu IA (MCP)', 'Connect your AI (MCP)')} <span class="pill2">${L('solo lectura', 'read-only')}</span></h3>
    <div class="note" style="margin-bottom:10px">${L('<b>Puede ver:</b> la puntuación, los tickets, los casos de brecha y el tiempo que queda de las 72 h, y los nombres de tus agentes y servicios.<br><b>No puede ver:</b> emails, nombres de personas, direcciones IP, contraseñas, el registro de accesos ni el texto que escribes en los casos.<br><b>No puede cambiar nada.</b> Las decisiones son tuyas.<br><b>No es un trabajo automático:</b> solo mira cuando tú le preguntas. Ontagio nunca te pide la cuenta de tu IA.',
      '<b>It can see:</b> the score, the tickets, the breach cases and the time left of the 72 h, and the names of your agents and services.<br><b>It cannot see:</b> e-mails, names of people, IP addresses, passwords, the sign-in log or the text you write in cases.<br><b>It cannot change anything.</b> The decisions are yours.<br><b>It is not automatic work:</b> it only looks when you ask it. Ontagio never asks for the account of your AI.')}</div>
    <div class="note amber" style="margin-bottom:12px">${L('Lo que lee tu IA llega a la empresa que la ofrece. Comprueba antes que tu empresa lo permite.', 'What your AI reads goes to the company that runs it. Check first that your company allows it.')}</div>
    <ol class="cap" style="padding-left:18px;line-height:1.8"><li>${L('Crea una clave y guárdala: solo se muestra una vez.', 'Make a key and keep it: it is shown only once.')}</li>
      <li>${L('En tu programa de IA, añade un servidor MCP de tipo HTTP con esta dirección:', 'In your AI program, add an MCP server of type HTTP with this address:')} <span class="mono" id="mcpUrl">${esc(address())}</span></li>
      <li>${L('Pon la clave en la cabecera', 'Put the key in the header')} <span class="mono">Authorization: Bearer …</span> ${L('Nunca en la dirección.', 'Never in the address.')}</li>
      <li>${L('Pregunta, por ejemplo: «¿Qué tickets están abiertos?»', 'Ask, for example: “Which tickets are open?”')}</li></ol>
    <details><summary class="muted">${L('Ejemplo para Claude Code (archivo .mcp.json)', 'Example for Claude Code (file .mcp.json)')}</summary><pre class="code" id="mcpConfig" style="margin:8px 0">${esc(config())}</pre>
      <p class="cap">${L('Guarda la clave en la variable de entorno ONTAGIO_AI_KEY, no en el archivo.', 'Keep the key in the environment variable ONTAGIO_AI_KEY, not in the file.')}</p>${copy('mcpConfig')}</details>
    <div class="row" style="margin:14px 0">${viewer() ? '' : `<button class="btn sm" data-mcp="new">${L('Crear clave', 'Make a key')}</button>`}</div>
    ${data ? `<h3>${L('Claves', 'Keys')}</h3>${tokens()}<h3 style="margin-top:16px">${L('Últimas consultas', 'Latest calls')}</h3>${calls()}` : empty('…')}</div>`;

  const form = () => dialog(L('Crear clave para tu IA', 'Make a key for your AI'), `<form id="mcpForm">${F('mcpName', L('Nombre (el programa, no una persona)', 'Name (the program, not a person)'), 'text', 'maxlength="60"')}
    ${F('mcpDays', L('Días que vale (máximo 365)', 'Days it works (365 at most)'), 'number', 'min="1" max="365" value="90"')}
    <label class="cap" style="display:flex;gap:8px;margin-bottom:10px"><input type="checkbox" id="mcpInvestigate"> <span>${L('<b>También investigar.</b> Tu IA podrá leer los eventos de una alerta, <b>con direcciones IP</b>, que pueden ser datos personales. Sigue sin poder cambiar nada.', '<b>Investigate too.</b> Your AI may read the events of an alert, <b>with IP addresses</b>, which can be personal data. It still cannot change anything.')}</span></label>${PW()}${state().user.totp ? CODE() : ''}<button class="btn sm">${L('Crear', 'Make')}</button></form>`);

  return {
    cards: {guia: card},
    onOpen: key => { if (key === 'guia') { data = null; load(); } },
    onClick: (e, q) => {
      const b = q('[data-mcp]'); if (!b) return false;
      if (b.dataset.mcp === 'new') form();
      if (b.dataset.mcp === 'copy') navigator.clipboard.writeText($('#' + b.dataset.from).textContent).then(() => toast(L('Copiado', 'Copied')), () => toast(L('No se ha podido copiar. Selecciónalo y cópialo a mano.', 'It could not be copied. Select it and copy it by hand.')));
      if (b.dataset.mcp === 'revoke') dialog(L('Anular clave', 'Revoke key'), `<p><b>${esc(data.tokens.find(t => t.id === +b.dataset.n).name)}</b> ${L('dejará de valer ahora.', 'stops working now.')}</p><button class="btn sm" data-mcp="yes" data-n="${b.dataset.n}">${L('Anular', 'Revoke')}</button>`);
      if (b.dataset.mcp === 'yes') api(`mcp/tokens/${b.dataset.n}/revoke`, {}).then(() => { closeDialog(); toast(L('Clave anulada', 'Key revoked')); return load(); }).catch(failed);
      return true;
    },
    onSubmit: f => {
      if (f.id !== 'mcpForm') return false;
      const button = $('button', f); button.disabled = true;
      api('mcp/tokens', {name: $('#mcpName').value, days: +$('#mcpDays').value, investigate: $('#mcpInvestigate').checked, password: $('#acPw').value, code: $('#acCode')?.value}).then(r => {
        dialog(L('Clave creada', 'Key made'), `<div class="note amber">${L('Copia la clave ahora: no se vuelve a mostrar. Quien la tenga puede leer lo mismo que tu IA.', 'Copy the key now: it is not shown again. Whoever has it can read the same as your AI.')}</div><pre class="code" id="mcpToken" style="margin:12px 0">${esc(r.token)}</pre>${copy('mcpToken')}`);
        $('#dlg').addEventListener('close', () => $('#mcpToken')?.remove(), {once: true});        // a closed dialog keeps its content
        return load();
      }).catch(failed).finally(() => { button.disabled = false; });
      return true;
    },
  };
};
