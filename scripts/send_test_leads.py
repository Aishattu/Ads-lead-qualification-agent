"""Sends test demo-request leads to the webhook, as if they came from the two forms.

Test contacts are at real companies, so the research step has something real to find.
Every email is @example.com, so nothing can ever reach a real person's inbox
(important if a HubSpot nurture sequence picks them up).

Usage:
    python scripts/send_test_leads.py "https://<your-app>.onrender.com/webhook?key=<SECRET>"
    python scripts/send_test_leads.py "<webhook url>" --only 3     # just the first 3
"""

import json
import sys
import time
import urllib.parse
import urllib.request

# (first, last, title, company, website, sales_team_size, start_timeline, source, what it tests)
LEADS = [
    ("Maya", "Chen", "VP of Sales", "Lattice", "lattice.com", "10 to 50", "This month", "linkedin", "fit + decision maker + soon -> A"),
    ("Daniel", "Okafor", "Head of Sales", "Vanta", "vanta.com", "50+", "1 to 3 months", "linkedin", "fit + decision maker + soon -> A"),
    ("Priya", "Raman", "Account Executive", "Retool", "retool.com", "10 to 50", "This month", "linkedin", "fit but not a decision maker -> B"),
    ("Tom", "Hughes", "Director of Revenue Operations", "Paddle", "paddle.com", "10 to 50", "Just researching", "linkedin", "UK fit, decision maker, researching -> B"),
    ("Sara", "Lindqvist", "CRO", "Calendly", "calendly.com", "50+", "1 to 3 months", "linkedin", "fit check on employee count"),
    ("Kevin", "Brooks", "Sales Manager", "Webflow", "webflow.com", "10 to 50", "1 to 3 months", "linkedin", "fit, manager not on DM list -> B"),
    ("Aisha", "Bello", "VP Sales", "Salesforce", "salesforce.com", "50+", "This month", "linkedin", "too big (70k+ employees) -> C"),
    ("Liam", "Walsh", "Head of Sales", "Gong", "gong.io", "50+", "This month", "linkedin", "competitor -> Disqualified"),
    ("Emma", "Rossi", "Founder", "Tiny Pixel Studio", "", "1 to 9", "This month", "meta", "tiny agency, small team -> C"),
    ("Jordan", "Lee", "Marketing Intern", "Glossier", "glossier.com", "10 to 50", "Just researching", "meta", "B2C brand -> Disqualified"),
    ("Chris", "Patel", "Student", "University of Texas", "utexas.edu", "1 to 9", "Just researching", "meta", "student -> Disqualified"),
    ("asdf", "asdf", "asdf", "asdfgh", "", "1 to 9", "This month", "meta", "spam -> Disqualified"),
    ("Grace", "Kim", "VP of Sales", "Brex", "brex.com", "50+", "This month", "meta", "fit check (size near the top of range)"),
    ("Mateo", "Garcia", "Sales Development Rep", "Ramp", "ramp.com", "50+", "1 to 3 months", "meta", "not a decision maker -> B or C"),
    ("Olivia", "Martin", "Owner", "Martin's Bakery", "", "1 to 9", "This month", "meta", "local B2C business -> Disqualified"),
    ("Noah", "Schmidt", "Head of Sales", "Personio", "personio.com", "50+", "This month", "meta", "Germany -> Disqualified (outside countries)"),
]


def send(url: str, lead: tuple) -> dict:
    first, last, title, company, website, team, timeline, source, _ = lead
    payload = {
        "first_name": first,
        "last_name": last,
        "email": f"{first.lower()}.{last.lower()}.test@example.com",
        "job_title": title,
        "company": company,
        "website": website,
        "sales_team_size": team,
        "when_do_you_want_to_start": timeline,
        "source": source,  # the hidden field on each form
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    url = sys.argv[1]
    # Encode the key so characters like "+" survive inside the link
    if "key=" in url:
        base, key = url.split("key=", 1)
        url = base + "key=" + urllib.parse.quote(urllib.parse.unquote(key), safe="")
    leads = LEADS
    if "--only" in sys.argv:
        leads = LEADS[: int(sys.argv[sys.argv.index("--only") + 1])]
    for lead in leads:
        reply = send(url, lead)
        print(f"{lead[0]} {lead[1]} @ {lead[3]} ({lead[7]}): {reply}  | tests: {lead[8]}")
        time.sleep(2)  # spread them out a little
    print(f"\nSent {len(leads)} leads. Results appear in Slack / HubSpot within a few minutes.")


if __name__ == "__main__":
    main()
