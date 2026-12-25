// Help from an AI with L1 tickets: the switch in the settings, and its suggestion in a ticket.
export default ({L, esc, api, state, after, fail, frow, w, $}) => {
  const RECOMMEND = {keep: ['Dejarlo en L1', 'Keep it at L1'], raise_l2: ['Subir a L2', 'Raise to L2'], raise_l3: ['Subir a L3, una persona', 'Raise to L3, a person'], looks_harmless: ['Parece inofensivo', 'Looks harmless']};
  const SURE = {low: ['baja', 'low'], medium: ['media', 'medium'], high: ['alta', 'high']};
  const REASON = {
    few_events: ['Pocos eventos', 'Few events'], many_events: ['Muchos eventos', 'Many events'], short_burst: ['Muchos en poco tiempo', 'Many in a short time'], long_lasting: ['Dura mucho', 'It has lasted long'],
    unusual_hour: ['A una hora poco habitual', 'At an unusual hour'], sensitive_service: ['El servicio es delicado', 'The service is sensitive'], common_fault: ['Es un fallo habitual', 'It is a common fault'],
    capacity_problem: ['Falta espacio o capacidad', 'Space or capacity is running out'], not_enough_facts: ['Faltan datos para decir más', 'Not enough facts to say more'],
  };
  const FACT = {rule: ['Regla', 'Rule'], severity: ['Gravedad', 'Severity'], count: ['Número de eventos', 'Number of events'], minutes: ['Minutos entre el primero y el último', 'Minutes from first to last'], service: ['Tipo de servicio', 'Kind of service'], hours: ['Parte del día', 'Part of the day']};
  const money = n => `${(n / 1e6).toFixed(4)} USD`;
  const mark = s => s.simulated ? ` <span class="pill2 badge-warn">${L('SIMULADO', 'SIMULATED')}</span>` : '';
  const noteText = s => s.full === 'org' ? L('Se ha alcanzado el tope de gasto de este mes. Trabajan solo las reglas.', 'This month\'s spending limit is reached. Only the rules are working.')
    : s.full ? L('Se ha alcanzado el tope de gasto de esta instalación. Trabajan solo las reglas.', 'The spending limit of this installation is reached. Only the rules are working.')
    : s.paused ? L('La IA no responde bien y está en pausa. Trabajan solo las reglas.', 'The AI is not answering well and is paused. Only the rules are working.') : '';
  const notice = s => s.enabled && noteText(s) ? `<div class="note amber" data-ai-note style="margin:10px 0">${noteText(s)}</div>` : '';

  function ticket(t) {
    const s = state().triage, c = s.calls[t.number];
    if (!c) return t.stage === 'L1' ? notice(s) : '';
    const body = c.status === 'answered' ? frow(L('Recomendación', 'Recommendation'), w(RECOMMEND, c.recommendation)) + frow(L('Motivo', 'Reason'), w(REASON, c.reason)) + frow(L('Seguridad de la IA', 'How sure the AI is'), w(SURE, c.confidence))
      : `<p class="cap">${c.status === 'asked' ? L('Esperando la respuesta…', 'Waiting for the answer…') : L('La IA no ha dado una respuesta válida. Siguen valiendo las reglas.', 'The AI gave no valid answer. The rules still apply.')}</p>`;
    return `<div class="note" id="aiBox" style="margin-top:14px"><b class="hl">✦ ${L('Sugerencia de la IA', 'AI suggestion')}</b>${mark(c)}${body}${frow(L('Modelo', 'Model'), `<span class="mono">${esc(c.model)}</span>`)}
      <p style="margin:8px 0"><b>${L('Decide una persona.', 'A person decides.')}</b> ${L('La IA puede subir el nivel, pero nunca cerrar el ticket ni decir que es una brecha.', 'The AI can raise the level, but never close the ticket or call it a breach.')}</p>
      <details><summary>${c.simulated ? L('Qué se habría enviado (en la demo no sale nada)', 'What would have been sent (nothing leaves in the demo)') : L('Qué se ha enviado exactamente', 'What exactly was sent')}</summary>${Object.entries(c.facts).map(([k, v]) => frow(w(FACT, k), `<span class="mono">${esc(v)}</span>`)).join('')}
      <button type="button" class="btn ghost sm" data-ai-sent="${t.number}" style="margin-top:8px">${L('Ver el mensaje completo', 'See the whole message')}</button><pre class="code" id="aiSent" hidden style="white-space:pre-wrap;margin-top:8px"></pre></details></div>`;
  }

  function settings() {
    const s = state().triage, title = `<h3>✦ ${L('Ayuda de la IA con los tickets', 'AI help with tickets')} <span class="pill2 ${s.enabled ? 'badge-ok' : ''}" id="aiState">${s.enabled ? L('activada', 'on') : L('desactivada', 'off')}</span>${mark(s)}</h3>`;
    const wrap = html => `<div class="card" id="aiCard" style="margin-top:14px">${title}${html}</div>`;
    if (!s.available) return wrap(`<p class="cap">${L('No está disponible en esta instalación. Los tickets los trabajan las reglas y las personas. No se envía nada a ninguna IA.', 'Not available on this installation. Rules and people work the tickets. Nothing is sent to any AI.')}</p>`);
    return wrap(`<p class="cap">${L('Una IA mira los tickets de nivel L1 abiertos, también los de ahora, y propone qué hacer. Puede subir un ticket de nivel. No puede cerrarlo, ni decidir que hay una brecha, ni tocar un caso.', 'An AI looks at the open L1 tickets, including the ones open now, and suggests what to do. It can raise a ticket. It cannot close one, decide that there is a breach, or touch a case.')}</p>
      <div class="grid g2"><div class="note"><b class="hl">${L('Qué se envía', 'What is sent')}</b><p style="margin:6px 0">${L('Solo esto, con palabras de una lista fija y números:', 'Only this, in words from a fixed list and numbers:')} ${Object.values(FACT).map(f => L(...f).toLowerCase()).join(', ')}.</p>
        <p style="margin:6px 0">${L('<b>Nunca</b>: líneas de log, direcciones IP, nombres de servidores, empresas o personas, emails, rutas ni textos libres.', '<b>Never</b>: log lines, IP addresses, names of servers, companies or people, e-mails, paths or free text.')}</p></div>
      <div class="note amber"><b>${L('A quién', 'To whom')}</b><p style="margin:6px 0">${s.simulated ? L('En la demo, a nadie: la respuesta es inventada.', 'In the demo, to nobody: the answer is invented.') : L(`A Anthropic, la empresa de EE. UU. que ofrece el modelo ${esc(s.model)}. Puede tratar los datos fuera de la Unión Europea.`, `To Anthropic, the US company that offers the model ${esc(s.model)}. It may process the data outside the European Union.`)}</p>
        <p style="margin:6px 0">${L('Puedes desactivarlo cuando quieras. Queda anotado quién lo activa y quién lo desactiva.', 'You can switch it off at any time. Who switches it on or off is recorded.')}</p></div></div>
      ${frow(L('Gasto de este mes (incluye lo reservado)', 'Spending this month (including reservations)'), `<span id="aiSpent">${money(s.spent)}</span>`)}${frow(L('Tope al mes de tu empresa', 'Monthly limit of your company'), money(s.cap))}${notice(s)}
      ${s.can_change ? `<button type="button" class="btn sm ${s.enabled ? 'ghost' : ''}" data-ai-switch="${s.enabled ? 'off' : 'on'}" style="margin-top:12px">${s.enabled ? L('Desactivar', 'Switch off') : L('Entiendo qué se envía: activar', 'I understand what is sent: switch on')}</button>` : `<p class="cap">${L('Solo una persona de la empresa con permiso puede cambiarlo.', 'Only an authorised person of the company can change it.')}</p>`}`);
  }

  return {
    ticket,
    cards: {ajustes: settings, tickets: () => notice(state().triage)},
    onClick(e, q) {
      let b = q('[data-ai-switch]');
      if (b) { b.disabled = true; after(api('triage', {enabled: b.dataset.aiSwitch === 'on'}), L('Guardado', 'Saved')); return true; }
      if (b = q('[data-ai-sent]')) { api('triage/sent/' + b.dataset.aiSent).then(r => { const p = $('#aiSent'); if (p) { p.textContent = JSON.stringify(JSON.parse(r.sent), null, 2); p.hidden = false; } }).catch(fail); return true; }
    },
  };
};
