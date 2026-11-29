#!/bin/sh
# Optional Cloudflare quick tunnel for IPNexus.
# Keep this terminal open while the tunnel is in use. Ctrl+C stops it.
set -e
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
  exec python3 tunnel.py "$@"
else
  exec python tunnel.py "$@"
fi
