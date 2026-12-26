# Prompt for Claude Code (run it in ~/ontagio)

This prompt replaces every earlier message about the soc-os design. It works in a resumed session and in a new one. Build the new Ontagio interface, "SOC OS", in the real product, following the approved design in `ontagio-soc-os-design-v5.zip` (in ~/Downloads). The heart of this design is the team of AI agents: read "Agents, the centre of the product" in DESIGN.md first. Work through the stages in order. Stop for me after stage 2, before stage 4, before stage 7, or when you need a decision only I can make. English is fine.

## Before you write code

1. Find out where things stand: read `docs/plan.md` and `docs/soc-os-plan.md` if they exist, then check git status, branches, the last commits, what is pushed, and leftover test containers or processes. Lose no uncommitted work. The code to start from is the tag phase-2.1; if it is missing, stop and tell me.
2. If the branch `soc-os` already has work, continue on it. Keep what still fits this design, change what does not, and do not start over. Otherwise create it from phase-2.1. If that work follows an earlier version of this design, only these things are new. Since version 3: panels that the user makes instead of four fixed desktops, and one language everywhere. Since version 4: Panel and Dashboard are one thing, called Panel, the Dashboard app is dropped, and the app Mis cosas is new (sections "Panels", "Mis cosas", "Language" and "Panels and apps on another screen" in DESIGN.md). If a Dashboard app was already built, turn its dashboards into panels without losing any layout. Finish or safely commit the current step, make these changes in the stages already built, then go on. A yes I already gave for a stage still counts; do not ask for it again.
3. Unpack the zip and put its contents in `design/soc-os/`, replacing an older version there. Read `DESIGN.md` completely, run the prototype (`python3 -m http.server 8900 --bind 127.0.0.1` inside `prototype/`, open http://localhost:8900/index.html#panel) and look at `screens/`.
4. Read `docs/todo.md`, `web/parts/README.md`, `server/ontagio/features.py`, `docs/agents.md`, the code of the existing agents and levels, the current dashboard code and `web/dev/check.mjs`.
5. Write or update `docs/soc-os-plan.md`: for every widget and app, which existing API or page feeds it, what is missing, and which stage builds it. Tell me in a few lines what was already done and what comes next, then start.

## Rules

- The prototype shows the look and the behaviour. It is not product code: its data is invented and it redraws whole parts with innerHTML. Reuse its ideas and its CSS, and fit them to the existing structure of `web/`. Do not add a framework or a build step that the project does not already have.
- Use real data from the existing API. Never copy the sample alerts, scores, prices or server names into the product. Build the widgets that have real data and fill the default desktop with them. Where data is partly there, plan the server work in the stage where the widget belongs. Where there is no real source (security score, threats blocked, AI detection percentages, processes, drives, CPU, files touched), leave the widget out of Inicio and the default desktops, and list it in docs/todo.md.
- The design changes the interface, not the permissions. Every action goes through the existing server checks. Keep these rules:
  - No alert is ever closed automatically. Serious alerts never appear in the bulk-close list, and closing one needs a written reason.
  - The analyst role sees no settings, keys or billing, not in the menu, in search, or by address.
  - Everything works without AI.
  - Agents only sort, group, explain and draft. They never close, delete, restore, block or run anything. L3 always keeps a person. An agent works only in a level where it passed the test. The server enforces all of this, not only the screen.
  - The console is only a simulation today. Show it, and any other simulated response action, only in demo mode, with a clear label that no command reaches a server. Hide it in real use. Real commands are separate later work.
  - The customer interface never shows the staff app.
- Treat everything that comes from logs, agents or users as text, never as HTML.
- Serve three.js, the fonts and world.json from our own server, not from a CDN, and keep the current Content-Security-Policy as strict as it is. Record their licences.
- Spanish is the default, English is the second language. Never mix them. A switch changes every text at once, including settings, error messages, server messages, e-mails, dates, tooltips and screen-reader labels, and it is saved per user. All texts come from one place with both languages; the server returns message codes or both languages, not finished text in one of them. A test fails when a key lacks a language, and the browser check opens every app, menu and message in both languages, also after switching while they are open. A model answer is asked for in the user's language; answers already given are kept as they are and marked with their language. Everything also works with the keyboard, and on a phone the widgets are stacked in one column.
- Every feature and setting that exists today must still be reachable. Keep the old dashboard behind a setting until stage 6 is accepted.
- The Expertos / external L3 idea is not part of this work.

## Stages

1. **Shell.** Desktop, the quiet bottom bar, Inicio with its two sections, shortcuts, pins, panel tabs, app windows, account menu. The existing pages open inside the windows. Give every app its own address now, so that stage 5 needs no rework.
2. **Floating widgets.** Move, resize from 8 directions, bring to front, snap, fill an empty gap, drag from Inicio, remove with undo. Build the Equipo app and the widgets Equipo de agentes and Trabajo de los agentes on what the product already has: one owner per level L1, L2, L3 (user, colleague or one agent), the two ready agents, their test and the cost cap. Show several agents per level only when stage 4 makes it real. Save panels (name, order, widgets, shortcuts) and pins per user on the server, and convert layouts people already saved: the present dashboard becomes "Panel", and any other saved layout that a user changed becomes a panel with its name. Panel names are untrusted text with a length limit. The last panel cannot be deleted, also not through the API. Build the app Mis cosas with the sections Paneles and Papelera: closing keeps a panel, deleting moves it to the bin for 30 days, and a scheduled job on the server then removes it. The bin is per user and holds layouts only. Leave out the section Agentes until stage 4 and sharing until stage 5; show no button that does nothing yet. **Stop here and wait for my yes.**
3. **Search, Red interna and landing page.** Search as in DESIGN.md: server-side, no AI, filtered by role and organisation, with limits on request rate and number of results. The node graph drawn from the company's real services and flows. The globe only on the landing page. Keep the sign-in and sign-up flow unchanged.
4. **Agent team on the server.** This is new server work. First show me a short plan with the data model, the migration of the present assignments, the cost and the security risks, and wait for my yes. Then:
   - Several agents and people per level, extra posts beside L1 to L3 that the customer can add, rename and remove, and moving an agent between them by dragging or from its menu, with undo.
   - Each agent has one job from a fixed list on the server, and a list of services. The server gives it only the data of those services and only the functions of that job. Start with alerts, tickets and investigation. Add AEPD drafts, backups and VPN only where the product has real data for them; otherwise leave the job out and list it in docs/todo.md.
   - Attaching an agent to a widget or app changes only where its order and reasons are shown. It never gives it more data or rights.
   - Customers create their own agents from a fixed job: name, services, and a short note. The note is untrusted text with a length limit. It cannot change the job, the output format, the permissions or the limits. Agents from the GitHub catalogue still need approval by the Ontagio team.
   - Only allowed roles can create, move, test or remove agents. An analyst sees the team but cannot change it.
   - Each item is handled once per job, even if two agents cover the same service. Warn about the overlap. One monthly cap covers all agents; when it is reached, work goes to people.
   - A test counts for one level. If the job, the services, the note or the model changes, the agent must be tested again. Error, doubt, delay or the cap hands the item to a person.
   - Every order shows its reason and the agent's name. Record moves, tests, proposals and human decisions in the audit log.
   - Add the section Agentes to Mis cosas: the agents this customer made, duplicate, and the bin. A deleted agent stops working at once. A restored one must be tested again if its level, job, services, note or model changed. Records in the audit log stay.
   - Then add the Agentes section in Inicio and dragging agents onto widgets and windows.
5. **Everything on other screens.** "Abrir en otra pantalla" on every panel and every app window. A panel can be shared with a colleague of the same organisation, read only: this shares the layout, never data, and the server filters every widget by the role of the person who looks. The owner can stop sharing at any time. Each screen needs the same signed-in session, checks the same role, and closes its data when the person signs out. Changes appear on the other screens within about 2 seconds, also on another computer of the same user, so the server is the source of truth. Use BroadcastChannel only to make it faster in one browser.
6. **Finish.** Remove dead code, update the README and guides, check speed with many alerts, and check accessibility.
7. **Floating assistant.** First show me a short plan with the security risks and wait for my yes. Until then, leave the button and the Asistente app out. The model and cost settings live in Equipo, tab Modelo y gasto, from stage 2. Then:
   - It only reads. It never closes an alert, changes anything or runs a command.
   - It gets data only through fixed, limited search functions on the server, never free SQL. Each one checks role and organisation.
   - Answers link to the real records used and say which time range was searched. If nothing is found or the data is not collected, it says so and never guesses.
   - Text in logs and alerts is untrusted; instructions inside it are never followed. Model output is shown as text, never as HTML.
   - Use the existing model connection, consent and monthly cap. Send only the minimum data, hide secrets, and tell the user when data goes to an outside model. Record questions and cost in the audit log.
   - The button floats above settings, can be moved and removed, and comes back from Inicio. Save this per user.
   - The tab Modelo y gasto is only for allowed roles.

## Tests and Git

- For every stage, add automatic tests and extend `web/dev/check.mjs`. Test the drag and resize with a real mouse in the browser at 1440, 1100, 760 and 390 pixels wide. The 760 width matters: a narrow browser window must still drag and resize. From stage 5 on, test with two windows open at once. Also test roles, separation between organisations, keyboard use, and for stages 4 and 7 prompt injection through log text and through the customer note, an agent asking for a service that is not its own, the cost cap and AI turned off, all with a fake model.
- Look at the screenshots yourself and compare them with `screens/`.
- After each stage: run the full test suite, the browser check and `./secrets-check.sh`, then commit and push the branch `soc-os`. Update docs/plan.md. Never force-push, and never commit secrets, dumps or .env files.
- Do not merge into main, tag, install or deploy without my yes.
- Do not connect a real AI model and do not send real e-mails.

## Report

After each stage, tell me in simple words: what works, what you did not test, and how I can try it with `./run.sh demo`.
