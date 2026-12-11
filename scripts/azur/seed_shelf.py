"""Read the four-column seed shelf and the official home-coin displays."""
from decimal import Decimal
import re


def wallet(text):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([kKmM万亿]?)", text.replace(",", ""))
    if not match:
        return None
    value, suffix = match.groups()
    scale = {"k":1000, "m":1000000, "万":10000, "亿":100000000}.get(suffix.lower(), 1)
    if not suffix and "." in value:
        return None
    amount = Decimal(value) * scale
    # Abbreviated displays are used only for affordability; a receipt and a
    # stock/quantity check verify the purchase independently of that display.
    precision = len(value.partition(".")[2])
    lower = max(0, int(amount - Decimal(scale).scaleb(-precision)/2)) if suffix else int(amount)
    return {"display":match[0], "minimum":lower, "exact":None if suffix else int(amount)}


def count(text):
    cleaned = text.replace(",", "")
    return int(cleaned) if re.fullmatch(r"\d+", cleaned) else None


def price_text(text):
    if text in {"免费", "免费获取"}:
        return 0
    # OCR sometimes joins the small gold coin with the number as a dollar sign.
    return count(text.lstrip("$＄"))


def card_slots(frame):
    """Locate complete cards from the two long edges of each dark price strip."""
    import cv2
    import numpy as np
    a = np.asarray(frame.convert("L").resize((1920, 1080)))
    edges = cv2.Canny(a, 24, 84)
    slots = []
    for x in (180, 359, 538, 717):
        edge_rows = set((np.flatnonzero((edges[242:985,x-65:x+65]>0).mean(1)>.60)+242).tolist())
        last = -100
        for y in sorted(edge_rows):
            if y - 161 < 245 or y-last < 35:
                continue
            if not any(y+h in edge_rows for h in range(31,37)):
                continue
            # Check the price strip is darker than the card face on both sides.
            if min(float(a[y-8:y-4,l:l+10].mean())-float(a[y+7:y+23,l:l+10].mean())
                   for l in (x-55,x+44)) < 20:
                continue
            slots.append((x,y+17))
            last=y
    # If an edge is obscured in one column, inspect its card at the row
    # height confirmed by its neighbors. Empty positions at the tail are blank.
    for _, y in tuple(slots):
        for x in (180,359,538,717):
            if any(cx==x and abs(cy-y)<6 for cx,cy in slots):
                continue
            bar = a[y-6:y+7,x-64:x-35].mean()
            face = a[y-148:y-140,x-64:x-35].mean()
            gap = a[y-6:y+7,x+82:x+87].mean()
            if face-bar>20 and gap-bar>14:
                slots.append((x,y))
    return sorted(slots,key=lambda pos:(round(pos[1]/8),pos[0]))


def coin(frame, box):
    import cv2
    import numpy as np
    a = np.asarray(frame.convert("RGB").resize((1920,1080)).crop(box))
    hsv=cv2.cvtColor(a,cv2.COLOR_RGB2HSV)
    gold=cv2.inRange(hsv,(6,52,95),(38,255,255))
    for x,y,w,h,area in cv2.connectedComponentsWithStats(gold)[2][1:]:
        if 9 <= w <= 36 and 9 <= h <= 36 and .7 < w/h < 1.32 and area > .52*w*h:
            return True
    return False


def shelf_cards(frame, rows, seed_name, quota):
    import numpy as np
    rgb=np.asarray(frame.convert("RGB").resize((1920,1080))).astype("int16")
    cards=[]
    slots = card_slots(frame)
    for text,(cx,cy) in rows:
        if "限购" not in text or not 245 <= cy-126 <= 960 or cy+66 > 968:
            continue
        x=min((180,359,538,717), key=lambda col:abs(col-cx))
        if abs(x-cx)<85 and not any(tx==x and abs(ty-cy-48)<12 for tx,ty in slots):
            slots.append((x,round(cy+48)))
    for x,y in sorted(slots,key=lambda pos:(round(pos[1]/8),pos[0])):
        def band(low,high):
            return [(t,p) for t,p in rows if abs(p[0]-x)<85 and low <= p[1]-y <= high]
        titles=band(-193,-159)
        label=titles[0][0] if len(titles)==1 else ""
        prices=[price_text(t) for t,_ in band(-14,14) if price_text(t) is not None]
        price=prices[0] if len(prices)==1 else None
        stock=quota(band(-68,-31))
        sold=any(re.fullmatch(r"售[罄馨磬罊]",t) for t,_ in band(-126,-80))
        locked=any("解锁" in t or t=="未开放" for t,_ in band(-142,-22))
        named=seed_name(label)
        state="sold" if sold and not stock else "locked" if locked and not stock else "unread"
        badge=rgb[y-65:y-34,x-74:x+74]
        cyan=(badge[:,:,2]>165)&(badge[:,:,1]>100)&(badge[:,:,2]-badge[:,:,0]>72)&(badge[:,:,1]-badge[:,:,0]>42)
        if not sold and not locked and (stock or cyan.sum()>300 or price==0):
            state="inspect"
        if stock and not sold and not locked and price is not None:
            if not price or coin(frame,(x-65,y-14,x+6,y+15)):
                state="available" if stock[1] else "sold"
        cards.append({"name":named,"label":label,"price":price,"limit":stock[0] if stock else None,
                      "stock":stock[1] if stock else None,"state":state,"xy":(x,y-173)})
    return cards


def merge_catalog(pages, seed_name):
    """Join overlapping four-column rows, keeping the same physical card only once."""
    catalog=[]
    for page in pages:
        rows=[]
        for card in sorted(page["cards"],key=lambda c:c["xy"][1]):
            x,y=card["xy"]
            if not rows or abs(y-rows[-1][0])>7:
                rows.append((y,{}))
            rows[-1][1][x]=card
        view=[row for _,row in rows]
        def same_row(left,right):
            hits=0
            for x in left.keys() & right.keys():
                a,b=left[x],right[x]
                if a["state"]!=b["state"] or (a["price"] is not None and b["price"] is not None and a["price"]!=b["price"]):
                    return False
                n1,n2=seed_name(a["label"]) or a["label"],seed_name(b["label"]) or b["label"]
                if n1 and n2 and n1==n2:
                    hits+=1
            return hits>0
        overlap=0
        for n in range(min(len(catalog),len(view)),0,-1):
            if all(same_row(left,right) for left,right in zip(catalog[-n:],view[:n])):
                overlap=n
                break
        if catalog and not overlap:
            return [c for row in catalog for _,c in sorted(row.items())],False
        for old,new in zip(catalog[len(catalog)-overlap:],view[:overlap]):
            for x,c in new.items():
                if x not in old or (old[x]["price"] is None and c["price"] is not None):
                    old[x]=c
        catalog.extend(view[overlap:])
    return [c for row in catalog for _,c in sorted(row.items())],bool(catalog)


def clipped_row_below(frame, cards):
    """Detect the top edge of a further card under the translucent bottom rail."""
    import cv2
    import numpy as np
    next_top = max(c["xy"][1] for c in cards) + 209
    if next_top > 979 or next_top < 746:
        return False
    a=np.asarray(frame.convert("L").resize((1920,1080)))
    edges=cv2.Canny(a,20,64)
    return any((edges[next_top-5:next_top+5,x-65:x+65]>0).mean(1).max()>.55 for x in (180,359))


def same_shelf(a,b):
    from PIL import ImageChops,ImageStat
    def grid(im):
        return im.convert("L").resize((1920,1080)).crop((101,249,791,959)).resize((172,177))
    return ImageStat.Stat(ImageChops.difference(grid(a),grid(b))).mean[0]<2


def move_shelf(client, frame, direction, shop_open):
    import time
    client.check()
    if not client.backend.scroll(direction*2,545,818,gw=client.window):
        raise RuntimeError("Seed shelf wheel was not delivered")
    time.sleep(.52)
    after=client.wait(shop_open,description="seed shelf after scroll")
    if not same_shelf(frame,after):
        return after,True
    # A wheel event may be ignored. Confirm the boundary by a short drag
    # inside the shelf, with sufficient overlap to retain a full row.
    sy,ey=(755,520) if direction<0 else (520,755)
    client.check()
    if not client.backend.drag(545,sy,545,ey,duration=.55,gw=client.window):
        raise RuntimeError("Seed shelf drag was not delivered")
    time.sleep(.52)
    after=client.wait(shop_open,description="seed shelf after boundary check")
    return after,not same_shelf(frame,after)
