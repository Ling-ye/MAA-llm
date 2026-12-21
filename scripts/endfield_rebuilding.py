"""CloudWeb evidence for the Wuling exclusion zone. Never submits construction materials."""
import json
from pathlib import Path

from endfield_mxu_basic import digest

STEP = "exclusion-zone-rewards"
ENTRY = "ExclusionZoneRebuildingEntry"
PREFIX = "ExclusionZoneRebuilding"


def outcome(run):
    """A task finishing on the construction tab does not imply a maintenance payout."""
    trace = Path(run) / "regional-nodes.jsonl"
    rows = [json.loads(line) for line in trace.read_text("utf8").splitlines()]
    hits = [r for r in rows if r["node"].startswith(PREFIX) or r["node"] == "SceneNoticeRewardsConfirmClick"]
    names = [r["node"] for r in hits]
    if names.count(PREFIX + "InScene") != 1:
        raise ValueError("Unverified reconstruction page")
    names = names[names.index(PREFIX + "InScene") + 1:]
    if names == [PREFIX + "Claim", "SceneNoticeRewardsConfirmClick"]:
        state = "claimed"
    elif names == [PREFIX + "Empty"]:
        state = "nothing_claimable"
    elif names == [PREFIX + "ConstructionStage"]:
        state = "not_unlocked"
    else:
        raise ValueError("Ambiguous maintenance reward, inspect the original task")
    evidence = {}
    for row in hits[-len(names):]:
        path = Path(run) / f"{row['reco_id']}-{row['node']}.png"
        if path.name != row.get("screen") or path.resolve(strict=True).parent != Path(run).resolve():
            raise ValueError("Missing original maintenance frame")
        evidence[path.name] = digest(path)
    return {"outcome": state, "frames": evidence, "trace": digest(trace)}
