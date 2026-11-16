#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成「区域边界」图层数据：data/regions.js

数据源：scripts/src/ref_boundaries.png —— 一张带白色省界线的海拉鲁全图（Hyrule Legends
同一张底图，只是多了作者画的分界线）。做法不是「按塔的多边形硬贴合」，而是直接把图里
的白线**矢量化**：抽线 → 细化成骨架 → 追踪成折线 → 平滑抽稀 → 换算成地图坐标。

为什么换成这条路线：塔的多边形是「一人一区」的粗略划分，和底图上玩家实际看到的界线
对不上（初始台地、中央海拉鲁、格鲁多一带的偏移最明显）。白线本身就是界线，直接抄它
的形状，误差只取决于两张图的配准精度，不再有「拟合得像不像」的问题。

两张图的配准（mosaic_px = s · ref_px + o，纯等比、无旋转）：
    用低通亮度图做归一化互相关（NCC）粗到细搜索，峰值 NCC 0.81、叠加图无重影。
    结果 s = 1.4530、o = (233, 269)，原点取世界外框在 Leaflet z4 的像素坐标。
    ⚠ 换参照图必须重新标定这三个数，否则整层线会整体走位。

用法：
    python3 scripts/build_boundary_from_ref.py                 # 生成 data/regions.js
    python3 scripts/build_boundary_from_ref.py --debug out.png # 另存一张贴线校验图
"""

import argparse
import json
import math
import os
import re

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_REF = os.path.join(ROOT, "scripts", "src", "ref_boundaries.png")
SRC_LABELS = os.path.join(ROOT, "scripts", "src", "region_labels.json")
SRC_PATCHES = os.path.join(ROOT, "scripts", "src", "boundary_patches.json")
SRC_META = os.path.join(ROOT, "data", "map-data.json")
SRC_PAGE = os.path.join(ROOT, "index.html")
OUT_JS = os.path.join(ROOT, "data", "regions.js")

# ---------------------------------------------------------------- 配准参数
# 参照图像素 -> 世界外框栅格像素：gx_px = S_REF * ref_px + OX
S_REF = 1.4530
OX, OY = 233.0, 269.0
ZOOM = 4                      # 换算用的 Leaflet 缩放级（z4 像素 = lng * 2^4）

# ---------------------------------------------------------------- 抽线阈值
TOPHAT_MIN = 26               # 顶帽亮度（比 9x9 邻域亮多少才算线）
GRAY_MIN = 145                # 绝对亮度下限（滤掉暗地形上的纹理）
NEUTRAL_RG = 20               # |R-G| 上限：界线是中性米白，道路偏绿、地名偏黄
WARM_RB = 72                  # R-B 上限：同上，金黄色文字会被这条挡掉
MIN_BLOB = 25                 # 掩码连通块最小面积，去零星噪点
CLOSE_R = 1                   # 掩码闭运算半径：1 px（3x3 十字）刚好补掉抗锯齿造成的针孔
SPUR_ITERS = 5                # 骨架剪毛刺轮数
HAIRPIN_LEN = 30              # 「出去又折回来」的尖刺：短边不超过这个长度就算
HAIRPIN_COS = -0.70           # 尖刺的急回角（>134°）。真界线的直角拐弯只有 90-120°，不会误伤
MIN_SEG = 20                  # 追踪出的折线最短保留长度（参照图 px）
MERGE_STEPS = (10, 16, 22, 28, 36, 44)  # 端点桥接距离，逐级放大（图标压断的缝逐步接回）
MERGE_COS = 0.5               # 桥接的方向一致性下限（夹角 ≤ 60°）
SNAP_R = 30.0                 # 端点吸附到「另一条线中段」的半径（T 型路口就靠这一步接上）
SNAP_MAX_PARALLEL = 0.87      # 吸附时允许的平行度上限：两条平行线不许互相吸附，只许近垂直/斜交
SNAP_PERP = 2.5               # 但「共线续接」例外：垂距在这么小的范围内就算同一条线，接上
OVER_MAX = 12.0               # 端点越过对方之后多出来的小尾巴，弧长在此以内就砍掉
POST_STEPS = (6, 10)          # 平滑之后再做一遍轻量缝合，补回平滑把接点拽开的 1-2 px
JUNC_R = 9.0                  # 分叉口吸附半径：两端/端-中段近于此值就并到一起（Y、T 形口）
RECOVER_MIN_LEN = 8.0         # 「找回漏画白线」：残段最短长度
RECOVER_END_R = 14.0          # 残段两端都必须落在这个半径内，才算补缺口
RECOVER_FAR = 5.0             # 残段上最远点离矢量的最小距离，排除平行碎屑
ROAD_RB = 45                  # 找回段的 R−B 上限：超过就是底图的浅色道路（偏暖），不是界线
SPUR_MAX = 26                 # 挂在别的线上、这么短就断掉的小钩子一律当毛刺去掉
FAR_GAP = 70.0               # 长接续距离上限：图标/湖面压断的整截，最远认这么多
FAR_COS = 0.92                # 长接续的双向夹角上限（≤23°），硬条件，防错接
FLOAT_GAP = 45.0              # 两端都离所有线超过这么远的，判为悬空碎线
REF_W, REF_H = 1732, 1369     # 参照图像素尺寸（换图要一起改）
EDGE_M = 28                   # 参照图边框这个宽度以内，端点接不上属正常（图没盖到）
MIN_FINAL = 100               # 桥接后短于此的孤立碎线不要
MIN_DIAG = 70                 # 折线包围盒对角线下限：文字/图标残迹是「团块」，省界是「长条」
RDP_EPS = 1.1                 # 抽稀阈值（参照图 px，1 px ≈ 5.8 m）

NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


# ---------------------------------------------------------------- 坐标映射
def world_origin_px():
    """世界外框左上角在 Leaflet z4 的像素坐标，配合 map-data.json 的 bounds 算出。"""
    meta = json.load(open(SRC_META, encoding="utf-8"))["meta"]
    (la0, lo0), (la1, lo1) = meta["bounds"]
    west, east = min(lo0, lo1), max(lo0, lo1)
    south, north = min(la0, la1), max(la0, la1)
    sx = (east - west) / 10000.0            # 每米经度
    bx = west - sx * -5000.0
    sy = -(north - south) / 7998.0          # 每米纬度（负号=北在上）
    by = north - sy * -4000.5
    s = 2 ** ZOOM
    px0 = int(round((sx * -5000 + bx) * s))
    py0 = int(round(-(sy * -4000.5 + by) * s))
    return px0, py0


PX0, PY0 = world_origin_px()
S_LEAF = 2 ** ZOOM


def to_lnglat(y, x):
    """参照图像素（行 y, 列 x）-> 地图 lng/lat。"""
    mx = S_REF * x + OX
    my = S_REF * y + OY
    return (mx + PX0) / S_LEAF, -(my + PY0) / S_LEAF


# ---------------------------------------------------------------- 1. 抽白线
def extract_mask(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    bright = a.max(2).astype(np.float32)
    # 顶帽变换：只有「比周围一小圈更亮」的细结构会留下，大片雪原/沙漠被开运算吃掉。
    th = bright - ndi.grey_opening(bright, size=(9, 9))
    m = (th >= TOPHAT_MIN) & (bright >= GRAY_MIN) \
        & (np.abs(r - g) <= NEUTRAL_RG) & ((r - b) <= WARM_RB)
    # 去掉零星噪点（文字残笔、图标边角）
    lab, n = ndi.label(m, np.ones((3, 3), bool))
    if n:
        area = ndi.sum(m, lab, range(1, n + 1))
        keep = np.zeros(n + 1, bool)
        keep[1:][area >= MIN_BLOB] = True
        m = keep[lab]
    if CLOSE_R > 0:
        # 白线在跨过地形噪点处会有 1-2 px 的针孔，闭运算先补上，比事后画直杠接得干净。
        r = CLOSE_R
        y, x = np.ogrid[-r:r + 1, -r:r + 1]
        m = ndi.binary_closing(m, (x * x + y * y) <= r * r)
    return m


# ---------------------------------------------------------------- 2. 细化
def thin(img, max_iter=300):
    """Zhang-Suen 细化。numpy 向量化实现，不依赖 skimage。"""
    i1 = img.astype(np.uint8).copy()
    for _ in range(max_iter):
        changed = False
        for step in (0, 1):
            p = np.pad(i1, 1)
            p2 = p[:-2, 1:-1]; p3 = p[:-2, 2:]; p4 = p[1:-1, 2:]; p5 = p[2:, 2:]
            p6 = p[2:, 1:-1]; p7 = p[2:, :-2]; p8 = p[1:-1, :-2]; p9 = p[:-2, :-2]
            ns = [p2, p3, p4, p5, p6, p7, p8, p9]
            cnt = sum(x.astype(np.uint8) for x in ns)
            # 0->1 跳变次数：等于 1 说明是「端点/拐点」，而不是交叉点
            tr = sum(((ns[k] == 0) & (ns[(k + 1) % 8] == 1)).astype(np.uint8) for k in range(8))
            if step == 0:
                c1 = (p2 & p4 & p6) == 0
                c2 = (p4 & p6 & p8) == 0
            else:
                c1 = (p2 & p4 & p8) == 0
                c2 = (p2 & p6 & p8) == 0
            rm = (i1 == 1) & (cnt >= 2) & (cnt <= 6) & (tr == 1) & c1 & c2
            if rm.any():
                i1[rm] = 0
                changed = True
        if not changed:
            break
    return i1.astype(bool)


# ---------------------------------------------------------------- 3. 骨架追踪
def trace_paths(skel, spur_iters=SPUR_ITERS):
    px = set(zip([int(v) for v in np.where(skel)[0]],
                 [int(v) for v in np.where(skel)[1]]))

    def nbrs(p):
        y, x = p
        return [(y + dy, x + dx) for dy, dx in NB if (y + dy, x + dx) in px]

    # 毛刺：线两侧的锯齿分支。反复删端点即可（真正要的线两端各短 2-3 px，无感）。
    for _ in range(spur_iters):
        ends = [p for p in px if len(nbrs(p)) == 1]
        if not ends:
            break
        px.difference_update(ends)

    visited = set()
    paths = []

    def walk(start):
        path = [start]
        visited.add(start)
        cur, direction = start, None
        while True:
            cand = [q for q in nbrs(cur) if q not in visited]
            if not cand:
                break
            if len(cand) == 1 or direction is None:
                nxt = cand[0]
            else:
                # 交叉口：挑最接近原方向的那一支，这样一条线能笔直穿过十字路口
                def score(q):
                    v = (q[0] - cur[0], q[1] - cur[1])
                    n = math.hypot(*v) or 1.0
                    return (v[0] * direction[0] + v[1] * direction[1]) / n
                nxt = max(cand, key=score)
            direction = (nxt[0] - cur[0], nxt[1] - cur[1])
            path.append(nxt)
            visited.add(nxt)
            cur = nxt
        return path

    # 先从端点出发（保证主线完整），再收拾剩下的闭环
    for p in sorted(px, key=lambda q: len(nbrs(q))):
        if len(nbrs(p)) == 1 and p not in visited:
            paths.append(walk(p))
    for p in px:
        if p not in visited:
            paths.append(walk(p))
    return paths


# ---------------------------------------------------------------- 4. 桥接 + 整形
def plen(pts):
    return sum(math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
               for i in range(1, len(pts)))


def densify(pts, step=2.0):
    """按弧长重采样，用来做距离查询（只看顶点会漏掉长直段中间的部分）。"""
    out = []
    for i in range(1, len(pts)):
        a, b = pts[i - 1], pts[i]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(d / step))
        for k in range(n):
            out.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    out.append(tuple(pts[-1]))
    return out


def end_dir(seg, end):
    k = min(4, len(seg) - 1)
    a, b = (seg[-1 - k], seg[-1]) if end == -1 else (seg[k], seg[0])
    v = (b[0] - a[0], b[1] - a[1])
    n = math.hypot(*v) or 1.0
    return (v[0] / n, v[1] / n)


def bbox_diag(pts):
    ys = [p[0] for p in pts]
    xs = [p[1] for p in pts]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def cosine(u, v):
    nu = math.hypot(*u) or 1.0
    nv = math.hypot(*v) or 1.0
    return (u[0] * v[0] + u[1] * v[1]) / (nu * nv)


def project(p, poly):
    """点 p 到折线 poly 的最近点，返回 (距离, 段号, 参数 t, 最近点)。"""
    best = (1e18, -1, 0.0, None)
    for i in range(len(poly) - 1):
        ax, ay = poly[i]
        bx, by = poly[i + 1]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 < 1e-12 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
        qx, qy = ax + t * dx, ay + t * dy
        d = math.hypot(p[0] - qx, p[1] - qy)
        if d < best[0]:
            best = (d, i, t, (qx, qy))
    return best


def snap_junctions(paths, r, rounds=3):
    """分叉口吸附：把相距极近的端点并到一起（Y 形分叉、T 形汇入、针缝）。

    为什么单独一道：stitch 的方向判据（夹角 ≤60°）是为了防「两条走向不同的线被错接」，
    但 Y 形分叉口的两条线本来就近乎垂直 —— 于是它们永远接不上，留下几 px 的缝。
    这种缝不该用补线处理（那等于凭空造一段几何），把端点直接并到一起更诚实。

    只动端点，中段一律不碰；两个端点各向中点挪一半，避免任一条线的形状被拉偏。
    迭代若干轮：一次合并会让别的端点进入半径，跑一轮不够。
    半径为参照图像素 —— 1 px ≈ 23 个屏幕像素（zoom 8），所以 3 px 的缝其实看得见，
    这也是这里肯花三行代码去消掉它的原因。
    """
    total = 0
    worst = 0.0
    for _ in range(rounds):
        eps = [(i, e, tuple(p[e])) for i, p in enumerate(paths) for e in (0, -1)]

        # ① 端-端：两两之间，各向中点挪一半
        moves = {}
        for a in range(len(eps)):
            i, ei, pa = eps[a]
            for b in range(a + 1, len(eps)):
                j, ej, pb = eps[b]
                if i == j:
                    continue
                if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) <= r:
                    mid = ((pa[0] + pb[0]) / 2.0, (pa[1] + pb[1]) / 2.0)
                    moves.setdefault((i, ei), []).append(mid)
                    moves.setdefault((j, ej), []).append(mid)

        # ② 端-线：端点贴到别的线（不限中段/端点，只要够近）
        for i, ei, pa in eps:
            for j, poly in enumerate(paths):
                if j == i:
                    continue
                d, si, t, q = project(pa, poly)
                if d <= r:
                    moves.setdefault((i, ei), []).append(q)

        n = 0
        for (i, e), ms in moves.items():
            py, px = paths[i][e]
            best = min(ms, key=lambda m: (m[0] - py) ** 2 + (m[1] - px) ** 2)
            mv = math.hypot(best[0] - py, best[1] - px)
            if mv > 0.15:
                if mv > 5.5:
                    print("    大位移 %.2f px：段#%d %s 从 (%.1f,%.1f) 到 (%.1f,%.1f)"
                          % (mv, i, "首" if e == 0 else "尾", py, px, best[0], best[1]))
                paths[i][e] = best
                worst = max(worst, mv)
                n += 1
        total += n
        if n == 0:
            break
    return paths, total, worst


def trim_tail(poly, q, max_arc):
    """poly 的末端如果已经越过了 q，就把越过的那一小截砍掉。
    返回 (新折线, 是否砍过)。没砍过表示端点还差一点才到 q，直接补 q 即可。"""
    k = min(range(len(poly)), key=lambda i: math.hypot(poly[i][0] - q[0], poly[i][1] - q[1]))
    if k >= len(poly) - 1 or plen(poly[k:]) > max_arc:
        return poly, False
    return poly[:k + 1], True


def stitch(segs, e2e_steps=MERGE_STEPS, snap_r=SNAP_R):
    """把断口接起来。两种接法：

    1. 端-端（原本的 bridge）：图标/文字压断线时留下 5-40 px 空档，两端方向要对得上，
       避免把两条平行界线错连；
    2. 端-段（新增）：一条线的端点停在另一条线的中段旁边（T 型、斜交路口）。
       这种情况方向本来就不一致，用「方向一致」去卡只会全部漏掉，所以改成
       用「不许近平行」来挡——平行线贴在一起时两端方向都跟对方平行，正好被排除。

    端-段时会先把端点越过去的多余小尾巴剪掉，再把交点写进对方的顶点表，
    这样两条线在数据层面共用同一个坐标，渲染出来不会出现半截悬空的短线。
    """
    for gap in e2e_steps:
        changed = True
        while changed:
            changed = False
            best = None          # (代价, 类型, i, ei, j, ej, si, t, q)
            n = len(segs)
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    # --- 端-端：i 的两个端 × j 的两个端，只在一侧计一次
                    if i < j:
                        for ei in (0, -1):
                            for ej in (0, -1):
                                a, b = segs[i][ei], segs[j][ej]
                                d = math.hypot(a[0] - b[0], a[1] - b[1])
                                if d > gap or (best is not None and d - 3.0 >= best[0]):
                                    continue          # -3 px：同样距离时优先端-端，接得最干净
                                v = (b[0] - a[0], b[1] - a[1])
                                if d > 1.5:
                                    if cosine(end_dir(segs[i], ei), v) < MERGE_COS:
                                        continue
                                    if cosine(end_dir(segs[j], ej), (-v[0], -v[1])) < MERGE_COS:
                                        continue
                                best = (d - 3.0, "e2e", i, ei, j, ej, -1, 0.0, None)
                    # --- 端-段：i 的端点落到 j 的中段
                    for ei in (0, -1):
                        p = segs[i][ei]
                        d, si, t, q = project(p, segs[j])
                        if d > snap_r or d < 0.6 or si < 0:
                            continue                  # d < 0.6 = 已经接上了，再吸一次会原地打转
                        if t < 0.08 or t > 0.92:
                            continue                  # 落在对方端点附近，交给端-端处理
                        if best is not None and d >= best[0]:
                            continue
                        tx = segs[j][si + 1][0] - segs[j][si][0]
                        ty = segs[j][si + 1][1] - segs[j][si][1]
                        if abs(cosine(end_dir(segs[i], ei), (tx, ty))) > SNAP_MAX_PARALLEL:
                            # 近平行有两种情况，必须分开：
                            #   · **共线续接**——端点其实落在对方所在的直线上，只是中间断了几像素
                            #     （被图标压断的直线段就是这种），接上去是对的；
                            #   · **并排两条线**——垂距等于两条线之间的间距，绝不许接。
                            # 判据就是「到对方所在直线的垂距」：前者≈0，后者≈间距。
                            ax, ay = segs[j][si]
                            ln = math.hypot(tx, ty) or 1.0
                            perp = abs(tx * (p[1] - ay) - ty * (p[0] - ax)) / ln
                            if perp > SNAP_PERP:
                                continue
                        best = (d, "e2s", i, ei, j, -1, si, t, q)

            if best is None:
                break
            _, kind, i, ei, j, ej, si, t, q = best

            if kind == "e2e":
                a = segs[i] if ei == -1 else segs[i][::-1]
                b = segs[j] if ej == 0 else segs[j][::-1]
                segs[i] = a + b
                segs.pop(j)
            else:
                p = segs[i] if ei == -1 else segs[i][::-1]
                p, _cut = trim_tail(p, q, OVER_MAX)
                p = p + [q]
                segs[i] = p if ei == -1 else p[::-1]
                # 交点写进对方顶点表，让两条线共用同一个坐标
                if t <= 1e-6:
                    pass
                elif t >= 1.0 - 1e-6:
                    pass
                else:
                    segs[j] = segs[j][:si + 1] + [q] + segs[j][si + 1:]
            changed = True
    return segs


def trim_overshoot(segs, eps=2.0, max_arc=OVER_MAX):
    """端点越过了别的线、留下一小截「戳出去」的尾巴 —— 在交叉点处剪断。
    判定靠 trim_tail：如果「离对方最近的顶点」不是端点本身，说明端点已经走过头了。
    垂直 T 型路口不会被动到（最近的顶点就是端点）。"""
    for i, s in enumerate(segs):
        for end in (0, -1):
            p = s[end]
            hit = None
            for j, other in enumerate(segs):
                if j == i:
                    continue
                d, si, tt, q = project(p, other)
                if d <= eps and si >= 0 and 0.05 < tt < 0.95:
                    if hit is None or d < hit[0]:
                        hit = (d, q)
            if hit is None:
                continue
            P = s if end == -1 else s[::-1]
            P2, cut = trim_tail(P, hit[1], max_arc)
            if cut and len(P2) >= 2:
                segs[i] = P2 if end == -1 else P2[::-1]
    return segs


def trim_spurs(segs, eps=4.0, max_arc=SPUR_MAX, min_arc=6.0):
    """去掉挂在别的线上、走一小段就断掉的「小钩子」。

    从端点沿线的方向往里走，只要还贴着同一条线（≤ eps）就继续；一旦离开这条线，
    并且已经走出的弧长落在 [min_arc, max_arc] 之间，就把这段当毛刺剪掉。
    弧长太短（< min_arc）说明端点本来就是个正常的垂直接头，不动它；
    太长（> max_arc）说明那是真界线拐了一下，也不动。
    """
    for i, s in enumerate(segs):
        if len(s) < 5:
            continue
        for end in (0, -1):
            P = s if end == -1 else s[::-1]        # 端点统一放末尾
            p0 = P[-1]
            best = None
            for j, other in enumerate(segs):
                if j == i:
                    continue
                d = project(p0, other)[0]
                if d <= eps and (best is None or d < best[0]):
                    best = (d, other)
            if best is None:
                continue
            other = best[1]
            arc, cut_at = 0.0, None
            for k in range(len(P) - 2, 0, -1):
                arc += math.hypot(P[k][0] - P[k + 1][0], P[k][1] - P[k + 1][1])
                if arc > max_arc:
                    break
                if project(P[k], other)[0] > eps:
                    if arc >= min_arc:
                        cut_at = k
                    break
            if cut_at is not None:
                P2 = P[:cut_at + 1]
                if len(P2) >= 2:
                    segs[i] = P2 if end == -1 else P2[::-1]
    return segs


def stitch_far(segs, max_gap=FAR_GAP, cos_th=FAR_COS):
    """长距离接续：两端隔着 40–220 px、但**都朝着对方**时，用一根直线把断口连起来。

    ⚠ 默认关闭（`--far` 才开）。实测下来这条路是错的：厄尔丁火山上亮色山脊会被抽成
    碎片，方向恰好互相指着，于是被接成一堆横贯山体的直杠，比原来的断口难看十倍——
    和之前 R8 报的「多了无关的线」是同一个毛病。断口宁可留着，也不能画假线。
    保留实现只为对照，别再默认启用。
    """
    if max_gap <= 0:
        return segs, 0
    joins = 0
    while True:
        best = None
        n = len(segs)
        for i in range(n):
            for j in range(i + 1, n):
                for ei in (0, -1):
                    for ej in (0, -1):
                        a, b = segs[i][ei], segs[j][ej]
                        d = math.hypot(a[0] - b[0], a[1] - b[1])
                        if d < 1.0 or d > max_gap:
                            continue
                        if best is not None and d >= best[0]:
                            continue
                        v = ((b[0] - a[0]) / d, (b[1] - a[1]) / d)
                        if cosine(end_dir(segs[i], ei), v) < cos_th:
                            continue
                        if cosine(end_dir(segs[j], ej), (-v[0], -v[1])) < cos_th:
                            continue
                        best = (d, i, ei, j, ej)
        if best is None:
            break
        d, i, ei, j, ej = best
        a = segs[i] if ei == -1 else segs[i][::-1]
        b = segs[j] if ej == 0 else segs[j][::-1]
        segs[i] = a + b
        segs.pop(j)
        joins += 1
        print("    长接续 %5.0f px  seg#%d + seg#%d" % (d, i, j))
    return segs, joins


def drop_floating(segs, max_gap=FLOAT_GAP):
    """两端都离别的线很远、又不在参照图边上 = 悬空碎线，直接删。

    区域边界是整套连通的分区线，不会凭空浮一段。已经出现过一次：厄尔丁火山西侧
    一条 116 px 的横线，是亮色山脊被当成界线，也就是之前说的「无关的线」。
    离参照图边框 28 px 以内的端点不算——那圈是参照图没盖到的海，接通不了是正常的。
    """
    pts = [densify(s, 2.0) for s in segs]
    trees = [cKDTree(np.array(p)) for p in pts]
    keep = []
    for i, s in enumerate(segs):
        free = 0
        for end in (0, -1):
            p = s[end]
            if p[1] < EDGE_M or p[1] > REF_W - EDGE_M or p[0] < EDGE_M or p[0] > REF_H - EDGE_M:
                continue
            d = min(trees[j].query(p, k=1)[0] for j in range(len(segs)) if j != i)
            if d > max_gap:
                free += 1
        if free < 2:
            keep.append(s)
        else:
            print("    删悬空碎线：%.0f px，位置 (x=%.0f, y=%.0f)" % (plen(s), s[0][1], s[0][0]))
    return keep


def kill_hairpins(segs, max_len=HAIRPIN_LEN, cos_th=HAIRPIN_COS, passes=3):
    """去掉「出去又折回来」的尖刺。

    细化会在粗线的末端和分叉处留下一个小三角，追踪时走成「进去—到尖—再出来」，
    渲染出来就是一个突兀的尖头（放大看像一个白点/小钩）。判据：相邻两条边急回
    （夹角 >134°）且其中一条短于 max_len。真界线的拐弯不会这么尖，所以不会误伤。
    """
    for _ in range(passes):
        touched = False
        for i, s in enumerate(segs):
            if len(s) < 3:
                continue
            out = [s[0]]
            k = 1
            while k < len(s) - 1:
                a, b, c = out[-1], s[k], s[k + 1]
                v1 = (b[0] - a[0], b[1] - a[1])
                v2 = (c[0] - b[0], c[1] - b[1])
                n1 = math.hypot(*v1)
                n2 = math.hypot(*v2)
                if n1 > 1e-9 and n2 > 1e-9 and min(n1, n2) <= max_len:
                    if cosine(v1, v2) < cos_th:
                        k += 1              # 跳过尖点 b
                        touched = True
                        continue
                out.append(b)
                k += 1
            out.append(s[-1])
            if len(out) >= 2:
                segs[i] = out
        if not touched:
            break
    return segs


def load_patches():
    """读手工补线。返回 [(y, x), ...] 的折线列表，坐标系与本文件内部一致。"""
    if not os.path.exists(SRC_PATCHES):
        return []
    doc = json.load(open(SRC_PATCHES, encoding="utf-8"))
    out = []
    for item in doc.get("patches", []):
        pts = [(float(y), float(x)) for y, x in item["pts"]]
        if len(pts) >= 2:
            out.append(pts)
    return out


def smooth(path, k=3):
    if len(path) < 2 * k + 1:
        return path
    ys = np.array([p[0] for p in path], float)
    xs = np.array([p[1] for p in path], float)
    ker = np.ones(2 * k + 1) / (2 * k + 1)
    ys2 = np.convolve(ys, ker, "same")
    xs2 = np.convolve(xs, ker, "same")
    ys2[:k], ys2[-k:] = ys[:k], ys[-k:]      # 两端保形，别把线头拽弯
    xs2[:k], xs2[-k:] = xs[:k], xs[-k:]
    return list(zip(ys2.tolist(), xs2.tolist()))


def rdp(pts, eps):
    """Douglas-Peucker（迭代版，避免长线递归过深）。"""
    stack = [(0, len(pts) - 1)]
    keep = {0, len(pts) - 1}
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        ax, ay = pts[i]
        bx, by = pts[j]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        best, idx = -1.0, -1
        for k in range(i + 1, j):
            px_, py_ = pts[k]
            d = math.hypot(px_ - ax, py_ - ay) if norm < 1e-9 \
                else abs(dy * (px_ - ax) - dx * (py_ - ay)) / norm
            if d > best:
                best, idx = d, k
        if best > eps:
            keep.add(idx)
            stack.append((i, idx))
            stack.append((idx, j))
    return [pts[k] for k in sorted(keep)]


# ---------------------------------------------------------------- 5. 输出
def banner(npatch):
    return """/* 区域边界数据（自动生成，勿手改）
   源：scripts/src/ref_boundaries.png（带白色省界线的海拉鲁全图）逐像素矢量化
      + scripts/src/boundary_patches.json（%d 条手工补线，补图标/地名压断的缺口）
   生成：python3 scripts/build_boundary_from_ref.py
   MAP_REGIONS：地图 lng/lat，扁平数组 [lng,lat, lng,lat, ...]，一段一条折线
   MAP_REGION_LABELS：[[lng, lat, 区域名], ...] */
""" % npatch


def recover_missed(skel, paths):
    """找回被漏掉的白线段：参照图明明有线、当前矢量没画、两端又都贴着已有线。

    为什么需要：图标 / 地名 / 湖面会把白线压断成 8–30 px 的小段。这些小段太短，
    过不了 MIN_FINAL=100 那一刀；但如果它们恰好夹在两条线之间，就是一个「看得见的缺口」。
    手工补线能补，但每加一处就得人工确认一次；这里用一个可复现的判据自动收：

      1. 不在当前矢量的覆盖范围内（按渲染宽度 5 px 遮挡、再膨胀 2 px 容差）；
      2. 长度 ≥ RECOVER_MIN_LEN；
      3. **两端都**落在已有矢量 RECOVER_END_R 以内 —— 这条挡掉浮空的地名/图标残迹；
      4. 至少一端贴着某条折线的**端点** —— 否则「与线平行、相距 6–10 px」的碎屑也会入选，
         吸附会把它整个平移过去盖在线上（两端位移方向相同就是那个症状）；
      5. 段上最远点离矢量 ≥ RECOVER_FAR —— 排除「线画粗了」蹭出来的平行碎屑；
      6. 颜色必须是中性白（R−B ≤ ROAD_RB） —— 底图上那些浅色**道路**也是白的，
         只有色差能把它们分开（道路偏暖，R−B 常在 60 以上）。这条是目视复核后才补上的：
         早一版把 Gerudo Canyon 一带的两条浅色道路当成漏画的界线收了进来。
    """
    w, h = REF_W, REF_H
    cov = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(cov)
    for p in paths:
        d.line([(x, y) for y, x in p], fill=255, width=5, joint="curve")
    cov = ndi.binary_dilation(np.asarray(cov) > 0, iterations=2)
    resid = skel & ~cov

    rgb = np.asarray(Image.open(SRC_REF).convert("RGB")).astype(np.int16)

    def dense(pts, step=0.8):
        out = []
        for i in range(len(pts) - 1):
            (y0, x0), (y1, x1) = pts[i], pts[i + 1]
            n = max(1, int(round(math.hypot(y1 - y0, x1 - x0) / step)))
            for k in range(n):
                t = k / n
                out.append((y0 + (y1 - y0) * t, x0 + (x1 - x0) * t))
        out.append(tuple(pts[-1]))
        return np.array(out)

    tree = cKDTree(np.vstack([dense(p) for p in paths]))
    ends = np.array([p[0] for p in paths] + [p[-1] for p in paths])
    etree = cKDTree(ends)
    out = []
    for q in trace_paths(resid):
        if plen(q) < RECOVER_MIN_LEN:
            continue
        if tree.query(q[0])[0] > RECOVER_END_R or tree.query(q[-1])[0] > RECOVER_END_R:
            continue
        if min(etree.query(q[0])[0], etree.query(q[-1])[0]) > RECOVER_END_R:
            continue
        if tree.query(dense(q))[0].max() < RECOVER_FAR:
            continue
        ys = np.array([int(round(p[0])) for p in q]); xs = np.array([int(round(p[1])) for p in q])
        px = rgb[np.clip(ys, 0, h - 1), np.clip(xs, 0, w - 1)]
        if float((px[:, 0] - px[:, 2]).mean()) > ROAD_RB:
            continue
        out.append([(float(y), float(x)) for y, x in q])
    return out


def bump_cache_tag():
    """把 index.html 里 data/regions.js、js/app.js、css/style.css 的 ?v= 换成构建时间戳。

    为什么需要：页面是用 file:// 打开的，没有 HTTP 缓存头，Chrome 会沿用旧文件 ——
    改完边界、重建、刷新，看到的还是上一条线。这个坑真的踩过：对着旧缓存判断
    「改了没生效」，白查了一轮；也踩过反方向的——以为对方看到的是新版本，其实是旧的。
    三个文件共用一个时间戳（= 本次 regions.js 的 mtime），不用逐个维护。
    """
    if not os.path.exists(SRC_PAGE):
        return
    html = open(SRC_PAGE, encoding="utf-8").read()
    # 时间戳取这几个文件里最新的 mtime：只认 regions.js 的话，改了 app.js 版本号不动，
    # 浏览器照样吃旧脚本——这次改红线颜色就差点被这条坑掉。
    files = [OUT_JS] + [os.path.join(ROOT, p) for p in ("js/app.js", "js/icons.js",
                                                        "css/style.css",
                                                        "data/regions-game.js",
                                                        "data/place-names.js",
                                                        "data/map-data.js")]
    tag = str(int(max(os.path.getmtime(p) for p in files if os.path.exists(p))))
    new = html
    for rel in ("data/regions.js", "data/regions-game.js", "data/place-names.js",
                "data/map-data.js", "js/app.js", "js/icons.js", "css/style.css"):
        new = re.sub(re.escape(rel) + r"(\?v=\w+)?", rel + "?v=" + tag, new)
    if new != html:
        with open(SRC_PAGE, "w", encoding="utf-8") as f:
            f.write(new)
        print("缓存标记：index.html -> ?v=%s" % tag)



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--debug", metavar="PNG", help="另存一张把线画回底图的校验图")
    ap.add_argument("--far", action="store_true",
                    help="开启长距离接续（默认关闭：会画出一堆横贯山体的假线，仅供对照）")
    args = ap.parse_args()

    mask = extract_mask(SRC_REF)
    print("白线掩码像素：%d" % int(mask.sum()))
    skel = thin(mask)
    print("骨架像素：%d" % int(skel.sum()))

    paths = trace_paths(skel)
    paths = [p for p in paths if plen(p) >= MIN_SEG]
    print("追踪折线：%d 段，总长 %.0f px" % (len(paths), sum(plen(p) for p in paths)))

    # ---------------------------------------------------------------- 清垃圾
    # 顺序很关键：**所有修剪都要在缝合之前做完**。
    # 缝合会刻意造出 6–30 px 的「连接段」（把端点拽到另一条线上），而 trim_spurs 的判据是
    # 「端点贴着别的线、走一小段就离开」——连接段正好完全符合，于是会被当成毛刺剪掉，
    # 缝合白做（这个 bug 真的发生过：吸附半径从 16 调到 30，成品一个顶点都没变）。
    #
    # 另外先清一遍悬空碎线也是必要的：否则碎片的端点会被吸附到 30 px 内的真线上，
    # 「既悬空又粘住了」，后面的悬空判定就抓不到它。
    paths = drop_floating(paths)
    paths = trim_overshoot(paths)
    paths = trim_spurs(paths)
    paths = kill_hairpins(paths)

    # ---------------------------------------------------------------- 缝合
    # 先缝合再筛选：文字/图标残迹本身很短，缝合后往往还是孤立的短段，最后一刀切掉最省事。
    # （反过来先切会让一些真实的短线段失去被接上的机会，覆盖率明显变差。）
    paths = stitch([list(p) for p in paths])
    paths, nfar = stitch_far([list(p) for p in paths], max_gap=FAR_GAP if args.far else 0.0)
    print("缝合后：%d 段（其中长接续 %d 处），总长 %.0f px"
          % (len(paths), nfar, sum(plen(p) for p in paths)))
    paths = [p for p in paths if plen(p) >= MIN_FINAL and bbox_diag(p) >= MIN_DIAG]
    paths = drop_floating(paths)
    print("清理后：%d 段，总长 %.0f px" % (len(paths), sum(plen(p) for p in paths)))

    shaped = []
    for p in paths:
        q = smooth([(float(y), float(x)) for y, x in p])
        if len(q) >= 2:
            shaped.append(q)

    # 平滑是逐点加权平均，会把刚接上的接点各拽开 1-2 px，于是再缝一遍轻的。
    shaped = stitch(shaped, e2e_steps=POST_STEPS, snap_r=POST_STEPS[-1])
    shaped = [q for q in shaped if len(q) >= 2 and plen(q) >= 12]

    # 分叉口吸附放在最后一道：它只挪端点、不加几何，必须跑在缝合之后，
    # 否则被 stitch 拉出来的接点会先被这里并掉、方向判据就失效了。
    shaped, njunc, jmv = snap_junctions(shaped, JUNC_R)
    print("分叉口吸附（自动线）：%d 个端点，最大位移 %.2f px" % (njunc, jmv))

    # 找回被漏画的白线小段：放在吸附之后，因为覆盖范围要按「已经接好的线」来算，
    # 否则刚被吸附挪走的端点会让残段判定偏掉。
    recovered = recover_missed(skel, shaped)
    if recovered:
        shaped = shaped + recovered
        print("找回漏画白线：%d 段，总长 %.0f px"
              % (len(recovered), sum(plen(q) for q in recovered)))

    final = []
    for q in shaped:
        q = rdp(q, RDP_EPS)
        if len(q) >= 2:
            final.append(q)
    shaped = final

    # 手工补线：自动流程剩下的断口（都在参照图白线被图标/地名/湖面压断处，
    # 见 scripts/src/boundary_patches.json 里逐条的说明）。补线放在最后追加，
    # 不参与上面的剪枝，免得被「悬空/毛刺」规则误删。
    patches = load_patches()
    if patches:
        shaped = shaped + patches
        print("手工补线：%d 条，总长 %.0f px" % (len(patches), sum(plen(q) for q in patches)))

    # 追加的东西（补线 / 找回段）两端必须再吸一次：上面那一轮刚把自动线的端点并走了，
    # 后加的段还停在原坐标上，于是留下 3–4 px 的半空缝（放大 20 倍看得见）。
    # 没有补线也要跑 —— 找回段同样需要接上。
    shaped, njunc2, jmv2 = snap_junctions(shaped, JUNC_R)
    print("后加段端点吸附：%d 个端点，最大位移 %.2f px" % (njunc2, jmv2))

    print("整形后：%d 段，总长 %.0f px，%d 顶点"
          % (len(shaped), sum(plen(q) for q in shaped), sum(len(q) for q in shaped)))

    lines, total = [], 0
    for q in shaped:
        arr = []
        for y, x in q:
            lng, lat = to_lnglat(y, x)
            arr.extend([round(lng, 4), round(lat, 4)])
        lines.append(arr)
        total += len(arr) // 2

    labels = json.load(open(SRC_LABELS, encoding="utf-8"))["labels"]

    body = json.dumps(lines, separators=(",", ":"))
    lbl = json.dumps(labels, ensure_ascii=False, separators=(",", ":"))
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write(banner(len(patches)))
        f.write("window.MAP_REGIONS=" + body + ";\n")
        f.write("window.MAP_REGION_LABELS=" + lbl + ";\n")
    bump_cache_tag()

    size = os.path.getsize(OUT_JS)
    print("写出 %s" % os.path.relpath(OUT_JS, ROOT))
    print("  %d 段折线 / %d 个顶点 / %d 个区域名 / %.1f KB"
          % (len(lines), total, len(labels), size / 1024.0))

    if args.debug:
        # 校验图：底图直接用参照图（已按配准参数放大），红线 = 抽出来的折线
        ref = Image.open(SRC_REF).convert("RGB")
        w = int(round(ref.width * S_REF))
        h = int(round(ref.height * S_REF))
        canvas = Image.new("RGB", (w + int(OX), h + int(OY)), (10, 10, 10))
        canvas.paste(ref.resize((w, h), Image.LANCZOS), (int(OX), int(OY)))
        dr = ImageDraw.Draw(canvas)
        for q in shaped:
            dr.line([(S_REF * x + OX, S_REF * y + OY) for y, x in q],
                    fill=(255, 40, 40), width=3, joint="curve")
        canvas.save(args.debug)
        print("校验图：%s" % args.debug)


if __name__ == "__main__":
    main()
