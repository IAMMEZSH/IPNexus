#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPNexus 1.1.0 — 通过 IP:端口 连接的聊天服务器
纯 Python 标准库，无第三方依赖。

功能：
  - 账号注册/登录（用户名或手机号 + 密码，PBKDF2 哈希）
  - 房间号 + 房间密码；房号默认不在大厅公开，凭邀请进入
  - SSE 实时消息、在线成员、断线重连
  - 最高管理员：必须导入所有者文件才能激活；可免密进入任意房间、踢人、禁言
  - 最高管理员账号本身不可被踢/禁言；其他人没有管理接口
  - 局域网 UDP 发现（端口 39001）
  - 公网部署：服务器监听 0.0.0.0，客户端用 http://公网IP:端口 连接
"""

import argparse
import atexit
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import queue
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import sys
import threading
import time
import traceback
import unicodedata
import urllib.request
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote, quote

import tunnel as tunnel_mod

APP_NAME = "IPNexus"
VERSION = "1.1.0"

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
UPLOAD_DIRNAME = "uploads"
FILE_CHUNK = 1024 * 1024
FILE_NAME_MAX = 180
FILE_HEADER_MAX = 1024
FILE_DISK_RESERVE = 64 * 1024 * 1024
SPEEDTEST_MAX = 64 * 1024 * 1024
SPEEDTEST_DEFAULT = 8 * 1024 * 1024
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
TOOL_RATE = {}
SERVER_STARTED_TS = time.time()

DUMMY_HASH = None

# ---------------------------------------------------------------------------
# 专用加密 / 密钥轮换
# ---------------------------------------------------------------------------

VAULT_FILE = "vault.json"
SECURITY_LOG = "security.log"
VAULT = None
CRYPTO_INIT_ERROR = ""
CRYPTO_LOCK = threading.RLock()
WATCH_LOCK = threading.RLock()
WATCH_BASE = {}
WATCH_STARTED = False
LAST_ROTATE_TS = 0.0
ROTATE_MIN_SECONDS = 180
ROTATE_MAX_SECONDS = 420
WATCH_INTERVAL = 0.7
WATCH_SKIP_DIRS = {"keys", ".git", "__pycache__", "data", "node_modules", ".venv", "venv", ".idea", ".vscode", ".pytest_cache"}
WATCH_SKIP_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".db", ".db-wal", ".db-shm", ".lock")
SENTINEL_ATIME_NS = 946684800 * 1000000000  # 2000-01-01, used to force atime changes on reads
# Windows updates last-access time natively and mass utime() calls make some
# antivirus/indexer components re-read every file, which would create a
# rotation storm. POSIX filesystems commonly mount relatime, where the old
# sentinel is required for a read to move atime at all.
WATCH_SENTINEL = os.name != "nt"
WATCH_READY_TS = 0.0
FILE_ROTATE_COOLDOWN = 4.0
SECURITY_LOCK = threading.Lock()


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


# ---------------------------------------------------------------------------
# 专用加密：HMAC-SHA256 计数器流 + Encrypt-then-MAC
# ---------------------------------------------------------------------------

def _b64e(raw):
    return base64.b64encode(raw).decode("ascii")


def _b64d(text):
    return base64.b64decode(str(text), validate=True)


def _hkdf(ikm, salt, info, length=64):
    """HKDF-SHA256 (RFC 5869), standard library only."""
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm = b""
    block = b""
    counter = 1
    while len(okm) < length:
        block = hmac.new(
            prk, block + info + bytes([counter]), hashlib.sha256
        ).digest()
        okm += block
        counter += 1
    return okm[:length]


def _keystream(key, nonce, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(
            hmac.new(
                key, nonce + counter.to_bytes(8, "big"), hashlib.sha256
            ).digest()
        )
        counter += 1
    return bytes(out[:length])


def _xor_bytes(data, stream):
    return bytes(a ^ b for a, b in zip(data, stream))


def _seal(key, plaintext, nonce, aad):
    enc_key, mac_key = _hkdf(key, nonce, b"IPNexus-aead-v1", 64)[:32], _hkdf(
        key, nonce, b"IPNexus-aead-mac-v1", 32
    )
    ciphertext = _xor_bytes(plaintext, _keystream(enc_key, nonce, len(plaintext)))
    tag = hmac.new(mac_key, aad + nonce + ciphertext, hashlib.sha256).digest()
    return tag, ciphertext


def _open_sealed(key, nonce, tag, ciphertext, aad):
    enc_key = _hkdf(key, nonce, b"IPNexus-aead-v1", 32)
    mac_key = _hkdf(key, nonce, b"IPNexus-aead-mac-v1", 32)
    expected = hmac.new(
        mac_key, aad + nonce + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("integrity check failed")
    return _xor_bytes(ciphertext, _keystream(enc_key, nonce, len(ciphertext)))


def _new_key_id():
    return secrets.token_hex(4)


def _wrap_key(master, key_id, data_key):
    nonce = secrets.token_bytes(16)
    tag, ciphertext = _seal(
        master, data_key, nonce, b"IPNexus-keywrap-v1|" + key_id.encode("ascii")
    )
    return _b64e(nonce + tag + ciphertext)


def _unwrap_key(master, key_id, blob):
    raw = _b64d(blob)
    if len(raw) < 16 + 32 + 32:
        raise ValueError("bad wrapped key")
    nonce, tag, ciphertext = raw[:16], raw[16:48], raw[48:]
    return _open_sealed(
        master, nonce, tag, ciphertext,
        b"IPNexus-keywrap-v1|" + key_id.encode("ascii"),
    )


def vault_path():
    return os.path.join(APP_CFG["keys_dir"], VAULT_FILE)


def security_log_path():
    return os.path.join(APP_CFG["data_dir"], SECURITY_LOG)


def _security_log(reason, detail=""):
    try:
        os.makedirs(APP_CFG["data_dir"], exist_ok=True)
        gen = VAULT.get("generation", 0) if VAULT else 0
        line = "{} generation={} reason={} {}\n".format(
            time.strftime("%Y-%m-%d %H:%M:%S"), gen, reason, str(detail)[:300]
        )
        with SECURITY_LOCK:
            with open(security_log_path(), "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def _relative_path(path):
    try:
        rel = os.path.relpath(os.path.abspath(path), BASE_DIR)
        if rel.startswith(".."):
            return os.path.abspath(path)
        return rel.replace("\\", "/")
    except Exception:
        return path


def _project_files():
    files = []
    for root, dirs, names in os.walk(BASE_DIR):
        dirs[:] = [
            d for d in dirs
            if d not in WATCH_SKIP_DIRS and not d.startswith(".")
        ]
        for name in names:
            lowered = name.lower()
            if lowered.endswith(WATCH_SKIP_SUFFIXES) or ".tmp." in lowered:
                continue
            full = os.path.join(root, name)
            files.append((_relative_path(full), full))
    return files


def _record_baseline(path, force_sentinel=False):
    try:
        st = os.stat(path)
        if force_sentinel:
            try:
                os.utime(path, ns=(SENTINEL_ATIME_NS, st.st_mtime_ns))
                st = os.stat(path)
            except OSError:
                pass
        WATCH_BASE[_relative_path(path)] = {
            "atime_ns": st.st_atime_ns,
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
        }
    except OSError:
        WATCH_BASE.pop(_relative_path(path), None)


def read_guarded(path):
    """Read a project file without making the read look like external access."""
    with WATCH_LOCK:
        try:
            st = os.stat(path)
        except OSError:
            with open(path, "rb") as fh:
                return fh.read()
        with open(path, "rb") as fh:
            data = fh.read()
        rel = _relative_path(path)
        base = WATCH_BASE.get(rel)
        restore_ns = base["atime_ns"] if base else st.st_atime_ns
        try:
            os.utime(path, ns=(restore_ns, st.st_mtime_ns))
        except OSError:
            pass
        _record_baseline(path, force_sentinel=False)
        if rel in WATCH_BASE:
            WATCH_BASE[rel]["atime_ns"] = restore_ns
        return data


def write_guarded(path, data):
    """Atomic write; refreshes the access watcher baseline."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.abspath(path) + ".tmp." + secrets.token_hex(4)
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    last_error = None
    for _ in range(5):
        try:
            os.replace(tmp, path)
            break
        except OSError as exc:
            last_error = exc
            time.sleep(0.06)
    else:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise last_error
    with WATCH_LOCK:
        _record_baseline(path, force_sentinel=WATCH_SENTINEL)


def snapshot_watch(force_sentinel=True):
    with WATCH_LOCK:
        WATCH_BASE.clear()
        for _, full in _project_files():
            _record_baseline(full, force_sentinel=force_sentinel and WATCH_SENTINEL)


def refresh_watch(rel, sentinel=True):
    full = os.path.join(BASE_DIR, rel.replace("/", os.sep))
    with WATCH_LOCK:
        if not os.path.isfile(full):
            WATCH_BASE.pop(rel, None)
            return
        _record_baseline(full, force_sentinel=sentinel)


def _watch_scan_once():
    reason = ""
    with WATCH_LOCK:
        seen = set()
        for rel, full in _project_files():
            seen.add(rel)
            try:
                st = os.stat(full)
            except OSError:
                if rel in WATCH_BASE:
                    return "removed:" + rel
                continue
            prev = WATCH_BASE.get(rel)
            if prev is None:
                return "new:" + rel
            if st.st_mtime_ns != prev["mtime_ns"] or st.st_size != prev["size"]:
                return "modified:" + rel
            if abs(st.st_atime_ns - prev["atime_ns"]) > 2_000_000:
                return "read:" + rel
        for rel in list(WATCH_BASE.keys()):
            if rel not in seen:
                return "removed:" + rel
    return reason


def _vault_write(state):
    keys = {
        key_id: _wrap_key(state["master"], key_id, data_key)
        for key_id, data_key in state["keys"].items()
    }
    payload = {
        "version": 1,
        "generation": int(state["generation"]),
        "active": state["active"],
        "rotated_at": int(state["rotated_at"]),
        "last_reason": state.get("last_reason", ""),
        "master": _b64e(state["master"]),
        "keys": keys,
    }
    write_guarded(
        vault_path(),
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"),
    )


def _vault_read():
    raw = read_guarded(vault_path())
    data = json.loads(raw.decode("utf-8"))
    master = _b64d(data["master"])
    if len(master) != 32:
        raise ValueError("bad vault master length")
    keys = {}
    for key_id, blob in (data.get("keys") or {}).items():
        data_key = _unwrap_key(master, str(key_id), blob)
        if len(data_key) != 32:
            raise ValueError("bad data key length")
        keys[str(key_id)] = data_key
    active = str(data.get("active") or "")
    if not keys or active not in keys:
        raise ValueError("vault has no active key")
    return {
        "master": master,
        "keys": keys,
        "active": active,
        "generation": int(data.get("generation") or 1),
        "rotated_at": int(data.get("rotated_at") or now_ts()),
        "last_reason": str(data.get("last_reason") or "loaded"),
    }


def init_crypto():
    global VAULT, CRYPTO_INIT_ERROR
    os.makedirs(APP_CFG["keys_dir"], exist_ok=True)
    state = None
    if os.path.isfile(vault_path()):
        try:
            state = _vault_read()
        except Exception as exc:
            CRYPTO_INIT_ERROR = str(exc)
            _security_log("vault_recovery", repr(exc))
            print("警告：现有加密库无法读取，将生成新的密钥库（旧密文可能无法解密）：{}".format(exc))
    if state is None:
        key_id = _new_key_id()
        state = {
            "master": secrets.token_bytes(32),
            "keys": {key_id: secrets.token_bytes(32)},
            "active": key_id,
            "generation": 1,
            "rotated_at": now_ts(),
            "last_reason": "initialize",
        }
        _vault_write(state)
    VAULT = state
    migrate_key_file()


def security_status():
    with CRYPTO_LOCK:
        state = VAULT or {}
        keys = state.get("keys") or {}
        active = state.get("active", "")
        return {
            "enabled": True,
            "cipher": "HMAC-SHA256 CTR + HMAC-SHA256 Encrypt-then-MAC",
            "kdf": "HKDF-SHA256",
            "generation": int(state.get("generation", 0)),
            "active_key": active,
            "keys_retained": len(keys),
            "rotated_at": int(state.get("rotated_at", 0)),
            "last_reason": str(state.get("last_reason", "")),
            "watch_files": len(WATCH_BASE),
            "watch_interval_ms": int(WATCH_INTERVAL * 1000),
            "auto_rotation_seconds": [ROTATE_MIN_SECONDS, ROTATE_MAX_SECONDS],
            "trigger": "read/copy/open/modify + startup + interval + manual",
            "at_rest": "message text",
            "transport": "TLS" if APP_CFG.get("tls") else "HTTP (use TLS on untrusted networks)",
            "supreme_key_rotates": "manual",
            "initial_error": CRYPTO_INIT_ERROR,
        }


def broadcast_security():
    status = security_status()
    for room_id in list(PRESENCE.keys()):
        broadcast(room_id, "security", status)


def rotate_vault(reason="manual", quiet=False):
    global VAULT, LAST_ROTATE_TS
    with CRYPTO_LOCK:
        old = VAULT or {
            "keys": {},
            "active": "",
            "generation": 0,
            "rotated_at": 0,
            "last_reason": "",
        }
        master = secrets.token_bytes(32)
        key_id = _new_key_id()
        keys = dict(old.get("keys") or {})
        while key_id in keys:
            key_id = _new_key_id()
        keys[key_id] = secrets.token_bytes(32)
        used = set()
        try:
            for row in dbq(
                "SELECT DISTINCT key_id FROM messages "
                "WHERE key_id IS NOT NULL AND key_id<>''"
            ):
                used.add(row["key_id"])
        except Exception:
            pass
        keep = {
            kid: data_key
            for kid, data_key in keys.items()
            if kid in used or kid == key_id
        }
        state = {
            "master": master,
            "keys": keep,
            "active": key_id,
            "generation": int(old.get("generation") or 0) + 1,
            "rotated_at": now_ts(),
            "last_reason": str(reason),
        }
        _vault_write(state)
        VAULT = state
        LAST_ROTATE_TS = time.time()
    _security_log(str(reason), "keys_retained={}".format(len(keep)))
    if not quiet:
        try:
            broadcast_security()
        except Exception:
            pass
    return security_status()


def encrypt_text(text):
    with CRYPTO_LOCK:
        state = VAULT
        if not state:
            return text, ""
        key_id = state.get("active")
        data_key = (state.get("keys") or {}).get(key_id)
        if not data_key:
            return text, ""
        nonce = secrets.token_bytes(16)
        tag, ciphertext = _seal(
            data_key,
            text.encode("utf-8"),
            nonce,
            b"IPNexus-msg-v1|" + key_id.encode("ascii"),
        )
        token = "enc:v1:{}:{}:{}:{}".format(
            key_id, _b64e(nonce), _b64e(tag), _b64e(ciphertext)
        )
        return token, key_id


def decrypt_text(stored):
    if not isinstance(stored, str) or not stored.startswith("enc:v1:"):
        return stored
    try:
        prefix, version, key_id, nonce_b64, tag_b64, cipher_b64 = stored.split(":", 5)
        if prefix != "enc" or version != "v1":
            raise ValueError("unknown envelope")
        with CRYPTO_LOCK:
            data_key = ((VAULT or {}).get("keys") or {}).get(key_id)
        if not data_key:
            return "[消息已加密，历史密钥已销毁]"
        plain = _open_sealed(
            data_key,
            _b64d(nonce_b64),
            _b64d(tag_b64),
            _b64d(cipher_b64),
            b"IPNexus-msg-v1|" + key_id.encode("ascii"),
        )
        return plain.decode("utf-8")
    except Exception:
        return "[消息无法解密]"


def migrate_messages():
    try:
        rows = dbq("SELECT id, text, key_id FROM messages")
    except Exception:
        return
    for row in rows:
        text = row.get("text") or ""
        if text.startswith("enc:v1:"):
            if not row.get("key_id"):
                try:
                    key_id = text.split(":", 3)[2]
                    dbx("UPDATE messages SET key_id=? WHERE id=?", (key_id, row["id"]))
                except Exception:
                    pass
            continue
        token, key_id = encrypt_text(text)
        if token.startswith("enc:v1:"):
            try:
                dbx(
                    "UPDATE messages SET text=?, key_id=? WHERE id=?",
                    (token, key_id, row["id"]),
                )
            except Exception:
                pass


def watch_loop():
    while True:
        time.sleep(WATCH_INTERVAL)
        try:
            reason = _watch_scan_once()
            if not reason:
                continue
            kind, rel = reason.split(":", 1)
            now = time.time()
            if kind == "read" and now < WATCH_READY_TS:
                refresh_watch(rel, sentinel=False)
                continue
            if now - LAST_ROTATE_TS < FILE_ROTATE_COOLDOWN:
                # Coalesce bursts (an editor may touch several files at once).
                # A single rotation already covers this access window.
                refresh_watch(rel, sentinel=False if kind == "read" else WATCH_SENTINEL)
                continue
            rotate_vault("file:" + reason, quiet=False)
            if kind == "removed":
                with WATCH_LOCK:
                    WATCH_BASE.pop(rel, None)
            elif kind == "read":
                # Record the access time left by the external reader. Re-arming
                # the old sentinel here would itself count as a metadata change
                # and some scanners would immediately read the file again,
                # causing an endless rotation loop.
                refresh_watch(rel, sentinel=False)
            else:
                refresh_watch(rel, sentinel=WATCH_SENTINEL)
        except Exception as exc:
            _security_log("watch_error", repr(exc))
            time.sleep(1.0)
        except Exception as exc:
            _security_log("watch_error", repr(exc))
            time.sleep(1.0)


def rotation_loop():
    while True:
        delay = ROTATE_MIN_SECONDS + secrets.randbelow(
            ROTATE_MAX_SECONDS - ROTATE_MIN_SECONDS + 1
        )
        time.sleep(delay)
        try:
            rotate_vault("interval:{}s".format(delay), quiet=False)
        except Exception as exc:
            _security_log("interval_error", repr(exc))


def init_watch():
    global WATCH_STARTED, WATCH_READY_TS
    with WATCH_LOCK:
        if WATCH_STARTED:
            return
        WATCH_STARTED = True
    WATCH_READY_TS = time.time() + 8.0
    snapshot_watch(force_sentinel=WATCH_SENTINEL)
    threading.Thread(target=watch_loop, daemon=True).start()
    threading.Thread(target=rotation_loop, daemon=True).start()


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
    stores = (LOGIN_FAILS, REG_RATE, JOIN_RATE, MSG_RATE, ROOM_RATE, SETUP_RATE, SUPREME_RATE, TOOL_RATE)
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


def tunnel_status():
    """Public tunnel state. Only the server can open it, and only for the supreme administrator."""
    state = tunnel_mod.read_state(APP_CFG["data_dir"])
    if not state:
        return {"active": False, "url": None}
    return {
        "active": True,
        "url": state["url"],
        "started_at": int(state.get("started_at") or 0),
    }


def tunnel_supreme_watchdog():
    """Close the tunnel as soon as no live session holds supreme authority."""
    while True:
        time.sleep(10)
        try:
            if not tunnel_mod.read_state(APP_CFG["data_dir"]):
                continue
            live = dbq(
                "SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id "
                "WHERE u.is_owner=1 AND s.supreme_until>? AND s.expires_at>? LIMIT 1",
                (now_ts(), now_ts()),
                one=True,
            )
            if not live:
                tunnel_mod.stop_managed(APP_CFG["data_dir"])
                _security_log("tunnel_stop", "reason=no_active_supreme_session")
        except Exception as exc:
            _security_log("tunnel_watch_error", repr(exc))


def key_file_path():
    return os.path.join(APP_CFG["keys_dir"], "owner.tsowner")


def legacy_key_file_path():
    return os.path.join(APP_CFG["keys_dir"], "supreme.key")


def migrate_key_file():
    """Move the legacy supreme.key to the portable .tsowner name."""
    legacy = legacy_key_file_path()
    target = key_file_path()
    if not os.path.isfile(legacy) or os.path.isfile(target):
        return
    try:
        os.replace(legacy, target)
        _security_log("key_migrate", "supreme.key -> owner.tsowner")
    except OSError as exc:
        _security_log("key_migrate_failed", repr(exc))


def supreme_key_text(username, token):
    return (
        "IPNEXUS OWNER FILE\n"
        "==================\n"
        "这是一份可移植的最高管理员所有者文件（.tsowner）。\n"
        "没有它，即使知道最高管理员账号、密码和手机号，也无法激活最高权限。\n"
        "请离线备份，不要发给别人。\n\n"
        "owner: {}\n"
        "key: {}\n"
        "created: {}\n"
    ).format(username, token, time.strftime("%Y-%m-%d %H:%M:%S"))


def supreme_key_download_name():
    return "IPNexus-owner-{}.tsowner".format(time.strftime("%Y%m%d-%H%M"))


def write_supreme_key_file(username, token):
    text = supreme_key_text(username, token)
    os.makedirs(APP_CFG["keys_dir"], exist_ok=True)
    path = key_file_path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError as exc:
        raise ApiError(500, "所有者文件写入失败：{}".format(exc), "key_write")
    return path, text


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


def upload_dir():
    path = os.path.join(APP_CFG["data_dir"], UPLOAD_DIRNAME)
    os.makedirs(path, exist_ok=True)
    return path


def init_uploads():
    path = upload_dir()
    cutoff = time.time() - 86400
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        if ".part." not in name:
            continue
        full = os.path.join(path, name)
        try:
            if os.path.isfile(full) and os.path.getmtime(full) < cutoff:
                os.remove(full)
        except OSError:
            pass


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
            created_at INTEGER NOT NULL,
            topic TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS memberships (
            user_id INTEGER NOT NULL,
            room_id INTEGER NOT NULL,
            joined_at INTEGER NOT NULL,
            PRIMARY KEY (user_id, room_id)
        );
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            stored TEXT NOT NULL UNIQUE,
            size INTEGER NOT NULL,
            mime TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            downloads INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_files_room ON files(room_id, id);
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            key_id TEXT,
            file_id INTEGER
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
        CREATE TABLE IF NOT EXISTS room_reads (
            user_id INTEGER NOT NULL,
            room_id INTEGER NOT NULL,
            last_id INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (user_id, room_id)
        );
        """
    )
    message_columns = {row["name"] for row in dbq("PRAGMA table_info(messages)")}
    if "key_id" not in message_columns:
        DB.execute("ALTER TABLE messages ADD COLUMN key_id TEXT")
    if "file_id" not in message_columns:
        DB.execute("ALTER TABLE messages ADD COLUMN file_id INTEGER")
    room_columns = {row["name"] for row in dbq("PRAGMA table_info(rooms)")}
    if "topic" not in room_columns:
        DB.execute("ALTER TABLE rooms ADD COLUMN topic TEXT NOT NULL DEFAULT ''")
    DB.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_key ON messages(key_id)"
    )
    DB.commit()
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
    unread = 0
    if viewer and joined:
        read_row = dbq(
            "SELECT last_id FROM room_reads WHERE user_id=? AND room_id=?",
            (viewer["id"], room["id"]),
            one=True,
        )
        last_seen = int(read_row["last_id"]) if read_row else 0
        unread = dbq(
            "SELECT COUNT(*) AS c FROM messages WHERE room_id=? AND id>? AND user_id<>?",
            (room["id"], last_seen, viewer["id"]),
            one=True,
        )["c"]
    return {
        "id": room["id"],
        "number": room["number"] if visible else "••••••",
        "number_hidden": not visible,
        "name": room["name"],
        "topic": room.get("topic") or "",
        "is_public": bool(room["is_public"]),
        "online": room_online(room["id"]),
        "members": int(member_total or 0),
        "joined": joined,
        "mine": mine,
        "unread": int(unread or 0),
        "created_by": room["created_by"],
        "created_by_name": room.get("creator_name") or "",
        "created_at": room["created_at"],
    }


# ---------------------------------------------------------------------------
# 在线成员 / 广播
# ---------------------------------------------------------------------------

def file_payload(file_row):
    if not file_row:
        return None
    return {
        "id": file_row["id"],
        "name": file_row["name"],
        "size": int(file_row["size"]),
        "mime": file_row["mime"],
        "sha256": file_row["sha256"],
        "downloads": int(file_row.get("downloads") or 0),
        "url": "/api/files/{}".format(file_row["id"]),
    }


MESSAGE_SELECT = (
    "SELECT m.id, m.room_id, m.text, m.created_at, m.file_id, u.id AS user_id, "
    "u.username, u.display_name, u.is_owner, f.name AS file_name, "
    "f.size AS file_size, f.mime AS file_mime, f.sha256 AS file_sha256, "
    "f.downloads AS file_downloads "
    "FROM messages m JOIN users u ON u.id=m.user_id "
    "LEFT JOIN files f ON f.id=m.file_id "
)


def message_payload(row):
    file_obj = None
    if row.get("file_id") and row.get("file_name") is not None:
        file_obj = file_payload({
            "id": row["file_id"],
            "name": row["file_name"],
            "size": row["file_size"],
            "mime": row["file_mime"],
            "sha256": row["file_sha256"],
            "downloads": row["file_downloads"],
        })
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "text": decrypt_text(row["text"]),
        "encrypted": str(row["text"]).startswith("enc:v1:"),
        "created_at": row["created_at"],
        "user_id": row["user_id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_owner": bool(row["is_owner"]),
        "frame": "supreme" if row["is_owner"] else "",
        "file": file_obj,
    }


def sanitize_upload_name(raw):
    name = unquote(str(raw or ""))
    name = re.split(r"[\\/]", name)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    name = unicodedata.normalize("NFC", name).strip().strip(".")
    if not name:
        name = "file"
    if len(name) > FILE_NAME_MAX:
        stem, ext = os.path.splitext(name)
        ext = ext[:24]
        room = max(1, FILE_NAME_MAX - len(ext))
        name = stem[:room] + ext
    return name


def parse_range_header(value, size):
    """Return (start, end) or None for no/unsupported range; raise for invalid."""
    if not value:
        return None
    value = value.strip()
    if not value.lower().startswith("bytes=") or "," in value:
        return None
    spec = value[6:].strip()
    if "-" not in spec:
        raise ValueError("bad range")
    first, last = spec.split("-", 1)
    first = first.strip()
    last = last.strip()
    if not first:
        if not last:
            raise ValueError("bad range")
        suffix = int(last)
        if suffix <= 0:
            raise ValueError("bad range")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(first)
        if last:
            end = int(last)
        else:
            end = size - 1
        if start < 0 or end < start:
            raise ValueError("bad range")
        end = min(end, size - 1)
    if size <= 0 or start >= size:
        raise ValueError("bad range")
    return start, end


# ---------------------------------------------------------------------------
# 纯标准库 QR 编码（字节模式，ECC L，版本 1-9），用于局域网接入分享
# ---------------------------------------------------------------------------

QR_BYTE_CAPACITY = {1: 17, 2: 32, 3: 53, 4: 78, 5: 106, 6: 134, 7: 154, 8: 192, 9: 230}
QR_DATA_CODEWORDS = {1: 19, 2: 34, 3: 55, 4: 80, 5: 108, 6: 136, 7: 156, 8: 194, 9: 232}
QR_TOTAL_CODEWORDS = {1: 26, 2: 44, 3: 70, 4: 100, 5: 134, 6: 172, 7: 196, 8: 242, 9: 292}
QR_BLOCKS = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 2, 7: 2, 8: 2, 9: 2}
QR_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
}
QR_FORMAT_POLY = 0x537
QR_VERSION_POLY = 0x1F25


def _qr_gf_mul(x, y):
    z = 0
    for _ in range(8):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> 7) & 1) * x
        y = (y << 1) & 0xFF
    return z & 0xFF


def _qr_rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _qr_gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _qr_gf_mul(root, 0x02)
    return result


def _qr_rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result[0]
        result = result[1:] + [0]
        for i, coef in enumerate(divisor):
            result[i] ^= _qr_gf_mul(coef, factor)
    return result


def _qr_data_codewords(text, version):
    data = text.encode("utf-8")
    if len(data) > QR_BYTE_CAPACITY[version]:
        raise ValueError("text too long for QR version")
    bits = []

    def add(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    add(0b0100, 4)
    add(len(data), 8)
    for byte in data:
        add(byte, 8)
    capacity = QR_DATA_CODEWORDS[version] * 8
    add(0, min(4, capacity - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        value = 0
        for bit in bits[i:i + 8]:
            value = (value << 1) | bit
        codewords.append(value)
    pad = (0xEC, 0x11)
    index = 0
    while len(codewords) < QR_DATA_CODEWORDS[version]:
        codewords.append(pad[index % 2])
        index += 1
    return codewords


def _qr_mask_bit(mask, x, y):
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _qr_build_matrix(text, version, mask):
    size = version * 4 + 17
    modules = [[False] * size for _ in range(size)]
    functions = [[False] * size for _ in range(size)]

    def put(x, y, dark):
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = bool(dark)
            functions[y][x] = True

    for i in range(size):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                put(cx + dx, cy + dy, dist not in (2, 4))

    align = QR_ALIGN[version]
    last = len(align) - 1
    for i, cy in enumerate(align):
        for j, cx in enumerate(align):
            if (i == 0 and j == 0) or (i == 0 and j == last) or (i == last and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    format_data = (0b01 << 3) | mask
    rem = format_data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * QR_FORMAT_POLY)
    format_bits = ((format_data << 10) | rem) ^ 0x5412
    for index in range(15):
        bit = (format_bits >> index) & 1
        if index < 6:
            put(8, index, bit)
        elif index == 6:
            put(8, 7, bit)
        elif index == 7:
            put(8, 8, bit)
        elif index == 8:
            put(7, 8, bit)
        else:
            put(14 - index, 8, bit)
        if index < 8:
            put(size - 1 - index, 8, bit)
        else:
            put(8, size - 15 + index, bit)
    put(8, size - 8, True)

    if version >= 7:
        rem = version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * QR_VERSION_POLY)
        version_bits = (version << 12) | rem
        for index in range(18):
            bit = (version_bits >> index) & 1
            a = size - 11 + index % 3
            b = index // 3
            put(a, b, bit)
            put(b, a, bit)

    data_bits = []
    for byte in _qr_codewords(text, version):
        for shift in range(7, -1, -1):
            data_bits.append((byte >> shift) & 1)

    i = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            y = (size - 1 - vert) if upward else vert
            for j in range(2):
                x = right - j
                if functions[y][x]:
                    continue
                bit = data_bits[i] if i < len(data_bits) else 0
                modules[y][x] = bool(bit) ^ _qr_mask_bit(mask, x, y)
                i += 1
        right -= 2
    return modules


def _qr_codewords(text, version):
    data = _qr_data_codewords(text, version)
    blocks = QR_BLOCKS[version]
    data_total = QR_DATA_CODEWORDS[version]
    ec_total = QR_TOTAL_CODEWORDS[version] - data_total
    base = data_total // blocks
    extra = data_total % blocks
    sizes = [base + (1 if i < extra else 0) for i in range(blocks)]
    ec_per = ec_total // blocks
    divisor = _qr_rs_divisor(ec_per)
    data_blocks = []
    ec_blocks = []
    offset = 0
    for block_size in sizes:
        chunk = data[offset:offset + block_size]
        offset += block_size
        data_blocks.append(chunk)
        ec_blocks.append(_qr_rs_remainder(chunk, divisor))
    out = []
    for i in range(max(sizes)):
        for block in data_blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_per):
        for block in ec_blocks:
            out.append(block[i])
    return out


def _qr_penalty(modules):
    size = len(modules)
    score = 0

    def line_score(line):
        total = 0
        run = 1
        for i in range(1, len(line)):
            if line[i] == line[i - 1]:
                run += 1
                if run == 5:
                    total += 3
                elif run > 5:
                    total += 1
            else:
                run = 1
        return total

    for y in range(size):
        score += line_score(modules[y])
    for x in range(size):
        score += line_score([modules[y][x] for y in range(size)])

    for y in range(size - 1):
        for x in range(size - 1):
            color = modules[y][x]
            if modules[y][x + 1] == color and modules[y + 1][x] == color and modules[y + 1][x + 1] == color:
                score += 3

    pattern1 = [True, False, True, True, True, False, True, False, False, False, False]
    pattern2 = [False, False, False, False, True, False, True, True, True, False, True]
    for y in range(size):
        row = modules[y]
        for x in range(size - 10):
            window = row[x:x + 11]
            if window == pattern1 or window == pattern2:
                score += 40
    for x in range(size):
        col = [modules[y][x] for y in range(size)]
        for y in range(size - 10):
            window = col[y:y + 11]
            if window == pattern1 or window == pattern2:
                score += 40

    dark = sum(1 for row in modules for value in row if value)
    percent = dark * 100.0 / (size * size)
    score += int(abs(percent - 50) / 5) * 10
    return score


def qr_matrix(text):
    raw = str(text or "")
    for version in range(1, 10):
        if len(raw.encode("utf-8")) <= QR_BYTE_CAPACITY[version]:
            break
    else:
        raise ValueError("内容过长，二维码最多支持 230 字节")
    best = None
    best_score = None
    for mask in range(8):
        matrix = _qr_build_matrix(raw, version, mask)
        score = _qr_penalty(matrix)
        if best_score is None or score < best_score:
            best = matrix
            best_score = score
    return best


def qr_svg(text):
    modules = qr_matrix(text)
    size = len(modules)
    quiet = 4
    dim = size + quiet * 2
    parts = []
    for y, row in enumerate(modules):
        for x, dark in enumerate(row):
            if dark:
                parts.append("M{} {}h1v1h-1z".format(x + quiet, y + quiet))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {} {}" '
        'width="{}" height="{}" role="img" aria-label="IPNexus LAN QR">'
        '<rect width="100%" height="100%" fill="#ffffff"/>'
        '<path d="{}" fill="#000000" shape-rendering="crispEdges"/></svg>'
    ).format(dim, dim, dim, dim, "".join(parts))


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
            self.fail(403, "需要激活最高权限（导入所有者文件）", "supreme")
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
            if path == "/api/security":
                return self.api_security()
            if path == "/api/tool/ping":
                return self.api_tool_ping()
            if path == "/api/tool/stats":
                return self.api_tool_stats()
            if path == "/api/tool/speedtest":
                return self.api_tool_speed_download(parse_qs(parsed.query))
            if path == "/api/tool/qr":
                return self.api_tool_qr(parse_qs(parsed.query))
            m = re.fullmatch(r"/api/files/(\d+)", path)
            if m:
                return self.api_file_download(int(m.group(1)))
            if path == "/api/rooms":
                return self.api_rooms_list()
            m = re.fullmatch(r"/api/rooms/(\d+)/messages", path)
            if m:
                return self.api_messages_get(int(m.group(1)), parse_qs(parsed.query))
            m = re.fullmatch(r"/api/rooms/(\d+)/search", path)
            if m:
                return self.api_messages_search(int(m.group(1)), parse_qs(parsed.query))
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
            m = re.fullmatch(r"/api/rooms/(\d+)/files", path)
            if m:
                # The upload body is streamed straight from rfile. Until the
                # declared bytes are consumed the keep-alive socket state is
                # unknown, so refuse cleanup must close the connection.
                self.close_connection = True
                if not self.same_origin_ok():
                    return self.fail(403, "来源校验失败", "origin")
                return self.api_file_upload(int(m.group(1)))
            if path == "/api/tool/speedtest":
                self.close_connection = True
                if not self.same_origin_ok():
                    return self.fail(403, "来源校验失败", "origin")
                return self.api_tool_speed_upload()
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
            if path == "/api/supreme/rotate":
                return self.api_supreme_rotate()
            if path == "/api/tunnel/start":
                return self.api_tunnel_start()
            if path == "/api/tunnel/stop":
                return self.api_tunnel_stop()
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
            m = re.fullmatch(r"/api/rooms/(\d+)/read", path)
            if m:
                return self.api_rooms_read(int(m.group(1)))
            m = re.fullmatch(r"/api/rooms/(\d+)/topic", path)
            if m:
                return self.api_rooms_topic(int(m.group(1)))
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
            if path == "/api/security/rotate":
                return self.api_security_rotate()
            if path == "/api/tool/portcheck":
                return self.api_tool_portcheck()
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
            body = read_guarded(full)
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
            "tunnel": tunnel_status(),
            "port": APP_CFG["port"],
            "tls": bool(APP_CFG["tls"]),
            "discovery_port": DISCOVERY_PORT,
            "supreme_hours": SUPREME_HOURS,
            "encryption": "HMAC-SHA256 CTR + ETM",
            "key_rotation": True,
            "file_transfer": True,
            "max_file_bytes": None,
            "file_note": "streamed at network speed, no artificial throttle",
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
            "key_present": os.path.isfile(key_file_path())
            or os.path.isfile(legacy_key_file_path()),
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
        path, key_text = write_supreme_key_file(username, key_token)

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
            "key_filename": supreme_key_download_name(),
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
        if user["is_owner"] and tunnel_mod.stop_managed(APP_CFG["data_dir"]):
            _security_log("tunnel_stop", "reason=owner_logout user={}".format(user["username"]))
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
            raise ApiError(403, "所有者文件不匹配，最高权限未激活", "bad_key")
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
        stopped = tunnel_mod.stop_managed(APP_CFG["data_dir"])
        if stopped:
            _security_log("tunnel_stop", "reason=supreme_lock user={}".format(user["username"]))
        self.json_response(
            {
                "ok": True,
                "supreme_active": False,
                "supreme_until": 0,
                "tunnel": tunnel_status(),
            }
        )

    def api_supreme_rotate(self):
        user = self.require_user()
        if not user:
            return
        if not user["is_owner"]:
            raise ApiError(403, "只有最高管理员账号可以执行", "not_owner")
        if not self.require_supreme(user):
            return
        if not rate_allow(SUPREME_RATE, str(user["id"]), 20, 3600):
            raise ApiError(429, "尝试次数过多，请稍后再试", "rate")
        token = secrets.token_urlsafe(48)
        path, key_text = write_supreme_key_file(user["username"], token)
        dbx(
            "INSERT INTO settings(k, v) VALUES('supreme_hash', ?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (sha256_hex(token),),
        )
        dbx(
            "UPDATE sessions SET supreme_until=0 WHERE user_id=? AND token_hash<>?",
            (user["id"], user["sh"]),
        )
        _security_log("supreme_rotate", "user={}".format(user["username"]))
        self.json_response(
            {
                "ok": True,
                "key_file": key_text,
                "key_path": path,
                "key_filename": supreme_key_download_name(),
                "supreme_until": int(user["su"] or 0),
            }
        )

    def tunnel_authorized_user(self):
        """Return the session user only for an owner with active supreme powers."""
        user = self.require_user()
        if not user:
            return None
        if not user["is_owner"]:
            raise ApiError(403, "只有最高管理员账号可以执行", "not_owner")
        if not self.require_supreme(user):
            return None
        return user

    def api_tunnel_start(self):
        user = self.tunnel_authorized_user()
        if not user:
            return
        data = self.read_json()
        if data is None:
            return
        try:
            result = tunnel_mod.start_managed(
                APP_CFG["port"], APP_CFG["data_dir"], user["username"]
            )
        except tunnel_mod.TunnelError as exc:
            status = 409 if exc.code in ("active", "starting") else 400
            raise ApiError(status, exc.message, exc.code)
        _security_log(
            "tunnel_start",
            "user={} pid={} url={}".format(user["username"], result.get("pid"), result.get("url")),
        )
        self.json_response(
            {"ok": True, "url": result.get("url"), "tunnel": tunnel_status()}
        )

    def api_tunnel_stop(self):
        user = self.tunnel_authorized_user()
        if not user:
            return
        data = self.read_json()
        if data is None:
            return
        stopped = tunnel_mod.stop_managed(APP_CFG["data_dir"])
        _security_log(
            "tunnel_stop", "reason=api user={} stopped={}".format(user["username"], stopped)
        )
        self.json_response(
            {"ok": True, "stopped": stopped, "tunnel": tunnel_status()}
        )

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

    def api_rooms_read(self, room_id):
        user = self.require_user()
        if not user:
            return
        if not is_member(user["id"], room_id):
            raise ApiError(403, "请先加入房间", "not_member")
        data = self.read_json()
        if data is None:
            return
        latest = dbq(
            "SELECT COALESCE(MAX(id), 0) AS m FROM messages WHERE room_id=?",
            (room_id,),
            one=True,
        )["m"]
        try:
            last_id = int(data.get("last_id", latest))
        except Exception:
            last_id = latest
        last_id = max(0, min(last_id, int(latest)))
        dbx(
            "INSERT INTO room_reads(user_id, room_id, last_id, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id, room_id) DO UPDATE SET "
            "last_id=MAX(room_reads.last_id, excluded.last_id), updated_at=excluded.updated_at",
            (user["id"], room_id, last_id, now_ts()),
        )
        self.json_response({"ok": True, "last_id": last_id})

    def api_rooms_topic(self, room_id):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if room["created_by"] != user["id"] and not user["supreme"]:
            raise ApiError(403, "只有房主或最高管理员可以修改房间公告", "forbidden")
        data = self.read_json()
        if data is None:
            return
        raw = str(data.get("topic") or "")
        topic = re.sub(r"[\x00-\x1f\x7f]", " ", raw).strip()
        if len(topic) > 200:
            raise ApiError(400, "房间公告最多 200 个字符", "topic_too_long")
        dbx("UPDATE rooms SET topic=? WHERE id=?", (topic, room_id))
        broadcast(room_id, "roominfo", {"room_id": room_id, "topic": topic})
        self.json_response({"ok": True, "room_id": room_id, "topic": topic})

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
        try:
            before = int((query.get("before") or ["0"])[0])
        except Exception:
            before = 0
        try:
            around = int((query.get("around") or ["0"])[0])
        except Exception:
            around = 0
        rows = []
        if after > 0:
            rows = dbq(
                MESSAGE_SELECT + "WHERE m.room_id=? AND m.id>? "
                "ORDER BY m.id ASC LIMIT 500",
                (room_id, after),
            )
        elif around > 0:
            older = dbq(
                MESSAGE_SELECT + "WHERE m.room_id=? AND m.id<=? "
                "ORDER BY m.id DESC LIMIT 51",
                (room_id, around),
            )
            older.reverse()
            newer = dbq(
                MESSAGE_SELECT + "WHERE m.room_id=? AND m.id>? "
                "ORDER BY m.id ASC LIMIT 50",
                (room_id, around),
            )
            rows = older + newer
        elif before > 0:
            rows = dbq(
                MESSAGE_SELECT + "WHERE m.room_id=? AND m.id<? "
                "ORDER BY m.id DESC LIMIT 100",
                (room_id, before),
            )
            rows.reverse()
        else:
            rows = dbq(
                MESSAGE_SELECT + "WHERE m.room_id=? "
                "ORDER BY m.id DESC LIMIT 200",
                (room_id,),
            )
            rows.reverse()
        self.json_response({"messages": [message_payload(row) for row in rows]})

    def api_messages_search(self, room_id, query):
        user = self.require_user()
        if not user:
            return
        room = get_room(room_id=room_id)
        if not room:
            raise ApiError(404, "房间不存在", "room_not_found")
        if not is_member(user["id"], room_id):
            raise ApiError(403, "请先加入房间", "not_member")
        text = (query.get("q") or [""])[0].strip()
        if len(text) < 1:
            raise ApiError(400, "请输入搜索关键词", "empty_query")
        if len(text) > 80:
            raise ApiError(400, "搜索词最多 80 个字符", "query_too_long")
        try:
            limit = int((query.get("limit") or ["50"])[0])
        except Exception:
            limit = 50
        limit = max(1, min(limit, 100))
        needle = text.casefold()
        rows = dbq(
            MESSAGE_SELECT + "WHERE m.room_id=? ORDER BY m.id DESC LIMIT 4000",
            (room_id,),
        )
        hits = []
        for row in rows:
            msg = message_payload(row)
            hay = msg["text"] or ""
            if msg["file"]:
                hay += "\n" + str(msg["file"].get("name") or "")
            if needle in hay.casefold():
                snippet = msg["text"] or ("文件：" + str(msg["file"].get("name") if msg["file"] else ""))
                hits.append({
                    "id": msg["id"],
                    "created_at": msg["created_at"],
                    "user_id": msg["user_id"],
                    "display_name": msg["display_name"],
                    "is_owner": msg["is_owner"],
                    "text": snippet[:240],
                    "file": msg["file"],
                })
                if len(hits) >= limit:
                    break
        self.json_response({
            "q": text,
            "scanned": len(rows),
            "messages": hits,
        })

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
        with CRYPTO_LOCK:
            stored_text, key_id = encrypt_text(text)
            msg_id = dbx(
                "INSERT INTO messages(room_id, user_id, text, created_at, key_id) "
                "VALUES(?,?,?,?,?)",
                (room_id, user["id"], stored_text, ts, key_id or None),
            )
        message = {
            "id": msg_id,
            "room_id": room_id,
            "text": text,
            "encrypted": True,
            "created_at": ts,
            "user_id": user["id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "is_owner": bool(user["is_owner"]),
            "frame": "supreme" if user["is_owner"] else "",
            "file": None,
        }
        broadcast(room_id, "message", {"message": message})
        self.json_response({"message": message})

    def api_file_upload(self, room_id):
        user = self.current()
        if not user:
            raise ApiError(401, "请先登录", "auth")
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

        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            raise ApiError(411, "不支持分块上传", "chunked")
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ApiError(411, "缺少文件长度", "length_required")
        if length < 0:
            raise ApiError(411, "文件长度无效", "length_invalid")

        raw_name = self.headers.get("X-File-Name", "")
        if len(raw_name) > FILE_HEADER_MAX:
            raise ApiError(400, "文件名过长", "bad_name")
        name = sanitize_upload_name(raw_name)
        mime = re.sub(r"[\r\n]", "", str(self.headers.get("X-File-Mime", "")))[:120]
        if not re.fullmatch(r"[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+", mime or ""):
            mime = "application/octet-stream"

        dest = upload_dir()
        try:
            free = shutil.disk_usage(dest).free
        except OSError:
            free = 0
        if length > max(0, free - FILE_DISK_RESERVE):
            raise ApiError(
                507,
                "服务器磁盘空间不足，至少需保留 {} MB".format(FILE_DISK_RESERVE // (1024 * 1024)),
                "disk_full",
            )

        stored = secrets.token_hex(16)
        final_path = os.path.join(dest, stored)
        temp_path = os.path.join(dest, stored + ".part." + secrets.token_hex(4))
        digest = hashlib.sha256()
        remaining = length
        written = 0
        try:
            with open(temp_path, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(FILE_CHUNK, remaining))
                    if not chunk:
                        raise ConnectionError("upload interrupted")
                    fh.write(chunk)
                    digest.update(chunk)
                    written += len(chunk)
                    remaining -= len(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_path, final_path)
        except BaseException:
            try:
                os.remove(temp_path)
            except OSError:
                pass
            self.close_connection = True
            raise ApiError(400, "文件上传中断", "upload_interrupted")

        # The declared body is fully consumed, so keep-alive can resume unless
        # the peer itself asked to close or used HTTP/1.0.
        if self.request_version != "HTTP/1.0" and self.headers.get("Connection", "").lower() != "close":
            self.close_connection = False
        sha = digest.hexdigest()
        ts = now_ts()
        with CRYPTO_LOCK:
            stored_text, key_id = encrypt_text("")
        try:
            file_id = dbx(
                "INSERT INTO files(room_id, user_id, name, stored, size, mime, sha256, created_at, downloads) "
                "VALUES(?,?,?,?,?,?,?,?,0)",
                (room_id, user["id"], name, stored, written, mime, sha, ts),
            )
            msg_id = dbx(
                "INSERT INTO messages(room_id, user_id, text, created_at, key_id, file_id) "
                "VALUES(?,?,?,?,?,?)",
                (room_id, user["id"], stored_text, ts, key_id or None, file_id),
            )
        except Exception:
            try:
                os.remove(final_path)
            except OSError:
                pass
            raise
        file_obj = {
            "id": file_id,
            "name": name,
            "size": written,
            "mime": mime,
            "sha256": sha,
            "downloads": 0,
            "url": "/api/files/{}".format(file_id),
        }
        message = {
            "id": msg_id,
            "room_id": room_id,
            "text": "",
            "encrypted": True,
            "created_at": ts,
            "user_id": user["id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "is_owner": bool(user["is_owner"]),
            "frame": "supreme" if user["is_owner"] else "",
            "file": file_obj,
        }
        broadcast(room_id, "message", {"message": message})
        self.json_response({"message": message, "file": file_obj})

    def api_file_download(self, file_id):
        user = self.require_user()
        if not user:
            return
        row = dbq("SELECT * FROM files WHERE id=?", (file_id,), one=True)
        if not row:
            raise ApiError(404, "文件不存在", "file_not_found")
        if not is_member(user["id"], row["room_id"]):
            raise ApiError(403, "请先加入房间", "not_member")
        stored = row["stored"]
        if os.path.basename(stored) != stored or not stored:
            raise ApiError(404, "文件不存在", "file_not_found")
        full = os.path.join(upload_dir(), stored)
        try:
            stat = os.stat(full)
        except OSError:
            raise ApiError(410, "文件已丢失", "file_missing")
        size = int(stat.st_size)
        try:
            byte_range = parse_range_header(self.headers.get("Range"), size)
        except (ValueError, TypeError):
            self.send_response(416)
            self.send_header("Content-Range", "bytes */{}".format(size))
            self.send_header("Content-Length", "0")
            self.send_header("Accept-Ranges", "bytes")
            self.base_headers()
            self.end_headers()
            return
        if byte_range:
            start, end = byte_range
            status = 206
        else:
            start, end = 0, max(0, size - 1)
            status = 200
        length = 0 if size == 0 else end - start + 1
        ascii_name = row["name"].encode("ascii", "ignore").decode("ascii")
        ascii_name = re.sub(r'["\\\\\r\n]', "_", ascii_name) or "download"
        disposition = 'attachment; filename="{}"; filename*=UTF-8\'\'{}'.format(
            ascii_name, quote(row["name"], safe="")
        )
        self.send_response(status)
        self.send_header("Content-Type", row["mime"] or "application/octet-stream")
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Disposition", disposition)
        self.send_header("Accept-Ranges", "bytes")
        if byte_range:
            self.send_header("Content-Range", "bytes {}-{}/{}".format(start, end, size))
        self.send_header("ETag", '"{}"'.format(row["sha256"]))
        self.send_header("Cache-Control", "private, no-store")
        self.base_headers()
        self.end_headers()
        if start == 0:
            try:
                dbx("UPDATE files SET downloads=downloads+1 WHERE id=?", (file_id,))
            except Exception:
                pass
        if length <= 0:
            return
        try:
            with open(full, "rb") as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(FILE_CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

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

    # ---------------- 工具箱 ----------------

    def api_tool_ping(self):
        self.json_response({
            "pong": int(time.time() * 1000),
            "server_time": now_ts(),
            "uptime": int(max(0, time.time() - SERVER_STARTED_TS)),
        })

    def api_tool_stats(self):
        user = self.require_user()
        if not user:
            return
        counts = dbq(
            "SELECT "
            "(SELECT COUNT(*) FROM users) AS users, "
            "(SELECT COUNT(*) FROM rooms) AS rooms, "
            "(SELECT COUNT(*) FROM messages) AS messages, "
            "(SELECT COUNT(*) FROM files) AS files, "
            "(SELECT COALESCE(SUM(size), 0) FROM files) AS file_bytes, "
            "(SELECT COUNT(*) FROM memberships) AS memberships, "
            "(SELECT COUNT(*) FROM sessions) AS sessions",
            one=True,
        )
        with PRES_LOCK:
            online = sum(len(rooms) for rooms in PRESENCE.values())
        try:
            disk = shutil.disk_usage(APP_CFG["data_dir"])
            disk_info = {
                "total": disk.total,
                "used": disk.used,
                "free": disk.free,
                "percent": round((disk.used / disk.total) * 100, 1) if disk.total else 0,
            }
        except OSError:
            disk_info = {"total": 0, "used": 0, "free": 0, "percent": 0}
        try:
            db_size = os.path.getsize(db_path())
        except OSError:
            db_size = 0
        sec = {"generation": None, "active_key": None}
        try:
            status = security_status()
            sec = {
                "generation": status.get("generation"),
                "active_key": status.get("active_key") or status.get("active_key_id"),
            }
        except Exception:
            pass
        self.json_response({
            "version": VERSION,
            "app": APP_NAME,
            "uptime": int(max(0, time.time() - SERVER_STARTED_TS)),
            "server_time": now_ts(),
            "client_ip": self.client_address[0],
            "port": APP_CFG["port"],
            "tls": bool(APP_CFG["tls"]),
            "lan_urls": lan_urls(),
            "counts": counts,
            "online_sessions": online,
            "disk": disk_info,
            "db_bytes": db_size,
            "security": sec,
            "discovery_port": DISCOVERY_PORT,
        })

    def api_tool_speed_upload(self):
        user = self.current()
        if not user:
            raise ApiError(401, "请先登录", "auth")
        if not rate_allow(TOOL_RATE, "speed:{}".format(user["id"]), 12, 60):
            raise ApiError(429, "测速过于频繁，请稍后再试", "rate")
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            raise ApiError(411, "不支持分块测速", "chunked")
        try:
            length = int(self.headers.get("Content-Length"))
        except (TypeError, ValueError):
            raise ApiError(411, "缺少测速长度", "length_required")
        if length < 0:
            raise ApiError(411, "测速长度无效", "length_invalid")
        if length > SPEEDTEST_MAX:
            raise ApiError(413, "测速上限 {} MB".format(SPEEDTEST_MAX // (1024 * 1024)), "too_large")
        started = time.perf_counter()
        remaining = length
        read = 0
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(FILE_CHUNK, remaining))
                if not chunk:
                    self.close_connection = True
                    return
                read += len(chunk)
                remaining -= len(chunk)
        except (OSError, ValueError):
            self.close_connection = True
            return
        seconds = max(0.000001, time.perf_counter() - started)
        if self.request_version != "HTTP/1.0" and self.headers.get("Connection", "").lower() != "close":
            self.close_connection = False
        self.json_response({
            "ok": True,
            "bytes": read,
            "seconds": round(seconds, 4),
            "bytes_per_second": int(read / seconds),
        })

    def api_tool_speed_download(self, query):
        user = self.require_user()
        if not user:
            return
        if not rate_allow(TOOL_RATE, "speed:{}".format(user["id"]), 20, 60):
            raise ApiError(429, "测速过于频繁，请稍后再试", "rate")
        try:
            size = int((query.get("bytes") or [SPEEDTEST_DEFAULT])[0])
        except (TypeError, ValueError):
            size = SPEEDTEST_DEFAULT
        size = max(1, min(SPEEDTEST_MAX, size))
        block = secrets.token_bytes(FILE_CHUNK)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.base_headers()
        self.end_headers()
        left = size
        try:
            while left > 0:
                chunk = block if left >= len(block) else block[:left]
                self.wfile.write(chunk)
                left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def api_tool_qr(self, query):
        user = self.require_user()
        if not user:
            return
        text = str((query.get("text") or [""])[0])
        if not text or len(text) > 2048:
            raise ApiError(400, "二维码内容为空或过长", "bad_qr")
        try:
            svg = qr_svg(text).encode("utf-8")
        except ValueError as exc:
            raise ApiError(400, str(exc), "qr_too_long")
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(svg)))
        self.send_header("Cache-Control", "no-store")
        self.base_headers()
        self.end_headers()
        try:
            self.wfile.write(svg)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def api_tool_portcheck(self):
        user = self.require_user()
        if not user:
            return
        if not rate_allow(TOOL_RATE, "probe:{}".format(user["id"]), 24, 60):
            raise ApiError(429, "检测过于频繁，请稍后再试", "rate")
        data = self.read_json()
        if data is None:
            return
        host = str(data.get("host") or "").strip()
        if not host or len(host) > 255 or re.search(r"[\\s/?#]", host):
            raise ApiError(400, "请输入有效的 IP 或主机名", "bad_host")
        try:
            port = int(data.get("port"))
        except (TypeError, ValueError):
            raise ApiError(400, "端口必须是数字", "bad_port")
        if port < 1 or port > 65535:
            raise ApiError(400, "端口范围是 1-65535", "bad_port")
        try:
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        except OSError as exc:
            self.json_response({
                "ok": False,
                "reachable": False,
                "host": host,
                "port": port,
                "error": "解析失败：{}".format(exc),
            })
            return
        addresses = []
        seen = set()
        for family, _, _, _, sockaddr in infos:
            ip_text = sockaddr[0]
            if (family, ip_text) in seen:
                continue
            seen.add((family, ip_text))
            try:
                addr = ipaddress.ip_address(ip_text.split("%", 1)[0])
            except ValueError:
                continue
            if addr.is_multicast or addr.is_unspecified or not (
                addr.is_private or addr.is_loopback or addr.is_link_local
            ):
                self.json_response({
                    "ok": False,
                    "reachable": False,
                    "host": host,
                    "port": port,
                    "error": "安全限制：只允许检测局域网、链路本地或本机地址",
                })
                return
            addresses.append((family, sockaddr, ip_text))
        if not addresses:
            self.json_response({
                "ok": False,
                "reachable": False,
                "host": host,
                "port": port,
                "error": "没有可用的局域网地址",
            })
            return
        budget = 3.0
        started = time.perf_counter()
        last_error = "连接超时"
        for family, sockaddr, ip_text in addresses[:4]:
            remaining = budget - (time.perf_counter() - started)
            if remaining <= 0:
                break
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(min(1.5, remaining))
            t0 = time.perf_counter()
            try:
                sock.connect(sockaddr)
                latency = (time.perf_counter() - t0) * 1000
                sock.close()
                self.json_response({
                    "ok": True,
                    "reachable": True,
                    "host": host,
                    "port": port,
                    "address": ip_text,
                    "latency_ms": round(latency, 2),
                })
                return
            except OSError as exc:
                last_error = str(exc) or exc.__class__.__name__
            finally:
                try:
                    sock.close()
                except OSError:
                    pass
        self.json_response({
            "ok": False,
            "reachable": False,
            "host": host,
            "port": port,
            "error": last_error,
        })

    # ---------------- 加密状态 ----------------

    def api_security(self):
        user = self.require_user()
        if not user:
            return
        status = security_status()
        status["can_rotate"] = bool(user.get("supreme"))
        self.json_response(status)

    def api_security_rotate(self):
        user = self.require_user()
        if not user:
            return
        if not self.require_supreme(user):
            return
        status = rotate_vault("manual:{}".format(user["username"]), quiet=False)
        self.json_response({"ok": True, "security": status})


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------

def print_banner(setup_code):
    print("=" * 62)
    print("  {} {}".format(APP_NAME, VERSION))
    print("  IP:端口 直连聊天 / 局域网发现 / 房间密码 / 所有者文件")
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
        print("  所有者文件: {}".format(key_file_path()))
        print("  登录最高管理员账号后，导入该文件才会获得最高权限。")
    print("=" * 62)
    print("  按 Ctrl+C 停止服务器")


def _port_has_listener(host, port, timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _meta_at(port, tls):
    scheme_name = "https" if tls else "http"
    try:
        ctx = ssl._create_unverified_context() if tls else None
        with urllib.request.urlopen(
                "{}://127.0.0.1:{}/api/meta".format(scheme_name, port),
                timeout=0.8, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return data if data.get("app") == APP_NAME else None
    except Exception:
        return None


def _choose_port(preferred, tls):
    """Return (port, reused, moved_from). Never reports a listening port as free."""
    if not _port_has_listener("127.0.0.1", preferred):
        return preferred, None, None
    meta = _meta_at(preferred, tls)
    if meta is not None:
        return preferred, meta, None
    for candidate in range(preferred + 1, preferred + 20):
        if not _port_has_listener("127.0.0.1", candidate):
            return candidate, None, preferred
    return None, None, preferred


def _bind_http(port, handler_cls):
    last = None
    for candidate in range(port, port + 20):
        if candidate != port and _port_has_listener("127.0.0.1", candidate):
            continue
        try:
            return candidate, ThreadingHTTPServer(("0.0.0.0", candidate), handler_cls)
        except OSError as exc:
            last = exc
    raise OSError("端口 {}-{} 都无法监听（{}）".format(port, port + 19, last))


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

    chosen, running_meta, moved_from = _choose_port(APP_CFG["port"], APP_CFG["tls"])
    if running_meta is not None:
        print("IPNexus 已在端口 {} 运行，直接打开已有实例：{}://127.0.0.1:{}/".format(
            APP_CFG["port"], scheme(), APP_CFG["port"]))
        if not args.no_browser:
            try:
                webbrowser.open("{}://127.0.0.1:{}".format(scheme(), APP_CFG["port"]))
            except Exception:
                pass
        return
    if chosen is None:
        print("启动失败：端口 {}-{} 全部被占用。可用 --port 指定其它端口。".format(
            APP_CFG["port"], APP_CFG["port"] + 19))
        sys.exit(1)
    if moved_from is not None:
        print("端口 {} 已被其它程序占用，已自动改用 {}。".format(moved_from, chosen))
        APP_CFG["port"] = chosen

    DUMMY_HASH = make_password("ipnexus-dummy-password")
    init_db()
    init_uploads()
    init_crypto()
    try:
        rotate_vault("startup", quiet=True)
    except Exception as exc:
        print("警告：启动时密钥轮换失败：{}".format(exc))
    migrate_messages()
    init_watch()
    setup_code = ensure_setup_code()
    try:
        if tunnel_mod.cleanup_orphan(APP_CFG["data_dir"]):
            print("已关闭上次运行遗留的公网隧道。")
    except Exception as exc:
        print("清理遗留公网隧道失败：{}".format(exc))
    atexit.register(tunnel_mod.stop_managed, APP_CFG["data_dir"])

    threading.Thread(target=rate_cleaner, daemon=True).start()
    threading.Thread(target=discovery_listener, daemon=True).start()
    threading.Thread(target=tunnel_supreme_watchdog, daemon=True).start()

    try:
        bound_port, httpd = _bind_http(APP_CFG["port"], Handler)
    except OSError as exc:
        print("启动失败：{}".format(exc))
        sys.exit(1)
    if bound_port != APP_CFG["port"]:
        print("端口 {} 已被占用，已自动改用 {}。".format(APP_CFG["port"], bound_port))
        APP_CFG["port"] = bound_port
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
        tunnel_mod.stop_managed(APP_CFG["data_dir"])
        httpd.server_close()
        print("已停止。")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
