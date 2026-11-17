#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
botw_romfs.py —— 从本地 BotW 安装目录读取 romfs 资源的工具集

用法:
  python3 scripts/botw_romfs.py index                      # 列出索引统计
  python3 scripts/botw_romfs.py find <子串>                # 按路径子串搜索
  python3 scripts/botw_romfs.py get <路径> <输出文件>       # 抽取（自动 Yaz0 解压）
  python3 scripts/botw_romfs.py byml <路径>                # 打印 BYML 内容(JSON)

格式要点（已实测）：
  runtime-index.bin: magic "TOTKRFS1" + u64 count + u64 strtab_off
                     随后 24 字节记录 {u32 nameOff, u32 nameLen, u64 dataOff, u64 size}
                     nameOff 相对 strtab_off（strtab_off 实测 0xF08B8，记录起点 0x28）
  romfs.bin        : dataOff 为文件绝对偏移；多数资源以 Nintendo Yaz0 压缩
"""
import json
import os
import struct
import sys

APP = "/Applications/Breath of the Wild.app"
INDEX = os.path.join(APP, "Contents/Resources/totk/extracted/botw160/romfs/runtime-index.bin")
ROMFS = os.path.join(APP, "Contents/Helpers/GameData-botw160.bundle/Contents/Resources/romfs.bin")


# ---------------------------------------------------------------- 索引
def load_index():
    d = open(INDEX, "rb").read()
    assert d[:8] == b"TOTKRFS1", "索引 magic 不符"
    count, strtab = struct.unpack_from("<QQ", d, 8)
    rows, o = [], 0x28
    while o + 24 <= strtab:
        a, b = struct.unpack_from("<II", d, o)
        doff, size = struct.unpack_from("<QQ", d, o + 8)
        if b == 0 or a + b > len(d) - strtab:
            break
        name = d[strtab + a:strtab + a + b - 1].decode("utf-8", "replace")
        if not name or not all(32 <= ord(c) < 127 for c in name):
            break
        rows.append((name, doff, size))
        o += 24
    return rows


# ---------------------------------------------------------------- Yaz0
def yaz0_decompress(src):
    if src[:4] != b"Yaz0":
        return src
    out_size = struct.unpack_from(">I", src, 4)[0]
    out = bytearray(out_size)
    i, o = 16, 0
    while o < out_size:
        code = src[i]
        i += 1
        for bit in range(8):
            if o >= out_size:
                break
            if code & (0x80 >> bit):
                out[o] = src[i]
                i += 1
                o += 1
            else:
                b1, b2 = src[i], src[i + 1]
                i += 2
                dist = ((b1 & 0x0F) << 8) | b2
                n = b1 >> 4
                if n == 0:
                    n = src[i] + 0x12
                    i += 1
                else:
                    n += 2
                start = o - dist - 1
                for k in range(n):
                    out[o] = out[start + k]
                    o += 1
                    if o >= out_size:
                        break
    return bytes(out)


# ---------------------------------------------------------------- BYML
class BymlReader:
    def __init__(self, data):
        self.d = data
        assert data[:2] in (b"YB", b"BY"), "不是 BYML"
        self.ver = struct.unpack_from("<H", data, 2)[0]
        self.hash_off, self.str_off = struct.unpack_from("<II", data, 4)
        self.root_type = data[12]
        self.root_off = struct.unpack_from("<I", data, 12)[0]

    def _str(self, off):
        base = self.str_off + (off & 0xFFFFFF)
        end = self.d.index(b"\x00", base)
        return self.d[base:end].decode("utf-8", "replace")

    def node(self, ntype, off):
        d = self.d
        if ntype in (0xA0,):
            return self._str(off)
        if ntype in (0xC1,):
            return self._str(off)
        if ntype == 0xA1:
            n = struct.unpack_from("<I", d, off)[0]
            kinds = d[off + 4:off + 4 + n]
            vals = [struct.unpack_from("<I", d, off + 4 + ((n + 3) & ~3) + 4 * i)[0] for i in range(n)]
            return [self.node(kinds[i], vals[i]) for i in range(n)]
        if ntype == 0xC0:
            n = struct.unpack_from("<H", d, off)[0]
            out = {}
            for i in range(n):
                e = off + 4 + 8 * i
                k = self._str(struct.unpack_from("<I", d, e)[0])
                kt = d[e + 3]
                vo = struct.unpack_from("<I", d, e + 4)[0]
                out[k] = self.node(kt, vo)
            return out
        if ntype == 0xA2:  # binary blob
            n = struct.unpack_from("<I", d, off)[0]
            return {"__binary__": n}
        fmt = {0xD0: "<b", 0xD1: "<B", 0xD2: "<h", 0xD3: "<H",
               0xD4: "<i", 0xD5: "<I", 0xD6: "<f", 0xD7: "<d"}.get(ntype)
        if fmt:
            return struct.unpack_from(fmt, d, off)[0]
        if ntype == 0xFF:
            return None
        raise ValueError("未知节点类型 %02x @ %x" % (ntype, off))

    def parse(self):
        return self.node(self.root_type, self.root_off)


def byml_parse(data):
    return BymlReader(data).parse()


# ---------------------------------------------------------------- 抽取
def extract(name, idx=None):
    idx = idx or {r[0]: (r[1], r[2]) for r in load_index()}
    if name not in idx:
        raise KeyError(name)
    off, size = idx[name]
    with open(ROMFS, "rb") as f:
        f.seek(off)
        raw = f.read(size)
    return yaz0_decompress(raw)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "index"
    rows = load_index()
    if cmd == "index":
        print("条目 %d，romfs 大小 %.1f GB" % (len(rows), os.path.getsize(ROMFS) / 1e9))
    elif cmd == "find":
        kw = sys.argv[2]
        for n, o, s in rows:
            if kw in n:
                print("%12d  %s" % (s, n))
    elif cmd == "get":
        out = extract(sys.argv[2])
        open(sys.argv[3], "wb").write(out)
        print("wrote", len(out), "->", sys.argv[3])
    elif cmd == "byml":
        print(json.dumps(byml_parse(extract(sys.argv[2])), ensure_ascii=False, indent=1)[:4000])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
