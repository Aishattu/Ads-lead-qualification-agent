"""Weekly report: which ad source brought more leads that match our ICP last week.
Sent to the manager as a Slack DM. Run by Render's cron job every Monday:

    python -m app.weekly_report            # last full week (Mon to Sun)
    python -m app.weekly_report --dry-run  # print it, don't send
"""

import logging
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import hubspot, slack
from app.config import load_icp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("weekly_report")

SOURCES = ["linkedin", "meta"]
NAMES = {"linkedin": "LinkedIn", "meta": "Meta"}
TIERS = ["Tier A", "Tier B", "Tier C", "Disqualified"]


def last_week(tz: ZoneInfo, now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(tz)
    this_monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return this_monday - timedelta(days=7), this_monday


def build_report(leads: list[dict], start: datetime, end: datetime) -> str:
    """Which source brings more leads that match our ICP? (ICP match = Tier A or B)"""
    stats = {s: {"total": 0, "icp": 0, "scores": []} for s in SOURCES}
    for lead in leads:
        src = (lead.get(hubspot.SOURCE_PROP) or "").lower()
        tier = lead.get(hubspot.TIER_PROP) or ""
        if src not in stats or tier not in TIERS:
            continue
        stats[src]["total"] += 1
        if tier in ("Tier A", "Tier B"):
            stats[src]["icp"] += 1
        try:
            stats[src]["scores"].append(float(lead.get(hubspot.SCORE_PROP)))
        except (TypeError, ValueError):
            pass

    for st in stats.values():
        st["rate"] = st["icp"] / st["total"] if st["total"] else 0
        st["avg"] = sum(st["scores"]) / len(st["scores"]) if st["scores"] else None

    period = f"{start:%b %d} to {(end - timedelta(days=1)):%b %d}"
    text = [f"📊 *Weekly ICP report* ({period})", ""]
    for s in SOURCES:
        st = stats[s]
        text.append(f"*{NAMES[s]}:* {st['total']} leads → {st['icp']} match our ICP ({st['rate']:.0%})")

    li, me = stats["linkedin"], stats["meta"]
    if li["total"] == 0 and me["total"] == 0:
        text += ["", "No leads were recorded this week. Check that the forms and the agent are running."]
        return "\n".join(text)

    text.append("")
    if li["rate"] == me["rate"]:
        text.append(f"Both channels brought the same share of ICP leads ({li['rate']:.0%}).")
    else:
        better = max(SOURCES, key=lambda s: stats[s]["rate"])
        other = [s for s in SOURCES if s != better][0]
        text.append(
            f"*{NAMES[better]}* is bringing more ICP leads: "
            f"{stats[better]['rate']:.0%} vs {stats[other]['rate']:.0%} for {NAMES[other]}."
        )
    if li["avg"] is not None and me["avg"] is not None:
        text.append(f"Average fit score: LinkedIn {li['avg']:.0f}%, Meta {me['avg']:.0f}%.")
    text.append("_Matches our ICP = right industry, 100 to 2,000 employees, US/Canada/UK, sales team of 10+._")
    return "\n".join(text)


def main():
    load_icp()  # fails clearly if icp.yaml is broken
    tz = ZoneInfo(os.environ.get("REPORT_TIMEZONE", "America/New_York"))
    start, end = last_week(tz)
    leads = hubspot.leads_between(int(start.timestamp() * 1000), int(end.timestamp() * 1000))
    report = build_report(leads, start, end)
    print(report)
    if "--dry-run" in sys.argv:
        return
    if not slack.post(os.environ.get("SLACK_MANAGER_USER", ""), report):
        sys.exit("Weekly report could not be sent to Slack")


if __name__ == "__main__":
    main()
