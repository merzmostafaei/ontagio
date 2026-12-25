# Ontagio — Design & Build Prompt

> Hand this to a designer or an AI to (re)build the full product. It covers **what to design (every section)** and **how the app must work (flows & logic)**.
> **UI language: ship in English + Spanish (EN/ES) with a toggle.** Default ES for the Spain/EU market.

---

## 1. What Ontagio is
A dark **SOC + GDPR/AEPD compliance console** for companies that build products **with AI**. It ingests logs (via Wazuh forwarders/agents over VPN), detects threats, and turns incidents into tracked tickets and AEPD/DORA-ready reports. Positioning: *"Stripe/Sentry for security + compliance, with the trust‑feel of Vanta."*

Relationship to other pieces:
- **Sawron** = the internal Wazuh-based detection engine (the name is internal; customers only ever see **Ontagio**).
- **Ximeron** = the user's own AI‑phone product; Ontagio is also used to secure Ximeron + Ximeron Lab.

## 2. Users / personas
- **Cliente (customer):** sees only their own org — Dashboard, Agents, VPN, Incidents, Tickets, Guide/AI, Settings.
- **Ontagio staff (internal):** Operador (multi‑client support console). **Admin/Operador are a SEPARATE internal app** — a customer must never see them in their own sidebar.

## 3. Design system
- **Mood:** dark SOC. Calm, precise, trustworthy — not "hacker".
- **Tokens:** `--bg:#06090e` · `--panel:#0c1116` · `--teal:#35e0c0` (primary) · `--cyan:#4fd0ff` · `--alert:#f7913a` · text `#e8eef0`, muted `#8aa0a6`.
- **Type:** Inter/system for UI; JetBrains Mono for numbers, code, logs, terminals.
- **Radius** 12–14px, 1px hairline borders, soft shadows. Generous spacing.
- **Charts/graph:** teal/cyan on dark; red/orange only for alerts.

## 4. Global layout
- Left **sidebar** (two groups: *Cliente*, *Ontagio*), collapsible on mobile (burger).
- **Topbar:** section title + subtitle, status pill ("Operativo"), **EN/ES toggle**, account.
- **Content** scrolls; the Dashboard is a customizable widget board (see §5).
- **This is a full‑screen / browser‑tab product.** A dense SOC console will feel cramped in a half‑width preview pane — design and test at full width.

## 5. Dashboard (customizable widget board — Grafana / VS Code feel)
A **GridStack** board the user arranges themselves:
- Each widget: **drag** (handle), **resize** (corner/edge handles, hover‑only), **maximize** (full view then shrink), **export**, **remove**. **Add** more widgets; empty space reflows (Windows‑snap feel).
- **Two modes:** *Mosaico* (tiling, auto‑compacts up) and *Libre* (free placement + overlap).
- **Presets:** Triage / Incidente / Ejecutiva. **Layout auto‑saves** (per user).
- **Responsive:** 12 cols wide → 6 cols medium → **1 col stacked** on narrow. Never crush widgets.
- **Export:** per‑widget CSV + whole‑panel PDF.

**Core widgets**
1. **Red / mapa (3D):** two views — *Mundo* (globe with real country borders + worldwide nodes, "network watched worldwide") and *Red interna* (BloodHound‑style 3D graph of the client's server: nodes = services, **each branch = a watched log flow**). Rotate, zoom (buttons + pinch). States: *Estado* (healthy) / *Incidente* (highlights the compromised path in red). **The globe must fill its widget**, not sit small at the top.
2. **Métricas:** Security Score, threats blocked, nodes watched, active incidents.
3. **Amenazas / AEPD:** threat radar + AEPD 72h countdown on open breaches.
4. **Análisis de datos:** sparklines/trends.
5. **Detección IA:** what the AI flagged.
6. **Tickets:** compact list (full board in its own section).
7. **Árbol de activos (CrowdStrike‑Falcon style):** expandable tree — drives / network / processes, with per‑node status dots.
8. **Informe · hallazgos:** per report, what was found (network/URL, drives, CPU, processes).

## 6. Sections (client)
- **Agentes:** download/install the Wazuh forwarder; OS tabs with copy‑ready install commands; agent status list.
- **Conexión VPN:** every forwarder enters over VPN. **Keys renew automatically.** Show tunnel status + next renewal. **The panel itself is reachable WITHOUT the VPN** (only log ingestion needs it) — state this clearly.
- **Incidentes · AEPD:** case list; each case shows the **AEPD/DORA 72h** clock, severity, whether it was deemed a *risk/breach*, and the generated report.
- **Tickets (Jira‑like, own tab — it gets busy):** board with stages **L1 → L2 → L3** and closed/risk status. Customer must see which stage a ticket is in, if it's closed, and if it was judged a breach.
- **Guía & IA:** how to start + **connect your own AI via MCP** (Ontagio exposes an MCP server); copy‑ready prompt to paste into the customer's AI.
- **Ajustes:** account, org, DPO contact (for AEPD), security.
- **Planes & alta:** pricing + sign‑up (see §9).

## 7. Sections (Ontagio internal — separate app)
- **Operador · soporte:** multi‑client support console. **AI handles L1 + L2 automatically; a human handles L3.**
- **(Admin)** platform administration — internal only, **not in the customer sidebar.**

## 8. Automation & response logic
- **L1/L2 = AI** (triage, enrichment, investigation). **L3 = human** — the human gate exists precisely because the AI can be wrong on critical/legal/irreversible actions.
- **RTR / SSH console** (respond on a host from the graph) must split commands:
  - **Read‑only (ps, ls, netstat, whoami, cpu…) → AI may run automatically (green).**
  - **State‑changing (isolate host, kill, delete, config change) → require L3 human approval before execution.**
- **RTR, L3 response, and backups cost money → gate them to higher plans**, not the Básico tier. Note: deep host access (RTR/backups) pushes toward EDR territory — more trust/liability; keep it opt‑in and audited.

## 9. Plans (logic)
- **Básico ~€5/mo:** monitoring + alerts, panel & map, self‑service, **no legal responsibility**.
- **AEPD/DORA (higher):** 72h breach module, incident reports, L3 human response, RTR, backups.
- AI cost note: a few €/mo covers the "see your security alerts" tier; AEPD/DORA work costs more (justifies tiers).

## 10. How the app works (end‑to‑end)
1. Customer signs up → picks a plan → **downloads the agent** and **connects the VPN** (keys auto‑renew).
2. Agents forward logs → Ontagio detects → events appear on the **3D map** (each branch = a flow) and **Métricas**.
3. A detection becomes an **Incident** → auto‑creates a **Ticket** → **AI does L1/L2** → if risky/legal, escalates to **L3 human**.
4. For AEPD/DORA plans, the **72h clock** starts and an **AEPD report** is generated; the customer sees stage, closed status, and risk/breach verdict.
5. Response via **RTR** (read‑only auto, destructive = human‑approved), fully audited.
6. Customer can connect **their own AI via MCP** to query/triage from their side.

## 11. Build notes
- Single self‑contained page is fine for the demo. Libraries from CDN (three.js, GridStack, jsPDF).
- For production, prefer a real `three-globe` build and server‑side layout persistence.
- Keep everything keyboard‑ and screen‑reader‑reasonable; strong color contrast on dark.
- **Ship EN + ES** (string table + toggle), ES default.
