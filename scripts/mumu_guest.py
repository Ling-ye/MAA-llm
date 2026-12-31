"""Allowlisted MuMu guest screen/input. Never talks to the Windows desktop."""
import argparse
import base64
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time
import uuid
import zlib

from gf2_anniversary import PROFILE as ANNIVERSARY_BACK, RECT as ANNIVERSARY_RECT, POINT as ANNIVERSARY_POINT
from gf2_home_navigation import PROFILE as HOME_SHOP, RECT as HOME_SHOP_RECT, POINT as HOME_SHOP_POINT
from project_paths import config_path, require_execution, resolve_user_path, runtime_root
from runner import game_lock
from supervised_evidence import Blocked, contained, need, seal, sha, stamp, save

ROOT = runtime_root()
PACKAGES = {"arknights": "com.hypergryph.arknights", "gf2": "com.Sunborn.SnqxExilium"}
TTL = 60
UP_TO = 24 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


DARK_GLYPH = "dark-glyph"
TITLE_TEXT = "gf2-title-text"
TITLE_RECT = (895, 887, 1025, 938)
COMMISSION_TEXT = "gf2-commission-text"
COMMISSION_RECT = (1210, 981, 1297, 1031)
# Legacy exact masks remain valid for earlier reviewed proofs.
COMMISSION_SHAPES = frozenset({
    "fa54cb080251269d18c76c9bf9e29f8355bde51c8f528d908821c5f4f7f552dd",
    "97493faa3e003650c6d524e77f761750c2b5002b77a5f84d1253c5f3825f29bb",
})
ACTIVITY_TEXT = "gf2-activity-text"
ACTIVITY_RECT = (1075, 981, 1162, 1031)
REST_BACK = "gf2-rest-back"
GARDEN_BACK = "gf2-garden-back"
FIXED_TEXT = {HOME_SHOP: (HOME_SHOP_RECT, HOME_SHOP_POINT), ANNIVERSARY_BACK: (ANNIVERSARY_RECT, ANNIVERSARY_POINT), REST_BACK: ((30, 28, 110, 102), (70, 65)), ACTIVITY_TEXT: (ACTIVITY_RECT, (1119, 1001)), TITLE_TEXT: (TITLE_RECT, (961, 913)), COMMISSION_TEXT: (COMMISSION_RECT, (1254, 1002))}


FIXED_TEXT[GARDEN_BACK] = FIXED_TEXT[REST_BACK]
SMART_CLOSE="gf2-smart-close"
FIXED_TEXT[SMART_CLOSE]=((1780,33,1860,83),(1820,58))

# The updated unobstructed home label varies by a few 195-level boundary
# pixels. Its exact neutral bright core plus occupied 3x3 tiles are unchanged
# across independent captures. Absolute luma matters: never normalize a
# dimmed overlay or accept OCR on the dimmed label.
COMMISSION_BRIGHT_CORE = "34a8e9b864579b73a2aaf89cf5f6dc6c7d8fb32f08c36d539c66453da89408fa"
COMMISSION_COARSE = "a1c9d4c350833fd4e44d0625277bc8692e0de97a57bcc785df0793f6c9593f2d"


def pixel_mask_digest(indices):
    return hashlib.sha256(b"".join(struct.pack(">I", i) for i in sorted(indices))).hexdigest()


def occupied_tiles_digest(core, width, height, step=3):
    cols = (width + step - 1) // step
    tiles = [0] * (cols * ((height + step - 1) // step))
    for i in core:
        tiles[(i // width // step) * cols + (i % width) // step] += 1
    return hashlib.sha256(bytes(n >= 2 for n in tiles)).hexdigest()


def check_settled_order(reserved, reviewed, live, xy):
    """Allow subpixel scroll settling only before two identical fresh row reads."""
    import io
    from PIL import Image, ImageChops, ImageStat
    check_rest_order(reserved, reserved, xy)
    check_rest_order(reviewed, live, xy)
    with Image.open(io.BytesIO(reserved)) as a, Image.open(io.BytesIO(reviewed)) as b, Image.open(io.BytesIO(live)) as c:
        a,b,c = (v.convert("RGB") for v in (a,b,c))
        for box,maximum in (((793,54,1000,91),0), ((594,159,837,207),0),
                            ((585,417,1840,531),32), ((1600,434,1822,498),8)):
            need(b.crop(box).tobytes()==c.crop(box).tobytes(), "Fresh order row not stable")
            delta=ImageChops.difference(a.crop(box),b.crop(box))
            need(max(high for low,high in delta.getextrema())<=maximum
                 and max(ImageStat.Stat(delta).mean)<0.6, "Reserved order changed")


def check_rest_order(original, live, xy, *, duty=False):
    import io
    from PIL import Image
    with Image.open(io.BytesIO(original)) as a, Image.open(io.BytesIO(live)) as b:
        offset = ({(1710,416):-52,(1710,864):396}.get(tuple(xy),248) if duty else 0)
        need(a.size == b.size == (1920, 1080) and list(xy) == [1710, 468+offset],
             "Unexpected daily order layout")
        for box in ((595,408+offset,1060,525+offset), (1600,434+offset,1822,498+offset),
                    (793,54,1000,91), (594,159,837,207)):
            need(a.crop(box).tobytes() == b.crop(box).tobytes(), "Daily order changed")
        colors = b.convert("RGB").crop((1610,445+offset,1810,491+offset)).getcolors(10000)
        need(sum(n for n,(r,g,blue) in colors if r>110 and r>1.5*max(g,blue)) > 5000
             and sum(n for n,color in colors if min(color)>210) > 65, "No red claim button")


def check_meal_invite(reference, live):
    """The animated kitchen background is outside the dish, guest list and invite button."""
    import io
    from PIL import Image
    with Image.open(io.BytesIO(reference)) as a, Image.open(io.BytesIO(live)) as b:
        need(a.size == b.size == (1920,1080), "Unexpected cooking layout")
        a, b = a.convert("RGB"), b.convert("RGB")
        for box in ((250,161,799,878),(838,207,1688,810),(1352,985,1740,1036)):
            need(a.crop(box).tobytes() == b.crop(box).tobytes(), "Dish, guest or invite changed")
        button = b.crop((1360,988,1734,1035))
        colors = button.getcolors(button.width*button.height)
        need(sum(n for n,(r,g,blue) in colors if r>185 and g>154 and blue<135) > 9000
             and sum(n for n,color in colors if max(color)<115)>100, "No active meal invitation")


def rest_back(width, height, lumas, *, garden=False):
    need((width, height) == (80, 74) and len(lumas) == 5920, "Wrong return control crop")
    core = {i for i, v in enumerate(lumas) if v >= (185 if garden else 194)}
    if garden:
        need(pixel_mask_digest(core) == "5dfe01667c9ea94332d7a9b10d60da762555686450eec97c04d628cd33015cff",
             "Missing garden return chevron")
    need(180 <= len(core) <= 215 and
         all(abs(i%width - (29 + abs(i//width - 36.5))) <= 4 for i in core)
         and set(range(17, 57)) <= {i//width for i in core}, "Missing isolated return chevron")
    xs, ys = [i%width for i in core], [i//width for i in core]
    return {"pixels": core, "box": (min(xs), min(ys), max(xs), max(ys)),
            "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": pixel_mask_digest(core)}


def activity_text(width, height, lumas):
    """Animated home background, fixed Activity label. No reward actions."""
    need((width, height) == (87, 50) and len(lumas) == width * height,
         "Activity control requires its exact home crop")
    core = {i for i, v in enumerate(lumas) if v >= 195}
    need(265 <= len(core) <= 276 and
         pixel_mask_digest(i for i, v in enumerate(lumas) if v >= 200) ==
         "383abba6d3fced5f1a827bdecd24c8a126588367a03dc0f6fb3ba5780292c9fd" and
         occupied_tiles_digest(core, width, height) ==
         "9893477d23b36bdd6841b8f36fb428069a2776c9f5105a262636237aa5bfc643",
         "Home Activity label changed or obscured")
    xs, ys = [i % width for i in core], [i // width for i in core]
    return {"pixels": core, "box": (min(xs), min(ys), max(xs), max(ys)),
            "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": pixel_mask_digest(core)}


def commission_text(width, height, lumas):
    """Match a calibrated, undimmed navigation label without exact edge pixels."""
    need((width, height) == (87, 50) and len(lumas) == width * height,
         "commission control requires the exact fixed crop size")
    core = {i for i, v in enumerate(lumas) if v >= 195}
    digest = pixel_mask_digest(core)
    # The current title art leaves the same bright core across moving backgrounds.
    bright = {i for i, v in enumerate(lumas) if v >= 200}
    if (310 <= len(core) <= 318 and pixel_mask_digest(bright) ==
            "fadf4cf05c576ade87fcbdac45cec5960225d45b7e28b534597cc17bd85848fd"):
        xs, ys = [i % width for i in bright], [i // width for i in bright]
        return {"pixels": bright, "box": (min(xs), min(ys), max(xs), max(ys)),
                "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": pixel_mask_digest(bright)}
    need(375 <= len(core) <= 388, "reviewed home commission text mask did not match")
    xs, ys = [i % width for i in core], [i // width for i in core]
    box = min(xs), min(ys), max(xs), max(ys)
    calibrated = (
        box == (17, 8, 70, 32) and
        pixel_mask_digest(i for i, v in enumerate(lumas) if v >= 200) == COMMISSION_BRIGHT_CORE and
        occupied_tiles_digest(core, width, height) == COMMISSION_COARSE
    )
    need(digest in COMMISSION_SHAPES or calibrated,
         "reviewed home commission text mask did not match")
    return {"pixels": core, "box": box, "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": digest}


def title_text(width, height, lumas):
    """White multi-character title label on its dark, animated strip."""
    core = {i for i, v in enumerate(lumas) if v >= 221}
    area = width * height
    need(area // 18 <= len(core) <= area // 3 and
         sum(v <= 150 for v in lumas) >= area // 3, "title text is not a distinct bright control")
    xs, ys = [i % width for i in core], [i // width for i in core]
    box = (min(xs), min(ys), max(xs), max(ys))
    need(2 <= box[0] <= 15 and width - 17 <= box[2] <= width - 3
         and 3 <= box[1] < box[3] <= height - 4 and 18 <= box[3] - box[1] <= 34,
         "title text bounds differ from the reviewed control")
    digest = hashlib.sha256(b"".join(struct.pack(">I", i) for i in sorted(core))).hexdigest()
    return {"pixels": core, "box": box, "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": digest}


def dark_glyph(width, height, lumas):
    """Opaque dark foreground only. Ambiguous/background-filled regions are not controls."""
    need(width*height <= 80000 and len(lumas) == width*height, "glyph anchor too large")
    core = {i for i,v in enumerate(lumas) if v <= 88}
    area = width*height
    need(max(120, area//100) <= len(core) <= area//3 and
         sum(v >= 145 for v in lumas) >= area//4, "need one isolated contrasting dark control")
    # Keep the sole dominant component; disconnected background flecks are not evidence.
    pending = core.copy()
    primary = set()
    while pending:
        start = pending.pop()
        frontier, component = [start], {start}
        while frontier:
            i = frontier.pop()
            x,y = i%width,i//width
            for xx,yy in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if 0 <= xx < width and 0 <= yy < height:
                    n=yy*width+xx
                    if n in pending:
                        pending.remove(n)
                        component.add(n)
                        frontier.append(n)
        if len(component)>len(primary):
            primary=component
    need(len(primary)*10 >= 9*len(core), "dark control is not a unique continuous shape")
    xs=[i%width for i in primary]
    ys=[i//width for i in primary]
    box=(min(xs),min(ys),max(xs),max(ys))
    need(3 <= box[0] < box[2] <= width-4 and 3 <= box[1] < box[3] <= height-4 and
         box[2]-box[0]>=width//8 and box[3]-box[1]>=height//8,
         "dark glyph must be distinct from anchor edges")
    digest=hashlib.sha256(b"".join(struct.pack(">I",i) for i in sorted(primary))).hexdigest()
    return {"pixels":primary, "box":box, "center":(sum(xs)/len(xs),sum(ys)/len(ys)), "digest":digest}


def same_glyph(a,b):
    pa,pb=a["pixels"],b["pixels"]
    # No translation/alignment tolerance. A one-pixel translated control normally
    # fails the centroid check even if its binary overlap is high.
    return (
        len(pa & pb)*100 >= len(pa | pb)*96 and
        all(abs(x-y) <= 1 for x,y in zip(a["box"],b["box"])) and
        all(abs(x-y) <= 0.40 for x,y in zip(a["center"],b["center"]))
    )

# Only the binary foreground of the fixed anniversary start label, not
# the screenshot or the animation behind it.
TITLE_ANNIVERSARY_MASK = int.from_bytes(zlib.decompress(base64.b64decode(
    "eJzlkUFqwzAQRf9ERvVCJF7OIhD3BlpmUYjpSRR6gRygkCnusoeaQOkpuvARssyiRB3JLbQ3KFQgrG+P3v8zBv7pEvohgm1fT7E+D7YZkvNG0dpZ8woJuOYjXCxleQd1gGME7UyvazFCwlZOFQPcAZ3QZeWtUE0bYIDXXWATN3MCYryxffgwYHFuEng/OZxzLgkKIL2aud13BaDw0i1SUeFijuLWuJ87iJrzsbwLVANoBTxOLpaOvgET/MDXjXVgVEsgluDhcpwTkG/hE97T13AC92ChaaRmHk4SY3isfFe1Ci3UXLY8AM+nHs4HuIRpDwI3IwW2eQrpC3nErg3xrJbUy+2SodqXyG5rAGcJhMYns10eisX06/f81fUJOIBYFg=="
)), "little")

def reviewed_start_text(glyph):
    pixels = glyph["pixels"]
    if occupied_tiles_digest(pixels, 130, 51, 4) == (
            "60fe3529cbc730aeaa72138ce32a5f3f473048c4c82a1456974ac9d950c26a7a"):
        return True  # pre-anniversary control
    # The button does not move. Permit antialiasing changes in individual
    # bright pixels, not translation, dim modal overlays or other text.
    b = glyph["box"]
    if b[:3] != (7, 15, 122) or not 39 <= b[3] <= 42:
        return False
    current = sum(1 << i for i in pixels)
    return (current & TITLE_ANNIVERSARY_MASK).bit_count() * 100 >= (
        current | TITLE_ANNIVERSARY_MASK).bit_count() * 91

def same_control(profile, a, b):
    if profile == TITLE_TEXT:
        return reviewed_start_text(a) and reviewed_start_text(b)
    return same_glyph(a, b)


def checked_png(data, anchor=None, profile="exact"):
    """Integrity/decode check for Android's 8-bit RGB/RGBA non-interlaced PNG."""
    need(isinstance(data, bytes) and 45 < len(data) <= UP_TO and data.startswith(PNG),
         "guest PNG missing or oversized")
    off, dims, stride, chunks, ended = 8, None, 0, [], False
    seen_idat, left_idat = False, False
    while off + 12 <= len(data):
        length = struct.unpack_from(">I", data, off)[0]
        end = off + 12 + length
        need(end <= len(data), "truncated guest PNG")
        tag = data[off+4:off+8]
        raw = data[off+8:end-4]
        need(zlib.crc32(data[off+4:end-4]) == struct.unpack_from(">I", data, end-4)[0],
             "guest PNG checksum mismatch")
        if tag == b"IHDR":
            need(off == 8 and length == 13, "invalid guest PNG header")
            w, h, bits, color, comp, fil, intr = struct.unpack(">IIBBBBB", raw)
            need(320 <= w <= 3840 and 180 <= h <= 2160 and w*9 == h*16 and
                 bits == 8 and color in (2, 6) and comp == fil == intr == 0,
                 "expected 16:9 8-bit Android RGB/RGBA PNG")
            dims, stride = (w, h), 4 if color == 6 else 3
        elif tag == b"IDAT":
            need(dims and not left_idat, "invalid guest PNG data order")
            seen_idat = True
            chunks.append(raw)
        elif tag == b"IEND":
            need(length == 0 and seen_idat and end == len(data), "invalid guest PNG end")
            ended = True
            break
        elif seen_idat:
            left_idat = True
        off = end
    need(ended, "incomplete guest PNG")
    w, h = dims
    anchor_digest = None
    anchor_pixels = set()
    anchor_lumas = []
    need(profile in ("exact",DARK_GLYPH,*FIXED_TEXT) and (profile=="exact" or anchor is not None),
         "glyph profile requires a bounded anchor")
    if anchor is not None:
        need(isinstance(anchor,(tuple,list)) and len(anchor)==4 and
             all(type(k) is int for k in anchor),"invalid navigation anchor")
        x1,y1,x2,y2 = anchor
        need(0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h and x2-x1 >= 80 and y2-y1 >= 48 and
             (x2-x1)*(y2-y1) <= (w*h)//4, "anchor must cover a focused, bounded visible UI region")
        need(profile=="exact" or (x2-x1)*(y2-y1) <= 80000, "glyph anchor too large")
        need(profile not in FIXED_TEXT or (dims == (1920, 1080) and tuple(anchor) == FIXED_TEXT[profile][0]),
             "text profile is limited to its reviewed 1920x1080 GF2 label")
        anchor_digest = hashlib.sha256()
    line = 1 + w * stride
    max_raw = line*h
    view = zlib.decompressobj()
    inflated = view.decompress(b"".join(chunks), max_raw+1)
    need(len(inflated) == max_raw and view.eof and not view.unused_data and not view.unconsumed_tail,
         "guest PNG pixel stream could not be decoded")
    need(all(inflated[y*line] in (0, 1, 2, 3, 4) for y in range(h)), "invalid guest PNG row")
    # Identify flat/blank frames using actual RGB pixels, not ancillary metadata.
    # Once two sampled pixels differ, no need to unfilter the remaining rows.
    previous = bytearray(w*stride)
    first = None
    contrasting = False
    for y in range(h):
        mode = inflated[y*line]
        pixels = bytearray(inflated[y*line+1:(y+1)*line])
        if mode:
            for x in range(len(pixels)):
                a = pixels[x-stride] if x >= stride else 0
                b = previous[x]
                c = previous[x-stride] if x >= stride else 0
                if mode == 1:
                    k = a
                elif mode == 2:
                    k = b
                elif mode == 3:
                    k = (a+b)//2
                else:
                    pa, pb, pc = abs(b-c), abs(a-c), abs(a+b-2*c)
                    k = a if pa <= pb and pa <= pc else b if pb <= pc else c
                pixels[x] = (pixels[x]+k) & 255
        if anchor is not None and y1 <= y < y2:
            crop = pixels[x1*stride:x2*stride]
            anchor_digest.update(crop)
            if profile != "exact":
                for x in range(0,len(crop),stride):
                    r, g, b = crop[x:x+3]
                    anchor_lumas.append(min(r,g,b) if profile == GARDEN_BACK else
                                        0 if profile == COMMISSION_TEXT and max(r,g,b)-min(r,g,b)>22
                                        else (54*r+183*g+19*b)//256)
            elif len(anchor_pixels)<2:
                anchor_pixels.update(bytes(crop[x:x+3]) for x in range(0,len(crop),stride))
        if not contrasting and y % max(1,h//32) == 0:
            for x in range(0,w,max(1,w//32)):
                rgb = bytes(pixels[x*stride:x*stride+3])
                if first is None:
                    first = rgb
                elif first != rgb:
                    if anchor is None:
                        return list(dims)
                    contrasting = True
                    break
        if anchor is not None and contrasting and y >= y2-1:
            break
        previous = pixels
    need(contrasting and (profile != "exact" or len(anchor_pixels) > 1),
         "guest PNG flat or blank, or navigation anchor has no visible contrast")
    if profile == DARK_GLYPH:
        return list(dims),dark_glyph(x2-x1,y2-y1,anchor_lumas)
    if profile == TITLE_TEXT:
        return list(dims),title_text(x2-x1,y2-y1,anchor_lumas)
    if profile == HOME_SHOP:
        from gf2_home_navigation import home_shop_shape
        return list(dims),home_shop_shape(data)
    if profile == ANNIVERSARY_BACK:
        from gf2_anniversary import overview_shape
        return list(dims),overview_shape(data)
    if profile in (REST_BACK, GARDEN_BACK):
        return list(dims),rest_back(x2-x1,y2-y1,anchor_lumas,garden=profile == GARDEN_BACK)
    if profile == ACTIVITY_TEXT:
        return list(dims),activity_text(x2-x1,y2-y1,anchor_lumas)
    if profile == COMMISSION_TEXT:
        return list(dims),commission_text(x2-x1,y2-y1,anchor_lumas)
    if profile == SMART_CLOSE:
        core={i for i,v in enumerate(anchor_lumas) if v>147}
        need(287<=len(core)<=345 and all(22<=i%80<=61 and 9<=i//80<=38 and
             abs(.72*abs(i%80-41.5)-abs(i//80-23.5))<6 for i in core),"Check smart close icon")
        xs,ys=[i%80 for i in core],[i//80 for i in core]
        return list(dims),dict(pixels=core,box=(min(xs),min(ys),max(xs),max(ys)),
                               center=(sum(xs)/len(core),sum(ys)/len(core)),digest=pixel_mask_digest(core))
    return list(dims),anchor_digest.hexdigest()


def run(argv, timeout=8):
    try:
        return subprocess.run(argv, capture_output=True, check=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
        raise Blocked("ADB/MuMu command failed or timed out; inspect, do not fall back to PC")


def config(game):
    # Lazy import avoids a cycle when mumu_daily checks a guest proof.
    from mumu_daily import binding
    b = binding(game)
    setting = load(config_path("mumu-supervised.json"))
    tools = setting.get("guest_tools", {})
    if not tools and game == "arknights":
        tools = load(config_path("arknights.json"))
    result = {}
    for key, basename in (("mumu_cli", "mumu-cli.exe"), ("adb_path", "adb.exe")):
        raw = tools.get(key)
        need(isinstance(raw,str) and raw.strip(), f"configure local reviewed guest_tools.{key}")
        path = resolve_user_path(raw)
        need(path.is_file() and path.name.lower() == basename, f"review configured local {basename}")
        result[key] = str(path)
    return {**b, **result}


def stop(root):
    need(not (root/"STOP").exists(), "STOP exists")


def package_from_component(value):
    return value.split("/",1)[0]


def one_component(raw, label):
    lines = [line for line in raw.decode("utf8", errors="replace").splitlines() if label in line]
    values = {m for line in lines for m in re.findall(r"(?<![A-Za-z0-9_.$])([A-Za-z][A-Za-z0-9_.$]+/[A-Za-z0-9_.$]+)", line)}
    need(len(values) == 1, "guest foreground/focus ambiguous")
    return next(iter(values))


class Guest:
    def __init__(self, root, game, cfg, *, command=run):
        self.root, self.game, self.cfg, self.command = Path(root).resolve(), game, cfg, command
        self.package = PACKAGES[game]
        from project_paths import is_loopback_adb_serial
        need(is_loopback_adb_serial(cfg["serial"]) and type(cfg["vm_index"]) is int and cfg["vm_index"] >= 0,
             "missing exact configured loopback instance")

    def adb(self, *args):
        stop(self.root)
        # No default serial, implicit connect/start, host desktop, shell string or fallback.
        return self.command([self.cfg["adb_path"], "-s", self.cfg["serial"], *args])

    def identity(self):
        stop(self.root)
        data = json.loads(self.command([self.cfg["mumu_cli"], "info", "-v", str(self.cfg["vm_index"])]))
        need(isinstance(data,dict) and data.get("is_android_started") is True and
             f'{data.get("adb_host_ip")}:{data.get("adb_port")}' == self.cfg["serial"],
             "configured MuMu instance is not ready or maps to a different serial")
        need(self.adb("get-state").strip() == b"device", "ADB device is not already online")
        paths = self.adb("shell","pm","path",self.package).decode("utf8", errors="replace")
        need(any(s.startswith("package:/") for s in paths.splitlines()), "official guest package missing")
        resumed = one_component(self.adb("shell","dumpsys","activity","activities"), "topResumedActivity")
        focus = one_component(self.adb("shell","dumpsys","window","displays"), "mCurrentFocus")
        need(package_from_component(resumed) == package_from_component(focus) == self.package,
             "official target package is not both resumed and focused in guest")
        pid = self.adb("shell","pidof",self.package).decode("ascii").strip()
        boot = self.adb("shell","cat","/proc/sys/kernel/random/boot_id").decode("ascii").strip()
        need(re.fullmatch(r"[1-9][0-9]{0,9}",pid) and re.fullmatch(r"[0-9a-f-]{36}",boot),
             "guest process or boot identity ambiguous")
        need(str(uuid.UUID(boot)) == boot, "invalid guest boot identity")
        return {"game": self.game, "package": self.package, "serial": self.cfg["serial"],
                "vm_index": self.cfg["vm_index"], "activity": resumed, "focus": focus, "pid": int(pid),
                "boot": boot}

    def capture(self):
        before = self.identity()
        start = time.monotonic()
        data = self.adb("exec-out","screencap","-p")
        at = utcnow()
        size = checked_png(data)
        need(self.identity() == before, "guest instance or app changed during capture")
        need(time.monotonic()-start < TTL, "guest frame is no longer fresh")
        stop(self.root)
        return before, data, at, size


def rel(root,path):
    return path.relative_to(root).as_posix()


def record_frame(root, captured, anchor=None, profile="exact"):
    identity, image, at, size = captured
    directory = contained(root,"evidence/guest")
    directory.mkdir(parents=True,exist_ok=True)
    tag = uuid.uuid4().hex
    picture = directory/(tag+".png")
    doc = directory/(tag+".json")
    with picture.open("xb") as out:
        out.write(image)
    body = {"schema": 1, "transport":"mumu-adb", "identity":identity, "captured_at":at.isoformat(),
            "frame":{"path":rel(root,picture),"sha256":sha(image),"raw_size":size}}
    if anchor is not None:
        _, compared = checked_png(image,anchor,profile)
        body["navigation_anchor"] = {"rect":anchor,"pixel_sha256":compared} if profile=="exact" else {
            "rect":anchor, "profile":profile, "shape_sha256":compared["digest"]}
    save(doc, body, exclusive=True)
    return {"probe": rel(root,doc), "frame": body["frame"], "captured_at": body["captured_at"],
            **({"navigation_anchor":body["navigation_anchor"]} if anchor is not None else {})}


def proof(root, receipt, game, bound, now):
    p = contained(root,receipt)
    need(p.is_relative_to(contained(root,"evidence/guest")) and p.suffix == ".json" and
         p.stat().st_size <= 64*1024, "guest probe must be a local generated receipt")
    body = load(p)
    need(seal(body) == body and body.get("schema") == 1 and body.get("transport") == "mumu-adb",
         "invalid guest probe integrity")
    identity = body["identity"]
    need(identity.get("game") == game and identity.get("package") == PACKAGES[game] and
         identity.get("serial") == bound["serial"] and identity.get("vm_index") == bound["vm_index"] and
         all(package_from_component(identity[key])==PACKAGES[game] for key in ("activity","focus")) and
         type(identity.get("pid")) is int and identity["pid"] > 0 and
         str(uuid.UUID(identity["boot"])) == identity["boot"], "guest probe identity mismatched")
    age = (now-stamp(body["captured_at"])).total_seconds()
    need(0 <= age <= TTL, "guest probe expired; capture new evidence")
    image = contained(root,body["frame"]["path"])
    need(image.is_relative_to(p.parent) and image.suffix == ".png" and image.stat().st_size <= UP_TO,
         "guest probe has an unexpected image path")
    raw = image.read_bytes()
    need(sha(raw) == body["frame"]["sha256"] and checked_png(raw) == body["frame"]["raw_size"],
         "guest probe PNG changed")
    if "navigation_anchor" in body:
        anchor=body["navigation_anchor"]
        profile=anchor.get("profile","exact")
        _, compared=checked_png(raw,anchor["rect"],profile)
        if profile != "exact":
            need(compared["digest"] == anchor["shape_sha256"], "guest reviewed glyph changed")
        else:
            need(compared == anchor["pixel_sha256"],"guest navigation anchor changed")
    return body


def unresolved(root):
    return contained(root, "state/guest-steps/gf2-last.json")


def guard_replay(root, *, prestart_candidate=None):
    from gf2_native import guard_pending
    guard_pending(root, prestart_candidate=prestart_candidate)
    if unresolved(root).exists():
        prior = load(unresolved(root))
        need(seal(prior) == prior and prior.get("status") in ("captured_unverified","acknowledged_no_replay"),
             "previous guest input unconfirmed; no new gesture/attempt until reconciled")


def guard_native_overlap(root, item, now):
    """Block an old input path from replaying an isolated native daily phase."""
    from gf2_native import MANUAL_LEDGER, phase_path
    for phase, affected in MANUAL_LEDGER.items():
        if item in affected:
            path = phase_path(root,phase,now)
            need(not path.exists(), "native GF2 already owns this scope; review the original receipt")


def review_meal_transition(root, prior, reservation, new):
    """The invitation already advanced to a reviewed cutscene. Never re-arm it."""
    old = reservation["before"]
    original = proof(root,old["guest_proof"]["path"],"gf2",old["binding"],stamp(old["at"]))
    key = original["integrity_sha256"]
    latch = load(contained(root,"state/guest-steps/"+key+".json"))
    need(latch == seal(latch) and latch["status"] == "reserved_no_replay"
         and prior == seal({**latch,"status":"unknown_after_submission"})
         and prior["probe_sha256"] == key and prior["action"] == "tap" and prior["item"] == "cooking"
         and prior["game"] == "gf2" and not new.get("navigation_anchor")
         and original["identity"] == old["guest_identity"] == new["identity"]
         and stamp(old["at"]) <= stamp(prior["submitted_at"]) < stamp(new["captured_at"])
         and original["frame"]["sha256"] == old["screens"]["primary"]["sha256"]
         and new["frame"]["sha256"] != original["frame"]["sha256"],
         "Need the submitted invitation and a different reviewed frame on the same guest")
    # Keep the original error even after the transient last-input pointer moves on.
    save(contained(root,"state/guest-steps/"+key+"-meal-transition.json"),
         {"original":prior,"reviewed":new,"status":"scene_reviewed_no_replay"},exclusive=True)


def acknowledge(root, guest, receipt, reason, reviewed, authorize):
    need(guest.game == "gf2" and reviewed and isinstance(reason,str) and reason.strip(),
         "acknowledgment needs GF2, a reviewed new frame and a factual reason")
    authorize(guest.game)
    with game_lock(root, "gf2"):
        stop(root)
        prior = load(unresolved(root))
        need(seal(prior)==prior and prior.get("status") in ("reserved_no_replay","unknown_after_submission"),
             "no unresolved guest submission")
        new = proof(root,receipt,guest.game,guest.cfg,utcnow())
        need(new["integrity_sha256"] != prior["probe_sha256"] and
             stamp(new["captured_at"]) > stamp(prior["submitted_at"]) and
             guest.identity() == new["identity"], "review the target's newly verified current frame")
        if prior.get("item"):
            from mumu_daily import load_record
            current = load_record(root,"gf2",prior["item"],utcnow())
            if (prior["item"] == "cooking" and current and current["status"] == "reserved"
                    and reason.startswith("reviewed-meal-scene:") and reason.split(":",1)[1].strip()):
                review_meal_transition(root,prior,current,new)
            else:
                need(current and current.get("status") in ("unknown","verified"),
                     "reconcile the daily item first; keep an unknown attempt unreplayable")
        stop(root)
        save(unresolved(root), {**prior,"status":"acknowledged_no_replay","reason":reason.strip(),
                                "acknowledged_probe": new["integrity_sha256"]})
        return {"status":"acknowledged_no_replay","game_action_performed":False}


def check_first_daily_supply(original, reviewed, live, xy=(1682,380), *, duty=False):
    """Exact row variants: only the observed countdown rectangles may vary."""
    layouts = {(1682,380): (370, (1640,358,1735,403), ((1627,311,1770,345),(1627,553,1770,587),(1627,795,1770,829))), (1688,622): (612,(1640,600,1735,645), ((1627,311,1770,345),(1627,553,1770,587),(1627,795,1770,829))), (1688,588): (578, (1640,566,1735,609), ((1627,278,1770,311), (1627,520,1770,553)))}
    if duty:
        layouts = {(1682,380): (370, (1640,358,1735,403), ((1627,311,1770,345),(1627,553,1770,587),(1627,795,1770,829)))}
    elif tuple(xy)==(1688,864):
        from daily_vision import Frame
        from gf2_coverage import squad_daily_button
        need(squad_daily_button(Frame(original,"gf2"))==list(xy),
             "Only the daily refresh supply can use the third row")
        layouts[(1688,864)]=(854,(1640,842,1735,887),layouts[(1682,380)][2])
    need(tuple(xy) in layouts, "Unknown reviewed individual supply row")
    red_y, text_box, timer_boxes = layouts[tuple(xy)]
    import io
    from PIL import Image, ImageChops
    def pixels(raw):
        with Image.open(io.BytesIO(raw)) as frame:
            need(frame.size == (1920, 1080), "Unknown supply layout")
            image = frame.convert("RGB")
        r,g,b = image.getpixel((1610,red_y))
        need(r > 115 and r > 1.6 * max(g,b) and image.crop(text_box).convert("L").getextrema()[1] > 210,
             "Missing individual supply claim")
        for timer_box in timer_boxes:
            image.paste((0,0,0), timer_box)
        return image
    first = pixels(original)
    for frame in (reviewed, live):
        need(ImageChops.difference(first, pixels(frame)).getbbox() is None,
             "Supply page changed outside the countdown")


def check_duty_deployment(original, reviewed, live):
    """Compare the reviewed deployment, allowing only the map and units to animate."""
    import io
    from PIL import Image, ImageChops, ImageStat
    images = []
    for raw in (original, reviewed, live):
        with Image.open(io.BytesIO(raw)) as frame:
            need(frame.size == (1920, 1080), "Unknown duty deployment layout")
            images.append(frame.convert("RGB"))
    # Objective, deployment count and power, own roster tab, portraits, start caption.
    boxes = ((105, 154, 223, 190), (675, 42, 1245, 79), (1375, 29, 1787, 86),
             (1378, 286, 1880, 680), (886, 940, 1033, 978))
    for im in images:
        r, g, b = im.getpixel((804, 944))
        need(r > 200 and g > 130 and b < 130, "Missing duty start button")
        for box in boxes:
            dark, light = im.crop(box).convert("L").getextrema()
            need(light-dark > 85, "Obscured deployment")
    for other in images[1:]:
        diff = ImageChops.difference(images[0], other)
        need(max(ImageStat.Stat(diff).mean) < 5, "Different deployment page")
        for box in boxes:
            area = diff.crop(box)
            if box == boxes[0] and unchanged_duty_objective(images[0],other):
                continue
            need(max(ImageStat.Stat(area).mean) < 1.5
                 and all(sum(channel[40:]) <= area.width*area.height*0.001
                         for channel in (c.histogram() for c in area.split())),
                 "Deployment team, power, objective or start changed")


def unchanged_duty_objective(first, second):
    """The orange deployment boundary animates behind the white objective label."""
    from PIL import ImageChops, ImageStat
    def text_mask(im):
        crop=im.crop((105,154,250,190))
        rgb=crop.split()
        light=ImageChops.darker(ImageChops.darker(rgb[0],rgb[1]),rgb[2])
        return tuple(light.point(lambda p: 255 if p>threshold else 0) for threshold in (130,180,210))
    original, live=text_mask(first),text_mask(second)
    if original[1].histogram()[255] < 1100 or any(a.tobytes()!=b.tobytes() for a,b in zip(original,live)):
        return False
    change=ImageChops.difference(first.crop((105,154,250,190)),second.crop((105,154,250,190)))
    r,g,b=ImageStat.Stat(change).mean
    return r<6 and g<3 and b<1


WEEKLY_DISPATCH_X = {5: 205, 10: 349, 15: 493, 25: 637}


def weekly_dispatch_target(item, facts):
    tier = facts.get("tier")
    progress = facts.get("progress")
    need(type(tier) is int and tier in WEEKLY_DISPATCH_X and item == f"dispatch-weekly-{tier}"
         and type(progress) is int and tier <= progress <= 25 and facts.get("exact_weekly_tier_only") is True,
         "Review the exact unlocked weekly dispatch tier")
    return [WEEKLY_DISPATCH_X[tier], 827]


def same_weekly_dispatch(original, current, tier=25):
    """The map pulses and timers tick, but the reviewed tier marks must not change."""
    import io
    from PIL import Image, ImageChops, ImageStat
    with Image.open(io.BytesIO(original)) as a, Image.open(io.BytesIO(current)) as b:
        need(a.size == b.size == (1920,1080), "Unexpected dispatch layout")
        first,last=a.convert("RGB"),b.convert("RGB")
        diff=ImageChops.difference(first,last)
        need(max(ImageStat.Stat(diff).mean)<8,"Dispatch map changed")
        need(type(tier) is int and tier in WEEKLY_DISPATCH_X, "Unknown dispatch tier")
        x = WEEKLY_DISPATCH_X[tier]
        for box in ((64,732,360,775),(54,778,690,902),(x-30,787,x+34,872),(1620,795,1864,856)):
            area=diff.crop(box)
            need(max(ImageStat.Stat(area).mean)<9 and max(hi for lo,hi in area.getextrema())<55,
                 "Dispatch count, tier or control changed")
        for frame in (first,last):
            badge=frame.crop((x+15,783,x+36,805))
            pixels=badge.load()
            colors=(pixels[x,y] for x in range(badge.width) for y in range(badge.height))
            need(sum(r>215 and 70<g<183 and b<89 for r,g,b in colors)>=200,
                 f"Missing weekly dispatch tier {tier} reward marker")


def gesture(root, guest, action, receipt, xy, *, reviewed, navigation, item, authorize=require_execution):
    need(guest.game == "gf2" and reviewed, "only explicitly reviewed GF2 guest gestures are enabled")
    need(bool(navigation) != bool(item), "choose non-spending navigation or a reserved daily item")
    source_claim = action == "source-daily-reward"
    material_batch = action == "source-material-sweep"
    reviewed_native = action in ("source-free-claim", "source-material-sweep")
    if reviewed_native:
        from gf2_reward_claim import ITEMS
        from gf2_zero_stamina import key_format
        need((key_format(item) if material_batch else item in ITEMS) and not xy, "Select the matching reserved item without manual coordinates")
    if source_claim:
        need(item == "daily-rewards" and not xy, "source reward requires the GF2 daily-rewards reservation")
    authorize(guest.game)
    with game_lock(root, "gf2"):
        stop(root)
        expected = proof(root,receipt,guest.game,guest.cfg,utcnow())
        guard_replay(root)
        activity_end = None
        if item:
            guard_native_overlap(root,item,utcnow())
            if item == "commission-rest-rewards":
                need(action == "source-free-claim", "Use same-row native watering reward recognition")
            from gf2_zero_stamina import key_format
            from mumu_daily import item_checks, review_record
            item_checks("gf2", item)
            row = review_record(root,"gf2",item,utcnow())
            before = row.get("before", {}) if row else {}
            need(row and row.get("status") == "reserved" and before.get("binding") ==
                 {"vm_index":guest.cfg["vm_index"],"serial":guest.cfg["serial"]},
                 "mutating daily item requires its existing matching reservation")
            if before.get("guest_identity"):
                need(before["guest_identity"] == expected["identity"],
                     "guest identity changed since item reservation")
            from gf2_calendar import FREE_EVENTS, OBSERVE_ONLY, check_event_reward, check_open, RELIC_SUPPLY, relic_open, CN
            need(item not in OBSERVE_ONLY, "No guest action for observation-only rewards")
            if item == "weekly-free-box":
                from mumu_daily import period
                need(action == "source-free-claim" and before["facts"].get("price") == 0
                     and period(item, stamp(before["at"])) == period(item, utcnow()),
                     "Use exact live weekly free offer recognition within this week")
            if item == "echo-plan-signin":
                check_open(item, utcnow())
            if item == RELIC_SUPPLY:
                now = utcnow()
                need(action == "source-free-claim" and relic_open(now) and now.astimezone(CN).hour != 4
                     and before["facts"].get("price") == 0 and before["facts"].get("control") == "领取",
                     "Suomi supply requires in-window native recognition, never coordinates")
            if item in FREE_EVENTS:
                from mumu_daily import game_day
                need(before["day"] == game_day(utcnow()), "Event reservation must be from today")
                check_event_reward(item,before["facts"],utcnow())
                event_probe = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
                need(action == "tap" and list(xy) == before["facts"]["confirm_xy"]
                     and event_probe["identity"] == expected["identity"]
                     and stamp(event_probe["captured_at"]) <= stamp(expected["captured_at"])
                     and 0 <= (utcnow() - stamp(before["at"])).total_seconds() < 600
                     and not event_probe.get("navigation_anchor")
                     and not expected.get("navigation_anchor"), "Only the original event reservation")
            if item == "squad-duty-order":
                from mumu_daily import game_day
                duty_order = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
                need(action == "tap" and not expected.get("navigation_anchor") and not duty_order.get("navigation_anchor")
                     and duty_order["identity"] == expected["identity"] and before["day"] == game_day(utcnow())
                     and stamp(expected["captured_at"]) >= stamp(duty_order["captured_at"])
                     and before["facts"]["confirm_xy"] == list(xy) and list(xy) in ([1710,716], [1710,416], [1710,864]),
                     "Review the same completed squad duty order")
            if item == "rest-room-order":
                from mumu_daily import game_day
                ref = before["guest_proof"]["path"]
                rest = proof(root,ref,"gf2",guest.cfg,stamp(before["at"]))
                need(action=="tap" and list(xy)==before["facts"].get("confirm_xy")==[1710,468]
                     and before["day"]==game_day(utcnow()) and not expected.get("navigation_anchor")
                     and not rest.get("navigation_anchor") and rest["identity"]==expected["identity"]
                     and sha(contained(root,ref).read_bytes())==before["guest_proof"]["sha256"]
                     and rest["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
                     and stamp(expected["captured_at"])>=stamp(rest["captured_at"])
                     and 0 <= (utcnow()-stamp(before["at"])).total_seconds() < 900
                     and not contained(root,"state/guest-steps/"+rest["integrity_sha256"]+".json").exists(),
                     "Require the same unsubmitted rest order within 15 minutes")
            if item == "echo-plan-signin":
                from mumu_daily import game_day
                need(action == "tap" and list(xy) == before["facts"].get("confirm_xy")
                     and before["day"] == game_day(utcnow()) and not expected.get("navigation_anchor")
                     and before["guest_proof"]["sha256"] == sha(contained(root,receipt).read_bytes()),
                     "Only the original full-frame reward reservation may be used")
            if item in ("squad-daily-supply", "squad-duty-supply"):
                from mumu_daily import game_day
                facts = before["facts"]
                need(action == "tap" and list(xy) == facts.get("confirm_xy") and list(xy) in (([1682,380],) if item=="squad-duty-supply" else ([1682,380], [1688,588], [1688,622], [1688,864]))
                     and (facts.get("product"), facts.get("source")) == (("要务补给·一","委托触发") if item=="squad-duty-supply" else ("每日补给·五","每日刷新"))
                     and facts.get("location") == ["班组","补给","分配中"] and facts.get("claim_all") is False
                     and facts.get("selected_claim_available") is True and before["day"] == game_day(utcnow())
                     and not expected.get("navigation_anchor"), "Review the first daily supply only")
                supply = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
                need(supply["identity"] == expected["identity"] and "navigation_anchor" not in supply
                     and supply["frame"]["sha256"] == before["screens"]["primary"]["sha256"]
                     and 0 <= (utcnow()-stamp(before["at"])).total_seconds() < 900
                     and stamp(expected["captured_at"]) >= stamp(supply["captured_at"]),
                     "Review the original supply reservation on this guest")
            if item == "squad-duty":
                from mumu_daily import game_day
                facts = before["facts"]
                need(action == "tap" and list(xy) == [959,957] and not expected.get("navigation_anchor")
                     and before["day"] == game_day(utcnow()) and "stage" in before["screens"]
                     and facts.get("stage") in ("每日要务I","每日要务III","每日要务V") and facts.get("deployed") == 5
                     and facts.get("objective") == "全部歼灭" and facts.get("no_extra_spend") is True
                     and facts.get("current_duty_and_existing_team") is True,
                     "Review the existing five-person squad on the supported free daily duty")
                if facts["stage"]=="每日要务I":
                    from gf2_coverage import duty_stage
                    from daily_vision import Frame
                    stage = before["screens"]["stage"]
                    start_page = Frame(contained(root,stage["path"]).read_bytes(),"gf2")
                    need(start_page.digest==stage["sha256"] and duty_stage(start_page)["stage"]==facts["stage"]
                         and stamp(stage["captured_at"])<stamp(before["screens"]["primary"]["captured_at"]),
                         "Review the original duty I stage before deployment")
                deployment = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
                need(deployment["identity"] == expected["identity"] and "navigation_anchor" not in deployment
                     and deployment["frame"]["sha256"] == before["screens"]["primary"]["sha256"]
                     and 0 <= (utcnow()-stamp(before["at"])).total_seconds() < 900
                     and stamp(expected["captured_at"]) >= stamp(deployment["captured_at"]),
                     "Review the original duty reservation on the same active guest")
            if item == "targeted-study":
                from gf2_study_review import same_confirmation
                need(action == "tap" and list(xy) == before["facts"]["confirm_xy"],
                     "Use the exact reserved targeted study confirmation once")
                original_study = proof(root, before["guest_proof"]["path"], "gf2", guest.cfg, stamp(before["at"]))
                if original_study["integrity_sha256"] != expected["integrity_sha256"]:
                    need(0 < (stamp(expected["captured_at"]) - stamp(before["at"])).total_seconds() <= 300
                         and not expected.get("navigation_anchor"), "Review the same pending study within five minutes")
                    same_confirmation(contained(root, original_study["frame"]["path"]).read_bytes(),
                                      contained(root, expected["frame"]["path"]).read_bytes(), xy)
            if row.get("lf_original"):
                need(material_batch, "LF recovery requires the native material gate")
            if key_format(item):
                activity_end = stamp(before["facts"]["window_end"])
                need((material_batch or (action == "tap" and list(xy) == before["facts"]["entry_tap_xy"])) and
                     before["guest_proof"]["sha256"] ==
                     sha(contained(root, receipt).read_bytes()) and
                     stamp(before["facts"]["window_start"]) <= utcnow() <
                     activity_end,
                     "activity attempt permits one exact entry tap from its reserved GF2 proof")
        else:
            from mumu_daily import current_items, load_record
            reserved = [name for name in current_items(root, "gf2", utcnow())
                        if (load_record(root, "gf2", name, utcnow()) or {}).get("status") == "reserved"]
            if reserved in (["echo-plan-signin"], ["rest-room-order"], ["prewar-signin"]):
                last = load(unresolved(root))
                origin = load_record(root, "gf2", reserved[0], utcnow())["before"]
                if reserved == ["prewar-signin"]:
                    from mumu_daily import game_day
                    need(origin.get("day") == game_day(utcnow()) and
                         isinstance(last.get("xy"), list) and len(last["xy"]) == 2 and
                         last.get("slot") == origin.get("facts", {}).get("slot") and
                         origin.get("facts", {}).get("confirm_xy") == last["xy"] and
                         type(origin.get("facts", {}).get("slot")) is int and
                         last.get("action") == "tap", "Need the exact submitted prewar claim")
                need(last.get("item") == reserved[0] and last.get("status") == "captured_unverified"
                     and origin.get("guest_identity") == expected["identity"]
                     and last["probe_sha256"] == load(contained(root, origin["guest_proof"]["path"]))["integrity_sha256"]
                     and stamp(last["submitted_at"]) < stamp(expected["captured_at"])
                     and action == "tap" and list(xy) == [960, 945]
                     and expected.get("navigation_anchor", {}).get("rect") == [810, 908, 1110, 982]
                     and "profile" not in expected["navigation_anchor"],
                     "Only dismiss the reviewed reward once")
            elif reserved == ["targeted-study"]:
                from mumu_daily import game_day
                old=load_record(root,"gf2","targeted-study",utcnow())["before"]
                origin=proof(root,old["guest_proof"]["path"],"gf2",guest.cfg,stamp(old["at"]))
                key=origin["integrity_sha256"]
                used=load(contained(root,f"state/guest-steps/{key}.json"))
                done=load(contained(root,f"state/guest-steps/{key}-dismiss.json"))
                anchor=expected.get("navigation_anchor",{}).get("rect")
                allowed=(([70,65],[20,20,120,110]),([70,65],[30,28,110,102]),([181,65],[129,13,233,114]),([1254,1002],[1210,981,1297,1031]))
                need(used==seal(used) and done==seal(done) and used["item"]==done["item"]=="targeted-study"
                     and used["probe_sha256"]==done["original_probe"]==key and origin["identity"]==expected["identity"]
                     and old["day"]==game_day(utcnow())
                     and ((action=="tap" and (list(xy),anchor) in allowed)
                          or (action=="swipe" and list(xy)==[1510,842,1510,390,600] and anchor==[1250,320,1810,880])),
                     "Only reviewed study exit and order inspection after the same reward")
            elif reserved == ["tea"]:
                from mumu_daily import period
                tea=load_record(root,"gf2","tea",utcnow())
                last=load(unresolved(root))
                old=tea["before"]
                origin=proof(root,old["guest_proof"]["path"],"gf2",guest.cfg,stamp(old["at"]))
                result=load(contained(root,f"state/guest-steps/{origin['integrity_sha256']}-refreshment-result.json"))
                need(last==seal(last) and result==seal(result) and last["status"]=="captured_unverified"
                     and last["item"]=="tea" and last["probe_sha256"]==result["original_probe"]==origin["integrity_sha256"]
                     and result["item"]=="tea" and expected["identity"]==origin["identity"] and tea["period"]==period("tea",utcnow())
                     and action=="swipe" and len(xy)==5 and 240<=xy[0]<=320 and 760<=xy[1]<=870
                     and 110<=xy[2]<=520 and 600<=xy[3]<=920 and 100<=xy[4]<=1500
                     and expected.get("navigation_anchor"),"Only a bounded joystick motion after the same tea result")
            elif reserved == ["cooking"]:
                from mumu_daily import game_day
                meal=load_record(root,"gf2","cooking",utcnow())
                old=meal["before"]
                origin=proof(root,old["guest_proof"]["path"],"gf2",guest.cfg,stamp(old["at"]))
                key=origin["integrity_sha256"]
                result=load(contained(root,f"state/guest-steps/{key}-refreshment-result.json"))
                used=load(contained(root,f"state/guest-steps/{key}.json"))
                anchor=expected.get("navigation_anchor",{})
                allowed=(([70,65],[20,20,120,110]),([1244,813],[780,460,1360,857]),([1254,1002],[1210,981,1297,1031]))
                if list(xy)==[1820,58]:
                    need(anchor.get("profile")==SMART_CLOSE,"Use the smart menu close control")
                    from daily_vision import Frame
                    for raw in (contained(root,expected["frame"]["path"]).read_bytes(),guest.capture()[1]):
                        menu=Frame(raw,"gf2")
                        menu.reject_prompt()
                        menu.one("智能导航光屏",(466,39,832,113))
                        menu.one("活动层",(663,251,906,369))
                        menu.one("好友",(792,564,959,691))
                    allowed+=(([1820,58],list(FIXED_TEXT[SMART_CLOSE][0])),)
                need(result==seal(result) and used==seal(used) and result["item"]==used["item"]=="cooking"
                     and result["original_probe"]==used["probe_sha256"]==key and expected["identity"]==origin["identity"]
                     and old["day"]==game_day(utcnow()) and action=="tap"
                     and (list(xy),anchor.get("rect")) in allowed,
                     "Only reviewed activity-floor exit and commission navigation after meal effect")
            else:
                need(not reserved, "finish the reserved GF2 item before unscoped navigation")
        source_meta = {}
        source_latch = None
        if reviewed_native or item in ("daily-rewards", "daily-free-box", "commission-rest-rewards"):
            from mumu_daily import game_day
            source_day = game_day(utcnow())
            tag = "source-daily-reward" if item == "daily-rewards" else item
            if material_batch and row.get("lf_original"):
                tag += "-lf-recovery"
            source_latch = contained(root, f"state/guest-steps/gf2-{source_day}-{tag}.json")
            need(not source_latch.exists(), "daily source reward already submitted; review the original receipt")
        if source_claim:
            from gf2_source import prepare_reward
            need(not expected.get("navigation_anchor"), "source claim requires a reviewed full guest frame")
            need(before.get("facts", {}).get("daily_activity_rewards_only") is True,
                 "reserve only the daily activity reward on the reviewed daily-orders page")
            need(before["screens"]["primary"]["sha256"] == expected["frame"]["sha256"],
                 "source reward must use the daily-orders frame reviewed at reservation")
            if before.get("guest_proof"):
                need(before["guest_proof"]["sha256"] == sha(contained(root,receipt).read_bytes()),
                     "use the guest frame bound to this reward reservation")
            need(guest.identity() == expected["identity"], "GF2 guest changed before source preparation")
            submit, source_meta = prepare_reward(guest)
        if reviewed_native:
            from gf2_reward_claim import prepare
            need(not expected.get("navigation_anchor") and before.get("guest_proof", {}).get("sha256") ==
                 sha(contained(root,receipt).read_bytes()) and
                 before["screens"]["primary"]["sha256"] == expected["frame"]["sha256"],
                 "Native action requires the full frame bound to its reservation")
            def check():
                stop(root)
                if item == RELIC_SUPPLY:
                    need(relic_open(utcnow()) and utcnow().astimezone(CN).hour != 4, "Suomi window changed")
                need((activity_end is None or utcnow() < activity_end) and game_day(utcnow()) == source_day and guest.identity() == expected["identity"],
                     "Reserved game day or guest changed")
            check()
            submit, source_meta = prepare(guest,item,before,expected,check)
        current = guest.capture()
        ident, image, current_at, size = current
        anniversary_latch = None
        glyph_box = None
        need(ident == expected["identity"] and size == expected["frame"]["raw_size"],
             "guest state or frame changed; capture and review again")
        anchor = expected.get("navigation_anchor")
        if anchor is not None:
            need(navigation and not item, "pixel anchor is for non-spending navigation only")
            profile = anchor.get("profile","exact")
            if profile != "exact":
                need(action == "tap", "glyph anchor allows only one non-spending navigation tap")
                need(profile not in FIXED_TEXT or tuple(xy) == FIXED_TEXT[profile][1],
                     "text profile only permits its reviewed control")
                raw_path = contained(root,expected["frame"]["path"])
                original = raw_path.read_bytes()
                need(sha(original) == expected["frame"]["sha256"], "reviewed glyph source changed")
                _, reviewed_glyph = checked_png(original,anchor["rect"],profile)
                _, first_glyph = checked_png(image,anchor["rect"],profile)
                need(same_control(profile,reviewed_glyph,first_glyph),
                     "reviewed dark control shifted or changed" if profile == DARK_GLYPH
                     else "reviewed text control shifted or changed")
                time.sleep(0.18)
                identity2,image2,at2,size2 = guest.capture()
                need(identity2 == ident and size2 == size and at2>current_at,
                     "second fresh glyph frame changed guest identity or clock order")
                _, second_glyph = checked_png(image2,anchor["rect"],profile)
                need(same_control(profile,reviewed_glyph,second_glyph) and same_control(profile,first_glyph,second_glyph),
                     "second fresh frame did not confirm the reviewed dark control")
                if profile == ANNIVERSARY_BACK:
                    # One navigation submission per actual guest process/boot;
                    # a newly generated probe cannot mint a fresh submission.
                    session = json.dumps({k: ident[k] for k in ("boot","pid","serial","vm_index")},sort_keys=True)
                    key = hashlib.sha256(session.encode("utf-8")).hexdigest()
                    anniversary_latch = contained(root,"state/guest-steps/gf2-anniversary-"+key+".json")
                    need(not anniversary_latch.exists(), "Anniversary return already submitted in this guest session; inspect the original result")
                glyph_box = tuple(
                    (min(a,b,c) if i<2 else max(a,b,c))
                    for i,(a,b,c) in enumerate(zip(reviewed_glyph["box"],first_glyph["box"],second_glyph["box"])))
            else:
                _, current_digest = checked_png(image,anchor["rect"])
                need(current_digest == anchor["pixel_sha256"],
                     "reviewed navigation anchor changed; capture a new frame")
        elif item == "dispatch-stored-puzzle":
            from daily_vision import Frame
            from gf2_coverage import stored_puzzle
            from mumu_daily import game_day
            storage=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            facts=before["facts"]
            need(action=="tap" and list(xy)==facts.get("confirm_xy")==[1240,820]
                 and storage==expected and before["day"]==game_day(utcnow())
                 and storage["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
                 and facts["selected_method"]=="快速取出调度室储存情报拼图",
                 "Original free storage reservation required")
            original=contained(root,storage["frame"]["path"]).read_bytes()
            need(sha(original)==storage["frame"]["sha256"],"Storage reference changed")
            quote=stored_puzzle(Frame(original,"gf2"))
            need(quote==stored_puzzle(Frame(image,"gf2")) and all(facts.get(k)==v for k,v in quote.items()),
                 "Storage amount, balance or selected option changed")
        elif item == "tea":
            from gf2_tea import check_confirmation
            need(action == "tap", "Tea only accepts a reviewed tap")
            tea_probe = check_confirmation(root, before, expected, image, xy, utcnow())
        elif item == "cooking":
            from mumu_daily import game_day, specific_review
            specific_review(item, "reserve", before, None)
            meal_probe = proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            need(action == "tap" and len(xy)==2 and 1500 <= xy[0] <= 1630 and 990 <= xy[1] <= 1030
                 and list(xy)==before["facts"].get("confirm_xy")
                 and before["day"] == game_day(utcnow()) and not expected.get("navigation_anchor")
                 and not meal_probe.get("navigation_anchor") and meal_probe["identity"] == ident
                 and meal_probe["frame"]["sha256"] == before["screens"]["primary"]["sha256"]
                 and stamp(expected["captured_at"]) >= stamp(meal_probe["captured_at"]),
                 "Need the same reviewed free invitation on the original guest")
            raw = contained(root,meal_probe["frame"]["path"]).read_bytes()
            reviewed_frame = contained(root,expected["frame"]["path"]).read_bytes()
            need(sha(raw)==meal_probe["frame"]["sha256"] and sha(reviewed_frame)==expected["frame"]["sha256"],
                 "Meal evidence changed")
            check_meal_invite(raw,reviewed_frame)
            check_meal_invite(raw,image)
        elif item and item.startswith("dispatch-weekly-"):
            from mumu_daily import game_day, period
            facts=before["facts"]
            weekly=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            need(action=="tap" and list(xy)==facts.get("confirm_xy")==weekly_dispatch_target(item,facts)
                 and weekly["identity"]==expected["identity"]==ident
                 and not weekly.get("navigation_anchor") and not expected.get("navigation_anchor")
                 and weekly["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
                 and before["day"]==game_day(utcnow()) and row["period"]==period(item,utcnow())
                 and stamp(expected["captured_at"])>=stamp(weekly["captured_at"])
                 and 0<=(utcnow()-stamp(before["at"])).total_seconds()<=600,
                 "Review the original weekly dispatch reward")
            raw=contained(root,weekly["frame"]["path"]).read_bytes()
            approved=contained(root,expected["frame"]["path"]).read_bytes()
            need(sha(raw)==weekly["frame"]["sha256"] and sha(approved)==expected["frame"]["sha256"],
                 "Dispatch evidence changed")
            same_weekly_dispatch(raw,approved,facts["tier"])
            same_weekly_dispatch(raw,image,facts["tier"])
        elif item == "breakthrough-sweep":
            from mumu_daily import game_day
            from gf2_study_review import TIERS, check_top_quote, same_breakthrough, sweep_evidence
            sweep=proof(root,before["guest_proof"]["path"],"gf2",guest.cfg,stamp(before["at"]))
            facts=before["facts"]
            need(action=="tap" and list(xy)==facts.get("confirm_xy") and len(xy)==2
                 and not sweep.get("navigation_anchor") and not expected.get("navigation_anchor")
                 and sweep["identity"]==ident and before["day"]==game_day(utcnow())
                 and stamp(expected["captured_at"])>=stamp(sweep["captured_at"])
                 and 0<=(utcnow()-stamp(before["at"])).total_seconds()<=300
                 and sweep["frame"]["sha256"]==before["screens"]["primary"]["sha256"]
                 and sweep_evidence(facts.get("stage"),before["screens"]) and facts.get("cost_per_run")==20
                 and type(facts.get("runs")) is int and 1<=facts["runs"]<=12
                 and facts["cost"]==20*facts["runs"]<=facts["stamina"],
                 "Review highest available tier, exact cost and original sweep reservation")
            raw=contained(root,sweep["frame"]["path"]).read_bytes()
            approved=contained(root,expected["frame"]["path"]).read_bytes()
            need(sha(raw)==sweep["frame"]["sha256"] and sha(approved)==expected["frame"]["sha256"],
                 "Breakthrough proof changed")
            if facts["stage"]==TIERS[1]:
                check_top_quote(root,before,raw)
            same_breakthrough(raw,approved,xy,facts["stage"])
            same_breakthrough(raw,image,xy,facts["stage"])
        elif item == "targeted-study" and sha(image) != expected["frame"]["sha256"]:
            from gf2_study_review import same_confirmation
            original = contained(root, expected["frame"]["path"]).read_bytes()
            need(sha(original) == expected["frame"]["sha256"], "Study proof changed")
            same_confirmation(original, image, xy)
        elif item in ("echo-plan-signin", "rest-room-order"):
            from gf2_prewar import check_row
            original = contained(root, expected["frame"]["path"]).read_bytes()
            need(sha(original) == expected["frame"]["sha256"], "Reward proof changed")
            if item == "rest-room-order":
                check_settled_order(contained(root,rest["frame"]["path"]).read_bytes(), original, image, xy)
            else:
                check_row(original, image, xy)
        elif item == "prewar-signin" and "confirm_xy" in before["facts"]:
            from gf2_prewar import check_before_input
            from mumu_daily import game_day
            need(action == "tap" and list(xy) == before["facts"].get("confirm_xy")
                 and game_day(utcnow()) == before["day"]
                 and before["guest_proof"]["sha256"] == sha(contained(root, receipt).read_bytes()),
                 "Use the exact reserved prewar claim once")
            original = contained(root, expected["frame"]["path"]).read_bytes()
            need(sha(original) == expected["frame"]["sha256"], "Prewar proof changed")
            check_before_input(root, expected, original, image, xy)
        elif item and item in FREE_EVENTS:
            from gf2_calendar import check_event_frame
            reserved_frame = contained(root, event_probe["frame"]["path"]).read_bytes()
            check_event_frame(item, reserved_frame, contained(root, expected["frame"]["path"]).read_bytes(), xy)
            check_event_frame(item, reserved_frame, image, xy)
        elif item == "squad-duty-order":
            reserved_frame = contained(root, duty_order["frame"]["path"]).read_bytes()
            if list(xy)==[1710,864]:
                from daily_vision import Frame
                from gf2_coverage import lower_duty_order
                lower_duty_order(Frame(reserved_frame,"gf2"))
            check_rest_order(reserved_frame, contained(root, expected["frame"]["path"]).read_bytes(), xy, duty=True)
            check_rest_order(reserved_frame, image, xy, duty=True)
        elif item in ("squad-daily-supply","squad-duty-supply"):
            check_first_daily_supply(contained(root, supply["frame"]["path"]).read_bytes(),
                                     contained(root, expected["frame"]["path"]).read_bytes(), image, xy, duty=item=="squad-duty-supply")
        elif item == "squad-duty":
            check_duty_deployment(contained(root, deployment["frame"]["path"]).read_bytes(),
                                  contained(root, expected["frame"]["path"]).read_bytes(), image)
        elif (item and key_format(item) and not material_batch
              and before["facts"].get("activity_scope",{}).get("difficulty")=="挑战模式·上篇"):
            from gf2_challenge import check_start
            check_start(root,before,expected,image,xy,utcnow())
        elif not reviewed_native:
            need(sha(image) == expected["frame"]["sha256"],
                 "guest state or frame changed; capture and review again")
        age = (utcnow()-stamp(expected["captured_at"])).total_seconds()
        need(0 <= age <= TTL,"guest probe expired; capture new evidence")
        if not (source_claim or reviewed_native):
            w,h = size
            n = 2 if action == "tap" else 5
            need(len(xy) == n and all(type(k) is int for k in xy), "invalid raw gesture arguments")
            points = xy[:2] if action == "tap" else xy[:4]
            need(all(0 <= k < (w if i%2==0 else h) for i,k in enumerate(points)),
                 "gesture outside guest frame")
            need(action == "tap" or 100 <= xy[4] <= 3000, "swipe duration outside reviewed bound")
            if anchor is not None:
                x1,y1,x2,y2 = anchor["rect"]
                need(all(x1 <= x < x2 and y1 <= y < y2 for x,y in zip(points[::2],points[1::2])),
                     "gesture must stay inside reviewed navigation anchor")
                if glyph_box is not None:
                    gx1,gy1,gx2,gy2=glyph_box
                    xx,yy=xy[0]-x1,xy[1]-y1
                    need(gx1 <= xx <= gx2 and gy1 <= yy <= gy2,
                         "navigation tap must target the verified visible control bounds")
        # A fresh reading of the same study must never mint another submission key.
        key_probe = original_study if item == "targeted-study" else expected
        if item=="rest-room-order":
            key_probe=rest
        if item == "tea":
            from mumu_daily import period
            need(period("tea", utcnow()) == row["period"], "Tea period changed before submission")
            key_probe = tea_probe
        elif item == "cooking":
            need(game_day(utcnow()) == before["day"], "Cooking day changed before submission")
            key_probe = meal_probe
        elif item == "breakthrough-sweep":
            need(game_day(utcnow()) == before["day"], "Breakthrough day changed before submission")
            key_probe = sweep
        if item == "breakthrough-sweep" and "dot_intent" in before["facts"]:
            from gf2_study_review import verify_dot_sweep
            verify_dot_sweep(root, utcnow(), before)
        if item == "squad-duty":
            key_probe = deployment
        elif item and item.startswith("dispatch-weekly-"):
            need(row["period"]==period(item,utcnow()) and before["day"]==game_day(utcnow()),
                 "Dispatch period changed before submission")
            key_probe = weekly
        elif item in ("squad-daily-supply","squad-duty-supply"):
            key_probe = supply
        elif item == "squad-duty-order":
            key_probe = duty_order
        elif item and item in FREE_EVENTS:
            key_probe = event_probe
        used = contained(root,"state/guest-steps/"+key_probe["integrity_sha256"]+".json")
        used.parent.mkdir(parents=True,exist_ok=True)
        stop(root)
        need(activity_end is None or utcnow() < activity_end, "activity combat window has ended")
        submission = {"status":"reserved_no_replay", "action":action, "game":guest.game,
                      "item":item, "probe_sha256":key_probe["integrity_sha256"],
                      "submitted_at":utcnow().isoformat()}
        if item == "prewar-signin":
            submission["xy"] = list(xy)
            submission["slot"] = before["facts"].get("slot")
        if source_latch is not None and (source_claim or item != "daily-rewards"):
            need(not used.exists(), "this reviewed probe already has a guest submission")
            need(game_day(utcnow()) == source_day, "game day changed before source claim")
            submission["source"] = source_meta
            save(source_latch, submission, exclusive=True)
        if anniversary_latch is not None:
            need(not used.exists(), "this reviewed anniversary probe already has a submission")
            save(anniversary_latch,{**submission,"navigation":"anniversary-return","guest_identity":ident},exclusive=True)
        save(used, submission, exclusive=True)
        save(unresolved(root), submission)
        try:
            need(guest.identity() == ident, "official app changed just before input")
            need(activity_end is None or utcnow() < activity_end, "activity combat window has ended")
            if source_claim or reviewed_native:
                submit()
            else:
                guest.adb("shell","input",action,*(str(i) for i in xy))
            time.sleep(0.5)
            later = guest.capture()
            need(later[0] == ident, "target changed after guest input")
            outcome = record_frame(root,later)
            if anniversary_latch is not None:
                from gf2_anniversary import home_verified
                # One press, then bounded read-only observations. Two home frames
                # with the original guest identity are necessary for success.
                home_probes = [outcome["probe"]] if home_verified(later[1]) else []
                for _ in range(3):
                    if len(home_probes) >= 2:
                        break
                    time.sleep(0.8)
                    follow = guest.capture()
                    need(follow[0] == ident and follow[2] > later[2],
                         "GF2 identity or time changed after anniversary navigation")
                    later = follow
                    outcome = record_frame(root,later)
                    home_probes = [*home_probes,outcome["probe"]] if home_verified(later[1]) else []
                result_path = anniversary_latch.with_name(anniversary_latch.stem+"-result.json")
                verified_home = len(home_probes) >= 2
                result_status = "anniversary_home_verified" if verified_home else "unknown_after_submission"
                # Keep both sequential probes and durable result separate from
                # the shared last-input pointer that subsequent navigation updates.
                result_record = {"status":result_status,"submission_sha256":sha(anniversary_latch.read_bytes()),
                                 "after_probe":outcome["probe"],"home_probes":home_probes}
                save(result_path,result_record,exclusive=True)
                result_ref = rel(root,result_path)
                if not verified_home:
                    save(unresolved(root),{**submission,"status":"unknown_after_submission","after_probe":outcome["probe"],
                                           "anniversary_result":result_ref})
                    return {**outcome,"status":"unknown_after_submission","game_action_performed":True,
                            "do_not_retry":True,"reason":"anniversary return sent; two home frames not verified",
                            "anniversary_result":result_ref}
                save(unresolved(root),{**submission,"status":"captured_unverified","after_probe":outcome["probe"],
                                       "anniversary_home_verified":True,"anniversary_result":result_ref})
                return {**outcome,"status":"anniversary_home_verified","game_action_performed":True,
                        "do_not_retry":True,"anniversary_result":result_ref}
            save(unresolved(root),{**submission,"status":"captured_unverified","after_probe":outcome["probe"]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, Blocked, zlib.error):
            # The durable pre-input latch stays non-replayable even if updating it fails.
            try:
                save(unresolved(root),{**submission,"status":"unknown_after_submission"})
            except OSError:
                pass
            return {"status":"unknown_after_submission", "game_action_performed":None, "do_not_retry":True}
        return {**outcome,"status":"input_sent_effect_unverified","game_action_performed":True}


def frontline_once(root,guest,ref,authorize):
    """Reuse the existing first-row reservation and submission key; no manual points input."""
    from daily_coverage import profile
    from daily_vision import guest_frame
    from gf2_coverage import frontline
    from gf2_calendar import check_open
    from gf2_locked import no_pending
    import mumu_daily as daily
    from runner import game_day
    authorize("gf2")
    need(profile("gf2").get("frontline_claims") is True,"First-row collection not enabled")
    no_pending(root)
    now=utcnow()
    before,screen=guest_frame(root,ref,"gf2",now)
    screen.reject_prompt()
    data=frontline(screen)
    if data["status"]!="claimable":
        return dict(data,game_action_performed=False)
    item=data["item"]
    check_open(item,now)
    identity=before["identity"]
    need(guest.identity()==identity and not daily.review_record(root,"gf2",item,now),
         "Guest changed or original event row already recorded")
    def review(doc,probe,facts):
        return dict(game="gf2",item=item,day=game_day(now),desktop_state="unknown",
            transport="mumu",package=identity["package"],vm_index=identity["vm_index"],serial=identity["serial"],
            maa_version=daily.VERSIONS["gf2"],probe_proof=probe,facts=facts,
            screens={"primary":dict(doc["frame"],captured_at=doc["captured_at"])},
            supervised=True,exact_mumu_instance_reviewed=True,adb_device=True,official_package_reviewed=True,
            decoded_fresh_guest_frame=True,no_unhandled_prompt=True,cross_transport_history_reviewed=True,
            correct_account_home_reviewed=True,expected_foreground_package_reviewed=True)
    facts=dict(event=data["event"],objective=data["objective"],price=0,current_free_reward=True,
               single_reward=True,current_exact_item_eligible=True,points_before=data["points"],
               gain=data["gain"],confirm_xy=[1130,290])
    from gf2_calendar import check_event_frame
    with game_lock(root,"gf2"):
        stop(root)
        live=guest.capture()
        need(live[0]==identity,"Changed guest")
        check_event_frame(item,contained(root,before["frame"]["path"]).read_bytes(),live[1],facts["confirm_xy"])
    daily.mutate(root,"gf2",item,"reserve",review(before,ref,facts),None,utcnow(),authorize=authorize)
    submitted=gesture(root,guest,"tap",ref,facts["confirm_xy"],reviewed=True,
                      navigation=False,item=item,authorize=authorize)
    if submitted["status"]!="input_sent_effect_unverified":
        return submitted
    try:
        time.sleep(2)
        with game_lock(root,"gf2"):
            stop(root)
            after_ref=record_frame(root,guest.capture())["probe"]
        after,picture=guest_frame(root,after_ref,"gf2",utcnow())
        picture.reject_prompt()
        end=frontline(picture)
        need(after["identity"]==identity and end.get("item")!=item and
             end["points"]==data["points"]+data["gain"],"Unchanged row or points mismatch")
        facts.update(reward_observed=True,points_after=end["points"])
        result=daily.mutate(root,"gf2",item,"verify",review(after,after_ref,facts),None,utcnow(),authorize=authorize)
        return dict(result,probe=after_ref,points=end["points"],game_action_performed=True)
    except (RuntimeError, ValueError, KeyError, OSError) as error:
        return dict(submitted,reason=str(error),do_not_retry=True)


def frontline_rows(root,guest,ref,authorize,limit):
    """Each verified return is the only allowed starting page for the next row."""
    from gf2_native import cycle_game_day
    need(type(limit) is int and 1<=limit<=6,"Select up to six earned event rows")
    if limit==1:
        return frontline_once(root,guest,ref,authorize)
    cycle=cycle_game_day()
    claims=[]
    for _ in range(limit):
        try:
            need(cycle_game_day()==cycle,"Check the Frontline reset")
            result=frontline_once(root,guest,ref,authorize)
            if result["status"]=="no_visible_first_claim":
                return dict(result,claims=claims,probe=ref,game_action_performed=bool(claims))
            if result["status"]!="verified":
                return dict(result,claims=claims,do_not_retry=True)
            need(result["probe"]!=ref and result["item"] not in (c["item"] for c in claims),
                 "Unchanged Frontline page or repeated row")
            claims.append(result)
            ref=result["probe"]
        except (RuntimeError,OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            return dict(status="review_required",claims=claims,reason=str(exc),do_not_retry=True,
                        game_action_performed=True if claims else None)
    return dict(status="verified",points=claims[-1]["points"],claims=claims,probe=ref,game_action_performed=True)


def main(argv=None, *, root=ROOT, load_config=config, command=run, authorize=require_execution):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("probe","tap","swipe","ark-friend-step","acknowledge","source-daily-reward","source-free-claim","source-material-sweep","frontline-claim","cancel-echo-choice"))
    p.add_argument("--reviewed-account-and-history",action="store_true")
    p.add_argument("--execute",action="store_true",help="Required for frontline-claim and cancel-echo-choice")
    p.add_argument("--game", choices=(*PACKAGES,"endfield"), required=True)
    p.add_argument("--probe-proof")
    p.add_argument("--reviewed-frame", action="store_true")
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--navigation",action="store_true",help="supervised non-spending navigation only")
    choice.add_argument("--item",help="existing reserved daily item")
    p.add_argument("--xy",type=int,nargs="+")
    p.add_argument("--anchor",type=int,nargs=4,metavar=("X1","Y1","X2","Y2"),
                   help="probe an area for reviewed non-spending navigation only")
    p.add_argument("--anchor-profile",choices=("exact",DARK_GLYPH,*FIXED_TEXT),default="exact",
                   help="optional isolated dark control for a non-spending navigation tap")
    p.add_argument("--reason")
    p.add_argument("--friend-stage",choices=("friends","list","visit"))
    p.add_argument("--max-rows",type=int,choices=range(1,7),help="Frontline only, one row by default")
    a=p.parse_args(argv)
    try:
        need(a.game in PACKAGES,"Endfield PC is not a MuMu guest; no ADB route enabled")
        root=Path(root).resolve()
        stop(root)
        guest=Guest(root,a.game,load_config(a.game),command=command)
        need(not a.friend_stage or a.action == "ark-friend-step", "Friend stage requires ark-friend-step")
        need(a.max_rows is None or a.action=="frontline-claim","Row limit is for Frontline only")
        need(a.action in ("frontline-claim","cancel-echo-choice") or not (a.execute or a.reviewed_account_and_history),
             "Unexpected command flags")
        if a.action=="cancel-echo-choice":
            need(a.execute and a.game=="gf2" and a.probe_proof and a.reviewed_frame
                 and not (a.item or a.navigation or a.xy or a.reason or a.anchor or a.reviewed_account_and_history)
                 and a.anchor_profile=="exact","Use a fresh reviewed Echo choice probe only")
            from gf2_recovery import cancel_echo
            result=cancel_echo(root,guest,a.probe_proof,authorize)
        elif a.action=="frontline-claim":
            need(a.execute and a.game=="gf2" and a.probe_proof and a.reviewed_frame and a.reviewed_account_and_history
                 and not (a.item or a.navigation or a.xy or a.reason or a.anchor) and a.anchor_profile=="exact",
                 "Review account, history, and the entire Frontline page before claiming its first row")
            result=frontline_rows(root,guest,a.probe_proof,authorize,a.max_rows or 1)
        elif a.action == "probe":
            need(not (a.probe_proof or a.reviewed_frame or a.navigation or a.item or a.xy or a.reason),
                 "probe never accepts input arguments")
            need(a.anchor_profile=="exact" or (a.game=="gf2" and a.anchor),
                 "dark-glyph needs an explicit GF2 navigation anchor")
            result={**record_frame(root,guest.capture(),a.anchor,a.anchor_profile),"status":"guest_frame_ready_not_game_verification",
                    "game_action_performed":False}
        elif a.action == "ark-friend-step":
            need(a.game == "arknights" and a.probe_proof and a.reviewed_frame
                 and a.item == "friend-visit" and a.anchor_profile == "exact"
                 and not (a.xy or a.navigation or a.anchor or a.reason),
                 "Use the full reviewed Arknights friend-visit probe only")
            from ark_friend_navigation import checked_step
            result = checked_step(guest, a.probe_proof, authorize, expected=a.friend_stage)
        elif a.action == "acknowledge":
            need(a.probe_proof and a.anchor_profile=="exact" and not (a.xy or a.item or a.navigation or a.anchor),
                 "acknowledgment takes a fresh probe and reason, never input")
            result=acknowledge(root,guest,a.probe_proof,a.reason,a.reviewed_frame,authorize)
        else:
            need(a.probe_proof and (a.xy or a.action in {"source-daily-reward","source-free-claim","source-material-sweep"}) and a.anchor_profile=="exact"
                 and not (a.reason or a.anchor), "gesture requires a reviewed probe and an input target")
            result=gesture(root,guest,a.action,a.probe_proof,a.xy,reviewed=a.reviewed_frame,
                           navigation=a.navigation,item=a.item,authorize=authorize)
        print(json.dumps(result,ensure_ascii=False))
        return 3 if (result.get("status") in ("unknown_after_submission", "navigation_review_required")
                     or a.action=="frontline-claim" and result.get("status") in ("input_sent_effect_unverified","review_required")) else 0
    except (Blocked, OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError, ImportError, subprocess.SubprocessError, zlib.error) as exc:
        print(json.dumps({"status":"blocked","reason":str(exc),"game_action_performed":False},ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
