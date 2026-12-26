# Ontagio SOC OS: design notes, version 5

This version replaces every earlier design. The desktop is built around a team of AI agents. New since version 3: the user makes the panels, like sheets in a workbook, and one language is used everywhere. New since version 4: Panel and Dashboard are one thing, called Panel; the Dashboard app is gone; the app "Mis cosas" holds what the user made.

Ontagio looks and behaves like a small operating system inside the browser: a desktop with floating widgets, a Start menu, a dock, and windows. `prototype/` is clickable; all of its data is invented.

Run it: `cd prototype && python3 -m http.server 8900 --bind 127.0.0.1`, then open http://localhost:8900/. Opening index.html as a file does not load the map. The prototype takes three.js and its fonts from the internet.

| Address | Shows |
|---|---|
| `index.html` | Landing page with the globe |
| `index.html#panel` | The desktop |
| `index.html#pantalla-1` | Panel 1 alone, filling another screen |
| `index.html#pantalla-console` | One app filling another screen; also alerts, tickets, incidents, hosts, vpn, team, mine, guide, settings, plans |

## Look

Colours: background `#06090e`, panel `#0b1218`, line `#1c2a34`, text `#e9f1f4`, muted `#9aaab5`, teal `#35e0c0` (main), cyan `#4fd0ff`, orange `#f7913a` (warning), red `#ff6f66` (serious only). Space Grotesk for text, JetBrains Mono for numbers, logs and commands. Dark theme only. The exact values are in `os.css`; where a rule appears twice, the later one is the design.

## One rule: apps, widgets and system buttons never look alike

- **App** = a place to work. A coloured icon that opens a window (Alertas, Tickets, VPN...).
- **Widget** = something you see at a glance. A live card on the desktop, never an icon. Clicking its title opens its app. Its other buttons appear on hover or focus.
- **System** = always there: Inicio, serious alerts, settings, account.

- **Agent** = a worker with one job. A small robot icon, coloured by job. It is dragged onto a level of the team, a widget or an app.

## Agents, the centre of the product

The first thing on the desktop is the team and its work, not a wall of numbers.

- **An agent has:** a name, one job, the services (devices) it watches, an optional note from the customer, a level in the team, and the places where it helps.
- **Jobs:** sort alerts, sort tickets, investigate, prepare AEPD drafts, watch backups, watch VPN tunnels. Each job fits only some widgets and apps (`JOBS` in `data.js`); a wrong place is refused with a short reason.
- **What it does:** puts items in order, groups them and says why, only for its own services. It proposes; a person confirms. It never closes an alert.
- **An agent works only when** AI is on, it has a level, and it passed the test in that level. Moved to a new level it shows "Sin probar aquí" until it is tested there. Moving it back keeps the earlier test.
- **Two agents with the same job on the same device:** a warning that the customer pays twice.
- **When an agent is unsure or fails**, the work goes to the person of that level, or to the next level that has one.

### App Equipo

- Tab Puestos: rows L1, L2, L3 and more posts such as Copias de seguridad. The customer can add, rename and remove posts; L1 to L3 are fixed. Each row holds any number of agents and people. A column of available agents and people stands beside it.
- Drag a card to another row, or back to the available column. Every card also has a menu that does the same without dragging. Every move can be undone.
- L3 always keeps at least one person. Removing the last one is refused.
- "+" in a row or "Crear agente" opens a form: name, job, services, note. A new agent starts untested; "Probar" shows it sample cases.
- Tab Modelo y gasto: AI on or off, model, spend against the monthly cap.

### On the desktop

- Widget Equipo de agentes: the same rows, live, also draggable. Widget Trabajo de los agentes: what the agents propose, first things first, each with Ver or Cerrar (Cerrar is the person's confirmation, only for low alerts, with undo).
- Widgets and app windows show the icons of the agents that help there. A click opens the agent.
- Inicio has a section Agentes; its cards drag onto the desktop, a widget or a window.
- With AI off, the same lists stay, sorted by severity, and everything goes to people.

## Floating assistant

- A round button above settings, over the desktop. A click opens a small chat panel beside it, not a window. It can be dragged anywhere on the desktop.
- The x on it removes it. Opening "Asistente" in Inicio brings it back.
- Read only. It answers about logs, alerts, devices and what the agents did, shows the records it used as buttons, and says which time range was searched. If the data is not collected, it says so. Asked to close or isolate something, it refuses and points to the alert.
- In the prototype its answers and the agents' work are fixed samples; no model is called.

## Screen parts

- **Bottom bar.** Left: Inicio and the panel tabs. Middle: only open apps and apps the user pinned; nothing is pinned by default, so it starts empty. Right: the serious alerts counter (cannot be removed), settings, account. Dropping an app on the bar pins it; right click pins, unpins, or adds a shortcut to the desktop.
- **Desktop.** Fixed, never scrolls. Search bar at the top centre. Widgets float. App shortcuts sit on a grid of 92 px cells and can be moved. The user can have several panels (desktops), see "Panels".
- **Panels.** The one place for widgets and shortcuts. Tabs beside Inicio, like the sheets of a workbook. There is one at the start, "Panel". The fixed desktops and the Dashboard app no longer exist. There is one Inicio, on the main screen, for all panels.
  - "+" makes an empty panel and lets the user type its name at once. A double click, F2, or the menu renames it. Enter or a click elsewhere saves, Esc cancels, an empty name keeps the old one. At most 24 characters.
  - The menu (arrow on the current tab, or right click): open on another screen, rename, duplicate, share, close, move to the bin.
  - Close only takes the tab away; the panel stays in Mis cosas. The last open tab cannot be closed and the last panel cannot be deleted.
  - Deleting moves the layout to the bin, with undo. It never deletes alerts, tickets or agents.
  - Each panel has its own widgets and shortcuts. Agents, alerts and pins are the same in all of them. "Restaurar panel" exists only for the ready one.
  - Alt+Shift+1 to 9 switches between tabs, and search finds panels by name, closed ones too. At most 20 panels; many tabs scroll.
  - Up to 860 px wide, only the current tab shows; its menu holds the others and "Nuevo panel".
- **Mis cosas.** The app for everything the user made, like a file manager. A new kind of thing becomes a section here, not another app.
  - Paneles: a card with a small picture of the layout, the name, and whether it is in the bar, closed, on another screen or shared. A click opens it; the three dots hold the same menu as the tab.
  - Agentes: only the agents this customer made. Open, duplicate (the copy has no post and is untested), move to the bin. Their place in the team is changed in Equipo.
  - Papelera: deleted panels and agents, 30 days, restore or delete for good. Deleting for good and emptying the bin ask once more. An agent whose post no longer exists comes back without a post.
  - Later, not now: saved searches and report templates.
- **Language.** Spanish or English, switched in settings, Inicio or the account menu. A switch changes everything on screen at once: apps, menus, tooltips, labels for screen readers, messages, charts, the log, console output, and default names. In the prototype the sample answers of the assistant change too; in the product an answer already given stays as it was, marked with its language. Only names (Ontagio, Panel, VPN, Tickets, Widgets), technical text (commands, addresses, device names) and what a person typed stay as they are.
- **Search.** Click or Ctrl+K; opens above windows. Finds apps, alerts, tickets, cases, devices, addresses and widgets while typing, apps first, grouped. Other common names and small typing mistakes also match. Arrows, Enter, Esc. No AI.
- **Inicio.** The same search on top. Section Apps: icons with names. Section Agentes: the agents. Section Widgets: small live previews. Drag a widget out: it becomes a live card. Drag an app to the desktop: a shortcut; to the bar: a pin. A click opens an app or adds a widget. Bottom row: show desktop, restore, language, clock (opens the activity log).
- **Windows.** Move by the title bar, resize from 8 directions, side = half, top = full, double-click the title = full. Minimise to the bar.
- **Account.** Sign up or switch user, plan, language, activity log, lock.
- **First sign-in.** A ready desktop with the team, the work of the agents, Red interna, tickets and serious alerts, three shortcuts (Equipo, Alertas, Equipos), and a short hint pointing at Inicio.

## Widgets

| Id | Name | Shows |
|---|---|---|
| squad | Equipo de agentes | The levels with their agents and people |
| feed | Trabajo de los agentes | What the agents propose, in order |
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
| ai | IA | On or off, which levels use an agent, spend against the cap |
| vpn | Túneles VPN | Tunnel state and key renewal |

## How widgets move

- They float: any position, overlapping allowed, a click brings one to the front.
- The widget area starts below the search bar.
- Drag by the title or by any empty part of the body. Buttons, fields and the 3D view keep their own clicks.
- Resize from 4 sides and 4 corners. Smallest size 190 x 120 px.
- Within 10 px of a neighbour or an edge, the edges line up.
- Pointer at the left or right edge = half, in a corner = quarter, at the top = full. Dragging it away gives back the earlier size.
- Dropped on an empty gap, a widget fills the gap, if the gap is at most 3.2 times its area. A preview shows where it will land.
- Dragging from Inicio places it on the panel. A click adds it to the largest gap.
- Positions are stored as fractions of the area, so a layout fits every screen size.
- Keyboard: arrows move a focused title, Shift and arrows resize it. Removing has Undo.
- Up to 600 px wide: one column, no dragging, tap to add. From 601 px on, dragging always works.

## Panels and apps on another screen

- "Abrir en otra pantalla", in the menu of a panel, opens that panel alone, with a small bar: name, alerts, full screen, clock. No Inicio and no tabs there. Its widgets can be moved and resized there too; widgets are added on the main screen and appear by themselves.
- Every app window has the same button in its title bar. It opens that app alone in a new tab, without the desktop, and the window on the main screen is minimised. A second app opened there appears as a window above it.
- A green dot in the bar marks what is open on another screen.
- An approval asked for on one screen can be given on the other.
- The main screen can show and change the same panel at the same time. Closing its tab does not touch the other screen; deleting it empties the other screen, with a message. Layout, names, alerts, decisions and language stay the same on all screens.
- In the prototype this sync works only between tabs of one browser (localStorage). In the product it goes through the server.

## Landing page

The globe with country borders, nodes and flows; drag to turn; zoom with the buttons, the wheel or two fingers; one button to enter. The globe does not appear on the panels.

## Console

A command line to one server, used during an incident. Green commands only read. Orange commands (isolate, kill...) change the server, need L3 approval and are logged. In the prototype every answer is simulated. The product cannot run commands on servers yet, so there the console appears only in demo mode, clearly labelled.

## Files

`data.js` sample data and layouts; `apps.js` contents of widgets and apps; `os.js` desktop, windows, dragging, screens; `scene.js` the two 3D views; `os.css` style; `world.json` country borders.

Tested in Chromium with a mouse at 1440, 1100 and 760 pixels. Not tested: a real phone, touch dragging, Firefox and Safari, two physical monitors.
