// "Exportar" a panel: the person picks the format, the time range and whether personal data is hidden. The server makes the report
// (server/ontagio/export.py); this file only draws it as a PDF or a PNG, or saves the zip that the server packed. Nothing here
// adds, counts or changes a fact.
const SHOWN = {pdf: 40, png: 25};          // rows of one widget in a drawing; the zip has them all

export function createExport({L, api, dialog, dlg, toast, fail, lang}) {
  const RANGES = [['24h', 'Últimas 24 horas', 'Last 24 hours'], ['7d', 'Últimos 7 días', 'Last 7 days'], ['30d', 'Últimos 30 días', 'Last 30 days'], ['90d', 'Últimos 90 días', 'Last 90 days']];
  const FORMATS = [['pdf', 'Informe PDF', 'PDF report'], ['png', 'Imagen PNG', 'PNG picture'], ['zip', 'Datos (zip con un CSV por widget)', 'Data (zip with one CSV per widget)']];
  const ERR = {too_many_exports: ['Demasiadas exportaciones seguidas. Espera unos minutos.', 'Too many exports. Wait a few minutes.'],
    export_too_big: ['Demasiados datos. Elige un periodo más corto.', 'Too much data. Choose a shorter time range.'], not_found: ['Ese panel ya no existe.', 'That panel no longer exists.']};

  function open(id, name) {
    dialog(L('Exportar panel', 'Export panel'), `<form id="osexport"><p class="cap"></p>
      <fieldset><legend>${L('Qué', 'What')}</legend>${FORMATS.map(([v, es, en], i) => `<label><input type="radio" name="format" value="${v}" ${i ? '' : 'checked'}> ${L(es, en)}</label>`).join('')}</fieldset>
      <div class="field"><label for="exrange">${L('Periodo', 'Time range')}</label><select id="exrange">${RANGES.map(([v, es, en]) => `<option value="${v}">${L(es, en)}</option>`).join('')}</select></div>
      <label><input type="checkbox" id="exhide"> ${L('Ocultar datos personales (direcciones, usuarios y correos)', 'Hide personal data (addresses, user names and e-mails)')}</label>
      <p class="cap">${L('Las listas de alertas abiertas, el equipo, los activos y los túneles salen como están ahora. Los eventos se guardan 30 días. Queda anotado en el registro de actividad.', 'Lists of open alerts, the team, the assets and the tunnels are taken as they are now. Events are kept 30 days. It is written into the activity log.')}</p>
      <button class="btn" id="exgo">${L('Exportar', 'Export')}</button><p class="cap" id="exsay" role="status"></p></form>`);
    const form = dlg.querySelector('#osexport'), say = form.querySelector('#exsay');
    form.firstElementChild.textContent = name;
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const format = form.format.value, button = form.querySelector('#exgo');
      button.disabled = true; say.textContent = L('Preparando…', 'Preparing…');
      try {
        const got = await api('export', {panel: id, format, range: form.querySelector('#exrange').value, hide: form.querySelector('#exhide').checked, lang: lang()});
        if (format === 'zip') save(new Blob([Uint8Array.from(atob(got.zip), c => c.charCodeAt(0))], {type: 'application/zip'}), got.name + '.zip');
        else if (format === 'pdf') pdf(got.report, got.name + '.pdf');
        else await png(got.report, got.name + '.png');
        say.textContent = '';
        dlg.close(); toast(L('Exportado', 'Exported'));
      } catch (error) {
        say.textContent = ''; button.disabled = false;
        if (ERR[error.message]) say.textContent = L(...ERR[error.message]); else fail(error);
      }
    });
  }
  function save(blob, file) {
    const a = document.createElement('a'), url = URL.createObjectURL(blob);
    a.href = url; a.download = file; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  const head = r => [...(r.demo ? [L('DEMO: datos inventados', 'DEMO: invented data')] : []), `${r.org} · ${L('hecho', 'made')} ${r.made}`,
    `${L('Periodo', 'Time range')}: ${r.from} → ${r.to} (UTC)`, r.hide ? L('Datos personales ocultos', 'Personal data hidden') : L('Con datos personales', 'With personal data'),
    L('Los textos largos se acortan en este dibujo; los datos (zip) los tienen enteros.', 'Long texts are shortened in this drawing; the data (zip) has them whole.')];
  function about(s, most) {
    const out = [s.scope === 'range' ? L('Del periodo elegido', 'Of the chosen time range') : L('Como está ahora', 'As it is now')];
    if (s.cut) out.push(L(`CORTADO por el límite: ${s.rows.length} filas de ${s.total}`, `CUT by the limit: ${s.rows.length} rows of ${s.total}`));
    if (s.rows.length > most) out.push(L(`aquí las primeras ${most} de ${s.rows.length}; los datos (zip) las tienen todas`, `here the first ${most} of ${s.rows.length}; the data (zip) has them all`));
    if (!s.rows.length) out.push(L('nada que mostrar', 'nothing to show'));
    return out.join(' · ') + (s.note ? '. ' + s.note : '');
  }
  // A column is as wide as what is in it, within limits.
  function widths(s, total) {
    const w = s.columns.map((c, i) => Math.min(48, Math.max(6, c.length, ...s.rows.slice(0, 40).map(r => String(r[i]).length))));
    const sum = w.reduce((a, b) => a + b, 0);
    return w.map(x => x / sum * total);
  }

  function pdf(r, file) {
    const d = new window.jspdf.jsPDF({orientation: 'landscape'}), W = 273, X = 12;
    let y = 16;
    // The standard letters of PDF are Latin only.
    const clean = t => String(t).replace(/→/g, '-').replace(/[^\x20-\x7e\u00a0-\u00ff€…–—’‘“”•]/g, '?');
    const font = (size, bold) => { d.setFont('helvetica', bold ? 'bold' : 'normal'); d.setFontSize(size); };
    const room = h => { if (y + h > 198) { d.addPage(); y = 16; return true; } return false; };
    const line = (text, size, bold) => { font(size, bold); for (const l of d.splitTextToSize(clean(text), W)) { room(size * .45); d.text(l, X, y); y += size * .45; } };
    line(`Ontagio · ${r.title}`, 16, true); y += 2;
    head(r).forEach(t => line(t, 9));
    for (const s of r.sections) {
      y += 5; room(24);
      line(s.title, 12, true);
      line(about(s, SHOWN.pdf), 8);
      if (!s.rows.length) continue;
      const w = widths(s, W);
      const row = (cells, bold) => {
        font(8, bold);
        const parts = cells.map((c, i) => { const all = d.splitTextToSize(clean(c), w[i] - 2); return all.length > 3 ? [...all.slice(0, 2), all[2].slice(0, -1) + '…'] : all; }), h = Math.max(...parts.map(p => p.length)) * 3.6 + 1.4;
        const turned = room(h);
        if (turned && !bold) row(s.columns, true);
        let x = X;
        font(8, bold);
        parts.forEach((p, i) => { d.text(p, x, y + 2.6); x += w[i]; });
        y += h; d.setDrawColor(210); d.line(X, y - .6, X + W, y - .6);
      };
      y += 1; row(s.columns, true);
      s.rows.slice(0, SHOWN.pdf).forEach(c => row(c, false));
    }
    d.save(file);
  }

  async function png(r, file) {
    const WIDTH = 1600, X = 32, W = WIDTH - 2 * X, ROW = 26;
    const canvas = document.createElement('canvas'), heights = r.sections.map(s => 62 + (s.rows.length ? ROW * (1 + Math.min(s.rows.length, SHOWN.png)) : 0));
    canvas.width = WIDTH; canvas.height = 140 + head(r).length * 22 + heights.reduce((a, b) => a + b, 0);
    await document.fonts.ready;
    const g = canvas.getContext('2d');
    const text = (t, x, y, size, colour, bold, max) => {
      g.font = `${bold ? 600 : 400} ${size}px 'Space Grotesk', system-ui, sans-serif`; g.fillStyle = colour;
      let out = String(t).replace(/\s+/g, ' ');
      if (max && g.measureText(out).width > max) { while (out && g.measureText(out + '…').width > max) out = out.slice(0, -1); out += '…'; }
      g.fillText(out, x, y);
    };
    g.fillStyle = '#06090e'; g.fillRect(0, 0, WIDTH, canvas.height);
    let y = 52;
    text(`Ontagio · ${r.title}`, X, y, 28, '#e9f1f4', true, W);
    head(r).forEach(t => { y += 22; text(t, X, y, 14, '#9aaab5', false, W); });
    y += 24;
    for (const [n, s] of r.sections.entries()) {
      g.fillStyle = '#0b1218'; g.strokeStyle = '#1c2a34'; g.beginPath(); g.rect(X - 14, y, W + 28, heights[n] - 12); g.fill(); g.stroke();
      text(s.title, X, y + 24, 17, '#35e0c0', true);
      text(about(s, SHOWN.png), X, y + 44, 12, s.cut ? '#f7913a' : '#9aaab5', false, W);
      if (s.rows.length) {
        const w = widths(s, W);
        [s.columns, ...s.rows.slice(0, SHOWN.png)].forEach((cells, k) => {
          let x = X;
          cells.forEach((c, i) => { text(c, x, y + 70 + k * ROW, 13, k ? '#e9f1f4' : '#9aaab5', !k, w[i] - 10); x += w[i]; });
        });
      }
      y += heights[n];
    }
    const blob = await new Promise(done => canvas.toBlob(done, 'image/png'));
    if (!blob) throw Error('failed');
    save(blob, file);
  }
  return {open};
}
