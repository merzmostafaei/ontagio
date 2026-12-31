# What is missing, broken or untested

Most important first. "Untested" means: written, but never run in the real thing.

## Before real customers

1. **Untested: the kit on a real laptop.** Install, update, backup and restore ran in an Ubuntu 24.04 container, the install also in a Parrot OS 7.5 container (without Wazuh); also phase-1 to phase 2, back to phase-1 and forward again, without losing data. Closing the lid, real sleep, a real reboot and weeks of running did not.
2. **Untested: a real server on the internet, and a real Tailscale.** What ran, again with every test run (`server/tests/real_tunnel.py`, 2026-12-30): the kernel's real WireGuard between private networks on one computer, two routers with NAT, one code, an agent, a password attack that became a ticket, another address of the laptop and of the server, and which ports open from where. Never tried: a rented server with its provider's firewall, networks that block UDP, a real Tailscale account and its sign-in (a second WireGuard network stood in for it), a mobile network. The installer itself ran earlier in two Ubuntu 24.04 containers.
    After the laptop changes its network, the first events took about 20 seconds to arrive.
3. **Wazuh: half tested.** On 2026-12-30 the real manager and agent 4.14.12 ran in containers with our two configurations: sign-up, "file changed", "possible malicious program", stop and start came through (samples: `server/tests/wazuh-real.jsonl`). Not yet run: the same as installed on the laptop (root's Docker, its systemd units, the port inside the tunnel), and the Wazuh agents on macOS and Windows.
    Agents set up before 2026-12-31 look at files every 12 hours only and miss changes on a computer that is switched off in between: `sudo ontagio-agent update`, then `sudo ontagio-agent code` and connect again.
4. **Untested: Windows installer.** Only its syntax was read. Tasks, permissions, WireGuard and the event log were never run.
5. **Untested: macOS installer.** Never run.
6. **The disk of the laptop is not encrypted** (decided for now). Whoever holds the laptop can read the data.
7. **The nightly backup stays on the same disk** until its folder is changed to a USB disk (docs/laptop.md, part 7). The card in the settings says so.
    **Untested on a real laptop:** the card's time and button. The part that runs as root (`deploy/laptop/backups.py`) ran only with stand-ins for systemd.
8. **Nobody is told when the laptop itself is off.** Nothing outside watches it.
9. **E-mails stay on the laptop** (Mailpit). A real mail account is needed to reach a person who is not at the laptop.
10. **Untested: a real AI.** The agents ran only against an invented server on the same computer. Never tried: Claude's API with a real key, any local model (Ollama, LM Studio, vLLM), a connected Claude over MCP, the real GitHub API.
    The real `claude` program with the helper answered the invented alerts of "Probar" on 2026-12-30; real alerts not yet. Whether 60 seconds are enough on a slow laptop is unknown.
    How good the answers are is therefore unknown, also against logs that give orders to a real model. What the program and the database allow was tested.
11. (Payments: gone. Ontagio is free since 2026-12-30.) The old tables `billing_*` and the column `orgs.plan` are still in the database, unused; deleting them waits for the owner's yes.
12. **Legal texts** (privacy notice, contract as a processor, the AEPD form) need a lawyer.
    **Launch checklist, before the first real customer:** `catalog.second_approval` set to `true`, with two admins (approving an agent then needs a second person); DORA checked by a lawyer; a contract with the company that runs each model, and the basis for data that leaves the EU.

## Limits to know

13. **Most of the new rules need the service to write its own events** (agent/docs/events.md): expensive calls, leaked keys, exports, refunds… No log of a program we do not know says this. Until then the page shows "needs this log".
14. **"Active" for a rule fed by the service itself means that the program said it can send the event.** Ontagio cannot check that it really will.
15. **A device behind a home router is reached only with Tailscale on both sides**, or in the same network. Our tunnel then runs inside Tailscale; that combination was never tried with a real Tailscale account.
16. **"Sudden mass sending" and "sudden rise in AI usage" compare with the last seven days.** In the first week only the fixed limit (300 and 200 in ten minutes) counts.
17. The response console only simulates. Ontagio blocks nothing.
18. Prices of Claude are written in the program (read on 2026-12-26). If they change, the shown cost is wrong until an update: set a limit at the provider too.
19. The GitHub workflow that would try the macOS and Windows installers is not active: the access used for pushing may not add workflows, and private repositories have limited free minutes. It waits in `agent/docs/try-installers.yml`; its first line says how to switch it on.

## Smaller

20. Corrections from the last reviews of S2 and S11: see [plan.md](plan.md).
21. New alert types have a general title in e-mails; the full text is in the console.

## New interface (SOC OS, branch `soc-os`)

22. **Real commands on servers are not built.** The console and the response actions are a simulation, shown only in demo mode. Real commands need a new way for the
    agent to take orders, which is a large change of its safety: separate later work. Outside demo mode the server still accepts the simulated requests; only the page
    hides them.
23. **Left out of the design, no real source:** security score beyond the one by rules, threats blocked, AI detection percentages, processes, drives, CPU peaks and files touched in the findings.
24. **Left out of the design:** "Bloquear" (a lock screen without the password would protect nothing).
25. **Untested:** touch dragging of windows and widgets on a real tablet, a real phone, Firefox, Safari, two real monitors, the widgets with very many alerts, a PDF or PNG export of a very large panel, the CSV files in Microsoft Excel.
26. The classic dashboard and its library (gridstack) stay until stage 6 is accepted.
27. **Later:** scheduled panel reports by e-mail.
28. The e-mail alerts have their own language setting (Guide, alerts); a switch of the interface language does not change it.
29. The list of `reason` words (37) was written by hand. Words that a real service uses may be missing; they show as `other` with a count on the page of the service.
30. A few errors of the server that no page knows show their code after "It could not be done".
31. **Not built: alerts about backups** of the services (a backup that failed or did not come). For Ontagio's own backup on a laptop there is an alert; on a server (`deploy/server`) the operator gets an e-mail. Also not built: bad links (Ontagio collects no links) and vulnerabilities.
32. **Untested: the agents for compliance and the SOC manager with a real model.** They ran only against a stand-in.
33. **Look-ups: only Shodan InternetDB and the address registry are built** (docs/agents.md, Apps), never tried with a real model. InternetDB is free for non-commercial use only: before Ontagio is sold, get a paid plan or remove it. Not built: VirusTotal and AbuseIPDB (each needs a key), a page that a person adds, web search.
