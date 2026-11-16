#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「区域边界」图层数据：data/regions-game.js

数据来源（不再是描线，是游戏本体数据）：
    scripts/src/MapTower.json —— 15 个塔域的 GeoJSON 多边形
    与 https://objmap.zeldamods.org/game_files/ecosystem/MapTower.json 逐字节相同（md5 f56ee85d…），
    也就是 zeldamods 从 romfs 里导出的 MapArea 数据。

坐标换算为什么可信（每一步都能复现）：
    ① objmap 的底图 base.png 与我们 z4 瓦片拼图做 NCC，峰值 0.9986、重叠区平均色差 1.70 ——
       同一张图、同一尺度，偏移刚好是世界外框。
    ② 拿 15 座希卡塔的双边坐标（我们点位表里的 lng/lat vs 数据里的 Translate.X/Z）做最小二乘，
       解出  s = 0.25000、o = (1536, 1280)，**15 个点残差全是 0.00 px，一一对应**。
    ⇒ lng = 128 + X/64,  lat = -128 - Z/64
    代入 X∈[-6000,6000]、Z∈[-5000,5000] 正好得到 meta.bounds 的 34.25–221 / -206–-49.875。
    没有第二个解能让 15 个点全中，所以这不是拟合出来的近似值。

为什么还要裁剪（游戏数据是「辖区」，不是「地图上画的线」）：
    · 辖区一直铺到贴图四边，直接画会在一圈**外框矩形**上多出一条方框 —— 裁掉贴外框的点。
    · 辖区把海域也算进去，区域之间的界线有相当一段走在**海面上** —— 按海面掩膜裁掉。
      海面判据用颜色而不是亮度：海是暗青（B−R 为正），陆地是棕黄（R−B 为正），
      亮度判据会把贴图四周的暗角当成海。
    裁完每条环会断成若干段弧，落在岸线上——这正是参照图里白线的样子。
"""
import json
import os

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "scripts", "src", "MapTower.json")
OUT = os.path.join(ROOT, "data", "regions-game.js")
LABELS = os.path.join(ROOT, "scripts", "src", "region_labels.json")
TILES = os.path.join(ROOT, "tiles", "botw", "hyrule")

MIN_RING = 200          # 少于这么多顶点视为碎屑
RDP_EPS = 0.40          # 拼图像素
SMOOTH_PASSES = 2
WATER_DILATE = 2        # 海面掩膜膨胀，免得贴着岸线的线被切得太碎
FRAME_TOL = 3.0         # 贴图外框容差（游戏单位）
MIN_ARC = 0.25          # 裁完剩下的弧短于这个长度（lnglat）就丢掉


# ---- 坐标 ----------------------------------------------------------------
def to_xy(X, Z):
    """游戏平面坐标 → 我们 z4 拼图像素（拼图左上角 = 瓦片 4_2_3，即 z4 全局像素 512,768）。"""
    return X / 4.0 + 1536.0, Z / 4.0 + 1280.0


def to_lnglat(X, Z):
    return 128.0 + X / 64.0, -128.0 - Z / 64.0


def lnglat_to_xy(lng, lat):
    """to_lnglat / to_xy 的逆：lnglat → z4 拼图像素。"""
    return (lng - 32.0) * 16.0, (-lat - 48.0) * 16.0


def xy_to_lnglat(mx, my):
    return mx / 16.0 + 32.0, -my / 16.0 - 48.0


# ---- 底图掩膜 -------------------------------------------------------------
def load_mosaic():
    xs, ys = range(2, 14), range(3, 13)
    mos = Image.new("RGB", (len(xs) * 256, len(ys) * 256))
    for i, tx in enumerate(xs):
        for j, ty in enumerate(ys):
            p = os.path.join(TILES, "4_%d_%d.png" % (tx, ty))
            if os.path.exists(p):
                mos.paste(Image.open(p).convert("RGB"), (i * 256, j * 256))
    return mos


def water_mask(mos):
    a = np.asarray(mos).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    white = (r > 240) & (g > 240) & (b > 240)      # 世界外框以外的白底
    ocean = ((b - r) > 4) & ~white
    lab, n = ndi.label(ocean)
    if n:
        sizes = ndi.sum(ocean, lab, range(1, n + 1))
        ocean = lab == (int(np.argmax(sizes)) + 1)  # 只留最大那片（别的岛内小水塘不算）
    return ndi.binary_dilation(ocean, iterations=WATER_DILATE)


# ---- 几何 ----------------------------------------------------------------
def smooth(pts, k=1):
    if len(pts) < 3:
        return pts
    out = list(pts)
    for _ in range(k):
        prev = list(out)
        for i in range(1, len(prev) - 1):
            out[i] = ((prev[i - 1][0] + 2 * prev[i][0] + prev[i + 1][0]) / 4.0,
                      (prev[i - 1][1] + 2 * prev[i][1] + prev[i + 1][1]) / 4.0)
    return out


def rdp(pts, eps):
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    L = (dx * dx + dy * dy) ** 0.5
    imax, dmax = 0, -1.0
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        d = (((x - x0) ** 2 + (y - y0) ** 2) ** 0.5) if L == 0 else \
            abs(dy * x - dx * y + x1 * y0 - y1 * x0) / L
        if d > dmax:
            imax, dmax = i, d
    if dmax > eps:
        return rdp(pts[:imax + 1], eps)[:-1] + rdp(pts[imax:], eps)
    return [pts[0], pts[-1]]


def arc_len(pts):
    return sum(((pts[i + 1][0] - pts[i][0]) ** 2 + (pts[i + 1][1] - pts[i][1]) ** 2) ** 0.5
               for i in range(len(pts) - 1))


def point_in_ring(p, ring):
    x, y = p
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return inside


def label_anchor(ring_ll, land=None):
    """在多边形内部找一个「最不容易被挤出去」的点：内部距离变换的峰值（pole of inaccessibility）。

    以前这些锚点是照着白线版手调的，换成塔域多边形后有 5 个落到自己区域外面 ——
    「赫布拉」「荒原」「阿卡拉」「哈特诺」「法隆」的名字就飘到隔壁去了。
    所以锚点必须从多边形自身算，不能沿用。

    只算「多边形内」还不够：辖区把大片海也算进去了，不设约束的话峰值会落在离岸很远的
    海面上（塔班萨、格鲁多的锚点都贴到西边界去了）。所以再叠一层陆地掩膜。
    """
    pts = [lnglat_to_xy(lng, lat) for lng, lat in ring_ll]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, y0 = min(xs), min(ys)
    x1, y1 = max(xs), max(ys)
    W = 300
    H = max(60, int(W * (y1 - y0) / max(1e-6, (x1 - x0))))
    img = Image.new("L", (W, H), 0)
    ImageDraw.Draw(img).polygon(
        [((x - x0) / (x1 - x0 + 1e-9) * (W - 1), (y - y0) / (y1 - y0 + 1e-9) * (H - 1))
         for x, y in pts], fill=255)
    a = np.asarray(img) > 0
    if land is not None:
        yy, xx = np.mgrid[0:H, 0:W]
        gx = np.clip((x0 + xx / (W - 1) * (x1 - x0)).astype(int), 0, land.shape[1] - 1)
        gy = np.clip((y0 + yy / (H - 1) * (y1 - y0)).astype(int), 0, land.shape[0] - 1)
        a = a & land[gy, gx]
    if not a.any():
        return xy_to_lnglat((x0 + x1) / 2, (y0 + y1) / 2)
    dt = ndi.distance_transform_edt(a)
    iy, ix = np.unravel_index(int(np.argmax(dt)), dt.shape)
    return xy_to_lnglat(x0 + ix / (W - 1) * (x1 - x0), y0 + iy / (H - 1) * (y1 - y0))


def load_marker_points():
    """点位表里的 (lng, lat) —— 标签锚点用点位重心定，比几何中心更像「这块地方」。"""
    p = os.path.join(ROOT, "data", "map-data.json")
    if not os.path.exists(p):
        return []
    D = json.load(open(p, encoding="utf-8"))
    return [(m[3], m[4]) for m in D["markers"]]


def snap_to_land(lng, lat, ring_ll, usable, radius=40):
    """把 (lng,lat) 吸到最近的「在多边形内且是可用陆地」的点；找不到就原样返回。"""
    mx, my = lnglat_to_xy(lng, lat)
    best = None
    for r in range(0, radius + 1, 4):
        cand = []
        for dy in range(-r, r + 1, 4):
            for dx in range(-r, r + 1, 4):
                if max(abs(dx), abs(dy)) != r:
                    continue
                x, y = int(mx + dx), int(my + dy)
                if 0 <= y < usable.shape[0] and 0 <= x < usable.shape[1] and usable[y, x]:
                    cl, ct = xy_to_lnglat(x, y)
                    if point_in_ring((cl, ct), ring_ll):
                        cand.append(((dx * dx + dy * dy), cl, ct))
        if cand:
            best = min(cand)
            break
    if best is None:
        return lng, lat
    return best[1], best[2]


def main():
    d = json.load(open(SRC, encoding="utf-8"))
    labels = json.load(open(LABELS, encoding="utf-8"))["labels"]
    mos = load_mosaic()
    wm = water_mask(mos)
    # 可用区域 = 不是海、且不是贴图四周的暗角（暗角亮度只有 30 上下，会把锚点吸到海里去）
    lum = np.asarray(mos.convert("L")).astype(np.int16)
    usable = (~wm) & (lum > 45)
    WH, WW = wm.shape
    print("海面掩膜：%.1f%% 像素" % (wm.mean() * 100))

    raw = []
    dropped_ring = 0
    for key, feats in d.items():
        for f in feats:
            for ring in f["coordinates"]:
                if len(ring) < MIN_RING:
                    dropped_ring += 1
                    continue
                raw.append((key, ring))
    print("保留环 %d 条，丢弃碎环 %d 条" % (len(raw), dropped_ring))

    named = {}
    for lng, lat, name in labels:
        for key, ring in raw:
            if point_in_ring((lng, lat), [to_lnglat(x, z) for x, z in ring]):
                named[key] = name
                break

    out = []
    kept_pts = 0
    # 外框位置不写死：塔域自身的包围盒就是那圈方框（x 到 ±5000、z 到 −4000.5/3997.5）。
    # 贴图的世界外框是 ±6000/±5000，比塔域大一圈——按它判会一条都裁不掉。
    allx = [p[0] for _, r in raw for p in r]
    allz = [p[1] for _, r in raw for p in r]
    fx0, fx1, fz0, fz1 = min(allx), max(allx), min(allz), max(allz)
    print("塔域包围盒：x[%g,%g]  z[%g,%g]（这四条边就是要去掉的方框）" % (fx0, fx1, fz0, fz1))

    for key, ring in raw:
        # 逐点判定「能不能要」：贴外框的不要、落在海面上的不要
        flags = []
        for X, Z in ring:
            on_frame = (abs(X - fx0) < FRAME_TOL or abs(X - fx1) < FRAME_TOL or
                        abs(Z - fz0) < FRAME_TOL or abs(Z - fz1) < FRAME_TOL)
            mx, my = to_xy(X, Z)
            in_water = wm[int(np.clip(my, 0, WH - 1)), int(np.clip(mx, 0, WW - 1))]
            flags.append(not on_frame and not in_water)
        # 切成若干连续段
        runs, cur = [], []
        for i, ok in enumerate(flags):
            if ok:
                cur.append(ring[i])
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        # 环是闭合的：首尾两段要合并
        if len(runs) > 1 and flags[0] and flags[-1]:
            runs[0] = runs[-1] + runs[0]
            runs.pop()
        for run in runs:
            if len(run) < 4:
                continue
            pts = smooth([to_lnglat(x, z) for x, z in run], SMOOTH_PASSES)
            pts = rdp(pts, RDP_EPS / 16.0)
            if arc_len(pts) < MIN_ARC:
                continue
            out.append((key, pts))
            kept_pts += len(pts)

    out.sort(key=lambda t: (int(t[0]), -arc_len(t[1])))
    flat = [[round(v, 4) for p in pts for v in p] for _, pts in out]
    print("线段 %d 条 / %d 顶点（RDP eps %.2f 拼图 px）" % (len(flat), kept_pts, RDP_EPS))

    js = ['/* 区域边界数据（游戏本体 MapTower，自动生成，勿手改）',
          '   源：scripts/src/MapTower.json（与 objmap.zeldamods.org 逐字节相同）',
          '   换算：lng = 128 + X/64, lat = -128 - Z/64（15 座塔最小二乘，残差 0.00 px）',
          '   已裁掉贴图外框与海面段：%d 段 / %d 顶点。生成：scripts/build_regions_from_game.py */'
          % (len(flat), kept_pts),
          'window.MAP_REGIONS_GAME = [']
    for seg in flat:
        js.append("  [" + ",".join("%g" % v for v in seg) + "],")
    js.append('];')
    js.append('')
    js.append('/* [lng, lat, 名称] —— 锚点取「落在本区内的点位重心」，再吸附到最近的陆地点 */')
    js.append('window.MAP_REGION_LABELS_GAME = [')
    pts = load_marker_points()
    for key in sorted(named, key=int):
        ring = [r for k, r in raw if k == key][0]
        ring_ll = [to_lnglat(x, z) for x, z in ring]
        inside = [p for p in pts if point_in_ring(p, ring_ll)]
        if len(inside) >= 8:
            cx = sorted(p[0] for p in inside)[len(inside) // 2]
            cy = sorted(p[1] for p in inside)[len(inside) // 2]
            # 中位数点可能落在凹处或海上：往最近的「可用陆地」点吸一下
            lng, lat = snap_to_land(cx, cy, ring_ll, usable)
            src = "%d 个点位重心" % len(inside)
        else:
            lng, lat = label_anchor(ring_ll, land=usable)
            src = "多边形内最深处"
        js.append('  [%.4f, %.4f, "%s"],' % (lng, lat, named[key]))
        print("   标签 %-8s → (%.3f, %.3f)  %s" % (named[key], lng, lat, src))
    js.append('];')
    js.append('')

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(js))
    print("写出 %s  %.1f KB" % (OUT, os.path.getsize(OUT) / 1024.0))
    for key in sorted({k for k, _ in out}, key=int):
        arcs = [p for k, p in out if k == key]
        print("   key %-3s %-8s %2d 段  总长 %.1f" % (key, named.get(key, "—"), len(arcs),
                                                     sum(arc_len(p) for p in arcs)))


if __name__ == "__main__":
    main()
