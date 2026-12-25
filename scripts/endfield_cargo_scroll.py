"""Fully visible, scroll-shifted Valley material grid. Recognition only.

Find card geometry in each current screenshot, not a preselected screen row.
Only volume-20 candidates can enter the blue-iron tooltip recognition path.
No material is selected and no box or order is submitted by this module.
"""
import numpy as np
from PIL import Image


def card_grid(frame):
    if frame.size != (1280,720):
        raise ValueError("Unexpected CloudWeb frame size")
    a = np.asarray(frame.convert("RGB"))
    white = np.min(a,axis=2) > 225
    candidates = {}
    for col in range(1,6):
        x = 47 + 74*(col-1)
        for y in range(142,501):
            # A complete card starts with a sharp full-width white horizontal
            # border; ignore clipped cards at the panel limits.
            if (white[y,x+2:x+62].mean() >= .90
                    and white[y-1,x+2:x+62].mean() <= .25
                    and white[y:y+3,x+2:x+62].mean() >= .85):
                candidates.setdefault(y,[]).append(col)
    rows = [y for y,cols in candidates.items() if len(cols)>=2]
    # At least two independently aligned columns, and every detected row
    # must share the known game card pitch. A partial bottom/upper row is not a card.
    if not rows or any((y-rows[0]) % 112 for y in rows):
        raise ValueError("Cargo grid rows not reliably aligned")
    # A final sparse row is usable only if its card edge aligns with a
    # consensus row exactly one grid pitch apart.
    aligned=sorted(y for y in candidates if any(abs(y-r)==112 for r in rows) or y in rows)
    return [(col,y) for y in aligned for col in candidates[y]]


def same_card(a,b,col,y):
    """Strict current card binding before a tooltip gesture; ignore no pixels."""
    if (col,y) not in card_grid(a) or (col,y) not in card_grid(b):
        return False
    x=47+74*(col-1)
    area=(x,y,x+64,y+96)
    aa=np.asarray(a.crop(area).convert("RGB")).astype(int)
    bb=np.asarray(b.crop(area).convert("RGB")).astype(int)
    return float(np.mean(np.abs(aa-bb)))<=1.0


def card_boxes(col,y):
    if type(col) is not int or not 1<=col<=5 or type(y) is not int or not 142<=y<=500:
        raise ValueError("Not a fully visible cargo card")
    x=47+74*(col-1)
    return [(x+9,y+76,x+55,y+95), (x+10,y+43,x+38,y+64)]


def candidate_geometry(frame, recognize):
    """Recognize the volume label of every geometry-verified complete card."""
    from endfield_cargo_review import read_regions
    matches=[]
    for col,y in card_grid(frame):
        try:
            stock,volume=read_regions(frame,card_boxes(col,y),recognize)
        except ValueError:
            continue
        if volume=="20" and stock.isdecimal():
            matches.append((col,y,int(stock)))
    return matches


def blue_title_top(frame,col):
    """Detect the exact tooltip green title bar by its image geometry."""
    a=np.asarray(frame.convert("RGB")).astype(int)
    x=47+74*(col-1)+68
    green=(a[:,:,1]>a[:,:,0]+5)&(a[:,:,1]>a[:,:,2]+30)&(a[:,:,1]>100)
    rows=np.flatnonzero(green[:,x+15:x+281].mean(axis=1)>.72)
    runs=[]
    for r in rows:
        if not runs or int(r)!=runs[-1][-1]+1:
            runs.append([])
        runs[-1].append(int(r))
    possible=[run[0] for run in runs if 36<=len(run)<=47 and run[0]<=268]
    if len(possible)!=1:
        raise ValueError("Blue-iron tooltip title bar not uniquely identified")
    return x,possible[0]


def read_scrolled_blue(before,detail,cell,recognize):
    """Independent card and tooltip OCR; no accepted mismatch."""
    from endfield_cargo_review import read_regions
    if not isinstance(cell,(list,tuple)) or len(cell)!=2:
        raise ValueError("Missing actual card geometry")
    col,y=cell
    if (col,y) not in card_grid(before):
        raise ValueError("Card no longer geometry-verified")
    card,volume=read_regions(before,card_boxes(col,y),recognize)
    if volume!="20" or not card.isdecimal():
        raise ValueError("Candidate is not a volume-20 card")
    x,t=blue_title_top(detail,col)
    labels=read_regions(detail,[(x+7,t+6,x+145,t+34),(x+47,t+410,x+160,t+438)],recognize)
    name,stock=labels
    if name!="蓝铁装备原件":
        raise ValueError("Material tooltip is not the exact blue-iron name")
    # Existing OCR reports the same explicit warehouse label (sometimes
    # with the prefix 本地). No other numeric extraction or label omission.
    if stock.startswith("本地仓储"):
        stock=stock.removeprefix("本地仓储")
    elif stock.startswith("仓储"):
        stock=stock.removeprefix("仓储")
    else:
        raise ValueError("Missing explicit warehouse label")
    if not stock.isdecimal():
        raise ValueError("Missing exact tooltip stock")
    return [name,card,stock,volume]


def find_blue_card(ctl,initial,folder,check,capture,*,recognize=None,sleep=None):
    """At most three gutter swipes, and only with verified unchanged empty box.

    Input is non-submitting native scrolling in the card-list gutter.
    If the scroll cannot be recognized, stop instead of guessing coordinates.
    """
    import time
    from endfield_cloud_regions import cargo_unchanged
    from endfield_mxu_basic import match_review
    if recognize is None:
        from rapidocr_onnxruntime import RapidOCR
        recognize = RapidOCR(use_cls=False,intra_op_num_threads=2,inter_op_num_threads=1).text_rec
    sleep=sleep or time.sleep
    current=initial
    for i in range(4):
        check()
        with Image.open(current) as frame:
            matches=candidate_geometry(frame,recognize)
        if len(matches)>1:
            raise ValueError("Ambiguous multiple volume-20 material cards")
        if matches:
            col,y,_=matches[0]
            check()
            latest=capture("before")
            match_review(latest,current)
            if not cargo_unchanged(initial,latest):
                raise ValueError("Empty box changed during material search")
            # Same card geometry, with no blind input after any motion.
            with Image.open(current) as previous,Image.open(latest) as frame:
                if not same_card(previous,frame,col,y):
                    raise ValueError("Material card moved or changed after search")
            return (col,y),latest
        if i==3:
            break
        # The reviewed empty-box panel is still present, and the screenshot
        # has not changed since grid recognition. The x=115 gutter is between
        # columns 1 and 2 (first ends 111, second starts 121).
        check()
        live=capture("pre-scroll-"+str(i))
        match_review(live,current)
        if not cargo_unchanged(initial,live):
            raise ValueError("Cargo state changed before scrolling")
        if not ctl.post_swipe(115,540,115,316,600).wait().succeeded:
            raise RuntimeError("Cargo gutter scrolling uncertain")
        sleep(1.0)
        check()
        after=capture("scroll-"+str(i+1))
        if not cargo_unchanged(initial,after):
            raise ValueError("Cargo state changed while scrolling; no more input")
        with Image.open(current) as a, Image.open(after) as b:
            # Compare material icon pixels rather than the network latency counter.
            aa=np.asarray(a.crop((47,145,406,593)).convert("RGB")).astype(int)
            bb=np.asarray(b.crop((47,145,406,593)).convert("RGB")).astype(int)
            if float(np.mean(np.abs(aa-bb))) < 8:
                raise ValueError("Cargo grid did not materially scroll; stop without repeated inputs")
        current=after
    raise ValueError("No unique blue-iron candidate in bounded full-card search; not a sold-out observation")
