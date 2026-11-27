"""Slack messages, sent by a Slack app ("bot") with the chat:write scope.

SLACK_BOT_TOKEN       xoxb-... from your Slack app
SLACK_SDR_CHANNEL     channel ID of the SDR channel (invite the bot to it)
SLACK_MANAGER_USER    the manager's Slack member ID (the report arrives as a DM from the app)
"""

import json
import logging
import os
import urllib.request

log = logging.getLogger("slack")

SOURCE_NAMES = {"linkedin": "LinkedIn", "meta": "Meta"}
TIER_EMOJI = {"Tier A": "🔥", "Tier B": "✅", "Tier C": "🌱", "Disqualified": "⛔"}
TIER_ACTION = {
    "Tier A": "Senior SDR (assigned in HubSpot)",
    "Tier B": "SDR round robin (assigned in HubSpot)",
    "Tier C": "SDR round robin (assigned in HubSpot)",
    "Disqualified": "Nurture sequence (in HubSpot)",
}
TIMELINE_TEXT = {
    "this_month": "this month",
    "within_3_months": "within 3 months",
    "researching": "just researching",
    "unknown": "unknown",
}


def post(channel: str, text: str) -> bool:
    token = os.environ.get("SLACK_BOT_TOKEN")
    if not (token and channel):
        log.warning("Slack not configured, message only logged:\n%s", text)
        return False
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=json.dumps({"channel": channel, "text": text, "unfurl_links": False}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            reply = json.loads(resp.read().decode())
        if not reply.get("ok"):
            log.error("Slack error: %s", reply.get("error"))
            return False
        return True
    except Exception as e:
        log.error("Slack post failed: %s", e)
        return False


def note_html(lead: dict) -> str:
    """The same details as the Slack alert, as a note for the HubSpot contact record."""
    from html import escape as e
    f = lead["facts"]
    emp = f.get("employee_count")
    rows = [
        f"<strong>Lead qualification: {e(lead['tier'])} · {lead.get('score', 0)}% fit</strong> "
        f"({e(SOURCE_NAMES.get(lead['source'], lead['source']))} lead)",
        f"{e(f.get('person_name') or lead.get('name') or 'Unknown')}, {e(f.get('person_title') or 'title unknown')} "
        f"at {e(f.get('company_name') or 'unknown company')}",
        f"{e(f.get('industry') or 'industry unknown')} | {f'{emp:,} employees' if emp else 'employees unknown'} | "
        f"{e(f.get('country') or 'country unknown')}",
        f"Decision maker: {'yes' if f.get('is_decision_maker') else 'no'} | "
        f"Timeline: {TIMELINE_TEXT.get(f.get('timeline'), 'unknown')}",
        f"Why: {e('; '.join(lead['reasons']))}",
        e(f.get("summary", "")),
    ]
    if not lead["research_complete"]:
        rows.append("Research incomplete (time limit). Tier based on the form answers only.")
    return "".join(f"<p>{r}</p>" for r in rows)


def lead_message(lead: dict) -> str:
    f = lead["facts"]
    emp = f.get("employee_count")
    lines = [
        f"{TIER_EMOJI[lead['tier']]} *{lead['tier']}* · *{lead.get('score', 0)}% fit* | New {SOURCE_NAMES.get(lead['source'], lead['source'])} lead → {TIER_ACTION[lead['tier']]}",
        f"*{f.get('person_name') or lead.get('name') or 'Unknown'}*, {f.get('person_title') or 'title unknown'} at *{f.get('company_name') or 'unknown company'}*",
        f"{f.get('industry') or 'industry unknown'} | {f'{emp:,} employees' if emp else 'employees unknown'} | {f.get('country') or 'country unknown'}",
        f"Decision maker: {'yes' if f.get('is_decision_maker') else 'no'} | Timeline: {TIMELINE_TEXT.get(f.get('timeline'), 'unknown')}",
        f"Why: {'; '.join(lead['reasons'])}",
        f"_{f.get('summary', '')}_",
    ]
    if not lead["research_complete"]:
        lines.append("⚠️ Research incomplete (time limit). Tier based on the form answers only.")
    if lead.get("hubspot_error"):
        lines.append(f"⚠️ Could not update HubSpot: {lead['hubspot_error']}. Please assign by hand.")
    if lead.get("hubspot_url"):
        lines.append(f"<{lead['hubspot_url']}|Open in HubSpot>")
    return "\n".join(lines)
