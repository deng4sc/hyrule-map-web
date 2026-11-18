#!/usr/bin/env python3
"""地图瓦片本地化下载器。

用法:
  python3 scripts/download_tiles.py --base-url 'https://your-tile-host/{name}.png' --zoom 2-8
  python3 scripts/download_tiles.py --base-url '...' --zoom 7-8 --workers 16 --missing-only

瓦片源地址由 --base-url 提供（{name} 为 {z}_{x}_{y} 占位符），本仓库不内置任何地址。
瓦片命名沿用 {z}_{x}_{y}.png，坐标网格按 CRS.Simple 变换 (lng, -lat) 推导。
"""
import argparse, math, os, sys, urllib.request, concurrent.futures, threading

BASE = ""
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
REF = ""

# 来自 get_container: boundTopX/Y, boundBottomX/Y
LNG_MIN, LNG_MAX = 34.25, 221.0
LAT_MIN, LAT_MAX = -206.0, -49.875

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tiles", "botw", "hyrule")

lock = threading.Lock()
stat = {"ok": 0, "skip": 0, "fail": 0, "bytes": 0}


def grid(z):
    s = 2 ** z
    x0 = math.floor(LNG_MIN * s / 256)
    x1 = math.floor(LNG_MAX * s / 256)
    y0 = math.floor(-LAT_MAX * s / 256)
    y1 = math.floor(-LAT_MIN * s / 256)
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            yield z, x, y


def fetch(task):
    z, x, y = task
    name = f"{z}_{x}_{y}"
    path = os.path.join(ROOT, name + ".png")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        with lock:
            stat["skip"] += 1
        return
    headers = {"User-Agent": UA}
    if REF:
        headers["Referer"] = REF
    req = urllib.request.Request(BASE.format(name=name), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        with lock:
            stat["ok"] += 1
            stat["bytes"] += len(data)
    except Exception as e:
        with lock:
            stat["fail"] += 1
        print(f"  FAIL {name}: {e}", file=sys.stderr)


def main():
    global BASE, REF
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True, help="瓦片地址模板，{name} 为 {z}_{x}_{y} 占位符")
    ap.add_argument("--referer", default="", help="可选 Referer 头")
    ap.add_argument("--zoom", default="2-8")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--missing-only", action="store_true")
    a = ap.parse_args()
    BASE = a.base_url
    REF = a.referer
    lo, _, hi = a.zoom.partition("-")
    zs = range(int(lo), int(hi or lo) + 1)
    os.makedirs(ROOT, exist_ok=True)

    tasks = [t for z in zs for t in grid(z)]
    if a.missing_only:
        tasks = [t for t in tasks
                 if not os.path.exists(os.path.join(ROOT, f"{t[0]}_{t[1]}_{t[2]}.png"))]
    print(f"共 {len(tasks)} 张待处理 (zoom {a.zoom})，并发 {a.workers}", flush=True)

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for _ in ex.map(fetch, tasks):
            done += 1
            if done % 500 == 0:
                print(f"  进度 {done}/{len(tasks)}  新增{stat['ok']} 跳过{stat['skip']} 失败{stat['fail']} "
                      f"{stat['bytes']/1048576:.1f}MB", flush=True)
    print(f"完成: 新增 {stat['ok']}, 跳过 {stat['skip']}, 失败 {stat['fail']}, "
          f"共 {stat['bytes']/1048576:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
