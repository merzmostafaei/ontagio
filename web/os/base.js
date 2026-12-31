// What every file of the desktop uses: the icons, the list of apps and a few small helpers.

const P = {
  alerts: 'M12 4a5 5 0 0 0-5 5v4l-2 3h14l-2-3V9a5 5 0 0 0-5-5zM10 19a2 2 0 0 0 4 0', tickets: 'M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z',
  incidents: 'M12 3l8 3v6c0 4.5-3.3 7.6-8 9-4.7-1.4-8-4.5-8-9V6zM12 8v4.5M12 16v.1', hosts: 'M4 5h16v6H4zM4 13h16v6H4zM7.5 8h.1M7.5 16h.1M12 8h5M12 16h5',
  vpn: 'M8 11V8a4 4 0 0 1 8 0v3M5 11h14v9H5zM12 14.5v2', console: 'M4 5h16v14H4zM7.5 9.5l3 2.5-3 2.5M12.5 15H16',
  ai: 'M12 3v3M7 6h10a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM9.5 10.5v1.5M14.5 10.5v1.5M8 20.5h8M2.5 10v3M21.5 10v3',
  guide: 'M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zM12 6.5v13', settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  team: 'M12 4a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5M12 9v3.5M5.5 15.5v-3h13v3M5.5 15.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4M12 12.5v3M12 15.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4M18.5 15.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4',
  mine: 'M3.5 7a1.5 1.5 0 0 1 1.5-1.5h4.5l2 2.5H19a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z', plans: 'M4 7h16v11H4zM4 11h16',
  people: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM5 21c0-4 3-7 7-7s7 3 7 7', devices: 'M3 5h13v10H3zM7 19h6M18 9h3v11h-3z', account: 'M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L20 20', x: 'M5 5l14 14M19 5L5 19', min: 'M5 12h14', max: 'M5 5h14v14H5z', rest: 'M8 8V4h12v12h-4M4 8h12v12H4z',
  check: 'M5 12.5l4.5 4.5L19 7.5', power: 'M12 3v9M7 6a8 8 0 1 0 10 0', net: 'M12 12L5 6M12 12l7-5M12 12l-5 7M12 12l6 5M12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5M5 4.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M19 5.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M7 17.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M18 15.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3', plus: 'M12 5v14M5 12h14', chev: 'M6 15l6-6 6 6', down: 'M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 20h14', bin: 'M4.5 7h15M9 7V4.5h6V7M6.5 7l1 12.5h9l1-12.5M10.2 10.5v5.5M13.8 10.5v5.5',
  copy: 'M8.5 8.5h11v11h-11zM5 15.5H4.5v-11h11V5', file: 'M6 3h8l4 4v14H6zM9 12h6M9 16h6', undo: 'M4.5 12a7.5 7.5 0 1 0 2.5-5.6M4.5 4.5v4h4', desktop: 'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z',
  wazuh: 'M6 3h8l4 4v6M6 3v18h5M9 9h5M9 13h3M16.5 14a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18.700 19.200L21 21.500',
  pin: 'M9 4h6l-1 6 3 3H7l3-3zM12 13v7', clock: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4.5l3 2', globe: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18',
};
export const icon = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[n]}"/></svg>`;
const HUE = {team: '#f0b6d8', alerts: '#4fd0ff', tickets: '#6ea8ff', incidents: '#9aa4ff', hosts: '#58c9a4', wazuh: '#7fb7ff', mine: '#ffd479', vpn: '#5fd3e0', guide: '#a8c4d0', console: '#c6d2d8',
  settings: '#93a5b0', plans: '#8fd69b', people: '#e7b08a', devices: '#b6b9e8', account: '#d3c4a0'};
export const tile = (n, size = '') => `<span class="tile ${size}" data-hue="${n}" style="--a:${HUE[n] || '#35e0c0'}">${icon(n)}</span>`;

// id is the address; page is the section of app.js that fills the window. also: other words that the search knows it by.
export const APPS = [
  {id: 'team', page: 'soc', name: ['Equipo', 'Team'], tabs: [{page: 'soc', name: ['Puestos', 'Posts']}, {page: 'ia', name: ['Modelo y gasto', 'Model and cost']}],
    also: 'agentes agents personas people niveles levels l1 l2 l3 ia ai modelo model soc turno'},
  {id: 'alerts', page: 'alertas', name: ['Alertas', 'Alerts'], also: 'avisos alarmas alarm warning notificaciones'},
  {id: 'tickets', page: 'tickets', name: ['Tickets', 'Tickets'], w: 1060, also: 'tareas tablero kanban tasks'},
  {id: 'incidents', page: 'incidentes', name: ['Incidentes', 'Incidents'], also: 'brecha breach aepd dora gdpr rgpd informe report caso case'},
  {id: 'hosts', page: 'agentes', name: ['Equipos', 'Devices'], also: 'servidores server servers maquinas devices servicios services'},
  {id: 'wazuh', page: 'wazuh', name: ['Wazuh', 'Wazuh'], w: 980, also: 'archivos files cambios changes syscheck fim malware rootkit integridad integrity logs registro'},
  {id: 'mine', local: true, name: ['Mis cosas', 'My things'], also: 'paneles panels papelera basura trash bin recycle carpeta folder'},
  {id: 'vpn', page: 'vpn', name: ['VPN', 'VPN'], also: 'tunel tunnel wireguard conexion claves keys'},
  {id: 'guide', page: 'guia', name: ['Guía', 'Guide'], also: 'ayuda help manual mcp empezar'},
  {id: 'console', page: 'respuesta', name: ['Consola', 'Console'], note: ['simulación', 'simulation'], also: 'terminal comandos commands respuesta response'},
  {id: 'settings', page: 'ajustes', name: ['Ajustes', 'Settings'], also: 'configuracion opciones preferencias cuenta options copia seguridad respaldo backup'},
  {id: 'plans', page: 'planes', name: ['Plan', 'Plan'], also: 'precio facturacion pago billing price suscripcion'},
  {id: 'people', page: 'personas', name: ['Personas', 'People'], also: 'usuarios users acceso access'},
  {id: 'devices', page: 'dispositivos', name: ['Mis dispositivos', 'My devices'], also: 'navegadores browsers sesiones'},
  {id: 'account', page: 'cuenta', name: ['Mi cuenta', 'My account'], also: 'contraseña password segundo paso'},
];
export const app = id => APPS.find(a => a.id === id);
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const small = () => innerWidth <= 600;
// Is b within `most` typing mistakes of a? The same rule as the search on the server.
function near(a, b, most) {
  if (Math.abs(a.length - b.length) > most) return false;
  let before = null, last = Array.from({length: b.length + 1}, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    for (let j = 1; j <= b.length; j++) {
      let cost = Math.min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (a[i - 1] !== b[j - 1]));
      if (before && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) cost = Math.min(cost, before[j - 2] + 1);
      row.push(cost);
    }
    before = last; last = row;
  }
  return last[b.length] <= most;
}
// words: already normalised. Every word is in the text, with one mistake from four letters on, two from eight.
export function matches(words, text) {
  const t = norm(text);
  let have = null;
  return words.every(w => {
    if (t.includes(w)) return true;
    if (w.length < 4 || !/^\p{L}+$/u.test(w)) return false;
    have ||= t.match(/\p{L}+/gu) || [];
    const most = w.length >= 8 ? 2 : 1;
    return have.some(x => near(w, x, most) || x.length > w.length && near(w, x.slice(0, w.length), most));
  });
}
export const norm = s => String(s).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');

// A drag with a mouse, a finger or a pen: move() while it lasts, up() at the end.
export function follow(e, move, up) {
  const id = e.pointerId, m = q => q.pointerId === id && move(q);
  const end = q => { if (q.pointerId !== id) return; removeEventListener('pointermove', m); removeEventListener('pointerup', end); removeEventListener('pointercancel', end); up(q); };
  addEventListener('pointermove', m); addEventListener('pointerup', end); addEventListener('pointercancel', end);
}
