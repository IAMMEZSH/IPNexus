#!/data/data/com.termux/files/usr/bin/sh
# IPNexus launcher for Android (Termux)
# 首次运行会安装 Python；之后可直接运行：sh termux-start.sh
cd "$(dirname "$0")" || exit 1

if ! command -v python >/dev/null 2>&1; then
  echo "[IPNexus] 正在通过 Termux 安装 Python..."
  pkg update -y || true
  pkg install -y python || { echo "[IPNexus] Python 安装失败"; exit 1; }
fi

# 保持 CPU 唤醒，避免息屏杀后台；没有 termux-api 时忽略
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true

echo "[IPNexus] 手机本机访问：http://127.0.0.1:8765"
echo "[IPNexus] 同一 Wi-Fi 的其他设备请用本窗口显示的局域网地址。"
echo "[IPNexus] 按 Ctrl+C 停止。"
exec python server.py --no-browser "$@"
