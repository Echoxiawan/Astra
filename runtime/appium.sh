#!/bin/bash

# Appium 管理脚本
# 用法: ./runtime/appium.sh {install|start|stop|restart|status|logs|diagnose}

set -e

# 运行目录。脚本可从任意工作目录调用，运行数据仍统一写入 backend。
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
cd "$BACKEND_DIR"

# 加载 .env 配置（特别是 ANDROID_HOME）
if [ -f "$BACKEND_DIR/.env" ]; then
    while IFS='=' read -r key value; do
        [[ $key =~ ^#.*$ ]] && continue
        [[ -z $key ]] && continue
        value="${value%\"}"
        value="${value#\"}"
        export "$key=$value"
    done < <(grep -v '^[[:space:]]*$' "$BACKEND_DIR/.env")
fi

# 配置
LOG_DIR="$BACKEND_DIR/logs"
PID_DIR="$BACKEND_DIR/pids"
PID_FILE="$PID_DIR/appium.pid"
LOG_FILE="$LOG_DIR/appium.log"
PROCESS_LOG_FILE="$LOG_DIR/appium-process.log"
SUPERVISOR_LOG_FILE="$LOG_DIR/appium-supervisor.log"
APPIUM_PORT=4723
APPIUM_HOST="0.0.0.0"  # 监听所有网络接口，支持远程连接
APPIUM_LOG_LEVEL="${APPIUM_LOG_LEVEL:-debug:debug}"
APPIUM_LOG_MAX_BYTES="${APPIUM_LOG_MAX_BYTES:-104857600}"  # 单文件 100 MiB
APPIUM_LOG_BACKUPS="${APPIUM_LOG_BACKUPS:-5}"

# 创建必要的目录
mkdir -p "$LOG_DIR" "$PID_DIR"

# ── 进程识别：以进程表为唯一权威，不依赖 PID 文件 ──
#
# 放弃 pidfile 的原因：
# 1. nohup ... & 记下的是当时的 shell 子进程，appium 派生的 WDA(xcodebuild)、
#    iproxy 全都不在其中，pidfile 从结构上覆盖不全
# 2. stop 会 rm 掉 pidfile，此刻仍存活的进程永久失联
# 3. PID 会被系统复用，文件里的数字不保证还是当初那个进程
#
# 模式必须带 --port，不能只匹配 "appium"：脚本自身命令行
# (/bin/bash .../runtime/appium.sh stop) 也含 appium，只匹配名字会杀掉自己。
APPIUM_PATTERN="appium.*--port $APPIUM_PORT"
# WDA 与端口转发是 appium 派生的独立可执行文件，命令行里没有 "appium --port"，
# 必须单独匹配。实测 stop 报“已完全停止”时 xcodebuild WebDriverAgentRunner 仍存活。
WDA_PATTERNS=("xcodebuild.*WebDriverAgent" "iproxy")

# 脚本自身进程组，避免误杀当前终端
SELF_PGID=$(ps -o pgid= -p $$ 2>/dev/null | tr -d ' ' || echo "")

_pids_of() {
    pgrep -f "$1" 2>/dev/null || true
}

_count_of() {
    _pids_of "$1" | grep -c . || true
}

_pgids_of() {
    local pids
    pids=$(_pids_of "$1")
    [ -z "$pids" ] && return 0
    ps -o pgid= -p "$(echo "$pids" | tr '\n' ',' | sed 's/,$//')" 2>/dev/null \
        | tr -d ' ' | grep -E '^[0-9]+$' | sort -u || true
}

# 按进程组发信号：appium 由 os.setsid() 独占一个进程组，派生的 WDA/iproxy
# 作为子进程继承同组，因此一次即可带走整棵树。即使主进程已死、子进程被
# 收养成 ppid=1 的孤儿，PGID 仍保留——这是 pidfile 做不到的。
_signal_pgroups() {
    local pattern=$1 sig=$2 pgid
    for pgid in $(_pgids_of "$pattern"); do
        [ "$pgid" -le 1 ] 2>/dev/null && continue
        [ -n "$SELF_PGID" ] && [ "$pgid" = "$SELF_PGID" ] && continue
        kill "-$sig" "-$pgid" 2>/dev/null || true
    done
}

# 自动检测 Android SDK 路径
detect_android_home() {
    # 如果 .env 中已设置，优先使用
    if [ -n "$ANDROID_HOME" ] && [ -d "$ANDROID_HOME" ]; then
        return 0
    fi
    
    # 常见的 Android SDK 位置（按优先级）
    local possible_paths=(
        "$HOME/Library/Android/sdk"           # macOS Android Studio 默认
        "$HOME/Android/Sdk"                   # Linux Android Studio 默认
        "/opt/homebrew/share/android-sdk"    # Homebrew (macOS Intel)
        "/usr/local/share/android-sdk"       # Homebrew (macOS Apple Silicon)
        "/opt/android-sdk"                   # 其他 Linux
    )
    
    for path in "${possible_paths[@]}"; do
        if [ -d "$path" ] && [ -d "$path/platform-tools" ]; then
            export ANDROID_HOME="$path"
            log_info "自动检测到 Android SDK: $ANDROID_HOME"
            return 0
        fi
    done
    
    # 尝试通过 adb 命令查找
    if command -v adb &> /dev/null; then
        local adb_path=$(which adb)
        # 检查是否是 Android SDK 的 adb (不是 Homebrew 的独立 adb)
        if [[ "$adb_path" == *"Android"* ]] || [[ "$adb_path" == *"android"* ]]; then
            # adb 通常在 platform-tools 目录下
            local sdk_path=$(dirname "$(dirname "$adb_path")")
            if [ -d "$sdk_path/platform-tools" ]; then
                export ANDROID_HOME="$sdk_path"
                log_info "通过 adb 检测到 Android SDK: $ANDROID_HOME"
                return 0
            fi
        fi
    fi
    
    return 1
}

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 日志函数
log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 在启动前轮转日志，防止长期 debug 输出占满磁盘。轮转只发生在服务未运行时，
# 不会移动 Appium 正在写入的文件。
rotate_log() {
    local file=$1 size index
    [ -f "$file" ] || return 0

    size=$(wc -c < "$file" 2>/dev/null | tr -d ' ')
    case "$size:$APPIUM_LOG_MAX_BYTES:$APPIUM_LOG_BACKUPS" in
        *[!0-9:]*)
            log_warn "日志轮转配置无效，跳过轮转: $file"
            return 0
            ;;
    esac
    [ "${size:-0}" -lt "$APPIUM_LOG_MAX_BYTES" ] && return 0

    if [ "$APPIUM_LOG_BACKUPS" -eq 0 ]; then
        : > "$file"
        return 0
    fi
    index=$APPIUM_LOG_BACKUPS
    while [ "$index" -gt 1 ]; do
        [ -f "$file.$((index - 1))" ] && mv -f "$file.$((index - 1))" "$file.$index"
        index=$((index - 1))
    done
    mv -f "$file" "$file.1"
}

write_runtime_snapshot() {
    local child_pid=$1 exit_code=$2 exit_signal=""
    [ "$exit_code" -gt 128 ] 2>/dev/null && exit_signal=$((exit_code - 128))

    {
        echo "================================================================"
        echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] Appium 进程退出"
        echo "PID=$child_pid EXIT_CODE=$exit_code SIGNAL=${exit_signal:-none}"
        echo "Appium 日志: $LOG_FILE"
        echo "进程原始输出: $PROCESS_LOG_FILE"
        echo "--- 相关进程 ---"
        ps -axo pid,ppid,pgid,%cpu,%mem,rss,etime,command 2>/dev/null \
            | grep -E "[a]ppium|[x]codebuild.*WebDriverAgent|[i]proxy" || true
        echo "--- 端口 $APPIUM_PORT ---"
        lsof -nP -iTCP:"$APPIUM_PORT" 2>&1 || true
        echo "--- 磁盘空间 ---"
        df -h "$BACKEND_DIR" 2>&1 || true
        if command -v vm_stat >/dev/null 2>&1; then
            echo "--- macOS 内存状态 ---"
            vm_stat 2>&1 || true
        elif command -v free >/dev/null 2>&1; then
            echo "--- Linux 内存状态 ---"
            free -h 2>&1 || true
        fi
        echo "--- Appium 最后 200 行日志 ---"
        tail -n 200 "$LOG_FILE" 2>&1 || true
        echo
    } >> "$SUPERVISOR_LOG_FILE"
}

# 内部监督入口：由 start_appium 放进独立进程组。监督器保留 Appium 原始
# stdout/stderr，并在进程正常退出、信号退出或崩溃后记录退出原因与系统快照。
supervise_appium() {
    local child_pid exit_code received_signal=""

    {
        echo "================================================================"
        echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] 启动 Appium"
        echo "SUPERVISOR_PID=$$ APP_PATH=$(command -v appium 2>/dev/null || echo unknown)"
        echo "APPIUM_VERSION=$(appium --version 2>&1 || echo unknown)"
        echo "NODE_VERSION=$(node --version 2>&1 || echo unknown)"
        echo "HOST=$APPIUM_HOST PORT=$APPIUM_PORT LOG_LEVEL=$APPIUM_LOG_LEVEL"
        echo "ANDROID_HOME=${ANDROID_HOME:-未设置}"
    } >> "$SUPERVISOR_LOG_FILE"

    local extra_args=()
    if [[ "${ANDROID_CHROMEDRIVER_AUTODOWNLOAD:-false}" == "true" ]]; then
        extra_args+=(--allow-insecure chromedriver_autodownload)
    fi

    appium \
        --address "$APPIUM_HOST" \
        --port "$APPIUM_PORT" \
        --log "$LOG_FILE" \
        --log-level "$APPIUM_LOG_LEVEL" \
        --log-timestamp \
        --local-timezone \
        --log-no-colors \
        --long-stacktrace \
        "${extra_args[@]}" \
        >> "$PROCESS_LOG_FILE" 2>&1 &
    child_pid=$!
    echo "$child_pid" > "$PID_FILE"
    echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] Appium PID=$child_pid" >> "$SUPERVISOR_LOG_FILE"

    trap 'received_signal=TERM; kill -TERM "$child_pid" 2>/dev/null || true' TERM
    trap 'received_signal=INT; kill -INT "$child_pid" 2>/dev/null || true' INT
    trap 'received_signal=HUP; kill -HUP "$child_pid" 2>/dev/null || true' HUP
    set +e
    wait "$child_pid"
    exit_code=$?
    if [ -n "$received_signal" ] && kill -0 "$child_pid" 2>/dev/null; then
        wait "$child_pid"
        exit_code=$?
    fi
    set -e

    write_runtime_snapshot "$child_pid" "$exit_code"
    if [ -n "$received_signal" ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] 监督器收到 $received_signal，属于外部停止请求" \
            >> "$SUPERVISOR_LOG_FILE"
    elif [ "$exit_code" -ne 0 ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] 检测到 Appium 异常退出，请检查上述快照" \
            >> "$SUPERVISOR_LOG_FILE"
    fi
    rm -f "$PID_FILE"
    return "$exit_code"
}

# 检查 Appium 是否已安装
check_installed() {
    if command -v appium &> /dev/null; then
        return 0
    else
        return 1
    fi
}

# 检查 npm 是否已安装
check_npm() {
    if ! command -v npm &> /dev/null; then
        log_error "npm 未安装，无法安装 Appium"
        log_error "请先安装 Node.js 和 npm: https://nodejs.org/"
        exit 1
    fi
}

# 安装 Appium
install_appium() {
    log_info "检查 Appium 安装状态..."
    
    if check_installed; then
        local version=$(appium --version)
        log_info "Appium 已安装 (版本: $version)"
        return 0
    fi
    
    log_info "Appium 未安装，开始安装..."
    check_npm
    
    log_info "使用 npm 全局安装 Appium..."
    npm install -g appium
    
    if [ $? -ne 0 ]; then
        log_error "Appium 安装失败"
        exit 1
    fi
    
    log_info "Appium 安装成功 (版本: $(appium --version))"
    
    log_info "安装 Appium 驱动..."
    
    # 安装 Android 驱动
    log_info "安装 UiAutomator2 驱动 (Android)..."
    appium driver install uiautomator2
    
    # 可选：iOS 驱动（仅 macOS）
    if [[ "$OSTYPE" == "darwin"* ]]; then
        log_info "检测到 macOS，安装 XCUITest 驱动 (iOS)..."
        appium driver install xcuitest || log_warn "XCUITest 驱动安装失败（可能需要 Xcode）"
    fi
    
    log_info "Appium 及驱动安装完成！"
}

# 启动 Appium
start_appium() {
    # 确保已安装
    if ! check_installed; then
        log_warn "Appium 未安装，正在自动安装..."
        install_appium
    fi
    
    # 自动检测或验证 ANDROID_HOME
    if ! detect_android_home; then
        log_warn "未找到 Android SDK"
        log_warn "Android 测试将会失败，请："
        log_warn "  1. 安装 Android Studio 或 Android SDK"
        log_warn "  2. 或在 .env 中手动设置 ANDROID_HOME"
    else
        log_info "使用 Android SDK: $ANDROID_HOME"
    fi
    
    # 检查是否已经运行：以进程表为准，任何残留都算在运行，避免叠一代
    local running
    running=$(_count_of "$APPIUM_PATTERN")
    if [ "$running" != "0" ]; then
        log_warn "Appium 已在运行（${running} 个进程），如需重启请先 stop"
        return 0
    fi
    if lsof -ti:"$APPIUM_PORT" >/dev/null 2>&1; then
        log_error "端口 $APPIUM_PORT 已被占用，但未匹配到 appium 进程"
        log_error "运行 lsof -i:$APPIUM_PORT 查看，或先执行 $0 stop"
        return 1
    fi

    log_info "启动 Appium 服务器..."
    log_info "地址: $APPIUM_HOST:$APPIUM_PORT"
    log_info "Appium 详细日志: $LOG_FILE"
    log_info "进程原始输出: $PROCESS_LOG_FILE"
    log_info "退出诊断日志: $SUPERVISOR_LOG_FILE"

    rotate_log "$LOG_FILE"
    rotate_log "$PROCESS_LOG_FILE"
    rotate_log "$SUPERVISOR_LOG_FILE"

    # 用 os.setsid() 让 appium 独占一个进程组，stop 时可按进程组一次带走整棵
    # 进程树（含派生的 WDA / iproxy）。macOS 没有 setsid 命令，故借用 Python。
    # execvp 会用监督脚本替换 python；Appium 是监督脚本的子进程，两者共享独立
    # 进程组，因此 stop 仍能一次停止整棵进程树。
    local python_bin=""
    for candidate in "$PROJECT_ROOT/.venv/bin/python" "$PROJECT_ROOT/.venv/bin/python3" "$(command -v python3 2>/dev/null)"; do
        [ -n "$candidate" ] && [ -x "$candidate" ] && python_bin="$candidate" && break
    done

    if [ -n "$python_bin" ]; then
        nohup "$python_bin" -c '
import os, sys
try:
    os.setsid()
except OSError:
    pass  # 已是进程组首进程；退化为旧行为，stop 仍有模式匹配兜底
os.execvp(sys.argv[1], sys.argv[1:])
' /bin/bash "$SCRIPT_DIR/appium.sh" __supervise \
            > /dev/null 2>&1 &
    else
        log_warn "未找到 python，退化为普通后台启动（stop 依赖模式匹配兜底）"
        nohup /bin/bash "$SCRIPT_DIR/appium.sh" __supervise \
            > /dev/null 2>&1 &
    fi

    # 轮询进程表确认，不用固定 sleep 后查 PID：
    # execvp 后 $! 记录的 PID 虽然仍有效，但 pidfile 方案覆盖不到派生进程，
    # 这里统一以进程表为准。
    local i
    for i in {1..20}; do
        sleep 1
        [ "$(_count_of "$APPIUM_PATTERN")" != "0" ] && break
    done

    if [ "$(_count_of "$APPIUM_PATTERN")" = "0" ]; then
        log_error "Appium 启动失败，最近的诊断信息如下："
        tail -n 40 "$PROCESS_LOG_FILE" 2>/dev/null || true
        tail -n 40 "$SUPERVISOR_LOG_FILE" 2>/dev/null || true
        log_error "完整日志: $LOG_FILE、$PROCESS_LOG_FILE、$SUPERVISOR_LOG_FILE"
        rm -f "$PID_FILE"
        return 1
    fi

    # pidfile 仅供外部工具查看，脚本自身不依赖它做任何判断
    _pids_of "$APPIUM_PATTERN" | head -1 > "$PID_FILE"
    log_info "Appium 启动成功 (PID: $(cat "$PID_FILE"), 进程组: $(_pgids_of "$APPIUM_PATTERN" | tr '\n' ' '))"
    log_info "访问地址: http://$APPIUM_HOST:$APPIUM_PORT"

    # 等 HTTP 就绪，比单纯“进程活着”更能说明可用
    for i in {1..15}; do
        if curl -s -m 2 "http://127.0.0.1:$APPIUM_PORT/status" > /dev/null 2>&1; then
            log_info "Appium 服务器响应正常"
            return 0
        fi
        sleep 1
    done
    log_warn "Appium 进程已启动，但 /status 暂未就绪，请查看日志: $LOG_FILE"
    return 0
}

# 停止 Appium
stop_appium() {
    # 第 1 层：按进程组停止。start 已用 os.setsid() 让 appium 独占一个进程组，
    # 派生的 WDA(xcodebuild)/iproxy 作为子进程继承同组，一次即可带走整棵树。
    # 主进程已死、子进程被收养成 ppid=1 的孤儿时 PGID 仍保留，照样能清掉。
    local total
    total=$(_count_of "$APPIUM_PATTERN")

    if [ "$total" = "0" ]; then
        log_warn "未匹配到 Appium 主进程（继续清理派生进程与端口）"
    else
        log_info "停止 Appium（当前 ${total} 个匹配进程）..."
        _signal_pgroups "$APPIUM_PATTERN" TERM
        local i
        for i in {1..10}; do
            [ "$(_count_of "$APPIUM_PATTERN")" = "0" ] && break
            sleep 1
        done

        if [ "$(_count_of "$APPIUM_PATTERN")" != "0" ]; then
            log_warn "未在超时内退出，强制停止..."
            _signal_pgroups "$APPIUM_PATTERN" KILL
            sleep 1
            # 兜底：进程可能脱离了原进程组（被重新 setsid），按模式补杀
            pkill -9 -f "$APPIUM_PATTERN" 2>/dev/null || true
            sleep 1
        fi
    fi

    rm -f "$PID_FILE"

    # 第 2 层：端口兜底。覆盖非本脚本启动、或已脱离进程组的实例。
    if lsof -ti:$APPIUM_PORT >/dev/null 2>&1; then
        log_warn "端口 $APPIUM_PORT 仍被占用，清理中..."
        local port_pid
        for port_pid in $(lsof -ti:$APPIUM_PORT); do
            log_info "杀死占用端口的进程: $port_pid"
            kill -9 "$port_pid" 2>/dev/null || true
        done
        sleep 1
    fi

    # 第 3 层：清理 appium 派生的 WDA / 端口转发进程。
    # 正常情况下第 1 层的进程组信号已经带走它们（子进程继承同组）。这一层
    # 覆盖两种例外：appium 是被旧版脚本以 nohup 启动的（无独立进程组），
    # 或 WDA 被 Xcode 工具链重新 setsid 脱离了原进程组。
    # 这些进程的命令行里不含 "appium --port"，所以前面按 appium 模式匹配的
    # 逻辑一律漏掉——实测 stop 打印“已完全停止”时 xcodebuild
    # WebDriverAgentRunner 仍存活。残留 WDA 会让下次建会话复用来源不明的旧
    # 实例（含上次崩溃留下的半成品 /tmp/appium-wda-*），表现为会话建立失败、
    # 用例批量失败。
    local wda_pattern
    for wda_pattern in "${WDA_PATTERNS[@]}"; do
        if pgrep -f "$wda_pattern" >/dev/null 2>&1; then
            log_info "清理残留进程: $wda_pattern"
            pkill -TERM -f "$wda_pattern" 2>/dev/null || true
            sleep 2
            if pgrep -f "$wda_pattern" >/dev/null 2>&1; then
                pkill -9 -f "$wda_pattern" 2>/dev/null || true
                sleep 1
            fi
        fi
    done

    # 验证清理结果：端口和 WDA 都要干净，不能只看端口就报“完全停止”
    local failed=0
    if lsof -i:$APPIUM_PORT >/dev/null 2>&1; then
        log_error "端口 $APPIUM_PORT 清理失败，可能需要手动处理"
        log_error "运行: lsof -i:$APPIUM_PORT 查看占用进程"
        failed=1
    fi
    if pgrep -f "xcodebuild.*WebDriverAgent" >/dev/null 2>&1; then
        log_error "WebDriverAgent 进程仍存活，请手动检查"
        log_error "运行: pgrep -fl 'xcodebuild.*WebDriverAgent'"
        failed=1
    fi
    if [ $failed -eq 0 ]; then
        log_info "Appium 已完全停止，端口已释放，WDA 已清理"
        return 0
    fi
    return 1
}

# 查看状态
status() {
    echo "==================================="
    echo "Appium 状态"
    echo "==================================="
    
    # 检查安装
    if check_installed; then
        echo -e "${GREEN}✓${NC} Appium 已安装 (版本: $(appium --version))"
    else
        echo -e "${RED}✗${NC} Appium 未安装"
        echo "运行 $0 install 进行安装"
        return
    fi
    
    # 检查运行状态：以进程表为准，不看 PID 文件
    local count pgids
    count=$(_count_of "$APPIUM_PATTERN")
    if [ "$count" = "0" ]; then
        echo -e "${RED}✗${NC} 服务器: 未运行"
    else
        pgids=$(_pgids_of "$APPIUM_PATTERN" | grep -c . || true)
        pgids=${pgids:-1}
        if [ "$pgids" -gt 1 ] 2>/dev/null; then
            # 多个进程组 = 多个实例，它们会争抢同一端口与同一台设备
            echo -e "${YELLOW}⚠${NC} 服务器: 运行中但存在 ${pgids} 个实例（共 ${count} 个进程）"
            echo -e "${YELLOW}   建议: $0 stop 后重新启动${NC}"
        else
            echo -e "${GREEN}✓${NC} 服务器: 运行中 (${count} 个进程, PID: $(_pids_of "$APPIUM_PATTERN" | tr '\n' ' '))"
        fi
    fi

    # 检查端口
    if lsof -i:"$APPIUM_PORT" > /dev/null 2>&1; then
        echo -e "${GREEN}✓${NC} 端口 $APPIUM_PORT: 已监听"
    else
        echo -e "${RED}✗${NC} 端口 $APPIUM_PORT: 未监听"
    fi

    # 测试连接：连 127.0.0.1，不要连监听地址 0.0.0.0
    if curl -s -m 3 "http://127.0.0.1:$APPIUM_PORT/status" > /dev/null 2>&1; then
        echo -e "${GREEN}✓${NC} API: 响应正常"
    else
        echo -e "${RED}✗${NC} API: 无响应"
    fi

    # WDA / 端口转发进程：服务器已停时它们仍可能残留，会影响下次建会话
    local wda_pattern wda_count
    for wda_pattern in "${WDA_PATTERNS[@]}"; do
        wda_count=$(_count_of "$wda_pattern")
        if [ "$wda_count" != "0" ]; then
            if [ "$count" = "0" ]; then
                echo -e "${YELLOW}⚠${NC} 残留进程 ${wda_pattern}: ${wda_count} 个（服务器已停，建议 $0 stop 清理）"
            else
                echo -e "${GREEN}✓${NC} ${wda_pattern}: ${wda_count} 个（会话相关，正常）"
            fi
        fi
    done

    echo "==================================="
    
    # 显示已安装的驱动
    if check_installed; then
        echo ""
        echo "已安装的驱动:"
        appium driver list 2>/dev/null | grep -E "uiautomator2|xcuitest" || echo "  (无)"
    fi
}

# 主函数
main() {
    local action=${1:-status}
    
    case $action in
        install)
            install_appium
            ;;
        start)
            start_appium
            ;;
        stop)
            stop_appium
            ;;
        restart)
            stop_appium
            sleep 1
            start_appium
            ;;
        status)
            status
            ;;
        logs)
            if [ -f "$LOG_FILE" ]; then
                tail -n 200 -F "$LOG_FILE"
            else
                log_error "日志文件不存在: $LOG_FILE"
                exit 1
            fi
            ;;
        diagnose)
            echo "最近的 Appium 进程原始输出:"
            tail -n 100 "$PROCESS_LOG_FILE" 2>/dev/null || echo "  暂无记录"
            echo
            echo "最近的 Appium 退出诊断:"
            tail -n 250 "$SUPERVISOR_LOG_FILE" 2>/dev/null || echo "  暂无记录"
            ;;
        __supervise)
            supervise_appium
            ;;
        *)
            echo "用法: $0 {install|start|stop|restart|status|logs|diagnose}"
            echo ""
            echo "命令:"
            echo "  install  - 安装 Appium 及驱动"
            echo "  start    - 启动 Appium 服务器"
            echo "  stop     - 停止 Appium 服务器"
            echo "  restart  - 重启 Appium 服务器"
            echo "  status   - 查看状态"
            echo "  logs     - 实时查看 debug 级 Appium 日志"
            echo "  diagnose - 查看最近的进程输出和退出诊断"
            exit 1
            ;;
    esac
}

main "$@"
