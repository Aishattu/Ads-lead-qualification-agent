"""The qualification agent.

Step 1 (research): Claude searches the web about the lead's company and writes
         notes with a source link for every fact. Unknowns are "not found",
         never guessed.
Step 2 (facts):    Claude turns the form + notes into a fixed set of facts
         (employees, industry, country, decision maker, timeline...).
         The tier is then decided by plain rules in app/tiering.py.

Both steps share a time budget (LEAD_TIME_LIMIT_SECONDS, default 240) so a lead
never takes more than ~4 minutes. If research runs out of time, step 2 runs on the
form answers alone and the lead is flagged "research incomplete".
"""

import json
import logging
import os
import time

import anthropic

log = logging.getLogger("agent")

MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
MAX_SEARCHES = int(os.environ.get("MAX_WEB_SEARCHES", "3"))
MAX_FETCHES = int(os.environ.get("MAX_WEB_FETCHES", "3"))
TIME_LIMIT = float(os.environ.get("LEAD_TIME_LIMIT_SECONDS", "240"))
FACTS_RESERVE = 60.0  # seconds kept back for step 2

client = anthropic.Anthropic(max_retries=0)  # retries are handled here, within the time budget
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AgentError(Exception):
    pass


def _text_of(message) -> str:
    return "\n".join(b.text for b in message.content if b.type == "text").strip()


def _add_usage(total: dict, message):
    u = message.usage
    server = getattr(u, "server_tool_use", None)
    total["input_tokens"] += u.input_tokens or 0
    total["output_tokens"] += u.output_tokens or 0
    total["web_searches"] += (getattr(server, "web_search_requests", 0) or 0) if server else 0


def _call(deadline: float, **kwargs):
    """One Claude call that never runs past the deadline. Retries once on a temporary error."""
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        if remaining < 5:
            raise TimeoutError("time limit reached")
        try:
            return client.with_options(timeout=remaining).beta.messages.create(
                model=MODEL, betas=[FALLBACK_BETA], fallbacks="default", **kwargs
            )
        except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            if isinstance(e, anthropic.APITimeoutError):
                raise TimeoutError("Claude call timed out") from e
            log.warning("Temporary Claude error (attempt %d): %s", attempt + 1, e)
            time.sleep(3)
    raise AgentError("Claude kept failing (rate limit or server error)")


def format_form(fields: dict) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in fields.items() if str(v).strip())


RESEARCH_SYSTEM = """You research inbound B2B leads so a sales team can qualify them.

Rules:
- Only report facts you actually found. Put the source URL next to every fact.
- If you can't find something, write "not found". Never guess or invent numbers.
- The email may be a personal or test address. Identify the company from the company
  name and website fields, not the email.
- Be quick: a few targeted searches, then the company's own site or LinkedIn page if useful.
"""

RESEARCH_TEMPLATE = """Research this lead's company. They filled in a demo request form.

Form answers:
{form}

Report each with a source URL, or "not found":
1. Company name and website
2. What the company does, and whether it sells to businesses (B2B) or consumers (B2C)
3. Industry
4. Number of employees (number or range, and where it came from)
5. Headquarters country
6. The person's title (from the form; confirm online only if quick)

Finish with a 2 sentence summary."""


def research(fields: dict, deadline: float, usage: dict) -> str:
    tools = [
        {"type": "web_search_20260209", "name": "web_search", "max_uses": MAX_SEARCHES},
        {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": MAX_FETCHES},
    ]
    messages = [{"role": "user", "content": RESEARCH_TEMPLATE.format(form=format_form(fields))}]
    research_deadline = deadline - FACTS_RESERVE

    for _ in range(4):  # a long web-search turn can pause; send it back to continue
        message = _call(
            research_deadline, max_tokens=16000, system=RESEARCH_SYSTEM, tools=tools,
            messages=messages, output_config={"effort": "low"},
        )
        _add_usage(usage, message)
        if message.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": message.content})

    if message.stop_reason in ("refusal", "max_tokens", "pause_turn"):
        raise AgentError(f"research stopped early ({message.stop_reason})")
    notes = _text_of(message)
    if not notes:
        raise AgentError("research returned no notes")
    return notes


FACTS_SYSTEM = """You extract facts about an inbound lead for a sales team.
Use only the form answers and research notes given. If something isn't there, use
null (numbers/yes-no) or "unknown" (text). Never guess."""

TIMELINES = ["this_month", "within_3_months", "researching", "unknown"]


def _facts_schema() -> dict:
    def nullable(t):
        return {"anyOf": [{"type": t}, {"type": "null"}]}

    props = {
        "company_name": {"type": "string"},
        "company_website": {"type": "string"},
        "industry": {"type": "string"},
        "employee_count": nullable("integer"),
        "country": {"type": "string"},
        "person_name": {"type": "string"},
        "person_title": {"type": "string"},
        "is_b2c": {"type": "boolean"},
        "industry_fit": {"type": "boolean"},
        "country_in_target": nullable("boolean"),
        "sales_team_fit": {"type": "boolean"},
        "is_decision_maker": {"type": "boolean"},
        "timeline": {"type": "string", "enum": TIMELINES},
        "is_student_or_job_seeker": {"type": "boolean"},
        "is_competitor": {"type": "boolean"},
        "is_spam": {"type": "boolean"},
        "summary": {"type": "string"},
    }
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def extract_facts(cfg: dict, fields: dict, notes: str, deadline: float, usage: dict) -> dict:
    icp = cfg["icp"]
    prompt = f"""Our company: {cfg['company']['name']}. {cfg['company']['what_we_sell'].strip()}
Our competitors: {', '.join(cfg['company']['competitors']) or 'none listed'}

Form answers:
{format_form(fields)}

Research notes:
{notes}

Fill in every field:
- employee_count: best single number from the notes (midpoint of a range), null if not found
- is_b2c: true if the company sells to consumers. If research found nothing, judge from the
  company name and form answers when it's obvious (a bakery, salon, restaurant, shop or
  consumer brand is B2C)
- industry_fit: true if the company is in: {icp['industries']}
- country_in_target: true if headquartered in {', '.join(icp['countries'])}; false if clearly elsewhere; null if unknown
- sales_team_fit: true if the form's sales team size answer means {icp['min_sales_team']}+ sales reps
- is_decision_maker: true if the person's title is one of: {cfg['decision_maker_titles'].strip()}
- timeline: from the form's start-date answer ("this month" -> this_month, "1 to 3 months" -> within_3_months, "just researching" -> researching)
- is_competitor: true if the company is one of our competitors or sells the same kind of product
- is_spam: true ONLY if the submission is junk: gibberish answers, or a company that doesn't exist.
  A personal or test-looking email, or a person you couldn't find online, is NOT spam
  (most real people aren't findable, and many sign up with personal email). Mention it in
  the summary instead.
- summary: 1 to 2 sentences for the sales rep: who they are and why they might care"""

    message = _call(
        deadline, max_tokens=4000, system=FACTS_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": _facts_schema()}},
    )
    _add_usage(usage, message)
    if message.stop_reason in ("refusal", "max_tokens"):
        raise AgentError(f"fact extraction stopped early ({message.stop_reason})")
    try:
        return json.loads(_text_of(message))
    except json.JSONDecodeError as e:
        raise AgentError(f"could not read Claude's answer as JSON ({e})")


def qualify(cfg: dict, fields: dict) -> dict:
    """Runs both steps within the time limit. Returns facts, notes, usage, flags."""
    start = time.monotonic()
    deadline = start + TIME_LIMIT
    usage = {"input_tokens": 0, "output_tokens": 0, "web_searches": 0}

    research_ok = True
    try:
        notes = research(fields, deadline, usage)
    except (TimeoutError, AgentError, anthropic.APIError) as e:
        log.warning("Research incomplete: %s", e)
        notes = "Research unavailable (time limit or error). Use the form answers only."
        research_ok = False

    facts = extract_facts(cfg, fields, notes, deadline, usage)
    return {
        "facts": facts,
        "notes": notes,
        "research_complete": research_ok,
        "usage": usage,
        "seconds": round(time.monotonic() - start, 1),
    }
