"""Positive per-card guards and deterministic native OCR shopping decisions."""
from contextlib import ExitStack
import re
import time
import unicodedata
import uuid
from pathlib import Path

from endfield_extras import credit_discount_pattern

TITLES = {"Oroberyl": "嵌晶玉", "ArsenalTicket": "武库配额", "Protoprism": "协议棱柱", "TCreds":"折金票"}
CLAIM_AVAILABLE = frozenset(("收取信用", "领取信用", "领取信用点"))
CLAIM_EMPTY = "无待领取信用"


def claim_state(ocr):
    pattern = "^(?:" + "|".join(map(re.escape, sorted(CLAIM_AVAILABLE | {CLAIM_EMPTY}))) + ")$"
    title = ocr([26, 583, 254, 137], pattern)
    if title in CLAIM_AVAILABLE:
        return "claimable"
    return "empty" if title == CLAIM_EMPTY else None


DISCOUNT = credit_discount_pattern()


def shelf_patch(unit, review, overrides):
    def rect(key, bounds):
        a = review.get(key)
        if not isinstance(a, list) or len(a) != 4 or any(type(v) is not int for v in a):
            raise ValueError("Review the exact card and text bounds: " + key)
        x, y, w, h = a
        bx, by, bw, bh = bounds
        if not (w > 0 and h > 0 and bx <= x < x+w <= bx+bw and by <= y < y+h <= by+bh):
            raise ValueError("Bounding box leaves the reviewed card/shelf")
        return a

    card = rect("card_roi", [65, 90, 1150, 490])
    x, y, w, h = card
    if not (65 <= w <= 220 and 85 <= h <= 235):
        raise ValueError("Select a single item card")
    label = rect("item_name_roi", card)
    if label[1] < y + h//2:
        raise ValueError("Use the item label in the lower half of that card")
    exact = lambda roi, expected: {"recognition": "OCR", "roi": roi, "expected": [expected]}
    clauses = ["CreditShoppingScanItemTabSelected", exact(label, "^"+TITLES[unit]+"$")]
    if unit in {"Protoprism","TCreds"}:
        clauses.append(exact(rect("discount_roi", card), DISCOUNT))
    return {"CreditShoppingBuyPriority1": {
        **overrides["CreditShoppingBuyPriority1"], "recognition": "And", "all_of": clauses,
        "box_index": 1, "target": [x+w//2, y+h//3, 1, 1], "target_offset": [0, 0, 0, 0],
    }, "CreditShoppingBuyConfirm": {**overrides["CreditShoppingBuyConfirm"],
        "next": ["CreditShoppingClaimConfirm", "CreditShoppingBuyFailed"], "on_error": []}}


def read_shelf(frame, ocr, official):
    """Parse exactly the 1280×720 CloudWeb credit shelf; incomplete reads stop."""
    def parse(text, pattern):
        hit = re.fullmatch(pattern, unicodedata.normalize("NFKC", text or "").replace(" ",""))
        return hit.group(1) if hit else None

    if not ocr([813,44,160,49],r"^信用交易所$"):
        raise ValueError("Not on a recognized credit shelf")
    balance = parse(ocr([1105,15,92,30],r"^\d+\s*/\s*\d+$"),r"(\d+)/\d+")
    remaining = parse(ocr([940,650,100,28],r"^剩余次数.*[0-4]\s*/\s*4$"),r"剩余次数[:：]?([0-4])/4")
    raw_refresh = ocr([1138,647,40,28],r"^\d+$")
    if remaining is None and ocr([930,641,266,46],r"今日刷新次数已用尽"):
        remaining = "0"
    if balance is None or remaining is None:
        raise ValueError("Balance or remaining refreshes could not be read")
    balance, remaining = int(balance), int(remaining)
    costs = {4:80,3:120,2:160,1:200,0:None}
    expected_cost = costs[remaining]
    if expected_cost is not None and str(expected_cost) != raw_refresh:
        raise ValueError("Visible refresh price disagrees with remaining count")
    official = set(official) | set(TITLES.values())
    labels = "^(?:"+"|".join(re.escape(x) for x in sorted(official,key=lambda x:(-len(x),x)))+")$"
    card_units = {v:k for k,v in TITLES.items()}
    cards = []
    for y in (106,312):
        for x in (82,243,404,565,727,887,1049):
            card = [x,y,149,191]
            label_roi = [x+13,y+173,124,18]
            # Background versus item-card presence, independent of any item recognition.
            white_or_dim_card = frame[y+15:y+30,x+8:x+36,:3]
            background = frame[y+15:y+30,24:52,:3]
            text = ocr(label_roi,labels)
            if not text:
                if x <= 565 and y == 106 or abs(float(white_or_dim_card.mean())-float(background.mean()))>8:
                    raise ValueError(f"OCR could not identify occupied shop slot {x},{y}")
                continue
            sold_text = ocr([x+27,y+84,103,34],r"^[-－—\s]*售罄[-－—\s]*$")
            # The overlay darkens the card's plain white surface consistently;
            # a fresh purchase still needs the exact debit as a separate proof.
            footer = frame[y+143:y+155,x+7:x+32,:3]
            stable_dim = all(65 <= float(p.mean()) <= 115 for p in (white_or_dim_card,footer))
            sold = bool(sold_text) or stable_dim
            if not sold and float(white_or_dim_card.mean())<180:
                raise ValueError("Card could be dimmed by an unrecognized modal or unresolved overlay")
            if text not in card_units:
                cards.append({"title":text,"sold":sold})
                continue
            badge_roi = [x+90,y+1,58,28]
            badge = ocr(badge_roi,r"^[-−－]\s*\d{1,3}\s*[%％]$")
            # A visibly yellow badge without a reliable OCR reading is not an ordinary offer.
            badge_pixels = frame[y+5:y+22,x+98:x+143,:3]
            if card_units[text] in {"Protoprism","TCreds"} and not badge and not sold:
                if ((badge_pixels[:,:,2]>150)&(badge_pixels[:,:,1]>110)&(badge_pixels[:,:,0]<120)).mean()>.12:
                    raise ValueError(f"Discount OCR missing on {text}")
            price = ocr([x+106,y+134,43,22],r"^\d+$") if not sold else None
            if not sold and (not price or int(price)<=0):
                raise ValueError(f"Price OCR missing on {text}")
            cards.append({"unit":card_units[text],"title":text,"sold":sold,
                          "discount":badge or None,"price":int(price) if price else None,
                          "card_roi":card,"item_name_roi":label_roi,"discount_roi":badge_roi})
    if not cards:
        raise ValueError("No complete credit shelf read")
    claim = claim_state(ocr)
    return {"balance":balance,"remaining":remaining,"refresh_price":expected_cost,"cards":cards,"claim":claim}


def slot_number(roi):
    slots = [[x, y, 149, 191] for y in (106, 312) for x in (82, 243, 404, 565, 727, 887, 1049)]
    if not isinstance(roi, list) or any(type(n) is not int for n in roi) or roi not in slots:
        raise ValueError("Credit card is not an exact shelf slot")
    return slots.index(roi) + 1


def original_card(previous, current, offer):
    """A reopened shelf can move all sold cards to the end. Require an exact stable partition."""
    if any(previous[k] != current[k] for k in ("balance", "remaining", "refresh_price")):
        raise ValueError("Credit balance or refresh counter changed")
    def key(card):
        return tuple(card.get(k) for k in ("title", "unit", "sold", "price", "discount"))
    ordered = sorted(previous["cards"], key=lambda c: c["sold"])
    if [key(c) for c in ordered] != [key(c) for c in current["cards"]]:
        raise ValueError("Unrecognized reordering of the credit shelf")
    matches = [card for card in ordered if key(card) == key(offer)]
    if offer["sold"] or len(matches) != 1:
        raise ValueError("Original unsold card is not unique")
    return matches[0]["card_roi"]


def checked_card_step(unit, cycle, roi, history):
    """First purchase retains its legacy ID. Other cards need distinct receipts on this shelf."""
    slot = slot_number(roi)
    base = f"credit-{unit}-{cycle}"
    seen = set()
    same_kind = False
    for receipt in history:
        if receipt["phase"] != "credit-buy" or receipt["cycle"] != cycle:
            continue
        if receipt["outcome"] != "purchased":
            if receipt["unit"] == unit:
                raise ValueError("Earlier review of this item conflicts with the new offer")
            continue
        prior = slot_number(receipt["review"].get("original_card_roi", receipt["review"].get("card_roi")))
        if prior in seen or prior == slot:
            raise ValueError("Credit shelf slot already purchased")
        seen.add(prior)
        same_kind |= receipt["unit"] == unit
    return f"{base}-slot{slot}" if same_kind else base


def decide(shelf, budget):
    """Prioritize whitelisted offers, then refresh; never return a generic purchase."""
    balance = shelf["balance"]
    def allowed(c):
        unit = c.get("unit")
        if unit not in TITLES or c["sold"]:
            return False
        return unit not in {"Protoprism","TCreds"} or bool(re.fullmatch(DISCOUNT,c["discount"] or ""))
    offers = [c for c in shelf["cards"] if allowed(c)]
    affordable = [c for c in offers if c["price"] <= min(balance,budget)]
    if affordable:
        priority = list(TITLES)
        item = min(affordable,key=lambda c:(priority.index(c["unit"]),c["price"],c["card_roi"]))
        return {"next":"buy","offer":item}
    cost = shelf["refresh_price"]
    if cost is not None and cost <= min(balance,budget):
        return {"next":"refresh","price":cost}
    return {"next":"stop","reason":("daily_limit_used_up" if cost is None else
            "refresh_unaffordable" if cost>balance else "refresh_budget_limit")}


def native_shelf(root, src, *, saved_screen=None):
    from maa_source import definition
    strings = definition(src/"assets/locales/interface/zh_cn.json")
    official = {v for k,v in strings.items() if k.startswith("option.CreditShoppingItems.cases.") and k.endswith(".label")}
    return native_read(root,src,lambda frame,ocr:read_shelf(frame,ocr,official),saved_screen=saved_screen)


def read_currency(frame,ocr,reward="T-Creds"):
    from endfield_weekly import title_check
    for roi, expected in (title_check(reward),([67,315,64,36],r"^五级$"),
                          ([889,643,145,32],r"领取奖励消耗\s*80")):
        if not ocr(roi,expected):
            raise ValueError("Tier-five title, level or single reward cost not recognized")
    if float(frame[317:351,120:220,:3].mean())<180:
        raise ValueError("Tier five is not visibly selected")
    raw = ocr([1082,15,84,31],r"^\d+\s*/\s*360$")
    hit = re.fullmatch(r"(\d+)\s*/\s*360", raw or "")
    if not hit:
        raise ValueError("Natural sanity could not be read")
    return {"tier":5,"reward":reward,"sanity_cost":80,"sanity_remaining":int(hit[1]),
            "single_reward_verified":True}


def native_read(root, src, parser, *, saved_screen=None, recognition_only=False):
    """Use native MaaFramework OCR on an immutable frame in one short worker."""
    import numpy as np
    from PIL import Image
    from maa.custom_action import CustomAction
    from maa_source import catalog
    from endfield_cloud import bind_source_tasker, capture
    run = root/"runs"/("endfield-credit-ocr-"+uuid.uuid4().hex)
    run.mkdir(parents=True)
    out = []
    with ExitStack() as stack:
        ctl, resource, tasker = bind_source_tasker(src,root,run,catalog("endfield")["controller"],stack)
        path = saved_screen or capture(ctl,run/"shelf.png")
        with Image.open(path) as img:
            frame = np.ascontiguousarray(np.asarray(img.convert("RGB"))[:,:,::-1])
        if frame.shape!=(720,1280,3):
            raise ValueError("Unsupported store resolution")
        class Scan(CustomAction):
            def run(self, context, argv):
                def ocr(roi, expected):
                    r=context.run_recognition("DotCreditReadOCR",frame,{"DotCreditReadOCR":{
                        "recognition":"OCR","roi":roi,"expected":[expected],"only_rec":recognition_only}})
                    return getattr(getattr(r,"best_result",None),"text",None)
                try:
                    out.append(parser(frame,ocr))
                except ValueError as exc:
                    out.append(exc)
                return True
        name = "DotCreditScanFrame"
        if not resource.register_custom_action(name, Scan()):
            raise RuntimeError("Could not register native OCR shelf analyzer")
        job = tasker.post_task(name,{name:{"action":"Custom","custom_action":name}})
        deadline=time.monotonic()+40
        try:
            while not job.done:
                if (root/"STOP").exists() or time.monotonic()>=deadline:
                    raise RuntimeError("Native shelf OCR stopped or timed out")
                time.sleep(.1)
        finally:
            if not job.done:
                tasker.post_stop().wait()
        if not job.succeeded or len(out)!=1:
            raise ValueError("Native shelf OCR did not finish")
        if isinstance(out[0],ValueError):
            raise out[0]
    return path,out[0]



def resume_refresh(done, previous, shelf, budget):
    """The prior observation can only be superseded by its exact, now affordable refresh."""
    extra = done["extra"]
    review = extra["review"]
    cycle = 4 - shelf["remaining"]
    cost = shelf["refresh_price"]
    if (done["status"] != "observed" or extra["outcome"] != "refresh_unaffordable"
            or review.get("outcome") != extra["outcome"] or extra["reserved_cost"] != 0
            or review.get("shelf_cycle") != cycle or not 0 <= cycle < 4
            or review.get("balance") != previous["balance"]
            or review.get("next_refresh_price") != cost or cost != (80,120,160,200)[cycle]
            or not previous["balance"] < cost <= min(shelf["balance"], budget)
            or shelf["claim"] != "empty" or previous != {**shelf, "balance":previous["balance"]}
            or decide(shelf, budget)["next"] != "refresh"):
        raise ValueError("Credit continuation requires the same shelf and affordable refresh")
    return cycle


def auto_shop(root,src):
    """Run the same narrow receipts as a supervised series, but decide from local OCR."""
    from datetime import datetime, timezone
    from endfield_cloud import active_attempt_file, cloud_attempts, observe_extra, prior_attempts, run_task, verify_visual
    from endfield_mxu_basic import digest
    from endfield_extras import policy
    from runner import game_day
    import json

    today=game_day()
    def ledger(step):
        p=active_attempt_file(root,today,step)
        if not p.exists():
            return None
        r=json.loads(p.read_text("utf8"))
        if r.get("status") not in {"visually_verified","observed"}:
            raise ValueError("Existing transaction not settled: "+step)
        return r

    path,shelf=native_shelf(root,src)
    actions=[]
    def review(phase,unit=None,cycle=0,**extra):
        return {"game_day":today,"phase":phase,"region":None,"unit":unit,"cycle":cycle,
                "reviewed_at":datetime.now(timezone.utc).isoformat(),"supervised":True,
                "machine_review":"MaaFramework OCR", "currency":"Credits","balance":shelf["balance"],
                "evidence":{"path":str(path),"sha256":digest(path)},**extra}

    def execute(step,req,outcome,delta,prove):
        nonlocal path,shelf
        before=shelf
        r=run_task(root,src,step,path,req,resume_credit=resume)
        if r.get("status")!="awaiting_visual_verification":
            raise ValueError("MaaEnd did not settle "+step+"; do not replay")
        result_path=Path(r["run"])/"after.png"
        path,shelf=native_shelf(root,src,saved_screen=result_path)
        if shelf["balance"]!=before["balance"]+delta or not prove(before,shelf):
            raise ValueError("Native effect does not match the reviewed scope: "+step)
        verify_visual(root,step,path,"Native OCR effect matched original shelf, transaction and balance",
                      {"outcome":outcome,"visually_confirmed":True,"evidence_sha256":digest(path),
                       "balance_after":shelf["balance"],"unit":req.get("unit"),"remaining":shelf["remaining"],
                       "awarded":delta if outcome=="claimed" else None},locked=True)
        actions.append({"step":step,"outcome":outcome,"balance":shelf["balance"],"cost":-delta})

    done=ledger("credit-review")
    resume = None
    if done:
        from endfield_cloud_audit import checked_step
        extra = done["extra"]
        if extra["review"].get("shelf_cycle") != 4 - shelf["remaining"]:
            raise ValueError("Live refresh counter differs from the recorded credit review")
        if (extra.get("outcome") != "refresh_unaffordable" or
                shelf["balance"] < extra["review"]["next_refresh_price"]):
            return {"status":"already_reviewed","actions":actions,"remaining_credit":shelf["balance"]}
        current = active_attempt_file(root,today,"credit-review")
        if checked_step(root,today,"credit-review") != "recorded_limited":
            raise ValueError("Missing verified credit shortage")
        resume = digest(current)
    blockers=prior_attempts(root,today,"credit-review")
    if resume and blockers == [current]:
        blockers = []
    if blockers:
        raise ValueError("A prior game action blocks new shop writes: "+", ".join(p.name for p in blockers))
    initial=ledger("credit-claim")
    if resume and not initial:
        raise ValueError("Cannot resume without the original credit claim")
    if initial is None:
        if shelf["claim"]=="empty":
            observe_extra(root,"credit-claim",review("credit-claim",outcome="nothing_claimable"),locked=True)
        else:
            # Claim amount may vary. Run the single native claim and infer the
            # amount only from fresh balance and exact post-claim label.
            if shelf["claim"]!="claimable":
                raise ValueError("Claim button state could not be read")
            b=shelf["balance"]
            r=run_task(root,src,"credit-claim",path,review("credit-claim"))
            if r.get("status")!="awaiting_visual_verification":
                raise ValueError("Unresolved native credit claim")
            path,shelf=native_shelf(root,src,saved_screen=Path(r["run"])/"after.png")
            if shelf["claim"]!="empty" or shelf["balance"]<=b:
                raise ValueError("Credit claim effect unverified")
            verify_visual(root,"credit-claim",path,"Native OCR confirmed claim consumed and credit received",
                          {"outcome":"claimed","visually_confirmed":True,"awarded":shelf["balance"]-b,
                           "evidence_sha256":digest(path),"balance_after":shelf["balance"]},locked=True)

    costs=policy()["limits"]
    for _ in range(5 * (14 + 1)):  # At most 14 cards per shelf, four refreshes and a final review.
        if today!=game_day() or (root/"STOP").exists():
            raise ValueError("Game day changed or STOP set")
        cycle=4-shelf["remaining"]
        if any(not ledger(f"credit-refresh-{i}") for i in range(cycle)):
            raise ValueError("Current refresh counter does not match today's ledger")
        prior = [r for r in cloud_attempts(root, today)
                 if r.get("step", "").startswith("credit-") and "extra" in r
                 and r.get("status") in ("visually_verified", "observed")]
        claim=ledger("credit-claim")["extra"]
        spent=sum(r["extra"]["reserved_cost"] for r in prior if r)+claim["review"].get("opening_public_shelf_sold_out_cost",0)
        budget=max(0,costs["credit_daily_spend"]-spent)
        choice=decide(shelf,budget)
        if resume:
            proof = done["verification_evidence"]
            previous_path = Path(proof["path"])
            if proof != extra["review"]["evidence"] or digest(previous_path) != proof["sha256"]:
                raise ValueError("Previous credit evidence changed")
            _, previous = native_shelf(root,src,saved_screen=previous_path)
            resume_refresh(done, previous, shelf, budget)
            for unit in TITLES:
                if checked_step(root,today,f"credit-{unit}-{cycle}") != "verified":
                    raise ValueError("Unverified prior shelf target")
        if choice["next"]=="buy":
            item=choice["offer"]; u=item["unit"]
            history = [r["extra"] for r in prior]
            original = item["card_roi"]
            remap = {}
            purchases = [r for r in prior if r["extra"]["phase"]=="credit-buy"
                         and r["extra"]["cycle"] == cycle and r["extra"]["outcome"] == "purchased"]
            # The whole shelf may have shifted, including cards outside the old slot.
            if any(not any(card.get("card_roi") == r["extra"]["review"].get("card_roi")
                           and card.get("unit") == r["extra"]["unit"] and card.get("sold")
                           for card in shelf["cards"]) for r in purchases):
                if len(purchases) != 1:
                    raise ValueError("Multiple historical purchases require manual slot reconciliation")
                evidence = purchases[0]["verification_evidence"]
                old_path = Path(evidence["path"])
                if digest(old_path) != evidence["sha256"]:
                    raise ValueError("Original shelf evidence changed")
                _, old_shelf = native_shelf(root,src,saved_screen=old_path)
                original = original_card(old_shelf, shelf, item)
                remap = {"original_card_roi": original, "previous_shelf": evidence}
            step=checked_card_step(u, cycle, original, history)
            if ledger(step):
                raise ValueError("Card already settled; no blind refresh")
            cost=item["price"]
            execute(step,review("credit-buy",u,cycle,screen="shelf",price=cost,**remap,
                    **{k:item[k] for k in ("card_roi","item_name_roi","discount_roi","discount")}),
                    "purchased",-cost,lambda b,a: b["remaining"]==a["remaining"] and
                    any(c.get("card_roi")==item["card_roi"] and c.get("unit")==u and c["sold"] for c in a["cards"]))
            continue
        for u in TITLES:
            step=f"credit-{u}-{cycle}"
            if ledger(step):
                continue
            items=[c for c in shelf["cards"] if c.get("unit")==u]
            open_items=[c for c in items if not c["sold"]]
            eligible=[c for c in open_items if u not in {"Protoprism","TCreds"} or re.fullmatch(DISCOUNT,c["discount"] or "")]
            fields={"all_shelf_items_reviewed":True}
            if not items:
                outcome="not_on_shelf"
            elif not open_items:
                outcome="sold_out"
            elif not eligible:
                outcome="not_discounted"
                fields|={"all_matching_offers_checked":True,"offer_discounts":[c["discount"] for c in open_items]}
            else:
                price=min(c["price"] for c in eligible)
                if price<=min(shelf["balance"],budget):
                    raise ValueError("A purchase remains; no refresh until the decision is settled")
                outcome="unaffordable" if price>shelf["balance"] else "budget_limit"
                fields["price"]=price
            observe_extra(root,step,review("credit-buy",u,cycle,outcome=outcome,**fields),locked=True)
        if choice["next"]=="stop":
            observe_extra(root,"credit-review",review("credit-review",outcome=choice["reason"],
                          targets_reviewed_first=True,shelf_cycle=cycle,next_refresh_price=shelf["refresh_price"]),locked=True)
            return {"status":"shop_reviewed","actions":actions,"stop_reason":choice["reason"],
                    "remaining_credit":shelf["balance"]}
        cost=choice["price"]
        execute(f"credit-refresh-{cycle}",review("credit-refresh",cycle=cycle,
                targets_reviewed_first=True,price=cost,
                **({"resume_review_sha256":resume} if resume else {})),"refreshed",-cost,
                lambda b,a: a["remaining"]==b["remaining"]-1 and b["cards"]!=a["cards"])
        resume = None
    raise ValueError("Bounded shop loop exhausted")
