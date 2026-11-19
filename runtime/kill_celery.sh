#!/bin/bash
# 快速停止 Celery Worker 与 Beat 的简化脚本。
# 只匹配实际 Celery 进程，避免误杀脚本自身或其他包含 celery 字样的命令。

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"

echo "强制停止 Astra Celery 进程..."
for pattern in 'celery.*worker' 'celery.*beat'; do
    pkill -9 -f "$pattern" 2>/dev/null || true
done

rm -f "$BACKEND_DIR"/pids/*.pid 2>/dev/null || true

sleep 1
REMAINING=$(pgrep -f 'celery.*worker|celery.*beat' 2>/dev/null | wc -l | tr -d ' ')
if [ "$REMAINING" -eq 0 ]; then
    echo "✓ 所有 Astra Celery 进程已停止"
else
    echo "⚠ 仍有 $REMAINING 个 Celery 进程运行"
    pgrep -fl 'celery.*worker|celery.*beat' 2>/dev/null || true
fi
