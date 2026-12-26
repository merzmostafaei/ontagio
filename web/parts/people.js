// People of the company: who has access, inviting and deactivating. Erasing personal data is done by Ontagio, not here.
export default kit => {
  const {L, $, esc, api, fail, toast, dialog, closeDialog, pill, who, date, empty, F, PW, CODE, state} = kit;
  const ROLE = {customer: ['decide', 'decides'], analyst: ['analista', 'analyst'], viewer: ['solo mira', 'only looks']};
  const STATE = {active: ['activa', 'active', 'badge-ok'], invited: ['invitada', 'invited', 'badge-warn'], gone: ['desactivada', 'deactivated', '']};
  const ERR = {
    email_taken: ['Con ese email no se puede crear una cuenta nueva', 'A new account cannot be made with that e-mail'], too_many_invitations: ['Demasiadas invitaciones por hoy', 'Too many invitations for today'],
    last_customer: ['Es la última persona que puede decidir. Añade a otra antes.', 'This is the last person who can decide. Add another one first.'], already_deactivated: ['Ya estaba desactivada', 'It was already deactivated'],
  };
  const failed = e => ERR[e.message] ? toast(L(...ERR[e.message])) : fail(e);
  const mine = () => state().people, find = n => mine().list.find(p => p.id === n);
  const status = p => p.deactivated_at ? 'gone' : p.joined_at ? 'active' : 'invited';
  const last = p => p.role === 'customer' && !mine().list.some(x => x.id !== p.id && x.role === 'customer' && status(x) === 'active');
  const page = () => !mine().mine ? empty(L('Solo quien decide en tu empresa ve esta página.', 'Only those who decide in your company see this page.')) :
    `<div class="card" style="margin-bottom:14px"><div class="row"><div style="flex:1;min-width:220px"><h3>${L('Quién entra en Ontagio', 'Who gets into Ontagio')}</h3><p class="cap" style="margin:0">${L('Una cuenta para cada persona. Quien se va, se desactiva: deja de entrar al momento, y sus tickets, casos y aprobaciones se conservan.', 'One account for each person. When somebody leaves, deactivate the account: it stops working at once, and the tickets, cases and approvals are kept.')}</p></div>
      <button class="btn" data-people="new">＋ ${L('Añadir persona', 'Add person')}</button></div></div>
    <div class="card scroll"><h3>${L('Personas', 'People')}</h3><table id="people"><thead><tr><th>${L('Nombre', 'Name')}</th><th>Email</th><th>${L('Permiso', 'Permission')}</th><th>${L('Estado', 'State')}</th><th>${L('Desde', 'Since')}</th><th></th></tr></thead><tbody>${mine().list.map(p => {
      const gone = /^deleted-\d+$/.test(p.email);
      return `<tr><td>${gone ? '—' : esc(p.name)}${p.id === state().user.id ? ` <span class="pill2 badge-ok">${L('tú', 'you')}</span>` : ''}</td><td>${who(p.email)}</td><td>${kit.w(ROLE, p.role)}</td><td>${pill(STATE, status(p))}</td><td>${date(p.deactivated_at || p.created)}</td>
        <td>${p.deactivated_at ? '' : `<button class="btn ghost sm" data-people="end" data-n="${p.id}">${L('Desactivar', 'Deactivate')}</button>`}</td></tr>`; }).join('')}</tbody></table>
      <p class="cap" style="margin:12px 0 0">${L('Una persona desactivada puede pedir que borremos su nombre y su email. Escribe a Ontagio.', 'A deactivated person can ask us to erase the name and the e-mail. Write to Ontagio.')}</p></div>`;
  const codes = () => PW() + (state().user.totp ? CODE() : '');
  const form = () => dialog(L('Añadir persona', 'Add person'), `<form id="personForm">${F('peName', L('Nombre', 'Name'), 'text', 'maxlength="60" autocomplete="off"')}${F('peMail', 'Email', 'email', 'autocomplete="off"')}
    <div class="field"><label for="peRole">${L('Permiso', 'Permission')}</label><select id="peRole"><option value="viewer">${L('Solo mira', 'Only looks')}</option><option value="analyst">${L('Analista: trabaja en las alertas, sin ajustes, claves ni pagos', 'Analyst: works on alerts, no settings, keys or payments')}</option><option value="customer">${L('Decide: tickets, casos, ajustes y personas', 'Decides: tickets, cases, settings and people')}</option></select></div>
    <p class="cap">${L('Recibirá un enlace que vale 24 horas para elegir su contraseña. Revisa bien la dirección. Si no la acepta en 7 días, la invitación termina sola.', 'They get a link that works for 24 hours to choose a password. Check the address carefully. If nobody accepts within 7 days, the invitation ends by itself.')}</p>${codes()}<button class="btn sm">${L('Invitar', 'Invite')}</button></form>`);
  const end = p => dialog(L('Desactivar cuenta', 'Deactivate account'), `<p><b>${esc(p.name)}</b> · ${esc(p.email)}</p>${last(p) ? `<div class="note amber">${L(...ERR.last_customer)} ${L('Para cerrar la empresa entera, escribe a Ontagio.', 'To close the whole company, write to Ontagio.')}</div>` :
    `<ul class="cap" style="padding-left:18px;line-height:1.8"><li>${L('Se cierra su sesión ahora y no podrá volver a entrar.', 'The session ends now and the person cannot sign in again.')}</li>
      <li>${L('Dejan de valer sus claves para la IA, sus dispositivos y sus códigos.', 'The keys for the AI, the devices and the codes stop working.')}</li><li>${L('Se retiran sus solicitudes de respuesta que esperan. Si vinculó Telegram, se desvincula.', 'Response requests that still wait are withdrawn. If this person linked Telegram, it is unlinked.')}</li>
      <li>${L('Se conservan sus tickets, casos y aprobaciones.', 'The tickets, cases and approvals are kept.')}</li></ul><div class="note amber" style="margin-bottom:12px">${L('No se puede deshacer. Si vuelve, tendrá una cuenta nueva.', 'It cannot be undone. Somebody who comes back gets a new account.')}</div>
      <form id="personEnd" data-n="${p.id}">${codes()}<button class="btn sm">${L('Desactivar', 'Deactivate')}</button></form>`}`);
  async function send(f) {
    const proof = {password: $('#acPw').value, code: $('#acCode')?.value};
    if (f.id === 'personForm') await api('people', {name: $('#peName').value, email: $('#peMail').value, role: $('#peRole').value, lang: kit.lang(), ...proof});
    else await api(`people/${f.dataset.n}/deactivate`, proof);
    closeDialog(); toast(f.id === 'personForm' ? L('Invitación en camino', 'Invitation on its way') : L('Cuenta desactivada', 'Account deactivated')); await kit.refresh();
  }
  return {
    sections: {personas: ['☺', 'Personas', 'People', 'Quién tiene acceso', 'Who has access']},
    pages: {personas: page},
    onClick: (e, q) => { const b = q('[data-people]'); if (!b) return false; b.dataset.people === 'new' ? form() : end(find(+b.dataset.n)); return true; },
    onSubmit: f => {
      if (!['personForm', 'personEnd'].includes(f.id)) return false;
      const button = $('button', f); button.disabled = true;
      send(f).catch(failed).finally(() => { button.disabled = false; });
      return true;
    },
  };
};
