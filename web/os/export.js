// "Exportar" a panel: the person picks the format, the time range and whether personal data is hidden. The server makes the report
// (server/ontagio/export.py); this file only draws it as a PDF or a PNG, or saves the zip that the server packed. Nothing here
// adds, counts or changes a fact.
const SHOWN = {pdf: 40, png: 25};          // rows of one widget in a drawing; the zip has them all

export function createExport({L, api, dialog, dlg, toast, fail, lang, kept}) {
  const RANGES = [['24h', 'Últimas 24 horas', 'Last 24 hours'], ['7d', 'Últimos 7 días', 'Last 7 days'], ['30d', 'Últimos 30 días', 'Last 30 days'], ['90d', 'Últimos 90 días', 'Last 90 days']];
  const FORMATS = [['pdf', 'Informe PDF', 'PDF report'], ['png', 'Imagen PNG', 'PNG picture'], ['zip', 'Datos (zip con un CSV por widget)', 'Data (zip with one CSV per widget)']];
  const ERR = {too_many_exports: ['Demasiadas exportaciones seguidas. Espera unos minutos.', 'Too many exports. Wait a few minutes.'],
    export_too_big: ['Demasiados datos. Elige un periodo más corto.', 'Too much data. Choose a shorter time range.'], not_found: ['Ese panel ya no existe.', 'That panel no longer exists.']};

  function open(id, name) {
    dialog(L('Exportar panel', 'Export panel'), `<form id="osexport"><p class="cap"></p>
      <fieldset><legend>${L('Qué', 'What')}</legend>${FORMATS.map(([v, es, en], i) => `<label><input type="radio" name="format" value="${v}" ${i ? '' : 'checked'}> ${L(es, en)}</label>`).join('')}</fieldset>
      <div class="field"><label for="exrange">${L('Periodo', 'Time range')}</label><select id="exrange">${RANGES.map(([v, es, en]) => `<option value="${v}">${L(es, en)}</option>`).join('')}</select></div>
      <p class="exwarn" id="exshort" role="status" hidden>${L(`Los eventos se guardan solo ${kept()} días: el periodo de 90 días no tiene eventos más antiguos.`, `Events are kept for only ${kept()} days: the range of 90 days has no older events.`)}</p>
      <label><input type="checkbox" id="exhide"> ${L('Ocultar datos personales (direcciones, usuarios y correos)', 'Hide personal data (addresses, user names and e-mails)')}</label>
      <p class="exwarn" id="exnotice" role="status" hidden>${L('Aviso: puede que queden nombres en texto libre. Revisa el archivo antes de compartirlo.', 'Notice: some names in free text may remain. Review the file before sharing it.')}</p>
      <p class="cap">${L('Las listas de alertas abiertas, el equipo, los activos y los túneles salen como están ahora. Queda anotado en el registro de actividad.', 'Lists of open alerts, the team, the assets and the tunnels are taken as they are now. It is written into the activity log.')}</p>
      <button class="btn" id="exgo">${L('Exportar', 'Export')}</button><p class="cap" id="exsay" role="status"></p></form>`);
    const form = dlg.querySelector('#osexport'), say = form.querySelector('#exsay');
    form.firstElementChild.textContent = name;
    form.addEventListener('change', () => {
      form.querySelector('#exshort').hidden = !(form.querySelector('#exrange').value === '90d' && kept() < 90);
      form.querySelector('#exnotice').hidden = !form.querySelector('#exhide').checked;
    });
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const format = form.format.value, button = form.querySelector('#exgo');
      button.disabled = true; say.textContent = L('Preparando…', 'Preparing…');
      try {
        const got = await api('export', {panel: id, format, range: form.querySelector('#exrange').value, hide: form.querySelector('#exhide').checked, lang: lang()});
        if (format === 'zip') save(new Blob([Uint8Array.from(atob(got.zip), c => c.charCodeAt(0))], {type: 'application/zip'}), got.name + '.zip');
        else if (format === 'pdf') await pdf(got.report, got.name + '.pdf');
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
  const warnings = r => [r.notice, r.short].filter(Boolean);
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
    const w = s.columns.map((c, i) => Math.min(48, Math.max(9, c.length + 2, ...s.rows.slice(0, 40).map(r => String(r[i]).length))));
    const sum = w.reduce((a, b) => a + b, 0);
    return w.map(x => x / sum * total);
  }

  // The letters of the PDF: DejaVu Sans (Latin, Cyrillic, Greek, Hebrew, Arabic and Persian), loaded from our own server when first needed.
  // jsPDF joins the Arabic letters; the order from right to left is made by bidi-js, which follows the Unicode rules.
  let letters;
  async function load() {
    const file = async name => { const r = await fetch('/static/vendor/' + name); if (!r.ok) throw Error('offline'); return r.arrayBuffer(); };
    const base64 = buffer => { const b = new Uint8Array(buffer); let s = ''; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return btoa(s); };
    const [normal, bold, bidi] = await Promise.all([file('DejaVuSans.ttf'), file('DejaVuSans-Bold.ttf'), import('../vendor/bidi.min.js')]);
    for (const [family, weight, data] of [['ExportLetters', '400', normal], ['ExportLetters', '700', bold]]) document.fonts.add(new FontFace(family, data.slice(0), {weight}));
    return {normal: base64(normal), bold: base64(bold), bidi: bidi.default()};
  }
  const ready = () => letters ||= load().catch(e => { letters = null; throw e; });
  // A text whose first letter is Hebrew or Arabic reads from right to left as a whole.
  const rtl = t => /^[^\p{L}]*[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/u.test(t);
  // Signs that the font does not have (Chinese, for one) show as "?" and not as nothing.
  const clean = t => String(t).replace(/\s+/g, ' ').replace(/[^\u0020-\u052f\u0590-\u06ff\u0750-\u077f\u1e00-\u2bff\ufb1d-\ufdff\ufe70-\ufefc]/gu, '?');

  async function pdf(r, file) {
    const f = await ready();
    const d = new window.jspdf.jsPDF({orientation: 'landscape'}), W = 273, X = 12;
    let y = 16;
    d.addFileToVFS('n.ttf', f.normal); d.addFont('n.ttf', 'letters', 'normal'); d.addFileToVFS('b.ttf', f.bold); d.addFont('b.ttf', 'letters', 'bold');
    const font = (size, bold) => { d.setFont('letters', bold ? 'bold' : 'normal'); d.setFontSize(size); };
    const room = h => { if (y + h > 198) { d.addPage(); y = 16; return true; } return false; };
    // The lines of a text within a width, still in the order of reading, with the letters already joined.
    const wrap = (t, width) => d.splitTextToSize(d.processArabic(clean(t)), width);
    const write = (part, right, x, width, at) => {
      const visual = f.bidi.getReorderedString(part, f.bidi.getEmbeddingLevels(part, right ? 'rtl' : 'ltr'));
      d.text(visual, right ? x + width : x, at, {align: right ? 'right' : 'left', isInputVisual: true, isOutputVisual: true});
    };
    const line = (text, size, bold) => { font(size, bold); for (const l of wrap(text, W)) { room(size * .48); write(l, rtl(text), X, W, y); y += size * .48; } };
    line(`Ontagio · ${r.title}`, 16, true); y += 2;
    head(r).forEach(t => line(t, 9));
    d.setTextColor(176, 80, 0); warnings(r).forEach(t => line(t, 10, true)); d.setTextColor(0);
    for (const s of r.sections) {
      y += 5; room(24);
      line(s.title, 12, true);
      line(about(s, SHOWN.pdf), 8);
      if (!s.rows.length) continue;
      const w = widths(s, W);
      const row = (cells, bold) => {
        font(8, bold);
        const parts = cells.map((c, i) => { const all = wrap(c, w[i] - 2); return all.length > 3 ? [all[0], all[1], all[2].slice(0, -1) + '…'] : all; }), h = Math.max(...parts.map(p => p.length)) * 3.6 + 1.4;
        const turned = room(h);
        if (turned && !bold) row(s.columns, true);
        let x = X;
        font(8, bold);
        parts.forEach((p, i) => { p.forEach((l, k) => write(l, rtl(String(cells[i])), x, w[i] - 2, y + 2.6 + k * 3.6)); x += w[i]; });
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
    canvas.width = WIDTH; canvas.height = 140 + (head(r).length + warnings(r).length) * 22 + heights.reduce((a, b) => a + b, 0);
    await ready();
    await Promise.all([document.fonts.load("400 14px ExportLetters"), document.fonts.load("700 14px ExportLetters")]);
    await document.fonts.ready;
    const g = canvas.getContext('2d');
    const text = (t, x, y, size, colour, bold, max) => {
      g.font = `${bold ? 700 : 400} ${size}px 'Space Grotesk', ExportLetters, system-ui, sans-serif`; g.fillStyle = colour;
      let out = String(t).replace(/\s+/g, ' ');
      if (max && g.measureText(out).width > max) { while (out && g.measureText(out + '…').width > max) out = out.slice(0, -1); out += '…'; }
      // right-to-left texts: the browser orders them itself once it knows the direction
      const right = rtl(out);
      g.direction = right ? 'rtl' : 'ltr'; g.textAlign = 'left';
      g.fillText(out, x, y);
    };
    g.fillStyle = '#06090e'; g.fillRect(0, 0, WIDTH, canvas.height);
    let y = 52;
    text(`Ontagio · ${r.title}`, X, y, 28, '#e9f1f4', true, W);
    head(r).forEach(t => { y += 22; text(t, X, y, 14, '#9aaab5', false, W); });
    warnings(r).forEach(t => { y += 22; text(t, X, y, 14, '#f7913a', true, W); });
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
