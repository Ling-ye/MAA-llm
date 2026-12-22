"""Bounded, receipt-first home cooking and feeder actions for 波波饼 only."""
from dataclasses import dataclass
import re
import unicodedata

from azur_cloud import words

FOOD = "波波饼"
COOK_LIMIT = 200
COOK_KEY = "home-cook-bobo"
FEED_KEY = "home-feed-bobo"
TITLE = (0, 0, 1920, 255)
DETAIL = (935, 170, 1915, 1070)
BODY = (30, 230, 1915, 1070)
DIALOG = (430, 350, 1510, 795)
NO_PURCHASE = ("星珀", "付费", "购买", "充值", "材料补足", "自动替代", "替代材料", "货币", "代币")
COOK_LABELS = ("烹饪台", "烹饪")
FEED_LABELS = ("奇波食槽", "食槽", "奇波餐桌")


def clean(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def rows(frame, region):
    return [(clean(r["text"]), tuple(r["center"])) for r in words(frame, region)
            if r.get("score", 0) >= .85]


def unique(data, allowed):
    hits = [(text, xy) for text, xy in data if text in allowed]
    return hits[0] if len(hits) == 1 else None


def integer(data, labels):
    found = []
    for text, _ in data:
        for label in labels:
            m = re.fullmatch(re.escape(label) + r":?([0-9]{1,7})(?:份|个)?", text)
            if m:
                found.append(int(m[1]))
    return found[0] if len(found) == 1 else None


def ratios(data, labels):
    found = []
    for text, _ in data:
        for label in labels:
            m = re.fullmatch(re.escape(label) + r":?([0-9]{1,7})/([0-9]{1,7})", text)
            if m:
                found.append(tuple(map(int, m.groups())))
    return found[0] if len(found) == 1 else None


def safe_panel(data):
    return not any(any(token in text for token in NO_PURCHASE) for text, _ in data)


@dataclass(frozen=True)
class FoodView:
    owned: int
    amount: int | None
    max_units: int | None
    output_per_unit: int | None
    trough: tuple[int, int] | None
    button: tuple | None
    maximum: tuple | None = None
    plus: tuple | None = None
    minus: tuple | None = None


def tab_title(frame, phase):
    return unique(rows(frame, TITLE), COOK_LABELS if phase == "cook" else FEED_LABELS)


def food_view(frame, phase):
    title = tab_title(frame, phase)
    if not title:
        return None
    if phase == "feed" and title[0] == "奇波餐桌":
        from .bobo_table import read_table
        return read_table(frame)
    data = rows(frame, DETAIL)
    if not unique(data, (FOOD,)) or not safe_panel(data):
        return None
    stock = integer(data, ("持有", "持有数量", "背包数量", "现有数量", FOOD+"持有"))
    if stock is None:
        return None
    if phase == "cook":
        amount = integer(data, ("烹饪数量", "数量", "制作数量"))
        max_units = integer(data, ("可烹饪", "可制作", "最多可制作", "最多可烹饪"))
        output = integer(data, ("单次产出", "每次产出", "每份产出"))
        button = unique(data, ("开始烹饪", "烹饪", "制作"))
        trough = None
    else:
        amount = integer(data, ("添加数量", "投放数量", "数量"))
        max_units = output = None
        button = unique(data, ("添加", "添加食物", "放入食槽", "投放"))
        trough = ratios(rows(frame, BODY), ("食槽容量", "食槽存量", "食槽"))
    maximum, plus, minus = (unique(data, names) for names in
                            (("最大", "MAX", "全部"), ("+",), ("-", "−")))
    return FoodView(stock, amount, max_units, output, trough, button[1] if button else None,
                    maximum[1] if maximum else None, plus[1] if plus else None,
                    minus[1] if minus else None)


def target_amount(view, phase):
    if phase == "cook":
        if view.max_units is None or view.output_per_unit is None or view.output_per_unit < 1:
            raise RuntimeError("Missing verified 波波饼 material limit or output per batch")
        return min(view.max_units, COOK_LIMIT // view.output_per_unit)
    if view.owned == 0:
        return 0
    if view.trough is None or not 0 <= view.trough[0] <= view.trough[1]:
        raise RuntimeError("Missing verified 奇波食槽 capacity")
    if view.owned > view.trough[1] - view.trough[0]:
        raise RuntimeError("奇波食槽 cannot hold all 波波饼; no partial transfer submitted")
    return view.owned


def look_for_food(frame):
    return unique(rows(frame, BODY), (FOOD,))


def open_food_panel(client, phase):
    from .daily_tasks import open_home_hub, home_hub_ready, home_actions, daily_field
    frame = client.frame()
    if not tab_title(frame, phase):
        nav = ("烹饪台",) if phase == "cook" else ("奇波食槽", "奇波餐桌")
        # A known field interaction with the exact station label is also usable.
        if daily_field(frame):
            from azp.screen_semantics import read_interact_prompt
            prompt = read_interact_prompt(frame)
            if prompt["has_interact_f"] and clean(prompt["primary"]) in nav:
                client.key("f")
                frame = client.wait(lambda im: tab_title(im, phase)
                                    or (phase=="feed" and unique(rows(im,TITLE),("奇波餐桌",))),
                                    description=phase+" home station")
        if not tab_title(frame, phase) and not (phase=="feed" and unique(rows(frame,TITLE),("奇波餐桌",))):
            frame = open_home_hub(client)
            station = unique(rows(frame, BODY), nav)
            if not station or not home_hub_ready(frame):
                raise RuntimeError("Exact home station not recognized; no food action sent")
            target = station[1]
            if phase=="feed" and station[0]=="奇波餐桌":
                label = home_actions(frame).get("奇波餐桌")
                if not label or abs(label[0]-target[0]) > 20 or abs(label[1]-target[1]) > 20:
                    raise RuntimeError("Dining control not confirmed in the home action bar")
                target=(label[0],label[1]-47)
            client.click(target)
            frame = client.wait(lambda im: tab_title(im, phase)
                                or (phase=="feed" and unique(rows(im,TITLE),("奇波餐桌",))),
                                description=phase+" home station")
        if phase=="feed" and not tab_title(frame,phase):
            named = unique(rows(frame,BODY),("奇波食槽",))
            if not named:
                raise RuntimeError("Exact 奇波食槽 entrance not found in 奇波餐桌")
            client.click(named[1])
            frame = client.wait(lambda im:tab_title(im,phase), description="奇波食槽")
    if phase == "feed" and unique(rows(frame,TITLE), ("奇波餐桌",)):
        return frame  # A card activates immediately. Never click to inspect it.
    current = food_view(frame, phase)
    if current is None:
        candidate = look_for_food(frame)
        if not candidate:
            raise RuntimeError("Exact 波波饼 row not recognized; zero stock not inferred")
        client.click(candidate[1])
        frame = client.wait(lambda im: food_view(im, phase), description=FOOD+" exact details")
    return frame


def same_quote(old, new, phase):
    return (old.owned == new.owned and
            (old.max_units, old.output_per_unit) == (new.max_units, new.output_per_unit)
            and old.trough == new.trough)


def set_amount(client, frame, phase, target):
    original = food_view(frame, phase)
    if original is None or original.amount is None:
        raise RuntimeError("Exact 波波饼 quantity control not readable")
    current = original
    if original.amount != target and original.maximum and (
            phase == "feed" or original.max_units == target):
        client.click(original.maximum)
        frame = client.wait(lambda im: (v := food_view(im, phase)) and same_quote(original,v,phase)
                            and v.amount == target, description="requested 波波饼 maximum")
        current = food_view(frame, phase)
    # Only issue a relative adjustment after each quantity was freshly observed.
    for _ in range(COOK_LIMIT):
        if current.amount == target:
            return frame
        if current.amount is None:
            break
        step = 1 if current.amount < target else -1
        control = current.plus if step > 0 else current.minus
        if not control:
            break
        expected = current.amount + step
        client.click(control)
        frame = client.wait(lambda im: (v := food_view(im, phase)) and same_quote(original,v,phase)
                            and v.amount == expected, description="one verified quantity adjustment")
        current = food_view(frame, phase)
    if current.amount == target:
        return frame
    raise RuntimeError("Unable to select exact 波波饼 quantity without guessing")


def quantity_confirm(frame, phase, quantity):
    data = rows(frame, DIALOG)
    if not safe_panel(data) or not unique(data, ("确认烹饪", "烹饪确认") if phase=="cook" else
                                           ("确认添加", "确认投放")):
        return None
    # A generic confirmation button is never accepted without item and quantity.
    patterns = (re.compile(r"(?:烹饪|添加|投放)?" + FOOD + r"[*x×:]?" + str(quantity) + r"(?:份|个)?"),
                re.compile(str(quantity) + r"(?:份|个)" + FOOD))
    food = [t for t,_ in data if any(p.fullmatch(t) for p in patterns)]
    separate = unique(data, (FOOD,)) and integer(data, ("数量","烹饪数量","添加数量","投放数量")) == quantity
    okay = unique(data, ("确认", "确定"))
    return okay[1] if okay and (len(food)==1 or separate) else None


def run_food(client, journal, phase):
    key = COOK_KEY if phase=="cook" else FEED_KEY
    journal.require_resolved(key)
    prior = journal.rows.get(key, {})
    if phase=="feed" and prior.get("do_not_repeat"):
        return prior
    remaining = None
    if prior.get("status") == "verified":
        if phase == "feed":
            from .bobo_table import second_stack
            remaining = second_stack(journal)
        if not remaining:
            return prior
        second = key + "/remaining-" + str(remaining[0])
        journal.require_resolved(second)
        if second in journal.rows:
            return journal.rows[second]
    from azur.session import Sighting
    from azur_cloud import CloudDisconnected, InputPaused
    try:
        frame = open_food_panel(client,phase)
    except (Sighting, CloudDisconnected, InputPaused):
        raise
    except RuntimeError:
        # Do not touch the UI on takeover/disconnect; the enclosing guard
        # detects these before it authorizes even a navigation input.
        current = client.frame()
        if tab_title(current,phase):
            close_food_panel(client,phase)
        raise
    try:
        view = food_view(frame, phase)
    except (Sighting, CloudDisconnected, InputPaused):
        raise
    except RuntimeError as initial_error:
        if phase != "feed" or not unique(rows(frame, TITLE), ("奇波餐桌",)):
            raise
        from azur_cloud import ScreenTimeout
        last_error = str(initial_error)
        def ready(im):
            nonlocal last_error
            try:
                return food_view(im, phase)
            except (Sighting, CloudDisconnected, InputPaused):
                raise
            except RuntimeError as error:
                last_error = str(error)
                return False
        try:
            frame = client.wait(ready, timeout=30, description="stable dining inventory")
            view = food_view(frame, phase)
        except ScreenTimeout as exc:
            current = client.frame()
            if unique(rows(current,TITLE), ("奇波餐桌",)):
                if not remaining:
                    journal.observe(key,current,status="partial",reason=last_error,input_sent=False)
                close_food_panel(client, phase)
            raise ScreenTimeout(f"{exc}; last dining read: {last_error}") from exc
    if view is None:
        raise RuntimeError("Unverified 波波饼 panel")
    from .bobo_table import Table, transfer
    if isinstance(view, Table):
        from .daily_tasks import daily_field, exit_to_field, home_hub_ready, point
        if not view.bags and not remaining:
            if food_view(client.frame(), phase) != view:
                raise RuntimeError("Dining inventory changed before no-card review")
            result = journal.observe(key,frame,status="partial",input_sent=False,
                                     reason="No confirmed 波波饼 card in the visible row; stock unknown",
                                     servings=view.servings,fullness=view.fullness,capacity=view.capacity)
            close_food_panel(client,phase)
            return result
        result = transfer(client, journal, frame, remaining=remaining)
        if not remaining and result.get("status") == "verified":
            from .bobo_table import second_stack
            next_stack = second_stack(journal)
            if next_stack:
                other = transfer(client, journal, client.frame(), remaining=next_stack)
                result = {"status": "verified" if other["status"] == "verified" else "partial",
                          "item": FOOD, "quantity": result["quantity"] + other.get("quantity", 0),
                          "stacks": [result, other]}
        client.key("esc")
        back = client.wait(lambda im: home_hub_ready(im) or daily_field(im)
                           or point(im, "daily", "menu-home"), timeout=14,
                           description="leaving the dining table")
        if home_hub_ready(back):
            exit_to_field(client)
        elif not daily_field(back):
            client.key("esc")
            client.wait(daily_field, description="field after dining menu")
        return result
    if remaining:
        raise RuntimeError("Need an icon-only table for a remaining stack")
    quantity = target_amount(view, phase)
    if quantity == 0:
        result = journal.submit(key, frame, lambda: ({
            "status":"nothing_available", "item":FOOD, "quantity":0,
            "owned_before":view.owned, "reason":"no_materials" if phase=="cook" else "zero_stock"
        },frame))
        close_food_panel(client,phase)
        return result
    initial = view
    frame = set_amount(client,frame,phase,quantity)
    view = food_view(frame,phase)
    if not view or not same_quote(initial,view,phase) or view.amount != quantity or not view.button:
        raise RuntimeError("波波饼 quote was not reverified before the only commit")
    consumed = quantity * view.output_per_unit if phase=="cook" else quantity
    expected_owned = view.owned + consumed if phase=="cook" else 0
    expected_trough = (view.trough[0]+quantity,view.trough[1]) if phase=="feed" else None

    def submit():
        fresh = food_view(client.frame(), phase)
        if not fresh or not same_quote(view, fresh, phase) or fresh.amount != quantity or not fresh.button:
            raise RuntimeError("Food quote changed after the pending receipt; no commit sent")
        client.click(fresh.button)
        def settled(im):
            after = food_view(im,phase)
            return after and after.owned == expected_owned and (phase=="cook" or after.trough==expected_trough)
        observed = client.wait(lambda im: settled(im) or quantity_confirm(im,phase,quantity),
                               timeout=12, description=FOOD+" verified confirmation or result")
        if not settled(observed):
            fresh_confirm = quantity_confirm(client.frame(),phase,quantity)
            if not fresh_confirm:
                raise RuntimeError("Food confirmation changed after submission; do not replay")
            client.click(fresh_confirm)
            observed = client.wait(settled,timeout=15,description=FOOD+" exact inventory reconciliation")
        return {"status":"verified", "item":FOOD, "quantity":consumed,
                "owned_before":view.owned,"owned_after":expected_owned,
                **({"trough_before":view.trough, "trough_after":expected_trough} if phase=="feed" else {})}, observed

    result=journal.submit(key, frame, submit)
    close_food_panel(client,phase)
    return result


def close_food_panel(client, phase):
    from .daily_tasks import daily_field, home_hub_ready
    anchor=lambda im: daily_field(im) or home_hub_ready(im)
    frame=client.frame()
    if anchor(frame):
        return
    title = tab_title(frame,phase)
    if not title:
        raise RuntimeError("Food receipt saved, but current panel is unrecognized")
    # A delayed frame can still show the original table. A second Escape
    # would open the main menu after the first one reaches the field.
    nested = phase == "feed" and title[0] != "奇波餐桌"
    client.key("esc")
    frame=client.wait(lambda im: anchor(im) or (nested and unique(rows(im,TITLE),("奇波餐桌",))),
                      description="return from verified food panel")
    if not anchor(frame):
        client.key("esc")
        client.wait(anchor, description="return from verified kibo dining panel")


def cook_bobo(client, journal):
    if any(k.startswith(COOK_KEY+"/job-") for k in journal.rows):
        raise RuntimeError("Review the existing cooking queue, do not submit another recipe")
    return run_food(client, journal, "cook")


def fill_bobo_trough(client, journal):
    return run_food(client, journal, "feed")
