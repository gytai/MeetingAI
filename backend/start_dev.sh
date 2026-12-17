#!/usr/bin/env bash
# 启动后端开发服务（加载 .env.dev）
set -euo pipefail

BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BACKEND_DIR"

VENV_DIR="$BACKEND_DIR/.venv"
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

export VIRTUAL_ENV="$VENV_DIR"
export PATH="$VENV_DIR/bin:$PATH"

if [[ ! -f .env.dev ]]; then
    echo "错误：缺少后端开发配置文件 .env.dev。" >&2
    exit 1
fi

echo "启动后端开发服务（.env.dev，Python: $VENV_DIR/bin/python）..."
exec "$VENV_DIR/bin/ruoyi" app run --env=dev
