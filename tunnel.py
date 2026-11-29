#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPNexus optional public tunnel.

Starts a Cloudflare quick tunnel (cloudflared) for the local IPNexus server.
The tunnel is never started automatically: IPNexus stays LAN-only until you
run this script yourself. While cloudflared is running, a random
https://<name>.trycloudflare.com address is written to data/tunnel.json and
shown in the web interface. When the tunnel stops, the address disappears.

Usage:
    python tunnel.py                     start a tunnel for http://127.0.0.1:8765
    python tunnel.py --port 8765         choose the local port
    python tunnel.py --cloudflared PATH  choose the cloudflared binary
    python tunnel.py --status            show whether a tunnel is active
    python tunnel.py --stop              stop the tunnel started by this script

The script only uses the Python standard library. cloudflared itself is an
external binary; install it from
https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
and put it on PATH, or pass --cloudflared.

Keep this window open while the tunnel is in use. Press Ctrl+C to stop.
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = 8765
URL_RE = re.compile(r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*\.trycloudflare\.com")
HEARTBEAT_SECONDS = 5
STALE_SECONDS = 30


def data_dir(argv_data_dir=None):
    return os.path.abspath(argv_data_dir or os.path.join(BASE_DIR, "data"))


def state_path(argv_data_dir=None):
    return os.path.join(data_dir(argv_data_dir), "tunnel.json")


def read_state(argv_data_dir=None):
    path = state_path(argv_data_dir)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    url = str(raw.get("url") or "")
    if not URL_RE.fullmatch(url):
        return None
    try:
        updated = float(raw.get("updated_at") or 0)
    except (TypeError, ValueError):
        updated = 0
    if time.time() - updated > STALE_SECONDS:
        return None
    return raw


def write_state(state, argv_data_dir=None):
    path = state_path(argv_data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def remove_state(argv_data_dir=None):
    try:
        os.remove(state_path(argv_data_dir))
    except OSError:
        pass


def find_cloudflared(explicit=None):
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    env = os.environ.get("CLOUDFLARED")
    if env and os.path.isfile(env):
        return env
    found = shutil.which("cloudflared")
    if found:
        return found
    names = ("cloudflared.exe", "cloudflared") if os.name == "nt" else ("cloudflared",)
    candidates = []
    for name in names:
        candidates.append(os.path.join(BASE_DIR, name))
        candidates.append(os.path.join(BASE_DIR, "tools", name))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def print_install_help():
    print("cloudflared was not found.")
    print("Download it from:")
    print("  https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/")
    print("")
    print("Windows:  winget install --id Cloudflare.cloudflared")
    print("macOS:    brew install cloudflared")
    print("Linux:    follow the .deb/.rpm or binary instructions on the page above")
    print("Termux:   pkg install cloudflared   (if your mirror provides it)")
    print("Or pass an explicit path: python tunnel.py --cloudflared /path/to/cloudflared")


def stop_process(pid):
    if not pid:
        return False
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(int(pid), signal.SIGTERM)
        return True
    except Exception:
        return False


def show_status(argv_data_dir=None):
    state = read_state(argv_data_dir)
    if not state:
        print("Tunnel: OFF (LAN only)")
        return 1
    print("Tunnel: ON")
    print("URL:    " + state["url"])
    print("PID:    " + str(state.get("pid") or "?"))
    return 0


def start(args):
    existing = read_state(args.data_dir)
    if existing:
        print("A tunnel is already active:")
        print("  " + existing["url"])
        print("Stop it first with: python tunnel.py --stop")
        return 1
    exe = find_cloudflared(args.cloudflared)
    if not exe:
        print_install_help()
        return 1
    local = "http://127.0.0.1:" + str(args.port)
    cmd = [exe, "tunnel", "--url", local, "--no-autoupdate"]
    print("Starting Cloudflare quick tunnel for " + local)
    print("Binary: " + exe)
    print("Waiting for the random public address. Keep this window open.")
    print("Press Ctrl+C to stop the tunnel.")
    print("")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        print("Failed to start cloudflared: " + str(exc))
        return 1

    state_lock = threading.Lock()
    found = {"url": None}
    started_at = int(time.time())

    def heartbeat():
        while proc.poll() is None:
            with state_lock:
                url = found["url"]
            if url:
                try:
                    write_state({
                        "url": url,
                        "pid": proc.pid,
                        "started_at": started_at,
                        "updated_at": time.time(),
                    }, args.data_dir)
                except OSError:
                    pass
            time.sleep(HEARTBEAT_SECONDS)

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()

    def on_signal(_signum, _frame):
        try:
            proc.terminate()
        except Exception:
            pass

    try:
        signal.signal(signal.SIGINT, on_signal)
        signal.signal(signal.SIGTERM, on_signal)
    except (ValueError, OSError):
        pass

    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            if not found["url"]:
                match = URL_RE.search(line)
                if match:
                    found["url"] = match.group(0)
                    with state_lock:
                        write_state({
                            "url": found["url"],
                            "pid": proc.pid,
                            "started_at": started_at,
                            "updated_at": time.time(),
                        }, args.data_dir)
                    print("")
                    print("=" * 66)
                    print(" PUBLIC TUNNEL ACTIVE")
                    print(" " + found["url"])
                    print("=" * 66)
                    print(" Anyone with this random address can open the login page.")
                    print(" Supreme powers still require the imported key file.")
                    print(" This address disappears when you stop this script.")
                    print("")
                    continue
            if line:
                print(line)
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        remove_state(args.data_dir)
        print("")
        print("Tunnel closed. IPNexus is LAN-only again.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Optional Cloudflare quick tunnel for IPNexus")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="local IPNexus port")
    parser.add_argument("--cloudflared", default=None, help="path to the cloudflared binary")
    parser.add_argument("--data-dir", default=None, help="IPNexus data directory")
    parser.add_argument("--status", action="store_true", help="show tunnel status")
    parser.add_argument("--stop", action="store_true", help="stop the active tunnel")
    args = parser.parse_args()
    if args.status:
        return show_status(args.data_dir)
    if args.stop:
        state = read_state(args.data_dir)
        if not state:
            print("No active tunnel.")
            return 1
        stop_process(state.get("pid"))
        remove_state(args.data_dir)
        print("Tunnel stopped.")
        return 0
    return start(args)


if __name__ == "__main__":
    sys.exit(main())
