// Plans and payment. With the mode "off" it only shows the planned prices; "test" is a pretend payment. Real payments do not exist.
import {L} from '../lang.js';
const NAME = {basico: L('Básico', 'Basic'), aepd: 'AEPD', dora: 'DORA'};
const FEATURE = {monitoring: ['Monitorización y alertas', 'Monitoring and alerts'], board: ['Panel y mapa', 'Board and map'], cases: ['Casos con reloj de 72 h', 'Cases with the 72 h clock'],
  draft: ['Borrador para la AEPD', 'Draft for the AEPD'], dora_deadlines: ['Plazos DORA (no revisados por un abogado)', 'DORA deadlines (not legally checked)']};
const MORE = {basico: ['Sin responsabilidad legal', 'No legal responsibility'], dora: ['Para entidades financieras', 'For financial entities']};
const STATE = {none: ['sin suscripción', 'no subscription', ''], waiting: ['pago pendiente', 'payment waiting', 'badge-warn'], active: ['activa', 'active', 'badge-ok'], past_due: ['pago fallido', 'payment failed', 'badge-warn'], cancelled: ['terminada', 'ended', '']};
const TYPE = {checkout: ['Pago iniciado', 'Payment started'], 'payment.succeeded': ['Pago recibido', 'Payment received'], 'payment.failed': ['Pago fallido', 'Payment failed'], 'subscription.ended': ['Suscripción terminada', 'Subscription ended']};
const RESULT = {applied: ['', ''], old: ['llegó tarde, sin efecto', 'came late, no effect'], ended: ['ya había terminado, sin efecto', 'had already ended, no effect'], mismatch: ['no coincide con lo pedido, sin efecto', 'does not match what was asked, no effect'],
  second_payment: ['segundo pago, sin efecto: hay que devolverlo', 'second payment, no effect: it has to be returned'], not_current: ['de otro pago, sin efecto', 'of another payment, no effect']};
const MSG = {not_allowed: ['Tu cuenta no puede cambiar el plan', 'Your account cannot change the plan'], already_paying: ['Ya hay una suscripción. Cancélala primero.', 'There is a subscription already. Cancel it first.'],
  nothing_to_cancel: ['No hay nada que cancelar', 'There is nothing to cancel'], already_cancelled: ['Ya está cancelada', 'It is already cancelled'], too_many_checkouts: ['Demasiados pagos iniciados. Prueba dentro de una hora.', 'Too many payments started. Try in an hour.'],
  not_available: ['Aún no se puede contratar', 'Sign-up is not open yet']};

export default ({$, esc, api, state, toast, fail, dialog, closeDialog, refresh, date, pill, w, frow, empty, lang, PW, CODE}) => {
  const money = (cents, currency) => new Intl.NumberFormat(lang() === 'en' ? 'en-GB' : 'es-ES', {style: 'currency', currency, minimumFractionDigits: cents % 100 ? 2 : 0}).format(cents / 100);
  const oops = e => MSG[e.message] ? toast(L(...MSG[e.message])) : fail(e);
  const planned = () => `<span class="pill2" style="padding:0 7px">${L('previsto', 'planned')}</span>`, test = () => `<div class="note amber" style="margin-bottom:14px" id="billingTest"><b>${L('PRUEBA', 'TEST')}</b> · ${L('Pago de mentira: no se cobra nada, no hay tarjeta ni factura. Contratar de verdad aún no es posible.', 'Pretend payment: nothing is charged, there is no card and no invoice. A real subscription is not possible yet.')}</div>`;
  const busy = b => b.may && ['active', 'past_due'].includes(b.account.state);

  function card(b, p) {
    const before = Object.keys(NAME)[Object.keys(NAME).indexOf(p.id) - 1];          // whatever the order on the page
    const items = [before ? L(`Todo lo del ${NAME[before]}`, `Everything in ${NAME[before]}`) : '', ...p.features.map(f => L(...FEATURE[f.id]) + (f.ready ? '' : ' ' + planned())), MORE[p.id] ? L(...MORE[p.id]) : ''].filter(Boolean);
    return `<div class="price ${p.id === 'aepd' ? 'hot' : ''}"><div class="pn">${NAME[p.id]}${b.mode === 'test' && b.plan === p.id ? ` · <b class="ok">${L('plan actual', 'current plan')}</b>` : ''}</div><div class="pp">${money(p.cents, b.currency)}<small>${L('/mes', '/month')}</small></div><ul>${items.map(x => `<li>${x}</li>`).join('')}</ul>
      ${b.mode === 'test' && b.may && !busy(b) ? `<button class="btn ghost sm" data-plan="${p.id}" style="margin-top:auto">${L('Contratar (prueba)', 'Subscribe (test)')}</button>` : ''}</div>`;
  }
  function account(b) {
    const a = b.account, live = ['active', 'past_due'].includes(a.state);
    return `<div class="card" style="margin-bottom:14px" id="billing"><h3>${L('Tu suscripción', 'Your subscription')}</h3>${frow(L('Plan actual', 'Current plan'), NAME[b.plan] || esc(b.plan))}${frow(L('Estado', 'State'), pill(STATE, a.state))}
      ${a.state === 'waiting' ? frow(L('Plan pedido', 'Plan asked for'), `${NAME[a.plan]} · ${money(a.amount, a.currency)}`) : ''}
      ${live ? frow(a.cancel_at ? L('Termina', 'Ends') : L('Próximo pago', 'Next payment'), `${date(a.period_end)}${a.cancel_at ? '' : ` · ${money(a.amount, a.currency)}`}`) : ''}
      ${a.state === 'past_due' ? `<p class="cap">${L('El último pago ha fallado. No se ha desactivado nada: Ontagio sigue vigilando.', 'The last payment failed. Nothing was switched off: Ontagio keeps watching.')}</p>` : ''}
      ${a.cancel_at && live ? `<p class="cap">${L('Cancelada. Sigue activa hasta el final del periodo pagado.', 'Cancelled. It stays active until the end of the paid period.')}</p>` : ''}
      <div class="row" style="margin-top:10px">${live && b.may && !a.cancel_at ? `<button class="btn ghost sm" data-bill="cancel">${L('Cancelar suscripción', 'Cancel subscription')}</button>` : ''}
      ${b.test_ref ? `<a class="btn ghost sm" style="text-decoration:none" href="/billing/test#${esc(b.test_ref)}">${a.state === 'waiting' ? L('Seguir con el pago de prueba', 'Continue the test payment') : L('PRUEBA: simular el próximo pago', 'TEST: simulate the next payment')}</a>` : ''}</div>
      ${b.may ? '' : `<p class="cap">${L('Tu cuenta solo puede mirar.', 'Your account can only look.')}</p>`}</div>`;
  }
  const history = b => `<div class="card scroll" style="margin-top:14px" id="billingHistory"><h3>${L('Historial de pagos (prueba, no son facturas)', 'Payment history (test, these are not invoices)')}</h3>${b.history.length ? `<table><tbody>${b.history.map(h =>
    `<tr><td class="faint">${date(h.at)}</td><td>${w(TYPE, h.type)}${h.result === 'applied' ? '' : `<div class="warn">${w(RESULT, h.result)}</div>`}</td><td>${NAME[h.plan] || esc(h.plan)}</td><td class="mono">${money(h.amount, h.currency)}</td></tr>`).join('')}</tbody></table>` : empty(L('Ninguno todavía.', 'None yet.'))}</div>`;
  function ask(plan) {
    const b = state().billing, p = b.plans.find(x => x.id === plan), code = state().user.totp ? CODE() : '';
    dialog(plan ? `${L('Contratar', 'Subscribe')} · ${NAME[plan]}` : L('Cancelar suscripción', 'Cancel subscription'), `${test()}<p>${plan ? `<b>${money(p.cents, b.currency)}</b> ${L('al mes', 'a month')} · ${esc(b.tax[lang()])}` : `${L('Seguirá activa hasta', 'It stays active until')} <b>${date(b.account.period_end)}</b>.`}</p>
      <form id="billForm" data-plan="${plan || ''}">${PW()}${code}<button class="btn sm">${plan ? L('Ir al pago de prueba', 'Go to the test payment') : L('Cancelar al final del periodo', 'Cancel at the end of the period')}</button></form>`);
  }
  async function send(f) {
    const plan = f.dataset.plan, body = {password: $('#acPw').value, code: $('#acCode')?.value};
    if (plan) { location.href = (await api('billing/checkout', {...body, plan})).url; return; }
    await api('billing/cancel', body); closeDialog(); toast(L('Cancelada', 'Cancelled')); await refresh();
  }
  return {
    sections: {planes: ['◆', 'Planes', 'Plans', 'Planes previstos', 'Planned plans']},
    pages: {planes: () => { const b = state().billing, on = b.mode === 'test';
      if (b.mode === 'internal') return `<div class="card" id="internalAccount"><h3>${L('Cuenta interna de Ontagio', 'Internal account of Ontagio')}</h3><p class="cap">${L('Tiene todas las funciones que existen. No se paga nada.', 'It has every feature that exists. Nothing is paid.')}</p>${b.features.map(f => frow(L(...FEATURE[f.id]), f.ready ? L('incluido', 'included') : L('aún no existe', 'does not exist yet'))).join('')}</div>`;
      return `${on ? test() + account(b) : `<div class="note amber" style="margin-bottom:14px">${L('Precios y contenido previstos. Aún no se puede contratar.', 'Planned prices and content. Sign-up is not open yet.')}</div>`}<div class="grid g3">${b.plans.map(p => card(b, p)).join('')}</div>
        ${on ? `<p class="cap" style="margin-top:10px">${esc(b.tax[lang()])}</p>${history(b)}` : ''}`; }},
    onClick: (e, q) => { const p = q('[data-plan]:not(form)'), c = q('[data-bill]'); if (p) ask(p.dataset.plan); if (c) ask(); return !!(p || c); },
    onSubmit: f => { if (f.id !== 'billForm') return false; const b = $('button', f); b.disabled = true; send(f).catch(oops).finally(() => { b.disabled = false; }); return true; },
  };
};
