"""Read-only diagnosis of a bounded increase on Valley capsule empty-box screens.

This records a stock floor, not an exact stock or a packing authorization.
The existing exact-value cargo reservation/quote gates intentionally remain in place.
"""
import argparse
import datetime as dt
import json
from pathlib import Path

from supervised_evidence import contained, image_size, need, sha, stamp
from endfield_cargo_review import inspect_saved


def day(value):
    return (value.astimezone(dt.timezone(dt.timedelta(hours=8))) - dt.timedelta(hours=4)).date()


def sample(root, file, *, reader=inspect_saved):
    path = contained(root, file)
    raw = path.read_bytes()
    record = json.loads(raw)
    facts = reader(root, path)
    need(facts.get("status") in ("consistent", "stock_conflict")
         and facts.get("hashes_bound_at_capture") is True
         and facts.get("inspection_sha256") == sha(raw)
         and facts.get("game_action_performed") is False,
         "Need an unchanged inspected empty box with original screenshot hashes")
    from endfield_valley_transfer import NODES
    need(record.get("node") in NODES and facts.get("node") == record["node"]
         and record.get("status") == "detail_review_required"
         and record.get("empty_indicators_unchanged") is True
         and type(record.get("pid")) is int and record["pid"] > 0
         and record.get("cell") == [5, 1]
         and facts.get("item_name") == "精选荞愈胶囊" and facts.get("item_volume") == 50
         and facts.get("capacity") == record.get("capacity"), "Not the inspected Valley capsule cell")
    card, detail, quantity = (facts.get(k) for k in ("card_stock", "detail_stock", "quantity"))
    need(all(type(v) is int for v in (card, detail, quantity))
         and quantity > 0 and quantity * 50 == record["capacity"]
         and quantity <= card <= detail <= 90000 and 0 <= detail - card <= 12,
         "Not a sufficient bounded monotone card/detail increase")
    moments = []
    for key, filename in (("before", "before.png"), ("detail", "detail.png"), ("screen", "released.png")):
        p = contained(root, record[key]); data = p.read_bytes()
        need(p == path.parent / filename and sha(data) == record["frame_hashes"][filename]
             == facts["frame_hashes"][filename] and image_size(data) == (1280, 720), "Invalid inspection evidence")
        moments.append(dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc))
    need(moments[0] < moments[1] < moments[2] and (moments[2]-moments[0]).total_seconds() <= 45,
         "Inspection was interrupted or capture order invalid")
    return record, facts, moments


def evidence(root, image, game_day, now):
    p = contained(root, image["path"]); data = p.read_bytes(); captured = stamp(image["captured_at"])
    need(image_size(data) == (1280,720) and sha(data) == image["sha256"]
         and abs(captured.timestamp() - p.stat().st_mtime) < 1
         and day(captured) == game_day and 0 <= (now-captured).total_seconds() <= 300,
         "Need original current-day region/node image evidence")
    return captured


def review(root, first_path, second_path, scope, *, now=None, reader=inspect_saved):
    now = now or dt.datetime.now(dt.timezone.utc)
    day_id = day(now)
    a, aa, at = sample(root, first_path, reader=reader)
    b, bb, bt = sample(root, second_path, reader=reader)
    need(a["node"] == b["node"] == scope.get("node") and a["pid"] == b["pid"] == scope.get("pid")
         and a["capacity"] == b["capacity"] and a["cell"] == b["cell"]
         and aa["inspection_sha256"] != bb["inspection_sha256"]
         and len(set(aa["frame_hashes"].values()) | set(bb["frame_hashes"].values())) >= 4,
         "Independent same-client, same-node and same-box observations required")
    need(scope.get("schema") == 1 and scope.get("controller") == "CloudWeb"
         and scope.get("region") == "valleyiv" and scope.get("game_day") == day_id.isoformat()
         and scope.get("same_region_reviewed") is True and scope.get("same_empty_order_reviewed") is True
         and scope.get("no_intervening_navigation_or_action_reviewed") is True,
         "Need independently reviewed Valley region, same empty order and no intervening action")
    ri, ni = scope["region_evidence"], scope["node_evidence"]
    region_time, node_time = (evidence(root, e, day_id, now) for e in (ri, ni))
    need(ri["sha256"] != ni["sha256"] and region_time < node_time < at[0]
         and day(at[0]) == day(bt[2]) == day_id and 0 <= (now-bt[2]).total_seconds() <= 300,
         "Region/node evidence must precede two new captures")
    elapsed = (bt[1]-at[1]).total_seconds()
    card_gain, detail_gain = (bb[k]-aa[k] for k in ("card_stock", "detail_stock"))
    # This is an observational acceptance bound, not a claim about the recipe rate.
    need(at[2] < bt[0] and 8 <= elapsed <= 90 and 0 < detail_gain <= elapsed
         and 0 <= card_gain <= elapsed and bb["card_stock"] >= aa["card_stock"]
         and (aa["status"] == "stock_conflict" or bb["status"] == "stock_conflict"),
         "Observed readings don't establish bounded increasing stock")
    return dict(status="growth_lower_bound_review_only", game_action_performed=False,
                reservation_eligible=False, exact_stock_verified=False,
                node=b["node"], region="valleyiv", item_name=bb["item_name"], capacity=bb["capacity"],
                quantity=bb["quantity"], initial_card_detail=[aa["card_stock"],aa["detail_stock"]],
                latest_card_detail=[bb["card_stock"],bb["detail_stock"]],
                sufficient_stock_lower_bound=bb["card_stock"], elapsed_seconds=elapsed,
                first_inspection_sha256=aa["inspection_sha256"], second_inspection_sha256=bb["inspection_sha256"],
                reason="Stock observed increasing, but exact packing debit still requires separate original native quote and inventory proof. Do not reserve from this report.")


def main(argv=None):
    from project_paths import runtime_root
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--first", required=True, type=Path)
    p.add_argument("--second", required=True, type=Path)
    p.add_argument("--scope", required=True, type=Path)
    args = p.parse_args(argv)
    root = runtime_root()
    try:
        scope = json.loads(contained(root,args.scope).read_bytes())
        result = review(root,args.first,args.second,scope)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({"status":"blocked","game_action_performed":False,"reason":str(exc)},ensure_ascii=False))
        return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
