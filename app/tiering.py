"""Decides the tier from the facts the agent found. Plain rules, no AI here,
so the same facts always give the same tier."""


def fit_score(cfg: dict, facts: dict) -> int:
    """0 to 100: the points of every check the lead passes (weights in icp.yaml)."""
    icp, w = cfg["icp"], cfg["score_weights"]
    emp = facts.get("employee_count")
    passed = {
        "industry": bool(facts.get("industry_fit")),
        "company_size": emp is not None and icp["min_employees"] <= emp <= icp["max_employees"],
        "decision_maker": bool(facts.get("is_decision_maker")),
        "country": facts.get("country_in_target") is True,
        "sales_team": bool(facts.get("sales_team_fit")),
        "timeline": facts.get("timeline") in cfg["soon_timelines"],
    }
    return sum(int(w[k]) for k, ok in passed.items() if ok)


def decide_tier(cfg: dict, facts: dict) -> dict:
    result = _decide_tier(cfg, facts)
    result["score"] = 0 if result["tier"] == "Disqualified" else fit_score(cfg, facts)
    return result


def _decide_tier(cfg: dict, facts: dict) -> dict:
    icp = cfg["icp"]

    # 1. Disqualified
    dq = []
    if facts.get("is_b2c"):
        dq.append("B2C company")
    if facts.get("is_student_or_job_seeker"):
        dq.append("Student or job seeker")
    if facts.get("is_competitor"):
        dq.append("Competitor")
    if facts.get("is_spam"):
        dq.append("Spam or fake sign-up")
    if facts.get("country_in_target") is False:
        dq.append(f"Outside target countries ({facts.get('country') or 'unknown'})")
    if dq:
        return {"tier": "Disqualified", "reasons": dq, "icp_fit": False}

    # 2. Does the company fit the ICP?
    misses = []
    emp = facts.get("employee_count")
    if emp is None:
        misses.append("employee count not found")
    elif not (icp["min_employees"] <= emp <= icp["max_employees"]):
        misses.append(f"{emp:,} employees (target {icp['min_employees']:,} to {icp['max_employees']:,})")
    if not facts.get("industry_fit"):
        misses.append(f"industry not a fit ({facts.get('industry') or 'unknown'})")
    if facts.get("country_in_target") is None:
        misses.append("country not found")
    if not facts.get("sales_team_fit"):
        misses.append(f"sales team under {icp['min_sales_team']} or unknown")
    fit = not misses

    dm = bool(facts.get("is_decision_maker"))
    soon = facts.get("timeline") in cfg["soon_timelines"]

    if fit and dm and soon:
        return {"tier": "Tier A", "reasons": ["Fits ICP", "Decision maker", "Starting within 3 months"], "icp_fit": True}
    if fit:
        why = ["Fits ICP"]
        if not dm:
            why.append("not a decision maker")
        if not soon:
            why.append("not starting soon" if facts.get("timeline") != "unknown" else "timeline unknown")
        return {"tier": "Tier B", "reasons": why, "icp_fit": True}
    return {"tier": "Tier C", "reasons": ["Partial fit: " + "; ".join(misses)], "icp_fit": False}
