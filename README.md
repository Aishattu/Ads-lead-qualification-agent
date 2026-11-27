# PipelinePilot Lead Qualification Agent

Inbound lead qualification for **PipelinePilot**, a B2B SaaS company selling AI call coaching to sales teams.
The goal: find out which paid channel (LinkedIn or Meta) brings the best leads, and get every good lead to an SDR within minutes.

Leads come from two landing page forms, one for LinkedIn ads and one for Meta ads.
Each submission goes to HubSpot (as usual) **and** to this agent. Within about 2 minutes the agent:

1. **Researches** the company on the web (Claude + web search), with a source for every fact
2. **Decides the tier** with fixed rules (`app/tiering.py`), so the same facts always give the same tier
3. **Writes the tier** onto the HubSpot contact (`lead_qualification`), so a **HubSpot workflow** assigns the SDR,
   and adds a **note** to the contact record with the details and the reason
4. **Posts the lead** in the SDR Slack channel, with the details and the reason

Every Monday the manager gets a Slack DM showing which channel brings more leads that match
the ICP: leads per channel, how many match the ICP, and the average fit score. This is pre-sale
qualification: it shows whether each ad is reaching the right audience, so the targeting and
wording can be adjusted.

## Tiers

The company **fits the ICP** if it is B2B in SaaS, tech or B2B services, has 100 to 2,000 employees,
is based in the US, Canada or UK, and has a sales team of 10+. (All editable in `icp.yaml`.)

| Tier | Rule | HubSpot workflow |
|---|---|---|
| Tier A | Fits ICP + decision maker + starting within 3 months | Senior SDR |
| Tier B | Fits ICP, but not a decision maker or just researching | Round robin, SDR 2 and SDR 3 |
| Tier C | Partial fit | Round robin, SDR 2 and SDR 3 |
| Disqualified | B2C, student, competitor, spam, outside target countries | Nurture sequence |

Every lead also gets a **fit score (0 to 100%)**: industry 20, company size 20, decision maker 20,
country 15, sales team 15, timeline 10 (weights in `icp.yaml`). Disqualified = 0%.
The tier decides who calls; the score shows how close the lead is to a perfect fit,
and the weekly report compares the average score per source.

Why split AI and rules: Claude finds the facts (what it's good at); plain code applies the rules
(predictable and auditable). Assignment lives in HubSpot so the sales team can change it without code.

## How it works

```
Landing page form (hidden field: source = linkedin / meta)
   ├──> HubSpot (native form) ── creates the contact
   └──> Agent webhook (Render)
           1. Claude researches the company and person on the web
           2. Rules in code decide the tier + fit score
           3. Writes tier, score and source to the HubSpot contact, adds a note
           4. Posts the lead in the SDR Slack channel
                   │
                   ▼
        HubSpot workflow (below) assigns the SDR or enrolls in nurture
                   │
                   ▼
        Every Monday: Slack DM to the manager, ICP match % per channel
```

**HubSpot routing workflow.** It triggers when the agent fills in Lead Qualification, then branches on the tier:

![HubSpot workflow: Tier A to the Senior SDR, Tier B and C rotated across SDRs, Disqualified enrolled in a nurture sequence](docs/hubspot-workflow.png)

| Branch | Action |
|---|---|
| Tier A | Edit record: contact owner = Senior SDR |
| Tier B and C | Rotate record to owner (round robin across the SDRs) |
| Not Qualified | Enroll in the nurture sequence |

## Speed

The form gets an instant reply. Research + tiering has a hard 4 minute limit
(`LEAD_TIME_LIMIT_SECONDS`). If research runs out of time, the lead is tiered from the form answers
and flagged "research incomplete" in Slack.

## Files

| File | What it is |
|---|---|
| `icp.yaml` | ICP, decision maker titles, competitors, Slack tiers, score weights |
| `app/main.py` | Webhook (`POST /webhook?key=...`) |
| `app/agent.py` | Claude research + fact extraction, within the time limit |
| `app/tiering.py` | The tier rules |
| `app/hubspot.py` | Update the contact, search leads for the report |
| `app/slack.py` | Slack messages |
| `app/weekly_report.py` | Monday report (`python -m app.weekly_report --dry-run` to preview) |
| `scripts/send_test_leads.py` | 16 test leads covering every tier and both sources |
| `render.yaml` | Render: the webhook service (free plan) |
| `docs/hubspot-workflow.png` | Screenshot of the HubSpot routing workflow |
| `docs/workflow-animation.html` | Source of the animated walkthrough |

## Setup

**HubSpot**
1. Create three contact properties: `lead_qualification` (dropdown: Tier A, Tier B, Tier C, Disqualified),
   `ad_source` (single-line text) and `lead_fit_score` (number). Map each form's hidden `source` field to `ad_source`.
2. Create a Service Key (Settings > Integrations > Service Keys) with scopes
   `crm.objects.contacts.read` and `crm.objects.contacts.write`.
3. Build a workflow: trigger "Lead Qualification is known", branch on its value:
   Tier A → set owner to Senior SDR, Tier B and C → rotate owner between SDR 2 and SDR 3,
   Disqualified → enroll in the nurture sequence (see the screenshot above).

**Slack**
1. Create a Slack app (api.slack.com/apps) with bot scope `chat:write`, install it, copy the `xoxb-` token.
2. Invite the app to the SDR channel. Copy the channel ID and the manager's member ID.

**Render**
1. Push this repo to GitHub, then Render > New > Blueprint > pick the repo.
2. Fill in the env vars (see `render.yaml`). The webhook link is
   `https://<service>.onrender.com/webhook?key=<WEBHOOK_SECRET>`.

**Test**
```bash
python scripts/send_test_leads.py "https://<service>.onrender.com/webhook?key=<WEBHOOK_SECRET>" --only 3
```

## Watch it run

[**Watch it run**](https://claude.ai/artifact/BqrHxip4g4rvTwRgpV4anJ): an animated walkthrough of three example leads
(Tier A, Tier B and Not Qualified) going from the form to research, tiering, HubSpot, Slack, the routing
workflow and the Monday report.

## Built with

[Claude](https://www.anthropic.com/claude) (web search and web fetch tools) · [FastAPI](https://fastapi.tiangolo.com) · [HubSpot CRM API](https://developers.hubspot.com/docs/api/crm/understanding-the-crm) · [HubSpot Workflows](https://knowledge.hubspot.com/workflows) · [Slack](https://api.slack.com) · [Render](https://render.com)
