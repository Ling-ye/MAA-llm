"""Offline CN screenshot readers shared by daily checks. No controller or MAA imports."""
from dataclasses import dataclass
import io
import re
import unicodedata

from supervised_evidence import need, sha


@dataclass(frozen=True)
class Label:
    text: str
    score: float
    box: tuple

    @property
    def center(self):
        l, t, r, b = self.box
        return ((l+r)//2, (t+b)//2)


def engine():
    from endfield_cloud_vision import engine as local_ocr
    return local_ocr()


def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


class Frame:
    """OCR and template coordinates are in the upstream 1280x720 reference space."""
    def __init__(self, raw, game, *, native_gf2=False):
        from PIL import Image
        need(game in ("arknights", "gf2", "endfield") and 0 < len(raw) <= 24*1024**2, "Unsupported capture")
        need(not native_gf2 or game=="gf2","Wrong native evidence type")
        size = (1280,720) if game == "endfield" or native_gf2 else (1920,1080)
        with Image.open(io.BytesIO(raw)) as f:
            need(f.format == "PNG" and f.size == size, "Unexpected controller layout")
            self.image = f.convert("RGB").resize((1280,720))
        self.digest = sha(raw)
        self.game = game
        self._labels = None

    @property
    def labels(self):
        if self._labels is None:
            import numpy as np
            result, _ = engine()(np.asarray(self.image)[:,:,::-1].copy())
            self._labels = []
            for quad, text, score in result or ():
                x, y = zip(*quad)
                bounds = (int(min(x)), int(min(y)), int(max(x)), int(max(y)))
                self._labels.append(Label(normalized(text), float(score), bounds))
        return self._labels

    def find(self, pattern, box=(0,0,1280,720), threshold=.90):
        x, y, r, b = box
        return [h for h in self.labels if h.score >= threshold and re.fullmatch(pattern, h.text)
                and x <= h.center[0] < r and y <= h.center[1] < b]

    def one(self, pattern, *args, **kwargs):
        hits = self.find(pattern, *args, **kwargs)
        need(len(hits)==1, f"Expected one matching label for {pattern}, found {len(hits)}")
        return hits[0]

    def read(self, box, pattern, scales=(3,4), threshold=.90):
        import numpy as np
        from PIL import ImageOps
        crop = self.image.crop(box).convert("L")
        if np.asarray(crop).mean() < 128:
            crop = ImageOps.invert(crop)
        crops = [np.asarray(crop.resize((crop.width*s,crop.height*s)).convert("RGB")) for s in scales]
        rows, _ = engine().text_rec(crops)
        values = [normalized(t) for t,p in rows if p >= threshold]
        need(len(values)==len(scales) and len(set(values))==1 and re.fullmatch(pattern, values[0]),
             f"Uncertain or inconsistent reading in {box}")
        return values[0]

    def green_tick(self, x, y, radius=17):
        """Check the white checkmark on a filled green status disk, not a green item icon."""
        import numpy as np
        p = np.asarray(self.image.crop((x-radius,y-radius,x+radius,y+radius)), dtype=int)
        r,g,b = p.transpose(2,0,1)
        green = (g>115) & (g-r>45) & (g-b>15)
        white = p.min(axis=2)>205
        return bool(green.mean()>.24 and .025 < white.mean()<.27)

    def reject_prompt(self):
        need(not self.find(r".*(购买确认|确认购买|补充理智|恢复理智|使用至纯源石|补充情报|消耗坍塌晶条|网络异常|重新连接|账号登录|其他设备登录|库存已满|资源不足|确认兑换).*",
                           threshold=.78), "Unreviewed prompt or resource operation")


def read_pair(value, limit=None):
    a,b = map(int,value.split("/"))
    need(0 <= a <= b and b > 0 and (limit is None or b == limit), "Inconsistent counter")
    return [a,b]


def guest_frame(root, ref, game, now, *, archive=False):
    from mumu_guest import load, proof
    from mumu_daily import binding
    from supervised_evidence import contained, stamp
    path = contained(root,ref)
    need(path.is_relative_to(contained(root,"evidence/guest")) and path.suffix==".json"
         and path.stat().st_size<=65536, "Expected original guest receipt")
    at = stamp(load(path)["captured_at"]) if archive else now
    doc = proof(root,ref,game,binding(game),at)
    need("navigation_anchor" not in doc and at <= now, "Full current or historical frame required")
    frame = Frame(contained(root,doc["frame"]["path"]).read_bytes(),game)
    need(frame.digest==doc["frame"]["sha256"], "Frame changed while reading")
    return doc,frame
