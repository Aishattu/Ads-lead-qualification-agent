# Ads Lead Qualification Agent

## The problem

**PipelinePilot** sells AI call coaching to B2B sales teams and runs paid ads on LinkedIn and Meta.
Leads come in through a landing page form for each channel. Without a qualification step, three things go wrong:

- **Good leads wait.** Someone has to look up each company by hand before an SDR calls, so hot leads go cold.
- **Every lead looks the same.** A VP of Sales at a 400 person SaaS company and a local bakery owner land in the same list.
- **Nobody knows which ad is working.** The team can count leads per channel, but not how many of them are the right fit.

## The solution

An AI agent that qualifies every ad lead within seconds of the form being submitted.
HubSpot sends it the lead, it researches the company on the web, picks a tier and a fit score,
and writes them back to the contact. HubSpot then assigns the right SDR, and the team gets a Slack alert.

| Problem | What the agent does |
|---|---|
| Good leads wait | Form to SDR assigned in under 1 minute, with the research already done |
| Every lead looks the same | Each lead gets a tier (A, B, C or Not Qualified), a fit score from 0 to 100%, and the reason, saved as a note on the contact |
| Nobody knows which ad is working | Every Monday the manager gets a Slack DM: leads per channel, how many match the ICP, and the average fit score |

## How it works

1. **The lead fills in the form.** A hidden field records which ad they came from (LinkedIn or Meta).
2. **HubSpot sends the lead to the agent.** The HubSpot workflow starts on form submission, and its first step is **Send a webhook** to the agent on Render (`app/main.py`). The agent replies "received" right away.
3. **Claude researches the company** (`app/agent.py`): industry, size, country, sales team and the person's role, using web search.
4. **Fixed rules pick the tier** (`app/tiering.py`). The AI finds the facts, plain code applies the rules, so the same facts always give the same tier.
5. **Results go back to HubSpot** (`app/hubspot.py`): tier, fit score and source on the contact, plus a note with the details and the reason.
6. **The SDR team gets a Slack alert** (`app/slack.py`) with the tier, fit score and reason. No one is tagged, because HubSpot decides the owner.
7. **The HubSpot workflow routes the lead.** It waits until the tier is saved, then branches on it.

![How the Ads Lead Qualification Agent works](docs/how-it-works.svg)

## Tiers

A company **fits the ICP** if it is B2B in SaaS, tech or B2B services, has 100 to 2,000 employees,
is based in the US, Canada or UK, and has a sales team of 10+. All of this is editable in `icp.yaml`.

| Tier | Rule | HubSpot workflow |
|---|---|---|
| Tier A | Fits the ICP + decision maker + starting within 3 months | Senior SDR |
| Tier B | Fits the ICP, but not a decision maker or just researching | Round robin across the SDRs |
| Tier C | Partial fit | Round robin across the SDRs |
| Not Qualified | B2C, student, competitor, spam, or outside the target countries | Nurture sequence |

The **fit score** adds up the checks that pass: industry 20, company size 20, decision maker 20,
country 15, sales team 15, timeline 10. Not Qualified leads score 0%.

## Built to hold up

- **HubSpot never waits on the AI.** The webhook replies instantly and the research runs in the background, so the HubSpot step never times out.
- **Updates the right contact.** HubSpot sends the contact's Record ID, so the agent updates that exact record instead of searching for it.
- **Hard time limit.** Research stops after 4 minutes. If it doesn't finish, the Slack alert says "research incomplete" so an SDR checks the lead.
- **Fails loudly.** If a lead can't be qualified, the SDR channel gets a warning with the error, so no lead disappears quietly.
- **Rules you can audit.** The tier comes from code, not from the AI's opinion. Changing the ICP means editing `icp.yaml`, not a prompt.
- **Protected webhook.** Requests without the secret key are rejected.

## Setup

**HubSpot**
1. Create three contact properties: `lead_qualification` (dropdown: Tier A, Tier B, Tier C, Disqualified),
   `ad_source` (single-line text) and `lead_fit_score` (number). Map each form's hidden `source` field to `ad_source`.
2. Create a Service Key (Settings > Integrations > Service Keys) with `crm.objects.contacts.read` and `crm.objects.contacts.write`.
3. Build the workflow: **Form submitted → Send a webhook → Delay until Lead qualification is known (max 5 min) → branch on Lead qualification**.
   In **Send a webhook**, use POST and the agent's URL, and send these keys: `contact_id` (Record ID), `email`, `firstname`, `lastname`,
   `jobtitle`, `company`, `website`, `ad_source`, `sales_team_size`, `start_timeline`.

**Slack**
1. Create a Slack app with the bot scope `chat:write`, install it, and copy the `xoxb-` token.
2. Invite the app to the SDR channel. Copy the channel ID and the manager's member ID.

**Render**
1. Render > New > Blueprint > pick this repo (`render.yaml`).
2. Fill in the environment variables. The webhook URL is `https://<service>.onrender.com/webhook?key=<WEBHOOK_SECRET>`.

**Weekly report**
Schedule `python -m app.weekly_report` for Monday mornings. Add `--dry-run` to preview it without sending.

## Files

| File | Purpose |
|---|---|
| `icp.yaml` | The ICP, decision maker titles, competitors, score weights and which tiers go to Slack |
| `app/main.py` | The webhook HubSpot calls (`POST /webhook?key=...`) |
| `app/agent.py` | Claude research and fact extraction, within the time limit |
| `app/tiering.py` | The tier rules and the fit score |
| `app/hubspot.py` | Updates the contact, adds the note, reads leads for the report |
| `app/slack.py` | The SDR alert and the note text |
| `app/weekly_report.py` | The Monday report to the manager |
| `scripts/send_test_leads.py` | 16 test leads covering every tier and both channels |
| `render.yaml` | Render deployment |
| `docs/how-it-works.svg` | Diagram of the whole flow |
| `docs/workflow-animation.html` | Source of the animated walkthrough |
| `.env.example` | Template for the keys (the real `.env` is never committed) |

## Watch it run

[**Watch it run**](https://claude.ai/artifact/BqrHxip4g4rvTwRgpV4anJ): an animated walkthrough of three example leads
(Tier A, Tier B and Not Qualified) going from the form to research, tiering, HubSpot, Slack, the routing
workflow and the Monday report.

## Built with

[Claude](https://www.anthropic.com/claude) (web search and web fetch tools) · [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python) · [FastAPI](https://fastapi.tiangolo.com) · [HubSpot Workflows](https://knowledge.hubspot.com/workflows) · [HubSpot CRM API](https://developers.hubspot.com/docs/api/crm/understanding-the-crm) · [Slack](https://api.slack.com) · [Render](https://render.com)
