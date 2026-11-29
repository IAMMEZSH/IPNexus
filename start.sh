#!/usr/bin/env sh
# IPNexus launcher for Linux / macOS
cd "$(dirname "$0")" || exit 1

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "[IPNexus] 未找到 Python 3。"
  echo "Debian/Ubuntu: sudo apt install python3"
  echo "Fedora:        sudo dnf install python3"
  echo "Arch:          sudo pacman -S python"
  echo "macOS:         xcode-select --install  或从 python.org 安装"
  exit 1
fi

if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
  echo "[IPNexus] 需要 Python 3.9 或更新版本。当前："
  "$PY" --version
  exit 1
fi

exec "$PY" server.py "$@"
