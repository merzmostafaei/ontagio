# SOC OS: the new interface

Design: `design/soc-os/` (version 5: DESIGN.md, PROMPT.md, prototype, screens). It replaces every earlier message about this design.
One addition of the owner, not in the zip: export of a whole panel (below). Branch: `soc-os`, from `phase-2.1`.

## How it is built

No framework, no build step. `web/os/base.js` (icons, the list of apps), `web/os/panels.js` (panels and their tabs), `web/os/desk.js`
(bar, Inicio, search, shortcuts, windows), `web/os/os.css`; on the server `desk.py` (panels, bin, pins, language; migration 0021, parkable).
The pages of the old dashboard are the contents of the windows: `app.js` renders them for both. The old dashboard stays until stage 6 is
accepted (account menu, "Interfaz clásica").

Addresses: `/#tickets` opens the desktop with that window; `/#pantalla-tickets` shows that app alone. Both need the session and the same role check.

**Since 2026-12-30 Ontagio is in English only** (`web/lang.js`, `LANG` in `server/ontagio/texts.py`); there is no language switch any more.
Texts: every text is written as `L('español', 'english')`; `server/tests/test_words.py` fails when one of the two is missing. The server answers with codes, the page turns them into words.

## Apps

| App | Address | Fed by | Missing | Stage |
|---|---|---|---|---|
| Equipo | team | the SOC page (who does L1 to L3) and the agents page (model and cost) | the rows with cards and dragging (stage 2); job, services, note and limits (stage 4). Several agents and posts: postponed | 1, 2 |
| Alertas | alerts | open tickets of `/api/state` | — | 1 |
| Tickets, Incidentes, Equipos, VPN, Guía | tickets, incidents, hosts, vpn, guide | their pages | — | 1 |
| Mis cosas | mine | the panels of the person and the bin | section Agentes (stage 4, done), sharing (stage 5) | 2 |
| Consola (demo only) | console | the response simulation | real commands: separate later work | 1 |
| Ajustes, Plan, Personas, Mis dispositivos, Mi cuenta | settings, plans, people, devices, account | their pages | — | 1 |
| Asistente | — | — | left out until stage 7 | 7 |

An analyst sees no Ajustes, Plan or Personas, no model or keys in Equipo, no MCP keys and no activity log: not in Inicio, in the search or by address.

## Widgets

| Widget | Fed by | Stage |
|---|---|---|
| Equipo de agentes | `state.soc`, `state.catalog` | 2 |
| Trabajo de los agentes | answers of the agents (`state.catalog.runs`); without them the open alerts by severity | 2 |
| Alertas graves, Tickets, Plazo AEPD, Amenazas / AEPD | tickets and cases | 2 |
| Mesa SOC, Listas para cerrar, IA | `state.soc`, `state.catalog` | 2 |
| Túneles VPN | `state.services` | 2 |
| Métricas, Detección (reglas) | suspicious events, services, open cases, score by rules | 2 |
| Análisis de datos, Flujo de logs | `state.hours`, `state.events` (recognised fields, never raw lines) | 2 |
| Árbol de activos, Informe · hallazgos | what the agents report; facts of the most urgent ticket | 2 |
| Nota | new, kept with the panel | 2 |
| Red interna | services and event flows of each server | 3 |

Code: `web/os/widgets.js` (move, resize, snap), `wbody.js` (what is inside), `team.js`, `mine.js`. Positions are fractions of the free area. In a
narrow window the shortcuts are narrower, and their column is not filled by a dropped widget. "Cerrar" in a widget waits six seconds with an undo
before it asks the server, which has no "reopen"; it is offered only where the server allows closing without a reason.

Left out, no real source: "amenazas bloqueadas", AI detection percentages ("Detección IA" is replaced by the rule counts of today), processes, drives,
CPU peaks and files touched in the findings. Listed in todo.md.

## Search (stage 3)

Apps, panels and widgets are found by the page. Tickets, cases, devices and addresses are asked of the server (`POST /api/search`, `server/ontagio/search.py`):
a read-only transaction of the person's company, the same for every role that reads them on its pages, no AI and no free SQL. Limits: 80 characters, 8
results of each kind, 120 searches a person and minute, the newest 3000 tickets and 500 cases, addresses of the last 30 days. One typing mistake is
forgiven in words of 4 letters or more (two from 8), never in numbers or addresses. A ticket older than the list of the page is fetched when opened.

## Red interna (stage 3)

`web/os/netview.js` around the existing 3D view (`web/scene.js`): servers, their services and the flow of records of the last 24 hours. "Incidente"
greys the rest and draws, for each open serious alert, the address that it names and its way to the service. No path is guessed. Without WebGL the same
facts stand in a list. It is on the ready panel in the place of Análisis de datos; panels that people saved are not changed.

## First page (stage 3)

`web/os/landing.js`: the globe and one button, for a signed-out visitor of the bare address, once in a tab. An address into the console goes straight
to the sign-in, which is unchanged, as are signing out and an ended session. It is public: country outlines and unnamed moving lines only.

## Export of a whole panel (addition of the owner, built after stage 3)

- "Exportar" in the menu next to a panel's name and in Mis cosas, three choices: **PDF report**, **PNG picture**, **data**: a zip with one CSV per
  widget and a small file that explains columns, time range and filters.
- The person picks the time range. Rows cut by a limit are said so. No invented numbers.
- The data comes from the server with the same role and company checks as the screen, never with keys or passwords. The server makes the CSV and the
  masking; the PDF and the PNG are drawn from that same answer, so all three agree.
- "Hide personal data": IP addresses, user names and e-mails are masked in all three formats.
- CSV cells that begin like a formula (`=`, `+`, `-`, `@`, tab, return) are neutralised. Every export goes into the audit log. Size and rate limited.
- Tests: roles, separation between companies, masking, large panels, both languages.
- Scheduled reports by e-mail: only a note in todo.md.

As built (`server/ontagio/export.py`, `web/os/export.js`): ranges 24 h, 7, 30 and 90 days (events are kept 30); 5000 rows a widget, 8 MB, 10 exports a
person in 10 minutes. Lists of open alerts, the team, the assets and the tunnels are as they are now; the report says for each part which it is. The PDF
and the PNG are drawn reports of the same rows, not photographs of the screen; they show the first 40 and 25 rows of a widget and say so. With personal
data hidden, a note does not leave at all, and server names stay whole. The log keeps the panel's number, format, range, masking and row count.

With data hidden, the dialog, the PDF, the PNG and `AVISO.txt`/`NOTICE.txt` in the zip say that names in free text may remain. A range longer than
the events are kept is said in the dialog and in the report. The PDF uses DejaVu Sans from our server, with right-to-left order by bidi-js; Chinese,
Japanese, Korean and other scripts that the font does not have show as "?". CSV cells cannot run as formulas: checked with LibreOffice 26.2, formulas
on, separators comma, semicolon and tab. Microsoft Excel has not been tried.

## Stages

| Stage | Content | State |
|---|---|---|
| 1 | Desktop, bar, Inicio, search, shortcuts, pins, panel tabs, app windows, account menu, addresses | done |
| 2 | Floating widgets, Equipo, the two agent widgets, Mis cosas (Paneles, Papelera). **Stop for the owner.** | done, waits for the owner |
| 3 | Server search, Red interna, landing page with the globe. Then the panel export. | done, waits for the owner |
| 4 | Agent team on the server. **First a plan, and the owner's yes.** | steps 1 to 6 of [stage4-plan.md](stage4-plan.md) done with fake models; a real model waits for the owner |
| 5 | Everything on other screens, sharing a panel | |
| 6 | Remove dead code, guides, speed, accessibility | |
| 7 | Floating assistant. **First a plan, and the owner's yes.** | |
