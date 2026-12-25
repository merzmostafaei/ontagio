// Plans and payment.
export default ({L}) => ({
  sections: {planes: ['◆', 'Planes', 'Plans', 'Planes previstos', 'Planned plans']},
  pages: {
    planes: () => { const p = (n, e, l, hot) => `<div class="price ${hot ? 'hot' : ''}"><div class="pn">${n}</div><div class="pp">€${e}<small>${L('/mes', '/month')}</small></div><ul>${l.map(x => `<li>${x}</li>`).join('')}</ul></div>`;
      return `<div class="note amber" style="margin-bottom:14px">${L('Precios y contenido previstos. Aún no se puede contratar.', 'Planned prices and content. Sign-up is not open yet.')}</div><div class="grid g3">
        ${p('Básico', 5, [L('Monitorización y alertas', 'Monitoring and alerts'), L('Panel y mapa', 'Board and map'), L('Sin responsabilidad legal', 'No legal responsibility')])}
        ${p('AEPD', 149, [L('Todo lo del Básico', 'Everything in Básico'), L('Casos con reloj de 72 h', 'Cases with the 72 h clock'), L('Borrador para la AEPD', 'Draft for the AEPD')], true)}
        ${p('DORA', 390, [L('Todo lo del AEPD', 'Everything in AEPD'), L('Plazos DORA', 'DORA deadlines'), L('Para entidades financieras', 'For financial entities')])}</div>`; },
  },
});
