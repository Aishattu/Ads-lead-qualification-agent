"""Weekly report: which ad source brought better leads last week.
Sent to the manager as a Slack DM. Run by Render's cron job every Monday:

    python -m app.weekly_report            # last full week (Mon to Sun)
    python -m app.weekly_report --dry-run  # print it, don't send
"""

import logging
import os
import sys
from collections import Counter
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


def build_report(leads: list[dict], start: datetime, end: datetime, spend: dict) -> str:
    counts = {s: Counter() for s in SOURCES}
    scores = {s: [] for s in SOURCES}
    for lead in leads:
        src = (lead.get(hubspot.SOURCE_PROP) or "").lower()
        if src in counts:
            counts[src][lead.get(hubspot.TIER_PROP) or ""] += 1
            try:
                scores[src].append(float(lead.get(hubspot.SCORE_PROP)))
            except (TypeError, ValueError):
                pass

    rows, stats = [], {}
    for s in SOURCES:
        c = counts[s]
        total = sum(c[t] for t in TIERS)
        qualified = c["Tier A"] + c["Tier B"]
        rate = qualified / total if total else 0
        avg = sum(scores[s]) / len(scores[s]) if scores[s] else None
        stats[s] = {"total": total, "qualified": qualified, "rate": rate, "a": c["Tier A"], "avg": avg}
        avg_txt = f"{avg:.0f}%" if avg is not None else "n/a"
        line = (f"{NAMES[s]:<9}{total:>6}{c['Tier A']:>5}{c['Tier B']:>5}"
                f"{c['Tier C']:>5}{c['Disqualified']:>5}{rate:>9.0%}{avg_txt:>10}")
        if spend.get(s):
            cpq = f"${spend[s] / qualified:,.0f}" if qualified else "n/a"
            line += f"{cpq:>11}"
        rows.append(line)

    header = f"{'Source':<9}{'Leads':>6}{'A':>5}{'B':>5}{'C':>5}{'DQ':>5}{'Qual. %':>9}{'Avg fit':>10}"
    if any(spend.get(s) for s in SOURCES):
        header += f"{'$/qual.':>11}"

    period = f"{start:%b %d} to {(end - timedelta(days=1)):%b %d}"
    text = [f"📊 *Weekly lead quality report* ({period})", "```", header, *rows, "```"]

    li, me = stats["linkedin"], stats["meta"]
    if li["total"] == 0 and me["total"] == 0:
        text.append("No leads were recorded this week. Check that the forms and the agent are running.")
        return "\n".join(text)

    better = max(SOURCES, key=lambda s: (stats[s]["rate"], stats[s]["qualified"]))
    other = [s for s in SOURCES if s != better][0]
    text.append(
        f"*{NAMES[better]}* had the higher qualified rate: "
        f"{stats[better]['rate']:.0%} vs {stats[other]['rate']:.0%} for {NAMES[other]}."
    )
    if all(spend.get(s) and stats[s]["qualified"] for s in SOURCES):
        cheaper = min(SOURCES, key=lambda s: spend[s] / stats[s]["qualified"])
        text.append(
            f"Cheapest qualified lead: *{NAMES[cheaper]}* at "
            f"${spend[cheaper] / stats[cheaper]['qualified']:,.0f} each."
        )
    if li["avg"] is not None and me["avg"] is not None:
        text.append(f"Average fit score: LinkedIn {li['avg']:.0f}% vs Meta {me['avg']:.0f}%.")
    text.append("_Qualified = Tier A + Tier B. Avg fit = average fit score of all leads (disqualified = 0%). A = Senior SDR, B and C = SDR round robin, DQ = disqualified (nurture)._")
    return "\n".join(text)


def main():
    cfg = load_icp()
    tz = ZoneInfo(os.environ.get("REPORT_TIMEZONE", "America/New_York"))
    start, end = last_week(tz)
    leads = hubspot.leads_between(int(start.timestamp() * 1000), int(end.timestamp() * 1000))
    report = build_report(leads, start, end, cfg.get("weekly_ad_spend") or {})
    print(report)
    if "--dry-run" in sys.argv:
        return
    if not slack.post(os.environ.get("SLACK_MANAGER_USER", ""), report):
        sys.exit("Weekly report could not be sent to Slack")


if __name__ == "__main__":
    main()
