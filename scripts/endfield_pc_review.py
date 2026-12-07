"""Summarize PC Endfield daily coverage, without game access or writes."""
import argparse
import json
from pathlib import Path

from daily_audit import audit
from endfield_extra_audit import read, within

REQUIRED = (
    "endfield.daily", "endfield.visits", "endfield.cabins",
    "endfield.environment_monitoring", "endfield.stock_sell", "endfield.stock_buy",
)



def pc_cleanup(day, root, legacy):
    """A PC close is historical evidence, not a live process or daily completion check."""
    receipt = Path(root) / "state" / f"endfield-{day}-mxu-close.json"
    row = {"stage":"endfield.cleanup", "game":"endfield", "status":"review_required",
           "source":"mxu_pc_close", "receipt":str(receipt)}
    try:
        path = within(receipt, root)
        if path != receipt.absolute():
            raise ValueError("PC close receipt path redirected")
        record = read(path)
    except FileNotFoundError:
        return legacy
    except (OSError, ValueError, TypeError):
        return {**row, "reason":"PC close receipt unreadable or invalid"}
    if not isinstance(record, dict) or (record.get("game"), record.get("game_day")) != ("endfield", day):
        return {**row, "reason":"PC close receipt is for another game or day"}
    if record.get("status") == "closed" and record.get("game_closed") is True:
        return {**row, "status":"recorded_verified", "game_closed":True}
    return {**row, "reason":"PC close requested or not independently confirmed"}

def review(day, root, *, report=audit):
    archive = report(day, root)
    day = archive["game_day"]
    rows = {row["stage"]: row for row in archive["stages"] if row["game"] == "endfield"}
    policy = read(Path(__file__).with_name("endfield-extra-policy.json"))
    # Compatibility receipts may split one item by discount; only exact -80%
    # discharges this checklist, and an existing whole-item attempt takes precedence.
    extras = []
    for gift in policy["gifts"]:
        whole = f"gifts.valleyiv.{gift}.0"
        exact = f"gifts.valleyiv.{gift}.80"
        whole_row = rows.get(f"endfield.extra.{whole}", {})
        extras.append(exact if f"endfield.extra.{exact}" in rows and not (
            whole_row.get("receipt") or whole_row.get("status") == "recorded_verified") else whole)
    for region, depots in policy["depots"].items():
        extras.extend(f"{phase}.{region}.all.0" for phase in ("tail", "recycle"))
        extras.extend(f"delivery.{region}.{depot}.0" for depot in depots)
    extras.extend(f"{phase}.global.all.0" for phase in ("credit-claim", "credit-review"))
    expected = [*REQUIRED, *(f"endfield.extra.{scope}" for scope in extras)]
    required = dict.fromkeys(expected)
    # An independently attempted credit cycle can still be limited or unresolved.
    required.update(dict.fromkeys(stage for stage in rows if stage.startswith("endfield.extra.credit-")))
    checks = [rows.get(stage, {"stage":stage, "status":"review_required",
                              "reason":"No compatible audit receipt", "no_replay":True}) for stage in required]
    complete = all(row["status"] == "recorded_verified" for row in checks)
    return {"game_day":day, "mode":"read_only", "game_action_performed":False, "verified_complete":complete,
            "status":"verified_complete" if complete else "partial",
            "cleanup":pc_cleanup(day, root, rows.get("endfield.cleanup", {"status":"review_required"})),
            "checks":checks}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime-root", type=Path, required=True)
    p.add_argument("--day", help="Optional game day, YYYY-MM-DD")
    args = p.parse_args()
    try:
        if not args.runtime_root.is_absolute() or not (args.runtime_root / "state").is_dir():
            raise ValueError("Select the existing absolute runtime root and its state directory")
        result = review(args.day, args.runtime_root)
    except (ValueError, RuntimeError, OSError, TypeError, KeyError) as exc:
        result = {"status":"blocked", "verified_complete":False, "game_action_performed":False, "reason":str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["verified_complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
