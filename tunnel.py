#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPNexus optional public tunnel (supreme administrator only).

The tunnel is never started automatically and there is no direct command-line
start. Only the IPNexus server may open it, and only after both conditions are
true in the same session:

  1. the account is the owner account, and
  2. the owner has imported keys/supreme.key and supreme powers are active.

The server exposes POST /api/tunnel/start and POST /api/tunnel/stop; both
re-check the session on every call. The web interface shows the controls only
inside the supreme panel. When the supreme session is locked, logged out,
expires, or the server stops, the tunnel is closed automatically.

The CLI is limited to diagnostics and local emergency shutdown:

    python tunnel.py --status
    python tunnel.py --stop

Starting cloudflared directly is disabled. cloudflared is an external binary:
https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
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
START_TIMEOUT_SECONDS = 30


class TunnelError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


_lock = threading.Lock()
_managed = {
    "proc": None,
    "url": None,
    "started_by": None,
    "data_dir": None,
    "tail": [],
}


def data_dir(argv_data_dir=None):
    return os.path.abspath(argv_data_dir or os.path.join(BASE_DIR, "data"))


def state_path(argv_data_dir=None):
    return os.path.join(data_dir(argv_data_dir), "tunnel.json")


def read_any_state(argv_data_dir=None):
    """Return the state file even if its heartbeat is stale."""
    path = state_path(argv_data_dir)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def read_state(argv_data_dir=None):
    """Return a fresh, URL-valid tunnel state, otherwise None."""
    raw = read_any_state(argv_data_dir)
    if not raw:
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


def remove_state(argv_data_dir=None, only_pid=None):
    path = state_path(argv_data_dir)
    if only_pid is not None:
        raw = read_any_state(argv_data_dir)
        try:
            if raw and int(raw.get("pid") or 0) != int(only_pid):
                return
        except (TypeError, ValueError):
            return
    try:
        os.remove(path)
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


def install_hint():
    return (
        "cloudflared is not installed on the server host. Install it first "
        "(Windows: winget install --id Cloudflare.cloudflared; macOS: brew install cloudflared; "
        "Linux/Termux: use your package manager or the official binary)."
    )


def _is_pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "PID eq {}".format(pid), "/FO", "CSV", "/NH"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=5,
            ).stdout.decode("utf-8", "replace").lower()
            return "cloudflared" in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/{}/cmdline".format(pid), "rb") as fh:
            return b"cloudflared" in fh.read().lower()
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "comm="],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).stdout.decode("utf-8", "replace").lower()
        return "cloudflared" in out
    except Exception:
        return False


def _kill_pid(pid):
    if not _is_pid_alive(pid):
        return False
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
        else:
            os.kill(int(pid), signal.SIGTERM)
        return True
    except Exception:
        return False


def _terminate_process(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=6)
        return
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def _monitor(proc, ddir, started_by, ready):
    started_at = int(time.time())
    done = threading.Event()

    def heartbeat():
        while not done.wait(HEARTBEAT_SECONDS):
            if proc.poll() is not None:
                return
            with _lock:
                url = _managed.get("url")
            if not url:
                continue
            try:
                write_state(
                    {
                        "url": url,
                        "pid": proc.pid,
                        "started_at": started_at,
                        "updated_at": time.time(),
                        "started_by": started_by,
                        "managed_by": "server",
                    },
                    ddir,
                )
            except OSError:
                pass

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()

    try:
        for line in proc.stdout:
            with _lock:
                current = _managed.get("url")
                if line:
                    _managed.setdefault("tail", []).append(line.strip()[:300])
                    _managed["tail"] = _managed["tail"][-6:]
            if current:
                continue
            match = URL_RE.search(line or "")
            if not match:
                continue
            url = match.group(0)
            with _lock:
                _managed["url"] = url
            try:
                write_state(
                    {
                        "url": url,
                        "pid": proc.pid,
                        "started_at": started_at,
                        "updated_at": time.time(),
                        "started_by": started_by,
                        "managed_by": "server",
                    },
                    ddir,
                )
            except OSError:
                pass
            ready.set()
    finally:
        ready.set()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        done.set()
        beat.join(timeout=2)
        remove_state(ddir, only_pid=proc.pid)
        with _lock:
            if _managed.get("proc") is proc:
                _managed.update(
                    {"proc": None, "url": None, "started_by": None, "data_dir": None, "tail": []}
                )


def start_managed(port, argv_data_dir=None, started_by="supreme"):
    """Open the tunnel. Call only after a supreme authorization check."""
    ddir = data_dir(argv_data_dir)
    with _lock:
        proc = _managed.get("proc")
        if proc is not None and proc.poll() is None:
            if _managed.get("url"):
                return {"url": _managed["url"], "pid": proc.pid}
            raise TunnelError("starting", "The tunnel is already starting.")
        active = read_state(ddir)
        if active:
            raise TunnelError(
                "active",
                "A tunnel is already active. Stop it before starting a new one.",
            )
        exe = find_cloudflared()
        if not exe:
            raise TunnelError("cloudflared_missing", install_hint())
        local = "http://127.0.0.1:{}".format(int(port))
        try:
            new_proc = subprocess.Popen(
                [exe, "tunnel", "--url", local, "--no-autoupdate"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as exc:
            raise TunnelError("spawn_failed", "Failed to start cloudflared: {}".format(exc))
        _managed.update(
            {
                "proc": new_proc,
                "url": None,
                "started_by": started_by,
                "data_dir": ddir,
                "tail": [],
            }
        )

    ready = threading.Event()
    threading.Thread(
        target=_monitor,
        args=(new_proc, ddir, started_by, ready),
        daemon=True,
    ).start()

    if not ready.wait(START_TIMEOUT_SECONDS):
        _terminate_process(new_proc)
        raise TunnelError(
            "timeout",
            "cloudflared did not publish a public address within {} seconds. "
            "Check the server host's network access to Cloudflare.".format(START_TIMEOUT_SECONDS),
        )

    with _lock:
        url = _managed.get("url")
    if not url:
        with _lock:
            tail = list(_managed.get("tail") or [])
        detail = tail[-1] if tail else "no output"
        raise TunnelError(
            "failed",
            "cloudflared exited before assigning a public address. Last output: " + detail,
        )
    return {"url": url, "pid": new_proc.pid}


def stop_managed(argv_data_dir=None):
    """Stop the server-managed tunnel or a verified orphan cloudflared."""
    ddir = data_dir(argv_data_dir)
    with _lock:
        proc = _managed.get("proc")
    stopped = False
    if proc is not None and proc.poll() is None:
        _terminate_process(proc)
        stopped = True
    else:
        raw = read_any_state(ddir)
        try:
            pid = int((raw or {}).get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid and _kill_pid(pid):
            stopped = True
    remove_state(ddir)
    return stopped


def cleanup_orphan(argv_data_dir=None):
    """Close a tunnel left behind by a crashed server process."""
    ddir = data_dir(argv_data_dir)
    raw = read_any_state(ddir)
    if not raw:
        return False
    try:
        pid = int(raw.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    stopped = _kill_pid(pid) if pid else False
    remove_state(ddir)
    return stopped


def show_status(argv_data_dir=None):
    state = read_state(argv_data_dir)
    if not state:
        print("Tunnel: OFF (LAN only)")
        return 1
    print("Tunnel: ON")
    print("URL:    " + state["url"])
    print("PID:    " + str(state.get("pid") or "?"))
    if state.get("started_by"):
        print("BY:     " + str(state["started_by"]))
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="IPNexus tunnel diagnostics (start is restricted to the supreme administrator in the web UI)"
    )
    parser.add_argument("--data-dir", default=None, help="IPNexus data directory")
    parser.add_argument("--status", action="store_true", help="show tunnel status")
    parser.add_argument("--stop", action="store_true", help="emergency local stop")
    args = parser.parse_args()
    if args.status:
        return show_status(args.data_dir)
    if args.stop:
        if not read_any_state(args.data_dir):
            print("No active tunnel.")
            return 1
        stop_managed(args.data_dir)
        print("Tunnel stopped. IPNexus is LAN-only again.")
        return 0
    print("Direct tunnel start is disabled.")
    print("")
    print("Only the supreme administrator can open the public tunnel:")
    print("  1. Sign in to IPNexus with the owner account.")
    print("  2. Import keys/supreme.key in the Supreme panel.")
    print("  3. Use 'Open public tunnel' in that panel.")
    print("")
    print("Diagnostics: python tunnel.py --status")
    print("Emergency:   python tunnel.py --stop")
    return 2


if __name__ == "__main__":
    sys.exit(main())
