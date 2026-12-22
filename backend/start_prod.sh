#!/usr/bin/env bash
# 后台启动 / 停止 / 重启后端生产服务（加载 .env.prod）
# 用法：
#   ./start_prod.sh            启动（默认）
#   ./start_prod.sh start      启动
#   ./start_prod.sh stop       停止
#   ./start_prod.sh restart    重启
# - Python 环境固定使用 backend/.venv
# - 进程后台运行，PID 写入 logs/prod.pid
# - 应用日志按天切割（loguru 每日 0 点轮转），最多保留 7 天
set -euo pipefail

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BACKEND_DIR"

ENV_NAME='prod'
ENV_FILE=".env.${ENV_NAME}"
VENV_DIR="$BACKEND_DIR/.venv"
LOG_BASE_DIR="$BACKEND_DIR/logs"
CONSOLE_LOG_DIR="$LOG_BASE_DIR/console"
PID_FILE="$LOG_BASE_DIR/${ENV_NAME}.pid"
CONSOLE_LOG="$CONSOLE_LOG_DIR/$(date +%F).log"

ACTION="${1:-start}"

stop_service() {
    if [[ ! -f "$PID_FILE" ]]; then
        echo "后端 ${ENV_NAME} 服务未在运行（无 PID 文件）"
        return 0
    fi

    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; then
        echo "后端 ${ENV_NAME} 服务未在运行（清理过期 PID 文件）"
        rm -f "$PID_FILE"
        return 0
    fi

    # 记录子进程（uvicorn reload / workers 场景），主进程退出后一并清理
    local children
    children="$(pgrep -P "$pid" 2>/dev/null || true)"

    echo "正在停止后端 ${ENV_NAME} 服务（PID: ${pid}）..."
    kill "$pid" 2>/dev/null || true

    # 等待最多 10 秒
    local i
    for i in $(seq 1 10); do
        if ! kill -0 "$pid" 2>/dev/null; then
            break
        fi
        sleep 1
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "进程未在 10 秒内退出，强制结束"
        kill -9 "$pid" 2>/dev/null || true
    fi

    local child
    for child in $children; do
        if kill -0 "$child" 2>/dev/null; then
            kill "$child" 2>/dev/null || true
        fi
    done

    rm -f "$PID_FILE"
    echo "后端 ${ENV_NAME} 服务已停止"
}

case "$ACTION" in
    stop)
        stop_service
        exit 0
        ;;
    start | restart) ;;
    *)
        echo "用法：$0 [start|stop|restart]（不带参数默认 start）" >&2
        exit 1
        ;;
esac

if [[ "$ACTION" == 'restart' ]]; then
    stop_service
fi

# ------------------------------ 启动流程 ------------------------------
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "错误：未找到 backend/.venv 虚拟环境。" >&2
    echo "请先创建并安装依赖：python3 -m venv .venv && .venv/bin/pip install -r requirements.txt（PostgreSQL 用 requirements-pg.txt）。" >&2
    exit 1
fi
if [[ ! -x "$VENV_DIR/bin/ruoyi" ]]; then
    echo "错误：backend/.venv 中未找到 ruoyi 命令。" >&2
    echo "请在虚拟环境中执行：.venv/bin/pip install -e ." >&2
    exit 1
fi
if [[ ! -f "$ENV_FILE" ]]; then
    echo "错误：缺少后端生产配置文件 ${ENV_FILE}。" >&2
    echo "请先执行：cp .env.example .env.prod，并配置生产环境的数据库、Redis 等参数。" >&2
    exit 1
fi

export VIRTUAL_ENV="$VENV_DIR"
export PATH="$VENV_DIR/bin:$PATH"

# 日志策略：按天切割 + 最多保留 7 天（环境变量优先于 .env 文件中的同名配置）
export LOGURU_ROTATION='00:00'
export LOGURU_RETENTION='7 days'

mkdir -p "$LOG_BASE_DIR"

# 清理超过 7 天的历史日志（应用日志按 年/月/日 分目录，loguru 的 retention 只清当前目录，这里兜底全量清理）
find "$LOG_BASE_DIR" -type f \( -name '*.log' -o -name '*.log.zip' \) -mtime +6 -delete 2>/dev/null || true
find "$LOG_BASE_DIR" -mindepth 1 -type d -empty -delete 2>/dev/null || true

# 清理后再建控制台日志目录，避免被上面的空目录清理删掉
mkdir -p "$CONSOLE_LOG_DIR"

# 防止重复启动
if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "后端 ${ENV_NAME} 服务已在运行（PID: ${OLD_PID}），无需重复启动。"
        echo "停止服务：$0 stop"
        exit 0
    fi
    rm -f "$PID_FILE"
fi

echo "启动后端 ${ENV_NAME} 服务（Python: $VENV_DIR/bin/python）..."
nohup "$VENV_DIR/bin/ruoyi" app run --env="$ENV_NAME" >>"$CONSOLE_LOG" 2>&1 &
APP_PID=$!
echo "$APP_PID" >"$PID_FILE"

# 确认进程存活
sleep 3
if ! kill -0 "$APP_PID" 2>/dev/null; then
    echo "启动失败，进程已退出，最近日志：" >&2
    tail -n 30 "$CONSOLE_LOG" >&2 || true
    rm -f "$PID_FILE"
    exit 1
fi

echo "启动成功：PID ${APP_PID}"
echo "控制台日志：$CONSOLE_LOG"
echo "应用日志：$LOG_BASE_DIR/<年>/<月>/<日>/{info,error}.log（按天切割，最多保留 7 天）"
echo "停止服务：$0 stop"
