"""Valley depot supervision journal. Never starts tasks, packs cargo or clicks UI."""
import argparse
import datetime as dt
import json
from pathlib import Path
import supervised_evidence as e

from project_paths import runtime_root
ROOT = runtime_root()
NODES = {"OriginiumSciencePark": "源石研究园", "OriginLodespring": "矿脉源区", "PowerPlateau": "供能高地"}
WULING = {"WulingCity": "武陵城", "TestArea": "试验园区"}
ITEMS = {"精选荞愈胶囊", "蓝铁装备原件"}
POWDER = "砂叶粉末"
BOX_VOLUMES = {"OriginiumSciencePark":8000, "OriginLodespring":13000, "PowerPlateau":14000,
               "WulingCity":9000, "TestArea":12000}
VERSION = "v3.1.0"
OPEN = ("manual_fill_reserved", "manual_pack_reserved", "quote_recorded", "manual_transfer_reserved")


def now():
    return dt.datetime.now(dt.timezone.utc)


def day(moment=None):
    value = moment or now()
    e.need(value.tzinfo is not None, "timezone required")
    return (value.astimezone(dt.timezone(dt.timedelta(hours=8))) - dt.timedelta(hours=4)).date().isoformat()


def path(root, node, moment=None):
    e.need(node in NODES or node in WULING, "unknown depot")
    region = "valley" if node in NODES else "wuling"
    return e.contained(root, f"state/endfield-{region}-{day(moment)}-{node}.attempt.json")


def check_frame(root, frame, node, moment, fresh=False, transport="pc", *, recorded_quote=None):
    e.need(isinstance(frame, dict) and frame.get("schema") == 1 and frame.get("game") == "endfield", "wrong review schema")
    from maa_source import PINS
    cloud = transport == "cloud"
    version, framework = (PINS["endfield"][1], "v6.0.0-beta.3") if cloud else (VERSION, "v5.16.1")
    e.need(frame.get("version") == version and frame.get("framework") == framework, "unreviewed version")
    if cloud:
        e.need(frame.get("controller") == "CloudWeb", "cloud frame required")
    else:
        e.need(node in NODES, "PC journal is limited to the Valley depots")
    e.need(frame.get("game_day") == day(moment) and frame.get("supervised") is True, "current game day and supervision required")
    e.need(frame.get("region") == ("valleyiv" if node in NODES else "wuling") and frame.get("node") == node
           and frame.get("node_name") == (NODES | WULING)[node], "region/depot identity mismatch")
    e.need(frame.get("dialog_unambiguous") is True and frame.get("node_order_bound") is True, "ambiguous node/order binding")
    e.need(isinstance(frame.get("order_reference"), str) and frame["order_reference"].strip(), "visible order reference required")
    e.need(frame.get("navigation_or_acceptance") is False and frame.get("tail_claim_action") is False, "navigation/acceptance/tail claim prohibited")
    reviewed = e.stamp(frame.get("reviewed_at"))
    extra = frame.get("supporting_evidence", {})
    e.need(isinstance(extra, dict) and len(extra) <= 8, "invalid extra evidence")
    # The two inventory samples describe the original debit. Replacing them with
    # current stock would conflate later production with this packed shipment.
    archive = (recorded_quote is not None and powder_cargo(frame)
               and frame.get("order_state")=="quoted_unpublished"
               and recorded_quote.get("supporting_evidence")==extra
               and recorded_quote.get("production_review")==frame.get("production_review")
               and recorded_quote.get("stock_quantity")==frame.get("stock_quantity"))
    for image in [frame.get("evidence", {}), *extra.values()]:
        e.need(isinstance(image, dict) and isinstance(image.get("path"), str), "image evidence required")
        p = e.contained(root, image["path"])
        e.need(p.is_file() and p.stat().st_size <= 16*1024*1024, "missing/oversized image")
        data = p.read_bytes()
        e.need(e.sha(data) == image.get("sha256") and e.image_size(data) == (1280, 720), "image hash/size mismatch")
        captured = e.stamp(image.get("captured_at"))
        e.need(day(captured) == day(moment) and captured <= reviewed <= moment, "wrong image day or timestamp order")
        if fresh and (not archive or image is frame["evidence"]):
            modified = dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc)
            e.need(0 <= (moment-captured).total_seconds() <= 300 and (moment-reviewed).total_seconds() <= 300
                   and 0 <= (moment-modified).total_seconds() <= 300, "stale review/evidence")
    return frame


def powder_cargo(frame):
    return (frame.get("controller")=="CloudWeb" and frame.get("item_name")==POWDER
            and frame.get("item_volume")==1 and frame.get("node") in BOX_VOLUMES
            and frame.get("capacity")==BOX_VOLUMES[frame["node"]]
            and frame.get("quantity")==frame["capacity"])


def cargo(frame):
    item = frame.get("item_name")
    powder = powder_cargo(frame)
    selected = item in ITEMS if frame.get("region") == "valleyiv" else isinstance(item, str) and bool(item.strip())
    if item == POWDER:
        selected = powder
    e.need(selected and frame.get("item_hover_verified") is True, "material identity not confirmed by hover")
    e.need(frame.get("quantity_and_stock_same_item") is True, "quantity/stock not bound to the selected material")
    for key in ("quantity", "stock_quantity", "capacity", "item_volume"):
        e.need(e.integer(frame.get(key)), "missing numeric cargo/stock information")
    e.need(1 <= frame["quantity"] <= (frame["capacity"] if powder else 6000)
           and 1 <= frame["capacity"] <= 100000 and frame["item_volume"] >= 1,
           "cargo exceeds the reviewed limits")
    e.need(frame["quantity"] * frame["item_volume"] == frame["capacity"], "cargo is not exactly full; do not refill/retry")
    e.need("item_identity" in frame.get("supporting_evidence", {}), "material hover evidence required")
    e.need(frame.get("stock_basis") in ("available_before_packing", "remaining_after_packing"), "stock basis unclear")
    if frame["order_state"] in ("empty_box", "ready_to_pack"):
        e.need(frame["stock_basis"] == "available_before_packing" and frame["stock_quantity"] >= frame["quantity"], "low stock cannot fill this order")
    else:
        e.need(frame["stock_basis"] == "remaining_after_packing" and frame.get("packed_quantity") == frame["quantity"],
               "existing quote must refer to already packed cargo, not another packing attempt")


def ready(frame):
    e.need(frame.get("order_state") in ("ready_to_pack", "quoted_unpublished"), "unknown/partial/published order cannot be resubmitted")
    cargo(frame)
    e.need(frame.get("already_published") is False and frame.get("paid_resources") is False, "already published or paid action")
    e.need(frame.get("control_enabled") is True, "control unavailable")
    if frame["order_state"] == "ready_to_pack":
        e.need(frame.get("existing_quote") is False and frame.get("control_text") == "下一步", "existing quote must be reused; next step creates an offer")
        e.need(frame.get("next_step_has_side_effect") is True, "next step is not a harmless preview")
    else:
        e.need(frame.get("existing_quote") is True and frame.get("quote_bound_to_cargo") is True, "quote/cargo binding missing")
        e.need(frame.get("control_text") == "快速转交" and frame.get("control_color") == "white", "only the explicit white quick-transfer control is permitted")
        e.need(frame.get("yellow_start_transport_selected") is False, "yellow start transport is prohibited")


def fill_ready(frame):
    e.need(frame.get("controller") == "CloudWeb" and frame.get("order_state") == "empty_box",
           "only inspected empty cloud boxes can reserve material")
    e.need(frame.get("already_published") is False and frame.get("existing_quote") is False
           and frame.get("paid_resources") is False and frame.get("filled_volume") == 0
           and frame.get("stock_basis") == "available_before_packing"
           and frame.get("control_text") == "选择要放入的货物", "empty box not confirmed")
    cargo(frame)
    images = frame["supporting_evidence"]
    check = frame.get("cargo_check")
    e.need("node_selection" in images and isinstance(check,dict)
           and check.get("hashes_bound_at_capture") is True and check.get("status") == "consistent",
           "node and inspected material evidence required")
    e.need(Path(images["item_identity"]["path"]).parent.name.startswith("cargo-inspection-"),
           "use the original material inspection")


def match_fill(recorded, full):
    e.need(recorded.get("status") == "manual_fill_reserved" and full["order_state"] == "ready_to_pack",
           "reserve the empty box before selecting materials")
    empty = recorded["latest"]
    same_order(empty, full, True)
    e.need(empty["stock_quantity"] == full["stock_quantity"] and empty["cargo_check"] == full.get("cargo_check")
           and empty["supporting_evidence"]["item_identity"] == full["supporting_evidence"]["item_identity"],
           "different materials or stock after fill")


def expired_pack(root, node, moment, expected_hash):
    """Only re-inspect an expired preview that never reached a native submission."""
    from endfield_cargo_review import check_reservation
    target = path(root,node,moment)
    original = read_record(target,node,moment)
    e.verify_record_evidence(root,original)
    events = original["events"]
    e.need(original.get("transport") == "cloud" and original["status"] == "manual_pack_reserved"
           and [event["action"] for event in events] == ["reserve-fill","reserve"]
           and events[-1]["evidence"] == original["latest"] == original["before"]
           and e.sha(target.read_bytes()) == expected_hash,
           "Only the original unsubmitted full-box preview may be reviewed once")
    e.need(not any((root/"state").glob(f"endfield-cloud-depot-{day(moment)}-{node}-*"))
           and not list(target.parent.glob(target.name+".*")), "Prior depot submission or unresolved sidecar")
    e.need((moment-e.stamp(events[-1]["at"])).total_seconds()>300, "Reservation is still fresh")
    empty, full = (check_frame(root,x["evidence"],node,moment,transport="cloud") for x in events)
    fill_ready(empty)
    ready(full)
    match_fill({"status":"manual_fill_reserved","latest":empty},full)
    check_reservation(root,full)
    return full


def growing_parts(root, before, quote):
    """Two independent post-pack tooltip readings must establish ongoing production."""
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR
    from endfield_cargo_review import read_detail
    images = quote["supporting_evidence"]
    if "first_detail" not in images or quote["production_review"].get("cell") != [3,3]:
        return False
    read = RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=1).text_rec
    pairs = []
    for key in ("first_detail","item_identity"):
        with Image.open(e.contained(root,images[key]["path"])) as frame:
            name, listed, detail, volume = read_detail(frame,[3,3],read)
        if name != before["item_name"] or int(volume) != before["item_volume"]:
            return False
        pairs.append((int(listed),int(detail)))
    start, end = before["stock_quantity"], quote["stock_quantity"]
    first = pairs[0][1]
    return (pairs == [(first,first),(first,end)] and start - before["quantity"] < first < end
            and 2*(start-end) >= before["quantity"] and start <= 90000)


def producing_canisters(root, before, quote, initial):
    """An independent receipt route for a reopened native pack from a full warehouse."""
    from PIL import Image, ImageOps
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    if (before.get("node") != "WulingCity" or before.get("item_name") != "赤铜耐压罐"
            or before["stock_quantity"] != 90000 or before["capacity"] != 9000
            or before["item_volume"] != 50 or before["quantity"] != 180):
        return False
    read = RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=1).text_rec
    samples = []
    for key in ("first_detail", "item_identity"):
        ev = quote["supporting_evidence"][key]
        path = e.contained(root,ev["path"])
        crops = []
        with Image.open(path) as image:
            for box in ((444,229,566,267),(543,608,604,643)):
                crop = ImageOps.autocontrast(image.crop(box).convert("L"))
                if np.asarray(crop).mean() < 128:
                    crop = ImageOps.invert(crop)
                for scale in (3,4,5):
                    crops.append(np.asarray(crop.resize((crop.width*scale,crop.height*scale)).convert("RGB")))
        readings,_ = read(crops)
        if len(readings) != 6 or any(not score >= .95 for _,score in readings):
            return False
        if any(text != before["item_name"] for text,_ in readings[:3]):
            return False
        stock = {text for text,_ in readings[3:]}
        if len(stock) != 1 or not next(iter(stock)).isdigit():
            return False
        samples.append((path.stat().st_mtime,int(stock.pop())))
    (t1,one),(t2,two) = samples
    return (0 < t1-initial < t2-initial <= 300 and 12 <= t2-t1 <= 90
            and 89820 < one < two == quote["stock_quantity"] < 90000
            and 2*(one-89820) <= t1-initial+2 and 2*(two-one) <= t2-t1+2
            and 2*(two-89820) <= t2-initial+2)


def capped_valley_capsules(before, quote, review):
    """Narrow stock exception for a single reviewed full Valley capsule box."""
    sizes={"OriginiumSciencePark":8000,"OriginLodespring":13000,"PowerPlateau":14000}
    size=sizes.get(before.get("node"))
    return (size is not None and before.get("region")=="valleyiv"
            and before.get("item_name")=="精选荞愈胶囊" and before.get("item_volume")==50
            and before.get("capacity")==before.get("filled_volume")==size
            and before.get("quantity")==review.get("packed_quantity_seen")==size//50
            and before.get("stock_quantity")==quote.get("stock_quantity")==80000
            and review.get("capped_inventory_reviewed") is True
            and review.get("same_material_reviewed") is True
            and review.get("same_quote_reopened") is True
            and review.get("box_value")==size and review.get("cell") in ([1,1],[2,1]))


def same_valley_buyers(first, reopened):
    """Only the unused rows may animate. Compare the buyer names in their original slots."""
    def buyers(pic):
        buttons = pic.find("查看位置", (1050,135,1160,460))
        if len(buttons) not in (2, 3):
            return None
        names = []
        for i, button in enumerate(sorted(buttons, key=lambda item: item.center[1])):
            y = 163 + 84*i
            matches = pic.find(".+", (769,y-38,1050,y-7))
            if abs(button.center[1]-y) > 10 or len(matches) != 1:
                return None
            names.append(matches[0].text)
        if pic.find(".+", (770, 283 if len(names)==2 else 367, 1260, 455), .74):
            return None
        return names
    initial = buyers(first)
    return initial is not None and initial == buyers(reopened)


def wuling_powder_stock(panel):
    panel.one("武陵仓库",(170,113,304,169),.95)
    panel.one("背包",(757,113,879,169),.95)
    panel.one("砂叶粉末",(368,5,480,52),.95)
    label=panel.one(r"本地仓储\d{5}.*",(404,425,573,473),.95)
    count=panel.read((477,434,535,462),r"\d{5}",scales=(3,4,5),threshold=.95)
    e.need(label.text.removeprefix("本地仓储")[:5]==count,"Different warehouse digits")
    return int(count)


def powder_restock(root,before,quote,run):
    """Verify production separately from the net debit of a native, single packed box."""
    from daily_vision import Frame
    from endfield_coverage import quick_quote
    from endfield_cargo_review import read_powder
    from PIL import Image, ImageChops, ImageStat
    review=quote["production_review"]
    images=quote["supporting_evidence"]
    if (not powder_cargo(before) or not powder_cargo(quote)
            or before.get("filled_volume")!=before["capacity"]
            or review.get("packed_quantity_seen")!=before["quantity"]
            or review.get("same_quote_reopened") is not True
            or review.get("same_material_reviewed") is not True):
        return False
    initial=run/"after.png"
    reopened=e.contained(root,quote["evidence"]["path"])
    def image(key):
        return e.contained(root,images[key]["path"])
    paths=[initial,image("first_detail"),image("item_identity"),image("quoted_node"),reopened]
    times=[p.stat().st_mtime for p in paths]
    if (not all(x<y for x,y in zip(times,times[1:])) or not 3<=times[2]-times[1]<=120
            or times[2]-times[0]>900 or e.sha(initial.read_bytes())!=review["initial_bid_sha256"]):
        return False
    start=before["stock_quantity"]
    if review.get("exact_backpack_probes") is True:
        if before["node"] not in WULING:
            return False
        first,end=[wuling_powder_stock(Frame(p.read_bytes(),"endfield")) for p in paths[1:3]]
    else:
        readings=[]
        for p in paths[1:3]:
            name,listed,stock,volume=read_powder(p,review["cell"])
            if name!=POWDER or volume!="1" or int(listed)>int(stock):
                return False
            readings.append((int(listed),int(stock)))
        (listed,first),(same,end)=readings
        if not start-before["quantity"]<=listed==same<=first:
            return False
    if not powder_delta(start,before["quantity"],first,end,quote["stock_quantity"],times):
        return False
    packed=Frame((run/"before.png").read_bytes(),"endfield")
    packed.one(str(before["quantity"]),(215,606,309,646),.95)
    with Image.open(run/"before.png") as a, Image.open(e.contained(root,before["evidence"]["path"])) as b:
        diff=ImageChops.difference(a.convert("RGB"),b.convert("RGB"))
        if max(ImageStat.Stat(diff.crop((36,136,411,601))).mean)>4:
            return False
    node=Frame(paths[3].read_bytes(),"endfield")
    x=node.one(quote["node_name"],(30,220,1100,315)).center[0]
    node.one("查看报价",(x-40,555,x+210,625))
    bid=quick_quote(Frame(reopened.read_bytes(),"endfield"))
    if any(bid[k]!=quote["quick_quote"][k] for k in ("deposit","nominal_bid","screen_sha256")):
        return False
    Frame(initial.read_bytes(),"endfield").one(str(bid["deposit"]),(1110,598,1250,641),.97)
    with Image.open(initial) as a, Image.open(reopened) as b:
        diff=ImageChops.difference(a.convert("RGB"),b.convert("RGB"))
        return max(ImageStat.Stat(diff.crop((690,123,1260,460))).mean)<=4


def powder_delta(start, quantity, first, end, reported, times):
    return (0 <= start-quantity <= first < end == reported
            and 2*(start-end) >= quantity and end-first <= times[2]-times[1]+1
            and end-(start-quantity) <= times[2]-times[0]+1)


def bound_powder_quote(record):
    if record.get("stock_review",{}).get("method") != "native_quote_powder_restock":
        return None
    quotes=[r["evidence"] for r in record["events"] if r["action"]=="record-quote"]
    e.need(len(quotes)==1 and powder_cargo(quotes[0]),"Missing original powder quote")
    return quotes[0]


def confirmed_capped_quote(root, target, before, quote, *, growing=False, canisters=False):
    """A reopened, identical native quote can prove packing, never the gross inventory debit."""
    from maa_source import PINS
    from PIL import Image, ImageChops, ImageStat
    from endfield_cloud_regions import DEPOT_SUBMIT, reserved_pack_button
    review = quote.get("production_review") or {}
    if not isinstance(review,dict):
        return False
    valley=not growing and not canisters and capped_valley_capsules(before,quote,review)
    powder=powder_cargo(before)
    if not powder and not valley and (before["region"] != "wuling"
            or (not canisters and (before["node"] != "TestArea"
                or before["item_name"] != "灼铜装备原件" or before["item_volume"] != 500
                or before["quantity"] != 24 or before["capacity"] != 12000))
            or (not growing and not canisters and (before["stock_quantity"] != 90000 or quote["stock_quantity"] != 90000
                                 or review.get("capped_inventory_reviewed") is not True))
            or review.get("same_quote_reopened") is not True
            or review.get("packed_quantity_seen") != before["quantity"]):
        return False
    node = before["node"]
    day_id = before["game_day"]
    stem = root/"state"/f"endfield-cloud-depot-{day_id}-{node}-manual_pack_reserved.json"
    if (stem.with_name(stem.name.replace("manual_pack_reserved", "manual_transfer_reserved")).exists()
            or not stem.is_file()):
        return False
    entry, config = DEPOT_SUBMIT["manual_pack_reserved"]
    expected = reserved_pack_button(entry, config, before)
    expected["DotReservedDepotStart"] = {"next": [entry], "timeout": 3000}
    info = json.loads(stem.read_bytes())
    run = e.contained(root/"runs",info["run"])
    request = json.loads((run/"request.json").read_bytes())
    if (info.get("status") != "awaiting_order_review" or info["node"] != node
            or info["controller"] != "CloudWeb" or info["game_day"] != day_id
            or info["commit"] != PINS["endfield"][2] or info["entry"] != "DotReservedDepotStart"
            or info["override"] != expected
            or not all(request.get(k)==info[k] for k in ("controller","game_day","node","commit","entry","override","reservation_sha256"))
            or info["reservation_sha256"] != e.sha(target.read_bytes())
            or review.get("native_sha256") != e.sha(stem.read_bytes())):
        return False
    for role, name in (("before","before.png"),("request","request.json"),("after","after.png")):
        if e.sha((run/name).read_bytes()) != info[role+"_sha256"]:
            return False
    images = quote["supporting_evidence"]
    if powder:
        return powder_restock(root,before,quote,run)
    if valley:
        if (review.get("initial_bid_sha256")!=info["after_sha256"]
                or e.stamp(images["item_identity"]["captured_at"]).timestamp() <= (run/"after.png").stat().st_mtime):
            return False
        manifest=e.contained(root,before["supporting_evidence"]["item_identity"]["path"]).with_name("inspection.json")
        if json.loads(manifest.read_bytes()).get("cell") != review["cell"]:
            return False
    if growing and not growing_parts(root, before, quote):
        return False
    if canisters and not producing_canisters(root,before,quote,(run/"after.png").stat().st_mtime):
        return False
    roles = ("first_detail","item_identity","quoted_node") if growing or canisters else ("item_identity","quoted_node")
    stamps = [(run/"after.png").stat().st_mtime] + [e.stamp(images[k]["captured_at"]).timestamp()
             for k in roles] + [e.stamp(quote["evidence"]["captured_at"]).timestamp()]
    if not all(a<b for a,b in zip(stamps,stamps[1:])):
        return False
    # Match the original selected cargo and all original bid rows, including the deposit.
    for src, dst in (("before",before),("after",quote)):
        with Image.open(run/(src+".png")) as first, Image.open(e.contained(root,dst["evidence"]["path"])) as last:
            if first.size != last.size or first.size != (1280,720):
                return False
            diff = ImageChops.difference(first.convert("RGB"),last.convert("RGB"))
            if max(ImageStat.Stat(diff).mean)>12:
                return False
            regions = [(40,125,143,250),(86,593,385,682)] if src=="before" else [(0,70,135,134),(1100,608,1210,630),(692,125,1252,361)]
            if valley and src=="before":
                # The selected card has an animated outline. Match the selected count,
                # capsule, stock, full gauge and slider independently inside it.
                dx=74*(review["cell"][0]-1)
                regions=[(53+dx,146,109+dx,171),(53+dx,168,106+dx,208),(55+dx,225,101+dx,241),
                         (1100,94,1254,137),(86,593,385,682),(133,608,316,676)]
            elif valley:
                # A six-digit deposit shifts the animated ticket into the crop.
                # Verify both original numbers directly before excluding the icon.
                deposit = str(quote["quick_quote"]["deposit"])
                if len(deposit)==6 and max(ImageStat.Stat(diff.crop((1100,608,1210,630))).mean)>2:
                    from daily_vision import Frame
                    from endfield_coverage import quick_quote
                    for source in (run/"after.png",e.contained(root,dst["evidence"]["path"])):
                        f=Frame(source.read_bytes(),"endfield")
                        if (f.one(deposit,(1110,598,1249,641),.97).text != deposit
                                or f.read((1141,604,1247,638),r"[1-9]\d{5}",scales=(3,4,5),threshold=.96) != deposit):
                            return False
                    if quick_quote(f)["deposit"] != int(deposit):
                        return False
                    regions.remove((1100,608,1210,630))
                else:
                    regions.append((1100,590,1258,634))
                fourth=(692,361,1252,454)
                if max(ImageStat.Stat(diff.crop(fourth)).mean)>2:
                    from daily_vision import Frame
                    from endfield_coverage import quick_quote
                    import numpy as np
                    a,b=[Frame(p.read_bytes(),"endfield") for p in (run/"after.png",e.contained(root,dst["evidence"]["path"]))]
                    if not same_valley_buyers(a,b):
                        return False
                    for pic in (a,b):
                        if pic.one(str(quote["quick_quote"]["deposit"]),(1110,598,1249,641)).score<.97:
                            return False
                    # First capture is during the button animation. Both deposits
                    # must match above, only the reopened quote can authorize input.
                    if quick_quote(b)["deposit"]!=quote["quick_quote"]["deposit"]:
                        return False
                    # Inactive empty rows show moving diagonal stripes. Require
                    # the same blank placeholder and the bid rows above.
                    left,right=[np.asarray(pic.image.crop(fourth),float) for pic in (a,b)]
                    if (np.mean(abs(left-right))>4 or min(left.std(),right.std())<5 or
                            np.corrcoef(left.flatten(),right.flatten())[0,1]<.96):
                        return False
            if any(max(ImageStat.Stat(diff.crop(box)).mean)>2 for box in regions):
                return False
    return True


def replenishing_stock(before, quote):
    """Supervised quote review for a producing warehouse, never for new packs."""
    proof = quote.get("production_review")
    check = before.get("cargo_check")
    if (before.get("controller") != "CloudWeb" or quote.get("controller") != "CloudWeb"
            or before.get("region") != "wuling" or before["item_name"] != "赤铜耐压罐"
            or before.get("item_volume") != 50 or not isinstance(proof, dict)
            or proof.get("same_quote_reopened") is not True
            or proof.get("same_material_reviewed") is not True
            or proof.get("box_value") != before["capacity"]
            or proof.get("packed_quantity_seen") != before["quantity"]
            or proof.get("seconds_per_unit") != 2
            or not isinstance(check, dict) or check.get("status") != "consistent"
            or check.get("hashes_bound_at_capture") is not True
            or not Path(before["supporting_evidence"]["item_identity"]["path"]).parent.name.startswith("cargo-inspection-")):
        return False
    images = quote["supporting_evidence"]
    roles = ("initial_bid", "quoted_node", "stock_list", "first_detail", "item_identity")
    if not all(role in images for role in roles):
        return False
    frames = [before["evidence"], *(images[role] for role in roles), quote["evidence"]]
    times = [e.stamp(img["captured_at"]) for img in frames]
    if len({img["sha256"] for img in frames}) != len(frames) or any(
            a >= b for a, b in zip(times, times[1:])):
        return False
    start, end = before["stock_quantity"], quote["stock_quantity"]
    listed, first = proof.get("listed"), proof.get("first")
    if not (e.integer(listed) and e.integer(first)
            and start - before["quantity"] < listed < first < end < start):
        return False
    # Limit the observation to an unbroken, short window. The list is
    # cached, so compare fresh tooltip readings and retain the actual net
    # change separately from the number of units selected in the box.
    seconds = (times[5] - times[4]).total_seconds()
    elapsed = (times[5] - times[1]).total_seconds()
    # A two-second recipe sets an upper bound, not a promise of continuous
    # output. Allow one cycle in flight at the start of an observation.
    floor = start - before["quantity"]
    return (0 < elapsed <= 180 and 12 <= seconds <= 90
            and start - end >= before["quantity"] // 2
            and 2*(end-first) <= seconds + 2
            and 2*(listed-floor) <= (times[3]-times[1]).total_seconds() + 2
            and 2*(first-floor) <= (times[4]-times[1]).total_seconds() + 2
            and 2*(end-floor) <= elapsed + 2)


def posted(frame):
    e.need(frame.get("panel_title") == "我转交的委托", "transferred-order page required")
    transit = frame.get("order_state") == "in_transit"
    if transit:
        e.need(frame.get("controller")=="CloudWeb" and frame.get("publish_text")=="进行中"
               and frame.get("deposit_observed") is True and frame.get("tail_state")=="pending_delivery",
               "Require a live accepted order and separate deposit")
    else:
        e.need(frame.get("order_state") == "posted_waiting" and frame.get("publish_text")=="已发布"
               and frame.get("acceptance_text")=="等待接单中" and frame.get("tail_state")=="pending_acceptance",
               "published and waiting must both be confirmed")
    e.need(frame.get("tail_payment_received") is False, "an open order is not paid tail income")
    e.need(isinstance(frame.get("expiry_text"), str) and frame["expiry_text"].strip(), "record actual expiry text or explicitly not shown")
    e.need(frame.get("deposit_observed") is False or e.integer(frame.get("deposit_amount")), "deposit must be separately observed")
    if frame.get("deposit_observed") is True:
        e.need("deposit" in frame.get("supporting_evidence", {}), "deposit evidence required")


def verify_in_transit(root, target, frame, reservation):
    """An immediately accepted job no longer shows the waiting label."""
    from daily_vision import Frame
    from endfield_cloud_regions import DEPOT_SUBMIT, quick_quote
    from maa_source import PINS
    node=frame["node"]
    stamp=frame["game_day"]
    native=root/"state"/f"endfield-cloud-depot-{stamp}-{node}-manual_transfer_reserved.json"
    row=json.loads(native.read_bytes())
    run=e.contained(root/"runs",row["run"])
    entry,patch=DEPOT_SUBMIT["manual_transfer_reserved"]
    expected={**patch,"DotReservedDepotStart":{"next":[entry],"timeout":3000}}
    e.need(row["status"]=="awaiting_order_review" and row["node"]==node and row["game_day"]==stamp
           and row["controller"]=="CloudWeb" and row["commit"]==PINS["endfield"][2]
           and row["reservation_sha256"]==e.sha(target.read_bytes()) and row["override"]==expected
           and row["entry"]=="DotReservedDepotStart","Wrong native transfer")
    for key,file in (("request","request.json"),("before","before.png"),("after","after.png")):
        e.need(row[key+"_sha256"]==e.sha((run/file).read_bytes()),"Changed native transfer evidence")
    e.need(row["after_sha256"]==frame["supporting_evidence"]["deposit"]["sha256"]
           and frame["deposit_amount"]==quick_quote(reservation)["deposit"],"Different deposit")
    reward=Frame((run/"after.png").read_bytes(),"endfield")
    reward.one("获得奖励",(550,62,730,119))
    reward.one("武陵调度券" if node in WULING else "谷地调度券",(535,395,748,443))
    order=e.contained(root,frame["evidence"]["path"])
    e.need(order.stat().st_mtime>(run/"after.png").stat().st_mtime,"Order predates deposit")
    panel=Frame(order.read_bytes(),"endfield")
    panel.one("我转交的委托",(421,40,668,133))
    y=panel.one(r"\("+ (NODES|WULING)[node]+r"\)",(550,171,780,638)).center[1]
    panel.one("进行中",(781,y-23,1010,y+24))
    panel.one(frame["expiry_text"],(781,y+10,1010,y+51))


def same_order(before, after, require_cargo=False):
    for key in ("node", "region", "order_reference"):
        e.need(before[key] == after[key], "order identity changed")
    if require_cargo:
        for key in ("item_name", "quantity", "capacity", "item_volume"):
            e.need(before[key] == after[key], "cargo changed after the reserved review")
    e.need(e.stamp(before["evidence"]["captured_at"]) < e.stamp(after["evidence"]["captured_at"])
           and before["evidence"]["sha256"] != after["evidence"]["sha256"], "new ordered evidence required")


def legacy_guard(root, node, moment):
    state = Path(root)/"state"
    region = "valleyiv" if node in NODES else "wuling"
    names = [f"endfield-extras-{day(moment)}-delivery.{region}.{node}.0.attempt.json*",
             f"endfield-regional-{day(moment)}-delivery-jobs-{region}.attempt.json*"]
    e.need(not any(list(state.glob(name)) for name in names), "legacy node/region attempt exists; do not replay")
    # Existing ad-hoc summaries can be named after midnight: inspect their recorded game day.
    for run in (Path(root)/"runs").glob("endfield-extra-*"):
        files = [run] if run.is_file() else list(run.glob("*.json"))
        for f in files:
            if f.suffix != ".json": continue
            try: value = json.loads(f.read_text(encoding="utf-8-sig"))
            except (ValueError, OSError):
                raise e.Blocked("unreadable legacy extra receipt; inspect before reserving")
            if isinstance(value, list) and f.name in ("node-evidence.json","full-node-evidence.json"):
                # The old recycle recorder wrote two arrays beside its dated summary.
                try:
                    summary = json.loads((run/"summary.json").read_text("utf-8-sig"))
                    stamp = dt.date.fromisoformat(summary["game_day"])
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    raise e.Blocked("undated legacy node evidence; review original summary") from exc
                e.need(run.name == "endfield-extra-recycle-"+stamp.strftime("%Y%m%d")
                       and stamp.isoformat() < day(moment) and value
                       and all(isinstance(entry, str) if f.name == "node-evidence.json" else
                               isinstance(entry, dict) and isinstance(entry.get("name"), str)
                               and "game_day" not in entry and "day" not in entry for entry in value),
                       "unresolved legacy node evidence")
                continue
            e.need(isinstance(value, dict), "unknown legacy receipt structure")
            value_day = value.get("game_day", value.get("day"))
            e.need(value_day != day(moment), "same-day legacy extra receipt exists; inspect instead of replaying")
            if not value_day:
                e.need(day(moment).replace("-", "") not in str(f), "same-day unclassified legacy receipt")


def live_preflight(root, node, frame, moment, base, game_exe, inspect):
    e.need(not (Path(root)/"STOP").exists(), "STOP exists")
    legacy_guard(root, node, moment)
    e.need(base is not None, "--base required")
    manifest = json.loads((Path(base)/"interface.json").read_text(encoding="utf-8-sig"))
    e.need(manifest.get("version") == VERSION, "MaaEnd installation version changed")
    e.need(game_exe is not None and Path(game_exe).name.lower() == "endfield.exe", "exact game executable required")
    expected = Path(game_exe).resolve()
    def check():
        actual = inspect(); declared = frame.get("window", {})
        e.need(actual.get("foreground") is True and declared.get("foreground") is True, "game not foreground")
        for key in ("hwnd", "pid"):
            e.need(e.integer(declared.get(key), 1) and declared[key] == actual.get(key), "window/process changed")
        e.need("终末地" in actual.get("title", "") and "MAA" not in actual.get("title", "").upper(), "wrong game title")
        e.need(actual.get("title") == declared.get("title") and actual.get("client_size") == declared.get("client_size") == [1280, 720], "title/client area mismatch")
        e.need(Path(actual.get("executable", "")).resolve() == expected == Path(declared.get("executable", "")).resolve(), "executable mismatch")
        return actual
    first = check();e.need(check() == first, "foreground switched during reservation")


def read_record(target, node, moment):
    value = json.loads(target.read_text(encoding="utf8"))
    e.need(value.get("integrity_sha256") == e.seal(value)["integrity_sha256"], "ledger integrity mismatch")
    e.need(value.get("game") == "endfield" and value.get("node") == node and value.get("game_day") == day(moment), "ledger scope mismatch")
    return value


def status(root=ROOT, node=None, moment=None):
    moment = moment or now();rows=[]
    for key in ([node] if node else NODES):
        target=path(root,key,moment)
        if not target.exists(): rows.append({"node":key,"status":"not_recorded","replay_safe":False});continue
        r=read_record(target,key,moment);e.verify_record_evidence(root,r)
        rows.append({"node":key,"status":r["status"],"order_state":r.get("latest",{}).get("order_state"),
                     "tail_payment_received":False,"script_executed_game_action":False})
    return {"game":"endfield","game_day":day(moment),"nodes":rows,"live_state_checked":False}


def verify_unsubmitted_fill(root, target, record, frame, moment):
    """A cancelled selection can end as low stock, never as a successful shipment."""
    from daily_vision import Frame
    from endfield_daily import empty_tail_list
    from endfield_cargo_review import read_powder
    from endfield_daily_scope import enabled
    node=record["node"]
    e.need(enabled("sandleaf_only") and record["transport"]=="cloud"
           and record["status"]=="manual_fill_reserved"
           and [r["action"] for r in record["events"]]==["reserve-fill"]
           and record["latest"]["order_state"]=="empty_box"
           and record["events"][0]["evidence"]==record["latest"]
           and frame.get("previous_sha256")==e.sha(target.read_bytes())
           and frame.get("order_state")=="low_stock" and frame.get("item_name")==POWDER
           and frame.get("no_submission_reviewed") is True
           and not any((root/"state").glob(f"endfield-cloud-depot-{day(moment)}-{node}-*")),
           "Only a reviewed selection without any pack or transfer attempt can close as low stock")
    legacy_guard(root,node,moment)
    images=frame["supporting_evidence"]
    def original(shot):
        p=e.contained(root,shot["path"])
        e.need(abs(p.stat().st_mtime-e.stamp(shot["captured_at"]).timestamp())<1
               and e.stamp(record["events"][0]["at"])<e.stamp(shot["captured_at"]),
               "Need original evidence after the selection")
        return p
    empty_tail_list(original(images["transfer_list"]),"tail-"+frame["region"])
    overview=Frame(original(images["node_selection"]).read_bytes(),"endfield")
    x=overview.one(frame["node_name"],(30,220,1100,315)).center[0]
    overview.one(".*装箱设备已就绪.*",(x-40,493,x+210,556))
    overview.one("货物装箱",(x-40,558,x+210,623))
    empty=Frame(original(images["empty_box"]).read_bytes(),"endfield")
    empty.read((1187,104,1249,134),f"[O0]/{BOX_VOLUMES[node]}",scales=(3,4))
    empty.one("选择要放入的货物",(140,610,375,678))
    name,stock,local,volume=read_powder(original(frame["evidence"]),frame["cell"])
    e.need(name==POWDER and volume=="1" and stock==local and int(stock)==frame["stock_quantity"]
           and int(stock)<BOX_VOLUMES[node],"Powder stock does not prove a shortfall")


def record(root,node,action,review=None,base=None,game_exe=None,reason=None,moment=None,inspect=e.current_window,transport="pc"):
    moment=moment or now();target=path(root,node,moment)
    with e.pipeline_lock(root):
        updating=action in ("refresh-fill","record-quote","reserve-transfer","verify","mark-unknown","review-unsubmitted-fill")
        if transport == "cloud" and action == "reserve" and target.exists():
            updating = True
        if updating:
            e.need(target.exists(),"original reservation missing")
            r=read_record(target,node,moment)
            e.verify_record_evidence(root,r)
            e.need(r.get("transport", "pc") == transport, "reservation belongs to another transport")
            e.need(r["status"] in OPEN,"terminal/unknown attempt cannot be replayed")
        else:
            e.need(not list(target.parent.glob(target.name+'*')),"node already attempted this game day")
            r={"schema":1,"game":"endfield","game_day":day(moment),"node":node,"version":VERSION,
               "script_executed_game_action":False,"automation_live_validated":False,"tail_payment_received":False,"events":[]}
        if transport == "cloud":
            from maa_source import PINS
            r.update(transport="cloud", version=PINS["endfield"][1])
        if action=="mark-unknown":
            e.need(isinstance(reason,str) and reason.strip(),"reason required")
            r.update(status="submission_unknown",reason=reason)
        else:
            reserving = action in ("reserve-fill","refresh-fill","reserve","reserve-transfer")
            bound=bound_powder_quote(r) if action=="reserve-transfer" else None
            frame=check_frame(root,review,node,moment,fresh=reserving,transport=transport,recorded_quote=bound)
            if reserving:
                if action in ("reserve-fill","refresh-fill"):
                    e.need(transport == "cloud", "material holds are cloud only")
                    fill_ready(frame)
                    if action=="refresh-fill":
                        digest=frame.get("unsubmitted_pack_sha256")
                        previous=expired_pack(root,node,moment,digest)
                        same_order(previous,frame,True)
                        shots=frame["supporting_evidence"]
                        item=e.contained(root,shots["item_identity"]["path"])
                        manifest=json.loads(item.with_name("inspection.json").read_bytes())
                        e.need(manifest.get("unsubmitted_pack_sha256")==digest
                               and frame.get("no_submission_reviewed") is True
                               and frame.get("empty_transfer_list_reviewed") is True
                               and frame.get("renewed_node_authorization") is True
                               and "transfer_list" in shots
                               and e.stamp(r["events"][-1]["at"])<e.stamp(shots["transfer_list"]["captured_at"])
                               <e.stamp(shots["node_selection"]["captured_at"])<e.stamp(shots["item_identity"]["captured_at"])
                               <e.stamp(frame["evidence"]["captured_at"]),
                               "Review the empty transfer list, same node, new tooltip and fresh empty box")
                else:
                    ready(frame)
                if transport == "cloud" and action == "reserve" and (
                        updating or frame["order_state"] == "ready_to_pack"):
                    match_fill(r, frame)
                if action=="reserve-transfer":
                    e.need(r["status"]=="quote_recorded" and frame["order_state"]=="quoted_unpublished","quote reservation out of order")
                    same_order(r["latest"],frame,True)
                    if r.get("stock_review"):
                        e.need(all(r["latest"].get(k) == frame.get(k) for k in (
                            "stock_quantity","production_review","supporting_evidence")),
                            "replenishment proof changed after the quote")
                if transport == "cloud":
                    from endfield_daily_scope import enabled
                    if enabled("sandleaf_only"):
                        e.need(powder_cargo(frame) and enabled("quick_transfer"),
                               "Only 砂叶粉末 full boxes for white quick transfer are authorized")
                    if frame["order_state"] == "quoted_unpublished" and enabled("quick_transfer"):
                        from endfield_cloud_regions import quick_quote
                        quick_quote(frame, r["latest"] if action == "reserve-transfer" else None)
                    if action in ("reserve-fill","refresh-fill") or (action == "reserve" and frame["order_state"] == "ready_to_pack"):
                        from endfield_cargo_review import check_reservation
                        check_reservation(root,frame)
                    from endfield_cloud import shared_root, verify, controller, capture, cloud_attempts
                    from endfield_mxu_basic import match_review
                    from project_paths import require_execution
                    import uuid
                    e.need(shared_root().resolve() == Path(root).resolve(), "existing shared runtime required")
                    require_execution("endfield")
                    e.need(not (root/"STOP").exists(), "STOP exists")
                    legacy_guard(root, node, moment)
                    from endfield_cloud import prior_attempts
                    e.need(not [other for other in prior_attempts(root,day(moment),"transfer-"+node)
                                if other != target], "resolve other operations first")
                    tail = "tail-" + frame["region"]
                    e.need(any(row["step"] == tail and row["status"] in ("observed", "visually_verified")
                               for row in cloud_attempts(root, day(moment))), "check this region's tail payments first")
                    src = verify("endfield")
                    import os
                    os.environ["MAAFW_BINARY_PATH"] = str(src / "deps/bin")
                    from maa.toolkit import Toolkit
                    Toolkit.init_option(str(root / "cache/endfield-cloud"))
                    image = capture(controller(src), root / "evidence" / ("cloud-transfer-" + uuid.uuid4().hex + ".png"))
                    match_review(image, e.contained(root, frame["evidence"]["path"]))
                else:
                    live_preflight(root,node,frame,moment,base,game_exe,inspect)
                if action in ("reserve-fill","refresh-fill"):
                    r["status"] = "manual_fill_reserved"
                else:
                    r["status"]="manual_pack_reserved" if frame["order_state"]=="ready_to_pack" else "manual_transfer_reserved"
                    r.setdefault("before",frame)
            elif action=="record-quote":
                e.need(r["status"]=="manual_pack_reserved" and frame.get("order_state")=="quoted_unpublished","quote step out of order; do not pack an existing quote")
                ready(frame);same_order(r["latest"],frame,True)
                if transport == "cloud":
                    from endfield_daily_scope import enabled
                    if enabled("quick_transfer"):
                        from endfield_cloud_regions import quick_quote
                        quick_quote(frame)
                prior = r["latest"]
                if prior["stock_quantity"] - prior["quantity"] != frame["stock_quantity"]:
                    capped = (transport == "cloud" and confirmed_capped_quote(root,target,prior,frame))
                    growing = (transport == "cloud" and not capped and frame.get("production_review",{}).get("cell") == [3,3]
                               and confirmed_capped_quote(root,target,prior,frame,growing=True))
                    cans = (transport == "cloud" and node == "WulingCity"
                            and frame.get("production_review",{}).get("exact_backpack_probes") is True
                            and confirmed_capped_quote(root,target,prior,frame,canisters=True))
                    e.need(transport == "cloud" and (capped or growing or cans or replenishing_stock(prior, frame)),
                           "stock delta does not match the reserved cargo")
                    from endfield_cargo_review import check_reservation
                    check_reservation(root, prior)
                    for image in [frame["evidence"], *frame["supporting_evidence"].values()]:
                        created = e.contained(root, image["path"]).stat().st_mtime
                        e.need(abs(e.stamp(image["captured_at"]).timestamp() - created) < 1,
                               "stock review timestamps must match original images")
                    r["stock_review"] = {"method":"native_quote_powder_restock" if powder_cargo(prior) else "native_quote_capped_stock" if capped else ("native_quote_growing_parts" if growing else "native_quote_canisters" if cans else "supervised_replenishment"),
                        "net_decrease":prior["stock_quantity"] - frame["stock_quantity"],
                        "selected":prior["quantity"], "exact_debit_observed":False}
                r["status"]="quote_recorded"
            elif action in ("verify","observe"):
                posted(frame)
                if frame["order_state"]=="in_transit":
                    e.need(action=="verify" and transport=="cloud" and r["status"]=="manual_transfer_reserved",
                           "Only a submitted CloudWeb transfer can be in transit")
                    verify_in_transit(root,target,frame,r["latest"])
                if action=="verify":
                    e.need(r["status"]=="manual_transfer_reserved","transfer was not reserved")
                    same_order(r["latest"],frame)
                    quote = r["latest"].get("quick_quote")
                    if quote and frame.get("deposit_observed") is True:
                        e.need(frame.get("deposit_amount") == quote["deposit"], "Posted deposit differs from the reviewed quote")
                r["status"]="manual_transferred_pending" if action=="verify" else "already_transferred_observed"
            elif action=="review-unsubmitted-fill":
                e.need(transport=="cloud" and frame.get("blocked_reason"),"Require cloud shortfall review")
                verify_unsubmitted_fill(root,target,r,frame,moment)
                r["status"]="blocked_observed"
            elif action=="observe-blocked":
                e.need(frame.get("order_state") in ("low_stock","partially_packed","unknown"),"explicit blocked order state required")
                e.need(isinstance(frame.get("blocked_reason"),str) and frame["blocked_reason"].strip(),"blocked reason required")
                r["status"]="blocked_observed"
            else: raise e.Blocked("unsupported journal action")
            r["latest"]=frame
        r["events"].append({"action":action,"at":moment.isoformat(),"status":r["status"],"evidence":review if review else None})
        e.save(target,r,exclusive=not updating)
        return e.seal(r)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport",choices=("pc","cloud"),default="pc");parser.add_argument('--node',choices=tuple(NODES | WULING));m=parser.add_mutually_exclusive_group()
    actions=('status','reserve-fill','refresh-fill','reserve','record-quote','reserve-transfer','verify','observe','observe-blocked','review-unsubmitted-fill','mark-unknown','execute')
    for action in actions:m.add_argument('--'+action,action='store_true')
    parser.add_argument('--review',type=Path);parser.add_argument('--base',type=Path);parser.add_argument('--game-exe',type=Path);parser.add_argument('--reason')
    args=parser.parse_args(argv)
    try:
        if args.execute:raise e.Blocked('No automatic game input backend. Supervised journal only; no task submitted.')
        action=next((a for a in actions if getattr(args,a.replace('-','_'))),None)
        if action=='status':out=status(ROOT,args.node)
        elif action is None:
            out={'game':'endfield','nodes':NODES,'automatic_execution':False,'default':'offline_plan',
                 'steps':['inspect node/order/material/stock','reserve empty cloud box before filling','reserve before packing next step','reuse an existing quote','reserve transfer once','manually use white quick transfer','verify published and waiting'],
                 'forbidden':['yellow start transport','navigation','tail claim','repack an existing quote','retry unknown submission']}
        else:
            e.need(args.node is not None,'--node required')
            review=None
            if action!='mark-unknown':
                e.need(args.review is not None,'--review required');review=json.loads(args.review.read_text(encoding='utf-8-sig'))
            out=record(ROOT,args.node,action,review,args.base,args.game_exe,args.reason,transport=args.transport)
        print(json.dumps(out,ensure_ascii=False,indent=2));return 0
    except (e.Blocked,OSError,ValueError,KeyError,TypeError) as error:
        print(json.dumps({'status':'blocked','reason':str(error),'script_executed_game_action':False},ensure_ascii=False));return 2


if __name__=='__main__':raise SystemExit(main())
