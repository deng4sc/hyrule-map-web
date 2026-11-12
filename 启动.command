#!/bin/bash
# 《塞尔达旷野之息》互动地图 · 启动器
# 双击运行即可；若系统提示「无法打开」，请右键 → 打开。

cd "$(dirname "$0")" || exit 1

PORT=8899
while lsof -i ":$PORT" >/dev/null 2>&1; do
  PORT=$((PORT + 1))
done

URL="http://localhost:$PORT/"

echo ""
echo "  《塞尔达旷野之息》互动地图"
echo "  ─────────────────────────────"
echo "  地址: $URL"
echo "  结束: 按 Ctrl+C 或关闭此窗口"
echo ""

python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT INT TERM

sleep 1
open "$URL"

wait $SRV
