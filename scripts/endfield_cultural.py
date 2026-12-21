"""CloudWeb cultural offers: one separately priced, quoted and verified order per click."""
import datetime as dt
import re
from pathlib import Path

from endfield_extras import REGULAR_GIFT, gift_discount, gift_quantity, policy
from endfield_mxu_basic import digest
from runner import game_day


def _integer(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}", value):
        raise ValueError("Expected an exact displayed integer")
    return int(value)


def read_form(frame, ocr):
    """The discount moves the unit price left. Never classify a missed badge as regular."""
    name = ocr([474, 178, 200, 32], ".+")
    matches = [unit for unit, titles in policy()["gifts"].items() if name in titles]
    if len(matches) != 1:
        raise ValueError("Not an identified Valley cultural gift")
    stock = re.fullmatch(r"库存\s*(\d+)", ocr([465, 232, 72, 31], ".+") or "")
    if not stock:
        raise ValueError("Missing current gift stock")
    right = ocr([1027, 228, 72, 40], ".+")
    discount = None if right == "30000" else right
    if right != "30000":
        gift_discount(right)
    price = _integer(ocr([972, 227, 57, 38], ".+") if discount else right)
    return dict(unit=matches[0], title=name, stock=int(stock[1]), unit_price=price, discount=discount,
                balance=_integer(ocr([1108, 11, 88, 36], ".+")),
                quantity=_integer(ocr([369, 507, 47, 37], ".+")),
                total=_integer(ocr([961, 507, 104, 37], ".+")))


def reviewed_order(form, evidence, moment):
    if form["unit"] not in policy()["gifts"] or form["title"] not in policy()["gifts"][form["unit"]]:
        raise ValueError("The selected offer does not match its name")
    regular = form["discount"] is None
    step = ("gift-regular-" if regular else "gift-") + form["unit"]
    review = dict(form, evidence=evidence, phase="gifts", region="valleyiv", currency="ValleyIVStockBills",
                  game_day=game_day(moment), cycle=REGULAR_GIFT if regular else 0, supervised=True,
                  reviewed_at=moment.isoformat(), screen="purchase_dialog", exact_product_dialog_reviewed=True,
                  full_price_reviewed=regular)
    if not regular:
        review["original_unit_price"] = 30000
    qty = gift_quantity(review, policy()["limits"])
    if (type(form["quantity"]) is not int or type(form["total"]) is not int or not qty
            or qty != form["quantity"] or qty * form["unit_price"] != form["total"]):
        raise ValueError("Recheck actual affordable stock, selected quantity and total")
    return step, review


def shot(f):
    return dict(path=str(f), sha256=digest(f))


def buy_one(root, src, reference, *, expected=None):
    from endfield_cloud import run_task
    from endfield_cloud_shopping import native_read
    from endfield_daily_scope import enabled
    if not enabled("all_cultural"):
        raise ValueError("Requires the local all_cultural selection")
    if not reference:
        raise ValueError("Provide a fresh reviewed 1280x720 quote")
    path, form = native_read(root, src, read_form, saved_screen=reference, recognition_only=True)
    step, review = reviewed_order(form, shot(path), dt.datetime.now(dt.timezone.utc))
    if expected and expected != step:
        raise ValueError("Selected cultural product differs from the scheduled step")
    return run_task(root, src, step, path, review)


def settle(root, src, step, balance_image):
    from endfield_cloud import attempt_file, definition, verify_visual
    from endfield_cloud_shopping import native_read
    if not step.startswith("gift-") or not balance_image:
        raise ValueError("Provide gift scope and subsequent balance image")
    record = definition(attempt_file(root, game_day(), step))
    if record["status"] != "awaiting_visual_verification" or record["extra"]["phase"] != "gifts":
        raise ValueError("Only a completed original gift task can be checked")
    reward = Path(record["run"]) / "after.png"
    if reward.stat().st_mtime > balance_image.stat().st_mtime or digest(reward) != record["after_sha256"]:
        raise ValueError("Gift reward missing or later than balance")

    def receipt(frame, ocr):
        return ocr([573,402,134,33], ".+"), _integer(ocr([621,379,38,22], ".+"))

    _, (title, count) = native_read(root, src, receipt, saved_screen=reward, recognition_only=True)
    unit = record["extra"]["unit"]
    if title not in policy()["gifts"][unit]:
        raise ValueError("Review the actual purchased gift")
    _, amount = native_read(root, src, lambda frame, ocr: _integer(ocr([1107,11,89,36], ".+")),
                            saved_screen=balance_image, recognition_only=True)
    result = dict(outcome="purchased", unit=unit, balance_after=amount, quantity_received=count,
                  visually_confirmed=True, evidence_sha256=digest(balance_image), reward=shot(reward))
    return verify_visual(root, step, balance_image, f"OCR {title} x{count}, balance {amount}", result, locked=True)
