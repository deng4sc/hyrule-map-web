#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成「区域边界」图层数据：data/regions.js

数据源：scripts/src/MapTower.json —— 游戏内 15 个「高塔区域」的行政区划多边形，
坐标系为游戏世界坐标（米，X 向东为正、Y 向北为正，范围约 X∈[-5000,5000]、Y∈[-4000,4000]）。

输出：地图坐标（Leaflet lng/lat）下的开放折线列表，供 js/app.js 直接画线；
      外加 15 个区域的中文名与锚点，供 js/app.js 打标签。
处理链路：外环抽取 → 剔除世界外框段 → Douglas-Peucker 抽稀 → 坐标取 4 位小数。

行政区划多边形被世界矩形裁切过，每个环都有一大段沿着地图外框走；那一段画出来就是
一个地图四边的大方框。我们只保留「区域与区域之间」的分界线，所以先把压在外框上的
那段切掉，剩下的开放折线才是玩家真正想看的省界。

用法：
    python3 scripts/build_regions.py            # 生成 data/regions.js
    python3 scripts/build_regions.py --eps 2.0  # 换抽稀阈值（游戏单位，1 单位 = 1 米）
"""

import argparse
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_TOWER = os.path.join(ROOT, "scripts", "src", "MapTower.json")
SRC_META = os.path.join(ROOT, "data", "map-data.json")
OUT_JS = os.path.join(ROOT, "data", "regions.js")


# ---------------------------------------------------------------- 局部校准
# 底图是玩家描图（Hyrule Legends），不是从游戏里导出的。整体比例是对的——
# 用底图作者手放的地标交叉验证过（海拉鲁城堡、卡卡利科村、哈特诺村、利特村、
# 哥隆城、格鲁多城、卓拉领地、露蕾尔村、郊外驿站，九个点全部正落在对应建筑上，
# 误差都在 50 m 以内）。所以全局不再做任何平移拉伸。
#
# 真正的偏差是局部的：某些区域的多边形相对底图整体错开。初始台地最明显——
# 台地上的内容（四座神庙、初始台地塔、时之神殿的女神像、老人的小屋里那本日记）
# 全部落在多边形的东北侧之外，因此把这一带的多边形往东北拉回 275 / 330 米。
#
# 用「平滑权重场」而不是「整块平移」：同一个坐标上的位移只由位置决定，
# 相邻区域的公共边界顶点必然拿到同一个位移，所以分区分界不会裂开。
# 权重在距锚点 r0 以内为 1（整块刚性移动），到 r1 衰减为 0；另外靠近世界
# 外框 260 m 内强制衰减到 0，保证贴在图边上的顶点原地不动。
#
# 格式：(锚点 gx, 锚点 gz, 东移量, 南移量, r0, r1)   单位：游戏世界米
CALIB_ANCHORS = [
    (-1006.0, 1912.0, 275.0, -330.0, 1100.0, 2400.0),   # 初始台地（含四神庙/塔）
]

# 贴世界外框多少米以内不做位移
EDGE_PIN_M = 260.0


# ---------------------------------------------------------------- 坐标映射
def build_transform():
    """游戏世界坐标 -> 地图 lng/lat 的仿射变换。

    地图的世界范围（meta.bounds）与游戏世界范围一一对应：
        X: -5000 .. 5000     ->  lng: west .. east
        Z: -4000.5 .. 3997.5 ->  lat: north .. south

    ⚠️ 关键：这份数据里的第二个分量不是「向北为正的 Y」，而是 BotW 的 **Z 轴**，
    +Z 指向**南**；而地图的 lat 指向北。所以 lat 的系数必须取负号。
    （早期版本漏了这个符号，整张边界图南北镜像，表现为分区与地形完全对不上。）

    水平 / 垂直比例略有差异（描图地图本身不是等比拉伸），因此 x、y 分开求解。
    """
    meta = json.load(open(SRC_META, encoding="utf-8"))["meta"]
    (la0, lo0), (la1, lo1) = meta["bounds"]
    west, east = min(lo0, lo1), max(lo0, lo1)
    south, north = min(la0, la1), max(la0, la1)

    gx0, gx1 = -5000.0, 5000.0
    gz0, gz1 = -4000.5, 3997.5

    sx = (east - west) / (gx1 - gx0)
    bx = west - sx * gx0

    # Z 越大越靠南 -> lat 越小（取负号）
    sy = -(north - south) / (gz1 - gz0)
    by = north - sy * gz0
    return sx, bx, sy, by


# ---------------------------------------------------------------- 几何工具
def ring_area(ring):
    a = 0.0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a * 0.5


def rdp(points, eps):
    """Douglas-Peucker（迭代实现，避免大环递归过深）"""
    n = len(points)
    if n < 3:
        return list(points)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        x1, y1 = points[i]
        x2, y2 = points[j]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy)
        best, bi = -1.0, -1
        for k in range(i + 1, j):
            px, py = points[k]
            if norm < 1e-9:
                d = math.hypot(px - x1, py - y1)
            else:
                d = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / norm
            if d > best:
                best, bi = d, k
        if best > eps:
            keep[bi] = True
            stack.append((i, bi))
            stack.append((bi, j))
    return [p for p, k in zip(points, keep) if k]


def chaikin(ring, passes=1):
    """Chaikin 圆角：把栅格化留下的锯齿磨平（按开放折线处理，首尾不闭合）"""
    pts = list(ring)
    for _ in range(passes):
        if len(pts) < 3:
            return pts
        out = [pts[0]]
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            out.append((x0 * 0.75 + x1 * 0.25, y0 * 0.75 + y1 * 0.25))
            out.append((x0 * 0.25 + x1 * 0.75, y0 * 0.25 + y1 * 0.75))
        out.append(pts[-1])
        pts = out
    return pts


# ---------------------------------------------------------------- 去掉世界外框
WORLD = (-5000.0, 5000.0, -4000.5, 3997.5)   # gx0, gx1, gy0, gy1
EDGE_TOL = 1.2


def warp_delta(gx, gz):
    """局部校准位移场：返回该游戏坐标应额外平移 (dx, dz)。

    位移只是位置的函数，所以相邻区域的公共顶点必然得到相同的值，分界不会裂。
    """
    dx = dz = 0.0
    if not CALIB_ANCHORS:
        return 0.0, 0.0
    # 离世界外框太近不动，否则贴边的顶点会被推离边框，边框识别和端点裁剪都会失效
    win = min(
        (gx - WORLD[0]) / EDGE_PIN_M,
        (WORLD[1] - gx) / EDGE_PIN_M,
        (gz - WORLD[2]) / EDGE_PIN_M,
        (WORLD[3] - gz) / EDGE_PIN_M,
        1.0,
    )
    if win <= 0.0:
        return 0.0, 0.0
    for cx, cz, ax, az, r0, r1 in CALIB_ANCHORS:
        d = math.hypot(gx - cx, gz - cz)
        if d >= r1:
            continue
        if d <= r0:
            w = 1.0
        else:
            t = (d - r0) / (r1 - r0)
            w = 0.5 * (1.0 + math.cos(math.pi * t))     # 1 -> 0，导数为 0，接缝平滑
        dx += ax * w
        dz += az * w
    return dx * win, dz * win


def warp_ring(ring):
    out = []
    for gx, gz in ring:
        dx, dz = warp_delta(float(gx), float(gz))
        out.append((float(gx) + dx, float(gz) + dz))
    return out



def _on_line(v, target):
    return abs(v - target) <= EDGE_TOL


def is_edge_segment(p, q):
    """两点的连线是否正好压在世界边框上（同一侧同一条边）"""
    gx0, gx1, gy0, gy1 = WORLD
    for x in (gx0, gx1):
        if _on_line(p[0], x) and _on_line(q[0], x):
            return True
    for y in (gy0, gy1):
        if _on_line(p[1], y) and _on_line(q[1], y):
            return True
    return False


def split_edge_paths(ring):
    """把闭合环拆成若干条「非世界边框」的开放折线。

    行政区划多边形是被世界矩形裁切过的，所以每个环都有一大段沿着地图外框走；
    那部分画出来就是一个大矩形框，用户不要这个框，只想要区域之间的分界线。
    """
    pts = [(float(p[0]), float(p[1])) for p in ring]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    n = len(pts)
    if n < 3:
        return []
    flags = [is_edge_segment(pts[i], pts[(i + 1) % n]) for i in range(n)]
    if all(flags):
        return []
    if not any(flags):
        # 完全不接触世界边框的内陆区域：整圈保留，首点补在末尾以闭合
        return [pts + [pts[0]]]

    # 旋转到「从一条非边框边开始」，方便线性遍历
    start = flags.index(False)
    pts = pts[start:] + pts[:start]
    flags = flags[start:] + flags[:start]

    paths = []
    cur = [pts[0]]
    for i in range(n):
        if flags[i]:
            if len(cur) >= 2:
                paths.append(cur)
            cur = []
        else:
            cur.append(pts[(i + 1) % n])
    if len(cur) >= 2:
        paths.append(cur)
    return paths


# ---------------------------------------------------------------- 区域名
# 索引 -> 对应的塔（顺序来自 BOTW-Map-Stitcher 的 -r 位序表，低位在前）
REGION_TOWER = {
    0: "Hebra Tower", 1: "Tabantha Tower", 2: "Gerudo Tower", 3: "Wasteland Tower",
    4: "Woodland Tower", 5: "Central Tower", 6: "Great Plateau Tower",
    7: "Dueling Peaks Tower", 8: "Lake Tower", 9: "Eldin Tower", 10: "Akkala Tower",
    11: "Lanayru Tower", 12: "Hateno Tower", 13: "Faron Tower", 14: "Ridgeland Tower",
}


def region_label(key):
    """区域中文名：直接取项目塔名词典，去掉末尾的「塔」字。

    这样区域名和标记详情里的文案永远一致，改词典即同步。
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from zh_places import TOWERS
    except Exception:
        return key
    name = TOWERS.get(REGION_TOWER.get(int(key), ""), "")
    if name.endswith("塔"):
        name = name[:-1]
    return name or key


# ---------------------------------------------------------------- 端点裁到图内
def _enter_t(a, b, rect):
    """线段 a→b 进入矩形的参数 t（Liang-Barsky）。完全在外返回 None。"""
    west, east, south, north = rect
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - west), (dx, east - ax), (-dy, ay - south), (dy, north - ay)):
        if p == 0.0:
            if q < 0.0:
                return None
        else:
            t = q / p
            if p < 0.0:
                if t > t1:
                    return None
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return None
                if t < t1:
                    t1 = t
    return t0


def clip_ends(pts, rect, nudge=0.0):
    """把折线两端裁到地图边框以内。

    只有「首尾本来就压在地图边框上」的折线才需要处理：整体上移校准之后，
    北端会探出图外、南端会留在图内断掉，所以两头沿末段方向外推一小段再裁回边框，
    看上去仍然是「分界线一路通到地图边」。

    ⚠️ 内陆区域是整圈闭合的（首尾重合、都不在边框上），必须原样返回——
    早期版本无脑外推，结果每个内陆环的首尾各多出一根约 640 米的直线，
    就是图上那些横穿地形的「无关的线」。
    """
    west, east, south, north = rect
    n = len(pts)
    if n < 2:
        return []

    # 闭合环：不动
    if abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        return list(pts)

    def was_on_edge(p):
        # nudge 是校准的纬度偏移，减掉它就能判断「校准前是否贴在边框上」
        x, y = p[0], p[1] - nudge
        tol = 0.6
        return (abs(x - west) <= tol or abs(x - east) <= tol
                or abs(y - south) <= tol or abs(y - north) <= tol)

    def inside(p):
        return west - 1e-9 <= p[0] <= east + 1e-9 and south - 1e-9 <= p[1] <= north + 1e-9

    src = list(pts)
    pts = list(pts)
    overshoot = 12.0
    for idx, ref in ((0, 1), (n - 1, n - 2)):
        if not was_on_edge(src[idx]):
            continue
        ax, ay = src[idx]
        bx, by = src[ref]
        dx, dy = ax - bx, ay - by
        L = math.hypot(dx, dy)
        if L > 1e-9:
            pts[idx] = (ax + dx / L * overshoot, ay + dy / L * overshoot)

    i0 = 0
    while i0 < n and not inside(pts[i0]):
        i0 += 1
    i1 = n - 1
    while i1 >= 0 and not inside(pts[i1]):
        i1 -= 1
    if i0 >= n or i1 < 0 or i1 <= i0:
        return []

    out = list(pts[i0:i1 + 1])
    if i0 > 0:
        a, b = pts[i0 - 1], pts[i0]
        t = _enter_t(a, b, rect)
        if t is not None:
            out.insert(0, (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    if i1 < n - 1:
        a, b = pts[i1 + 1], pts[i1]     # 反向求交，得到从末尾接上的点
        t = _enter_t(a, b, rect)
        if t is not None:
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def map_rect(sx, bx, sy, by):
    """地图内容边框（lng 西/东，lat 南/北）"""
    meta = json.load(open(SRC_META, encoding="utf-8"))["meta"]
    (la0, lo0), (la1, lo1) = meta["bounds"]
    return (min(lo0, lo1), max(lo0, lo1), min(la0, la1), max(la0, la1))


# ---------------------------------------------------------------- 水陆判定
def build_land_test(sx, bx, sy, by, zoom=3):
    """用本地瓦片拼一张粗分辨率的水陆图，判断某个游戏坐标是不是海面。

    分区多边形把大片海域也算了进去，光靠几何算出来的「区域正中」经常落在海上。
    缩略瓦片只有十几张，拼起来不到一秒，却能保证区域名都标在陆地上。
    """
    import glob
    west, east = 34.25, 221.0
    # bounds 从 meta 读，避免这里再写死一份
    meta = json.load(open(SRC_META, encoding="utf-8"))["meta"]
    (la0, lo0), (la1, lo1) = meta["bounds"]
    west, east = min(lo0, lo1), max(lo0, lo1)
    south, north = min(la0, la1), max(la0, la1)

    s = 2 ** zoom
    tx0, tx1 = int(west * s // 256), int(east * s // 256)
    ty0, ty1 = int(-north * s // 256), int(-south * s // 256)
    files = glob.glob(os.path.join(ROOT, "tiles", "*", "*", f"{zoom}_*_*.png"))
    if not files:
        return None

    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return None

    W = (tx1 - tx0 + 1) * 256
    H = (ty1 - ty0 + 1) * 256
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            hit = None
            for pat in ("tiles/botw/hyrule", "tiles/*/*"):
                p = os.path.join(ROOT, pat.replace("/", os.sep), f"{zoom}_{tx}_{ty}.png")
                if os.path.exists(p):
                    hit = p
                    break
            if hit:
                canvas.paste(Image.open(hit).convert("RGB"), (tx * 256 - tx0 * 256, ty * 256 - ty0 * 256))

    arr = np.asarray(canvas).astype(np.int16)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    water = ((b - r) >= 5) & (arr.max(2) > 10)
    # 略微膨胀，把海岸线也算进「不算陆地」，免得名字压在岸线上
    w = water.copy()
    w[1:, :] |= water[:-1, :]
    w[:-1, :] |= water[1:, :]
    w[:, 1:] |= water[:, :-1]
    w[:, :-1] |= water[:, 1:]
    land = ~w

    def is_land(gx, gy):
        lng = sx * gx + bx
        lat = sy * gy + by
        px = int(lng * s) - tx0 * 256
        py = int(-lat * s) - ty0 * 256
        if 0 <= px < W and 0 <= py < H:
            return bool(land[py, px])
        return False

    return is_land


# ---------------------------------------------------------------- 标签锚点
_IS_LAND = None        # 由 main() 里的 build_land_test() 填充


def land_ok(px, py):
    """锚点是否落在陆地上（水陆图没建成时一律放行）"""
    return True if _IS_LAND is None else _IS_LAND(px, py)


def point_in_ring(px, py, ring):
    c = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > py) != (yj > py):
            if px < (xj - xi) * (py - yi) / (yj - yi) + xi:
                c = not c
        j = i
    return c


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def clearance(px, py, rings):
    """点到该区域边界的最近距离（越小越贴边）"""
    best = 1e30
    for ring in rings:
        n = len(ring)
        if n < 3:
            continue
        for i in range(0, n, 4):          # 每 4 点取一个，精度足够，速度快 4 倍
            d = seg_dist(px, py, ring[i][0], ring[i][1], ring[(i + 1) % n][0], ring[(i + 1) % n][1])
            if d < best:
                best = d
    return best


def nudge_off_markers(pt, markers, ext, rings, near=400.0, far=1000.0, target=600.0):
    """给区域名找一个「不压标记、又不至于飘到海上」的位置。

    标记点在这里当两用的路标：
      · 离得太近 → 图标/聚合徽章会把文字盖住；
      · 离得太远 → 说明已经跑到海域或无人角落，名字看着像放错了地方。
    所以在 [near, far] 这个环带里取最接近 target 的点（同时尽量少移动）。
    """
    if not markers:
        return pt
    px, py = pt

    def nearest(x, y):
        best = 1e30
        for qx, qy in markers:
            dx, dy = x - qx, y - qy
            d2 = dx * dx + dy * dy
            if d2 < best:
                best = d2
        return math.sqrt(best)

    d0 = nearest(px, py)
    if near <= d0 <= far:
        return pt

    best, best_s = None, None
    for r in (180.0, 260.0, 350.0, 450.0):
        for k in range(16):
            a = 2.0 * math.pi * k / 16.0
            qx, qy = px + r * math.cos(a), py + r * math.sin(a)
            if not point_in_ring(qx, qy, ext):
                continue
            if not land_ok(qx, qy):
                continue
            d = nearest(qx, qy)
            if d < near:
                continue
            s = -abs(d - target) - 0.3 * r
            if best_s is None or s > best_s:
                best_s, best = s, (qx, qy)
    return best or pt


def label_point(polys, candidates=None, avoid=None):
    """区域名锚点。

    区域多边形把大片海域也算在内，直接取「离边界最远点」会跑到海上或地图边角，
    所以优先在 candidates（该区内的真实标记点，一定在陆地上）里挑离边界最远的那个：
    既落在陆地正中，又是玩家真正会去的地方。没有候选点时退回离边界最远点。
    """
    if not polys:
        return None
    ext, _holes = max(polys, key=lambda p: abs(ring_area(p[0])))
    if len(ext) < 3:
        return None
    all_rings = [ext]

    if candidates:
        # 只用「落在本区内」的标记点做候选：分区把大片海域也算进去了，
        # 光看几何中心会把名字打到海里或地图边角。
        pts = [(px, py) for px, py in candidates
               if point_in_ring(px, py, ext) and land_ok(px, py)]
        if pts:
            sample = pts[::max(1, len(pts) // 150)]
            scored = [(clearance(px, py, all_rings), px, py) for px, py in sample]
            # 取标记分布的重心方向，保证足够离岸，再挑最靠近重心的那个点：
            # 名字落在区域「腹地」，既不贴边，也不会跑到玩家不会去的角落。
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            cmax = max(s[0] for s in scored)
            floor = max(400.0, cmax * 0.45)
            pool = [(px, py) for c, px, py in scored if c >= floor]
            if not pool:
                pool = [(px, py) for _c, px, py in scored]
            best = min(pool, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
            return nudge_off_markers(best, avoid or sample, ext, all_rings)

    # 兜底：网格搜索 + 逐级细化
    samples, N = 220, 40
    step = max(1, len(ext) // samples)
    ext_s = ext[::step]

    def score(px, py):
        if not point_in_ring(px, py, ext_s) or not land_ok(px, py):
            return -1.0
        return min((px - a) ** 2 + (py - b) ** 2 for a, b in ext_s)

    xs = [p[0] for p in ext]
    ys = [p[1] for p in ext]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)

    best, best_d = None, -1.0
    for i in range(N + 1):
        px = x0 + (x1 - x0) * i / N
        for j in range(N + 1):
            py = y0 + (y1 - y0) * j / N
            d = score(px, py)
            if d > best_d:
                best_d, best = d, (px, py)
    if best is None:
        return None
    radius = max((x1 - x0), (y1 - y0)) / N
    for _ in range(4):
        radius /= 2
        cx, cy = best
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                px, py = cx + dx * radius, cy + dy * radius
                d = score(px, py)
                if d > best_d:
                    best_d, best = d, (px, py)
    return best


def load_marker_points(sx, bx, sy, by):
    """把标记点的地图坐标反算回「多边形所在的游戏坐标系」，按区域分桶。

    注意 by 里已经含了校准偏移，这样标记点和边界就处在同一套坐标里。
    """
    path = os.path.join(ROOT, "data", "markers.json")
    if not os.path.exists(path):
        return {}
    marks = json.load(open(path, encoding="utf-8"))
    pts = []
    for m in marks:
        try:
            lng = float(m["x"])
            lat = float(m["y"])
        except (KeyError, TypeError, ValueError):
            continue
        pts.append(((lng - bx) / sx, (lat - by) / sy))
    return pts


def _flat_rings(raw_polys):
    for key, polys in raw_polys.items():
        for ext, _h in polys:
            yield key, ext


def bucket_markers(pts, raw_polys):
    rings = [(key, ext) for key, ext in _flat_rings(raw_polys) if len(ext) >= 3]
    buckets = {key: [] for key in raw_polys}
    for px, py in pts:
        for key, ext in rings:
            if point_in_ring(px, py, ext):
                buckets[key].append((px, py))
                break
    return buckets


def spread_labels(pt, polys, placed, min_gap=1400.0):
    """两个区域名离太近会叠在一起，沿连线方向把这个名字推开（仍须落在本区内）。"""
    if not placed:
        return pt
    ext = max(polys, key=lambda p: abs(ring_area(p[0])))[0]
    px, py = pt
    for ox, oy in placed:
        dx, dy = px - ox, py - oy
        d = math.hypot(dx, dy)
        if d >= min_gap:
            continue
        # 完全重合时给一个默认方向，避免除零
        if d < 1e-6:
            dx, dy, d = 1.0, 0.0, 1.0
        ux, uy = dx / d, dy / d
        for push in (min_gap - d, 2 * (min_gap - d), 3 * (min_gap - d)):
            qx, qy = px + ux * push, py + uy * push
            if point_in_ring(qx, qy, ext) and land_ok(qx, qy):
                px, py = qx, qy
                break
    return (px, py)


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eps", type=float, default=4.0, help="抽稀阈值（游戏单位/米）")
    ap.add_argument("--min-area", type=float, default=200.0, help="小于该面积的碎环直接丢弃")
    ap.add_argument("--chaikin", type=int, default=0, help="圆角迭代次数，0 表示关闭")
    ap.add_argument("--force", action="store_true",
                    help="明知会覆盖 regions.js 也要跑（旧方案，仅供对照）")
    args = ap.parse_args()

    # 旧方案：塔多边形 = 「一人一区」的粗略划分，和底图上真实的白线对不上。
    # 现在 data/regions.js 由 build_boundary_from_ref.py 生成（直接矢量化参照图上的白线）。
    # 这里默认退出，免得误跑一次就把新数据覆盖掉。要对照旧效果请加 --force，
    # 并把 OUT_JS 指到别处。
    if not args.force:
        print("此脚本已弃用：区域边界改由 scripts/build_boundary_from_ref.py 从参照图白线生成。\n"
              "继续跑会覆盖 data/regions.js。确实需要旧版请加 --force。")
        raise SystemExit(2)

    global _IS_LAND
    sx, bx, sy, by = build_transform()
    raw = json.load(open(SRC_TOWER, encoding="utf-8"))
    _IS_LAND = build_land_test(sx, bx, sy, by)
    rect = map_rect(sx, bx, sy, by)

    # 先把每个区域的多边形统一拆成 [(外环, [内环...])]，后面标锚点和画线都用它
    # 外环在这一步就做局部校准（位移场），下游全部使用「校准后坐标」
    raw_polys = {}
    for key in sorted(raw, key=int):
        polys = []
        for geom in raw[key]:
            plist = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
            for poly in plist:
                polys.append((warp_ring(poly[0]), list(poly[1:])))
        raw_polys[key] = polys

    # 标记点当标签候选：它们一定在陆地上，且是玩家真会去的位置
    marker_all = load_marker_points(sx, bx, sy, by)
    marker_buckets = bucket_markers(marker_all, raw_polys)

    rings_out = []
    labels_out = []
    placed = []
    stats = []
    for key in sorted(raw, key=int):
        region_pts = 0
        region_rings = 0
        regions_polys = raw_polys[key]
        for ext_ring, _holes in regions_polys:
            # 只取外环，孔洞在区域分界上用不到
            if abs(ring_area(ext_ring)) < args.min_area:
                continue
            for piece in split_edge_paths(ext_ring):
                simple = rdp(piece, args.eps)
                if len(simple) < 2:
                    continue
                if args.chaikin and len(simple) > 3:
                    simple = chaikin(simple, args.chaikin)
                pts = [(sx * gx + bx, sy * gy + by) for gx, gy in simple]
                pts = clip_ends(pts, rect, 0.0)
                if len(pts) < 2:
                    continue
                flat = []
                for lng, lat in pts:
                    flat.append(round(lng, 4))
                    flat.append(round(lat, 4))
                rings_out.append(flat)
                region_pts += len(pts)
                region_rings += 1
        stats.append((key, region_rings, region_pts))

        # 区域名锚点：在该区自己的标记点里挑离边界最远的那个（一定在陆地上）
        anchor = label_point(regions_polys, marker_buckets.get(key), marker_all)
        if anchor is not None:
            ax, ay = spread_labels(anchor, regions_polys, placed)
            placed.append((ax, ay))
            labels_out.append([
                round(sx * ax + bx, 4),
                round(sy * ay + by, 4),
                region_label(key),
            ])

    body = json.dumps(rings_out, separators=(",", ":"))
    labels = json.dumps(labels_out, ensure_ascii=False, separators=(",", ":"))
    banner = (
        "/* 区域边界数据（自动生成，勿手改）\n"
        "   源：scripts/src/MapTower.json（游戏内 15 个高塔行政区划）\n"
        "   生成：python3 scripts/build_regions.py\n"
        "   MAP_REGIONS：地图 lng/lat，扁平数组 [lng,lat, lng,lat, ...]\n"
        "   MAP_REGION_LABELS：[[lng, lat, 区域名], ...] */\n"
    )
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write(banner + "window.MAP_REGIONS=" + body + ";\n")
        f.write("window.MAP_REGION_LABELS=" + labels + ";\n")

    total_pts = sum(s[2] for s in stats)
    print(f"变换: lng = {sx:.8f}*X + {bx:.5f} | lat = {sy:.8f}*Z + {by:.5f}")
    print(f"局部校准: {len(CALIB_ANCHORS)} 个锚点")
    for cx, cz, ax, az, r0, r1 in CALIB_ANCHORS:
        print(f"  锚点 ({cx:.0f},{cz:.0f}) 位移 ({ax:+.0f},{az:+.0f}) 半径 {r0:.0f}~{r1:.0f}")
    for key, rn, pn in stats:
        print(f"  区域 {key:>2}: {rn:2d} 环, {pn:5d} 点, 名称「{region_label(key)}」")
    print(f"合计 {len(rings_out)} 环 / {total_pts} 点 / {len(labels_out)} 个区域名 -> {OUT_JS}")
    print(f"文件大小 {os.path.getsize(OUT_JS) / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
