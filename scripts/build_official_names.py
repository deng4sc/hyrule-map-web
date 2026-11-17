#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_official_names.py —— 从本地游戏语言包生成「英文 → 简体官方译名」对照表

数据来源（全部来自 /Applications/Breath of the Wild.app 的 romfs）：
  Pack/Bootup.pack       → Message/Msg_CNzh.product.ssarc（简体中文）
  Pack/Bootup_TWzh.pack  → Message/Msg_USen.product.ssarc（英文）
注意：本 romfs 是重打包的，索引里的 Pack 名与内容不完全对应，实测对应关系见 PACKS。

输出 data/official-zh.json：{"英文名": "官方简中名"}
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import botw_text as bt  # noqa: E402

PACKS = {"zh": "Pack/Bootup.pack", "en": "Pack/Bootup_TWzh.pack"}
# 只取做「地名」用的 msbt；Dungeon.msbt 里的 xxx_sub 是试炼名，不是地点名
SOURCES = {
    "StaticMsg/LocationMarker.msbt": ("",),
    "StaticMsg/Dungeon.msbt": ("_master",),
}


def collect(lang):
    files = bt.load_messages(PACKS[lang])
    out = {}
    for path, suffixes in SOURCES.items():
        raw = files.get(path)
        if not raw:
            continue
        msgs = bt.msbt_read(raw)
        for label, text in msgs.items():
            if suffixes and not any(label.endswith(s) for s in suffixes):
                continue
            if text:
                out[label] = text.strip()
    return out


def main():
    zh, en = collect("zh"), collect("en")
    pairs = {}
    conflicts = 0
    for label, en_name in en.items():
        zh_name = zh.get(label)
        if not zh_name:
            continue
        # Dungeon.msbt 里的神庙名不带 "Shrine"/"神庙"，补齐标准写法，
        # 以便与 zeldamaps 的 "Kihiro Moh Shrine" 这类英文名对齐
        if re.match(r"^Dungeon\d+_master$", label):
            if not en_name.endswith(" Shrine"):
                en_name += " Shrine"
            if not zh_name.endswith("神庙"):
                zh_name += "神庙"
        if en_name in pairs and pairs[en_name] != zh_name:
            conflicts += 1
        pairs[en_name] = zh_name
    out = os.path.join(ROOT, "data", "official-zh.json")
    json.dump(pairs, open(out, "w"), ensure_ascii=False, indent=0, sort_keys=True)
    print("label 数 zh=%d en=%d，生成对照 %d 条，冲突 %d" % (len(zh), len(en), len(pairs), conflicts))
    print("->", out)


if __name__ == "__main__":
    main()
