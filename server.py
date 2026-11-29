#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPNexus 1.0 — 通过 IP:端口 连接的聊天服务器
纯 Python 标准库，无第三方依赖。

功能：
  - 账号注册/登录（用户名或手机号 + 密码，PBKDF2 哈希）
  - 房间号 + 房间密码；房号默认不在大厅公开，凭邀请进入
  - SSE 实时消息、在线成员、断线重连
  - 最高管理员：必须导入密钥文件才能激活；可免密进入任意房间、踢人、禁言
  - 最高管理员账号本身不可被踢/禁言；其他人没有管理接口
  - 局域网 UDP 发现（端口 39001）
  - 公网部署：服务器监听 0.0.0.0，客户端用 http://公网IP:端口 连接
"""

import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import socket
import sqlite3
import ssl
import sys
import threading
import time
import traceback
import unicodedata
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

APP_NAME = "IPNexus"
VERSION = "1.0.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.abspath(os.path.join(BASE_DIR, "web"))

APP_CFG = {
    "port": 8765,
    "data_dir": os.path.join(BASE_DIR, "data"),
    "keys_dir": os.path.join(BASE_DIR, "keys"),
    "tls": False,
}

PBKDF2_ITERS = 200_000
SESSION_DAYS = 30
SUPREME_HOURS = 8
MAX_BODY = 256 * 1024
SESSION_COOKIE = "ipn_session"
DISCOVERY_PORT = 39001
ROOM_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
SETUP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

DB = None
DB_LOCK = threading.RLock()

PRESENCE = {}          # room_id -> {session_hash: info}
PRES_LOCK = threading.RLock()
ACCESS_LOCK = threading.Lock()

RATE_LOCK = threading.Lock()
LOGIN_FAILS = {}
REG_RATE = {}
JOIN_RATE = {}
MSG_RATE = {}
ROOM_RATE = {}
SETUP_RATE = {}
SUPREME_RATE = {}

DUMMY_HASH = None


class ApiError(Exception):
    def __init__(self, status, message, code=None, extra=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.extra = extra or {}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_ts():
    return int(time.time())


def sha256_hex(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_password(password):
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERS)
    return "pbkdf2_sha256${}${}${}".format(PBKDF2_ITERS, salt, dk.hex())


def verify_password(password, stored):
    try:
        algo, iters, salt, expected = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), expected)
    except Exception:
        return False


def normalize_setup_code(value):
    return re.sub(r"[\s\-_]", "", str(value or "")).upper()


def normalize_phone(value):
    raw = re.sub(r"[\s\-()]", "", str(value or ""))
    if raw.startswith("+"):
        raw = raw[1:]
    if not raw:
        return None
    if not raw.isdigit() or not (5 <= len(raw) <= 20):
        raise ApiError(400, "手机号格式不正确（5-20 位数字）", "bad_phone")
    return raw


def mask_phone(phone):
    if not phone:
        return ""
    if len(phone) >= 7:
        return phone[:3] + "****" + phone[-4:]
    return "****"


def validate_username(value):
    username = str(value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{3,20}", username):
        raise ApiError(400, "用户名需为 3-20 位字母、数字、下划线、点或短横线", "bad_username")
    return username


def validate_display_name(value):
    name = str(value or "").strip()
    if not (1 <= len(name) <= 24):
        raise ApiError(400, "昵称需为 1-24 个字符", "bad_display_name")
    for ch in name:
        if unicodedata.category(ch).startswith("C"):
            raise ApiError(400, "昵称包含不可见控制字符", "bad_display_name")
    return name


def validate_password(value):
    password = str(value or "")
    if not (6 <= len(password) <= 128):
        raise ApiError(400, "密码需为 6-128 位", "bad_password")
    return password


def rate_allow(store, key, limit, window):
    nowt = time.time()
    with RATE_LOCK:
        arr = [t for t in store.get(key, []) if nowt - t < window]
        if len(arr) >= limit:
            store[key] = arr
            return False
        arr.append(nowt)
        store[key] = arr
        return True


def recent_count(store, key, window):
    nowt = time.time()
    with RATE_LOCK:
        arr = [t for t in store.get(key, []) if nowt - t < window]
        store[key] = arr
        return len(arr)


def note_failure(store, key):
    with RATE_LOCK:
        store.setdefault(key, []).append(time.time())


def clear_failures(store, key):
    with RATE_LOCK:
        store.pop(key, None)


def rate_cleaner():
    stores = (LOGIN_FAILS, REG_RATE, JOIN_RATE, MSG_RATE, ROOM_RATE, SETUP_RATE, SUPREME_RATE)
    while True:
        time.sleep(300)
        cutoff = time.time() - 7200
        with RATE_LOCK:
            for store in stores:
                for key in list(store.keys()):
                    arr = [t for t in store[key] if t >= cutoff]
                    if arr:
                        store[key] = arr
                    else:
                        store.pop(key, None)


def local_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            ips.add(ip)
    except Exception:
        pass
    return sorted(ip for ip in ips if ip and not ip.startswith("127."))


def scheme():
    return "https" if APP_CFG.get("tls") else "http"


def lan_urls():
    return ["{}://{}:{}".format(scheme(), ip, APP_CFG["port"]) for ip in local_ips()]


def key_file_path():
    return os.path.join(APP_CFG["keys_dir"], "supreme.key")


def setup_code_path():
    return os.path.join(APP_CFG["data_dir"], "setup_code.txt")


def access_log_path():
    return os.path.join(APP_CFG["data_dir"], "access.log")


def append_access_log(line):
    try:
        os.makedirs(APP_CFG["data_dir"], exist_ok=True)
        with ACCESS_LOCK:
            with open(access_log_path(), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 数据库
# ---------------------------------------------------------------------------

def db_path():
    return os.path.join(APP_CFG["data_dir"], "ipnexus.db")


def init_db():
    global DB
    os.makedirs(APP_CFG["data_dir"], exist_ok=True)
    os.makedirs(APP_CFG["keys_dir"], exist_ok=True)
    DB = sqlite3.connect(db_path(), check_same_thread=False)
    DB.row_factory = sqlite3.Row
    DB.execute("PRAGMA journal_mode=WAL")
    DB.execute("PRAGMA synchronous=NORMAL")
    DB.execute("PRAGMA busy_timeout=5000")
    DB.execute("PRAGMA foreign_keys=ON")
    DB.executescript(
        """
        CREATE TABLE IF NOT EXISTS settings (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            display_name TEXT NOT NULL,
            phone TEXT UNIQUE,
            pw TEXT NOT NULL,
            is_owner INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            supreme_until INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            pw TEXT,
            is_public INTEGER NOT NULL DEFAULT 0,
            created_by INTEGER,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memberships (
            user_id INTEGER NOT NULL,
            room_id INTEGER NOT NULL,
            joined_at INTEGER NOT NULL,
            PRIMARY KEY (user_id, room_id)
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_messages_room ON messages(room_id, id);
        CREATE TABLE IF NOT EXISTS bans (
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            by_user INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (room_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS mutes (
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            until_ts INTEGER NOT NULL,
            by_user INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (room_id, user_id)
        );
        """
    )
    legacy_members = dbq(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='members'",
        one=True,
    )
    if legacy_members:
        dbx(
            "INSERT OR IGNORE INTO memberships(user_id, room_id, joined_at) "
            "SELECT user_id, room_id, MIN(joined_at) FROM members GROUP BY user_id, room_id"
        )
        dbx("DROP TABLE members")
    if not dbq("SELECT 1 FROM rooms WHERE is_public=1 LIMIT 1", one=True):
        DB.execute(
            "INSERT OR IGNORE INTO rooms(number, name, pw, is_public, created_by, created_at) VALUES(?,?,?,?,?,?)",
            ("000000", "世界大厅", None, 1, None, now_ts()),
        )
    DB.commit()
    cleanup_sessions()


def cleanup_sessions():
    nowt = now_ts()
    dbx("DELETE FROM sessions WHERE expires_at <= ?", (nowt,))


def dbq(sql, args=(), one=False):
    with DB_LOCK:
        cur = DB.execute(sql, args)
        rows = cur.fetchall()
        if one:
            return dict(rows[0]) if rows else None
        return [dict(r) for r in rows]


def dbx(sql, args=()):
    with DB_LOCK:
        cur = DB.execute(sql, args)
        DB.commit()
        return cur.lastrowid


def setting(key, default=None):
    row = dbq("SELECT v FROM settings WHERE k=?", (key,), one=True)
    return row["v"] if row else default


def set_setting(key, value):
    dbx(
        "INSERT INTO settings(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
        (key, str(value)),
    )


def owner_exists():
    return dbq("SELECT id FROM users WHERE is_owner=1 LIMIT 1", one=True) is not None


def ensure_setup_code():
    if owner_exists():
        try:
            os.remove(setup_code_path())
        except OSError:
            pass
        return None
    code = setting("setup_code")
    if not code:
        raw = "".join(secrets.choice(SETUP_ALPHABET) for _ in range(8))
        code = raw[:4] + "-" + raw[4:]
        set_setting("setup_code", code)
    try:
        with open(setup_code_path(), "w", encoding="utf-8-sig", newline="\n") as fh:
            fh.write("IPNexus 首次安装验证码: {}\n".format(code))
            fh.write("浏览器打开 http://127.0.0.1:{} ，按页面提示创建最高管理员。\n".format(APP_CFG["port"]))
    except OSError:
        pass
    return code


# ---------------------------------------------------------------------------
# 账号 / 会话
# ---------------------------------------------------------------------------

def create_session(user_id):
    token = secrets.token_urlsafe(32)
    h = sha256_hex(token)
    ts = now_ts()
    dbx(
        "INSERT INTO sessions(token_hash, user_id, created_at, expires_at, supreme_until) VALUES(?,?,?,?,0)",
        (h, user_id, ts, ts + SESSION_DAYS * 86400),
    )
    return token


def session_cookie(token, clear=False):
    if clear:
        cookie = "{}={}; Path=/; HttpOnly; SameSite=Lax; Max-Age=0".format(SESSION_COOKIE, "")
    else:
        cookie = "{}={}; Path=/; HttpOnly; SameSite=Lax; Max-Age={}".format(
            SESSION_COOKIE, token, SESSION_DAYS * 86400
        )
    if APP_CFG.get("tls"):
        cookie += "; Secure"
    return cookie


def public_user(row, include_phone=False):
    data = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_owner": bool(row["is_owner"]),
        "frame": "supreme" if row["is_owner"] else "",
    }
    if include_phone:
        data["phone"] = mask_phone(row.get("phone"))
    return data


def user_by_id(user_id):
    return dbq("SELECT * FROM users WHERE id=?", (user_id,), one=True)


def user_by_login(identifier):
    return dbq(
        "SELECT * FROM users WHERE username=? COLLATE NOCASE OR phone=? LIMIT 1",
        (identifier, identifier),
        one=True,
    )


def is_member(user_id, room_id):
    return dbq(
        "SELECT 1 FROM memberships WHERE user_id=? AND room_id=?",
        (user_id, room_id),
        one=True,
    ) is not None


def is_banned(room_id, user_id):
    return dbq(
        "SELECT 1 FROM bans WHERE room_id=? AND user_id=?",
        (room_id, user_id),
        one=True,
    ) is not None


def get_room(room_id=None, number=None):
    if room_id is not None:
        return dbq(
            "SELECT r.*, u.display_name AS creator_name FROM rooms r "
            "LEFT JOIN users u ON u.id=r.created_by WHERE r.id=?",
            (room_id,),
            one=True,
        )
    return dbq(
        "SELECT r.*, u.display_name AS creator_name FROM rooms r "
        "LEFT JOIN users u ON u.id=r.created_by WHERE r.number=?",
        (number,),
        one=True,
    )


def room_online(room_id):
    with PRES_LOCK:
        return len({info["user_id"] for info in PRESENCE.get(room_id, {}).values()})


def room_public(room, viewer, force_number=False):
    joined = is_member(viewer["id"], room["id"]) if viewer else False
    mine = bool(viewer and room["created_by"] == viewer["id"])
    supreme = bool(viewer and viewer.get("supreme"))
    visible = bool(force_number or room["is_public"] or mine or joined or supreme)
    member_total = dbq(
        "SELECT COUNT(*) AS c FROM memberships WHERE room_id=?",
        (room["id"],),
        one=True,
    )["c"]
    return {
        "id": room["id"],
        "number": room["number"] if visible else "••••••",
        "number_hidden": not visible,
        "name": room["name"],
        "is_public": bool(room["is_public"]),
        "online": room_online(room["id"]),
        "members": int(member_total or 0),
        "joined": joined,
        "mine": mine,
        "created_by": room["created_by"],
        "created_by_name": room.get("creator_name") or "",
        "created_at": room["created_at"],
    }


# ---------------------------------------------------------------------------
# 在线成员 / 广播
# ---------------------------------------------------------------------------

def members_payload(room_id):
    rows = dbq(
        "SELECT DISTINCT u.id, u.username, u.display_name, u.is_owner "
        "FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.room_id=?",
        (room_id,),
    )
    with PRES_LOCK:
        sessions = list(PRESENCE.get(room_id, {}).values())
    online = {}
    for info in sessions:
        uid = info["user_id"]
        item = online.get(uid)
        if not item:
            item = {
                "id": uid,
                "username": info["username"],
                "display_name": info["display_name"],
                "is_owner": bool(info["is_owner"]),
                "sessions": 0,
            }
            online[uid] = item
        item["sessions"] += 1
    mutes = {
        r["user_id"]: r["until_ts"]
        for r in dbq("SELECT user_id, until_ts FROM mutes WHERE room_id=?", (room_id,))
    }
    nowt = now_ts()
    for uid in list(mutes.keys()):
        until = mutes[uid]
        if until and until <= nowt:
            mutes.pop(uid, None)
            try:
                dbx("DELETE FROM mutes WHERE room_id=? AND user_id=?", (room_id, uid))
            except Exception:
                pass
    out = []
    seen = set()
    for row in rows:
        uid = row["id"]
        seen.add(uid)
        p = online.get(uid)
        out.append({
            "id": uid,
            "username": row["username"],
            "display_name": p["display_name"] if p else row["display_name"],
            "is_owner": bool(row["is_owner"]),
            "frame": "supreme" if row["is_owner"] else "",
            "online": bool(p),
            "sessions": p["sessions"] if p else 0,
            "muted_until": mutes.get(uid),
        })
    for uid, p in online.items():
        if uid in seen:
            continue
        out.append({
            "id": uid,
            "username": p["username"],
            "display_name": p["display_name"],
            "is_owner": bool(p["is_owner"]),
            "frame": "supreme" if p["is_owner"] else "",
            "online": True,
            "sessions": p["sessions"],
            "muted_until": mutes.get(uid),
        })
    out.sort(key=lambda u: (0 if u["is_owner"] else 1, 0 if u["online"] else 1, u["display_name"].lower()))
    return out


def broadcast(room_id, event, data, only_user=None):
    if not PRESENCE.get(room_id) and only_user is None:
        return
    payload = "event: {}\ndata: {}\n\n".format(
        event, json.dumps(data, ensure_ascii=False)
    ).encode("utf-8")
    with PRES_LOCK:
        targets = list(PRESENCE.get(room_id, {}).items())
    for _, info in targets:
        if only_user is not None and info["user_id"] != only_user:
            continue
        try:
            info["q"].put_nowait(payload)
        except queue.Full:
            pass


def send_to_user_in_room(room_id, user_id, event, data):
    broadcast(room_id, event, data, only_user=user_id)


def remove_presence_for_session(session_hash):
    changed = []
    with PRES_LOCK:
        for room_id in list(PRESENCE.keys()):
            targets = [
                cid for cid, info in PRESENCE[room_id].items()
                if info.get("session_hash") == session_hash
            ]
            for cid in targets:
                PRESENCE[room_id].pop(cid, None)
            if targets:
                changed.append(room_id)
            if not PRESENCE[room_id]:
                PRESENCE.pop(room_id, None)
    for room_id in changed:
        try:
            broadcast(room_id, "presence", {"members": members_payload(room_id)})
        except Exception:
            pass


def remove_presence_for_session_in_room(session_hash, room_id):
    with PRES_LOCK:
        targets = [
            cid for cid, info in PRESENCE.get(room_id, {}).items()
            if info.get("session_hash") == session_hash
        ]
        for cid in targets:
            PRESENCE.get(room_id, {}).pop(cid, None)
        if not PRESENCE.get(room_id):
            PRESENCE.pop(room_id, None)
    return targets


def remove_presence_for_user_in_room(room_id, user_id):
    with PRES_LOCK:
        targets = [
            cid for cid, info in PRESENCE.get(room_id, {}).items()
            if info["user_id"] == user_id
        ]
        for cid in targets:
            PRESENCE.get(room_id, {}).pop(cid, None)
        if not PRESENCE.get(room_id):
            PRESENCE.pop(room_id, None)
    return targets


# ---------------------------------------------------------------------------
# 局域网发现
# ---------------------------------------------------------------------------

def discovery_listener():
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", DISCOVERY_PORT))
    except OSError as exc:
        print("[发现] UDP {} 绑定失败：{}（局域网发现可能不可用）".format(DISCOVERY_PORT, exc))
        if sock:
            sock.close()
        return
    while True:
        try:
            data, addr = sock.recvfrom(2048)
            if data.strip() != b"IPNEXUS_DISCOVER":
                continue
            reply = json.dumps({
                "app": "ipnexus",
                "name": socket.gethostname(),
                "port": APP_CFG["port"],
                "version": VERSION,
            }, ensure_ascii=False).encode("utf-8")
            sock.sendto(reply, addr)
        except Exception:
            time.sleep(0.2)


def discover_servers():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.2)
    try:
        sock.bind(("", 0))
    except OSError:
        pass
    message = b"IPNEXUS_DISCOVER"
    targets = {("255.255.255.255", DISCOVERY_PORT)}
    for ip in local_ips():
        parts = ip.split(".")
        if len(parts) == 4:
            targets.add((".".join(parts[:3]) + ".255", DISCOVERY_PORT))
    for target in targets:
        try:
            sock.sendto(message, target)
        except OSError:
            pass
    results = {}
    deadline = time.time() + 1.8
    self_ips = set(local_ips()) | {"127.0.0.1"}
    while time.time() < deadline:
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            payload = json.loads(data.decode("utf-8"))
        except Exception:
            continue
        if payload.get("app") != "ipnexus":
            continue
        try:
            port = int(payload.get("port"))
        except Exception:
            continue
        if port == APP_CFG["port"] and addr[0] in self_ips:
            continue
        results[(addr[0], port)] = {
            "ip": addr[0],
            "port": port,
            "name": str(payload.get("name") or "IPNexus"),
            "version": str(payload.get("version") or ""),
            "url": "{}://{}:{}".format(scheme(), addr[0], port),
        }
    sock.close()
    return sorted(results.values(), key=lambda item: (item["name"].lower(), item["ip"]))


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    server_version = "IPNexus/" + VERSION
    sys_version = ""

    # ---------------- 通用 ----------------

    def log_message(self, fmt, *args):
        try:
            message = fmt % args
        except Exception:
            message = str(fmt)
        append_access_log("{} {} {}".format(
            time.strftime("%Y-%m-%d %H:%M:%S"),
            self.client_address[0],
            message,
        ))

    def current(self):
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        if not morsel:
            return None
        token = morsel.value
        if not token:
            return None
        row = dbq(
            "SELECT s.token_hash AS sh, s.supreme_until AS su, "
            "u.id, u.username, u.display_name, u.phone, u.is_owner "
            "FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>?",
            (sha256_hex(token), now_ts()),
            one=True,
        )
        if not row:
            return None
        row["supreme"] = bool(row["is_owner"] and row["su"] and row["su"] > now_ts())
        return row

    def require_user(self):
        user = self.current()
        if not user:
            self.fail(401, "请先登录", "auth")
            return None
        return user

    def require_supreme(self, user):
        if not user.get("supreme"):
            self.fail(403, "需要激活最高权限（导入密钥文件）", "supreme")
            return False
        return True

    def same_origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return origin in ("http://" + host, "https://" + host)

    def read_body(self):
        """Read the request body once so HTTP/1.1 keep-alive stays in sync.

        Every POST consumes its body before any early rejection. Otherwise
        bytes from a rejected request would be parsed as the next request
        line and the connection would return 400/501 for valid requests.
        """
        cached = getattr(self, "_body_cache", None)
        if cached is not None:
            return cached
        length = self.headers.get("Content-Length")
        try:
            length = int(length or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            self.close_connection = True
            self.fail(413, "请求体过大", "too_large")
            return None
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            self.close_connection = True
            self.fail(411, "不支持分块请求", "chunked")
            return None
        try:
            raw = self.rfile.read(length) if length else b"{}"
        except (OSError, ValueError):
            self.close_connection = True
            return None
        self._body_cache = raw
        return raw

    def read_json(self):
        raw = self.read_body()
        if raw is None:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self.fail(400, "请求格式错误", "bad_json")
            return None
        if not isinstance(data, dict):
            self.fail(400, "请求格式错误", "bad_json")
            return None
        return data

    def base_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
            "img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'",
        )

    def json_response(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.base_headers()
        if headers:
            for key, value in headers:
                self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def fail(self, status, message, code=None, extra=None):
        obj = {"error": message}
        if code:
            obj["code"] = code
        if extra:
            obj.update(extra)
        self.json_response(obj, status)

    # ---------------- 路由 ----------------

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/events":
                self.handle_events(parse_qs(parsed.query))
                return
            if path == "/api/meta":
                return self.api_meta()
            if path == "/api/me":
                return self.api_me()
            if path == "/api/rooms":
                return self.api_rooms_list()
            m = re.fullmatch(r"/api/rooms/(\d+)/messages", path)
            if m:
                return self.api_messages_get(int(m.group(1)), parse_qs(parsed.query))
            m = re.fullmatch(r"/api/rooms/(\d+)/members", path)
            if m:
                return self.api_members(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/moderation", path)
            if m:
                return self.api_moderation(int(m.group(1)))
            if path.startswith("/api/"):
                return self.fail(404, "接口不存在", "not_found")
            return self.serve_static(path)
        except ApiError as exc:
            return self.fail(exc.status, exc.message, exc.code, exc.extra)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self.fail(500, "服务器内部错误", "server")
            except Exception:
                pass

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            self._body_cache = None
            if self.read_body() is None:
                return
            if not self.same_origin_ok():
                return self.fail(403, "来源校验失败", "origin")
            if path == "/api/setup":
                return self.api_setup()
            if path == "/api/register":
                return self.api_register()
            if path == "/api/login":
                return self.api_login()
            if path == "/api/logout":
                return self.api_logout()
            if path == "/api/supreme/import":
                return self.api_supreme_import()
            if path == "/api/supreme/lock":
                return self.api_supreme_lock()
            if path == "/api/account/phone":
                return self.api_account_phone()
            if path == "/api/account/profile":
                return self.api_account_profile()
            if path == "/api/account/password":
                return self.api_account_password()
            if path == "/api/rooms":
                return self.api_rooms_create()
            if path == "/api/rooms/join":
                return self.api_rooms_join()
            m = re.fullmatch(r"/api/rooms/(\d+)/messages", path)
            if m:
                return self.api_messages_send(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/leave", path)
            if m:
                return self.api_rooms_leave(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/kick", path)
            if m:
                return self.api_rooms_kick(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/mute", path)
            if m:
                return self.api_rooms_mute(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/unmute", path)
            if m:
                return self.api_rooms_unmute(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/unban", path)
            if m:
                return self.api_rooms_unban(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/reset_password", path)
            if m:
                return self.api_rooms_reset_password(int(m.group(1)))
            if path == "/api/discover":
                return self.api_discover()
            return self.fail(404, "接口不存在", "not_found")
        except ApiError as exc:
            return self.fail(exc.status, exc.message, exc.code, exc.extra)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self.fail(500, "服务器内部错误", "server")
            except Exception:
                pass

    # ---------------- 静态文件 ----------------

    def serve_static(self, path):
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path in ("/", "/index.html"):
            rel = "index.html"
        else:
            rel = path.lstrip("/")
        full = os.path.abspath(os.path.join(WEB_DIR, rel))
        if os.path.commonpath([full, WEB_DIR]) != WEB_DIR or not os.path.isfile(full):
            return self.fail(404, "文件不存在", "not_found")
        try:
            with open(full, "rb") as fh:
                body = fh.read()
        except OSError:
            return self.fail(404, "文件不存在", "not_found")
        ext = os.path.splitext(full)[1].lower()
        mime = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
            ".json": "application/json; charset=utf-8",
        }.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.base_headers()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---------------- 元信息 / 账号 ----------------

    def api_meta(self):
        self.json_response({
            "app": APP_NAME,
            "version": VERSION,
            "setup_required": not owner_exists(),
            "lan_urls": lan_urls(),
            "discovery_port": DISCOVERY_PORT,
            "supreme_hours": SUPREME_HOURS,
        })

    def api_me(self):
        user = self.require_user()
        if not user:
            return
        self.json_response({
            "user": public_user(user, include_phone=True),
            "supreme_active": bool(user["supreme"]),
            "supreme_until": int(user["su"] or 0) if user["supreme"] else 0,
            "supreme_hours": SUPREME_HOURS,
            "key_present": os.path.isfile(key_file_path()),
        })

    def api_setup(self):
        if owner_exists():
            raise ApiError(403, "安装已完成", "setup_done")
        ip = self.client_address[0]
        if recent_count(SETUP_RATE, ip, 600) >= 10:
            raise ApiError(429, "尝试次数过多，请稍后再试", "rate")
        data = self.read_json()
        if data is None:
            return
        code = normalize_setup_code(data.get("setup_code"))
        expected = normalize_setup_code(setting("setup_code"))
        if not expected or not hmac.compare_digest(code, expected):
            note_failure(SETUP_RATE, ip)
            raise ApiError(403, "首次安装验证码不正确", "setup_code")
        username = validate_username(data.get("username"))
        display_name = validate_display_name(data.get("display_name"))
        password = validate_password(data.get("password"))
        phone = normalize_phone(data.get("phone")) if data.get("phone") else None
        if dbq("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,), one=True):
            raise ApiError(409, "用户名已被占用", "username_taken")
        if phone and dbq("SELECT 1 FROM users WHERE phone=?", (phone,), one=True):
            raise ApiError(409, "手机号已被占用", "phone_taken")

        key_token = secrets.token_urlsafe(48)
        key_text = (
            "IPNEXUS SUPREME KEY\n"
            "===================\n"
            "这是一把可移植的最高权限密钥文件。\n"
            "没有它，即使知道最高管理员账号、密码和手机号，也无法激活最高权限。\n"
            "请离线备份，不要发给别人。\n\n"
            "owner: {}\n"
            "key: {}\n"
            "created: {}\n"
        ).format(username, key_token, time.strftime("%Y-%m-%d %H:%M:%S"))
        os.makedirs(APP_CFG["keys_dir"], exist_ok=True)
        path = key_file_path()
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(key_text)
            os.replace(tmp, path)
        except OSError as exc:
            raise ApiError(500, "密钥文件写入失败：{}".format(exc), "key_write")

        try:
            with DB_LOCK:
                if DB.execute("SELECT 1 FROM users WHERE is_owner=1 LIMIT 1").fetchone():
                    raise ApiError(403, "安装已完成", "setup_done")
                cur = DB.execute(
                    "INSERT INTO users(username, display_name, phone, pw, is_owner, created_at) "
                    "VALUES(?,?,?,?,1,?)",
                    (username, display_name, phone, make_password(password), now_ts()),
                )
                uid = cur.lastrowid
                DB.execute(
                    "INSERT INTO settings(k, v) VALUES('owner_id', ?) "
                    "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                    (str(uid),),
                )
                DB.execute(
                    "INSERT INTO settings(k, v) VALUES('supreme_hash', ?) "
                    "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                    (sha256_hex(key_token),),
                )
                DB.execute(
                    "INSERT INTO settings(k, v) VALUES('setup_done', '1') "
                    "ON CONFLICT(k) DO UPDATE SET v=excluded.v"
                )
                DB.execute("DELETE FROM settings WHERE k='setup_code'")
                DB.commit()
        except ApiError:
            with DB_LOCK:
                DB.rollback()
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        except Exception:
            with DB_LOCK:
                DB.rollback()
            try:
                os.remove(path)
            except OSError:
                pass
            raise

        clear_failures(SETUP_RATE, ip)
        try:
            os.remove(setup_code_path())
        except OSError:
            pass
        row = user_by_id(uid)
        token = create_session(uid)
        payload = {
            "user": public_user(row, include_phone=True),
            "supreme_active": False,
            "supreme_until": 0,
            "key_file": key_text,
            "key_path": path,
            "key_filename": "IPNexus-最高权限密钥.key",
        }
        self.json_response(payload, headers=[("Set-Cookie", session_cookie(token))])

    def api_register(self):
        if not owner_exists():
            raise ApiError(403, "请先完成首次安装", "setup")
        ip = self.client_address[0]
        if not rate_allow(REG_RATE, ip, 10, 3600):
            raise ApiError(429, "注册过于频繁，请稍后再试", "rate")
        data = self.read_json()
        if data is None:
            return
        username = validate_username(data.get("username"))
        display_name = validate_display_name(data.get("display_name"))
        password = validate_password(data.get("password"))
        phone = normalize_phone(data.get("phone")) if data.get("phone") else None
        if dbq("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,), one=True):
            raise ApiError(409, "用户名已被占用", "username_taken")
        if phone and dbq("SELECT 1 FROM users WHERE phone=?", (phone,), one=True):
            raise ApiError(409, "手机号已被占用", "phone_taken")
        try:
            uid = dbx(
                "INSERT INTO users(username, display_name, phone, pw, is_owner, created_at) VALUES(?,?,?,?,0,?)",
                (username, display_name, phone, make_password(password), now_ts()),
            )
        except sqlite3.IntegrityError:
            raise ApiError(409, "用户名或手机号已被占用", "taken")
        row = user_by_id(uid)
        token = create_session(uid)
        self.json_response(
            {"user": public_user(row, include_phone=True), "supreme_active": False, "supreme_until": 0},
            headers=[("Set-Cookie", session_cookie(token))],
        )

    def api_login(self):
        if not owner_exists():
            raise ApiError(403, "请先完成首次安装", "setup")
        data = self.read_json()
        if data is None:
            return
        identifier = str(data.get("identifier") or "").strip()
        password = str(data.get("password") or "")
        if not identifier or not password:
            raise ApiError(400, "请输入账号和密码", "missing")
        ip = self.client_address[0]
        ident_key = "u:" + identifier.lower()
        if recent_count(LOGIN_FAILS, ip, 600) >= 30 or recent_count(LOGIN_FAILS, ident_key, 600) >= 10:
            raise ApiError(429, "尝试次数过多，请 10 分钟后再试", "rate")
        row = user_by_login(identifier)
        ok = False
        if row:
            ok = verify_password(password, row["pw"])
        else:
            verify_password(password, DUMMY_HASH)
        if not ok:
            note_failure(LOGIN_FAILS, ip)
            note_failure(LOGIN_FAILS, ident_key)
            raise ApiError(401, "账号或密码错误", "bad_credentials")
        clear_failures(LOGIN_FAILS, ip)
        clear_failures(LOGIN_FAILS, ident_key)
        token = create_session(row["id"])
        self.json_response(
            {
                "user": public_user(row, include_phone=True),
                "supreme_active": False,
                "supreme_until": 0,
            },
            headers=[("Set-Cookie", session_cookie(token))],
        )

    def api_logout(self):
        user = self.require_user()
        if not user:
            return
        dbx("DELETE FROM sessions WHERE token_hash=?", (user["sh"],))
        remove_presence_for_session(user["sh"])
        self.json_response({"ok": True}, headers=[("Set-Cookie", session_cookie("", clear=True))])

    def api_supreme_import(self):
        user = self.require_user()
        if not user:
            return
        if not user["is_owner"]:
            raise ApiError(403, "只有最高管理员账号可以导入此密钥", "not_owner")
        if not rate_allow(SUPREME_RATE, str(user["id"]), 20, 3600):
            raise ApiError(429, "尝试次数过多，请稍后再试", "rate")
        data = self.read_json()
        if data is None:
            return
        text = str(data.get("key") or "")
        match = re.search(r"(?im)^\s*key\s*[:：]\s*([A-Za-z0-9_\-]{16,})", text)
        if match:
            token = match.group(1)
        else:
            match = re.search(r"([A-Za-z0-9_\-]{32,})", text)
            token = match.group(1) if match else ""
        stored = setting("supreme_hash")
        if not token or not stored or not hmac.compare_digest(sha256_hex(token), stored):
            raise ApiError(403, "密钥文件不匹配，最高权限未激活", "bad_key")
        until = now_ts() + SUPREME_HOURS * 3600
        dbx("UPDATE sessions SET supreme_until=? WHERE token_hash=?", (until, user["sh"]))
        self.json_response({"ok": True, "supreme_active": True, "supreme_until": until})

    def api_supreme_lock(self):
        user = self.require_user()
        if not user:
            return
        if not user["is_owner"]:
            raise ApiError(403, "只有最高管理员账号可以执行", "not_owner")
        dbx("UPDATE sessions SET supreme_until=0 WHERE token_hash=?", (user["sh"],))
        self.json_response({"ok": True, "supreme_active": False, "supreme_until": 0})

    def api_account_phone(self):
        user = self.require_user()
        if not user:
            return
        data = self.read_json()
        if data is None:
            return
        if not verify_password(str(data.get("password") or ""), user_by_id(user["id"])["pw"]):
            raise ApiError(403, "密码不正确", "bad_credentials")
        raw = data.get("phone")
        phone = normalize_phone(raw) if raw else None
        if phone and dbq(
            "SELECT 1 FROM users WHERE phone=? AND id<>?", (phone, user["id"]), one=True
        ):
            raise ApiError(409, "手机号已被其他账号绑定", "phone_taken")
        dbx("UPDATE users SET phone=? WHERE id=?", (phone, user["id"]))
        self.json_response({"ok": True, "phone": mask_phone(phone)})

    def api_account_profile(self):
        user = self.require_user()
        if not user:
            return
        data = self.read_json()
        if data is None:
            return
        display_name = validate_display_name(data.get("display_name"))
        dbx("UPDATE users SET display_name=? WHERE id=?", (display_name, user["id"]))
        changed_rooms = []
        with PRES_LOCK:
            for room_id in list(PRESENCE.keys()):
                touched = False
                for info in PRESENCE[room_id].values():
                    if info["user_id"] == user["id"]:
                        info["display_name"] = display_name
                        touched = True
                if touched:
                    changed_rooms.append(room_id)
        for room_id in changed_rooms:
            broadcast(room_id, "presence", {"members": members_payload(room_id)})
        self.json_response({"ok": True, "display_name": display_name})

    def api_account_password(self):
        user = self.require_user()
        if not user:
            return
        data = self.read_json()
        if data is None:
            return
        old = str(data.get("old_password") or "")
        new = validate_password(data.get("new_password"))
        if not verify_password(old, user_by_id(user["id"])["pw"]):
            raise ApiError(403, "原密码不正确", "bad_credentials")
        dbx("UPDATE users SET pw=? WHERE id=?", (make_password(new), user["id"]))
        others = dbq(
            "SELECT token_hash FROM sessions WHERE user_id=? AND token_hash<>?",
            (user["id"], user["sh"]),
        )
        for row in others:
            dbx("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            remove_presence_for_session(row["token_hash"])
        self.json_response({"ok": True})

    # ---------------- 房间 ----------------

    def api_rooms_list(self):
        user = self.require_user()
        if not user:
            return
        rows = dbq(
            "SELECT r.*, u.display_name AS creator_name FROM rooms r "
            "LEFT JOIN users u ON u.id=r.created_by "
            "ORDER BY r.is_public DESC, r.id ASC"
        )
        rooms = [room_public(row, user) for row in rows]
        lobby_id = next((r["id"] for r in rooms if r["is_public"]), None)
        self.json_response({"rooms": rooms, "lobby_id": lobby_id})

    def api_rooms_create(self):
        user = self.require_user()
        if not user:
            return
        if not rate_allow(ROOM_RATE, str(user["id"]), 10, 3600):
            raise ApiError(429, "创建房间过于频繁", "rate")
        data = self.read_json()
        if data is None:
            return
        name = str(data.get("name") or "").strip()
        if not (1 <= len(name) <= 30):
            raise ApiError(400, "房间名需为 1-30 个字符", "bad_name")
        owned = dbq(
            "SELECT COUNT(*) AS c FROM rooms WHERE created_by=?", (user["id"],), one=True
        )["c"]
        if int(owned or 0) >= 10:
            raise ApiError(403, "每个账号最多创建 10 个房间", "room_limit")
        number = None
        for _ in range(60):
            candidate = str(secrets.randbelow(900000) + 100000)
            if not dbq("SELECT 1 FROM rooms WHERE number=?", (candidate,), one=True):
                number = candidate
                break
        if not number:
            raise ApiError(500, "房间号生成失败，请重试", "number")
        password = "".join(secrets.choice(ROOM_PASSWORD_ALPHABET) for _ in range(8))
        room_id = dbx(
            "INSERT INTO rooms(number, name, pw, is_public, created_by, created_at) VALUES(?,?,?,0,?,?)",
            (number, name, make_password(password), user["id"], now_ts()),
        )
        dbx(
            "INSERT OR REPLACE INTO memberships(user_id, room_id, joined_at) VALUES(?,?,?)",
            (user["id"], room_id, now_ts()),
        )
        room = get_room(room_id=room_id)
        self.json_response({
            "room": room_public(room, user, force_number=True),
            "password": password,
            "message": "房间已创建。房间号和密码只在这里显示一次，请立即保存。",
        })

    def api_rooms_join(self):
        user = self.require_user()
        if not user:
            return
        ip = self.client_address[0]
        if not rate_allow(JOIN_RATE, ip, 40, 600):
            raise ApiError(429, "尝试过于频繁，请稍后再试", "rate")
        data = self.read_json()
        if data is None:
            return
        room = None
        if data.get("room_id") is not None:
            try:
                room = get_room(room_id=int(data.get("room_id")))
            except Exception:
                room = None
            if not room:
                raise ApiError(404, "房间不存在", "room_not_found")
            if is_banned(room["id"], user["id"]):
                raise ApiError(403, "你已被移出该房间，无法加入", "banned")
            member = is_member(user["id"], room["id"])
            if not member and not user["supreme"] and not room["is_public"]:
                raise ApiError(403, "需要房间号和密码", "need_credentials")
            bypass = bool(not member and user["supreme"] and not room["is_public"])
            if not member:
                dbx(
                    "INSERT OR REPLACE INTO memberships(user_id, room_id, joined_at) VALUES(?,?,?)",
                    (user["id"], room["id"], now_ts()),
                )
            return self.json_response({
                "room": room_public(room, user, force_number=True),
                "bypass": bypass,
            })

        number = str(data.get("number") or "").strip()
        if not re.fullmatch(r"\d{6}", number):
            raise ApiError(400, "房间号必须是 6 位数字", "bad_number")
        password = str(data.get("password") or "")
        room = get_room(number=number)
        if not room:
            raise ApiError(404, "房间号或密码错误", "bad_room")
        if is_banned(room["id"], user["id"]):
            raise ApiError(403, "你已被移出该房间，无法加入", "banned")
        member = is_member(user["id"], room["id"])
        bypass = False
        if member:
            pass
        elif room["is_public"]:
            pass
        elif user["supreme"]:
            bypass = True
        else:
            if not password or not verify_password(password, room["pw"] or ""):
                raise ApiError(403, "房间号或密码错误", "bad_room_password")
        dbx(
            "INSERT OR REPLACE INTO memberships(user_id, room_id, joined_at) VALUES(?,?,?)",
            (user["id"], room["id"], now_ts()),
        )
        self.json_response({
            "room": room_public(room, user, force_number=True),
            "bypass": bypass,
        })

    def api_rooms_leave(self, room_id):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        dbx(
            "DELETE FROM memberships WHERE user_id=? AND room_id=?",
            (user["id"], room_id),
        )
        remove_presence_for_session_in_room(user["sh"], room_id)
        broadcast(room_id, "presence", {"members": members_payload(room_id)})
        self.json_response({"ok": True})

    def api_rooms_kick(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        data = self.read_json()
        if data is None:
            return
        try:
            target_id = int(data.get("user_id"))
        except Exception:
            raise ApiError(400, "缺少目标用户", "bad_target")
        target = user_by_id(target_id)
        if not target:
            raise ApiError(404, "用户不存在", "no_user")
        if target["is_owner"]:
            raise ApiError(403, "最高管理员不受踢人操作影响", "owner_immune")
        if target_id == user["id"]:
            raise ApiError(400, "不能把自己移出房间", "self")
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "最高权限免密进入后才能管理该房间", "not_in_room")
        send_to_user_in_room(
            room_id,
            target_id,
            "kicked",
            {"room_id": room_id, "by": user["display_name"], "text": "你已被最高管理员移出房间"},
        )
        dbx("DELETE FROM memberships WHERE room_id=? AND user_id=?", (room_id, target_id))
        dbx("DELETE FROM mutes WHERE room_id=? AND user_id=?", (room_id, target_id))
        dbx(
            "INSERT OR REPLACE INTO bans(room_id, user_id, by_user, created_at) VALUES(?,?,?,?)",
            (room_id, target_id, user["id"], now_ts()),
        )
        remove_presence_for_user_in_room(room_id, target_id)
        broadcast(room_id, "presence", {"members": members_payload(room_id)})
        self.json_response({"ok": True})

    def api_rooms_mute(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        data = self.read_json()
        if data is None:
            return
        try:
            target_id = int(data.get("user_id"))
            minutes = int(data.get("minutes", 10))
        except Exception:
            raise ApiError(400, "参数错误", "bad_target")
        if minutes < 0:
            minutes = 0
        minutes = min(minutes, 525600)
        target = user_by_id(target_id)
        if not target:
            raise ApiError(404, "用户不存在", "no_user")
        if target["is_owner"]:
            raise ApiError(403, "最高管理员不受禁言操作影响", "owner_immune")
        if target_id == user["id"]:
            raise ApiError(400, "不能禁言自己", "self")
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "最高权限免密进入后才能管理该房间", "not_in_room")
        if not dbq(
            "SELECT 1 FROM memberships WHERE room_id=? AND user_id=? LIMIT 1",
            (room_id, target_id),
            one=True,
        ):
            raise ApiError(404, "该用户不在房间", "not_in_room")
        until = 0 if minutes == 0 else now_ts() + minutes * 60
        dbx(
            "INSERT OR REPLACE INTO mutes(room_id, user_id, until_ts, by_user, created_at) "
            "VALUES(?,?,?,?,?)",
            (room_id, target_id, until, user["id"], now_ts()),
        )
        send_to_user_in_room(
            room_id,
            target_id,
            "muted",
            {"room_id": room_id, "until_ts": until, "by": user["display_name"]},
        )
        broadcast(room_id, "presence", {"members": members_payload(room_id)})
        self.json_response({"ok": True, "until_ts": until})

    def api_rooms_unmute(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        data = self.read_json()
        if data is None:
            return
        try:
            target_id = int(data.get("user_id"))
        except Exception:
            raise ApiError(400, "参数错误", "bad_target")
        dbx("DELETE FROM mutes WHERE room_id=? AND user_id=?", (room_id, target_id))
        send_to_user_in_room(room_id, target_id, "unmuted", {"room_id": room_id})
        broadcast(room_id, "presence", {"members": members_payload(room_id)})
        self.json_response({"ok": True})

    def api_rooms_unban(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        data = self.read_json()
        if data is None:
            return
        try:
            target_id = int(data.get("user_id"))
        except Exception:
            raise ApiError(400, "参数错误", "bad_target")
        dbx("DELETE FROM bans WHERE room_id=? AND user_id=?", (room_id, target_id))
        self.json_response({"ok": True})

    def api_moderation(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        bans = dbq(
            "SELECT b.user_id, b.created_at, u.username, u.display_name, "
            "COALESCE(byu.display_name, '') AS by_name "
            "FROM bans b JOIN users u ON u.id=b.user_id "
            "LEFT JOIN users byu ON byu.id=b.by_user WHERE b.room_id=? ORDER BY b.created_at DESC",
            (room_id,),
        )
        mutes = dbq(
            "SELECT m.user_id, m.until_ts, m.created_at, u.username, u.display_name, "
            "COALESCE(byu.display_name, '') AS by_name "
            "FROM mutes m JOIN users u ON u.id=m.user_id "
            "LEFT JOIN users byu ON byu.id=m.by_user WHERE m.room_id=? ORDER BY m.created_at DESC",
            (room_id,),
        )
        nowt = now_ts()
        mutes = [m for m in mutes if m["until_ts"] == 0 or m["until_ts"] > nowt]
        self.json_response({"bans": bans, "mutes": mutes})

    def api_rooms_reset_password(self, room_id):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if room["is_public"]:
            raise ApiError(400, "公共大厅没有密码", "public")
        if room["created_by"] != user["id"] and not user["supreme"]:
            raise ApiError(403, "只有房主或最高管理员可以重置密码", "forbidden")
        password = "".join(secrets.choice(ROOM_PASSWORD_ALPHABET) for _ in range(8))
        dbx("UPDATE rooms SET pw=? WHERE id=?", (make_password(password), room_id))
        self.json_response({"ok": True, "password": password, "room_id": room_id})

    # ---------------- 消息 ----------------

    def api_messages_get(self, room_id, query):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "请先加入房间", "not_member")
        try:
            after = int((query.get("after") or ["0"])[0])
        except Exception:
            after = 0
        if after > 0:
            rows = dbq(
                "SELECT m.id, m.room_id, m.text, m.created_at, u.id AS user_id, "
                "u.username, u.display_name, u.is_owner "
                "FROM messages m JOIN users u ON u.id=m.user_id "
                "WHERE m.room_id=? AND m.id>? ORDER BY m.id ASC LIMIT 500",
                (room_id, after),
            )
        else:
            rows = dbq(
                "SELECT m.id, m.room_id, m.text, m.created_at, u.id AS user_id, "
                "u.username, u.display_name, u.is_owner "
                "FROM messages m JOIN users u ON u.id=m.user_id "
                "WHERE m.room_id=? ORDER BY m.id DESC LIMIT 200",
                (room_id,),
            )
            rows.reverse()
        messages = []
        for row in rows:
            messages.append({
                "id": row["id"],
                "room_id": row["room_id"],
                "text": row["text"],
                "created_at": row["created_at"],
                "user_id": row["user_id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "is_owner": bool(row["is_owner"]),
                "frame": "supreme" if row["is_owner"] else "",
            })
        self.json_response({"messages": messages})

    def api_messages_send(self, room_id):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "请先加入房间", "not_member")
        mute = dbq(
            "SELECT until_ts FROM mutes WHERE room_id=? AND user_id=?",
            (room_id, user["id"]),
            one=True,
        )
        if mute:
            until = int(mute["until_ts"])
            if until == 0 or until > now_ts():
                raise ApiError(403, "你已被禁言", "mute", {"muted_until": until})
            dbx("DELETE FROM mutes WHERE room_id=? AND user_id=?", (room_id, user["id"]))
        if not rate_allow(MSG_RATE, "{}:{}".format(user["id"], room_id), 12, 10):
            raise ApiError(429, "发送太快了，请稍等", "rate")
        data = self.read_json()
        if data is None:
            return
        text = str(data.get("text") or "")
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            raise ApiError(400, "消息不能为空", "empty")
        if len(text) > 2000:
            raise ApiError(400, "消息最多 2000 个字符", "too_long")
        if "\x00" in text:
            raise ApiError(400, "消息包含非法字符", "bad_text")
        ts = now_ts()
        msg_id = dbx(
            "INSERT INTO messages(room_id, user_id, text, created_at) VALUES(?,?,?,?)",
            (room_id, user["id"], text, ts),
        )
        message = {
            "id": msg_id,
            "room_id": room_id,
            "text": text,
            "created_at": ts,
            "user_id": user["id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "is_owner": bool(user["is_owner"]),
            "frame": "supreme" if user["is_owner"] else "",
        }
        broadcast(room_id, "message", {"message": message})
        self.json_response({"message": message})

    def api_members(self, room_id):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "请先加入房间", "not_member")
        self.json_response({"members": members_payload(room_id)})

    # ---------------- SSE ----------------

    def handle_events(self, query):
        try:
            user = self.current()
            if not user:
                return self.fail(401, "请先登录", "auth")
            try:
                room_id = int((query.get("room") or ["0"])[0])
            except Exception:
                room_id = 0
            room = get_room(room_id=room_id)
            if not room:
                return self.fail(404, "房间不存在", "room_not_found")
            if not is_member(user["id"], room_id):
                return self.fail(403, "请先加入房间", "not_member")

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "keep-alive")
            self.base_headers()
            self.end_headers()
            try:
                self.wfile.write(b"retry: 3000\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

            q = queue.Queue(maxsize=300)
            conn_id = secrets.token_urlsafe(10)
            info = {
                "conn_id": conn_id,
                "session_hash": user["sh"],
                "user_id": user["id"],
                "username": user["username"],
                "display_name": user["display_name"],
                "is_owner": bool(user["is_owner"]),
                "q": q,
                "connected_at": now_ts(),
            }
            with PRES_LOCK:
                PRESENCE.setdefault(room_id, {})[conn_id] = info
            broadcast(room_id, "presence", {"members": members_payload(room_id)})
            initial = "event: hello\ndata: {}\n\n".format(
                json.dumps({"room_id": room_id, "user_id": user["id"]}, ensure_ascii=False)
            ).encode("utf-8")
            try:
                self.wfile.write(initial)
                self.wfile.flush()
                while True:
                    try:
                        payload = q.get(timeout=15)
                        self.wfile.write(payload)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with PRES_LOCK:
                    PRESENCE.get(room_id, {}).pop(conn_id, None)
                    if not PRESENCE.get(room_id):
                        PRESENCE.pop(room_id, None)
                try:
                    broadcast(room_id, "presence", {"members": members_payload(room_id)})
                except Exception:
                    pass
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self.fail(500, "服务器内部错误", "server")
            except Exception:
                pass

    # ---------------- 局域网发现 ----------------

    def api_discover(self):
        user = self.require_user()
        if not user:
            return
        servers = discover_servers()
        self.json_response({"servers": servers})


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------

def print_banner(setup_code):
    print("=" * 62)
    print("  {} {}".format(APP_NAME, VERSION))
    print("  IP:端口 直连聊天 / 局域网发现 / 房间密码 / 最高权限密钥")
    print("-" * 62)
    print("  本机访问: {}://127.0.0.1:{}".format(scheme(), APP_CFG["port"]))
    for url in lan_urls():
        print("  局域网访问: {}".format(url))
    if setup_code:
        print("-" * 62)
        print("  首次安装验证码: {}".format(setup_code))
        print("  验证码文件: {}".format(setup_code_path()))
        print("  在网页“首次安装”里填入验证码，创建最高管理员账号。")
    else:
        print("-" * 62)
        print("  最高权限密钥: {}".format(key_file_path()))
        print("  登录最高管理员账号后，导入该文件才会获得最高权限。")
    print("=" * 62)
    print("  按 Ctrl+C 停止服务器")


def main():
    global DUMMY_HASH
    parser = argparse.ArgumentParser(description="IPNexus IP:port chat server")
    parser.add_argument("--port", type=int, default=8765, help="HTTP 端口，默认 8765")
    parser.add_argument("--data-dir", default=os.path.join(BASE_DIR, "data"), help="数据目录")
    parser.add_argument("--keys-dir", default=os.path.join(BASE_DIR, "keys"), help="密钥目录")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--cert", default=None, help="TLS 证书文件（可选）")
    parser.add_argument("--key", default=None, help="TLS 私钥文件（可选）")
    args = parser.parse_args()

    APP_CFG["port"] = args.port
    APP_CFG["data_dir"] = os.path.abspath(args.data_dir)
    APP_CFG["keys_dir"] = os.path.abspath(args.keys_dir)
    APP_CFG["tls"] = bool(args.cert and args.key)

    DUMMY_HASH = make_password("ipnexus-dummy-password")
    init_db()
    setup_code = ensure_setup_code()

    threading.Thread(target=rate_cleaner, daemon=True).start()
    threading.Thread(target=discovery_listener, daemon=True).start()

    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", APP_CFG["port"]), Handler)
    except OSError as exc:
        print("启动失败：端口 {} 无法监听（{}）。可换端口：python server.py --port 8766".format(
            APP_CFG["port"], exc
        ))
        sys.exit(1)
    httpd.daemon_threads = True
    httpd.request_queue_size = 128
    httpd.allow_reuse_address = (os.name != "nt")

    if APP_CFG["tls"]:
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(args.cert, args.key)
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        except Exception as exc:
            print("TLS 配置失败：{}".format(exc))
            sys.exit(1)

    print_banner(setup_code)

    if not args.no_browser:
        def open_later():
            time.sleep(0.8)
            try:
                webbrowser.open("{}://127.0.0.1:{}".format(scheme(), APP_CFG["port"]))
            except Exception:
                pass
        threading.Thread(target=open_later, daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止 IPNexus ...")
    finally:
        httpd.server_close()
        print("已停止。")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
