# -*- coding: utf-8 -*-
"""把 icon_src.png 处理成透明圆角贴纸，导出 app.png / app.ico（多尺寸）。

原图外圈是纯白（贴纸外的空白），用洪水填充把外部变透明，
再按透明区域裁边、留 3% 内边距，导出各尺寸。
"""

import os
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SRC = os.path.join(HERE, "icon_src.png")
PNG = os.path.join(HERE, "app.png")
ICO = os.path.join(HERE, "app.ico")

MAGIC = (255, 0, 254, 255)


def main():
    img = Image.open(SRC).convert("RGBA")
    w, h = img.size

    # 四角都填一遍，保证外圈全透明
    for seed in ((1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2)):
        ImageDraw.floodfill(img, seed, MAGIC, thresh=18)

    px = img.load()
    for y in range(h):
        for x in range(w):
            if px[x, y][:3] == MAGIC[:3]:
                px[x, y] = (0, 0, 0, 0)

    box = img.getbbox()
    if box:
        img = img.crop(box)

    side = max(img.size)
    pad = int(side * 0.03)
    canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    canvas.paste(img, ((canvas.width - img.width) // 2, (canvas.height - img.height) // 2))

    big = canvas.resize((512, 512), Image.LANCZOS)
    big.save(PNG)

    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    big.save(ICO, sizes=sizes)
    print("ok ->", PNG, os.path.getsize(PNG), ICO, os.path.getsize(ICO))


if __name__ == "__main__":
    sys.exit(main())
