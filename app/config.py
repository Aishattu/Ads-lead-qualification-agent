"""Loads icp.yaml and checks it makes sense before the app starts."""

from pathlib import Path

import yaml

ICP_PATH = Path(__file__).resolve().parent.parent / "icp.yaml"
TIERS = ["Tier A", "Tier B", "Tier C", "Disqualified"]


def load_icp(path: Path = ICP_PATH) -> dict:
    with open(path) as f:
        cfg = yaml.safe_load(f)

    for key in ("company", "icp", "decision_maker_titles", "soon_timelines"):
        if not cfg.get(key):
            raise ValueError(f"icp.yaml is missing '{key}'")
    icp = cfg["icp"]
    for key in ("industries", "min_employees", "max_employees", "countries", "min_sales_team"):
        if key not in icp:
            raise ValueError(f"icp.yaml icp is missing '{key}'")
    if not int(icp["min_employees"]) < int(icp["max_employees"]):
        raise ValueError("icp.yaml: min_employees must be lower than max_employees")

    weights = cfg.get("score_weights") or {}
    expected = {"industry", "company_size", "decision_maker", "country", "sales_team", "timeline"}
    if set(weights) != expected:
        raise ValueError(f"icp.yaml score_weights must have exactly: {sorted(expected)}")
    if sum(int(v) for v in weights.values()) != 100:
        raise ValueError(f"icp.yaml score_weights add up to {sum(weights.values())}, they must add up to 100")

    cfg.setdefault("post_to_slack", ["Tier A", "Tier B", "Tier C"])
    bad = [t for t in cfg["post_to_slack"] if t not in TIERS]
    if bad:
        raise ValueError(f"icp.yaml post_to_slack has unknown tiers: {bad}")
    cfg.setdefault("weekly_ad_spend", {})
    cfg["company"].setdefault("competitors", [])
    return cfg
