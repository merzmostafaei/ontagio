// The pretend payment page of the mock provider. A real provider has its own page on its own site. There is no field for a card here.
const box = document.getElementById('box'), ref = location.hash.slice(1);
const lang = localStorage.getItem('ontagio-lang') === 'en' ? 'en' : 'es', L = (es, en) => lang === 'en' ? en : es;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const NAME = {basico: 'Básico', aepd: 'AEPD', dora: 'DORA'};
document.documentElement.lang = lang;
const money = (cents, currency) => new Intl.NumberFormat(lang === 'en' ? 'en-GB' : 'es-ES', {style: 'currency', currency}).format(cents / 100);
const home = `<p style="margin:14px 0 0"><a class="btn ghost sm" style="text-decoration:none" href="/">${L('Volver a Ontagio', 'Back to Ontagio')}</a></p>`;
const ERR = {signed_out: ['Primero inicia sesión en Ontagio.', 'Sign in to Ontagio first.'], checkout_closed: ['Este pago ya no está abierto.', 'This payment is no longer open.'], not_available: ['Aquí no hay pagos de prueba.', 'There are no test payments here.'], not_allowed: ['Tu cuenta no puede pagar.', 'Your account cannot pay.']};
const show = (title, more = '') => { box.innerHTML = `<h3 id="done">${title}</h3>${more}${home}`; };
const oops = e => show(ERR[e.message] ? L(...ERR[e.message]) : L('Este pago no existe.', 'This payment does not exist.'));
async function api(body) {
  const r = await fetch('/api/billing/test/' + encodeURIComponent(ref), body ? {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Ontagio': '1'}, body: JSON.stringify(body)} : {});
  const d = await r.json().catch(() => ({})); if (!r.ok) throw Error(d.error); return d;
}
const button = 'style="width:100%;justify-content:center;margin-top:8px"';
try {
  const c = await api();
  if (c.page === 'closed') throw Error('checkout_closed');
  box.innerHTML = `<h3>${c.page === 'running' ? L('Próximo pago', 'Next payment') : L('Pago', 'Payment')} · ${esc(NAME[c.plan])}</h3><p style="font-size:26px;margin:6px 0" id="amount">${money(c.amount, c.currency)}</p>
    <p class="note amber">${L('Página de pago de mentira. No escribas ninguna tarjeta: no se cobra nada. Elige qué respondería el proveedor de pagos.', 'A pretend payment page. Do not type any card: nothing is charged. Choose what the payment provider would answer.')}</p>
    <button class="btn" data-r="paid" ${button}>${L('Pagado', 'Paid')}</button><button class="btn ghost" data-r="failed" ${button}>${L('Fallido', 'Failed')}</button>${home}`;
  box.addEventListener('click', async e => {
    const b = e.target.closest('[data-r]'); if (!b) return;
    box.querySelectorAll('button').forEach(x => { x.disabled = true; });
    try { await api({result: b.dataset.r, n: c.n}); show(b.dataset.r === 'paid' ? L('Pago de prueba recibido', 'Test payment received') : L('Pago de prueba fallido', 'Test payment failed')); } catch (err) { oops(err); }
  });
} catch (e) { oops(e); }
