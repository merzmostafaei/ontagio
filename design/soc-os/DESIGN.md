# Ontagio SOC OS: design notes

Ontagio looks and behaves like a small operating system inside the browser: a desktop with floating widgets, a Start menu, a dock, and windows. `prototype/` is clickable; all of its data is invented.

Run it: `cd prototype && python3 -m http.server 8900 --bind 127.0.0.1`, then open http://localhost:8900/. Opening index.html as a file does not load the map. The prototype takes three.js and its fonts from the internet.

| Address | Shows |
|---|---|
| `index.html` | Landing page with the globe |
| `index.html#panel` | The desktop |
| `index.html#pantalla-1` | Dashboard 1 filling another screen |
| `index.html#pantalla-console` | One app filling another screen; also alerts, tickets, incidents, hosts, vpn, ai, guide, settings, plans |

## Look

Colours: background `#06090e`, panel `#0b1218`, line `#1c2a34`, text `#e9f1f4`, muted `#9aaab5`, teal `#35e0c0` (main), cyan `#4fd0ff`, orange `#f7913a` (warning), red `#ff6f66` (serious only). Space Grotesk for text, JetBrains Mono for numbers, logs and commands. Dark theme only. The exact values are in `os.css`; where a rule appears twice, the later one is the design.

## Screen parts

- **Desktop.** Fixed, never scrolls. Four ready desktops: Panel, Triage, Incidente, Ejecutiva, each with its own layout. Below 1000 px each starts with fewer, larger widgets.
- **Bottom bar.** Left: Inicio and the four desktops. Centre: Dashboard, Alertas, Tickets, Incidentes, Equipos, VPN, Consola, IA, Guía. Right: serious alerts, language, settings, account, clock, and a thin strip that shows the desktop. When space is short, texts disappear first and icons stay.
- **Inicio.** Search over widgets, apps, alerts and devices (Ctrl+K). The widget gallery. Export and restore the desktop.
- **Windows.** Move by the title bar, resize from 8 directions, side = half, top = full, double-click the title = full. Minimise to the dock.

## Widgets

| Id | Name | Shows |
|---|---|---|
| net | Red interna | 3D graph of the server's services and log flows; Estado / Incidente |
| stats | Métricas | Score, threats blocked, nodes, incidents |
| threat | Amenazas / AEPD | Threat radar, or the 72 h clock during a breach |
| analytics | Análisis de datos | Events per hour |
| detect | Detección IA | Risk counts and confidence |
| tk | Tickets | The most important open tickets |
| tree | Árbol de activos | Drives, network, processes |
| find | Informe · hallazgos | Findings of a case |
| logs | Flujo de logs | Latest events |
| note | Nota | Free text |
| crit | Alertas graves | Serious alerts waiting for a person |
| aepd | Plazo AEPD | 72 h clock and missing facts |
| queue | Mesa SOC | Who handles L1, L2, L3 |
| bulk | Listas para cerrar | Low alerts to confirm; never serious ones |
| ai | Gasto de IA | Spend and monthly cap |
| vpn | Túneles VPN | Tunnel state and key renewal |

## How widgets move

- They float: any position, overlapping allowed, a click brings one to the front.
- Drag by the title or by any empty part of the body. Buttons, fields and the 3D view keep their own clicks.
- Resize from 4 sides and 4 corners. Smallest size 190 x 120 px.
- Within 10 px of a neighbour or an edge, the edges line up.
- Pointer at the left or right edge = half, in a corner = quarter, at the top = full. Dragging it away gives back the earlier size.
- Dropped on an empty gap, a widget fills the gap, if the gap is at most 3.2 times its area. A preview shows where it will land.
- Dragging from Inicio places it on the desktop or in a dashboard window. A click adds it to the largest gap.
- Positions are stored as fractions of the area, so a layout fits every screen size.
- Keyboard: arrows move a focused title, Shift and arrows resize it. Removing has Undo.
- Up to 600 px wide: one column, no dragging, tap to add. From 601 px on, dragging always works.

## Dashboards and apps on another screen

- The Dashboard app is a window that holds widgets. Up to 6 dashboards, each with its own layout.
- Widgets can be dragged from Inicio or the desktop into it, and back out.
- "Abrir en otra pantalla" opens that dashboard alone, with a small bar: Inicio, name, alerts, full screen, clock.
- Every app window has the same button in its title bar. It opens that app alone in a new tab, without the desktop, and the window on the main screen is minimised. A second app opened there appears as a window above it.
- A green dot in the dock marks what is open on another screen.
- An approval asked for on one screen can be given on the other.
- The main screen shows which dashboards are open elsewhere and still controls them. Layout, alerts, decisions and language stay the same on all screens.
- In the prototype this sync works only between tabs of one browser (localStorage). In the product it goes through the server.

## Landing page

The globe with country borders, nodes and flows; drag to turn; zoom with the buttons, the wheel or two fingers; one button to enter. The globe does not appear on the dashboard.

## Console

A command line to one server, used during an incident. Green commands only read. Orange commands (isolate, kill...) change the server, need L3 approval and are logged. In the prototype every answer is simulated. The product cannot run commands on servers yet, so there the console appears only in demo mode, clearly labelled.

## Files

`data.js` sample data and layouts; `apps.js` contents of widgets and apps; `os.js` desktop, windows, dragging, screens; `scene.js` the two 3D views; `os.css` style; `world.json` country borders.

Not tested: a real phone, touch dragging, Firefox and Safari, two physical monitors.
