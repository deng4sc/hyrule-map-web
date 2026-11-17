#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成分级地名数据：data/place-names.js

数据来源
    scripts/src/botwmap_regions.js  ← github.com/yalincc/BOTWmap  app/js/regions.js
                                      539 条地名，中英对照，自带 5 级分层
                                      原文注释：「译名以游戏官方简体中文/英文版为准」
    scripts/src/locations.json      ← objmap 的 map_summary/MainField/static.json
                                      622 个官方地名锚点（带游戏自己的 ShowLevel）
    scripts/src/LocationMarker.json  ← objmap 的 text/StaticMsg/LocationMarker.json
                                      MessageID → 官方英文名

坐标换算（与区域边界是同一套，已用 15 座塔定死）
    源数据用的是 24000x20000 逻辑画布，px 与游戏平面坐标严格 2:1：
        X = px / 2 - 6000        Z = px / 2 - 5000
    lng = 128 + X/64             lat = -128 - Z/64
    ✔ 用 531 对同名地标与官方锚点做过核对：残差 p50 0.20 / p100 0.73（z4 像素）。
      按 2px=1单位 直接换算，100% 落在 1 px 内，所以这一层坐标与边界线同源同精度。

中文译名的独立核对
    用 zeldawiki.wiki 的 BotW 地名翻译表（渲染后 HTML）做第三方对照：
    46 条可对照样本里 39 条与本数据完全一致（85%），7 条差异均为单字或命名流派，
    例如 Necluda：zeldawiki 作「哈特尔」，本数据作「内卡鲁达」。

为什么不用 objmap 那 622 条自己的中文
    那套只有英文；拿我们自己 3933 条点位表去匹配中文，命中率 1%（7/622）。
    不机翻——634 个专名机翻出来的中文没有一条能复核。

分层 → 显示时机（zoom）
    源数据的 r1/r2/r3/r4 对应游戏 ShowLevel 1/2/4/8。
    r1（8 个"XX地区"）与地图上 15 个塔域名语义重复，跳过不渲染，避免同一块地上两行字。
    r2 → zoom>=4   24 条地形区（海布拉山脉、格鲁德沙漠…）
    r3 → zoom>=5   362 条细地名（游戏 L4）
    r4 → zoom>=7   134 条更细（游戏 L8 + 城堡内部）
    r5 → zoom>=7   11 条海拉鲁城堡内部房间名
    逐级累加显示，和游戏内地图放大时的行为一致。
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_BM = os.path.join(ROOT, "scripts", "src", "botwmap_regions.js")
SRC_LOC = os.path.join(ROOT, "scripts", "src", "locations.json")
SRC_MSG = os.path.join(ROOT, "scripts", "src", "LocationMarker.json")
OUT = os.path.join(ROOT, "data", "place-names.js")

# 源数据分层 → 首次显示的 zoom（仅在官方 ShowLevel 缺失时兜底）
LEVEL_ZOOM = {"r1": 3, "r2": 4, "r3": 5, "r4": 7, "r5": 7}
SKIP_LEVELS = {"r1"}          # 与 15 个塔域名重复，不渲染

# 术语由产品侧定：源表（与游戏官方一致）把 "Great Fairy Fountain" 译作「大精灵之泉」，
# 本站统一叫「精灵泉」，与分类面板那一行的叫法保持一致。
# 放在这里而不是改 src/botwmap_regions.js —— 源文件要保持可回溯，重跑脚本也不会盖回去。
NAME_FIX = {"大精灵之泉": "精灵泉"}

# 游戏自己的 ShowLevel → 首次显示的 zoom。这是最权威的分层：
# objmap 从游戏地图里读出来的，622 个锚点里 1/2/4/8 各有 8/24/483/107 条。
SHOW_ZOOM = {1: 2, 2: 4, 4: 5, 8: 7}

# 海拉鲁城堡内部的房间名（源数据 r5，11 条）。游戏里只有在城堡内景图上才显示，
# 我们的叠加层没法复现那个上下文，所以一律压到最高一级；否则它们会在 zoom 5
# 跟护城河、堡垒外围的名字挤成一团（实测过，糊成一片）。
CASTLE_INTERIOR_LEVEL = "r5"
CASTLE_INTERIOR_ZOOM = 7

# 官方 ShowLevel 缺失、但明显属于头等地标的名字，手工提到该层级。
# 只有这一条：海拉鲁城堡在地图上一眼就该看到，源数据给的是 r4（zoom 7）。
TIER_OVERRIDE = {"hyrule castle": 5}


def to_lnglat(px, py):
    """24000x20000 逻辑画布 → lng/lat。2 px = 1 游戏单位，已用 531 对地标验证。"""
    X = px / 2.0 - 6000.0
    Z = py / 2.0 - 5000.0
    return 128.0 + X / 64.0, -128.0 - Z / 64.0


def game_to_lnglat(X, Z):
    """游戏平面坐标 → lng/lat（与区域边界同一套换算）。注意别和上面的画布换算搞混。"""
    return 128.0 + X / 64.0, -128.0 - Z / 64.0


def load_source():
    raw = open(SRC_BM, encoding="utf-8").read()
    m = re.search(r"var BOTW_REGIONS\s*=\s*(\[.*?\])\s*;", raw, re.S)
    if not m:
        raise SystemExit("没在 %s 里找到 BOTW_REGIONS" % SRC_BM)
    return json.loads(m.group(1))


def verify(items):
    """拿同名地标跟官方锚点对一遍，确认 2px=1单位 没有位移。"""
    loc = json.load(open(SRC_LOC, encoding="utf-8"))["locations"]
    msg = json.load(open(SRC_MSG, encoding="utf-8"))
    anchor = {}
    for e in loc:
        en = msg.get(e["id"])
        if isinstance(en, str) and en.strip():
            anchor.setdefault(en.strip().lower(), []).append((e["X"], e["Z"]))

    byen = {}
    for d in items:
        byen.setdefault(d["en"].strip().lower(), []).append(d)

    res = []
    for k in set(byen) & set(anchor):
        used = set()
        for d in byen[k]:
            X = d["px"][0] / 2.0 - 6000.0
            Z = d["px"][1] / 2.0 - 5000.0
            best = None
            for j, (ax, az) in enumerate(anchor[k]):
                if j in used:
                    continue
                dd = ((X - ax) ** 2 + (Z - az) ** 2) ** 0.5
                if best is None or dd < best[0]:
                    best = (dd, j)
            if best:
                used.add(best[1])
                res.append(best[0])
    res.sort()
    n = len(res)
    if not n:
        return 0, 0, 0
    return n, res[n // 2], res[-1]


def load_official_levels():
    """官方锚点：英文名 → 游戏 ShowLevel（同名多条取最小，最早出现为准）。"""
    loc = json.load(open(SRC_LOC, encoding="utf-8"))["locations"]
    msg = json.load(open(SRC_MSG, encoding="utf-8"))
    off = {}
    for e in loc:
        en = msg.get(e["id"])
        if isinstance(en, str) and en.strip():
            k = en.strip().lower()
            off[k] = min(off.get(k, 99), e["lv"])
    return off


# 海拉鲁城堡这个标签，源数据给的点在城堡正南的护城河上（Z≈-611，而城堡本体的
# 12 个房间锚点都在 Z -770…-1190），画出来就是一行字浮在水面。游戏里那张图上并没有
# 单独给城堡一个锚点，所以改成用「城堡内部房间锚点的重心」定位——自动算，不手调。
CASTLE_KEY = "hyrule castle"
CASTLE_ID_PREFIX = "HyruleCastle_"


def castle_center():
    """城堡内部房间锚点的重心（游戏平面坐标）。找不到就返回 None。"""
    loc = json.load(open(SRC_LOC, encoding="utf-8"))["locations"]
    pts = [(e["X"], e["Z"]) for e in loc if str(e["id"]).startswith(CASTLE_ID_PREFIX)]
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), len(pts)


def main():
    items = load_source()
    print("源地名 %d 条" % len(items))

    n, p50, pmax = verify(items)
    print("坐标核对：%d 对同名地标  p50 %.2f px  max %.2f px（z4 像素）" % (n, p50, pmax))

    off = load_official_levels()
    print("官方 ShowLevel 覆盖 %d 个英文名" % len(off))

    # 分层统计（源数据）
    cnt = {}
    for d in items:
        cnt[d["lv"]] = cnt.get(d["lv"], 0) + 1
    print("源分层：" + "  ".join("%s=%d" % (k, cnt[k]) for k in sorted(cnt)))

    # 去重 + 定层级：同一英文名在多个层级出现（作者为避让做过二次摆位），
    # 只保留最早出现的那个；层级优先取官方 ShowLevel，缺失时用源分层兜底。
    seen = {}
    from_official = 0
    for d in items:
        if d["lv"] in SKIP_LEVELS:
            continue
        k = d["en"].strip().lower()
        if d["lv"] == CASTLE_INTERIOR_LEVEL:
            z = CASTLE_INTERIOR_ZOOM
        elif k in off:
            if off[k] == 1:       # 官方 L1 就是那 8 个"XX地区"，同样跳过
                continue
            z = SHOW_ZOOM[off[k]]
            from_official += 1
        else:
            z = LEVEL_ZOOM[d["lv"]]
        z = TIER_OVERRIDE.get(k, z)
        if k not in seen or z < seen[k]["z"]:
            seen[k] = {"z": z, "d": d}

    rows = []
    for k, v in seen.items():
        d = v["d"]
        lng, lat = to_lnglat(d["px"][0], d["px"][1])
        if k == CASTLE_KEY:
            cc = castle_center()
            if cc:
                lng, lat = game_to_lnglat(cc[0], cc[1])
                print("  海拉鲁城堡改锚城堡房间重心：X=%.0f Z=%.0f（%d 个房间）→ (%.3f, %.3f)"
                      % (cc[0], cc[1], cc[2], lng, lat))
        rows.append((round(lng, 3), round(lat, 3), NAME_FIX.get(d["n"], d["n"]), v["z"]))

    # 城堡内部房间名可能在源数据里还有一条低层级的重复项（「二殿」「三殿」就是），
    # 去重会把它们拉回 zoom 5。按名字再压一遍，保证只在最高一级出现。
    interior = {d["n"] for d in items if d["lv"] == CASTLE_INTERIOR_LEVEL}
    forced = 0
    for i, r in enumerate(rows):
        if r[2] in interior and r[3] != CASTLE_INTERIOR_ZOOM:
            rows[i] = (r[0], r[1], r[2], CASTLE_INTERIOR_ZOOM)
            forced += 1
    if forced:
        print("城堡内部房间名压到 z%d：%d 条（%s）" % (CASTLE_INTERIOR_ZOOM, forced,
              "、".join(sorted(n for n in interior if any(r[2] == n for r in rows)))))
    rows.sort(key=lambda r: (r[3], r[2]))

    byz = {}
    for r in rows:
        byz[r[3]] = byz.get(r[3], 0) + 1
    print("去重后 %d 条（其中 %d 条的层级取自官方 ShowLevel）：" % (len(rows), from_official) +
          "  ".join("z%d=%d" % (z, byz[z]) for z in sorted(byz)))

    # 抽查几个以肉眼可核的地标
    for want in ("海拉鲁城堡", "初始台地", "死亡之山", "阿卡莱古代研究所", "格鲁德小镇"):
        for r in rows:
            if r[2] == want:
                print("  抽查 %-10s → (%.3f, %.3f)  z%d" % (r[2], r[0], r[1], r[3]))
                break

    body = ",\n".join(
        '  [%s, %s, "%s", %d]' % (r[0], r[1], r[2].replace('"', '\\"'), r[3]) for r in rows
    )
    js = (
        "/* 分级地名（自动生成，勿手改）\n"
        "   源：scripts/src/botwmap_regions.js（yalincc/BOTWmap，539 条中英对照，自带 L1/L2/L4/L8 分层）\n"
        "   坐标：逻辑画布 24000x20000，严格 2px = 1 游戏单位；X = px/2-6000, Z = px/2-5000\n"
        "         与官方锚点 531 对同名地标核对，残差 p50 %.2f px / max %.2f px（z4）\n"
        "   格式：[lng, lat, 名称, 首次显示的 zoom]；逐级累加，zoom>=该值才出现。\n"
        "   译名第三方核对：zeldawiki BotW 地名翻译表，46 条可对照样本 39 条一致（85%%）。\n"
        "   生成：scripts/build_place_names.py */\n"
        "window.MAP_PLACES = [\n" % (p50, pmax)
    ) + body + "\n];\n"
    open(OUT, "w", encoding="utf-8").write(js)
    print("写出 %s  %.1f KB" % (os.path.relpath(OUT, ROOT), os.path.getsize(OUT) / 1024.0))


if __name__ == "__main__":
    main()
