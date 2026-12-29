// Who works on the alerts: the three levels, handing an alert over, and confirming the suggested ones together.
export default kit => {
  const {L, $, $$, esc, api, after, w, frow, empty, state, RULE, SEV} = kit;
  const LEVEL = {
    L1: ['Mira las alertas nuevas, separa las falsas alarmas y pone la prioridad.', 'Checks new alerts, separates false alarms, sets the priority.'],
    L2: ['Investiga, une lo que tiene relación, explica qué pasó y propone una respuesta.', 'Investigates, connects related events, explains what happened and suggests a response.'],
    L3: ['Casos graves o difíciles, busca amenazas ocultas y mejora las reglas.', 'Serious or complex cases, threat hunting, improving the rules.'],
  };
  const WHY = {
    recovered: ['Ya funciona otra vez', 'It works again'], quiet: ['Sin novedades desde hace 24 h', 'Nothing new for 24 h'], false_positive: ['Parece una falsa alarma', 'Looks like a false alarm'],
  };
  const s = () => state().soc, person = id => s().people.find(p => p.id === id);
  const label = p => p ? `${esc(p.name)}${p.id === state().user.id ? ` <span class="pill2 badge-ok">${L('tú', 'you')}</span>` : ''}` : L('nadie', 'nobody');
  const options = chosen => s().people.map(p => `<option value="${p.id}" ${p.id === chosen ? 'selected' : ''}>${esc(p.name)}${p.id === state().user.id ? ` (${L('yo', 'me')})` : ''} · ${esc(p.email)}</option>`).join('');

  // An agent only of this level, and only after its trial. The server and the database ask the same.
  const ai = l => kit.agents.of(l.level), bots = l => { const a = ai(l); return a.choices.length ? `<optgroup label="${L('Agentes de IA', 'AI agents')}">${a.choices.map(i => `<option value="ai:${i.id}" ${i.id === a.chosen ? 'selected' : ''}>✦ ${a.name(i)}</option>`).join('')}</optgroup>` : ''; };
  const reason = r => r.startsWith('agent:') ? kit.agents.why(r.slice(6)) : esc(r);

  const row = l => `<tr data-level="${l.level}"><td><b class="hl">${l.level}</b></td><td style="min-width:200px">${L(...LEVEL[l.level])}</td>
    <td>${s().mine ? `<div class="field" style="margin:0"><select data-soc-level="${l.level}" aria-label="${L('Quién hace', 'Who does')} ${l.level}">${options(ai(l).chosen ? 0 : l.person)}${bots(l)}</select></div>` : ai(l).chosen ? ai(l).name(ai(l).install(ai(l).chosen)) : label(person(l.person))}${ai(l).chosen ? `<p class="cap" style="margin:4px 0 0">${L('Decide', 'Decides')}: ${label(person(l.person))}</p>` : ''}</td>
    <td>${ai(l).chosen ? ai(l).state(ai(l).install(ai(l).chosen)) : `<span class="pill2 badge-ok">${L('una persona', 'a person')}</span>`}</td><td class="mono">${l.open}</td><td class="mono">${ai(l).cost}</td></tr>`;

  function suggested() {
    const list = state().tickets.filter(t => s().suggested[t.number]);
    if (!list.length) return '';
    return `<form class="card" id="socClose" style="margin-top:14px"><h3>${L('Se pueden cerrar', 'These can be closed')}</h3>
      <p class="cap">${L('Ninguna alerta se cierra sola. Estas parecen terminadas: quita las que quieras mirar y confirma el resto. Las graves nunca están aquí.', 'No alert closes by itself. These look finished: untick those you want to check and confirm the rest. Serious ones are never here.')}</p>
      ${list.map(t => `<div class="frow"><label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="socT${t.number}" value="${t.number}" checked ${s().works ? '' : 'disabled'}> #${t.number} ${w(RULE, t.rule)} · ${esc(t.agent)} · ${w(SEV, t.severity)}</label><span>${L(...WHY[s().suggested[t.number]])} <button type="button" class="btn ghost sm" data-ticket="${t.number}">${L('Ver', 'See')}</button></span></div>`).join('')}
      ${s().works ? `<button class="btn sm" style="margin-top:12px">${L('Confirmar y cerrar las marcadas', 'Confirm and close the ticked ones')}</button>` : ''}</form>`;
  }

  function mine() {
    const me = state().user.id, list = state().tickets.filter(t => t.stage !== 'closed' && s().tickets[t.number]?.person === me);
    return `<div class="card" style="margin-top:14px" id="socMine"><h3>${L('Tus alertas', 'Your alerts')} <span class="mono">${list.length}</span></h3>${list.slice(0, 30).map(t =>
      `<div class="frow"><span><b>${t.stage}</b> · #${t.number} ${w(RULE, t.rule)} · ${esc(t.agent)}</span><button type="button" class="btn ghost sm" data-ticket="${t.number}">${L('Abrir', 'Open')}</button></div>`).join('') || empty(L('Nada pendiente.', 'Nothing to do.'))}</div>`;
  }

  const page = () => `<div class="card scroll"><h3>${L('Quién hace cada trabajo', 'Who does each job')}</h3>
      <p class="cap">${L('Todo funciona sin IA. Al principio los tres niveles son tuyos; puedes dar cada uno a otra persona o a un agente de IA de ese nivel. Quien trabaja en un nivel puede pasar una alerta al siguiente.', 'Everything works without AI. At first all three levels are yours; you can give each one to somebody else or to an AI agent of that level. Whoever works on a level can pass an alert to the next one.')}</p>
      <table id="soc"><thead><tr><th>${L('Nivel', 'Level')}</th><th>${L('Qué hace', 'What it does')}</th><th>${L('Quién', 'Who')}</th><th>${L('Estado', 'State')}</th><th>${L('Abiertas', 'Open')}</th><th>${L('Coste de IA este mes', 'AI cost this month')}</th></tr></thead><tbody>${s().levels.map(row).join('')}</tbody></table>
      ${s().mine ? `<p class="cap" style="margin:12px 0 0">${L('¿Falta alguien? Añádelo en «Personas» con el permiso «analista».', 'Is somebody missing? Add them in “People” with the permission “analyst”.')}</p>` : ''}</div>${suggested()}${s().works ? mine() : ''}`;

  function ticket(t) {
    if (t.stage === 'closed') return steps(t);
    const work = s().tickets[t.number];
    if (!work) return '';
    const next = {L1: 'L2', L2: 'L3'}[t.stage], hint = s().suggested[t.number];
    return `<div class="note" id="socBox" style="margin-top:14px">${frow(L('La lleva', 'Handled by'), label(person(work.person)))}${work.reason ? `<p class="cap" style="margin:6px 0">${reason(work.reason)}</p>` : ''}
      ${!s().works ? '' : `${hint ? `<div class="row" style="margin:8px 0"><span style="flex:1">${L(...WHY[hint])}.</span><button type="button" class="btn sm" data-soc-confirm="${t.number}">${L('Confirmar y cerrar', 'Confirm and close')}</button></div>` : ''}
      <details><summary>${L('Pasar a otra persona o nivel', 'Pass to another person or level')}</summary><form id="socPass" data-n="${t.number}"><div class="field"><label for="socWho">${L('A quién', 'To whom')}</label><select id="socWho">${next ? `<option value="next">${L(`Al nivel siguiente, ${next}`, `To the next level, ${next}`)}</option>` : ''}${work.back ? `<option value="back">${L(`Devolver a ${work.back} (allí ya no la toca ningún agente)`, `Send back to ${work.back} (no agent touches it there again)`)}</option>` : ''}${options(next || work.back ? 0 : work.person)}</select></div>
        <div class="field"><label for="socWhy">${L('Por qué', 'Why')}</label><textarea id="socWhy" maxlength="500"></textarea></div><button class="btn ghost sm">${L('Pasar', 'Pass')}</button></form></details>`}${steps(t)}</div>`;
  }
  const steps = t => { const list = s().handovers[t.number] || []; return list.length ? `<details id="socSteps"><summary>${L('Por quién ha pasado', 'Who had it')} (${list.length})</summary>${list.map(h =>
    `<div class="frow"><span>${kit.date(h.ts)} · ${kit.who(h.by)} · ${h.from_level === h.to_level ? h.to_level : `${h.from_level} → ${h.to_level}`}${h.to ? ' · ' + kit.who(h.to) : ''}</span><span>${reason(h.reason)}</span></div>${h.said ? `<p class="cap" style="margin:0 0 6px">✦ ${esc(h.agent)} · ${esc(h.model)} · #${h.run_id}: ${kit.agents.real(h.said, t.number, h.run_id)}</p>` : ''}`).join('')}</details>` : ''; };

  // The cards under the rows of the team, in the new interface.
  kit.socCards = () => suggested() + (s().works ? mine() : '');
  const done = () => L('Hecho', 'Done');
  return {
    sections: {soc: ['◈', 'SOC', 'SOC', 'Quién trabaja en las alertas', 'Who works on the alerts']},
    pages: {soc: page}, ticket,
    onClick(e, q) {
      const b = q('[data-soc-confirm]');
      if (!b) return false;
      after(api('tickets/close', {numbers: [+b.dataset.socConfirm]}).then(kit.closeDialog), done());
      return true;
    },
    onChange(el) {
      if (!el.dataset?.socLevel) return false;
      after(api('soc/levels/' + el.dataset.socLevel, el.value.startsWith('ai:') ? {agent: +el.value.slice(3)} : {user: +el.value}), L('Guardado', 'Saved'));
      return true;
    },
    onSubmit(f) {
      if (f.id === 'socClose') {
        const numbers = $$('input:checked', f).map(i => +i.value);
        if (numbers.length) after(api('tickets/close', {numbers}), L(`Cerradas: ${numbers.length}`, `Closed: ${numbers.length}`));
        return true;
      }
      if (f.id !== 'socPass') return false;
      const to = $('#socWho').value, reason = $('#socWhy').value;
      after(api('tickets/' + f.dataset.n, to === 'next' || to === 'back' ? {action: to === 'next' ? 'pass' : 'back', reason} : {action: 'assign', user: +to, reason}).then(kit.closeDialog), done());
      return true;
    },
  };
};
