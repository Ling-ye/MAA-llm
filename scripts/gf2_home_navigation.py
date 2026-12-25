"""Fixed, non-spending GF2 home-to-shop navigation; not a purchase path."""
import io

from gf2_anniversary import bright_indices, matches, tiles, unpack
from supervised_evidence import need

PROFILE = "gf2-home-shop"
RECT = (1720, 696, 1820, 751)
POINT = (1777, 724)
# Independently checked public home controls, unchanged across the two
# 2026-12-23 captures. This excludes the animated character/background.
HOME_LABELS = (
    ((1490,90,1825,182),"eJx9zbEOwUAcx/G/3NBYnLGJ0oew9Jb2WbwAFQuTJgZbDVbiNToSg+36AhLXGLo113RwovojHsB3/iRfov/ZY2pR3Os6LMo6yVIlq7Mguzg9LSnmOxbBiWfm7QJkNpW3BkbgURa8qvLA1JJsbN1B85Nl+0oKt4ug5pq9eYMFuE77KcyePUCojRenIgQPpbWpTO1+Ze6V2pKYxiwshh1f7VjuUR7cNZPCrJmeBBJZffveoe/+IcUeruKD4rhwIoUP1HVpnQ=="),
    ((1688,365,1820,416),"eJxjYICABh42A4bKf3+a6/99YD734yF7nPQ5/h+f+9kaHsjbJxw0kzjAXP+PEQBnmhIb"),
    ((1688,475,1820,531),"eJxjYIABAYYGO/U/zAIPfrL/3mvG4CLwlP+B8SmGgCVT6zac0PdNkM/4xQgABoEO1Q=="),
    ((1210,981,1297,1031),"eJxjYAABOVuG40wfJjP/sGEQ02zw52MQAAA2jQUL"),
    ((1349,980,1431,1031),"eJxjYACChKXsa+Y0XJf/EMwUVnUgi7PhISMAWCsIdQ=="),
)
SHOP_MASK = "eJzN0DFOxDAQBdBvjOItLHvLLSKWI6RMES0FFzEV7ZYuQGsJiVyCw3iFBNcwN7BEQxHJzEyAM5DCmtHL99gG/tGXFa9hK80EFMBpAUMVykBlaa15hgtqqG6K4Jp/qrjihDfc+KLglta4LpzNrQk4ztqCX6ivsNLsq0o3Nss42tbU8wrTGCMlVlBKdyXD8qnsdghwU+ZTZQicVtgFgv5doMAShBe+mjXpjrZ62zM8IjJ8CbhMCfvsJdG8AA+0/ZHAzXz0nNF15WOIApZmHLz+g/o5xM0PZD8/zYpBmW46Hh52DMspIN0WAeCyw4h7AXpyJD0ucg/AoE9nL5BGJLWJK1R5Jv0NWKRiHA=="


def home_shop_shape(raw):
    from PIL import Image
    from mumu_guest import pixel_mask_digest
    with Image.open(io.BytesIO(raw)) as frame:
        need(frame.size == (1920,1080), "Unexpected GF2 home layout")
        image=frame.convert("RGB")
    for rect, pattern in HOME_LABELS:
        need(matches(tiles(image.crop(rect)),unpack(pattern),98),
             "Full GF2 home identity missing, changed, or obscured")
    crop=image.crop(RECT)
    core=bright_indices(crop)
    need(matches(sum(1<<i for i in core),unpack(SHOP_MASK),96),
         "GF2 home Shop label missing, changed, or obscured")
    xs,ys=[i%crop.width for i in core],[i//crop.width for i in core]
    return {"pixels":core,"box":(min(xs),min(ys),max(xs),max(ys)),
            "center":(sum(xs)/len(xs),sum(ys)/len(ys)),"digest":pixel_mask_digest(core)}
