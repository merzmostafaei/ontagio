// The daily backup of this computer: a card in the settings. Only the owner's company gets it (server/ontagio/backups.py).
export default kit => {
  const {L, $, esc, api, state, date, frow, toast, fail} = kit;
  const ERR = {bad_time: ['Escribe una hora, por ejemplo 03:30', 'Write a time, for example 03:30'], wait_a_little: ['Ya hay una en marcha. Espera un momento.', 'One is running already. Wait a moment.'], not_available: ['Este ordenador no hace copias', 'This computer makes no backups']};
  const STATE = {
    good: ['ok', 'Hay una copia buena.', 'There is a good backup.'], none: ['mut', 'Todavía no hay ninguna copia.', 'There is no backup yet.'], late: ['warn', 'No hay ninguna copia buena desde hace más de dos días.', 'There has been no good backup for more than two days.'],
    no_disk: ['warn', 'La última copia no se hizo: el disco no estaba conectado.', 'The last backup was not made: the disk was not connected.'], failed: ['warn', 'La última copia falló.', 'The last backup failed.'],
  };
  let draft = null;           // a time that is not saved yet survives that the page is drawn again
  const send = (body, message) => api('backups', body).then(async () => { draft = null; await kit.refresh(); toast(message); }).catch(e => ERR[e.message] ? toast(L(...ERR[e.message])) : fail(e));
  const size = n => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`;
  function facts(b) {
    if (!b.known) return `<p class="warn" id="bkState" data-state="unknown">${L('No se sabe cómo va la copia. En el ordenador de Ontagio:', 'It is not known how the backup is. On the computer of Ontagio:')}</p><pre class="code">sudo ontagio-laptop status</pre>`;
    const [cls, es, en] = STATE[b.state || 'good'];
    return `<p id="bkState" data-state="${b.state || 'good'}"><b class="${cls}">${L(es, en)}</b>${b.running ? ` ${L('Se está haciendo una ahora.', 'One is being made now.')}` : ''}</p>
      ${b.ok ? frow(L('Última copia buena', 'Last good backup'), `${date(b.ok)} · ${size(b.size)}`) + frow(L('Carpeta', 'Folder'), `<span class="mono" style="overflow-wrap:anywhere">${esc(b.folder)}</span>`) : ''}
      ${b.same_disk ? `<div class="note amber" style="margin-top:12px" id="bkDisk"><b>${L('Está en el mismo disco que los datos.', 'It is on the same disk as the data.')}</b> ${L('Si ese disco se rompe, se pierden los dos. Con un USB conectado, en el ordenador de Ontagio:', 'If that disk breaks, both are lost. With a USB stick connected, on the computer of Ontagio:')}<pre class="code" style="margin:6px 0">sudo ontagio-laptop backup /media/…</pre></div>` : ''}`;
  }
  const card = () => {
    const b = state().backups; if (!b) return '';
    const dis = b.mine ? '' : 'disabled';
    return `<div class="card" style="margin-top:14px" id="backups"><h3>${L('Copia de seguridad', 'Backup')}</h3>${facts(b)}
      <form id="bkForm" class="row" style="margin-top:14px;align-items:end;gap:10px;flex-wrap:wrap"><div class="field" style="margin:0"><label for="bkAt">${L('Cada día a las (hora del ordenador de Ontagio)', 'Every day at (time of the computer of Ontagio)')}</label><input type="time" id="bkAt" value="${draft ?? b.at}" required ${dis}></div>
      ${b.mine ? `<button class="btn sm">${L('Guardar hora', 'Save time')}</button><button type="button" class="btn ghost sm" data-bk="now" ${b.running ? 'disabled' : ''}>${L('Hacer una ahora', 'Make one now')}</button>` : ''}</form>
      <p class="cap" style="margin-top:10px">${L('Guarda los datos de Ontagio, cifrados; no los archivos de tus servidores. Si el ordenador está apagado a esa hora, se hace al encenderlo. Si falla o falta dos días, se abre una alerta. Desde aquí no se puede borrar ni restaurar ninguna.',
        'It keeps the data of Ontagio, encrypted; not the files of your servers. If the computer is off at that time, it is made when it is on again. If it fails or is missing for two days, an alert opens. Nothing can be deleted or put back from here.')}</p></div>`;
  };
  return {
    cards: {ajustes: card},
    onOpen: () => { draft = null; },
    onInput: el => { if (el.id !== 'bkAt') return false; draft = el.value; return true; },
    onClick: (e, q) => { if (!q('[data-bk=now]')) return false; send({action: 'now'}, L('Pedida. Tarda un momento.', 'Asked for. It takes a moment.')); return true; },
    onSubmit: f => { if (f.id !== 'bkForm') return false; send({action: 'time', at: $('#bkAt').value}, L('Guardado', 'Saved')); return true; },
  };
};
