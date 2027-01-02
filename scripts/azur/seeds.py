"""Buy the available stock of seeds, one confirmed offer at a time."""
from functools import cache
import json
import math
import re
import time

from azur_cloud import close_receipt_point, words, world
from azur_map import Atlas, MARKERS
from prepare_azur_assets import asset
from project_paths import PROJECT, config_path


def prepare_home(download=False):
    hashes = json.loads((PROJECT / "policies/azur-home-tiles.json").read_text("utf-8"))
    for name, sha in hashes.items():
        asset(MARKERS / "home-nav-tiles", name, f"https://ap-tiles.csxylic.com/701001/2/{name}", sha, download)


@cache
def home_atlas():
    from PIL import Image
    prepare_home()
    overview = Image.new("RGB", (2048, 2048))
    for x in range(4):
        for y in range(4):
            with Image.open(MARKERS / "home-nav-tiles" / f"{x}_{y}.webp") as tile:
                overview.paste(tile, (x*512, y*512))
    return Atlas.from_overview(overview, "701001", 8192)


def texts(frame, roi):
    return [(r["text"].replace(" ", ""), r["center"]) for r in words(frame, roi) if r["score"] >= 0.65]


def exact(rows, *names):
    hits = [xy for t, xy in rows if t in names]
    return hits[0] if len(hits) == 1 else None


def shop_open(frame):
    return exact(texts(frame, (220, 126, 680, 226)), "栗栗花小铺", "栗栗种子铺")


def single_item_mode(frame):
    from PIL import ImageStat
    labels = texts(frame, (445, 929, 860, 1058))
    on, off = exact(labels, "开启"), exact(labels, "关闭")
    if not on or not off or not exact(labels, "批量购买"):
        return None
    gray = frame.convert("L").resize((1920, 1080))
    def brightness(point):
        x, y = map(round, point)
        return ImageStat.Stat(gray.crop((x-20, y-12, x+21, y+13))).mean[0]
    difference = brightness(off) - brightness(on)
    if abs(difference) > 40:
        return difference > 0, off


def merchant_prompt(frame):
    from azp.screen_semantics import read_interact_prompt
    prompt=read_interact_prompt(frame)
    if not prompt["has_interact_f"]:
        # The two-option merchant menu may hide the F glyph. Require both
        # distinct rows at the interaction position, not a distant nameplate.
        options = texts(frame,(1140,510,1550,700))
        store = exact(options, "栗栗花小铺", "栗栗种子铺")
        talk = exact(options, "栗栗花")
        return bool(store and talk and abs(store[0]-talk[0]) < 105
                    and 30 < talk[1]-store[1] < 90 and home_field(frame))
    label=prompt["primary"]
    if any(t in label for t in ("栗栗花小铺","栗栗种子铺","栗栗花")):
        return True
    return label in ("交谈","对话") and bool(exact(texts(frame,(340,160,1500,805)),"栗栗花"))


def home_field(frame):
    labels=" ".join(t for t,_ in texts(frame,(1580,675,1900,836)))
    return "家园中枢" in labels and "离开家园" in labels


def home_map_position(client, atlas):
    from azur_navigation import position
    client.key("m")
    def home_map(im):
        return exact(texts(im,(780,0,1140,110)), "家园")
    client.wait(home_map,timeout=10,description="named home map")
    xy,inliers=position(client,atlas)
    client.key("esc")
    frame=client.wait(home_field,timeout=10,description="home field after map position")
    return xy,frame


SHOP = (4061.1, 3284.6)  # Public marker 701301
STEPS = ("w", "wd", "d", "ds", "s", "sa", "a", "aw")


def walk_heading(start, end, keys):
    # The arrow turns with the avatar, not the camera. Recover the camera
    # axis from actual displacement while keeping the camera still.
    dx, dy = end[0]-start[0], end[1]-start[1]
    return (math.degrees(math.atan2(dx, -dy))-45*STEPS.index(keys)) % 360


def shop_step(xy, camera, stalls):
    distance = math.dist(xy, SHOP)
    bearing = math.degrees(math.atan2(SHOP[0]-xy[0], xy[1]-SHOP[1]))
    if camera is None:
        return "w", .4
    index = round((bearing-camera)/45)
    if stalls:
        index += 1 if stalls % 2 else -1
    return STEPS[index % 8], min(.48 if stalls else 1.25, max(.14, distance/75))


def find_merchant(client, frame):
    from azp.minimap import estimate_player_heading
    from azur_cloud import output
    atlas = home_atlas()
    camera = previous = None
    stalls = scans = 0
    for _ in range(24):
        if merchant_prompt(frame):
            return frame
        if not home_field(frame):
            raise RuntimeError("Expected the home field before seed navigation")
        xy, frame = home_map_position(client, atlas)
        if merchant_prompt(frame):
            return frame
        distance = math.dist(xy, SHOP)
        if previous is not None:
            moved = math.dist(xy, previous)
            if moved > 125:
                raise RuntimeError("Inconsistent home map positions")
            if moved >= 5:
                camera = walk_heading(previous, xy, keys)
            stalls = 0 if distance < math.dist(previous, SHOP)-3 else stalls+1
        if stalls >= 5:
            raise RuntimeError("Cannot advance to the seed merchant on this route")
        client.check()
        if distance <= 13:
            # At the stall, inspect the prompt from different angles without
            # walking through the vendor or interacting with another NPC.
            if scans >= 8:
                raise RuntimeError("Seed merchant prompt missing at destination")
            if not client.backend.turn_camera(240,0,gw=client.window):
                raise RuntimeError("Home camera scan failed")
            scans += 1
            previous = camera = None
        else:
            keys, duration = shop_step(xy, camera, stalls)
            if camera is None:
                heading = estimate_player_heading(frame)
                if heading is not None:
                    keys, _ = shop_step(xy, heading, 0)
            output({"merchant_approach":{"distance_on_atlas":round(distance),
                    "keys":keys,"seconds":round(duration,2),"stalls":stalls}})
            if not client.backend.hold_keys(list(keys), duration, gw=client.window):
                raise RuntimeError("Home movement failed")
            previous = xy
        time.sleep(.65)
        frame = client.frame()
    raise RuntimeError("Seed shop approach limit reached")


def enter_shop(client):
    from azp.vision import is_confirm_dialog
    frame=client.frame()
    if shop_open(frame):
        if close_receipt_point(frame) or quote(frame)["button"]:
            raise RuntimeError("Review the open seed basket or reward first")
        if (single_item_mode(frame) or (False,))[0] and not quote(frame)["button"]:
            return
        client.key("esc")
        frame=client.wait(lambda im:not shop_open(im))
    if not merchant_prompt(frame):
        if not home_field(frame):
            if not world(frame):
                raise RuntimeError("World or home field required for the seed shop")
            client.key("h")
            dialog=client.wait(is_confirm_dialog,description="enter home")
            rows=texts(dialog,(350,270,1580,810))
            confirm=exact(rows,"确认","确定")
            if not confirm or not any("家园" in t and "离开" not in t for t,_ in rows):
                raise RuntimeError("Home entry confirmation unreadable")
            client.click(confirm)
            frame=client.wait(lambda im:home_field(im) or merchant_prompt(im),timeout=40,description="home island")
        find_merchant(client,frame)
    client.key("f")
    def option(im):
        return exact(texts(im,(920,390,1870,940)),"栗栗花小铺","购买种子","打开商店","商店")
    frame=client.wait(lambda im:shop_open(im) or option(im),description="seed merchant")
    if not shop_open(frame):
        client.click(option(frame))
        client.wait(shop_open)


def number(rows):
    values = [int(t.replace(",", "")) for t, _ in rows if re.fullmatch(r"[0-9][0-9,]*", t)]
    return values[0] if len(values) == 1 else None


def quota(rows):
    for text,(x,y) in rows:
        label = re.fullmatch(r"(本日|每日|永久|本周)限购[:：]?(\d*)",text)
        if not label:
            continue
        # Some OCR runs return an overlapping label ending in the first digit
        # plus a separate box containing the entire count.
        digits = [n for n,(nx,ny) in rows if n.isdigit() and 0 < nx-x < 100 and abs(ny-y)<12]
        if len(digits)==1 and digits[0].startswith(label[2]):
            return label[1],int(digits[0])
        if label[2] and not digits:
            return label[1],int(label[2])
    return None


def seed_name(text):
    text = re.sub(r"""["'“”‘’]""", "", text)
    name = re.fullmatch(r"([\u4e00-\u9fff]+种子)(?:[*×xX]?\d+(?:[.…]+)?|[*×.…]+)?", text)
    return name[1] if name else None


def offers(rows):
    """Pair each seed label with its own card's quota and price, including shifted rows."""
    result = []
    for label, (x, y) in rows:
        name = seed_name(label)
        if not name or not 246 <= y <= 961:
            continue
        card = [(t, xy) for t, xy in rows if abs(xy[0]-x) < 78]
        available = quota([(t, xy) for t, xy in card if 104 < xy[1]-y < 150])
        prices = [(t, xy) for t, xy in card if 154 < xy[1]-y < 194]
        from .seed_shelf import price_text
        values = [price_text(t) for t,_ in prices if price_text(t) is not None]
        price = values[0] if len(values)==1 else None
        if available and available[1] and price is not None:
            result.append({"name": name, "label": label, "price": price, "limit": available[0],
                           "stock": available[1], "xy": (x, y)})
    return result


def ensure_shop_mode(client):
    frame = client.wait(single_item_mode, description="seed shop batch selector")
    single, off = single_item_mode(frame)
    if not single:
        client.click(off)
        frame = client.wait(lambda im: (single_item_mode(im) or (False,))[0],
                            description="single-item seed shopping")
    return frame


def balance_reading(frame):
    from .seed_shelf import coin, wallet
    if not coin(frame,(1622,13,1695,77)):
        return None
    values = [w for t,_ in texts(frame,(1690,12,1822,78)) if (w:=wallet(t)) is not None]
    return values[0] if len(values)==1 else None


def quote(frame):
    from .seed_shelf import price_text,coin
    labels = [t for t,_ in texts(frame,(1195,712,1630,790))]
    titles = [t for t in labels if seed_name(t)]
    prices = [price_text(t) for t,_ in texts(frame,(1117,973,1300,1044)) if price_text(t) is not None]
    cost=prices[0] if len(prices)==1 else None
    if cost and not coin(frame,(1056,979,1134,1034)):
        cost=None
    wallet=balance_reading(frame)
    return {"title":labels[0] if len(labels)==1 else None,
            "name":titles[0] if len(titles)==1 else None,
            "quantity":number(texts(frame,(1420,879,1558,945))),
            "cost":cost,"wallet":wallet,"balance":wallet["minimum"] if wallet else None,
            "quota":quota(texts(frame,(1610,715,1808,791))),
            "button":exact(texts(frame,(1470,969,1810,1042)),"全部购买","购买","免费获取")}


def validate_quote(q, offer, quantity):
    return (q["name"] is not None and seed_name(q["name"]) == offer["name"] and q["button"]
            and q["quantity"] == quantity and q["cost"] == offer["price"]*quantity
            and q["balance"] is not None and q["balance"] >= q["cost"])


def inspect_offer(client, offer):
    """Use a complete single-item detail when the shelf truncates a title, stock or price."""
    client.click(offer["xy"])
    frame=client.wait(lambda im: quote(im)["button"],timeout=10,description="individual shop detail")
    q=quote(frame)
    title=seed_name(q["name"] or "")
    limit=q["quota"]
    if not title and q["title"] and q["title"]==offer["label"] and not any(
            mark in q["title"] for mark in ("种子","…",".")):
        return frame,dict(offer,label=q["title"],state="other")
    if (not title or not limit or not q["quantity"] or q["cost"] is None
            or q["cost"] % q["quantity"] or not q["wallet"]):
        return frame,None
    price=q["cost"]//q["quantity"]
    if ((offer["name"] and title!=offer["name"]) or (offer["price"] is not None and offer["price"]!=price)
            or (offer["stock"] is not None and (offer["limit"],offer["stock"])!=limit)):
        return frame,None
    return frame,dict(offer,name=title,label=q["name"],limit=limit[0],stock=limit[1],price=price,state="available")


def open_offer(client, offer):
    client.click(offer["xy"])
    def selected(im):
        q=quote(im)
        title=seed_name(q["name"] or "")
        return (title and (not offer["name"] or title==offer["name"])
                and q["quota"]==(offer["limit"],offer["stock"]) and q["button"])
    frame=client.wait(selected,timeout=8,description=f"seed details for {offer['label']}")
    q=quote(frame)
    return frame,dict(offer,name=seed_name(q["name"]),label=q["name"])


def verify_purchase(quoted, remaining, counts, units, cost, stock_verified=False):
    if not remaining:
        raise RuntimeError("Seed wallet not readable after purchase")
    before, after = quoted["exact"], remaining["exact"]
    if before is not None and after is not None and after != before-cost:
        raise RuntimeError("Exact home-coin debit does not match seed quote")
    if counts and counts != [units]:
        raise RuntimeError("The reward quantity differs from the quoted seed order")
    if counts != [units] and not stock_verified:
        raise RuntimeError("No seed quantity or matching stock change on the purchase receipt")


def pending_product(key, row):
    """Only a complete order title matching the recorded SKU identifies a hold."""
    intent = row.get("intent")
    item = intent.get("item") if isinstance(intent, dict) else None
    match = re.fullmatch(r"([\u4e00-\u9fff]+种子)(?:[*×xX]?[1-9]\d*)?", item) if isinstance(item,str) else None
    if not match or not key.startswith("seed/" + match[1] + "/"):
        raise RuntimeError("Cannot identify unresolved seed order: " + key)
    return match[1]


def pending_orders(journal, *, reserved=None):
    """Identify holds by the original order, never by a shelf position."""
    from .state import unresolved_keys
    orders = []

    def collect(day, rows, exclude=None):
        if not isinstance(rows,dict) or any(not isinstance(row,dict) for row in rows.values()):
            raise RuntimeError("Invalid seed order ledger")
        for key in unresolved_keys(rows):
            if key == exclude:
                continue
            if key == "home-shop":
                raise RuntimeError("Unresolved seed shop submission without a single product")
            if key.startswith("seed/"):
                orders.append(dict(day=day, key=key, name=pending_product(key, rows[key]),
                                   intent=rows[key]["intent"], status=rows[key]["status"]))

    collect(str(journal.path.stem).removeprefix("daily-"), journal.rows, reserved)
    for path in journal.path.parent.glob("daily-????-??-??.json"):
        if path.name < journal.path.name:
            collect(path.stem[6:], json.loads(path.read_text("utf-8-sig")))
    return orders


def daily_packs():
    """Only explicitly configured shop packs may use independent daily quotas."""
    data = json.loads(config_path("azur-seed-daily.json").read_text("utf-8-sig"))
    packs = data.get("daily_packs") if isinstance(data, dict) else None
    if not isinstance(packs, dict) or any(
        not re.fullmatch(r"[\u4e00-\u9fff]+种子", name)
        or not isinstance(pack, dict) or set(pack) != {"pack_size", "price"}
        or any(type(n) is not int or n <= 0 for n in pack.values())
        for name, pack in packs.items()
    ):
        raise ValueError("Invalid daily seed pack configuration")
    return packs


def matches_daily_pack(name, pack, limit, price, title):
    return (limit in ("本日", "每日") and price == pack["price"]
            and re.fullmatch(re.escape(name) + r"[*×xX]?" + str(pack["pack_size"]), title or "") is not None)


def seed_holds(journal, orders, *, reserved=None):
    """Keep every receipt. Only a different day's matching pack can be reconsidered."""
    from datetime import date
    if not orders:
        return set(), {}
    today = date.fromisoformat(journal.path.stem.removeprefix("daily-"))
    configured = daily_packs()
    held, recheck = set(), {}
    for order in orders:
        name, intent = order["name"], order["intent"]
        pack = configured.get(name)
        parts = order["key"].split("/")
        packages = intent.get("packages")
        if (not pack or date.fromisoformat(order["day"]) >= today or len(parts) != 4
                or parts[3] != str(pack["price"])
                or not matches_daily_pack(name, pack, parts[2], pack["price"], intent["item"])
                or type(packages) is not int or packages <= 0
                or intent.get("units") != packages * pack["pack_size"]
                or intent.get("spent") != packages * pack["price"]
                or any(k != reserved and k.startswith(f"seed/{name}/") for k in journal.rows)):
            held.add(name)
        else:
            recheck[name] = pack
    return held, {name: pack for name, pack in recheck.items() if name not in held}


def offer_held(offer, held, recheck):
    name = offer["name"]
    return name in held or (name in recheck and not matches_daily_pack(
        name, recheck[name], offer.get("limit"), offer.get("price"), offer.get("label")))


def held_seed_names(journal, *, reserved=None, offer=None):
    held, recheck = seed_holds(journal, pending_orders(journal, reserved=reserved), reserved=reserved)
    names = held.union(recheck)
    if offer and not offer_held(offer, held, recheck):
        names.discard(offer["name"])
    return names


def empty_shelf(frame):
    """Shop open in single-item mode with no selected basket or reward."""
    if not shop_open(frame) or close_receipt_point(frame) or not (single_item_mode(frame) or (False,))[0]:
        return False
    q = quote(frame)
    return all(q.get(k) is None for k in ("name","quantity","cost","quota","button"))


def review_holds(orders, day, samples):
    reviews = []
    for order in orders:
        sku = order["name"]
        # A free single unit and a priced multipack can share a shelf title.
        # Match the original quote for observation only. Holds still cover all packs.
        def pack(title):
            return re.sub(r"[*×xX]", "", title)
        matches = [[c for c in cards if c["name"]==sku
                    and pack(c["label"])==pack(order["intent"]["item"])
                    and order["key"].split("/")[2:4]==[c["limit"],str(c["price"])]]
                   for cards in samples]
        state = "unconfirmed"
        stock = None
        if len(matches)==2 and all(len(row)==1 for row in matches):
            a,b = (row[0] for row in matches)
            if all(a[k]==b[k] for k in ("state","limit","price","stock")):
                stock = a["stock"]
                if order["day"] != day:
                    state = "different_game_day"
                elif (a["state"]=="available" and a["limit"] in ("本日","每日")
                      and type(stock) is int and stock>0 and stock==order["intent"].get("stock_before")):
                    state = "same_day_quota_unchanged"
        reviews.append(dict(game_day=order["day"],order=order["key"],product=sku,
                            observation=state,visible_stock=stock,do_not_replay=True))
    return reviews


def inspect_seed_shop(client, journal):
    """Navigation and two observations only. Never select an offer or clear a reservation."""
    from .daily_tasks import daily_field
    from .seed_shelf import shelf_cards
    from .state import frame_file
    from runner import game_day
    from uuid import uuid4
    day = game_day()
    orders = pending_orders(journal)
    enter_shop(client)
    folder = journal.root/"evidence/azur"/("seed-review-"+uuid4().hex)
    samples = []
    for i in range(2):
        time.sleep(.8)
        frame = client.frame()
        if not empty_shelf(frame) or journal.path.stem != "daily-"+day or game_day()!=day:
            raise RuntimeError("Seed review needs the same empty basket and game day")
        cards = shelf_cards(frame,texts(frame,(88,239,824,975)),seed_name,quota)
        if not cards:
            raise RuntimeError("No readable seed shelf")
        samples.append(cards)
        frame_file(frame,folder/f"shelf-{i}.png")
    if not empty_shelf(client.frame()) or game_day()!=day:
        raise RuntimeError("Review stopped before closing the seed shelf")
    client.key("esc")
    after = client.wait(lambda im: not shop_open(im) and daily_field(im),timeout=15,
                        description="field after seed review")
    return journal.observe("home-shop-review",after,status="partial" if orders else "verified",
                           held_orders=review_holds(orders,day,samples),shelf_evidence=str(folder),
                           shelf_closed=True,purchase_submitted=False)


def buy_offer(client,journal,frame,offer,quantity):
    from runner import game_day
    from pathlib import Path
    from .state import frame_file
    price, stock = offer["price"], offer["stock"]
    key=f"seed/{offer['name']}/{offer['limit']}/{price}"
    if offer["name"] in held_seed_names(journal, offer=offer):
        raise RuntimeError("Unresolved purchase for this seed")
    while key in journal.rows:
        journal.require_resolved(key)
        prior=journal.rows[key]
        if prior.get("status")!="verified" or prior.get("unbought")!=stock:
            raise RuntimeError("Seed stock disagrees with its last verified order: "+offer["name"])
        key += f"/remaining-{stock}"

    q=quote(frame)
    if q["quantity"] != quantity:
        maximum=exact(texts(frame,(1690,880,1778,950)),"MAX","最大")
        if not maximum:
            raise RuntimeError("Seed MAX control is unreadable")
        client.click(maximum)
        frame=client.wait(lambda im: number(texts(im,(1420,879,1558,945))) in (stock,quantity),description="seed quantity")
        if quote(frame)["quantity"] > quantity:
            minimum=exact(texts(frame,(1217,880,1293,950)),"MIN","最小")
            if not minimum:
                raise RuntimeError("Seed MIN control is unreadable")
            client.click(minimum)
            frame=client.wait(lambda im:number(texts(im,(1420,879,1558,945)))==1)
            for n in range(2,quantity+1):
                client.click((1687,916))
                frame=client.wait(lambda im:number(texts(im,(1420,879,1558,945)))==n)
    frame=client.frame()
    q=quote(frame)
    if (not shop_open(frame) or not (single_item_mode(frame) or (False,))[0]
            or q["quota"]!=(offer["limit"],stock) or not validate_quote(q,offer,quantity)):
        raise RuntimeError("Seed details, currency, quantity or price changed before checkout")
    pack=re.fullmatch(r"[\u4e00-\u9fff]+种子(?:[*×xX]?(\d+))?",q["name"])
    if not pack:
        raise RuntimeError("Seed package size unreadable in the full detail title")
    live_offer = dict(offer, label=q["name"])
    if offer["name"] in held_seed_names(journal, offer=live_offer):
        raise RuntimeError("Daily seed pack changed before checkout")
    units=quantity*int(pack[1] or 1)
    intent={"item":q["name"],"packages":quantity,"units":units,"spent":q["cost"],"stock_before":stock,
            "unbought":stock-quantity,"balance_before":q["wallet"]["display"]}

    def purchase():
        if journal.path.stem != "daily-"+game_day():
            raise RuntimeError("Game day changed before seed checkout")
        # submit() has now reserved this exact order. Reject any concurrent ledger change.
        if (json.loads(journal.path.read_bytes()) != journal.rows
                or journal.rows[key].get("status") != "pending"
                or journal.rows[key].get("intent") != intent
                or offer["name"] in held_seed_names(journal, reserved=key, offer=live_offer)):
            raise RuntimeError("Seed ledger changed during reservation")
        client.click(q["button"])
        reward=client.wait(close_receipt_point,timeout=25,description="seed purchase reward")
        frame_file(reward,Path(journal.rows[key]["evidence"])/"reward.png")
        counts=[int(m[1].replace(",","")) for v,_ in texts(reward,(235,541,1695,658))
                if (m:=re.fullmatch(r"[*×xX]?(\d[\d,]*)",v))]
        time.sleep(1.6)
        live_reward=client.wait(close_receipt_point,timeout=12,description="stable reward")
        first, last = close_receipt_point(reward), close_receipt_point(live_reward)
        if not first or not last or math.dist(first,last)>3:
            raise RuntimeError("Seed reward control changed before dismissal")
        client.click(last)
        listing=client.wait(lambda im: shop_open(im) and not close_receipt_point(im),
                            timeout=24,description="seed shelf after reward")
        after=balance_reading(listing)
        stock_verified = False
        if not counts:
            from .seed_shelf import shelf_cards
            cards=shelf_cards(listing,texts(listing,(88,239,824,975)),seed_name,quota)
            matching=[c for c in cards if c["name"]==offer["name"] and c["price"]==price]
            stock_verified = len(matching)==1 and (
                (matching[0]["state"]=="sold" and stock==quantity) or
                (matching[0]["limit"]==offer["limit"] and matching[0]["stock"]==stock-quantity))
        verify_purchase(q["wallet"],after,counts,units,q["cost"],stock_verified)
        return {**intent,"status":"verified","balance_after":after["display"],
                "reward_quantity_verified":counts==[units]},reward
    return journal.submit(key,frame,purchase,intent=intent)


def seed_route(journal):
    from .state import unresolved_keys
    pending=sorted(unresolved_keys(journal.rows))
    try:
        orders=pending_orders(journal)
        held, recheck = seed_holds(journal, orders)
    except (OSError, ValueError, RuntimeError) as exc:
        return {"held_products":[], "unresolved_today":pending, "stages_to_review":[],
                "strategy":"pause_purchases", "reason":str(exc)}
    other = [key for key in pending if not key.startswith("seed/")]
    stages=["home-shop","home-refill-seeds","home-seed-priority"]
    return {"held_products":sorted(held), "daily_quota_checks":sorted(recheck), "unresolved_today":pending,
            "retained_orders":[{"day":entry["day"],"product":entry["name"],"status":entry["status"]}
                               for entry in orders],
            "last_shelf_review":journal.rows.get("home-shop-review",{}).get("held_orders",[]),
            "stages_to_review":[] if other else [k for k in stages if
                journal.rows.get(k,{}).get("status")!="verified"],
            "strategy":"hold_named_products_only" if held else "normal"}


def can_leave_shelf(issues, continuous, pages):
    # A held product does not prove that today's basket is empty.
    return bool(continuous and pages and issues and all(
        issue.get("reason")=="older unresolved purchase" for issue in issues))


def buy_seeds(client, journal):
    from uuid import uuid4
    from .seed_shelf import clipped_row_below, merge_catalog, move_shelf, shelf_cards
    from .state import frame_file
    previous = journal.rows.get("home-shop", {})
    if (previous.get("status") == "verified" and previous.get("catalog")
            and not previous.get("unread_cards") and not previous.get("unaffordable")
            and all(card["state"] in ("sold","locked","other") for card in previous["catalog"])):
        return {**previous, "already_recorded": True}
    try:
        held, recheck = seed_holds(journal, pending_orders(journal))
    except (OSError, ValueError, RuntimeError) as exc:
        return {"status":"blocked","reason":str(exc),"input_sent":False}
    enter_shop(client)
    frame=ensure_shop_mode(client)
    if quote(frame)["button"]:
        raise RuntimeError("A seed basket was already selected on entry")
    audit=journal.root/"evidence/azur"/("seed-shelf-"+uuid4().hex)
    audit.mkdir(parents=True)
    pages=[];issues=[];missing={};at_top=False
    while True:
        if not shop_open(frame):
            raise RuntimeError("Seed shop no longer visible")
        if not at_top and not pages:
            while True:
                frame,moved=move_shelf(client,frame,1,shop_open)
                if not moved:
                    break
            at_top=True
        rows=texts(frame,(88,239,824,975))
        cards=shelf_cards(frame,rows,seed_name,quota)
        if not cards:
            raise RuntimeError("Seed shelf has no readable complete card geometry")
        wallet=balance_reading(frame)
        if not wallet:
            raise RuntimeError("Home coin balance or currency unreadable")
        for offer in cards:
            title=offer["name"] or offer["label"]
            if offer["state"] in ("sold","locked"):
                continue
            if offer["name"] in held:
                issues.append({"title":title, "reason":"older unresolved purchase", "stock":offer["stock"]})
                continue
            detail=None
            if offer["state"] == "inspect" or (offer["state"]=="available" and not offer["name"]):
                detail,resolved=inspect_offer(client,offer)
                if resolved:
                    offer.update(resolved)
                    title=offer["name"]
                else:
                    issues.append({"title":title,"xy":offer["xy"],"reason":"unconfirmed seed details"})
                    continue
            if offer["state"] == "other":
                continue
            if offer["state"] != "available":
                issues.append({"title":title,"xy":offer["xy"],"reason":"unread stock, price or status"})
                continue
            if offer_held(offer, held, recheck):
                issues.append({"title":title, "reason":"older unresolved purchase", "stock":offer["stock"]})
                continue
            price=offer["price"]
            quantity=min(offer["stock"],wallet["minimum"]//price) if price else offer["stock"]
            if quantity <= 0:
                if wallet["exact"] is None:
                    issues.append({"title":title,"reason":"abbreviated balance cannot prove remaining purchasing power"})
                else:
                    missing[title or str(offer["xy"])]=offer["stock"]
                continue
            if detail is None:
                detail,offer=open_offer(client,offer)
            purchased=buy_offer(client,journal,detail,offer,quantity)
            if purchased:
                from azur_cloud import output
                output({"seed_purchase":{field:purchased[field] for field in ("item","packages","units","spent")}})
            frame=client.wait(shop_open)
            # Purchases can reorder every row, including those above this viewport.
            at_top = False
            pages.clear();issues.clear();missing.clear()
            break
        else:
            proof=audit/f"page-{len(pages)+1}.png"
            frame_file(frame,proof)
            signature=tuple((c["label"],c["stock"],c["price"],c["state"],round(c["xy"][1]/8)) for c in cards)
            if any(p["signature"]==signature for p in pages):
                issues.append({"reason":"shelf moved but returned to a previously observed viewport"})
                break
            pages.append({"signature":signature,"proof":str(proof),"cards":cards})
            frame,moved=move_shelf(client,frame,-1,shop_open)
            if not moved:
                if clipped_row_below(frame,cards):
                    issues.append({"reason":"scroll stopped with another row still clipped below"})
                break
    catalogue,continuous=merge_catalog(pages,seed_name)
    if not continuous:
        issues.append({"reason":"no verified row overlap between adjacent shelf views"})
    purchases=[v for k,v in journal.rows.items() if k.startswith("seed/") and v.get("status")=="verified"]
    result=journal.save("home-shop",status="partial" if issues or missing else "verified",purchases=purchases,
                        spent=sum(v.get("spent",0) for v in purchases),
                        packages=sum(v.get("packages",0) for v in purchases),units=sum(v.get("units",0) for v in purchases),
                        held_products=sorted(held),unaffordable=missing,unread_cards=issues,pages=len(pages),shelf_pages=pages,
                        catalog=catalogue,balance_display=wallet["display"])
    if result["status"] == "partial":
        if not can_leave_shelf(issues,continuous,pages):
            return result
        live=client.frame()
        if not shop_open(live) or quote(live)["button"] or close_receipt_point(live):
            raise RuntimeError("Seed shelf or basket not settled; review before leaving")
    client.key("esc")
    from .daily_tasks import daily_field
    after=client.wait(daily_field,timeout=12,description="live field after shopping")
    if not world(after):
        from azp.world_ops import exit_home_ranch
        leaving=exit_home_ranch()
        if not leaving["ok"]:
            client.wait(world,timeout=12,description="outdoor HUD after the first home exit")
    return journal.save("home-shop", **{**result, "shelf_closed":True})


def reconcile_shelf(journal, *, execute=False):
    """Re-read a completed live sweep when the bottom rail hid the last price strip."""
    from pathlib import Path
    from PIL import Image
    import hashlib
    from runner import atomic_json, game_day
    from .seed_shelf import clipped_row_below, merge_catalog, shelf_cards
    old=journal.rows.get("home-shop",{})
    reason="scroll stopped with another row still clipped below"
    if (old.get("status")!="partial" or old.get("unread_cards")!=[{"reason":reason}]
            or old.get("unaffordable") or journal.path.stem!="daily-"+game_day()):
        raise ValueError("Expected today's existing complete sweep with only the clipped-row diagnostic")
    for key in journal.rows:
        if key.startswith("seed/"):
            journal.require_resolved(key)
    evidence=(journal.root/"evidence/azur").resolve(strict=True)
    audited=[]
    samples=old["shelf_pages"]
    if not samples or len(samples)!=old["pages"]:
        raise ValueError("Incomplete list of live shelf observations")
    parent=Path(samples[0]["proof"]).resolve(strict=True).parent
    if parent.parent!=evidence or not re.fullmatch(r"seed-shelf-[0-9a-f]{32}",parent.name):
        raise ValueError("Unexpected seed shelf evidence directory")
    for n,sample in enumerate(samples,1):
        path=Path(sample["proof"]).resolve(strict=True)
        if path!=parent/f"page-{n}.png" or not sample["cards"]:
            raise ValueError("Missing original shelf page")
        with Image.open(path) as original:
            frame=original.convert("RGB")
        if not shop_open(frame):
            raise ValueError("Expected a real seed shop frame")
        cards=shelf_cards(frame,texts(frame,(88,239,824,975)),seed_name,quota)
        if not cards or any(c["state"] not in ("sold","locked") for c in cards):
            raise ValueError("The shelf still has a possible unbought card")
        def facts(c):
            return c["label"],c["state"],c["price"],tuple(c["xy"])
        if not {facts(c) for c in sample["cards"]} <= {facts(c) for c in cards}:
            raise ValueError("Original shelf observations no longer match their frames")
        audited.append({"proof":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"cards":cards})
    catalog,continuous=merge_catalog(audited,seed_name)
    if not continuous or clipped_row_below(frame,cards):
        raise ValueError("Overlapping coverage from the top to the bottom is unverified")
    if not execute:
        return {"status":"reviewed","pages":len(audited),"catalog":catalog,"remaining_buyable":0,
                "game_action_performed":False}
    original_report=parent/"original-shop-report.json"
    if not original_report.exists():
        with original_report.open("x",encoding="utf8") as out:
            json.dump(old,out,ensure_ascii=False,indent=2)
    elif json.loads(original_report.read_text("utf8"))!=old:
        raise ValueError("Original shop review has changed")
    review=parent/"final-shelf-review.json"
    atomic_json(review,{"original":str(original_report),"pages":audited,"catalog":catalog,
                        "remaining_buyable":0,"purchase_replayed":False})
    return journal.save("home-shop",**{**old,"status":"verified","unread_cards":[],"catalog":catalog,
                        "shelf_pages":audited,"shelf_review":str(review)})
