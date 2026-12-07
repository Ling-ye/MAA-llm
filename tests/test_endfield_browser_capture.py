import base64
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.endfield_browser_capture import grab, run, selected_page

URL = "https://endfield.hypergryph.com/cloud"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", 1280, 720)


def fake_page(surface=None):
    page = Mock(url=URL)
    page.evaluate.return_value = dict(url=URL, width=1440, height=900,
                                      scrollX=10, scrollY=20, zoom=1, dpr=2,
                                      surface=surface)
    cdp = page.context.new_cdp_session.return_value
    cdp.send.return_value = {"data": base64.b64encode(PNG).decode("ascii")}
    return page, cdp


class EndfieldBrowserCaptureTest(unittest.TestCase):
    def test_without_canvas_captures_visible_viewport(self):
        page, cdp = fake_page()
        png, meta = grab(page)
        self.assertEqual(png, PNG)
        self.assertEqual(meta, {"mode": "viewport", "size": [1280, 720],
                                "video_css_rect": None, "game_input": False})
        cdp.send.assert_called_once_with("Page.captureScreenshot", {
            "format": "png", "fromSurface": True, "captureBeyondViewport": False,
        })
        cdp.detach.assert_called_once()

    def test_surface_is_clipped_with_page_offset(self):
        page, cdp = fake_page(dict(x=40, y=25, w=1280, h=720))
        _, meta = grab(page)
        self.assertEqual(meta["mode"], "game_surface")
        self.assertEqual(meta["video_css_rect"], [40, 25, 1280, 720])
        self.assertEqual(cdp.send.call_args.args[1]["clip"], {
            "x": 50, "y": 45, "width": 1280, "height": 720, "scale": 1,
        })

    def test_force_viewport_keeps_overlays(self):
        page, cdp = fake_page(dict(x=40, y=25, w=1280, h=720))
        _, meta = grab(page, entire_page=True)
        self.assertEqual(meta["mode"], "viewport")
        self.assertNotIn("clip", cdp.send.call_args.args[1])

    def test_partial_surface_fails_closed(self):
        page, cdp = fake_page(dict(x=-1, y=25, w=1280, h=720))
        with self.assertRaisesRegex(ValueError, "viewport"):
            grab(page)
        cdp.send.assert_not_called()

    def test_navigation_or_resize_discards_in_flight_capture(self):
        for change in ({"url": "https://example.invalid"}, {"width": 1439}):
            page, cdp = fake_page()
            state = page.evaluate.return_value
            page.evaluate.side_effect = [state, dict(state, **change)]
            with self.assertRaisesRegex(ValueError, "changed"):
                grab(page)
            cdp.detach.assert_called_once()

    def test_only_one_exact_official_tab(self):
        wanted = SimpleNamespace(url=URL)
        foreign = SimpleNamespace(url="https://endfield.hypergryph.com.example.invalid/cloud")
        self.assertIs(selected_page([SimpleNamespace(pages=[foreign, wanted])]), wanted)
        for pages in ([foreign], [wanted, wanted]):
            with self.assertRaisesRegex(ValueError, "exactly one"):
                selected_page([SimpleNamespace(pages=pages)])


    def test_read_only_entry_accepts_output_with_spaces_and_unicode(self):
        page, cdp = fake_page()
        chromium = Mock()
        chromium.connect_over_cdp.return_value.contexts = [SimpleNamespace(pages=[page])]
        factory = Mock()
        factory.return_value.__enter__ = Mock(return_value=SimpleNamespace(chromium=chromium))
        factory.return_value.__exit__ = Mock(return_value=False)
        module = SimpleNamespace(sync_playwright=factory, Error=RuntimeError)
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, {"playwright.sync_api": module}):
            out = Path(tmp) / "云终末地 screenshot.png"
            self.assertEqual(run(9227, out)["mode"], "viewport")
            self.assertEqual(out.read_bytes(), PNG)
        chromium.connect_over_cdp.assert_called_once_with("http://127.0.0.1:9227", timeout=8000)
        chromium.connect_over_cdp.return_value.close.assert_not_called()
        cdp.send.assert_called_once()

    def test_existing_output_is_not_overwritten(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "existing.png"
            out.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                run(9227, out)
            self.assertEqual(out.read_bytes(), b"keep")
