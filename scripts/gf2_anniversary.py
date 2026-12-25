"""Exact CN anniversary overview exit; only public UI foreground signatures.

No screenshot, account, UID or session data is embedded. Calibration: three
independent 1920x1080 frames of the Dec 2026 "星眷豪礼 命定之约" overview.
Other pages and future changed layouts intentionally fail closed.
"""
import base64
import io
import zlib

from supervised_evidence import need

RECT = (30, 28, 110, 102)
POINT = (70, 65)
PROFILE = "gf2-anniversary-back"
# Bright neutral foreground tiles from title, three activity captions and
# non-auto-popup label. These are text shapes, not cropped game images.
LABELS = (
    ((200, 56, 708, 122), "eJxdj7FKw1AYRr8kYhyCcSwYiL6B4JKp9xF8hUBnwU0H6a106OIjCHmILk5yS8Gxs+ByQ6F1kd7QoX9JvJ/F0TOeMx3gP2V4hUtYlDjDBRhPl5wXEBTITDHinFvWGXzNOCk7w4aN7k7Nujl4oaXTooax47kR7ZXTHSV9jT6418jYE+UV1SJAv1OY3CSS++qn2uBRGdhgcOwrVn6t8Zav4gdzPx4Ybtiq6DPZTlI3nXHMWn+9PN2+t3VUmBFnFH23MLtlKoEr3aHKrtC23fObw76wUf46y23yzJVOc6B3YnEUI/xbDX8Bb0+C6A=="),
    ((1190, 418, 1432, 470), "eJxjYMAKBApmVKic5zowf3/9/39/mf/8Ln9/f399A5Cz9/d3/g/v7++t//2OMe3P7+/59+0PzKu/tuXvZ/aKsnPndtf/Z2hlm5nZriEHAO+3Kpw="),
    ((313, 850, 470, 901), "eJxjYAADBUaGf39/f2cCEfwqfx5/5P8CYrX8/PmdvS/282f2Y1OB3AdffhzhBgBg9BxF"),
    ((1500, 847, 1665, 904), "eJxjYICBhnoFFwumf3+NF3L9+M5xRP/B/f216xvK/7vsAAoKP+SS+Hb+KFDQWPhug+MJBwVmAGSfGJc="),
    ((104, 988, 269, 1030), "eJxjYICBhvnzmWVZOZwSNogYcAje+PRQjSWJv3HSFC5OoGDXFxGFH47MANrtC9g="),
)
ARROW = "eJxjYBgKgBnGaMDCesAIZ8E1FMBZFnCWDZzFB2exw42Dsw5gMe4DXuPk4Cx+LMYh3InFxQhZhFMQpiCZjLC3AourEG4+gMVHSAbaYXE+NgOxuRAR4gzMANr1E0w="
# Coarse non-identifying average colour of the central illustration. A modal
# that leaves the header/arrow visible must not pass by matching text alone.
ART_BOX = (240, 260, 1750, 845)
ART_SIZE = (12, 5)
ART = base64.b64decode("OTNJUVBhMCNNJyBKHxtRGBQiGBQhUU1ai4KGpaWzg4OZqImWIyA1Qj1OqoqLvpCIUTxoKid4HBo2OjNHWVd9NzVZQyUvORwoOTdAXVNY5LWtzJqSekpKKiN6LiR2GRQmGhMiGhQjGxIfIRgjPz1Ds5OB3bKjzY2Dm2NVUi9EQhtTFw8dFg0cFg0cFw8iOi84JiQsjm9Vuo5rrH9gpntaWD4/PBIsFg4cFg0cHRUjJSJZcW2a")

ART_VARIANT = base64.b64decode("OTNJUVBhJB1JKiFNHxtRGBQiGBQhUU1ai4KGpaWzg4OZqImWIyA1PztNqYmKvI6IUTxoMit4HBo2OjNHWVd9NzVZQyUwOh4vOTdAYVZa5Lauy5qSe0pKRzd/LiR2GRQmGhMiGhQjGxMhIRkpPz1DuJaD3bKkzIyDnGRWXjZJQxxTFw8dFg0cFg0cFw8iOi85JiQsjm9VuY1rq31epXpZVjw+PBIsFg4cFg0cHRUjJSJZcW2a")


def unpack(value):
    return int.from_bytes(zlib.decompress(base64.b64decode(value)), "little")


def bright_indices(image):
    raw = image.tobytes()
    return {i // 3 for i in range(0, len(raw), 3)
            if min(raw[i:i+3]) >= 194 and max(raw[i:i+3]) - min(raw[i:i+3]) <= 30}


def tiles(image):
    w, h = image.size
    cols = (w + 3) // 4
    counts = [0] * (cols * ((h + 3) // 4))
    for i in bright_indices(image):
        counts[(i // w // 4) * cols + (i % w // 4)] += 1
    return sum(1 << i for i, n in enumerate(counts) if n >= 3)


def matches(actual, expected, percentage):
    return (actual & expected).bit_count() * 100 >= (actual | expected).bit_count() * percentage


def overview_shape(raw):
    """Match every reviewed label, centre art and isolated exact arrow."""
    from PIL import Image
    from mumu_guest import pixel_mask_digest
    with Image.open(io.BytesIO(raw)) as frame:
        need(frame.size == (1920, 1080), "Unexpected GF2 anniversary layout")
        image = frame.convert("RGB")
    for box, pattern in LABELS:
        need(matches(tiles(image.crop(box)), unpack(pattern), 98),
             "Anniversary overview identity missing, obscured or changed")
    art = image.crop(ART_BOX).resize(ART_SIZE, Image.Resampling.BOX).tobytes()
    deltas = [[abs(a-b) for a, b in zip(art, ref)] for ref in (ART, ART_VARIANT)]
    need(len(art) == len(ART) and any(max(d) <= 25 and sum(d) <= 5 * len(ART) for d in deltas),
         "Anniversary overview illustration changed or covered by a modal")
    crop = image.crop(RECT)
    core = bright_indices(crop)
    need(matches(sum(1 << i for i in core), unpack(ARROW), 96),
         "Anniversary return arrow missing or obscured")
    w = crop.width
    xs, ys = [i % w for i in core], [i // w for i in core]
    return {"pixels": core, "box": (min(xs), min(ys), max(xs), max(ys)),
            "center": (sum(xs)/len(xs), sum(ys)/len(ys)), "digest": pixel_mask_digest(core)}


def home_verified(raw):
    """Two independently calibrated labels on the unobstructed home page."""
    from mumu_guest import checked_png, COMMISSION_RECT, COMMISSION_TEXT, ACTIVITY_RECT, ACTIVITY_TEXT
    from supervised_evidence import Blocked
    try:
        checked_png(raw, COMMISSION_RECT, COMMISSION_TEXT)
        checked_png(raw, ACTIVITY_RECT, ACTIVITY_TEXT)
    except Blocked:
        return False
    # No success based only on absence of the anniversary page.
    return True
