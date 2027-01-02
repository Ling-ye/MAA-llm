"""Read the material list and the held-item tooltip without a game controller."""
import json
from pathlib import Path
import re

from supervised_evidence import contained, sha


def reconcile(labels, capacity):
    """Every scale must agree, including any disagreement between UI sources."""
    name, card, detail, volume = labels
    if not all(re.fullmatch(r"[0-9]{1,7}", s) for s in (card, detail, volume)):
        raise ValueError("Incomplete material numbers")
    card, detail, volume = map(int, (card, detail, volume))
    if not volume or type(capacity) is not int or not 0 < capacity <= 100000:
        raise ValueError("Invalid item volume or capacity")
    quantity, remainder = divmod(capacity, volume)
    if card != detail:
        status = "stock_conflict"
    elif remainder or not 1 <= quantity <= (14000 if name == "砂叶粉末" and volume == 1 else 6000):
        status = "invalid_quantity"
    elif card < quantity:
        status = "low_stock"
    else:
        status = "consistent"
    return dict(status=status, item_name=name, card_stock=card, detail_stock=detail,
                capacity=capacity, item_volume=volume,
                quantity=None if remainder else quantity, game_action_performed=False)


def read_detail(frame, cell, recognize):
    # The tooltip flips above or below the selected cell. Don't extrapolate
    # from its position or from a similar item icon.
    # Full capsule stock can occupy either of the first two columns.
    if cell in ([1, 1], [2, 1]):
        try:
            dx=74*(cell[0]-1)
            capsule = read_regions(frame, [(a+dx,b,c+dx,d) for a,b,c,d in
               [(119,220,250,253), (50,224,104,243),(192,650,276,674),(59,191,85,211)]], recognize)
        except ValueError:
            capsule = None
        if (capsule and capsule[0]=="精选荞愈胶囊" and capsule[3]=="50"
                and re.fullmatch(r"仓储[0-9]{1,5}",capsule[2])):
            return [capsule[0],capsule[1],capsule[2][2:],capsule[3]]
    if cell in ([2, 3], [3, 3], [4, 3], [5, 3]):
        boxes = [(195,10,330,41), (128,449,176,467), (264,414,343,437), (134,415,157,434)]
        if cell == [3, 3]:
            # Verified third-column tooltip after the previous warehouse depleted stock.
            boxes = [(269,10,404,41), (202,449,250,467), (338,414,417,437), (202,414,238,435)]
        elif cell == [4, 3]:
            boxes = [(343,10,478,41), (276,449,324,467), (412,414,491,437), (282,415,305,434)]
        elif cell == [5, 3]:
            boxes = [(417,10,552,41), (350,449,398,467), (486,414,565,437), (356,415,379,434)]
        name = "蓝铁装备原件"
    elif cell in ([1,4], [2,4], [4,4]):
        dx = 74*(cell[0]-1)
        boxes = [(a+dx,b,c+dx,d) for a,b,c,d in
                 ((121,44,256,75), (56,562,101,579), (190,448,269,471), (60,527,83,546))]
        name = "蓝铁装备原件"
    elif cell == [5, 1]:
        boxes = [(415,221,546,253), (346,224,400,243), (482,650,571,674), (355,191,381,211)]
        name = "精选荞愈胶囊"
    elif cell == [1, 1]:
        boxes = [(121,220,308,252), (49,224,109,242), (216,623,284,653), (54,192,91,211)]
        name = "灼铜装备原件"
    elif cell in ([2, 1], [4, 1]):
        dx = 74*(cell[0]-2)
        boxes = [(x1+dx,y1,x2+dx,y2) for x1,y1,x2,y2 in
                 ((197,220,326,252), (123,224,183,242), (294,649,358,676), (134,191,161,210))]
        name = "赤铜耐压罐"
    elif cell != [1,3]:
        raise ValueError("Uncalibrated tooltip. Review the original material detail")
    if cell in ([1,3], [2,3], [3,3]):
        # The two canisters share a title and volume. Require the gas label too.
        dx = 74 * (cell[0] - 3)
        gas_boxes = [(x1+dx,y1,x2+dx,y2) for x1,y1,x2,y2 in
                     ((269,10,403,41),(202,449,251,467),(338,436,428,462),
                      (206,415,233,434),(326,79,379,103))]
        if cell == [2,3]:
            gas_boxes[-1] = (252,81,304,101)
        elif cell == [1,3]:
            gas_boxes[-1] = (181,79,225,102)
        try:
            can = read_regions(frame, gas_boxes, recognize)
        except ValueError:
            can = None
        if can and can[0] == "赤铜耐压罐" and can[3:] == ["50","惰气"] and can[2].startswith("仓储"):
            return [can[0]+"（惰气）",can[1],can[2].removeprefix("仓储"),can[3]]
        if cell == [1,3]:
            raise ValueError("First-column gas canister not confirmed")
    labels = read_regions(frame,boxes,recognize)
    if name == "蓝铁装备原件" and labels[0] == "高晶装备原件" and labels[3] == "50":
        name = labels[0]
    if cell == [3,3] and labels[0] == "灼铜装备原件" and labels[3] == "500":
        name = labels[0]
    if labels[0] != name:
        raise ValueError("Unrecognized material name")
    if name == "精选荞愈胶囊" and labels[3] != "50":
        raise ValueError("Unexpected capsule volume")
    if name in ("蓝铁装备原件", "高晶装备原件", "精选荞愈胶囊") or (cell == [3,3] and name == "灼铜装备原件"):
        if not labels[2].startswith("仓储"):
            raise ValueError("Missing warehouse label")
        labels[2] = labels[2].removeprefix("仓储")
    return labels


def read_regions(frame, boxes, recognize):
    from PIL import ImageOps
    import numpy as np
    gray = frame.convert("L")
    crops = []
    for box in boxes:
        region = ImageOps.autocontrast(gray.crop(box))
        if np.asarray(region).mean() < 128:
            region = ImageOps.invert(region)
        for scale in (3, 4, 5):
            enlarged = region.resize((region.width * scale, region.height * scale))
            crops.append(np.asarray(enlarged.convert("RGB")))
    readings, _ = recognize(crops)
    if len(readings) != len(crops) or any(not score >= .9 for _, score in readings):
        raise ValueError("Material OCR inconclusive")
    labels = []
    for i in range(0, len(crops), 3):
        values = {text.strip() for text, _ in readings[i:i+3]}
        if len(values) != 1:
            raise ValueError("Material readings disagree across scales")
        labels.append(values.pop())
    return labels


def read_powder(path, cell):
    """Match the held card, its unit volume and the separate local stock in the tooltip."""
    from daily_vision import Frame
    column,row = cell
    if not (1 <= column <= 5 and 1 <= row <= 4):
        raise ValueError("Need a complete visible material card")
    f=Frame(path.read_bytes(),"endfield")
    dx,dy=(column-1)*74,(row-1)*112
    title=f.one("砂叶粉末",(135+dx,10,210+dx,270),.95)
    stock=f.one(r"本地仓储\d{1,5}(?:携带0)?",(165+dx,title.center[1]+407,290+dx,title.center[1]+440),.95)
    listed=f.one(r"\d{1,5}",(50+dx,222+dy,112+dx,247+dy),.93)
    volume=f.read((61+dx,190+dy,80+dx,212+dy),r"1",scales=(3,4))
    return [title.text,listed.text,stock.text.removeprefix("本地仓储").removesuffix("携带0"),volume]


def inspect_saved(root, review, recognize=None):
    from PIL import Image
    from endfield_cloud_regions import cargo_unchanged
    from endfield_valley_transfer import NODES, WULING
    path = contained(root, review)
    folder = path.parent
    if (path.name != "inspection.json" or folder.parent != (Path(root)/"runs").resolve()
            or not re.fullmatch(r"cargo-inspection-[0-9a-f]{32}", folder.name)):
        raise ValueError("Use a local cargo inspection receipt")
    record = json.loads(path.read_bytes())
    if record["node"] not in (NODES | WULING) or record["status"] not in (
            "detail_review_required", "inspect_before_and_after"):
        raise ValueError("Unresolved material inspection")
    hashes = {}
    for role, filename in (("before","before.png"),("detail","detail.png"),("screen","released.png")):
        image = contained(root, record[role])
        if image != folder/filename or image.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Mismatched inspection evidence")
        hashes[filename] = sha(image.read_bytes())
    if "frame_hashes" in record and record["frame_hashes"] != hashes:
        raise ValueError("Cargo evidence changed")
    if not cargo_unchanged(folder/"before.png", folder/"released.png"):
        raise ValueError("Box state changed during material inspection")
    if recognize is None:
        from rapidocr_onnxruntime import RapidOCR
        recognize = RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=1).text_rec
    with Image.open(folder/"detail.png") as frame:
        if frame.size != (1280,720):
            raise ValueError("Unexpected material screenshot size")
        if record.get("layout") == "sandleaf_powder":
            from endfield_valley_transfer import BOX_VOLUMES
            if record["capacity"] != BOX_VOLUMES[record["node"]]:
                raise ValueError("Powder box capacity and depot differ")
            labels = read_powder(folder/"detail.png",record["cell"])
        elif record.get("layout") == "scrolled_blue_iron":
            from endfield_cargo_scroll import read_scrolled_blue
            if record["node"] not in NODES:
                raise ValueError("Scrolled material search is Valley-only")
            with Image.open(folder/"before.png") as before:
                labels = read_scrolled_blue(before,frame,record["cell"],recognize)
        elif record.get("layout") is None:
            labels = read_detail(frame, record["cell"], recognize)
        else:
            raise ValueError("Unknown cargo inspection layout")
    result = reconcile(labels, record["capacity"])
    return {**result, "node":record["node"], "frame_hashes":hashes,
            "hashes_bound_at_capture":"frame_hashes" in record, "inspection_sha256":sha(path.read_bytes())}


def check_reservation(root, frame):
    """Bind the offline result to the reviewed live tooltip, not a different depot."""
    detail = contained(root, frame["supporting_evidence"]["item_identity"]["path"])
    if not detail.parent.name.startswith("cargo-inspection-"):
        if frame.get("item_name") == "砂叶粉末":
            raise ValueError("Powder requires a bound material inspection")
        return  # Original supervised screenshots have their own review path.
    result = frame.get("cargo_check")
    if not isinstance(result, dict) or result.get("status") != "consistent":
        raise ValueError("Missing or ambiguous cargo inventory check")
    manifest = detail.with_name("inspection.json")
    raw = manifest.read_bytes()
    record = json.loads(raw)
    if frame.get("item_name") == "砂叶粉末" and (
            record.get("layout") != "sandleaf_powder" or inspect_saved(root,manifest) != result):
        raise ValueError("Recheck the original powder card and tooltip")
    if (detail.name != "detail.png" or manifest.parent.parent != (Path(root)/"runs").resolve()
            or sha(raw) != result.get("inspection_sha256")
            or result.get("hashes_bound_at_capture") is not True
            or record.get("status") != "detail_review_required"
            or record.get("empty_indicators_unchanged") is not True
            or record.get("node") != frame["node"] or result.get("node") != frame["node"]
            or record.get("capacity") != frame["capacity"]):
        raise ValueError("Unbound or mismatched material inspection")
    hashes = {name: sha(contained(root, detail.with_name(name)).read_bytes())
              for name in ("before.png", "detail.png", "released.png")}
    if result.get("frame_hashes") != hashes or record.get("frame_hashes") != hashes:
        raise ValueError("Changed material inspection frames")
    if (any(result.get(key) != frame[key] for key in ("item_name","quantity","capacity","item_volume"))
            or result.get("card_stock") != frame["stock_quantity"]
            or result.get("detail_stock") != frame["stock_quantity"]):
        raise ValueError("The material card, tooltip and reviewed quantity must agree")
