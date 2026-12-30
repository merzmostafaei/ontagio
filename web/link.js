// The page behind the links in e-mails. Opening it only shows what the link is for; nothing happens until a form is sent.
const box = document.getElementById('box'), token = location.hash.slice(1);
const lang = localStorage.getItem('ontagio-lang') || (navigator.language.startsWith('es') ? 'es' : 'en'), L = (es, en) => lang === 'en' ? en : es;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
document.documentElement.lang = lang;
history.replaceState(null, '', '/link');            // the link does not stay in the history
const ERR = {
  link_dead: ['Este enlace ya no vale: ha caducado o ya se ha usado.', 'This link no longer works: it has expired or was already used.'],
  signin_expired: ['Demasiados números equivocados. Este inicio de sesión se ha cancelado. Empieza otra vez.', 'Too many wrong numbers. This sign-in was cancelled. Start again.'],
  wrong_code: ['Ese no es el número. Te queda un intento.', 'That is not the number. You have one try left.'],
  password_short: ['La contraseña necesita 12 caracteres o más.', 'The password needs 12 characters or more.'],
  too_many: ['Demasiados intentos. Espera 10 minutos.', 'Too many attempts. Wait 10 minutes.'], email_taken: ['Ese email ya se usa.', 'That e-mail is already in use.'],
  different: ['Las contraseñas no son iguales.', 'The passwords are different.'],
};
const say = e => ERR[e] ? L(...ERR[e]) : L('No se ha podido hacer.', 'It could not be done.');
async function api(path, body) {
  const r = await fetch('/api/link/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Ontagio': '1'}, body: JSON.stringify({token, ...body})});
  const d = await r.json(); if (!r.ok) throw Error(d.error); return d;
}
const done = (t, more = '') => { box.innerHTML = `<h3 id="done">${t}</h3>${more}`; };
const home = `<a class="btn ghost sm" style="text-decoration:none" href="/">${L('Ir a Ontagio', 'Go to Ontagio')}</a>`;
const button = 'style="width:100%;justify-content:center;margin-top:8px"';
async function send(body) {
  const err = document.getElementById('err'); if (err) err.textContent = '';
  try {
    const r = await api('answer', body);
    if (r.done === 'yes') done(L('Hecho. Vuelve a la página donde estabas entrando.', 'Done. Go back to the page where you were signing in.'));
    if (r.done === 'no') done(L('Bloqueado. Nadie ha entrado.', 'Blocked. Nobody got in.'), `<p class="note amber">${L('<b>Cambia tu contraseña ahora</b>: quien lo ha intentado la conoce. En la página de inicio, pulsa «He olvidado mi contraseña». Hemos abierto un ticket.', '<b>Change your password now</b>: whoever tried knows it. On the sign-in page, press “I forgot my password”. We opened a ticket.')}</p>${home}`);
    if (r.done === 'password') done(L('Contraseña cambiada.', 'Password changed.'), `<p class="cap">${L('Hemos olvidado todos tus dispositivos. Entra con la contraseña nueva y el segundo paso.', 'We forgot all your devices. Sign in with the new password and the second step.')}</p>${home}`);
    if (r.done === 'joined') done(L('Tu cuenta está lista.', 'Your account is ready.'), `<p class="cap">${L('Entra con tu email y tu contraseña. Después te pediremos un segundo paso por email.', 'Sign in with your e-mail and your password. Then we ask for a second step by e-mail.')}</p>${home}`);
    if (r.done === 'email') done(L('Email cambiado.', 'E-mail changed.'), `<p class="cap">${L('Entra otra vez con tu nueva dirección.', 'Sign in again with your new address.')}</p>${home}`);
  } catch (e) {
    if (['link_dead', 'signin_expired'].includes(e.message)) done(say(e.message), home); else if (err) err.textContent = say(e.message);
  }
}
const err = '<p id="err" class="warn" role="alert" style="min-height:1.2em"></p>';
try {
  const v = await api('view');
  if (v.kind === 'a') box.innerHTML = `<h3>${L('¿Eres tú?', 'Is this you?')}</h3><p class="cap">${L('Alguien quiere entrar en tu cuenta con tu contraseña.', 'Somebody wants to sign in to your account with your password.')}</p>
    <div class="frow"><span>${L('Navegador', 'Browser')}</span><b>${esc(v.browser)}</b></div><div class="frow"><span>${L('Dispositivo', 'Device')}</span><b>${esc(v.device)}</b></div><div class="frow"><span>${L('Hora', 'Time')}</span><b>${new Date(v.created * 1000).toLocaleString(lang)}</b></div>
    <form id="yes" style="margin-top:14px"><div class="field"><label for="number">${L('Escribe el número que ves en la página de inicio de sesión', 'Type the number shown on the sign-in page')}</label><input id="number" inputmode="numeric" pattern="[0-9]{2}" maxlength="2" autocomplete="off" required></div>${err}<button class="btn" ${button}>${L('Sí, soy yo', 'Yes, it is me')}</button></form>
    <form id="no"><button class="btn ghost" ${button}>${L('No, no soy yo', 'No, it\'s not me')}</button></form>`;
  if (v.kind === 'r' || v.kind === 'i') box.innerHTML = `<h3>${v.kind === 'i' ? L('Elige tu contraseña', 'Choose your password') : L('Contraseña nueva', 'New password')}</h3>${v.kind === 'i' ? `<p class="cap">${L('Acceso a Ontagio para', 'Access to Ontagio for')} <b>${esc(v.org)}</b> · <span class="mono">${esc(v.email)}</span></p>` : ''}<form id="pw"><div class="field"><label for="p1">${L('Contraseña nueva (12 caracteres o más)', 'New password (12 characters or more)')}</label><input id="p1" type="password" autocomplete="new-password" minlength="12" required></div>
    <div class="field"><label for="p2">${L('Otra vez', 'Again')}</label><input id="p2" type="password" autocomplete="new-password" required></div>${err}<button class="btn" ${button}>${v.kind === 'i' ? L('Guardar', 'Save') : L('Cambiar', 'Change')}</button></form>`;
  if (v.kind === 'e') box.innerHTML = `<h3>${L('Confirma tu nuevo email', 'Confirm your new e-mail')}</h3><p class="mono">${esc(v.email)}</p><form id="mailok">${err}<button class="btn" ${button}>${L('Usar esta dirección', 'Use this address')}</button></form>`;
} catch (e) { done(say(e.message), home); }
document.addEventListener('submit', e => {
  e.preventDefault();
  if (e.target.id === 'yes') send({answer: 'yes', number: document.getElementById('number').value});
  if (e.target.id === 'no') send({answer: 'no'});
  if (e.target.id === 'mailok') send({});
  if (e.target.id === 'pw') { const p = document.getElementById('p1').value; if (p !== document.getElementById('p2').value) document.getElementById('err').textContent = say('different'); else send({password: p}); }
});
