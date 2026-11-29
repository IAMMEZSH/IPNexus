#!/bin/sh
# IPNexus launcher for iOS (iSH, Alpine-based)
# 首次运行：apk add python3；然后：sh ish-start.sh
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "[IPNexus] 正在安装 Python（iSH 内需要联网）..."
  apk add python3 || { echo "[IPNexus] Python 安装失败"; exit 1; }
fi

echo "[IPNexus] iPhone/iPad 本机访问：http://127.0.0.1:8765"
echo "[IPNexus] iSH 在后台可能被 iOS 暂停；演示或长期运行建议用电脑/服务器，手机浏览器作为客户端。"
exec python3 server.py --no-browser "$@"
