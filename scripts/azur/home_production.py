"""Blue home production: exact building, recipe, quantity and settlement checks."""
from dataclasses import dataclass, replace
import json
import re
import time

from project_paths import config_path
from azur_cloud import ScreenTimeout
from .daily_tasks import daily_field, exit_to_field, home_hub_ready, open_home_hub
from .home_food import COOK_KEY, COOK_LIMIT, rows, unique
from .state import frame_file

MILL = "home-mill"
WORKSHOP = "home-workshop"
TAB = (1540, 90, 1890, 465)
GOODS_TAB = (875,153,962,248)
HEADER = (0, 0, 530, 241)
HUB_BUILD = (125, 675, 345, 773)
BUILDINGS = (115, 152, 1540, 939)
EDITOR = (730, 120, 1870, 1040)
RECIPE_LIST = (490, 230, 1205, 916)
CONFIRM = (375, 278, 1560, 892)
MILL_NAMES = ("派派粉", "红茄酱", "玉米粉", "面粉")
MILL_RECIPES = ("面粉", "新月薯泥", "狼椒粉", "红茄酱", "玉米粉", "派派粉")
PRODUCT = "灵角摆饰"
SMALL_COOKIE = "小份波波饼"
DETAIL_TITLE = (1240,169,1730,255)
MATERIALS = (1230,327,1670,532)
QUANTITY = (1352,797,1584,855)
MINIMUM = (1252,800,1305,861)
MAXIMUM = (1638,800,1689,864)
START = (1512,867,1682,929)
QUEUE = (190,542,450,957)
MAX_NATIVE_BATCH = 100
ALIASES = {SMALL_COOKIE: (SMALL_COOKIE,"普通"+SMALL_COOKIE), PRODUCT:(PRODUCT,"普通"+PRODUCT)}
for _recipe in MILL_RECIPES:
    _name = "金麦面粉" if _recipe == "面粉" else _recipe
    ALIASES[_recipe] = (_name, "普通"+_name, "优质"+_name, "卓越"+_name)

PROHIBITED = ("付费", "充值", "星珀", "源晶", "立即完成", "快速完成", "购买材料",
              "自动购买", "自动补足", "自动替代", "替代材料")


@dataclass(frozen=True)
class Production:
    key: str
    building: str
    priority: tuple
    quantity: int
    rotate_recipes: bool = False


def policies(path=None):
    data=json.loads((path or config_path("azur-home-production.json")).read_text("utf-8-sig"))
    if data.get("schema")!=1 or set(data)-{"schema","mill","workshop"}:
        raise ValueError("Invalid Blue home production configuration")
    plans={}
    for key, fields, buildings, names in (
        (MILL,"mill",{"磨坊"},set(MILL_NAMES)),
        (WORKSHOP,"workshop",{"工作室"},{PRODUCT}),
    ):
        spec=data[fields]
        order=spec["priority"]
        quantity=spec["quantity"]
        rotate=spec.get("rotate_recipes", False)
        if type(rotate) is not bool or (rotate and key != MILL):
            raise ValueError("Only the mill supports recipe rotation")
        if rotate:
            names=set(MILL_RECIPES)
        if (not isinstance(order,list) or len(order)!=len(names) or set(order)!=names
                or spec["building"] not in buildings or type(quantity) is not int or not 1<=quantity<=400):
            raise ValueError("Invalid station, recipe or production quantity")
        plans[key]=Production(key,spec["building"],tuple(order),quantity,rotate)
    return plans


def target(data, *names):
    row=unique(data,names)
    return row[1] if row else None


def label(frame, region, *names):
    return target(rows(frame,region),*names)


def building_management(frame):
    return bool(label(frame,HEADER,"建筑管理") and label(frame,TAB,"生产建筑"))


def open_buildings(client):
    frame=client.frame()
    if building_management(frame):
        return frame
    frame=open_home_hub(client)
    marker=label(frame,HUB_BUILD,"建筑管理")
    if not marker:
        raise RuntimeError("No exact 建筑管理 control")
    client.click(marker)
    return client.wait(building_management,timeout=12,description="exact building management page")


def confirmed_building(frame, plan):
    return bool(label(frame,(45,143,320,245),plan.building)
                or label(frame,HEADER,plan.building)
                or label(frame,(1060,15,1900,172),plan.building))


def visible_cards(frame, names):
    return [xy for value,xy in rows(frame,BUILDINGS) if value in names]


def occupied_workshop_tile(frame, plan):
    """Locate a hidden first card using the visible neighbours, then require its title."""
    if plan.key != WORKSHOP:
        return None
    labels = rows(frame, BUILDINGS)
    # A shorter building list numbers this row 17–20. Require all three
    # neighbours and their captions, not just the position of a status icon.
    adjacent = []
    for number, caption in ((18,"熔炼铺"), (19,"纺织铺"), (20,"料理铺")):
        hits = [pt for text,pt in labels if text.upper() in (f"NO.{number}",f"NO{number}")]
        if len(hits) != 1:
            break
        x,y = hits[0]
        if not any(t == caption and abs(cx-x)<55 and 0 < cy-y < 50 for t,(cx,cy) in labels):
            break
        adjacent.append((x,y))
    if len(adjacent)==3:
        x,y=adjacent[0]
        if (580 <= x <= 635 and 180 <= y <= 765
                and all(abs(ay-y)<=12 and abs(ax-x-i*348)<=15 for i,(ax,ay) in enumerate(adjacent))
                and any(t in ("待收取","工作中") and abs(bx-330)<45 and 150<by-y<205
                        for t,(bx,by) in labels)):
            return round(x-348+60),round(y+58)
    anchors = {}
    for text, xy in labels:
        match = re.fullmatch(r"NO[.]?(25|26|27|28)", text, re.I)
        if match:
            number = int(match[1])
            if number in anchors:
                return None
            anchors[number] = xy
    if len(anchors) >= 2:
        # Any two visible numbers in this row locate the obscured first card.
        left,right = min(anchors),max(anchors)
        x,y = anchors[left]
        spacing = (anchors[right][0] - x) / (right-left)
        if not 325 <= spacing <= 375 or any(
                abs(ay-y)>15 or abs(ax-x-(number-left)*spacing)>15
                for number,(ax,ay) in anchors.items()):
            return None
        point = (round(x - (left-25)*spacing + 60), round(y + 58))
    elif 27 in anchors:
        x, y = anchors[27]
        # No.27 is the textile shop in column three. Its caption and the four
        # status badges locate column one even when No.28 is also obscured.
        if not any(text == "纺织铺" and abs(tx - x) < 55 and 0 < ty - y < 50
                   for text, (tx, ty) in labels):
            return None
        badges = sorted((bx, by) for text, (bx, by) in labels
                        if text in {"待收取", "工作中", "空闲中"} and 145 < by - y < 215)
        if (len(badges) != 4 or abs(badges[2][0] - x) >= 90
                or max(by for _, by in badges) - min(by for _, by in badges) > 15
                or any(not 315 < right[0] - left[0] < 390 for left, right in zip(badges, badges[1:]))):
            return None
        point = (round(badges[0][0]), round(y + 65))
    else:
        return None
    return point if 230 <= point[0] <= 435 and 195 <= point[1] <= 915 else None


def hidden_mill_tile(frame, plan):
    """The output icon can replace the mill caption on the 13–16 row."""
    if plan.key != MILL or not plan.rotate_recipes:
        return None
    labels=rows(frame,BUILDINGS)
    anchors=[]
    for n,caption in ((14,"孵化桩"),(15,"锻造铺"),(16,"孵化桩")):
        hits=[point for text,point in labels if text.upper() in (f"NO.{n}",f"NO{n}")]
        if len(hits)!=1:
            return None
        x,y=hits[0]
        if not any(t==caption and abs(cx-x)<55 and 0<cy-y<50 for t,(cx,cy) in labels):
            return None
        anchors.append((x,y))
    x,y=anchors[0]
    if (580<=x<=635 and 180<=y<=745
            and all(abs(b-y)<=12 and abs(a-x-i*348)<=15 for i,(a,b) in enumerate(anchors))
            and any(t in ("待收取","工作中") and abs(a-330)<45 and 150<b-y<205
                    for t,(a,b) in labels)):
        return round(x-348+60),round(y+100)
    return None


def open_producer(client, plan):
    frame=client.frame()
    if confirmed_building(frame,plan):
        return frame
    frame=open_buildings(client)
    names=(plan.building,)
    for _ in range(12):
        found=visible_cards(frame,names)
        # At the bottom fade only the caption may be visible. Scroll until
        # the actual card is visible and stable before entering a station.
        if len(found)==1 and found[0][1] <= 765:
            anchor=found[0]
            for _ in range(4):
                fresh = client.frame()
                check = visible_cards(fresh,names) if building_management(fresh) else []
                if len(check) > 1:
                    raise RuntimeError("Several production buildings match")
                current = check[0] if check and check[0][1] <= 765 else None
                if current and anchor and max(abs(a-b) for a,b in zip(anchor,current)) <= 8:
                    break
                anchor = current
                time.sleep(.3)
            else:
                raise ScreenTimeout("Building card moved before opening")
            client.click((current[0]+68,current[1]+66))
            return client.wait(lambda im:confirmed_building(im,plan),timeout=12,
                               description=f"exact {plan.building} title")
        if len(found)>1:
            raise RuntimeError("Several production buildings match; cannot choose one confidently")
        hidden = hidden_mill_tile if plan.key == MILL else occupied_workshop_tile
        if not found and (tile:=hidden(frame,plan)):
            for _ in range(4 if plan.key == MILL else 1):
                fresh = client.frame()
                current = hidden(fresh, plan) if building_management(fresh) else None
                if current is None:
                    raise ScreenTimeout("Producer card not confirmed after scrolling")
                if max(abs(a-b) for a,b in zip(tile, current)) <= 8:
                    break
                tile = current
                if plan.key == MILL:
                    time.sleep(.3)
            else:
                raise ScreenTimeout("Producer card position changed before opening")
            client.click(current)
            return client.wait(lambda im:confirmed_building(im,plan),timeout=12,
                               description="exact station title after opening its hidden-caption card")

        # CloudShell emits one wheel notch regardless of a larger delta.
        # Move only the proven list; bind updated labels and their positions.
        def signature(im):
            return tuple(sorted((t,round(x/12),round(y/12)) for t,(x,y) in rows(im,BUILDINGS)))
        old=signature(frame)
        for _ in range(4):
            client.check()
            if not client.backend.scroll(-1,1070,820,gw=client.window):
                raise RuntimeError("Building list scroll not delivered")
            time.sleep(.12)
        frame=client.wait(lambda im:building_management(im) and signature(im)!=old,
                          timeout=15,description="building list scroll change")
        # The first change may be an intermediate scroll frame.
        time.sleep(.35)
        frame=client.wait(building_management,timeout=10,description="production list after scroll")
    raise ScreenTimeout(f"Producer not found: {plan.building}")


def editor_open(frame, plan):
    return confirmed_building(frame,plan) and any(
        t in {n for name in plan.priority for n in ALIASES.get(name,(name,))}
        for t,_ in rows(frame,RECIPE_LIST))


def goods_selected(frame):
    from PIL import Image
    goods=label(frame,GOODS_TAB,"商品")
    if not goods:
        return False
    view=frame.convert("RGB").resize((1920,1080),Image.Resampling.BILINEAR)
    x,y=map(round,goods)
    pixels=view.crop((x-20,y-12,x+20,y+12)).getdata()
    gold=sum(r>=166 and r>=g+24 and g>=b+25 for r,g,b in pixels)
    return gold>=45


def open_workshop_goods(client, frame, plan):
    goods=label(frame,GOODS_TAB,"商品")
    if not goods:
        frame=client.wait(lambda im:confirmed_building(im,plan) and label(im,GOODS_TAB,"商品"),
                          timeout=15,description="exact workshop title and 商品 category")
        goods=label(frame,GOODS_TAB,"商品")
        if not goods:
            raise ScreenTimeout("Exact 商品 category not found")
    if not goods_selected(frame):
        client.click((goods[0],goods[1]-31))
        frame=client.wait(lambda im:confirmed_building(im,plan) and goods_selected(im),
                          timeout=9,description="selected 商品 category")
    return client.wait(lambda im:editor_open(im,plan) and goods_selected(im),timeout=9,
                       description="商品/灵角摆饰 recipe list")

def safe(data):
    return not any(any(word in text for word in PROHIBITED) for text,_ in data)


def number(data, names):
    matches=[]
    for text,_ in data:
        m=re.fullmatch(r"(.+?):?([0-9]{1,6})(?:份|件|个)?",text)
        # Match the known prefix first, so a greedy prefix cannot swallow digits.
        if m is None:
            continue
        for n in names:
            m=re.fullmatch(re.escape(n)+r":?([0-9]{1,6})(?:份|件|个)?",text)
            if m:
                matches.append(int(m[1]))
                break
    return matches[0] if len(matches)==1 else None


@dataclass(frozen=True)
class Quote:
    recipe: str
    batches: int | None
    limit: int
    yield_each: int
    start: tuple | None
    maximum: tuple | None
    amount_control: tuple | None
    plus: tuple | None
    minus: tuple | None
    material: tuple=()
    native: bool=False


def qty_value(frame):
    valid=[(int(text),point) for text,point in rows(frame,QUANTITY) if re.fullmatch(r"[1-9][0-9]{0,2}",text)]
    return valid[0] if len(valid)==1 else (None,None)


def value_pairs(frame,expected=()):
    pairs={}
    # Narrow OCR sometimes reads the slash as 7 (e.g. 48167500).
    # Retry at native context width and bind only the ingredient box.
    for region in (MATERIALS,(1230,159,1730,956),(1200,300,1680,512)):
        if region == (1200,300,1680,512) and pairs:
            break
        for text,point in rows(frame,region):
            x,y=point
            if not (1230<=x<=1670 and 327<=y<=532):
                continue
            m=re.fullmatch(r"(\d{1,7})/(\d{1,5})",text)
            if m and int(m[2])>0:
                bucket=(round(x/24),round(y/24))
                numbers=(int(m[1]),int(m[2]))
                if bucket in pairs and pairs[bucket]!=numbers:
                    return ()
                pairs[bucket]=numbers
            elif expected and re.fullmatch(r"[0-9]{3,13}",text):
                # Only reconcile an independently known amount. The OCR may
                # render "/" as "7"; no general insertion of punctuation.
                candidates=[pair for pair in expected if text==f"{pair[0]}7{pair[1]}"]
                if len(candidates)==1:
                    bucket=(round(x/24),round(y/24))
                    if bucket in pairs and pairs[bucket]!=candidates[0]:
                        return ()
                    pairs[bucket]=candidates[0]
            elif re.fullmatch(r"\d+(?:\.\d+)?万/\d+",text):
                # Compact OCR cannot establish the exact material debit.
                return ()
    return tuple(pairs[key] for key in sorted(pairs))



def workshop_material(frame):
    return split_material(frame)


def split_material(frame, *, mill_shortage=False):
    """Check the actual diagonal separator before independently reading both numbers."""
    if getattr(frame,"size",None)!=(1280,720):
        return ()
    import cv2
    import numpy as np
    raw=frame.convert("RGB").crop((822,258,910,279))
    mask=(np.asarray(raw.convert("L")) < 173).astype("uint8")
    boxes=sorted((int(x),int(w)) for x,y,w,h,_ in cv2.connectedComponentsWithStats(mask)[2][1:]
                 if 3<=y<=7 and 9<=h<=13 and 2<=w<=9)
    def slash(x,w):
        strip=mask[5:16,x:x+w]
        return (4<=w<=6 and all(1<=n<=3 for n in strip.sum(axis=1))
                and strip[:2,-2:].any() and strip[-2:,:2].any()
                and not strip[:2,:2].any() and not strip[-2:,-2:].any())
    indices=[i for i,(x,w) in enumerate(boxes) if slash(x,w)]
    if len(indices)!=1 or not 0<indices[0]<len(boxes)-1:
        return ()
    i=indices[0]
    x,w=boxes[i]
    if mill_shortage:
        # Only the red 0/3 of a single 派派粉 unit. Never infer positive stock.
        if i != 1 or len(boxes) != 3:
            return ()
        rgb = np.asarray(raw, dtype="int16")
        red = ((rgb[:,:,0] - rgb[:,:,1] > 45) & (rgb[:,:,0] - rgb[:,:,2] > 45)).astype("uint8")
        components = cv2.connectedComponentsWithStats(red)[2][1:]
        if len(components) != 1:
            return ()
        left, top, width, height, area = components[0]
        if not (abs(left-boxes[0][0]) <= 1 and left+width <= x and 3 <= top <= 6
                and 7 <= width <= 9 and 10 <= height <= 13 and 30 <= area <= 70):
            return ()
        holes = cv2.connectedComponentsWithStats(1-red)[2][2:]
        if len(holes) != 1 or not (2 <= holes[0][2] <= 6 and 4 <= holes[0][3] <= 10):
            return ()
        for roi in (MATERIALS, (1230,159,1730,956), (1200,300,1680,512)):
            tokens = [s for s,(cx,cy) in rows(frame,roi) if 1250 < cx < 1350 and 380 < cy < 425]
            if tokens != ["073"]:
                return ()
        return ((0,3),)
    from azp.ocr_engine import get_ocr
    bounds=((boxes[0][0]-4,x),(x+w,boxes[-1][0]+boxes[-1][1]+4))
    strips=[np.asarray(raw.crop((l,2,r,19)).resize(((r-l)*4,68))) for l,r in bounds]
    reads,_=get_ocr().text_rec(strips)
    if len(reads)!=2 or not all(score>=.93 and s.isdecimal() and len(s)==n
                                for (s,score),n in zip(reads,(i,len(boxes)-1-i))):
        return ()
    a,b=(s for s,_ in reads)
    matches=[s for s,(cx,cy) in rows(frame,MATERIALS) if 1250<cx<1350 and 380<cy<425]
    if matches!=[a+"7"+b] or int(b)==0:
        return ()
    return ((int(a),int(b)),)


def native_quote(frame,plan,recipe,*,require_start=True,expected_material=()):
    if (not confirmed_building(frame,plan) or not label(frame,DETAIL_TITLE,*ALIASES.get(recipe,(recipe,)))
            or (plan.key==WORKSHOP and not goods_selected(frame))):
        return None
    quantity,control=qty_value(frame)
    materials=value_pairs(frame,expected_material)
    if not materials and plan.key==WORKSHOP and recipe==PRODUCT:
        materials=workshop_material(frame)
    if (not materials and plan.key==MILL and recipe=="派派粉" and quantity==1
            and require_start and not expected_material):
        materials=split_material(frame,mill_shortage=True)
    start=label(frame,START,"开始生产")
    if not quantity or not materials or (require_start and not start):
        return None
    if plan.key == COOK_KEY and (recipe != SMALL_COOKIE or len(materials) != 1
                                 or materials[0][1] not in (4, 4 * quantity)):
        return None
    data=rows(frame,(1230,159,1730,956))
    if not safe(data):
        return None
    # This UI may switch required material from per unit to current total
    # after editing or queueing. Only quantity-one or a known prior per-unit
    # cost can be used to calculate larger-stock availability.
    limit=min(n//rate for n,rate in materials)
    return Quote(recipe,quantity,limit,1,start,label(frame,MAXIMUM,"MAX"),control,None,None,materials,True)


def quote(frame, plan, recipe):
    if not confirmed_building(frame,plan):
        return None
    native = native_quote(frame,plan,recipe)
    if native is not None:
        return native
    data = rows(frame,EDITOR)
    if not safe(data) or not target(data,recipe):
        return None
    limit=number(data,("可制作","最多可制作","可生产","最多可生产"))
    per=number(data,("单次产出","每次产出","每份产出","单次生产"))
    if limit is None or per is None or not 1<=per<=50:
        return None
    amount=number(data,("数量","制作数量","生产数量"))
    qty_edit=target(data,"输入数量","自定义数量","修改数量")
    return Quote(recipe,amount,limit,per,target(data,"开始制作","开始生产","确认制作","确认生产"),
                 target(data,"最大","MAX"),qty_edit,target(data,"+"),target(data,"-","−"))


class RecipeUnreadable(RuntimeError):
    pass


def pick_recipe(client, frame, plan, *, previous=None, still_needed=None):
    from azur_cloud import ScreenTimeout
    def selected(im, recipe):
        result = quote(im,plan,recipe)
        if result is None and plan.key == WORKSHOP:
            result = native_quote(im,plan,recipe,require_start=False)
        return result

    for recipe in ((previous,) if previous else plan.priority):
        chosen=selected(frame,recipe)
        if not chosen:
            marker=label(frame,RECIPE_LIST,*ALIASES.get(recipe,(recipe,)))
            if not marker:
                # Missing OCR for the preferred recipe does not mean it is
                # unavailable; never manufacture a lower-priority substitute.
                raise RecipeUnreadable("Preferred recipe not recognized: "+recipe)
            client.click((marker[0],marker[1]-62) if plan.key in (WORKSHOP,COOK_KEY) else (marker[0]+48,marker[1]))
            try:
                frame=client.wait(lambda im:selected(im,recipe),timeout=8,description="recipe quote: "+recipe)
            except ScreenTimeout as exc:
                raise RecipeUnreadable("Could not confirm ingredients and quantity for "+recipe) from exc
            chosen=selected(frame,recipe)
        if chosen.native and chosen.batches!=1:
            frame=stock_one(client,frame,plan,chosen)
            chosen=native_quote(frame,plan,recipe,require_start=False)
            if not chosen or chosen.batches!=1:
                raise RuntimeError("Unit material quote not recognized")
        # A positively recognized insufficient limit may advance priority.
        required=plan.quantity if still_needed is None else still_needed
        if plan.key == WORKSHOP or (required%chosen.yield_each==0 and required//chosen.yield_each<=chosen.limit):
            return frame,chosen
    return frame,None


def top_amount_editor(frame):
    labels=rows(frame,(1690,0,1910,55))
    confirm=target(labels,"确认")
    cancel=target(labels,"取消")
    return confirm if confirm and cancel else None


def entered_amount(frame, desired):
    # Read the digits first. A blinking caret can join the last zero ("1od").
    # Wait for a clean frame, never reinterpret letters as digits.
    values = rows(frame, (0, 0, 240, 56))
    if (desired==100 and getattr(frame,"size",None)==(1280,720) and len(values)==1
            and not values[0][0].isdigit() and top_amount_editor(frame)):
        # In the 720p cloud editor the caret extends above and below all three
        # digits. Require it to be the final mark before reading two tight crops.
        gray=frame.convert("L")
        if (all(gray.getpixel((31,y))<175 for y in range(13,27))
                and gray.crop((33,13,145,27)).getextrema()[0]>=175
                and all([t for t,_ in rows(frame,(12,12,right,50))]==["100"] for right in (46,48))):
            return top_amount_editor(frame)
    return (len(values) == 1 and values[0][0] == str(desired)
            and top_amount_editor(frame))


def scaled_materials(unit, desired):
    # OCR can replace a slash with "7". Bind to an independently observed
    # unit price and unchanged stock, never infer a rate from joined digits.
    if unit.batches != 1 or not 1 <= desired <= MAX_NATIVE_BATCH:
        return ()
    return tuple((supply, rate * desired) for supply, rate in unit.material)


def native_quantity(client, frame, plan, recipe, desired):
    quote_now=native_quote(frame,plan,recipe,require_start=False)
    if not quote_now or not quote_now.amount_control:
        raise RuntimeError("Native producer quantity control not recognized")
    if quote_now.batches==desired:
        return frame
    # Some mills now offer MAX=500. Our per-order ceiling remains 100.
    use_max = (plan.key != MILL and desired == MAX_NATIVE_BATCH) or (
        plan.key == WORKSHOP and quote_now.batches == 1 and desired == quote_now.limit)
    edge = quote_now.maximum if use_max else label(frame,MINIMUM,"MIN") if desired == 1 else None
    if edge:
        client.click(edge)
        # A full six-region OCR pass on the transition frame can consume the
        # entire wait. Poll the number first, then verify the full quotation.
        def settled(im):
            if qty_value(im)[0] != desired:
                return False
            q = native_quote(im, plan, recipe, require_start=False,
                             expected_material=scaled_materials(quote_now, desired))
            return q is not None and q.batches == desired
        # Give the OCR pass time to finish when both cloud clients are active.
        try:
            return client.wait(settled, timeout=45, description="verified native MAX/MIN quantity")
        except RuntimeError:
            from project_paths import runtime_root
            from uuid import uuid4
            from .state import frame_file
            frame_file(client.frame(), runtime_root()/"evidence"/"azur"/f"quantity-{uuid4().hex}.png")
            raise
    client.click(quote_now.amount_control)
    client.wait(top_amount_editor,timeout=15,description="official top numeric entry and cancel")
    client.key("backspace")
    client.check()
    if not client.backend.type_text(str(desired),gw=client.window):
        raise RuntimeError("Quantity text was not delivered")
    verified=client.wait(lambda im:entered_amount(im,desired),timeout=25,
                         description="official numeric entry with exact digits")
    client.click(top_amount_editor(verified))
    if plan.key == MILL and desired == MAX_NATIVE_BATCH:
        # The web client may append the original 1 when the editor loses focus.
        im = client.wait(lambda f: not top_amount_editor(f) and confirmed_building(f,plan),
                         timeout=12,description="mill editor closed")
        client.click((1480,740))
        im = client.wait(lambda f: qty_value(f)[0] in (desired,desired+1), timeout=12,
                         description="stable mill quantity")
        if qty_value(im)[0] == desired+1:
            expected = tuple((n,rate*(desired+1)) for n,rate in quote_now.material)
            def one_more(f):
                extra = native_quote(f,plan,recipe,require_start=False,expected_material=expected)
                return (extra and quote_now.batches == 1 and extra.batches == desired+1
                        and extra.amount_control and 1450 <= extra.amount_control[0] <= 1490
                        and 815 <= extra.amount_control[1] <= 850 and extra.material == expected)
            client.wait(one_more,timeout=30,description="confirmed extra digit and matching ingredient total")
            client.click((1316,832))
    return client.wait(lambda im:not top_amount_editor(im) and qty_value(im)[0] == desired and
                        (q:=native_quote(im,plan,recipe,require_start=False,
                                         expected_material=scaled_materials(quote_now,desired))) and q.batches==desired,
                       timeout=25,description="recipe displayed exact batch quantity")


def stock_one(client,frame,plan,quote_now):
    return native_quantity(client,frame,plan,quote_now.recipe,1)


def free_slots(frame):
    return sum(text=="空闲中" for text,_ in rows(frame,QUEUE))


def queue_counts(frame):
    found={}
    for text,point in rows(frame,QUEUE):
        match=re.fullmatch(r"(\d{1,3})/(\d{1,3})",text)
        if match and 0<=int(match[1])<=int(match[2])<=MAX_NATIVE_BATCH:
            index=round((point[1]-595)/99)
            if 0<=index<4:
                found[index]=tuple(map(int,match.groups()))
    return found


def queue_layout(frame):
    slots = {}
    for text, (_, y) in rows(frame, QUEUE):
        index = round((y-595)/99)
        if index not in range(4) or abs(y-(595+99*index)) > 35:
            continue
        count = re.fullmatch(r"(\d{1,3})/(\d{1,3})", text)
        if text == "空闲中":
            state = None
        elif count:
            # Existing goods can exceed the batch limit for a new order.
            done, total = map(int, count.groups())
            if not 0 <= done <= total or total == 0:
                return None
            state = (done, total)
        else:
            continue
        if index in slots and slots[index] != state:
            return None
        slots[index] = state
    return slots if len(slots)==4 else None


def observed_busy_slots(frame):
    """Only count recognizable slot positions; missing OCR is not occupancy."""
    slots=queue_layout(frame)
    if slots is None:
        return None
    occupied={i:count for i,count in slots.items() if count is not None}
    if occupied and not any(done<total for done,total in occupied.values()):
        return None  # Finished-but-uncollected output is not active production.
    return {slot:count[1] for slot,count in occupied.items()}


def stable_busy_slots(client,plan,frame):
    first=observed_busy_slots(frame)
    if not first:
        return None
    time.sleep(.35)
    second=client.frame()
    if confirmed_building(second,plan) and observed_busy_slots(second)==first:
        return second,first
    return None


def verified_debit(before,after,per_unit,quantity,display_batches=None):
    if not (before and after and len(before.material)==len(after.material)==len(per_unit)):
        return False
    display_batches=quantity if display_batches is None else display_batches
    return all(old-used==new and needed in (rate,rate*display_batches)
               for (old,_),(new,needed),rate in zip(before.material,after.material,per_unit)
               for used in (rate*quantity,))


def station_jobs(journal, plan):
    jobs = [value for key,value in sorted(journal.rows.items()) if key.startswith(plan.key+"/job-")]
    if any(job.get("status") not in {"queued","verified"} or job.get("recipe") not in plan.priority
           or type(job.get("quantity")) is not int or job["quantity"] <= 0 for job in jobs):
        raise RuntimeError("Earlier production job is unresolved; inspect its original receipt")
    if sum(job["quantity"] for job in jobs) > plan.quantity:
        raise RuntimeError("Recorded production exceeds the daily order")
    return jobs


def production_progress(journal, plan, recipe, jobs, reason=None, frame=None, **details):
    quantity = sum(job["quantity"] for job in jobs)
    produced = sum(job.get("produced", 0) for job in jobs)
    if quantity == plan.quantity:
        status = "verified" if produced == quantity else "queued"
    else:
        status = "partial" if quantity else "blocked" if (reason or "").endswith("_unreadable") else "limited"
    if frame is not None and reason:
        from uuid import uuid4
        evidence = journal.root/"evidence"/"azur"/f"production-review-{uuid4().hex}.png"
        frame_file(frame,evidence)
        details["evidence"] = str(evidence)
    if plan.rotate_recipes:
        details["by_recipe"] = {name: sum(j["quantity"] for j in jobs if j["recipe"] == name)
                                for name in plan.priority if any(j["recipe"] == name for j in jobs)}
        recipe = None
    return journal.save(plan.key, status=status, recipe=recipe, building=plan.building,
                        quantity=quantity, produced=produced, requested=plan.quantity,
                        remaining=plan.quantity-quantity, reason=reason, **details,
                        jobs=[{k:v for k,v in job.items() if k in ("recipe","quantity","slot","evidence")} for job in jobs])


def after_materials(before, rates, batch):
    remaining = [(n - rate * batch, rate) for (n, _), rate in zip(before.material, rates)]
    # On a nearly exhausted stack the editor clamps the next quantity.
    displayed = max(1, min(batch, *(n // rate for n, rate in remaining)))
    return tuple((n, shown) for n, rate in remaining for shown in {rate, rate * displayed})


def validate_station(plan):
    stations = {COOK_KEY: ("烹饪锅", (SMALL_COOKIE,)), MILL: ("磨坊", MILL_RECIPES), WORKSHOP: ("工作室", (PRODUCT,))}
    if plan.rotate_recipes and (plan.key != MILL or set(plan.priority) != set(MILL_RECIPES)
                                or len(plan.priority) != len(MILL_RECIPES)):
        raise ValueError("Unsupported mill rotation")
    if (plan.key not in stations or plan.building != stations[plan.key][0]
            or not plan.priority or not set(plan.priority).issubset(stations[plan.key][1])):
        raise ValueError("Unapproved production station or recipe. Cooking is limited to Bobo cookies")


def mill_order(priority, day, jobs):
    """Prefer unrepresented recipes, rotating the first slot at each CN reset."""
    from datetime import date
    offset = date.fromisoformat(day).toordinal() % len(priority)
    ordered = priority[offset:] + priority[:offset]
    return sorted(ordered, key=lambda name: sum(job["recipe"] == name for job in jobs))


def next_mill_recipe(client, frame, plan, day, jobs, skipped):
    for recipe in mill_order(plan.priority, day, jobs):
        if recipe in skipped:
            continue
        try:
            frame, selected = pick_recipe(client,frame,plan,previous=recipe,still_needed=1)
        except RecipeUnreadable:
            frame = client.frame()
            if not confirmed_building(frame,plan) or not safe(rows(frame,EDITOR)):
                raise
            skipped[recipe] = "recipe_unreadable"
            continue
        if selected and selected.native and selected.recipe == recipe and selected.batches == 1:
            return frame, selected
        skipped[recipe] = "material_limit" if selected is None else "recipe_unreadable"
    return frame, None


def native_jobs(client,journal,key,plan,frame,initial):
    validate_station(plan)
    if key != plan.key or (not plan.rotate_recipes and initial.recipe not in plan.priority):
        raise ValueError("Selected recipe does not belong to this station")
    prefix=key+"/job-"
    records=station_jobs(journal,plan)
    if not plan.rotate_recipes and any(job["recipe"] != initial.recipe for job in records):
        raise RuntimeError("Recorded queue uses a different recipe")
    total=sum(r["quantity"] for r in records)
    recipe=None if plan.rotate_recipes else initial.recipe
    skipped={}
    if plan.rotate_recipes:
        from runner import game_day
        day = journal.path.stem.removeprefix("daily-")
        if day != game_day():
            raise RuntimeError("Mill review belongs to another game day")
    reason=None
    details={}
    def read_slots(im):
        if key in (WORKSHOP, COOK_KEY) or plan.rotate_recipes:
            layout = queue_layout(im)
            if layout is None:
                return None, None
            occupied = {i:c for i,c in layout.items() if c is not None}
            return occupied, 4-len(occupied)
        return queue_counts(im),free_slots(im)

    while total<plan.quantity:
        visible,idle=read_slots(frame)
        if visible is None:
            reason="queue_unreadable"
            break
        if idle+len(visible)!=4:
            raise RuntimeError("Could not identify all four production slots")
        if key!=WORKSHOP and not plan.rotate_recipes:
            matched={rec["slot"]:rec["quantity"] for rec in records}
            if any(matched.get(slot)!=amount for slot,(_,amount) in visible.items()):
                raise RuntimeError("Station contains production without a matching same-day receipt")
        if not idle:
            reason="awaiting_collection" if all(done==size for done,size in visible.values()) else "queue_full"
            details={"occupied_slots":len(visible),"free_slots":0}
            break
        if plan.rotate_recipes:
            if game_day() != day:
                raise RuntimeError("Game day changed while checking mill recipes")
            frame,current=next_mill_recipe(client,frame,plan,day,records,skipped)
            if not current:
                reason="recipe_unreadable" if "recipe_unreadable" in skipped.values() else "material_limit"
                break
            recipe=current.recipe
        else:
            current=native_quote(frame,plan,recipe,require_start=False)
        if current is None:
            reason="recipe_unreadable"
            break
        unit=stock_one(client,frame,plan,current)
        unit_quote=native_quote(unit,plan,recipe,require_start=False)
        if not unit_quote or unit_quote.batches!=1:
            reason="recipe_unreadable"
            break
        left=plan.quantity-total
        if key!=WORKSHOP and not plan.rotate_recipes and unit_quote.limit<left:
            raise RuntimeError("Remaining raw material no longer covers the requested order")
        batch=min(left, MAX_NATIVE_BATCH, unit_quote.limit)
        if batch == 0:
            reason="material_limit"
            details={"materials":list(unit_quote.material),"available_units":0,"free_slots":idle}
            break
        try:
            frame=native_quantity(client,unit,plan,recipe,batch)
        except ScreenTimeout as exc:
            production_progress(journal,plan,recipe,records,"quantity_unreadable",
                                frame=client.frame(),detail=str(exc))
            raise
        before=client.frame()
        q=native_quote(before,plan,recipe,expected_material=scaled_materials(unit_quote,batch))
        rates=tuple(required for _,required in unit_quote.material)
        original,slots=read_slots(before)
        if plan.rotate_recipes and (original is None or
                {i:q[1] for i,q in original.items()} != {i:q[1] for i,q in visible.items()}):
            raise RuntimeError("Mill slots changed while selecting a recipe")
        if key==WORKSHOP and (q is None or original is None):
            def readable(im):
                nonlocal before,q,original,slots
                before=im
                q=native_quote(im,plan,recipe,expected_material=scaled_materials(unit_quote,batch))
                original,slots=read_slots(im)
                return q is not None and original is not None
            try:
                client.wait(readable,timeout=25,description="workshop material and four slots")
            except ScreenTimeout as exc:
                production_progress(journal,plan,recipe,records,"recipe_unreadable" if not q else "queue_unreadable",
                                    frame=before,detail=str(exc))
                raise
        if (not q or q.batches!=batch or q.start is None or not slots or slots+len(original)!=4
                or tuple(n for n,_ in q.material) != tuple(n for n,_ in unit_quote.material)
                or len(q.material)!=len(rates)
                or any(required not in (rate,rate*batch) or supply<rate*batch
                       for (supply,required),rate in zip(q.material,rates))):
            production_progress(journal,plan,recipe,records,"recipe_unreadable",frame=before,
                                detail="Changed batch, queue or ingredient quote before submission")
            raise RuntimeError("Quantity or material cost changed before native production")
        serial=len(records)
        while f"{prefix}{serial}" in journal.rows:
            serial+=1
        job=f"{prefix}{serial}"
        journal.require_resolved(job)
        def submit_job():
            from pathlib import Path
            folder=Path(journal.rows[job]["evidence"])
            if plan.rotate_recipes and game_day()!=day:
                raise RuntimeError("Game day changed before mill submission")
            client.click(q.start)
            def observed(im):
                expected=after_materials(q,rates,batch)
                after=native_quote(im,plan,recipe,require_start=False,expected_material=expected)
                new,idle_after=read_slots(im)
                if new is None:
                    return None
                introduced=[idx for idx,c in new.items() if idx not in original and c[1]==batch]
                if (idle_after==slots-1 and len(introduced)==1 and len(new)==len(original)+1
                        and all(slot in new and new[slot][1]==count[1] for slot,count in original.items())
                        and after and 1 <= after.batches <= batch
                        and verified_debit(q,after,rates,batch,after.batches)):
                    return introduced[0]
                return None
            post=client.wait(lambda im:observed(im) is not None,timeout=35,
                             description="new native queue slot, batch count and raw material debit")
            slot=observed(post)
            frame_file(post,folder/"queue.png")
            return {"status":"queued","recipe":recipe,"quantity":batch,"slot":slot,"building":plan.building},post
        records.append(journal.submit(job,before,submit_job,
                       intent={"recipe":recipe, "quantity":batch, "rates":list(rates),
                               "materials":list(q.material)}))
        total+=batch
        frame=client.frame()
        if key == WORKSHOP and batch == unit_quote.limit and total < plan.quantity:
            reason = "material_limit"
            details = {"available_units": 0, "materials": [
                (n-rate*batch, rate) for n,rate in unit_quote.material]}
            break
    if plan.rotate_recipes:
        details["skipped_recipes"]=skipped
    result=production_progress(journal,plan,recipe,records,reason,frame=frame,**details)
    close_producer(client,plan)
    return result

def same_stock(old,new):
    return (old.recipe,old.limit,old.yield_each)==(new.recipe,new.limit,new.yield_each)


def prepare_exact(client, frame, plan, initial):
    batches=plan.quantity//initial.yield_each
    def selected(im):
        q=quote(im,plan,initial.recipe)
        return q and same_stock(initial,q) and q.batches==batches and q.start
    if selected(frame):
        return frame
    if initial.maximum and initial.limit==batches:
        client.click(initial.maximum)
    elif initial.amount_control:
        client.click(initial.amount_control)
        def dialog(im):
            data=rows(im,CONFIRM)
            return safe(data) and target(data,"输入数量","设置数量","制作数量","生产数量")
        client.wait(dialog,timeout=5,description="explicit batch quantity editor")
        client.check()
        if not client.backend.hold_keys(["ctrl","a"],.10,gw=client.window):
            raise RuntimeError("Selection of the quantity field failed")
        client.check()
        if not client.backend.type_text(str(batches),gw=client.window):
            raise RuntimeError("Quantity text was not delivered")
        def adjusted(im):
            data=rows(im,CONFIRM)
            return dialog(im) and (number(data,("数量","制作数量","生产数量"))==batches
                                   or target(data,str(batches))) and target(data,"确认","确定")
        done=client.wait(adjusted,timeout=6,description="exact editable batch quantity")
        client.click(adjusted(done))
    elif initial.batches is not None and abs(initial.batches-batches)<=12:
        value=initial.batches
        while value!=batches:
            direction=1 if value<batches else -1
            current=quote(client.frame(),plan,initial.recipe)
            if not current or not same_stock(initial,current) or current.batches!=value:
                raise RuntimeError("Recipe changed before quantity adjustment")
            control=current.plus if direction==1 else current.minus
            if not control:
                raise RuntimeError("A safe exact quantity control is missing")
            client.click(control)
            value+=direction
            client.wait(lambda im:(q:=quote(im,plan,initial.recipe)) and same_stock(initial,q) and q.batches==value,
                        timeout=4,description="one bounded batch adjustment")
    else:
        raise RuntimeError("No safe path to select the exact production quantity")
    return client.wait(selected,timeout=8,description="exact eligible batch quantity and start button")


def recipe_quantity(data, recipe, count):
    exact={recipe, f"{recipe}×{count}", f"{recipe}x{count}", f"{recipe}X{count}",f"{recipe}{count}"}
    names=[t for t,_ in data if t in exact]
    explicit={f"产量{count}",f"产量:{count}",f"产出{count}",f"产出:{count}",f"总产量{count}",f"总产量:{count}",
              f"制作{count}个",f"生产{count}个",f"数量{count}",f"数量:{count}"}
    return bool(len(names)==1 and (names[0]!=recipe or any(t in explicit for t,_ in data)))


def post_state(frame, recipe, quantity):
    data=rows(frame,CONFIRM)
    if not safe(data) or not recipe_quantity(data,recipe,quantity):
        return None
    labels={t for t,_ in data}
    if labels & {"制作完成","生产完成","获得物品","成功制作","已获得"}:
        return "produced",None
    if labels & {"制作中","生产中","加入生产队列","已加入生产队列","开始生产成功"}:
        return "queued",None
    if target(data,"取消","返回") and target(data,"确认制作","确认生产","开始制作","开始生产"):
        return "confirm",target(data,"确认制作","确认生产","开始制作","开始生产")
    return None


def close_producer(client, plan):
    frame=client.frame()
    if confirmed_building(frame,plan):
        client.key("esc")
        frame=client.wait(lambda im:building_management(im) or home_hub_ready(im) or daily_field(im),
                          timeout=22,description="safe home production return")
    if building_management(frame):
        client.key("esc")
        frame=client.wait(lambda im:home_hub_ready(im) or daily_field(im),timeout=20,description="home hub return")
    if home_hub_ready(frame):
        exit_to_field(client)
    elif not daily_field(frame):
        raise RuntimeError("Production return page is not recognized")


def cook_small_cookie(client, journal):
    # Both cooking layouts draw on the same daily allowance.
    journal.require_resolved(COOK_KEY)
    prior = journal.rows.get(COOK_KEY, {})
    if prior.get("status") in ("queued","verified"):
        return {**prior, "already_recorded": True}
    if prior and prior.get("recipe") != SMALL_COOKIE:
        raise RuntimeError("Review the earlier cooking receipt before using the pot")
    plan = Production(COOK_KEY, "烹饪锅", (SMALL_COOKIE,), COOK_LIMIT)
    jobs = station_jobs(journal,plan)
    left = COOK_LIMIT - sum(job["quantity"] for job in jobs)
    if not left:
        return production_progress(journal,plan,SMALL_COOKIE,jobs)
    frame = open_producer(client,plan)
    if not jobs and queue_layout(frame) != dict.fromkeys(range(4)):
        raise RuntimeError("Cooking requires a confirmed empty pot or previously verified jobs")
    frame, selected = pick_recipe(client,frame,plan,still_needed=left)
    if not selected or not selected.native or selected.batches != 1 or selected.material[0][1] != 4:
        raise RuntimeError("Need a reviewed small-cookie unit quote and enough existing wheat")
    return native_jobs(client,journal,COOK_KEY,plan,frame,selected)


def produce(client, journal, key):
    return produce_order(client, journal, policies()[key])


def finished_mill_slots(frame,plan):
    if plan.key!=MILL or not plan.rotate_recipes or not confirmed_building(frame,plan):
        return None
    slots=queue_layout(frame)
    if (not slots or len(slots)!=4 or any(not s or s[0]!=s[1] for s in slots.values())):
        return None
    complete=[y for t,(_,y) in rows(frame,QUEUE) if t in ("制作完成!","制作完成！","制作完成")]
    if len(complete)!=4 or any(abs(y-(615+i*99))>16 for i,y in enumerate(sorted(complete))):
        return None
    return [slots[i][1] for i in range(4)]


def collect_finished_mill(client,journal,plan,frame):
    name="mill-output-before-new-jobs"
    counts=finished_mill_slots(frame,plan)
    if not counts or name in journal.rows:
        return frame
    before=client.frame()
    if finished_mill_slots(before,plan)!=counts:
        raise RuntimeError("Mill output changed before collection")
    def collect():
        client.click((436,565))
        empty=client.wait(lambda im:confirmed_building(im,plan) and queue_layout(im)==dict.fromkeys(range(4)),
                          timeout=15,description="four cleared mill slots after collecting finished output")
        return {"status":"verified","cleared_slots":4,"inventory_delta_verified":False},empty
    journal.submit(name,before,collect,intent={"slots":counts})
    return client.frame()


def produce_order(client, journal, plan):
    validate_station(plan)
    if plan.key == COOK_KEY:
        raise ValueError("Use the dedicated cookie stage with its shared daily limit")
    key=plan.key
    journal.require_resolved(key)
    previous=journal.rows.get(key,{})
    if previous.get("status") in {"verified","queued"}:
        return {**previous,"already_recorded":True}
    jobs=station_jobs(journal,plan)
    recorded=sum(job["quantity"] for job in jobs)
    if previous.get("quantity",0) > recorded:
        raise RuntimeError("Incomplete production summary has no matching job receipts")
    if recorded==plan.quantity:
        return production_progress(journal,plan,jobs[0]["recipe"],jobs)
    try:
        frame=open_producer(client,plan)
        if key==WORKSHOP:
            frame=open_workshop_goods(client,frame,plan)
    except ScreenTimeout as exc:
        production_progress(journal,plan,jobs[0]["recipe"] if jobs else None,jobs,
                            "station_unreadable",frame=client.frame(),detail=str(exc))
        raise
    if not jobs:
        if plan.rotate_recipes:
            frame=collect_finished_mill(client,journal,plan,frame)
        busy=stable_busy_slots(client,plan,frame)
        required=1 if key==WORKSHOP or plan.rotate_recipes else (plan.quantity+MAX_NATIVE_BATCH-1)//MAX_NATIVE_BATCH
        if busy and 4-len(busy[1])<required:
            from project_paths import runtime_root
            from uuid import uuid4
            evidence=runtime_root()/"evidence"/"azur"/f"busy-{uuid4().hex}.png"
            evidence.parent.mkdir(parents=True,exist_ok=True)
            frame_file(busy[0],evidence)
            result=journal.save(key,status="skipped_busy",reason="existing_production_slots",
                                occupied_slots=len(busy[1]),required_slots=required,
                                building=plan.building,requested=plan.quantity,quantity=0,
                                evidence=str(evidence))
            close_producer(client,plan)
            return result
    if plan.rotate_recipes:
        return native_jobs(client,journal,key,plan,frame,None)
    recipes={job["recipe"] for job in jobs}
    if len(recipes)>1:
        raise RuntimeError("Existing jobs do not match one configured recipe")
    try:
        if jobs:
            frame,initial=pick_recipe(client,frame,plan,previous=next(iter(recipes)),still_needed=plan.quantity-recorded)
        else:
            frame,initial=pick_recipe(client,frame,plan)
    except RecipeUnreadable as exc:
        result=production_progress(journal,plan,next(iter(recipes), PRODUCT if key==WORKSHOP else None),jobs,"recipe_unreadable",frame=client.frame(),detail=str(exc))
        close_producer(client,plan)
        return result
    if initial is None:
        result=journal.save(key,status="limited",quantity=recorded,requested=plan.quantity,
                            reason="No configured recipe can safely produce the whole requested order")
        close_producer(client,plan)
        return result
    remaining=plan.quantity-recorded
    amount=min(remaining//initial.yield_each,initial.limit)*initial.yield_each
    if key==WORKSHOP and amount<=0:
        result=production_progress(journal,plan,initial.recipe,jobs,"material_limit",
                                   available_units=initial.limit*initial.yield_each,materials=list(initial.material),frame=frame)
        close_producer(client,plan)
        return result
    if initial.native:
        return native_jobs(client,journal,key,plan,frame,initial)
    frame=prepare_exact(client,frame,replace(plan, quantity=amount),initial)
    before=client.frame()
    ready=quote(before,plan,initial.recipe)
    if (not ready or not same_stock(initial,ready) or not ready.start or ready.batches is None
            or ready.batches*ready.yield_each!=amount):
        raise RuntimeError("Recipe, available stock or requested output changed")

    def submit():
        from pathlib import Path
        folder=Path(journal.rows[job_key]["evidence"])
        client.click(ready.start)
        verified=client.wait(lambda im:post_state(im,ready.recipe,amount),
                             timeout=20,description="exact production or quantity confirmation")
        state,confirm=post_state(verified,ready.recipe,amount)
        if state=="confirm":
            frame_file(verified,folder/"confirmation.png")
            if post_state(client.frame(),ready.recipe,amount)!=(state,confirm):
                raise RuntimeError("Production confirmation changed before agreeing")
            client.click(confirm)
            verified=client.wait(lambda im:(s:=post_state(im,ready.recipe,amount)) and s[0]!="confirm",
                                 timeout=22,description="observed production or queue identity and amount")
            state,_=post_state(verified,ready.recipe,amount)
        return {"status":"verified" if state=="produced" else "queued","recipe":ready.recipe,
                "quantity":amount,"produced":amount if state=="produced" else 0,
                "building":plan.building},verified

    job_key=key
    if amount!=plan.quantity or jobs:
        serial=len(jobs)
        while f"{key}/job-{serial}" in journal.rows:
            serial+=1
        job_key=f"{key}/job-{serial}"
    result=journal.submit(job_key,before,submit)
    if job_key!=key:
        result=production_progress(journal,plan,initial.recipe,[*jobs,result],
                                   "material_limit" if amount<remaining else None)
    # A dedicated success popup may be the last receipt: only dismiss via its
    # positively recognized close instruction and never guess a button.
    seen=client.frame()
    if post_state(seen,initial.recipe,amount) and not confirmed_building(seen,plan):
        overlay=label(seen,(430,730,1530,1030),"点击下方空白处关闭","点击空白处关闭","关闭")
        if overlay:
            client.click(overlay)
    close_producer(client,plan)
    return result


def checklist(row, name):
    status=row.get("status")
    if row.get("by_recipe"):
        items="、".join(f"{k} × {v}" for k,v in row["by_recipe"].items())
        return f"{name}：已排产 {row['quantity']} 份（{items}），入库另核"
    if status=="skipped_busy":
        return f"{name}：已有 {row['occupied_slots']}/4 槽生产或排队，正常跳过，本轮未新增"
    reasons={"material_limit":"材料不足", "queue_full":"队列已满", "awaiting_collection":"槽位已完成，等待收取",
             "queue_unreadable":"未读全队列",
             "quantity_unreadable":"数量未核清，本单未提交",
             "station_unreadable":"未核清生产建筑或商品页",
             "recipe_unreadable":"未核清配方或单件用量"}
    if row.get("reason") in reasons:
        why=reasons[row["reason"]]
        return f"{name}：已核实排产 {row.get('quantity',0)}/{row['requested']}，{why}"
    if status=="partial" and row.get("quantity") and row.get("requested"):
        return f"{name}：已核实排产 {row['quantity']}/{row['requested']}，未补齐"
    if status not in {"verified","queued"}:
        return f"{name}：未确认完成" + ("（整单受限，原因未细分）" if status=="limited" else "")
    suffix="已产出" if status=="verified" else "已排产，尚未产出"
    return f"{name}：{row['recipe']} × {row['quantity']}，{suffix}"

def home_checklist(rows):
    aggregate=rows.get("harvest",{}).get("scopes",{})
    crop=rows.get("home-crop-harvest",{}).get("status")
    result={}
    for kind,zh in (("building","生产建筑"),("ranch","奇波牧场"),("crop","耕作小屋")):
        status=aggregate.get(kind,{}).get("status") if kind!="crop" else crop
        result[kind]=zh+"："+{"collected":"已收取","verified":"已收取","nothing_available":"确认无可收取产出"}.get(
            status,"可收部分已领取，元素微粒满库" if status=="capacity_limited" else "未确认收齐")
    result["mill"]=checklist(rows.get(MILL,{}),"磨坊")
    result["workshop"]=checklist(rows.get(WORKSHOP,{}),"作坊商品")
    return result


def home_verified(rows):
    scopes = rows.get("harvest", {}).get("scopes", {})
    return {
        **{k: scopes.get(k, {}).get("status") in {"collected", "nothing_available"} for k in ("building", "ranch")},
        "crop": rows.get("home-crop-harvest", {}).get("status") in {"verified", "nothing_available"},
        "mill": rows.get(MILL, {}).get("status") in {"verified", "skipped_busy"},
        "workshop": rows.get(WORKSHOP, {}).get("status") == "verified",
    }


def home_complete(rows):
    return all(home_verified(rows).values())


def reconcile_queue_images(plan, before_frame, after_frame):
    """Prove an operator's one reviewed 400-order from the two raw images."""
    if plan.quantity != 400 or free_slots(before_frame)!=4 or queue_counts(before_frame):
        raise ValueError("Need a 400-unit policy and the four idle slots before submission")
    if free_slots(after_frame)!=0 or {i:n for i,(_,n) in queue_counts(after_frame).items()}!={i:100 for i in range(4)}:
        raise ValueError("After evidence must identify four active 100-unit slots")
    choices=[]
    for recipe in plan.priority:
        before=native_quote(before_frame,plan,recipe)
        if not before or before.batches!=1:
            continue
        rates=tuple(cost for _,cost in before.material)
        expected=tuple((old-rate*400,shown) for (old,_),rate in zip(before.material,rates)
                       for shown in {rate,rate*100})
        after=native_quote(after_frame,plan,recipe,require_start=False,expected_material=expected)
        if not after or after.batches!=100:
            continue
        if verified_debit(before,after,rates,400,display_batches=100):
            choices.append((recipe,rates,tuple(n for n,_ in before.material),tuple(n for n,_ in after.material)))
    if len(choices)!=1:
        raise ValueError("The same permitted recipe, one-unit quote and exact materials debit did not match")
    recipe,rates,before,after=choices[0]
    return {"status":"queued","recipe":recipe,"quantity":400,"produced":0,"requested":400,
            "building":plan.building,"job_quantities":[100]*4,"material_per_unit":rates,
            "material_before":before,"material_after":after}


def record_home_queue(root,key,before,after,execute=False):
    from contextlib import nullcontext
    from datetime import datetime,timezone
    from hashlib import sha256
    from io import BytesIO
    from pathlib import Path
    from PIL import Image
    from runner import exclusive_lock,game_day
    from .state import Journal

    root=Path(root).resolve()
    if execute and (root/"STOP").exists():
        raise ValueError("STOP prevents writing a new queue record")
    day=game_day()
    journal_name="daily-"+day
    imgs=[]
    for candidate in (before,after):
        path=Path(candidate).resolve(strict=True)
        if not path.is_relative_to(root/"evidence") or path.suffix.lower()!=".png" or not path.is_file():
            raise ValueError("Use original CloudShell PNGs inside this runtime's evidence directory")
        stamp=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc)
        if game_day(stamp)!=day or stamp>datetime.now(timezone.utc):
            raise ValueError("Queue evidence must belong to the current game day")
        raw=path.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw)>20*1024*1024:
            raise ValueError("Queue evidence must be a real supported PNG")
        with Image.open(BytesIO(raw)) as im:
            if im.size not in ((1280,720),(1920,1080)):
                raise ValueError("Queue evidence must use the known CloudShell resolution")
            frame=im.convert("RGB")
        imgs.append((stamp,sha256(raw).hexdigest(),frame,path))
    if imgs[0][0]>=imgs[1][0] or imgs[0][1]==imgs[1][1]:
        raise ValueError("Before and after queue evidence must be separate chronological frames")
    output=reconcile_queue_images(policies()[key],imgs[0][2],imgs[1][2])
    evidence={name:{"path":str(im[3].relative_to(root)), "sha256":im[1],"captured":im[0].isoformat()}
              for name,im in zip(("before","after"),imgs)}
    with (exclusive_lock(root/"state/azur-kibo.lock") if execute else nullcontext()):
        journal=Journal(journal_name,root)
        if game_day()!=day or (execute and (root/"STOP").exists()):
            raise ValueError("Current game day changed or STOP is present")
        if any(r.get("status") in {"unknown","pending"} for r in journal.rows.values()):
            raise ValueError("Unresolved submission exists; cannot import a manual queue")
        existing=journal.rows.get(key,{})
        if existing.get("status") not in {None,"limited","blocked"} or any(
            name.startswith(key+"/job-") for name in journal.rows
        ):
            raise ValueError("This station already has a production record; do not replay or overwrite")
        fields={**output,"source":"visual_operator_queue","original_frames":evidence,"input_sent":False}
        if not execute:
            return {"status":"preview","eligible_queue":fields}
        return journal.submit(key,imgs[0][2],lambda:(fields,imgs[1][2]))




def reconcile_building_harvest(root, after, execute=False):
    """Reopen a single pending building receipt only when its original reward is preserved."""
    from contextlib import nullcontext
    from datetime import datetime,timezone
    from hashlib import sha256
    from io import BytesIO
    from pathlib import Path
    from PIL import Image
    from runner import atomic_json,exclusive_lock,game_day
    from .daily_tasks import harvest_receipt
    from .state import Journal,timestamp

    root=Path(root).resolve()
    day=game_day()
    def artifact(path):
        p=Path(path).resolve(strict=True)
        stamp=datetime.fromtimestamp(p.stat().st_mtime,timezone.utc)
        if (not p.is_relative_to(root/"evidence") or p.suffix.lower()!=".png"
                or game_day(stamp)!=day or stamp>datetime.now(timezone.utc)):
            raise ValueError("Harvest evidence must be a current-day PNG within the runtime")
        raw=p.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw)>20*1024*1024:
            raise ValueError("Invalid harvest evidence PNG")
        with Image.open(BytesIO(raw)) as image:
            if image.size not in ((1280,720),(1920,1080)):
                raise ValueError("Unknown harvest evidence resolution")
            frame=image.convert("RGB")
        return frame,stamp,{"path":str(p.relative_to(root)),"sha256":sha256(raw).hexdigest()}
    with (exclusive_lock(root/"state/azur-kibo.lock") if execute else nullcontext()):
        if game_day()!=day or (execute and (root/"STOP").exists()):
            raise ValueError("Game day changed or STOP prevents writing a harvest recovery")
        journal=Journal("daily-"+day,root)
        matched=[(k,row) for k,row in journal.rows.items() if k.startswith("home-output/building/sweep-")
                 and row.get("status")=="pending"]
        if len(matched)!=1:
            raise ValueError("Need exactly one pending native building harvest")
        key,row=matched[0]
        folder=Path(row["evidence"]).resolve(strict=True)
        if not folder.is_relative_to(root/"evidence"/"azur"):
            raise ValueError("Original building harvest evidence folder is not owned by this runtime")
        original=json.loads((folder/"receipt.json").read_text("utf-8-sig"))
        if original!={"task":key,**row}:
            raise ValueError("Original building harvest pending record does not match")
        raw,when,proof=artifact(folder/"harvest.png")
        current,fresh,after_proof=artifact(after)
        if (not harvest_receipt(raw,"building") or not building_management(current)
                or fresh<=when or proof["sha256"]==after_proof["sha256"]):
            raise ValueError("The original building loot and later building management view are not both established")
        crop=harvest_receipt(raw,"crop")
        result={**row,"status":"verified","kind":"building","cycle":int(key.rsplit("-",1)[1]),
                "crop_included":crop,"reconciled_at":timestamp(),"original_harvest":proof,
                "return_frame":after_proof,"input_sent":False}
        if not execute:
            return {"status":"preview","eligible_recovery":result}
        atomic_json(folder/"harvest-reconciliation.json",{"task":key,**result})
        if crop and journal.rows.get("home-crop-harvest",{}).get("status") not in {"verified","unknown","pending"}:
            journal.save("home-crop-harvest",status="verified",source="combined_building_crop_receipt",
                         evidence=row["evidence"],source_key=key)
        return journal.save(key,**result)
