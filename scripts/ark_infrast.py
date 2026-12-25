"""Pinned MAA collection and LMD order nodes without another shift."""
import hashlib
import json
from io import BytesIO
from pathlib import Path


FOLLOWUPS = {"infrast-collect": "InfrastNotification", "infrast-drones": "DroneAssistTrade"}

# Source and install resources from the pinned CN v6.22.0 build.
TASKS_SHA = "6bea94f51815d48b3f9e05f54109fd6e06690a79d759fecd9beb15078d45ae9f"
ENTRY_SHA = "ab56070dcca5b76fb5ff5fd9a7255b7876c7f9a2b9199cf0f0005d1ff4eca69d"


def base_entry_resource(maa_dir, directory):
    """Keep the stock entry and a narrow OCR fallback. Never open UI settings."""
    root = Path(maa_dir) / "resource"
    if (root / "tasks.json").exists():
        raise RuntimeError("Legacy MAA task override")
    pinned_bytes(root / "tasks/tasks.json", TASKS_SHA)
    pinned_bytes(root / "tasks/UiTheme/Infrast.json", ENTRY_SHA)
    overlay = Path(directory) / "base-navigation"
    overlay.mkdir(exist_ok=False)
    tasks = overlay / "resource/tasks"
    tasks.mkdir(parents=True)
    # InfrastBegin runs again after each facility, even when started on the overview.
    nodes = {
        "Infrast-Entry": {"next": ["InfrastDefault", "ReviewedBaseLabel"], "onErrorNext": []},
        "ReviewedBaseLabel": {
            "algorithm": "OcrDetect", "text": ["基建", "BASE"], "fullMatch": True,
            "roi": [960, 595, 183, 92], "action": "ClickSelf", "postDelay": 5000,
            "maxTimes": 1, "next": [], "onErrorNext": [],
        },
    }
    (tasks / "base-entry.json").write_text(json.dumps(nodes,ensure_ascii=False),encoding="utf-8")
    return overlay

MARKERS = {
    "money": ("Product/InfrastTradeMoneyFlag", (900, 500, 1280, 720),
              "75156e65eac44ed5fcd8f03e758ac579ca88746379adec75e9e9ea19c89088cb"),
    "assist": ("Drone/DroneAssistTrade", (250, 430, 710, 550),
               "f8fc8537b225c3076d54de99e47d3a1f74f2e97a653bcf9dcee09ce46c9d5c93"),
    "notice": ("Notification/InfrastNotification", (1100, 0, 1280, 300),
               "1d41dc2f6acff51df647653eb3af592900e366df39c613c51b11394f27d5fcbf"),
}


def pinned_bytes(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise RuntimeError("Unexpected MAA v6.22.0 resource: " + path.name)
    return raw


def match(frame, template, roi):
    """Locate a static control in the native ROI, then compare full-size RGB."""
    from PIL import Image, ImageChops
    region = frame.crop(roi)
    w, h = template.size

    def shrink(image):
        return image.resize((image.width // 4, image.height // 4), Image.Resampling.BOX)

    def error(image, target, x, y):
        patch = image.crop((x, y, x + target.width, y + target.height))
        diff = ImageChops.difference(patch, target)
        return max(diff.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)))

    small, ref = shrink(region), shrink(template)
    _, cx, cy = min((error(small, ref, x, y), x*4, y*4)
                    for y in range(small.height - ref.height + 1)
                    for x in range(small.width - ref.width + 1))
    score, x, y = min((error(region, template, x, y), x, y)
                      for y in range(max(0, cy-5), min(region.height-h, cy+5)+1)
                      for x in range(max(0, cx-5), min(region.width-w, cx+5)+1))
    if score > 22:
        raise RuntimeError("Expected base control missing or obscured")
    return x + roi[0], y + roi[1]


def check_page(maa_dir, stage, reviewed, live):
    from PIL import Image
    root = Path(maa_dir) / "resource"
    if (root / "tasks.json").exists():
        raise RuntimeError("Legacy MAA task override")
    pinned_bytes(root / "tasks/tasks.json", TASKS_SHA)
    keys = {"infrast-drones": ("money", "assist"), "infrast-collect": ("notice",)}[stage]
    frames = []
    for raw in (reviewed, live):
        with Image.open(BytesIO(raw)) as im:
            if im.size != (1920, 1080):
                raise RuntimeError("Unexpected MuMu layout")
            frames.append(im.convert("RGB").resize((1280, 720), Image.Resampling.BOX))
    for key in keys:
        name, roi, digest = MARKERS[key]
        raw = pinned_bytes(root / "template/InfrastPic" / (name + ".png"), digest)
        template = Image.open(BytesIO(raw)).convert("RGB")
        old, new = (match(frame, template, roi) for frame in frames)
        if max(abs(a-b) for a,b in zip(old,new)) > 2:
            raise RuntimeError("Base control moved during review")
