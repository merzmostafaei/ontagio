# Prompt for Claude Code (run it in ~/ontagio)

Build the new Ontagio interface, "SOC OS", in the real product. The approved design is in the zip `ontagio-soc-os-design.zip`; I will tell you where it is if it is not in ~/Downloads. Talk to me in simple Persian. Work through the stages below in order. Stop for me only after stage 2, or when you need a decision only I can make.

## Before you write code

1. Check for uncommitted work, unfinished branches and running sessions in ~/ontagio. Lose nothing.
2. Check whether the branch `parrot` is already merged into main and tagged phase-2.1. If it is not, stop and ask me, because the design should start from that code.
3. Unpack the zip into `design/soc-os/`, on a new branch `soc-os`. Read `DESIGN.md` completely, then run the prototype (`python3 -m http.server 8900 --bind 127.0.0.1` inside `prototype/`, open http://localhost:8900/index.html#panel) and look at the pictures in `screens/`.
4. Read `docs/plan.md`, `docs/todo.md`, `web/parts/README.md`, `server/ontagio/features.py`, the current dashboard code and `web/dev/check.mjs`.
5. Write `docs/soc-os-plan.md`: for every widget and app in DESIGN.md, which existing API or page feeds it, what is missing, and which stage builds it. Then start stage 1.

## Rules

- The prototype shows the look and the behaviour. It is not product code: its data is invented and it redraws whole parts with innerHTML. Reuse its ideas and its CSS, and fit them to the existing structure of `web/`. Do not add a framework or a build step that the project does not already have.
- Use real data from the existing API. Never copy the sample alerts, scores, prices or server names into the product. If a widget has no real data source yet, show an honest empty state or leave the widget out of the menu, and list it in docs/todo.md.
- The design changes the interface, not the permissions. Every action goes through the existing server checks. Keep these rules:
  - No alert is ever closed automatically. Serious alerts never appear in the bulk-close list, and closing one needs a written reason.
  - The analyst role sees no settings, keys or billing, not in the menu, in search, or by address.
  - Everything works without AI.
  - The console is only a simulation today. Show it, and any other simulated response action, only in demo mode, with a clear label that no command reaches a server. Hide it in real use. Real commands are separate later work.
  - The customer interface never shows the staff app.
- Treat everything that comes from logs, agents or users as text, never as HTML.
- Serve three.js, the fonts and world.json from our own server, not from a CDN, and keep the current Content-Security-Policy as strict as it is. Record their licences.
- Spanish is the default, English is the second language. Everything also works with the keyboard, and on a phone the widgets are stacked in one column.
- Every feature and setting that exists today must still be reachable. Keep the old dashboard behind a setting until stage 5 is accepted.
- The Expertos / external L3 idea is not part of this work.

## Stages

1. **Shell.** Desktop, bottom bar (Inicio, the four desktops, app dock, alerts, language, settings, account, clock), Start menu with search, and app windows that move, resize from every side, snap, maximise and minimise. The existing pages open inside these windows.
2. **Floating widgets.** Move, resize from 8 directions, bring to front, snap to edges, fill an empty gap, drag from Inicio, remove with undo. Save the layout per user on the server, and convert layouts people already saved.
3. **Red interna and landing page.** The node graph as a widget with zoom, drawn from the company's real services and flows. The globe with zoom only on the landing page, never on the dashboard. First check what the current start and sign-in pages are, and keep the sign-in flow unchanged.
4. **Everything on other screens.** The Dashboard app, several dashboards, and "Abrir en otra pantalla" on dashboards and on every app window (Alertas, Tickets, Incidentes, Equipos, VPN, Consola in demo mode, IA, Guía, Ajustes, Plan). Each screen has its own address, needs the same signed-in session, and closes its data when the person signs out. An app opened this way checks the same role and permissions as in the main window; settings, keys and billing stay closed to analysts there too. Changes appear on the other screen within about 2 seconds, also on another computer of the same user, so the server is the source of truth. Use BroadcastChannel only to make it faster in one browser.
5. **Finish.** Remove dead code, update the README and guides, check speed with many alerts, and check accessibility.

## Tests and Git

- For every stage, add automatic tests and extend `web/dev/check.mjs`. Test the drag and resize with a real mouse in the browser at 1440, 1100, 760 and 390 pixels wide. The 760 width matters: a narrow browser window must still drag and resize. From stage 4 on, test with two windows open at once.
- Look at the screenshots yourself and compare them with `screens/`.
- After each stage: run the full test suite, the browser check and `./secrets-check.sh`, then commit and push the branch `soc-os`. Update docs/plan.md. Never force-push, and never commit secrets, dumps or .env files.
- Do not merge into main, tag, install or deploy without my yes.
- Do not connect a real AI model and do not send real e-mails.

## Report

After each stage, tell me in simple Persian: what works, what you did not test, and how I can try it with `./run.sh demo`. After stage 2, wait for my yes, so that I can try moving and resizing the widgets myself before you go on.
