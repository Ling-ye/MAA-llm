"""Budget and supervised screen-bound checkout for Valley overflow coupons only."""
import argparse
import json
import re
import time
import uuid
from pathlib import Path

from endfield_cloud import controller, capture, shared_root
from endfield_mxu_basic import digest, match_review
from maa_source import checkout, verify
from project_paths import require_execution
from runner import exclusive_lock
from endfield_cloud import game_day, atomic_json


def budget(balance, cap, stock, price, *, display_quantum=1):
    """Avoid spending normal balance even if the displayed value was rounded up."""
    if (any(type(v) is not int for v in (balance, cap, stock, price, display_quantum))
            or min(balance, stock) < 0 or min(cap, price, display_quantum) <= 0):
        raise ValueError("Need reviewed balance, cap, stock and unit price")
    return min(stock, max(0, balance - (display_quantum - 1) - cap) // price)


def read_form(frame, ocr):
    if not ocr([472,178,148,35], r"^雅各布的遗产$"):
        raise ValueError("Jacob's Legacy is not the current purchase dialog")
    fields = {"balance":[1107,16,90,26], "stock":[469,235,63,27],
              "price":[1012,233,87,32], "count":[372,506,65,39], "total":[959,509,99,35]}
    result = {}
    for key, roi in fields.items():
        guess = ocr(roi, r"(?:库存\s*)?[0-9]+$" if key == "stock" else r"^[0-9]+$")
        hit = re.search(r"[0-9]+$",guess or "")
        if not hit:
            raise ValueError("Cannot read exact purchase field: " + key)
        result[key] = int(hit[0])
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("open", "quantity", "buy", "verify"))
    p.add_argument("--frame", type=Path, required=True)
    p.add_argument("--xy", type=int, nargs=2, required=True)
    p.add_argument("--balance", type=int)
    p.add_argument("--cap", type=int)
    p.add_argument("--stock", type=int)
    p.add_argument("--price", type=int)
    p.add_argument("--count", type=int)
    p.add_argument("--total", type=int)
    p.add_argument("--shelf", type=Path)
    p.add_argument("--execute", action="store_true", required=True)
    a = p.parse_args()
    root = shared_root()
    require_execution("endfield")
    verify("endfield")
    from workflow import observe_handoff
    with exclusive_lock(root/"state/workflow-serial.lock"), exclusive_lock(root/"state/pipeline.lock"):
        if observe_handoff("endfield")["status"] != "clear":
            raise ValueError("Another game or worker owns the session")
        day = game_day()
        receipt = root/"state"/f"endfield-cloud-{day}-valley-overflow.attempt.json"
        if receipt.exists() and a.action != "verify":
            raise ValueError("An overflow checkout already has a receipt; do not re-submit")
        frame = a.frame.resolve(strict=True)
        frame.relative_to(root.resolve())
        x,y = a.xy
        run = root/"runs"/("endfield-valley-overflow-"+uuid.uuid4().hex)
        ctl = controller(checkout("endfield"))
        before = capture(ctl,run/"before.png")
        match_review(before,frame)
        if a.action == "verify":
            row=json.loads(receipt.read_text("utf8"))
            if row["status"] != "awaiting_visual_review" or digest(frame) != row["after_sha256"]:
                raise ValueError("Review the original post-purchase screen for this receipt")
            from endfield_cloud_shopping import native_read
            def result_image(_, ocr):
                if (not ocr([588,79,104,37],r"^购买成功$")
                        or not ocr([582,401,118,34],r"^雅各布的遗产$")
                        or not ocr([619,375,45,29],f'^{row["count"]}$')):
                    raise ValueError("Native OCR could not match the item/count on the purchase receipt")
                return True
            native_read(root,checkout("endfield"),result_image,saved_screen=before)
            if not (620 <= x <= 660 and 611 <= y <= 649):
                raise ValueError("Outside the receipt dismiss button")
            row.update(status="visually_verified",expected_balance_after=row["before_balance"]-row["total"],
                       verification_evidence={"path":str(frame),"sha256":digest(frame)})
            atomic_json(receipt,row)
        if a.action == "open" and not (376 <= x <= 515 and 190 <= y <= 305):
            raise ValueError("Outside the reviewed Jacob item card")
        if a.action == "quantity" and not (516 <= x <= 724 and 510 <= y <= 541):
            raise ValueError("Only the reviewed quantity controls may be used")
        if a.action == "buy":
            if not (893 <= x <= 1090 and 568 <= y <= 605):
                raise ValueError("Outside the reviewed purchase button")
            shelf=a.shelf.resolve(strict=True)
            shelf.relative_to(root.resolve())
            if not 0 <= time.time()-shelf.stat().st_mtime <= 300:
                raise ValueError("Get a fresh Valley shelf frame")
            from endfield_cloud_shopping import native_read
            _, facts = native_read(root, checkout("endfield"), read_form, saved_screen=before)
            if facts != {key:getattr(a,key) for key in ("balance","stock","price","count","total")}:
                raise ValueError(f"Live native OCR does not confirm the reviewed form: {facts}")
            if a.cap != 30_000_000:
                raise ValueError("This checkout only supports the reviewed 30 million Valley cap")
            count = budget(a.balance,a.cap,a.stock,a.price)
            exact = capture(ctl,run/"immediate-before.png")
            match_review(exact,before)
            if not count or count != a.count or a.total != count*a.price or game_day()!=day:
                raise ValueError("Form total/count do not match the overflow-only budget")
            row={"status":"submitting","game_day":day,"step":"valley-overflow","controller":"CloudWeb","item":"雅各布的遗产","count":count,
                 "before_balance":a.balance,"cap":a.cap,"stock":a.stock,"unit_price":a.price,"total":a.total,
                 "before_sha256":digest(before),"shelf_sha256":digest(shelf),"run":str(run)}
            with receipt.open("x",encoding="utf8") as file:
                json.dump(row,file,ensure_ascii=False)
        clicked=ctl.post_click(x,y).wait().succeeded
        time.sleep(1.4)
        after=capture(ctl,run/"after.png")
        if a.action=="buy":
            row.update(status="awaiting_visual_review" if clicked else "effect_unknown", after_sha256=digest(after))
            atomic_json(receipt,row)
        print(json.dumps({"click_sent":clicked,"after":str(after)},ensure_ascii=False))


if __name__ == "__main__":
    main()
