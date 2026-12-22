"""Single-stack 波波饼 transfers on the icon-only 奇波餐桌 screen."""
from dataclasses import dataclass

from project_paths import config_path


@dataclass(frozen=True)
class Table:
    fullness: int
    capacity: int
    servings: dict   # satiety per cookie -> count already on the table
    bags: dict       # satiety per cookie -> (count, centre x)

    def order(self):
        for value, (owned, x) in self.bags.items():
            quantity = min(owned, (self.capacity-self.fullness)//value)
            if quantity > 0:
                return value, quantity, x
        return None


def icon_slots(frame, reference, centres, y):
    import cv2
    import numpy as np
    from PIL import Image
    path = config_path(reference)
    if not path.is_file():
        raise RuntimeError("Missing reviewed local 波波饼 template: "+reference)
    with Image.open(path) as template:
        icon = np.asarray(template.convert("RGB"))
    h,w = icon.shape[:2]
    if not (40 <= h <= 60 and 85 <= w <= 100):
        raise RuntimeError("Invalid 波波饼 template size")
    for x in centres:
        area = frame[y-40:y+40,x-59:x+59]
        score = cv2.minMaxLoc(cv2.matchTemplate(area, icon, cv2.TM_CCOEFF_NORMED))[1]
        if score >= .82:
            yield x


def corroborate(original, extra):
    if (sum(score >= .85 for _, score in extra) < 2 or any(not text.removeprefix("+").isdigit()
                               for text, score in extra)
            or len({text.removeprefix("+") for text, _ in extra}) != 1
            or original.removeprefix("+") != extra[0][0].removeprefix("+")):
        raise RuntimeError("Unreadable dining inventory; no quantity inferred")
    return extra[0]


def corroborate_gauge(original, extra):
    readings = [original, *(text for text, _ in extra)]
    if (sum(score >= .85 for _,score in extra) < 2 or len(set(readings)) != 1
            or original.count("/") != 1 or not all(v.isdecimal() for v in original.split("/"))):
        raise RuntimeError("Conflicting or unreadable dining capacity")
    return original


def read_table(frame):
    from .home_food import rows, safe_panel, tab_title
    import numpy as np
    from azp.ocr_engine import get_ocr
    title = tab_title(frame, "feed")
    if not title or title[0] != "奇波餐桌":
        raise RuntimeError("Not the reviewed 奇波餐桌")
    labels = rows(frame, (390,212,1550,800))
    if not safe_panel(labels):
        raise RuntimeError("Purchase overlay visible")
    # The gold caption is often merged into the counter on compressed frames.
    # Accept it in the top strip too; the numeric gauge is read independently.
    if not any(s=="饱腹值" for s,_ in labels) and not any(
            s=="饱腹值" for s,_ in rows(frame,(0,0,1920,255))):
        raise RuntimeError("Dining header unclear")
    im = frame.convert("RGB").resize((1920,1080))
    rgb = np.asarray(im)
    plates = list(icon_slots(rgb, "azur-bobo-plate.png", (625,758,893,1027,1161,1295), 697))
    cards = list(icon_slots(rgb, "azur-bobo-icon.png", range(404,1410,143), 946))
    # The gold mixed-food button is outside this grid. Never select it.
    regions = [(866,254,1052,285)]
    for x in plates:
        regions += [(x-5,609,x+30,637),(x-27,718,x+28,747)]
    for x in cards:
        regions += [(x+15,897,x+31,917),(x-29,998,x+30,1025)]
    gray = im.convert("L")
    strips = [255-np.asarray(gray.crop(box).resize(((box[2]-box[0])*5,
              (box[3]-box[1])*5)).convert("RGB")) for box in regions]
    values, _ = get_ocr().text_rec(strips)
    if len(values) != len(regions):
        raise RuntimeError("Unreadable dining inventory; no quantity inferred")
    values = list(values)
    for i, (text, score) in enumerate(values):
        # The diagonal plate rim can add a slash after a two-digit count.
        if 0 < i <= 2*len(plates) and i%2 == 0 and text.endswith("/") and text[:-1].isdigit():
            x = plates[i//2-1]
            crops = [255-np.asarray(gray.crop((x-d,719,x+d,744)).resize((10*d,125)).convert("RGB"))
                     for d in (18,20,22)]
            extra, _ = get_ocr().text_rec(crops)
            values[i] = corroborate(text[:-1], extra)
            continue
        if score >= .85:
            continue
        # White grade labels on the gold banner lose contrast in the stream.
        # Require two agreeing reads. Never guess a grade from the slot index.
        card = i - 1 - 2 * len(plates)
        if card >= 0 and card % 2 == 0:
            x = cards[card // 2]
            source = im.getchannel("B").point(lambda v: max(0, min(255, (v - 150) * 4)))
            boxes = [(x + 6, 895, x + 38, 918), (x + 14, 897, x + 38, 918), (x + 14, 897, x + 34, 918)]
        else:
            x1, y1, x2, y2 = regions[i]
            source = gray
            boxes = [(x1 + 1, y1, x2 - 1, y2), (x1, y1 - 2, x2, y2 + 2), (x1+1, y1-2, x2-1, y2+2)]
        crops = [255 - np.asarray(source.crop(box).resize(((box[2]-box[0])*5,
                 (box[3]-box[1])*5)).convert("RGB")) for box in boxes]
        extra, _ = get_ocr().text_rec(crops)
        if i == 0:
            corroborate_gauge(text, extra)
        else:
            values[i] = corroborate(text, extra)
    texts = iter(text for text,_ in values)
    gauge = next(texts).split("/")
    if len(gauge) != 2 or not all(v.isdigit() for v in gauge):
        raise RuntimeError("Missing dining capacity")
    current, capacity = map(int,gauge)
    if not 0 <= current <= capacity or capacity <= 0:
        raise RuntimeError("Invalid dining capacity")
    servings, bags = {}, {}
    for slots, result in ((plates,servings), (cards,bags)):
        for x in slots:
            label, count = next(texts).removeprefix("+"), next(texts)
            if not label.isdigit() or not count.isdigit() or not 0 < int(count) <= 999999:
                raise RuntimeError("Unreadable cookie grade or inventory")
            value = int(label)
            # A +79 stack has been observed on the plate only. It does not
            # authorize a new type of inventory card for transfer.
            if (value not in (27,41,55,56,78) and not (result is servings and value == 79)) or value in result:
                raise RuntimeError("Unknown or ambiguous cookie grade")
            result[value] = int(count) if result is servings else (int(count),x)
    return Table(current,capacity,servings,bags)


def receipt(before, after):
    order = before.order()
    if not order:
        return None
    value,qty,_ = order
    owned = before.bags[value][0]
    previous = before.servings.get(value,0)
    # A stack shown as +56 can become +55 after transfer. Require exact conservation
    # of the bag, plate and gauge, and no change at any other plate.
    if value == 55 and value not in before.servings and 56 in before.servings:
        previous = before.servings[56]
        expected = {k:n for k,n in before.servings.items() if k != 56}
        expected[55] = previous + qty
        other_bags = lambda table: {k: n for k, (n, _) in table.bags.items() if k != value}
        if after.servings != expected or other_bags(before) != other_bags(after):
            return None
    if (before.capacity != after.capacity or after.fullness-before.fullness != qty*value
            or after.servings.get(value) != previous+qty
            or after.bags.get(value,(0,))[0] != owned-qty):
        return None
    return dict(status="verified", item="波波饼", quantity=qty, per_cookie=value,
                owned_before=owned, owned_after=owned-qty,
                plate_before=previous, plate_after=previous+qty,
                fullness_before=before.fullness, fullness_after=after.fullness, capacity=after.capacity)


def delayed_transfer(before, after, intent):
    """An exact inventory debit prevents replay even if the animals have eaten since."""
    order=before.order()
    if not order:
        raise ValueError("No original order")
    value,qty,_=order
    if intent!={"item":"波波饼","quantity":qty,"per_cookie":value}:
        raise ValueError("Dining order mismatch")
    counts={v:n for v,(n,_) in before.bags.items()}
    counts[value]-=qty
    if (not counts[value] or before.capacity!=after.capacity
            or counts!={v:n for v,(n,_) in after.bags.items()}):
        raise ValueError("No exact positive remaining dining inventory")
    return {"status":"partial","item":"波波饼","quantity":qty,"per_cookie":value,
            "owned_before":before.bags[value][0],"owned_after":counts[value],
            "fullness_before":before.fullness,"fullness_observed":after.fullness,
            "capacity":after.capacity,"inventory_debit_verified":True,"plate_verified":False,
            "do_not_repeat":True,"reason":"延时复核库存扣减吻合，未核实即时餐盘和饱腹值变化"}


def review_dining(journal, first, second, *, execute=False):
    import json
    from pathlib import Path
    from PIL import Image
    from uuid import uuid4
    from .state import timestamp,frame_file
    from .home_food import FEED_KEY
    from runner import atomic_json,game_day
    row=journal.rows.get(FEED_KEY,{})
    if row.get("status")!="pending" or journal.path.stem!="daily-"+game_day():
        raise ValueError("No current pending dining order")
    folder=Path(row["evidence"]).resolve(strict=True)
    if folder.parent != (journal.root/"evidence/azur").resolve():
        raise ValueError("Unexpected dining proof directory")
    for name in ("receipt.json", "before.png"):
        if (folder/name).resolve(strict=True) != folder/name:
            raise ValueError("Unexpected dining proof link")
    if json.loads((folder/"receipt.json").read_bytes())!={"task":FEED_KEY,**row}:
        raise ValueError("Original pending receipt changed")
    with Image.open(folder/"before.png") as im:
        before=read_table(im)
    after=read_table(first)
    if after!=read_table(second):
        raise ValueError("Dining views disagree")
    fields=delayed_transfer(before,after,row["intent"])
    if not execute:
        return fields
    if (journal.path.stem!="daily-"+game_day()
            or json.loads(journal.path.read_bytes())!=journal.rows):
        raise ValueError("Daily state changed during review")
    dest=folder.parent/uuid4().hex
    frame_file(first,dest/"observed.png")
    frame_file(second,dest/"after.png")
    if journal.path.stem != "daily-" + game_day() or json.loads(journal.path.read_bytes()) != journal.rows:
        raise ValueError("Daily state changed while saving evidence")
    data=dict(fields,original=row,evidence=str(dest),time=timestamp())
    atomic_json(dest/"receipt.json",{"task":FEED_KEY,**data})
    return journal.save(FEED_KEY,**data)


def second_stack(journal):
    """Only consider a different grade already visible in the original result."""
    from pathlib import Path
    import json
    from PIL import Image
    from .home_food import FEED_KEY
    prior = journal.rows.get(FEED_KEY, {})
    if (prior.get("status") != "verified" or prior.get("per_cookie") not in (27, 41, 55, 56, 78)
            or prior.get("owned_after") != 0 or not prior.get("evidence")):
        return None
    folder = Path(prior["evidence"]).resolve(strict=True)
    if not folder.is_relative_to((journal.root/"evidence/azur").resolve()):
        raise RuntimeError("Dining evidence outside the shared runtime")
    if json.loads((folder/"receipt.json").read_bytes()) != {"task": FEED_KEY, **prior}:
        raise RuntimeError("Changed first dining receipt")
    with Image.open(folder/"after.png") as im:
        result = read_table(im)
    order = result.order()
    if order is None or order[0] == prior["per_cookie"] or len(result.bags) != 1:
        return None
    return order[0], result.bags[order[0]][0]


def transfer(client, journal, frame, *, remaining=None):
    from .home_food import FEED_KEY
    from runner import game_day
    key = FEED_KEY if not remaining else FEED_KEY + "/remaining-" + str(remaining[0])
    journal.require_resolved(key)
    if journal.rows.get(key, {}).get("status") == "verified" or journal.rows.get(key,{}).get("do_not_repeat") is True:
        return journal.rows[key]
    view = read_table(frame)
    if remaining and (remaining != second_stack(journal) or len(view.bags) != 1
                      or view.bags.get(remaining[0], (None,))[0] != remaining[1]):
        raise RuntimeError("Remaining cookie stack no longer matches the first receipt")
    if not view.bags:
        raise RuntimeError("No confirmed 波波饼 card in the visible row; stock unknown")
    if read_table(client.frame()) != view:
        raise RuntimeError("Dining inventory changed before selection")
    order = view.order()
    if not order:
        return journal.observe(key, frame, status="nothing_available", item="波波饼",
                               quantity=0, reason="insufficient_space", fullness=view.fullness,
                               capacity=view.capacity, input_sent=False,
                               stock_by_value={str(v):qty for v,(qty,_) in view.bags.items()})
    value, qty, x = order
    def operation():
        if journal.path.stem != "daily-"+game_day() or read_table(client.frame()) != view:
            raise RuntimeError("Changed daily or dining state; no input sent")
        client.click((x,946))
        def verified(im):
            try:
                after = read_table(im)
            except RuntimeError:
                return False
            return receipt(view,after)
        after = client.wait(verified, timeout=16, description="cookie stock, plate and satiety change")
        return receipt(view,read_table(after)), after
    return journal.submit(key,frame,operation,
                          intent={"item":"波波饼","quantity":qty,"per_cookie":value})
