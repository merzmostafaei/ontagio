# Stage 4: the owner's answers (2026-12-27). Worked into the plan on 2026-12-29

Kept word for word. The plan that follows them: [stage4-plan.md](stage4-plan.md). No stage 4 code before the yes.

---

The five fixes are approved. The stage 4 plan is not approved yet. My answers:

1. Yes, one "Sort" job for alerts and tickets.
2. Yes, leave out the backup and VPN jobs.
3. 5 USD per company per month is fine as a default. Make it editable per company, warn at 80%, and at 100% stop the agents but never the alerts. Say in the plan roughly how many alerts it covers.
4. Yes, fixed words only for type and reason. Show the original text to the person, clearly marked as untrusted, and count how often "other" appears.

Change the plan:
- Data in the EU: Claude's own API has no EU option, but Amazon Bedrock has EU inference profiles (for example eu.anthropic.claude-haiku-4-5 style IDs; Haiku 5.5 and Sonnet 5.5 have them). Check the current AWS docs, including whether Sonnet 5.6 has one, the price, and what data is retained or shared. Add Bedrock EU as a provider option behind the same adapter.
- Passing an alert up a level must be logged with its reason, be reversible by a person, and have a rate limit. An agent must never lower or close an alert.
- Split the work into small steps. Step 1 closes the type/reason gap and uses only the fake model. A real model comes last, with invented data only, after I approve it.

Update docs/stage4-plan.md, commit it, show me the full text of the plan here, and stop. Write no stage 4 code.
