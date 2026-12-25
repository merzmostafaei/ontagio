let shown = '';
async function load() {
  const list = await (await fetch('/demo/mail.json')).json(), key = JSON.stringify(list.map(m => m.ts));
  if (key === shown) return;
  shown = key;
  document.getElementById('box').replaceChildren(...list.map(m => {
    const card = document.createElement('div'); card.className = 'card'; card.style.marginBottom = '12px';
    const h = document.createElement('h3'); h.textContent = m.subject; card.append(h);
    const p = document.createElement('div'); p.style.whiteSpace = 'pre-wrap'; card.append(p);
    for (const part of m.text.split(/(http:\/\/localhost\S+)/)) {
      if (part.startsWith('http://localhost')) { const a = document.createElement('a'); a.href = part; a.target = '_blank'; a.textContent = part.slice(0, 40) + '…'; p.append(a); } else p.append(part);
    }
    return card;
  }));
}
load(); setInterval(load, 2000);
