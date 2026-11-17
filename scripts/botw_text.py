#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""botw_text.py —— 从本地 BotW 语言包提取 msbt 文本（中文）

用法:
  python3 scripts/botw_text.py dump <msbt路径>       # 打印该 msbt 的 label -> 文本
  python3 scripts/botw_text.py grep <关键词>          # 在所有 msbt 的文本中搜索
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
from botw_romfs import extract, yaz0_decompress  # noqa: E402

CACHE = "/tmp/botw-text"


def sarc_entries(raw):
    """解析本 romfs 的小端 SARC，返回 [(name, bytes)]"""
    hs, bom, fsz, dstart, ver, _ = struct.unpack_from("<HHIIHH", raw, 4)
    assert raw[:4] == b"SARC", raw[:4]
    o = 0x14
    sh, n, key = struct.unpack_from("<HHI", raw, o + 4)
    nodes = [struct.unpack_from("<IIII", raw, o + sh + i * 16) for i in range(n)]
    sfnt = o + sh + n * 16
    hs2 = struct.unpack_from("<I", raw, sfnt + 4)[0]
    out = []
    for h, a, s, e in nodes:
        p = sfnt + hs2 + (a & 0xFFFF) * 4
        nm = raw[p:raw.index(b"\x00", p)].decode("utf-8", "replace")
        out.append((nm, raw[dstart + s:dstart + e]))
    return out


def load_messages(pack="Pack/Bootup.pack"):
    """返回 {路径: bytes}，带本地缓存。BotW 的 Pack 名与本 romfs 索引不完全对应，
    实测 Pack/Bootup.pack 内为 Message/Msg_CNzh.product.ssarc（简体中文）。"""
    cache = os.path.join(CACHE, os.path.basename(pack).replace(".pack", ""))
    os.makedirs(cache, exist_ok=True)
    stamp = os.path.join(cache, ".done")
    if os.path.exists(stamp):
        names = json.load(open(os.path.join(cache, "index.json")))
        return {n: open(os.path.join(cache, n.replace("/", "__")), "rb").read() for n in names}
    pack = extract(pack)
    inner = yaz0_decompress(sarc_entries(pack)[0][1])
    files = {}
    for name, data in sarc_entries(inner):
        if not name.endswith(".msbt"):
            continue
        files[name] = data
        open(os.path.join(cache, name.replace("/", "__")), "wb").write(data)
    json.dump(sorted(files), open(os.path.join(cache, "index.json"), "w"))
    open(stamp, "w").write("ok")
    return files


# ------------------------------------------------------------------ MSBT
def msbt_read(data):
    """解析本 romfs 的 MSBT，返回 {label: text}

    实测结构（小端）：
      LBL1: off+16 = u32 桶数, off+20 起 {u32 count, u32 off}（相对 off+16）
            标签条目 = {u8 len, char[len], u32 文本序号}
      TXT2: off+16 = u32 数量, off+20 起 u32 偏移（相对 off+16），UTF-16LE
    """
    assert data[:8] == b"MsgStdBn"
    out = {}
    lbl = data.find(b"LBL1")
    txt = data.find(b"TXT2")
    if lbl < 0 or txt < 0:
        return out
    n = struct.unpack_from("<I", data, lbl + 16)[0]
    table = lbl + 20
    bbase = lbl + 16
    n_txt = struct.unpack_from("<I", data, txt + 16)[0]
    tbase = txt + 20
    sbase = txt + 16  # 实测：字符串基址比偏移表早 4 字节
    offs = [struct.unpack_from("<I", data, tbase + 4 * i)[0] for i in range(n_txt)]

    def text(i):
        if i >= len(offs):
            return None
        p = sbase + offs[i]
        e = p
        while e + 1 < len(data) and data[e:e + 2] != b"\x00\x00":
            e += 2
        return data[p:e].decode("utf-16-le", "replace")

    for b in range(n):
        cnt, boff = struct.unpack_from("<II", data, table + 8 * b)
        p = bbase + boff
        for _ in range(cnt):
            ln = data[p]
            label = data[p + 1:p + 1 + ln].decode("utf-8", "replace")
            idx = struct.unpack_from("<I", data, p + 1 + ln)[0]
            out[label] = text(idx)
            p += 1 + ln + 4
    return out


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    files = load_messages()
    if cmd == "files":
        for k in sorted(files):
            print(len(files[k]), k)
    elif cmd == "dump":
        tgt = sys.argv[2]
        msgs = msbt_read(files[tgt])
        for k, v in list(msgs.items()):
            print(k, "=", v)
    elif cmd == "grep":
        kw = sys.argv[2]
        for k, data in sorted(files.items()):
            try:
                msgs = msbt_read(data)
            except Exception:
                continue
            for lab, v in msgs.items():
                if v and kw in v:
                    print("%-45s %-22s %s" % (k, lab, v))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
