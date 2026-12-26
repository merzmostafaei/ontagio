# SOC OS: the new interface

Design: `design/soc-os/` (DESIGN.md, prototype, screens). Order: the owner's `PROMPT.md` of 2026-12-26 and the answers after it. Branch: `soc-os`, from `phase-2.1`.

## Decisions of the owner

- The console is a simulation. It and every other simulated response action are shown only in demo mode. Real commands: later, separate work (todo.md).
- Widgets: only those with real data, and they fill the first desktop. Partly there: server work in the stage of the widget. No source: left out and listed.
- Every app has its own address from stage 1; opening it alone on another screen with live sync is stage 4.
- Never invent a number. Push after each stage. Stop after stage 2.

## How it is built

No framework, no build step. `web/os/desk.js` (desktop, bar, Start, windows), `web/os/widgets.js` (floating widgets and their contents), `web/os/os.css`.
The pages of the old dashboard are the contents of the windows, unchanged: `app.js` renders them for both. The old dashboard stays: Ajustes, "Interfaz clásica"
(kept per browser; no new setting on the server, so going back to an earlier release stays possible).

Addresses: `/#tickets` opens the desktop with that window; `/#pantalla-tickets` shows that app alone. Both need the session and pass the same role check.

## Apps

| App | Address | Feeds it | Missing | Stage |
|---|---|---|---|---|
| Dashboard | dashboard | the widgets | several dashboards, saved per user | 4 |
| Alertas | alerts | open tickets of `/api/state` | — | 1 |
| Tickets | tickets | the tickets page | — | 1 |
| Incidentes | incidents | the incidents page | — | 1 |
| Equipos | hosts | the services page | — | 1 |
| VPN | vpn | the VPN page | — | 1 |
| Consola (demo only) | console | the response simulation | real commands (later) | 1 |
| IA | ai | the agents page | — | 1 |
| Guía | guide | the guide page | — | 1 |
| SOC | soc | the SOC page | — | 1 |
| Ajustes, Plan, Personas, Mis dispositivos | settings, plans, people, devices | their pages | — | 1 |
| Mi cuenta | account | password and second step, for who has no Ajustes | — | 1 |

An analyst sees no Ajustes, Plan, Personas or IA (keys), no MCP keys and no activity log, not in the menu, in the search or by address.

## Widgets

| Widget | Source | Stage |
|---|---|---|
| Alertas graves, Tickets, Plazo AEPD, Amenazas / AEPD | tickets and cases | 2 |
| Mesa SOC, Listas para cerrar | `state.soc` | 2 |
| Gasto de IA | `state.runner` / `state.catalog` (real runs only) | 2 |
| Túneles VPN | `state.services` | 2 |
| Análisis de datos (events per hour), Flujo de logs (recognised fields, never raw lines) | `state.hours`, `state.events` | 2 |
| Métricas | suspicious events, services, open cases, Ontagio's score by rules | 2 |
| Árbol de activos | what the agents report: services, ports, disks | 2 |
| Informe · hallazgos | facts of the most urgent ticket | 2 |
| Nota | new, kept with the layout of the user | 2 |
| Red interna | services and event flows of each server | 3 |

## Left out, because there is no real source

"Amenazas bloqueadas" (Ontagio blocks nothing), "Detección IA" with confidence percentages (there is no detector that gives one), processes, CPU peaks and files
touched in the findings (the agent does not collect them). Listed in todo.md.

## Stages

| Stage | Content | State |
|---|---|---|
| 1 | Desktop, bottom bar, Start with search, windows, addresses | done |
| 2 | Floating widgets, saved per user, old layouts converted. **Stop for the owner.** | |
| 3 | Red interna widget, landing page with the globe | |
| 4 | Dashboard app, everything on other screens, synced by the server | |
| 5 | Remove dead code, guides, speed with many alerts, accessibility | |
