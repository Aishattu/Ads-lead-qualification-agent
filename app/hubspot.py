"""HubSpot: write the tier onto the contact, and read leads back for the weekly report.

Auth: a HubSpot Service Key (Settings > Integrations > Service Keys) with scopes
crm.objects.contacts.read and crm.objects.contacts.write. Sent as a Bearer token.

Contact properties used (create them once in HubSpot, see README):
  lead_qualification  dropdown: Tier A / Tier B / Tier C / Disqualified
  ad_source           text: linkedin / meta (the form's hidden field can map here too)
  lead_fit_score      number: 0 to 100 (fit score %)
It also adds a note to the contact with the qualification details.
"""

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("hubspot")

BASE = "https://api.hubapi.com"
API_VERSION = os.environ.get("HUBSPOT_API_VERSION", "2026-09")
TIER_PROP = os.environ.get("HUBSPOT_TIER_PROPERTY", "lead_qualification")
SOURCE_PROP = os.environ.get("HUBSPOT_SOURCE_PROPERTY", "ad_source")
SCORE_PROP = os.environ.get("HUBSPOT_SCORE_PROPERTY", "lead_fit_score")


class HubSpotError(Exception):
    pass


def _request(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    token = os.environ.get("HUBSPOT_SERVICE_KEY")
    if not token:
        raise HubSpotError("HUBSPOT_SERVICE_KEY is not set")
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"message": raw[:300]}


def _contacts(path: str = "") -> str:
    return f"/crm/objects/{API_VERSION}/contacts{path}"


def set_tier(email: str, tier: str, source: str, score: int | None = None, wait_seconds: int = 60,
             contact_id: str = "") -> str:
    """Updates the contact. When the HubSpot workflow sends the webhook it includes the
    contact id, so we update that contact directly. Otherwise (a form posting straight to
    the webhook) we find the contact by email, waiting for HubSpot to create it if needed,
    and create it ourselves after `wait_seconds`. Returns the contact id."""
    props = {TIER_PROP: tier, SOURCE_PROP: source}
    if score is not None:
        props[SCORE_PROP] = score

    if contact_id:
        path = _contacts(f"/{urllib.parse.quote(str(contact_id))}")
        status, data = _request("PATCH", path, {"properties": props})
        if status == 400 and SCORE_PROP in json.dumps(data):
            log.error("HubSpot has no '%s' property, saving tier without the score", SCORE_PROP)
            props.pop(SCORE_PROP, None)
            status, data = _request("PATCH", path, {"properties": props})
        if status == 429 or status >= 500:
            time.sleep(5)
            status, data = _request("PATCH", path, {"properties": props})
        if status == 200:
            return str(data.get("id", contact_id))
        log.warning("Contact id %s returned %s, falling back to email", contact_id, status)

    if not email:
        raise HubSpotError("lead has no email, can't match a HubSpot contact")
    path = _contacts(f"/{urllib.parse.quote(email)}?idProperty=email")

    waited = 0
    while True:
        status, data = _request("PATCH", path, {"properties": props})
        if status == 200:
            return str(data.get("id", ""))
        if status == 400 and SCORE_PROP in props and SCORE_PROP in json.dumps(data):
            # The score field doesn't exist in HubSpot: save the tier anyway.
            log.error("HubSpot has no '%s' property, saving tier without the score", SCORE_PROP)
            props.pop(SCORE_PROP)
            continue
        if status == 404 and waited < wait_seconds:
            time.sleep(10)
            waited += 10
            continue
        if status == 404:
            log.warning("Contact %s not in HubSpot after %ss, creating it", email, wait_seconds)
            status, data = _request("POST", _contacts(), {"properties": {"email": email, **props}})
            if status in (200, 201):
                return str(data.get("id", ""))
        if status == 429 or status >= 500:
            time.sleep(5)
            status, data = _request("PATCH", path, {"properties": props})
            if status == 200:
                return str(data.get("id", ""))
        raise HubSpotError(f"HubSpot returned {status}: {data.get('message', data)}")


def add_note(contact_id: str, html: str) -> str:
    """Adds a note to the contact's record (timeline). Returns the note id."""
    body = {
        "properties": {
            "hs_timestamp": str(int(time.time() * 1000)),
            "hs_note_body": html,
        },
        "associations": [{
            "to": {"id": str(contact_id)},
            "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}],  # note -> contact
        }],
    }
    status, data = _request("POST", f"/crm/objects/{API_VERSION}/notes", body)
    if status in (200, 201):
        return str(data.get("id", ""))
    raise HubSpotError(f"HubSpot note returned {status}: {data.get('message', data)}")


def contact_url(contact_id: str) -> str:
    portal = os.environ.get("HUBSPOT_PORTAL_ID")
    if not (portal and contact_id):
        return ""
    return f"https://app.hubspot.com/contacts/{portal}/record/0-1/{contact_id}"


def leads_between(start_ms: int, end_ms: int) -> list[dict]:
    """All contacts created in the window that the agent has qualified."""
    out, after = [], None
    while True:
        body = {
            "filterGroups": [{"filters": [
                {"propertyName": "createdate", "operator": "BETWEEN", "value": str(start_ms), "highValue": str(end_ms)},
                {"propertyName": TIER_PROP, "operator": "HAS_PROPERTY"},
            ]}],
            "properties": [TIER_PROP, SOURCE_PROP, SCORE_PROP, "createdate"],
            "limit": 100,
        }
        if after:
            body["after"] = after
        status, data = _request("POST", _contacts("/search"), body)
        if status != 200:
            raise HubSpotError(f"HubSpot search returned {status}: {data.get('message', data)}")
        out += [r.get("properties", {}) for r in data.get("results", [])]
        after = (data.get("paging") or {}).get("next", {}).get("after")
        if not after:
            return out
