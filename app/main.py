"""Webhook server.

POST /webhook?key=YOUR_SECRET   <- the HubSpot workflow's "Send a webhook" step calls this
GET  /health                    <- Render uses this to check the app is up

The webhook answers HubSpot right away ("received"), then in the background:
research the company -> decide the tier -> write the tier, score and a note to the
HubSpot contact -> post the lead in the SDR Slack channel. The HubSpot workflow waits
for the tier, then assigns the SDR.
"""

import json
import logging
import os
import re
import secrets
import uuid
from urllib.parse import parse_qs

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from app import agent, hubspot, slack
from app.config import load_icp
from app.tiering import decide_tier

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("webhook")

CFG = load_icp()  # fails the deploy loudly if icp.yaml is broken
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")

app = FastAPI(title="Ads lead qualification")

SOURCE_KEYS = {"source", "lead_source", "leadsource", "utm_source", "ad_source", "channel"}
META_WORDS = ("meta", "facebook", "fb", "instagram", "ig")


def flatten(data, prefix="") -> dict:
    """Turns nested JSON (some form tools nest fields) into flat 'key: value' pairs."""
    out = {}
    if isinstance(data, dict):
        for k, v in data.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(data, list):
        if all(not isinstance(x, (dict, list)) for x in data):
            out[prefix] = ", ".join(str(x) for x in data)
        else:
            for i, v in enumerate(data):
                out.update(flatten(v, f"{prefix}[{i}]"))
    elif data is not None:
        out[prefix] = data
    return out


def _last_key(k: str) -> str:
    return re.split(r"[.\[\]]", k.strip(".]"))[-1].lower().replace(" ", "_").replace("-", "_")


def detect_source(fields: dict) -> str:
    for k, v in fields.items():
        if _last_key(k) in SOURCE_KEYS and str(v).strip():
            val = str(v).strip().lower()
            if "linkedin" in val:
                return "linkedin"
            if any(val == w or val.startswith(w) for w in META_WORDS):
                return "meta"
            return val
    return "unknown"


def find_field(fields: dict, *words) -> str:
    for k, v in fields.items():
        name = _last_key(k)
        if any(w in name for w in words) and str(v).strip():
            return str(v).strip()
    return ""


def find_name(fields: dict) -> str:
    keys = {_last_key(k): str(v).strip() for k, v in fields.items() if str(v).strip()}
    for k in ("name", "full_name", "fullname", "your_name"):
        if k in keys:
            return keys[k]
    first = keys.get("first_name") or keys.get("firstname", "")
    last = keys.get("last_name") or keys.get("lastname", "")
    return f"{first} {last}".strip()


def find_email(fields: dict) -> str:
    v = find_field(fields, "email")
    if "@" in v:
        return v
    for v in fields.values():
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", str(v))
        if m:
            return m.group(0)
    return ""


def find_contact_id(fields: dict) -> str:
    """The HubSpot workflow sends the contact's Record ID as contact_id (or hs_object_id)."""
    for k, v in fields.items():
        if _last_key(k) in ("contact_id", "hs_object_id", "vid", "objectid") and str(v).strip().isdigit():
            return str(v).strip()
    return ""


async def read_body(request: Request) -> dict:
    raw = await request.body()
    ctype = request.headers.get("content-type", "")
    if "json" in ctype or raw.strip().startswith((b"{", b"[")):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
    if "multipart/form-data" in ctype:
        form = await request.form()
        return {k: str(v) for k, v in form.items()}
    parsed = parse_qs(raw.decode(errors="replace"))
    return {k: v[0] if len(v) == 1 else v for k, v in parsed.items()}


def process_lead(lead_id: str, source: str, fields: dict):
    email = find_email(fields)
    lead = {"lead_id": lead_id, "source": source, "email": email, "name": find_name(fields)}
    try:
        result = agent.qualify(CFG, fields)
    except Exception as e:
        log.exception("Lead %s (%s) could not be qualified", lead_id, email)
        slack.post(
            os.environ.get("SLACK_SDR_CHANNEL", ""),
            f"⚠️ New {source} lead could not be qualified automatically: {lead['name'] or ''} {email}\n"
            f"Error: {type(e).__name__}: {str(e)[:200]}. Please review it in HubSpot.",
        )
        return

    lead.update(result)
    lead.update(decide_tier(CFG, result["facts"]))

    try:
        contact_id = hubspot.set_tier(email, lead["tier"], source, lead["score"],
                                      contact_id=find_contact_id(fields))
        lead["hubspot_url"] = hubspot.contact_url(contact_id)
        try:
            hubspot.add_note(contact_id, slack.note_html(lead))
        except Exception as e:  # a missing note shouldn't stop the Slack alert
            log.error("Lead %s: could not add HubSpot note: %s", lead_id, e)
    except Exception as e:
        log.exception("Lead %s: HubSpot update failed", lead_id)
        lead["hubspot_error"] = str(e)[:200]

    if lead["tier"] in CFG["post_to_slack"] or lead.get("hubspot_error"):
        slack.post(os.environ.get("SLACK_SDR_CHANNEL", ""), slack.lead_message(lead))

    log.info(
        "LEAD %s",
        json.dumps({
            "lead_id": lead_id, "source": source, "email": email, "tier": lead["tier"], "score": lead["score"],
            "reasons": lead["reasons"], "seconds": lead["seconds"],
            "research_complete": lead["research_complete"], "usage": lead["usage"],
            "facts": lead["facts"],
        }, default=str),
    )


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/webhook")
async def webhook(request: Request, background: BackgroundTasks):
    given = request.query_params.get("key") or request.headers.get("x-webhook-secret", "")
    given = given.replace(" ", "+")  # a "+" in a link arrives as a space
    if not WEBHOOK_SECRET or not secrets.compare_digest(given, WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="bad or missing key")

    try:
        data = await read_body(request)
    except Exception:
        raise HTTPException(status_code=400, detail="could not read the form data")

    fields = flatten(data)
    if not fields:
        raise HTTPException(status_code=400, detail="empty submission")

    lead_id = uuid.uuid4().hex[:12]
    source = detect_source(fields)
    if source == "unknown":
        log.warning("Lead %s has no source field, check the hidden field on the form", lead_id)

    background.add_task(process_lead, lead_id, source, fields)
    return {"status": "received", "lead_id": lead_id, "source": source}
