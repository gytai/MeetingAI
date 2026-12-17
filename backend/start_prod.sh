#!/usr/bin/env bash
# 启动后端生产服务（加载 .env.prod）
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

if [[ ! -f .env.prod ]]; then
    echo "错误：缺少后端生产配置文件 .env.prod。" >&2
    echo "请先执行：cp .env.example .env.prod，并配置生产环境的数据库、Redis 等参数。" >&2
    exit 1
fi

echo "启动后端生产服务（.env.prod，Python: $VENV_DIR/bin/python）..."
exec "$VENV_DIR/bin/ruoyi" app run --env=prod
