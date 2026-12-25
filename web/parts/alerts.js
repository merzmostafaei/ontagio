// Alerts by Telegram and e-mail: a card in the settings.
export default ({L, $, esc, api, toast, fail, state, refresh, render, date, SEV, pill, empty}) => {
  let draft = null, code = null;          // choices not saved yet; the code to link a chat, shown only here
  const ERR = {
    no_mail_account: ['Esta instalación aún no tiene cuenta de correo', 'This installation has no mail account yet'], no_bot: ['Esta instalación aún no tiene bot de Telegram', 'This installation has no Telegram bot yet'],
    nothing_on: ['Activa primero el email o vincula Telegram', 'Switch on e-mail or link Telegram first'], too_many_tests: ['Máximo 3 pruebas por hora', 'At most 3 tests per hour'],
    too_many_codes: ['Demasiados códigos. Prueba dentro de una hora.', 'Too many codes. Try in an hour.'], already_linked: ['Ya hay un chat vinculado', 'A chat is already linked'], not_allowed: ['Tu cuenta no puede cambiar esto', 'Your account cannot change this'],
  };
  const KIND = {ticket: ['Ticket', 'Ticket'], l3: ['Pasa a L3', 'Raised to L3'], case: ['Plazo de 72 h', '72 h deadline'], more: ['Resumen', 'Summary'], test: ['Prueba', 'Test']};
  const STATE = {waiting: ['pendiente', 'waiting', ''], sent: ['enviado', 'sent', 'badge-ok'], failed: ['no enviado', 'not sent', 'badge-warn'], skipped: ['cancelado', 'cancelled', '']};
  const WHY = {
    connection: ['sin conexión', 'no connection'], certificate: ['certificado no válido', 'certificate not valid'], no_tls: ['el servidor no ofrece TLS', 'the server offers no TLS'],
    login: ['la cuenta de envío no es aceptada', 'the sending account is not accepted'], address: ['el destino no lo acepta', 'the receiver does not accept it'], busy: ['servidor ocupado', 'server busy'],
    refused: ['rechazado', 'refused'], no_account: ['no hay cuenta de envío', 'there is no sending account'], gave_up: ['demasiados intentos', 'too many tries'],
  };
  const word = (t, k) => t[k] ? L(t[k][0], t[k][1]) : esc(k);
  const send = (job, body, done) => api('alerts/' + job, body).then(async r => { await done?.(r); await refresh(); }).catch(e => ERR[e.message] ? toast(L(...ERR[e.message])) : fail(e));
  const off = t => `<span class="pill2">${t}</span>`;

  function form(a) {
    const v = draft || a, dis = a.mine ? '' : 'disabled';
    const option = (k, t, now) => `<option value="${k}" ${k === now ? 'selected' : ''}>${t}</option>`;
    return `<form id="alertForm"><div class="field"><label for="alMail">Email</label><select id="alMail" ${dis} ${a.email_ready || v.email_on ? '' : 'disabled'}>${option('', L('Apagado', 'Off'), v.email_on ? '1' : '')}${option('1', L('Encendido', 'On') + ` · ${a.people} ${a.people === 1 ? L('persona', 'person') : L('personas', 'people')}`, v.email_on ? '1' : '')}</select></div>
      <p class="cap">${a.email_ready ? L('Va a todas las cuentas activas de tu empresa, y a ninguna otra dirección.', 'Goes to every active account of your company, and to no other address.') : L('Esta instalación aún no tiene cuenta de correo.', 'This installation has no mail account yet.')}</p>
      <div class="field"><label for="alMin">${L('Avisar desde la gravedad', 'Alert from this severity')}</label><select id="alMin" ${dis}>${Object.entries(SEV).map(([k, s]) => option(k, L(s[0], s[1]), v.min_severity)).join('')}</select></div>
      <div class="field"><label for="alLang">${L('Idioma de los avisos', 'Language of the alerts')}</label><select id="alLang" ${dis}>${option('es', 'Español', v.lang)}${option('en', 'English', v.lang)}</select></div>
      ${a.mine ? `<div class="row"><button class="btn sm">${L('Guardar avisos', 'Save alerts')}</button><button type="button" class="btn ghost sm" data-alert="test">${L('Enviar una prueba', 'Send a test')}</button></div>` : ''}</form>`;
  }
  function telegram(a) {
    if (a.linked_at) { code = null; return `<p>${pill({on: ['vinculado', 'linked', 'badge-ok']}, 'on')} <span class="faint">${date(a.linked_at)}</span></p>${a.mine ? `<button class="btn ghost sm" data-alert="telegram-unlink">${L('Desvincular', 'Unlink')}</button>` : ''}`; }
    if (!a.telegram_ready) return `<p>${off(L('aún no disponible', 'not available yet'))}</p><p class="cap">${L('Esta instalación aún no tiene bot de Telegram.', 'This installation has no Telegram bot yet.')}</p>`;
    if (code && code.until < Date.now() / 1000) code = null;
    const bot = a.bot ? `<a href="https://t.me/${esc(a.bot)}" target="_blank" rel="noopener noreferrer">@${esc(a.bot)}</a>` : L('el bot de Ontagio', 'the Ontagio bot');
    if (code) return `<p>${L('En Telegram, abre', 'In Telegram, open')} ${bot} ${L('y envía este mensaje:', 'and send this message:')}</p><pre class="code" id="alCode">/start ${esc(code.code)}</pre><p class="cap">${L('Vale hasta', 'Good until')} ${date(code.until)} ${L('y una sola vez. Tarda hasta medio minuto. No se lo des a nadie.', 'and only once. It takes up to half a minute. Do not give it to anybody.')}</p>`;
    return `<p>${off(L('sin vincular', 'not linked'))}</p>${a.mine ? `<button class="btn sm" data-alert="telegram-link">${L('Vincular un chat', 'Link a chat')}</button>` : ''}`;
  }
  function last(a) {
    return `<h3 style="margin-top:16px">${L('Últimos envíos', 'Last messages')}</h3>${a.held ? `<p class="cap">${a.held} ${L('avisos esperan para salir juntos en un solo mensaje (máximo 20 por hora).', 'alerts wait to go out together in one message (at most 20 per hour).')}</p>` : ''}${a.last.length ? `<table><tbody>${a.last.map(x =>
      `<tr><td class="faint">${date(x.created)}</td><td>${word(KIND, x.kind)}${['ticket', 'l3', 'case'].includes(x.kind) ? ` <span class="mono">#${x.number}</span>` : ''}</td><td>${x.channel === 'email' ? 'Email' : 'Telegram'}</td><td>${pill(STATE, x.state)}${x.error ? ` <span class="faint">${word(WHY, x.error)}${x.state === 'waiting' ? `, ${L('intento', 'try')} ${x.tries}` : ''}</span>` : ''}</td></tr>`).join('')}</tbody></table>` : empty(L('Todavía ninguno.', 'None yet.'))}`;
  }
  const card = () => {
    const a = state().alerts; if (!a) return '';
    return `<div class="card scroll" style="margin-top:14px" id="alerts"><h3>${L('Avisos', 'Alerts')}</h3>
      <div class="note" style="margin-bottom:12px">${L('Un aviso dice solo: número de ticket, gravedad, un título general y el tiempo que queda de las 72 h. Nunca direcciones, servidores, nombres ni texto de los registros.', 'An alert says only: ticket number, severity, a general title and the time left of the 72 h. Never addresses, servers, names or log text.')}</div>
      <div class="grid g2"><div>${form(a)}</div><div><b>Telegram</b><p class="cap">${L('Telegram es una empresa externa, fuera de la UE. Solo ve esos pocos datos.', 'Telegram is an outside company, outside the EU. It sees only those few facts.')}</p>${telegram(a)}</div></div>${last(a)}</div>`;
  };
  const chosen = () => ({email_on: $('#alMail').value === '1', min_severity: $('#alMin').value, lang: $('#alLang').value});
  // The page is drawn again every few seconds; a choice that is not saved yet must survive that.
  document.addEventListener('change', e => { if (e.target.closest('#alertForm')) draft = chosen(); });
  return {
    cards: {ajustes: card},
    onOpen: () => { draft = null; },
    onClick: (e, q) => {
      const b = q('[data-alert]'); if (!b) return false;
      const job = b.dataset.alert;
      send(job, {}, r => { if (job === 'telegram-link') code = r; toast(job === 'test' ? L('Prueba en camino', 'Test on its way') : L('Hecho', 'Done')); render(); });
      return true;
    },
    onSubmit: f => {
      if (f.id !== 'alertForm') return false;
      send('settings', chosen(), () => { draft = null; toast(L('Guardado', 'Saved')); });
      return true;
    },
  };
};
