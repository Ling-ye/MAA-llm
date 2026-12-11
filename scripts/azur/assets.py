"""Load only the upstream UI resources used by the cloud daily stages."""
import json
from functools import cache
from pathlib import Path
import os
import importlib.util
import sys

from prepare_azur_assets import RAW, asset
from project_paths import PROJECT

AA_REV = "13eab8787901034416d2f90be434021624b832a6"
OK_REV = "10da24a4fef70eb3fb0861b6f414064fdec557db"
MANIFESTS = {
    "battle-pass/recognition.json": "205325d5a9ca6431b0452d5dd5d5059b4e5bf1c274fb114ea6595ad6f903cbf9",
    "shop/recognition.json": "4181d4ab1a8b4ce137e46349a12dcfd9902c70262bbf7a4c10ff72fe8e2b1e82",
    "daily/recognition.json": "643a984820826f473df50c4b94ad6e5b34ae7b6a042aae29cc269c4a317aec6d",
    "activity/recognition.json": "72bfa747626141cb131cf8e65222824d0e339e931a2b35b00863f2255610b056",
    "activity/layout.json": "1c04be4fc34109ee4212b056bb9922b94b7182dfe279c34c2d592017da97121b",
}
HOME = {
    "home_building_claim_1920x1080_374_725.png": "c9182062e0f9e573a82d47053d45e1bb89cda6e7feca0dbf0aa49f70f67b2f5f",
    "home_ranch_claim_1920x1080_1657_867.png": "781d841685a3c48938578f3b8afc97e639dc7c2d4a597fef2d22a61978d4cc8b",
    "home_kibo_manage_1920x1080_1776_943.png": "55f35caebf42c91a2461b6375e80a93db805e01bf1a7a9c3706da3112d4fa49f",
    "home_claim_cross_1920x1080_1843_252.png": "97946bafe5b3c5dfc7771b655b5435e8b26d3dda1302298408b57ee50762aed2",
}
OK_FILES = {
    "src/image/team_portraits.py": "1d5a2ec83d5041c4b5bab6aefd38eacf9f9511d84b1e4cc8e8d4afa48598d68d",
    "src/image/jenga_detector.py": "b8ef470e3e49cd078f4696f1f5f70923ada52b90151abd410c5ff547ae98201c",
    "assets/jenga/controls.png": "cdf611f126ae249d13005c5e4aea4896005b174d33e15fdf325db5d3a5c7f229",
    "assets/jenga/controls_right.png": "81b0ec5195c16ea63e55c2cc59de4418da5ffba8715b15a032078e7150c6672b",
    "assets/jenga/counter_divider.png": "a483faacd5b83d338f07dcd61523a96a6227fdd66becb0a893356e5118ed7606",
}


def ok_file(name, download=False):
    path = directory("ok-ap") / name
    asset(path.parent, path.name, f"{RAW}/longer-sausage/ok-ap/{OK_REV}/{name}", OK_FILES[name], download)
    return path


@cache
def ok_module(name):
    path = ok_file("src/image/" + name + ".py")
    spec = importlib.util.spec_from_file_location("azur._okap_"+name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def directory(project):
    return Path(os.environ.get("AZUR_SOURCES", PROJECT / "tools/sources")) / project


def aa_dir():
    return directory("AzurAssistant") / "AzurAssistant/assets"


def ok_dir():
    return directory("ok-ap") / "assets/templates"


def prepare(download=False):
    from azur_map import MARKERS
    for seed, digest in SEED_ART.values():
        asset(MARKERS, seed, f"https://promilia.wiki/media/catalog-thumbs/{digest}.webp", digest, download)
    egg = "tex_icon_mapnode_kiboegg.webp"
    asset(MARKERS, egg, f"https://ap-map.csxylic.com/icons/individual/{egg}",
          "2cec502557172fbc3cf6eb5b03673220db3ee1bfbe95d8fc32c011406c64d219", download,
          referer="https://ap-map.csxylic.com/")
    base = f"{RAW}/1848639272/AzurAssistant/{AA_REV}/AzurAssistant/assets"
    checked = 0
    for name, digest in MANIFESTS.items():
        path = aa_dir() / name
        asset(path.parent, path.name, f"{base}/{name}", digest, download)
        if path.name == "recognition.json":
            for row in json.loads(path.read_text("utf-8-sig"))["Templates"].values():
                filename = row["File"]
                asset(path.parent, filename, f"{base}/{path.parent.name}/{filename}",
                      row["Sha256"].lower(), download)
                checked += 1
    for filename, digest in HOME.items():
        asset(ok_dir(), filename, f"{RAW}/longer-sausage/ok-ap/{OK_REV}/assets/templates/{filename}",
              digest, download)
    for name in OK_FILES:
        ok_file(name, download)
    return {"checked_templates": checked + len(HOME) + sum(k.endswith(".png") for k in OK_FILES) + len(SEED_ART) + 1,
            "AzurAssistant": AA_REV, "ok-ap": OK_REV}


# Cloud client item catalogue: 310902, 310901, 310001. Wheat grades share the artwork.
SEED_ART = {
    "云棉": ("seed12.webp", "62bc22b563bd282dbc1b3547ea90d762481727b7d2051b77f5c41a0ef7a31097"),
    "月麻": ("seed11.webp", "6a69d728e046326a5de5a6870a095ad439732b33710985dd56fd0e8183986fab"),
    "金麦": ("seed01.webp", "69d0e6797b626ad0a2b0ab8aaa9f5d169477f88a4a439532cebf321e806d89ed"),
}


@cache
def manifest(group):
    return json.loads((aa_dir() / group / "recognition.json").read_text("utf-8-sig"))["Templates"]


def point(frame, group, key, roi=None):
    from azp.ocr_engine import match_template

    if group == "ok-ap":
        filename = next(f for f in HOME if f.startswith(key + "_1920"))
        path = ok_dir() / filename
        x, y = map(int, path.stem.split("_")[-2:])
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        box = (x - 18, y - 18, x + w + 18, y + h + 18)
        threshold = 0.85
    else:
        row = manifest(group)[key]
        path = aa_dir() / group / row["File"]
        search = row["Search"]
        x, y, w, h = (search[k] for k in ("X", "Y", "Width", "Height"))
        box = (x, y, x+w, y+h)
        threshold = row["Threshold"]
    template = str(path)
    if group != "ok-ap" and row.get("Channel") == "RedMinusBlue":
        from PIL import Image, ImageChops
        import numpy as np
        # The weekly open-chest artwork separates from the tinted panel in
        # this channel. Keep the threshold from the same template manifest.
        def channel(image):
            rgb = image.convert("RGB")
            return ImageChops.subtract(rgb.getchannel("R"), rgb.getchannel("B")).convert("RGB")
        with Image.open(path) as source:
            template = np.asarray(channel(source))
        frame = channel(frame)
    hits = match_template(frame, template, roi=roi or box, threshold=threshold, max_results=2)
    return (hits[0]["x"], hits[0]["y"]) if len(hits) == 1 else None
