"""Install or verify the public visual resources for cloud Kibo exploration."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import quote
import urllib.request

from azur_map import SCENES, MARKERS, NAV, SOURCES, kibo_markers, read_markers
from project_paths import PROJECT


RAW = "https://raw.githubusercontent.com"
AZUR = f"{RAW}/1848639272/AzurAssistant/24b5cc959ae145394c570b129cc7c80718c805af/AzurAssistant/assets/navigation"
OK_AP = (
    f"{RAW}/longer-sausage/ok-ap/bc316aa3710de67d1e42ead0236663b03903a45b/ok_templates"
)
TEMPLATES = SOURCES / "ok-ap/ok_templates"


def install_missing(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_bytes(data)
        try:
            os.link(temp_path, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"Resource changed during installation: {path.name}")
    finally:
        temp_path.unlink()


def asset(folder, name, url, digest, download, *, referer=None):
    path = folder / name

    def verify(data):
        normalized = data.replace(b"\r\n", b"\n") if path.suffix == ".json" else data
        if hashlib.sha256(normalized).hexdigest() != digest:
            raise ValueError(f"Resource hash mismatch: {name}")

    if path.is_file():
        verify(path.read_bytes())
        return
    if not download:
        raise FileNotFoundError(
            f"Missing {name}. Use --download to prepare the assets."
        )
    request = urllib.request.Request(url, headers={"Referer": referer, "User-Agent": "Mozilla/5.0"}) if referer else url
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    verify(data)
    install_missing(path, data)


def prepare(download):
    route_name = "夏露露村测试.json"
    asset(NAV.parent / "routes", route_name,
          AZUR.rsplit("/", 1)[0] + "/routes/" + quote(route_name),
          "ac650c531b609b16944440bb0444a2a8d470c6fd72be10e58882a70ce0de1a82", download)
    static = {
        "maps.json": "081c17cd60d9d4c7bf1d5b25be4e2c3f3e87b4601d70a4a9dde70286ccd34a37",
        "map-node-icon.png": "a439498304f3478b0a6d39640bd374a6cdc5c81cf26b73af0199c0aae0897827",
        "adventure-title.png": "5c9b113e5fa08179d71b4b889783bf466ad38f296a9c6146f75cea1bead9bae8",
        "map-player-arrow.png": "bbcab9194a5a552a3c6f59a6469d8ef0fe369bfc5133d9d6015ff9582b3440fe",
        "teleport-icon.png": "c2ba2932fd64089475002969ddea0af2ef6eaf27e3f2fe356f6e302585555616",
        "map-sun-tower-icon.png": "761a97e980d93a237a071254b895890986300797e38f50cc5eed05331692f2df",
    }
    for name, sha in static.items():
        asset(NAV, name, f"{AZUR}/{name}", sha, download)
    maps = json.loads((NAV / "maps.json").read_text("utf-8-sig"))["Maps"]
    for row in maps:
        asset(
            NAV,
            row["FeatureFile"],
            f"{AZUR}/{row['FeatureFile']}",
            row["FeatureSha256"].lower(),
            download,
        )
    asset(
        TEMPLATES,
        "coco_annotations.json",
        f"{OK_AP}/coco_annotations.json",
        "0be368bcc8004860ffa50616db297f3e7d20342a129bf927f4b1b012e7dc2191",
        download,
    )
    asset(
        TEMPLATES,
        "screenshot_20260925_123947.png",
        f"{OK_AP}/screenshot_20260925_123947.png",
        "d9b20294f433ea44c0514f5dfb91c298b960671971405e63d5043dd70cedfaa2",
        download,
    )
    counts = {}
    glyphs = json.loads(
        (PROJECT / "policies/azur-elements.json").read_text("utf-8-sig")
    )
    for element, row in glyphs.items():
        asset(
            MARKERS / "elements", f"{element}.png", row["url"], row["sha256"], download
        )
    icon = "tex_icon_mapnode_qibo.webp"
    asset(
        MARKERS,
        icon,
        f"https://ap-map.csxylic.com/icons/individual/{icon}",
        "4f513321435a2c4b6d7fcbbf74fe245e464e4f50a87afe3d20f7d61b4061a669",
        download,
    )
    for map_id, scene in SCENES.items():
        file = MARKERS / f"markers_{scene}.json"
        if not file.exists() and download:
            url = f"https://ap-map.csxylic.com/data/{file.name}"
            with urllib.request.urlopen(url, timeout=45) as response:
                data = response.read()
            kibo_markers(json.loads(data), map_id)
            install_missing(file, data)
        counts[map_id] = len(read_markers(MARKERS, map_id))
    return {"checked_maps": len(maps), "candidate_counts": counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--download", action="store_true", help="download missing assets into tools/"
    )
    try:
        print(json.dumps(prepare(parser.parse_args().download), ensure_ascii=False))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
