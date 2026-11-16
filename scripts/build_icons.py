#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把图标字体（fonts/icomoon.woff）里的字形导出成 SVG 路径，供地图标记与分类面板使用。

为什么不用字体了：
  字体图标只能着色成单色方块字（font-size 小、抗锯齿差、还要靠 :before 定位），
  在 16px 的标记点上看不清。改成内联 SVG 后可以自由放大、加描边与发光，
  形状仍是《旷野之息》地图界面的那一套。

输出：
  js/icons.js     window.ZM_ICONS = { "BotW_Shrines-of-Trials": "<path d='…'/>", … }
  icons/*.svg     单文件版本（便于单独预览 / 复用）

用法：
  python3 scripts/build_icons.py
"""
import json
import os
import re

from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

FONT = os.path.join(ROOT, "fonts", "icomoon.woff")
CSS = os.path.join(ROOT, "css", "icons.css")
DATA = os.path.join(ROOT, "data", "map-data.json")
OUT_JS = os.path.join(ROOT, "js", "icons.js")
OUT_DIR = os.path.join(ROOT, "icons")
# 字体里没有、手写补充的字形（例如「研究所」的锥形瓶）。
# 字体是从源站 icomoon.woff 导出的，加新字形要改字体文件，风险大；
# 这几个直接用 SVG 写在 icons-extra/，导出时与字体字形合并，两个前端都吃同一份。
EXTRA_DIR = os.path.join(ROOT, "icons-extra")

VIEW = 100      # viewBox 边长
PAD = 5         # 四周留白（占 viewBox 的百分比）
PREC = 1        # 坐标保留小数位

# 分类里用到、但字体里没有同名 class 的，指到等价字形上（与 build_i18n.py 的 ICON_ALIAS 保持一致）
FALLBACK = {
    "BotW_Cooking": "BotW_Cooking_Pot",
    "BotW_Goddess": "BotW_Goddess_Statue",
    "BotW_Meat": "BotW_Beef",
    "BotW_Herb": "BotW_Herbs",
    "BotW_Mushroom": "BotW_Mushrooms",
    "BotW_Farm": "BotW_Village",
    "BotW_Boss": "BotW_Boss",
}


def load_class_map():
    """从 icons.css 里读 class → 码位。"""
    css = open(CSS, encoding="utf-8").read()
    pairs = re.findall(r"\.icon-([A-Za-z0-9_\-]+):before\{content:'\\([0-9a-fA-F]{4,6})'\}", css)
    return {name: int(cp, 16) for name, cp in pairs}


def compact(d):
    """压掉多余小数位与空白，路径数据能小一半。"""
    def fmt(m):
        v = float(m.group(0))
        s = ("%.*f" % (PREC, v)).rstrip("0").rstrip(".")
        return s if s not in ("", "-") else "0"
    d = re.sub(r"-?\d+\.\d+", fmt, d)
    return d


def glyph_path(gs, glyph_name):
    pen = SVGPathPen(gs)
    gs[glyph_name].draw(pen)
    return pen.getCommands(), BoundsPen(gs)


def build_svg(gs, glyph_name):
    bp = BoundsPen(gs)
    gs[glyph_name].draw(bp)
    if bp.bounds is None:
        return None
    x0, y0, x1, y1 = bp.bounds
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None
    inner = VIEW - 2 * PAD
    scale = inner / max(w, h)
    tx = (VIEW - w * scale) / 2 - x0 * scale
    ty = (VIEW + h * scale) / 2 + y0 * scale
    pen = SVGPathPen(gs)
    # 字体坐标 y 向上，SVG y 向下：翻转后平移
    gs[glyph_name].draw(TransformPen(pen, Transform(scale, 0, 0, -scale, tx, ty)))
    d = compact(pen.getCommands())
    return '<path d="%s"/>' % d


def build_extra(name):
    """icons-extra/<name>.svg 里的内联内容，直接当 symbol 用。"""
    p = os.path.join(EXTRA_DIR, name + ".svg")
    if not os.path.exists(p):
        return None
    m = re.search(r"<svg[^>]*>(.*)</svg>", open(p, encoding="utf-8").read(), re.S)
    return m.group(1).strip() if m else None


def main():
    classes = load_class_map()
    font = TTFont(FONT)
    cmap = font.getBestCmap()
    gs = font.getGlyphSet()

    data = json.load(open(DATA, encoding="utf-8"))
    wanted = []
    for c in data["cats"]:
        name = c.get("icon") or ""
        name = FALLBACK.get(name, name)
        if name and name not in wanted:
            wanted.append(name)

    icons, missing = {}, []
    for name in wanted:
        cp = classes.get(name)
        glyph = cmap.get(cp) if cp else None
        if not glyph:
            extra = build_extra(name)
            if extra:
                icons[name] = extra
            else:
                missing.append(name)
            continue
        svg = build_svg(gs, glyph)
        if svg:
            icons[name] = svg
        else:
            missing.append(name)

    # 单文件版本
    os.makedirs(OUT_DIR, exist_ok=True)
    for old in os.listdir(OUT_DIR):
        if old.endswith(".svg"):
            os.remove(os.path.join(OUT_DIR, old))
    for name, body in icons.items():
        with open(os.path.join(OUT_DIR, name + ".svg"), "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
                    'fill="currentColor">%s</svg>' % (VIEW, VIEW, body))

    payload = json.dumps(icons, ensure_ascii=False, separators=(",", ":"))
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write("/* 由 scripts/build_icons.py 从 fonts/icomoon.woff 生成，勿手改 */\n")
        f.write("window.ZM_ICONS=" + payload + ";\n")

    print("图标 %d 个 → js/icons.js (%.0f KB)" % (len(icons), len(payload) / 1024))
    if missing:
        print("缺字形：", ", ".join(missing))


if __name__ == "__main__":
    main()
