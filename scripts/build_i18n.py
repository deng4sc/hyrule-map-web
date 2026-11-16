# -*- coding: utf-8 -*-
"""把 zeldamaps 的原始数据整理成本地站点使用的紧凑数据集。

输出 data/map-data.json：
{
  "meta":   {...},                 # 视图边界 / 缩放 / 瓦片参数
  "cats":   [{id,name,en,parent,color,zoom,icon}],
  "names":  ["中文名", ...],        # 去重名称（与 en 平行）
  "en":     ["English", ...],
  "descs":  ["中文说明", ...],      # 去重说明（仅人类可读）
  "markers":[[id,catIdx,nameIdx,x,y,descIdx,flags]]
}
flags 位：1=空中(呀哈哈) 2=需搬运 4=隐形
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from zh_places import SHRINES, TOWERS, STABLES, PLACES, QUESTS, MEMORIES, BOOKS, MISC
from zh_items import WEAPONS, BOWS, SHIELDS, RODS, ARMOR, MATERIALS, RUPEES, ARROWS, ENEMIES

CAT_ZH = {
    "1901": "兴趣点", "1902": "装备", "1903": "武器", "1904": "弓与箭",
    "1905": "盾牌", "1906": "防具", "1910": "物品", "1911": "食材（兽肉）",
    "1912": "食材（鱼类）", "1913": "草药", "1914": "蘑菇", "1915": "素材",
    "1916": "呀哈哈种子", "1920": "地点", "1921": "村落", "1922": "城镇",
    "1923": "希卡塔", "1924": "复苏神庙", "1925": "试炼神庙", "1926": "神兽",
    "1927": "时光之神殿", "1930": "敌人", "1931": "敌人营地", "1932": "守护者",
    "1933": "首领", "1934": "回忆", "1935": "支线任务", "1936": "可破坏墙壁",
    "1937": "精灵泉", "1938": "驿站", "1939": "巫师", "1940": "莱尼尔",
    "1941": "岩石巨人", "1942": "西诺克斯", "1943": "宝箱（非装备）",
    "1944": "宝箱（装备）", "1945": "蓝兔", "1946": "日记与书籍",
    "1947": "莫尔德拉格", "1948": "锅", "1949": "女神像", "1950": "研究所",
}

DESC_ZH = {
    "(Unlit.)": "（未点燃）",
    "A mineral deposit resembling a cairn rests at Mount Hylia's peak.": "海利亚山顶有一处形似石堆的矿脉。",
    "Appears here at night.": "夜间在此出现。",
    'Expansion Pack 1. Component of "EX Treasure" side quests.': "DLC 第 1 弹。「EX 宝藏」系列支线的组成部分。",
    'Expansion Pack 1. Side Quest "EX Treasure: Ancient Mask".': "DLC 第 1 弹。支线任务「EX 宝藏：古代面具」。",
    'Expansion Pack 1. Side Quest "EX Treasure: Fairy Clothes".': "DLC 第 1 弹。支线任务「EX 宝藏：妖精之衣」。",
    'Expansion Pack 1. Side Quest "EX Treasure: Phantasma".': "DLC 第 1 弹。支线任务「EX 宝藏：幻影」。",
    'Expansion Pack 1. Side Quest "EX Treasure: Strange Mask".': "DLC 第 1 弹。支线任务「EX 宝藏：奇异面具」。",
    'Expansion Pack 1. Side Quest "EX Treasure: Twilight Relic".': "DLC 第 1 弹。支线任务「EX 宝藏：黄昏遗物」。",
    'Expansion Pack 2. Component of "EX Treasure" side quests.': "DLC 第 2 弹。「EX 宝藏」系列支线的组成部分。",
    'Expansion Pack 2. Side Quest "EX Ancient Horse Rumors".': "DLC 第 2 弹。支线任务「EX 古代马的传闻」。",
    'Expansion Pack 2. Side Quest "EX Royal Guard Rumors".': "DLC 第 2 弹。支线任务「EX 近卫兵的传闻」。",
    'Expansion Pack 2. Side Quest "EX Teleportation Rumors!".': "DLC 第 2 弹。支线任务「EX 传送的传闻！」。",
    'Expansion Pack 2. Side Quest "EX Treasure: Dark Armor".': "DLC 第 2 弹。支线任务「EX 宝藏：暗黑铠甲」。",
    'Expansion Pack 2. Side Quest "EX Treasure: Garb of the Winds".': "DLC 第 2 弹。支线任务「EX 宝藏：风之衣」。",
    'Expansion Pack 2. Side Quest "EX Treasure: Merchant Hood".': "DLC 第 2 弹。支线任务「EX 宝藏：商人兜帽」。",
    'Expansion Pack 2. Side Quest "EX Treasure: Usurper King".': "DLC 第 2 弹。支线任务「EX 宝藏：篡位之王」。",
    "Expansion Pass Bonus.": "DLC 季票特典。",
    "Five Explosive Barrels are located here.": "此处有 5 个爆炸桶。",
    "Five red Bokoblins, two are atop platforms.": "5 只红色波克布林，其中 2 只在平台上。",
    "Four Explosive Barrels are located here.": "此处有 4 个爆炸桶。",
    "Four red Bokoblins, one is atop a platform.": "4 只红色波克布林，其中 1 只在平台上。",
    "Gottah's quest": "戈塔的支线任务",
    "Hestu Location": "海斯图所在位置",
    "Just a tower for Link to climb.": "只是一座林克可攀爬的塔。",
    "Just a tower that Link can climb.": "只是一座林克可攀爬的塔。",
    "Outside of the dilapidated house, containing 2 Rock Salts.": "破旧房屋外，内有 2 份岩盐。",
    "Parisse side quest": "帕里斯支线任务",
    "Pink flower, unidentified": "粉色花，尚未确认",
    "Red Bokoblin.": "红色波克布林。",
    "There are two Tree Branches near the cliff here.": "此处崖边有 2 根树枝。",
    "This is not the actual side quest name. We need to confirm in-game. -Josh": "此非实际支线任务名，需在游戏内确认。（Josh 注）",
    "Three Boars.": "3 只野猪。",
    "Three Keese appear here at night.": "夜间此处会出现 3 只蝙蝠。",
    "Three Stal Bokoblins appear here at night.": "夜间此处会出现 3 只骷髅波克布林。",
    "Three Stal Bokoblins spawn here at night.": "夜间此处会刷出 3 只骷髅波克布林。",
    "Three red Bokoblins": "3 只红色波克布林",
    "Three red Bokoblins\r\nOne blue Bokoblin\r\nOne Keese": "3 只红色波克布林\n1 只蓝色波克布林\n1 只蝙蝠",
    "Three red Bokoblins. Campfire is lit.": "3 只红色波克布林。篝火已点燃。",
    "Treasure Chests Inside": "内部有宝箱",
    "Two Boulders atop the cliff.": "崖顶有 2 块巨石。",
    "Two Chuchus appear here.": "此处会出现 2 只史莱姆。",
    "Two Explosive Barrels.": "2 个爆炸桶。",
    "Two Keese appear here at night.": "夜间此处会出现 2 只蝙蝠。",
    "Two Keese spawn here at night.": "夜间此处会刷出 2 只蝙蝠。",
    "Two Stal Bokoblins appear here at night.": "夜间此处会出现 2 只骷髅波克布林。",
    "Two White Chuchus": "2 只白色史莱姆",
    "Two White Chuchus are found here.": "此处有 2 只白色史莱姆。",
    "Two mineral deposits are located here. One contains a Sapphire and Flint, the other contains an Amber.":
        "此处有 2 处矿脉：一处产蓝宝石与燧石，另一处产琥珀。",
    "Two mineral deposits, one contains Flint, the other contains a Topaz and an Amber.":
        "此处有 2 处矿脉：一处产燧石，另一处产黄玉与琥珀。",
    "Two pigeons": "2 只鸽子",
    "Two pigeons appear here": "此处会出现 2 只鸽子",
    "Two pigeons.": "2 只鸽子。",
    "Two pushable boulders are situated on a ledge here.": "此处平台上有 2 块可推动的巨石。",
    "Two red Bokoblins": "2 只红色波克布林",
    "Two red Bokoblins (NOT a campsite)": "2 只红色波克布林（非营地）",
    "Two red Bokoblins appear here.": "此处会出现 2 只红色波克布林。",
    "Two red Bokoblins appear here. The Campfire is lit.": "此处会出现 2 只红色波克布林。篝火已点燃。",
    "Unknown contents.": "内容未知。",
    "Unknown number": "数量未知",
    "Ze Kasho Apparatus": "泽·卡肖神庙的装置",
}

NAME_ZH = {}
for d in (SHRINES, TOWERS, STABLES, PLACES, QUESTS, MEMORIES, BOOKS, MISC,
          WEAPONS, BOWS, SHIELDS, RODS, ARMOR, MATERIALS, RUPEES, ARROWS, ENEMIES):
    NAME_ZH.update(d)

# 官方简中译名优先于手写音译。来源：本地游戏语言包
# （Pack/Bootup.pack = Msg_CNzh，Pack/Bootup_TWzh.pack = Msg_USen），
# 由 scripts/build_official_names.py 生成 data/official-zh.json。
_OFFICIAL = os.path.join(ROOT, "data", "official-zh.json")
if os.path.exists(_OFFICIAL):
    with open(_OFFICIAL, encoding="utf-8") as _f:
        NAME_ZH.update(json.load(_f))

RE_GAMEID = re.compile(r"^\s*Game ?ID", re.I)
RE_LIT = re.compile(r"^\s*(Lit|Unlit)\.?\s*$", re.I)
RE_PLACE = re.compile(r"PlacementType:\s*(\w+)\s*-\s*KorokLift:\s*(\d)\s*-\s*Invisible:\s*(\d)")

# 源站 categories 的 img 字段与图标字体里的 class 名不完全一致，做等价映射
ICON_ALIAS = {
    "BotW_Cooking": "BotW_Cooking_Pot",
    "BotW_Goddess": "BotW_Goddess_Statue",
    "BotW_Meat": "BotW_Beef",
    "BotW_Herb": "BotW_Herbs",
    "BotW_Mushroom": "BotW_Mushrooms",
    "BotW_Farm": "BotW_Village",
    "BotW_Shrine-of-Resurrection": "BotW_Shrines-of-Trials",
}

# 源站把岩石巨人 / 莫尔德拉格都归到通用「Boss」图标，字体里有各自的图形
ICON_BY_CAT = {
    "1941": "BotW_Icon_Talus",
    "1947": "BotW_Icon_Molduga",
}

# 分类配色覆盖：
#   呀哈哈种子 —— 源站归在「物品」绿色下，游戏内是金黄色
#   神庙       —— 源站归在「地点」紫色下，游戏内地图上是琥珀色，也是全图最醒目的一类
COLOR_OVERRIDE = {
    "1916": "#f5d13b",   # 呀哈哈种子
    "1924": "#f0a63c",   # 复苏神庙
    "1925": "#f0a63c",   # 试炼神庙
}


def main():
    raw_markers = json.load(open(os.path.join(ROOT, "data", "markers.json")))
    raw_cats = json.load(open(os.path.join(ROOT, "data", "categories.json")))
    raw_map = json.load(open(os.path.join(ROOT, "data", "map.json")))
    raw_cont = json.load(open(os.path.join(ROOT, "data", "container.json")))

    # --- 分类（按树序重排）---
    by_parent = {}
    for c in raw_cats:
        by_parent.setdefault(c["parent_id"], []).append(c)
    ordered = []

    def walk(parent):
        for c in by_parent.get(parent, []):
            ordered.append(c)
            walk(c["id"])

    walk(None)
    for c in raw_cats:  # 兜底：孤儿分类
        if c not in ordered:
            ordered.append(c)

    cats, cat_index = [], {}
    dropped = set()
    for c in ordered:
        # 源站把这 10 个分类标成 visible=false，一个点位都没收到（食材、防具、城镇、
        # 复苏神庙、时之神殿、首领等，游戏机制决定它们没有固定坐标）。
        # 面板上直接不列出来，避免出现一排「未收录」的空分类。
        if str(c.get("visible", "1")).lower() in ("false", "0"):
            dropped.add(c["id"])
            continue
        cat_index[c["id"]] = len(cats)
        cats.append({
            "id": c["id"],
            "name": CAT_ZH.get(c["id"], c["name"]),
            "en": c["name"],
            "parent": cat_index.get(c["parent_id"]) if c["parent_id"] else None,
            "color": COLOR_OVERRIDE.get(c["id"], c.get("color") or "#8e72b9"),
            "zoom": int(c.get("visible_zoom") or 0),
            "icon": ICON_BY_CAT.get(c["id"], ICON_ALIAS.get(c.get("img") or "", c.get("img") or "")),
            "checked": bool(c.get("default_checked", True)),
        })

    # --- 名称 / 描述池 ---
    name_pool, name_idx = [], {}
    desc_pool, desc_idx = [], {}
    untranslated = set()

    markers = []
    skipped_pts = 0
    for m in raw_markers:
        # 兜底：被移除分类若仍有点位，一并跳过，避免落到 cat 0 上显示成「兴趣点」
        if m["markerCategoryId"] in dropped:
            skipped_pts += 1
            continue
        nm = m["name"]
        if nm not in name_idx:
            name_idx[nm] = len(name_pool)
            zh = NAME_ZH.get(nm)
            if zh is None:
                untranslated.add(nm)
                zh = nm
            name_pool.append({"zh": zh, "en": nm})

        d = m["description"] or ""
        flags = 0
        dzh = ""
        mp = RE_PLACE.search(d)
        if mp:
            if mp.group(1) == "Air":
                flags |= 1
            if mp.group(2) == "1":
                flags |= 2
            if mp.group(3) == "1":
                flags |= 4
        elif d.strip() and not RE_GAMEID.match(d):
            key = ("lit" if RE_LIT.match(d) else "text", d)
            if key not in desc_idx:
                desc_idx[key] = len(desc_pool)
                if RE_LIT.match(d):
                    desc_pool.append("已点燃" if d.strip().lower().startswith("lit") else "未点燃")
                else:
                    desc_pool.append(DESC_ZH.get(d, d))
            dzh = desc_idx[key]
        desc_i = dzh if isinstance(dzh, int) else -1

        markers.append([
            int(m["id"]),
            cat_index.get(m["markerCategoryId"], 0),
            name_idx[nm],
            round(float(m["x"]), 4),
            round(float(m["y"]), 4),
            desc_i,
            flags,
        ])

    sub = raw_map[0]["subMap"][0]
    meta = {
        "game": raw_cont[0]["name"],
        "gameZh": "塞尔达传说：旷野之息",
        "mapName": sub["name"],
        "tileURL": sub["tileURL"].strip("/"),
        "tileExt": sub["tileExt"],
        "tileSize": int(raw_cont[0]["tileSize"]),
        "minZoom": 2,
        "maxZoom": int(raw_map[0]["maxZoom"]),
        "bounds": [
            [float(raw_cont[0]["boundBottomX"]), float(raw_cont[0]["boundBottomY"])],
            [float(raw_cont[0]["boundTopX"]), float(raw_cont[0]["boundTopY"])],
        ],
        "center": [float(raw_cont[0]["centerY"]), float(raw_cont[0]["centerX"])],
        "bgColor": raw_cont[0]["bgColor"],
        "copyright": raw_map[0]["mapCopyright"],
        "mapper": re.sub(r"<[^>]+>", "", sub["mapMapper"]),
    }

    out = {
        "meta": meta,
        "cats": cats,
        "names": [p["zh"] for p in name_pool],
        "ens": [p["en"] for p in name_pool],
        "descs": desc_pool,
        "markers": markers,
    }
    dst = os.path.join(ROOT, "data", "map-data.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    print(f"分类 {len(cats)}（移除空分类 {len(dropped)} 个，跳过点位 {skipped_pts}）"
          f" | 唯一名称 {len(name_pool)} | 说明 {len(desc_pool)} | 标记 {len(markers)}")
    print(f"输出 {dst}  {os.path.getsize(dst)/1024:.0f} KB")
    if untranslated:
        print(f"\n未翻译名称 {len(untranslated)} 条：")
        for n in sorted(untranslated):
            print("  -", n)

    # --- 内联字体图标 CSS：file:// 直开也不会被 CORS 拦住 ---
    import base64
    icons = json.load(open(os.path.join(HERE, "icons-map.json"), encoding="utf-8"))
    font_path = os.path.join(ROOT, "fonts", "icomoon.woff")
    font_b64 = base64.b64encode(open(font_path, "rb").read()).decode()
    css = [
        "/* 图标字体：base64 内联，保证双击 index.html 直接打开也能渲染 */",
        "@font-face{font-family:'zm-icons';src:url(data:font/woff;base64," + font_b64 +
        ") format('woff');font-weight:normal;font-style:normal;font-display:block}",
        "[class^='icon-'],[class*=' icon-']{font-family:'zm-icons'!important;speak:never;"
        "font-style:normal;font-weight:normal;font-variant:normal;text-transform:none;"
        "line-height:1;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale}",
    ]
    for k in sorted(icons):
        css.append("." + k + ":before{content:'\\" + icons[k] + "'}")
    with open(os.path.join(ROOT, "css", "icons.css"), "w", encoding="utf-8") as f:
        f.write("\n".join(css))
    print(f"图标 CSS: {len(icons)} 个字形, {(len(font_b64)/1024):.0f} KB 内联")

    # --- 数据落成 JS，绕开 file:// 的 fetch 限制 ---
    js_path = os.path.join(ROOT, "data", "map-data.js")
    with open(js_path, "w", encoding="utf-8") as f:
        f.write("window.MAP_DATA=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";")
    print(f"数据脚本: {os.path.getsize(js_path)/1024:.0f} KB")


if __name__ == "__main__":
    main()
