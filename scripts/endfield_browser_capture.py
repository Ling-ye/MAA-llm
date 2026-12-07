"""Read-only screenshot probe for an already-open official Endfield browser tab."""
import argparse
import base64
from contextlib import suppress
import json
import math
import os
from pathlib import Path
import struct
import sys
from urllib.parse import urlsplit


GEOMETRY = """() => {
    const visible = (el) => {
        const r = el.getBoundingClientRect(), s = getComputedStyle(el);
        return r.width > 0 && r.height > 0 && s.visibility === 'visible' &&
            s.display !== 'none' && Number(s.opacity) > 0;
    };
    const known = document.getElementById('WelinkGameVideo');
    const el = known && known.matches('video,canvas') ? known : null;
    let surface = null;
    if (el && visible(el)) {
        const r = el.getBoundingClientRect();
        const w = el.matches('video') ? el.videoWidth : el.width;
        const h = el.matches('video') ? el.videoHeight : el.height;
        if (w > 0 && h > 0)
            surface = {x: r.left, y: r.top, w: r.width, h: r.height};
    }
    return {url: location.href, width: innerWidth, height: innerHeight,
            scrollX, scrollY, zoom: visualViewport?.scale ?? 1,
            dpr: devicePixelRatio, surface};
}"""


def is_official(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.netloc == "endfield.hypergryph.com"
                and parts.path in ("/cloud", "/cloud/"))
    except (TypeError, ValueError):
        return False


def selected_page(contexts):
    pages = [page for context in contexts for page in context.pages if is_official(page.url)]
    if len(pages) != 1:
        raise ValueError("Expected exactly one official Endfield cloud tab.")
    return pages[0]


def capture_params(state):
    if not is_official(state["url"]):
        raise ValueError("Endfield tab navigated away.")
    params = {"format": "png", "fromSurface": True, "captureBeyondViewport": False}
    surface = state["surface"]
    if surface is None:
        return params, None
    x, y, w, h = (surface[k] for k in ("x", "y", "w", "h"))
    vw, vh, sx, sy, zoom = (state[k] for k in ("width", "height", "scrollX", "scrollY", "zoom"))
    if (not all(math.isfinite(v) for v in (x, y, w, h, vw, vh, sx, sy, zoom))
            or zoom != 1 or min(x, y) < 0 or min(w, h) <= 0 or x+w > vw or y+h > vh):
        raise ValueError("Game surface is not wholly inside an unzoomed viewport; use --page.")
    # CDP clip uses page coordinates. Report the unscrolled viewport rectangle separately.
    params["clip"] = {"x": x+sx, "y": y+sy, "width": w, "height": h, "scale": 1}
    return params, [x, y, w, h]


def grab(page, *, entire_page=False):
    before = page.evaluate(GEOMETRY)
    params, rect = capture_params(dict(before, surface=None) if entire_page else before)
    cdp = page.context.new_cdp_session(page)
    try:
        result = cdp.send("Page.captureScreenshot", params)
    finally:
        with suppress(Exception):
            cdp.detach()
    if page.evaluate(GEOMETRY) != before:
        raise ValueError("Page or game surface changed during capture; no image saved.")
    png = base64.b64decode(result["data"], validate=True)
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise ValueError("Chrome did not return a PNG.")
    return png, {"mode": "game_surface" if rect else "viewport",
                 "size": list(struct.unpack(">II", png[16:24])),
                 "video_css_rect": rect, "game_input": False}


def run(port, output, *, entire_page=False):
    if not 1 <= port <= 65535:
        raise ValueError("CDP port must be in 1..65535.")
    if output.exists():
        raise FileExistsError(output)
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError("Install Playwright in the optional browser-capture environment.") from exc
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=8000)
            png, result = grab(selected_page(browser.contexts), entire_page=entire_page)
    except Error as exc:
        raise RuntimeError("Chrome connection or screenshot failed.") from exc
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(png)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int, help="localhost CDP port of dedicated Chrome")
    parser.add_argument("--out", required=True, type=Path, help="new local PNG file")
    parser.add_argument("--page", action="store_true", help="always capture the visible web viewport")
    args = parser.parse_args()
    try:
        result = run(args.port, args.out, entire_page=args.page)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"Capture stopped: {exc}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
