#!/bin/bash
# Celery 服务管理脚本
# 用法: ./runtime/celery.sh {start|stop|restart|status|logs} [worker|beat|all]

set -e

# 运行目录。脚本可从任意工作目录调用，Python 导入和运行数据始终以 backend 为准。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
cd "$BACKEND_DIR"

# 配置
VENV_PATH="$PROJECT_ROOT/.venv"
CELERY_BIN="$VENV_PATH/bin/celery"
CELERY_APP="app.tasks.celery_app"
LOG_DIR="$BACKEND_DIR/logs"
PID_DIR="$BACKEND_DIR/pids"

# Worker 配置
# Appium 任务是 IO 密集型（大量等待 AI 响应/设备响应），并发数可以远超 CPU 核数
# 建议设置为 接入设备总数 × 1.5，当前设置支持同时跑 16 台设备
WORKER_CONCURRENCY=16
MAX_TASKS_PER_CHILD=100

# 队列名称必须与 API/Beat 投递端使用同一份 Settings 计算。多个环境共用
# Redis Broker 时，通过 CELERY_QUEUE_NAMESPACE 生成独立队列，防止任务被
# 其他环境的 worker 抢走。
WORKER_QUEUES=$($VENV_PATH/bin/python -c \
    'from app.config import settings; print(",".join(settings.celery_worker_queues))')

# 创建目录
mkdir -p "$LOG_DIR" "$PID_DIR"

# ── 进程识别：以进程表为唯一权威，不依赖 PID 文件 ──
#
# 放弃 pidfile 的原因（都是实际踩到的）：
# 1. 只记 1 个 PID，实际是 1 主 + 16 个 prefork 子进程，结构上就漏掉 16/17
# 2. stop 会删掉 pidfile，此刻仍存活的进程永久失联，只能靠人工发现
# 3. PID 会被系统复用，文件里的数字不保证还是当初那个进程，可能杀错对象
# 4. --detach 异步写 pidfile，脚本 sleep 2 就检查会误判“启动失败”（实测发生过）
#
# 改用「模式匹配 + 进程组」：celery --detach 内部调用 os.setsid()，主进程成为
# 会话首进程，PGID == 主进程 PID，整棵 prefork 树都在这个进程组里。即使主进程
# 已死、子进程被系统收养成 ppid=1 的孤儿，它们仍保留原 PGID，所以按进程组
# 仍能一次带走——这正是 pidfile 方案永远做不到的。
WORKER_PATTERN="celery -A $CELERY_APP worker"
BEAT_PATTERN="celery -A $CELERY_APP beat"

# 脚本自身所在进程组，用于防止误杀自己和当前终端
SELF_PGID=$(ps -o pgid= -p $$ 2>/dev/null | tr -d ' ' || echo "")

# 列出匹配进程的 PID
_pids_of() {
    pgrep -f "$1" 2>/dev/null || true
}

# 列出匹配进程涉及的所有进程组（去重）
_pgids_of() {
    local pids
    pids=$(_pids_of "$1")
    [ -z "$pids" ] && return 0
    ps -o pgid= -p "$(echo "$pids" | tr '\n' ',' | sed 's/,$//')" 2>/dev/null \
        | tr -d ' ' | grep -E '^[0-9]+$' | sort -u || true
}

# 按进程组发送信号，整棵进程树一次带走
_signal_pgroups() {
    local pattern=$1 sig=$2 pgid
    for pgid in $(_pgids_of "$pattern"); do
        # 防御：不碰 init/内核组，也绝不碰脚本自己所在的组（会杀掉当前终端）
        [ "$pgid" -le 1 ] 2>/dev/null && continue
        [ -n "$SELF_PGID" ] && [ "$pgid" = "$SELF_PGID" ] && continue
        kill "-$sig" "-$pgid" 2>/dev/null || true
    done
}

_count_of() {
    _pids_of "$1" | grep -c . || true
}

# 颜色
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# 检查 celery 是否存在
if [ ! -f "$CELERY_BIN" ]; then
    echo -e "${RED}错误: Celery 不存在: $CELERY_BIN${NC}"
    exit 1
fi

# 启动 Worker（处理所有队列）
start_worker() {
    # 存活判断以进程表为准：任何代的残留都算“已在运行”，避免叠一代新进程
    local running
    running=$(_count_of "$WORKER_PATTERN")
    if [ "$running" != "0" ]; then
        echo -e "${YELLOW}Worker 已在运行（${running} 个进程），如需重启请先 stop${NC}"
        return 0
    fi

    # pidfile 仅保留给外部工具查看；这里清掉陈旧文件，否则 celery --detach
    # 见到残留 pidfile 会直接拒绝启动。
    rm -f "$PID_DIR/worker.pid"

    echo "启动 Worker（队列: $WORKER_QUEUES，并发: $WORKER_CONCURRENCY）..."
    $CELERY_BIN -A $CELERY_APP worker \
        --loglevel=info \
        --logfile="$LOG_DIR/worker.log" \
        --pidfile="$PID_DIR/worker.pid" \
        --concurrency=$WORKER_CONCURRENCY \
        --max-tasks-per-child=$MAX_TASKS_PER_CHILD \
        --queues="$WORKER_QUEUES" \
        --hostname=celery-worker@%h \
        --detach

    # 轮询进程表确认，不再 sleep 2 后查 pidfile：--detach 异步写 pidfile，
    # 固定等待会在文件落盘前误报“启动失败”（实测已发生，进程其实是好的）。
    local i
    for i in {1..15}; do
        sleep 1
        [ "$(_count_of "$WORKER_PATTERN")" != "0" ] && break
    done

    if [ "$(_count_of "$WORKER_PATTERN")" = "0" ]; then
        echo -e "${RED}✗ Worker 启动失败，详见 $LOG_DIR/worker.log${NC}"
        return 1
    fi

    # 再确认一次：模块导入失败等情况下进程会先出现再立刻退出
    sleep 2
    if [ "$(_count_of "$WORKER_PATTERN")" = "0" ]; then
        echo -e "${RED}✗ Worker 启动后立即退出，详见 $LOG_DIR/worker.log${NC}"
        return 1
    fi
    echo -e "${GREEN}✓ Worker 启动成功（$(_count_of "$WORKER_PATTERN") 个进程）${NC}"
}

# 启动 Beat
start_beat() {
    # 同 start_worker：以进程表判断存活。重复启动 beat 会让定时任务被投递两次。
    local running
    running=$(_count_of "$BEAT_PATTERN")
    if [ "$running" != "0" ]; then
        echo -e "${YELLOW}Beat 已在运行（${running} 个进程），如需重启请先 stop${NC}"
        return 0
    fi

    rm -f "$PID_DIR/beat.pid"

    echo "启动 Beat..."
    $CELERY_BIN -A $CELERY_APP beat \
        --loglevel=warning \
        --logfile="$LOG_DIR/beat.log" \
        --pidfile="$PID_DIR/beat.pid" \
        --detach

    local i
    for i in {1..15}; do
        sleep 1
        [ "$(_count_of "$BEAT_PATTERN")" != "0" ] && break
    done

    if [ "$(_count_of "$BEAT_PATTERN")" = "0" ]; then
        echo -e "${RED}✗ Beat 启动失败，详见 $LOG_DIR/beat.log${NC}"
        return 1
    fi

    sleep 2
    if [ "$(_count_of "$BEAT_PATTERN")" = "0" ]; then
        echo -e "${RED}✗ Beat 启动后立即退出，详见 $LOG_DIR/beat.log${NC}"
        return 1
    fi
    echo -e "${GREEN}✓ Beat 启动成功${NC}"
}

# 停止服务
stop_service() {
    local name=$1 pattern
    case $name in
        worker) pattern="$WORKER_PATTERN" ;;
        beat)   pattern="$BEAT_PATTERN" ;;
        *) echo -e "${RED}未知服务: $name${NC}"; return 1 ;;
    esac

    local count
    count=$(_count_of "$pattern")
    if [ "$count" = "0" ]; then
        echo -e "${YELLOW}${name} 未运行${NC}"
        rm -f "$PID_DIR/${name}.pid"
        return 0
    fi

    echo "停止 ${name}（当前 ${count} 个进程）..."

    # 按进程组发 TERM：主进程 warm shutdown，prefork 子进程同时收到信号。
    # 这是关键差异——旧实现只 TERM 主进程 PID，超时后 kill -9 主进程，
    # 16 个子进程当场变成 ppid=1 的孤儿且不会自行退出。
    _signal_pgroups "$pattern" TERM
    for i in {1..15}; do
        [ "$(_count_of "$pattern")" = "0" ] && break
        sleep 1
    done

    if [ "$(_count_of "$pattern")" != "0" ]; then
        echo "未在超时内退出，强制停止 ${name}..."
        _signal_pgroups "$pattern" KILL
        sleep 1
        # 兜底：极少数进程可能已脱离原进程组（如被重新 setsid），按模式补杀
        pkill -9 -f "$pattern" 2>/dev/null || true
        sleep 1
    fi

    rm -f "$PID_DIR/${name}.pid"

    local left
    left=$(_count_of "$pattern")
    if [ "$left" != "0" ]; then
        echo -e "${RED}✗ ${name} 仍有 ${left} 个残留${NC}"
        echo -e "${YELLOW}  手动检查: pgrep -fl \"$pattern\"${NC}"
        return 1
    fi
    echo -e "${GREEN}✓ ${name} 已停止${NC}"
}

# 状态
status() {
    echo "================================"
    echo "Celery 服务状态"
    echo "================================"
    
    # 以进程表为准。同时按启动时间分代显示：出现多代说明存在旧代码残留，
    # 它们消费同一队列，任务被哪一代接走完全随机（实测曾累积到 47 个）。
    local name pattern count
    for name in worker beat; do
        case $name in
            worker) pattern="$WORKER_PATTERN" ;;
            beat)   pattern="$BEAT_PATTERN" ;;
        esac
        count=$(_count_of "$pattern")
        if [ "$count" = "0" ]; then
            echo -e "${RED}✗ ${name}: 未运行${NC}"
            continue
        fi

        # 判据用进程组数，不用启动时间：同一代 prefork 的主进程与 16 个子进程
        # 启动时间本身就差 1-2 秒，按 lstart 去数会把正常启动误报成多代；而
        # 每次 --detach 启动都会 setsid 建立新进程组，PGID 数才等于代数。
        local pgids
        pgids=$(_pgids_of "$pattern" | grep -c . || true)
        pgids=${pgids:-1}
        if [ "$pgids" -gt 1 ] 2>/dev/null; then
            echo -e "${YELLOW}⚠ ${name}: 运行中但存在 ${pgids} 代进程${NC}（共 ${count} 个）"
            echo -e "${YELLOW}   多代会各自跑启动时刻的旧代码并消费同一队列，建议: $0 stop ${name} 后重启${NC}"
            local pgid
            for pgid in $(_pgids_of "$pattern"); do
                echo "     进程组 $pgid: $(pgrep -g "$pgid" 2>/dev/null | grep -c . || true) 个，启动于 $(ps -o lstart= -p "$pgid" 2>/dev/null | sed 's/^ *//' || echo '主进程已退出')"
            done
        else
            echo -e "${GREEN}✓ ${name}: 运行中${NC} (${count} 个进程)"
        fi
    done

    echo "================================"
}

# 查看日志
logs() {
    local service=$1
    if [ "$service" = "worker" ]; then
        tail -f "$LOG_DIR/worker.log"
    elif [ "$service" = "beat" ]; then
        tail -f "$LOG_DIR/beat.log"
    else
        echo "用法: $0 logs [worker|beat]"
        exit 1
    fi
}

# 主逻辑
COMMAND=$1
COMPONENT=${2:-all}

case $COMMAND in
    start)
        case $COMPONENT in
            worker) start_worker ;;
            beat) start_beat ;;
            all) start_worker && start_beat ;;
            *) echo "错误: 未知组件 $COMPONENT"; exit 1 ;;
        esac
        ;;
    
    stop)
        case $COMPONENT in
            worker) stop_service "worker" ;;
            beat) stop_service "beat" ;;
            all) stop_service "worker"; stop_service "beat" ;;
            *) echo "错误: 未知组件 $COMPONENT"; exit 1 ;;
        esac
        ;;
    
    restart)
        case $COMPONENT in
            worker) stop_service "worker"; start_worker ;;
            beat) stop_service "beat"; start_beat ;;
            all) stop_service "worker"; stop_service "beat"; start_worker; start_beat ;;
            *) echo "错误: 未知组件 $COMPONENT"; exit 1 ;;
        esac
        ;;
    
    status)
        status
        ;;
    
    logs)
        logs $COMPONENT
        ;;
    
    *)
        echo "用法: $0 {start|stop|restart|status|logs} [worker|beat|all]"
        exit 1
        ;;
esac
