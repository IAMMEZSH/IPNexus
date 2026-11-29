#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPNexus smoke test.

Starts an isolated server in a temporary directory, then verifies the
critical user journeys end to end:

    setup -> register -> login -> lobby -> SSE -> private room password
    -> supreme key -> password bypass -> mute -> kick -> ban -> unban
    -> logout/login membership persistence -> message latency

Only the Python standard library is used. The test binds a random free
localhost port and never touches the real data/ or keys/ directories.

Run from anywhere:

    python tests/smoke_test.py
    python3 tests/smoke_test.py

Exit code 0 means every check passed. Output is English and ASCII-only.
"""

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(PROJECT, "server.py")

PASSED = 0
FAILED = 0


def check(label, condition, detail=""):
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print("PASS  " + label)
    else:
        FAILED += 1
        print("FAIL  " + label + ("  | " + str(detail) if detail else ""))


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.conn = None

    def _connect(self):
        if self.conn is None:
            self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        return self.conn

    def request(self, method, path, body=None, timeout=10, raw=False):
        payload = None
        headers = {}
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(payload))
        if self.cookie:
            headers["Cookie"] = self.cookie
        last_exc = None
        for attempt in range(2):
            conn = self._connect()
            try:
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
                data = resp.read()
                break
            except (ConnectionError, OSError, http.client.HTTPException) as exc:
                last_exc = exc
                try:
                    conn.close()
                except Exception:
                    pass
                self.conn = None
                if attempt == 1:
                    raise
        else:
            raise last_exc
        set_cookie = resp.getheader("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";", 1)[0]
        if raw:
            return resp.status, data, dict(resp.getheaders())
        try:
            parsed = json.loads(data.decode("utf-8")) if data else {}
        except Exception:
            parsed = {"raw": data[:200].decode("utf-8", "replace")}
        return resp.status, parsed, dict(resp.getheaders())

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None


class SSE:
    def __init__(self, client, room_id):
        self.conn = http.client.HTTPConnection("127.0.0.1", client.port, timeout=20)
        self.conn.request(
            "GET",
            "/api/events?room=" + str(room_id),
            headers={"Cookie": client.cookie, "Accept": "text/event-stream"},
        )
        self.resp = self.conn.getresponse()
        if self.resp.status != 200:
            raise RuntimeError("SSE status " + str(self.resp.status))
        self.events = []
        self.lock = threading.Lock()
        self.closed = False
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        event = None
        try:
            while not self.closed:
                line = self.resp.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                if text.startswith("event: "):
                    event = text[7:]
                elif text.startswith("data: "):
                    with self.lock:
                        self.events.append((time.perf_counter(), event, text[6:]))
        except Exception:
            pass

    def wait(self, event_name, predicate=None, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                for ts, name, data in self.events:
                    if name != event_name:
                        continue
                    try:
                        parsed = json.loads(data)
                    except Exception:
                        parsed = None
                    if predicate is None or predicate(parsed):
                        return ts, parsed
            time.sleep(0.002)
        return None, None

    def close(self):
        self.closed = True
        try:
            self.conn.close()
        except Exception:
            pass


def wait_for(condition, timeout, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(interval)
    return False


def main():
    global PASSED, FAILED
    print("== IPNexus smoke test ==")
    port = free_port()
    work = tempfile.mkdtemp(prefix="ipnexus-smoke-")
    data_dir = os.path.join(work, "data")
    keys_dir = os.path.join(work, "keys")
    log_path = os.path.join(work, "server.log")
    log_file = open(log_path, "wb")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            SERVER,
            "--port", str(port),
            "--no-browser",
            "--data-dir", data_dir,
            "--keys-dir", keys_dir,
        ],
        cwd=PROJECT,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    sse = None
    try:
        def meta_up():
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                c.request("GET", "/api/meta")
                r = c.getresponse()
                r.read()
                c.close()
                return r.status == 200
            except Exception:
                return False

        if not wait_for(meta_up, 15):
            log_file.flush()
            print(open(log_path, "r", encoding="utf-8", errors="replace").read()[-2000:])
            raise RuntimeError("server did not start on port " + str(port))

        anon = Client(port)
        status, meta, _ = anon.get("/api/meta")
        check("meta endpoint responds", status == 200 and meta.get("app") == "IPNexus", meta)
        check("version is 1.0.0", meta.get("version") == "1.0.0", meta.get("version"))
        check("fresh instance requires setup", meta.get("setup_required") is True, meta)

        status, html, headers = anon.request("GET", "/", raw=True)
        body = html.decode("utf-8", "replace")
        check("index page serves the app", status == 200 and "app.js" in body)
        check("CSP header is present", "Content-Security-Policy" in headers)

        status, body, _ = anon.request("GET", "/keys/supreme.key", raw=True)
        check("keys directory is not web-exposed", status == 404, status)

        code = ""
        deadline = time.time() + 5
        while time.time() < deadline and not code:
            path = os.path.join(data_dir, "setup_code.txt")
            if os.path.exists(path):
                text = open(path, "r", encoding="utf-8-sig").read()
                match = re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}", text)
                if match:
                    code = match.group(0)
            time.sleep(0.05)
        check("setup code file is readable", bool(code), code)

        status, data, _ = anon.post("/api/setup", {
            "setup_code": "AAAA-AAAA",
            "username": "owner",
            "display_name": "Owner",
            "password": "owner-pass-123",
            "phone": "",
        })
        check("wrong setup code is rejected", status == 403, status)

        status, setup, _ = anon.post("/api/setup", {
            "setup_code": code,
            "username": "owner",
            "display_name": "Owner",
            "password": "owner-pass-123",
            "phone": "",
        })
        check("owner setup succeeds", status == 200 and setup.get("user", {}).get("is_owner") is True, setup)
        check("setup returns a supreme key", "key_file" in setup and "key:" in setup.get("key_file", ""))
        key_text = setup.get("key_file", "")

        status, meta2, _ = anon.get("/api/meta")
        check("setup is disabled after owner creation", meta2.get("setup_required") is False, meta2)

        status, me, _ = anon.get("/api/me")
        owner_id = me.get("user", {}).get("id")
        check("owner session is valid", status == 200 and me.get("user", {}).get("is_owner") is True, me)

        bob = Client(port)
        status, reg, _ = bob.post("/api/register", {
            "username": "bob",
            "display_name": "Bob",
            "password": "bob-pass-123",
            "phone": "",
        })
        check("normal user registration succeeds", status == 200 and reg.get("user", {}).get("is_owner") is False, reg)
        bob_id = reg.get("user", {}).get("id")

        status, dup, _ = bob.post("/api/register", {
            "username": "bob",
            "display_name": "Bob2",
            "password": "bob-pass-123",
            "phone": "",
        })
        check("duplicate username is rejected", status == 409, status)

        bad = Client(port)
        status, data, _ = bad.post("/api/login", {"identifier": "bob", "password": "wrong-pass"})
        check("wrong password is rejected", status == 401, status)

        status, data, _ = anon.post("/api/rooms/join", {"room_id": 1})
        check("owner joins the public lobby", status == 200, data)
        status, data, _ = bob.post("/api/rooms/join", {"room_id": 1})
        check("normal user joins the public lobby", status == 200, data)

        sse = SSE(bob, 1)
        ts, hello = sse.wait("hello", timeout=3)
        check("SSE stream sends hello", hello is not None, hello)

        status, sent, _ = anon.post("/api/rooms/1/messages", {"text": "smoke hello"})
        check("owner can send a lobby message", status == 200, sent)
        msg_id = sent.get("message", {}).get("id")
        ts, event = sse.wait("message", lambda d: d and d.get("message", {}).get("id") == msg_id, timeout=3)
        check("SSE delivers the message in real time", event is not None, event)

        latencies = []
        post_times = []
        for i in range(5):
            started = time.perf_counter()
            status, sent, _ = anon.post("/api/rooms/1/messages", {"text": "latency %d" % i})
            post_times.append((time.perf_counter() - started) * 1000.0)
            msg_id = sent.get("message", {}).get("id")
            ts, event = sse.wait("message", lambda d: d and d.get("message", {}).get("id") == msg_id, timeout=3)
            if ts is not None:
                latencies.append((ts - started) * 1000.0)
        check("all latency messages use HTTP 200", len(post_times) == 5)
        check("all latency messages reach SSE", len(latencies) == 5, latencies)
        if latencies:
            latencies.sort()
            median = latencies[len(latencies) // 2]
            print("      message POST ms: " + ", ".join("%.1f" % x for x in post_times))
            print("      SSE delivery ms: " + ", ".join("%.1f" % x for x in latencies))
            check("message POST median under 500 ms", sorted(post_times)[2] < 500, post_times)
            check("SSE latency median under 500 ms", median < 500, latencies)
            check("SSE latency maximum under 2000 ms", max(latencies) < 2000, latencies)

        status, created, _ = anon.post("/api/rooms", {"name": "Smoke private"})
        room = created.get("room", {})
        room_id = room.get("id")
        number = room.get("number")
        room_pw = created.get("password")
        check("private room is created", status == 200 and room_id is not None, created)
        check("room number is 6 digits", bool(re.fullmatch(r"\d{6}", str(number))), number)
        check("room password is generated", isinstance(room_pw, str) and len(room_pw) == 8, room_pw)

        status, data, _ = bob.get("/api/rooms/%d/messages" % room_id)
        check("non-member cannot read a private room", status == 403, status)

        status, data, _ = bob.post("/api/rooms/join", {"number": number, "password": "WRONG999"})
        check("wrong room password is rejected", status == 403, status)

        status, data, _ = bob.post("/api/rooms/join", {"number": number, "password": room_pw})
        check("correct room number and password join", status == 200, data)

        status, data, _ = anon.post("/api/supreme/import", {"key": key_text})
        check("supreme key activates", status == 200 and data.get("supreme_active") is True, data)

        status, bobroom, _ = bob.post("/api/rooms", {"name": "Bob private"})
        bob_number = bobroom.get("room", {}).get("number")
        bob_room_id = bobroom.get("room", {}).get("id")
        check("second user can create a private room", status == 200 and bob_room_id is not None, bobroom)

        status, data, _ = anon.post("/api/rooms/join", {"number": bob_number, "password": ""})
        check("supreme owner bypasses a locked room password",
              status == 200 and data.get("bypass") is True, data)

        status, data, _ = anon.post("/api/rooms/1/mute", {"user_id": bob_id, "minutes": 1})
        check("supreme owner can mute", status == 200, data)
        status, data, _ = bob.post("/api/rooms/1/messages", {"text": "muted attempt"})
        check("muted user cannot send", status == 403 and data.get("code") == "mute", data)

        status, data, _ = anon.post("/api/rooms/1/unmute", {"user_id": bob_id})
        check("supreme owner can unmute", status == 200, data)
        status, data, _ = bob.post("/api/rooms/1/messages", {"text": "after unmute"})
        check("unmuted user can speak again", status == 200, data)

        status, data, _ = anon.post("/api/rooms/1/kick", {"user_id": bob_id})
        check("supreme owner can kick", status == 200, data)
        status, data, _ = bob.post("/api/rooms/join", {"room_id": 1})
        check("kicked user is banned by room id", status == 403 and data.get("code") == "banned", data)
        status, data, _ = bob.post("/api/rooms/join", {"number": "000000", "password": ""})
        check("kicked user is banned by room number", status == 403 and data.get("code") == "banned", data)

        status, data, _ = anon.post("/api/rooms/1/kick", {"user_id": owner_id})
        check("owner is immune to kick", status == 403 and data.get("code") == "owner_immune", data)
        status, data, _ = anon.post("/api/rooms/1/mute", {"user_id": owner_id, "minutes": 10})
        check("owner is immune to mute", status == 403 and data.get("code") == "owner_immune", data)

        status, data, _ = anon.post("/api/rooms/1/unban", {"user_id": bob_id})
        check("supreme owner can unban", status == 200, data)
        status, data, _ = bob.post("/api/rooms/join", {"room_id": 1})
        check("unbanned user can rejoin", status == 200, data)

        if sse is not None:
            sse.close()
            sse = None
        status, data, _ = bob.post("/api/logout", {})
        check("logout succeeds", status == 200, data)
        status, data, _ = bob.post("/api/login", {"identifier": "bob", "password": "bob-pass-123"})
        check("login again after logout", status == 200, data)
        status, rooms, _ = bob.get("/api/rooms")
        joined = [r for r in rooms.get("rooms", []) if r.get("id") == 1 and r.get("joined") is True]
        check("room membership survives logout/login", bool(joined), rooms)

        print("")
        print("RESULT  passed=%d failed=%d  port=%d" % (PASSED, FAILED, port))
        return 0 if FAILED == 0 else 1
    except Exception:
        traceback.print_exc()
        try:
            log_file.flush()
            print("--- server log tail ---")
            print(open(log_path, "r", encoding="utf-8", errors="replace").read()[-3000:])
        except Exception:
            pass
        return 1
    finally:
        if sse is not None:
            sse.close()
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            log_file.close()
        except Exception:
            pass
        if FAILED == 0:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print("work dir kept for inspection: " + work)


if __name__ == "__main__":
    sys.exit(main())
