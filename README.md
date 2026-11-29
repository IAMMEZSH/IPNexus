# IPNexus

**Latest release: 1.1.0.** A self-hosted, IP:port chat server with a browser UI for local networks and private deployments.

> **强制更新 · 旧版全部吊销（2026-11-29）**
> 本项目只授权、只支持最新官方版本 **v1.1.0**。所有旧版本、旧安装包、旧源码快照、镜像、改名版与修改版一律视为**非官方盗版副本**，不提供任何更新、隧道、兼容或技术支持。请立即删除旧版，只从本页官方 Releases 获取最新版。
> **Forced update · all older builds revoked.** Only official **v1.1.0** is licensed or supported. Every earlier build, mirror, rebrand or modified copy is treated as an unauthorized/pirated copy with no updates, tunnel service, compatibility or support. See [REVOCATION.md](REVOCATION.md).

Download the newest `IPNexus-1.1.0.zip` from this repository's Releases page. The archive contains the complete server, browser client, documentation, screenshots, and tests; no build step is required.


IPNexus lets two or more devices talk to each other through a server you control. Start one Python process, open the web UI from any device, create a room, and share the address. Send messages, transfer large files at the speed of the underlying network, search the full room history, and use the built-in network toolbox. No cloud account, no external database, no third-party JavaScript, and no build step are required.

The server is intentionally small: Python 3.9+ standard library only, one SQLite database, HTTP + Server-Sent Events (SSE), and a static single-page frontend. It runs on Windows, Linux, macOS, Android (Termux), and iOS (iSH). The browser client runs on any modern desktop or mobile browser. Message text is encrypted at rest with randomly generated data keys that rotate automatically; file bytes are streamed directly and are not buffered in memory.

> **Private-network first.** IPNexus is LAN-only by default and never opens a public ingress automatically. The optional Cloudflare quick tunnel can be opened **only** by the owner account after importing `keys/supreme.key`; every other account is rejected by the server. Chatting across the internet otherwise requires a server that is genuinely reachable (public IP / VPS / port forwarding / your own reverse proxy). There is no NAT traversal.

---

<!-- LEGAL-OWNERSHIP-NOTICE -->
<p align="center">
  <img src="docs/legal-ownership.svg" alt="Copyright and legal ownership notice / 版权与法律声明" width="100%">
</p>

## Ownership and legal notice / 所有权与法律声明

**Copyright © 2026 TENSAINT-73-936. All rights reserved.**
**版权所有 © 2026 TENSAINT-73-936，保留一切权利。**

TENSAINT-73-936 is the owner of the original source code, documentation, diagrams, screenshots, artwork and release packaging of the eight projects: **TenSaint73OS, IPNexus, CodeForge-AI, aether-os, wanjuan-ge, global-reading-room, geo-position-workstation and BATCAVE-OS**, except third-party components and public-domain material that remain subject to their own terms. Downloading, cloning, forking or using an official release does not transfer ownership.

This project is distributed under the **MIT License** in [LICENSE](LICENSE). “All rights reserved” reserves all rights not expressly granted by that license or by mandatory law. Third-party components remain under their own licenses. Unauthorized cracking, circumvention of technical measures, removal or alteration of copyright/license notices, and representing an old, modified or mirrored build as an official release are prohibited and may violate the laws below. Modified or rebranded builds are not official and receive no support.

**Jurisdictions / 适用法律**

- **United States:** Copyright Act, **17 U.S.C. §§ 101, 106, 501, 512, 1201**; Lanham Act, **15 U.S.C. § 1125** for deceptive use of names/logos; **18 U.S.C. § 2319** where criminal copyright elements are met.
- **United Kingdom:** **Copyright, Designs and Patents Act 1988** (CDPA 1988), including ss. 16–21, s. 296ZA and s. 107; **Trade Marks Act 1994**.
- **China:** **《中华人民共和国著作权法》**（2020 年修正）、**《计算机软件保护条例》**、**《反不正当竞争法》**、**《民法典》**；刑法第 217、218 条在符合构成要件时适用。
- **United Nations / international:** **UDHR (1948) Art. 27(2)**; **ICESCR (1966) Art. 15(1)(c)**; **Berne Convention (Paris Act 1971)**; **WIPO Copyright Treaty (1996)**, administered by WIPO, a UN specialized agency. The UDHR and ICESCR address State obligations and do not by themselves create a private cause of action.

**Patents / 专利：** No patent is claimed or granted by this notice. “Patent” references are not a representation that a patent has been applied for or granted; if a patent is granted, it must be identified separately by jurisdiction and number. No patent license is granted.

**Old versions / 旧版本：** releases published before 2026-11-29 were distributed under the MIT License. MIT permissions already granted for copies lawfully obtained cannot be revoked retroactively. Those versions are removed from official channels, unsupported, and must not be presented as current or official. This notice does not retroactively make MIT-permitted conduct infringing.

Only the latest official release on GitHub (`IAMMEZSH/IPNexus`) and GitCode (`gcw_So3EkhfR/IPNexus`) is supported. See [LEGAL.md](LEGAL.md) for the full notice. This summary is informational, not legal advice; mandatory rights under local law remain unaffected.

## Contents

- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Platform support](#platform-support)
- [Testing (79 checks)](#testing-79-checks)
- [Room access rules](#room-access-rules)
- [Files and attachments](#files-and-attachments)
- [Search, unread markers, and room announcements](#search-unread-markers-and-room-announcements)
- [Preferences, shortcuts, and chat export](#preferences-shortcuts-and-chat-export)
- [Integrated network toolbox](#integrated-network-toolbox)
- [Encryption at rest and automatic key rotation](#encryption-at-rest-and-automatic-key-rotation)
- [Supreme administrator and the key file](#supreme-administrator-and-the-key-file)
- [Security model and limits](#security-model-and-limits)
- [Data, backup, and upgrade](#data-backup-and-upgrade)
- [Network and firewall notes](#network-and-firewall-notes)
- [Optional public tunnel](#optional-public-tunnel)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Documentation](#documentation)
- [License](#license)

---

## What it does

| Capability | Behavior |
| --- | --- |
| IP:port chat | All traffic goes to the server address you run, for example `http://192.168.1.20:8765`. The server forwards messages to room members over SSE. |
| Accounts | Anyone can register a username and password. Usernames are case-insensitive and unique. |
| Optional phone | A phone number can be attached as an **additional login identifier**. There is no SMS verification, no SMS code, and no phone-based password recovery. |
| Display name | Every user can choose and change a display name at any time. |
| Public lobby | Room number `000000` is the public lobby. Everyone can join it. |
| Private rooms | A private room has a random 6-digit number and an 8-character password. **Both are required** to enter. The number is masked for people who are not members. |
| Room creator | The creator can see the room number, reset the room password, and leave the room. Each account can create up to 10 rooms. |
| LAN discovery | The **LAN** button sends a UDP broadcast on port `39001`; other IPNexus servers on the same subnet answer with their address. |
| Optional public tunnel | Off by default. Only the owner with active supreme powers (imported key file) can open a Cloudflare quick tunnel from the Supreme panel. While active, the random `https://*.trycloudflare.com` address is published on every screen, including the sign-in and setup pages, so every user can see it; while off, every screen says the tunnel is not open and the service is LAN-only. It closes automatically on lock, logout, session expiry, or server stop. Other accounts have no start path. |
| Real-time presence | Online state, multiple browser windows, join/leave, kick, mute, and message events are delivered over SSE. |
| Supreme administrator | A file-gated owner account. The owner has a gold avatar frame and is immune to kick/mute. The owner can enter locked rooms without the room password when supreme authority is active. |
| Moderation | The activated supreme administrator can kick a user from any room (which also bans that user from re-entering) and mute a user temporarily or permanently. |
| File transfer | Drag and drop or pick any file. Uploads and downloads are streamed; there is no application-level size cap, no artificial throttle, and no base64 inflation. Downloads support HTTP Range (resume and multi-part). |
| Search and history | Server-side search across the latest 4,000 messages of a room, with a context jump that loads 51 older and 50 newer messages around the hit. |
| Unread state | Per-account read markers, unread counts in the room list, and a total unread prefix in the browser tab title. |
| Room announcement | A room topic/announcement up to 200 characters, editable by the room creator or the activated supreme administrator, broadcast live. |
| Preferences | Optional notification sound, browser notifications when the tab is hidden, compact message density, and auto-scroll control. Saved in the browser. |
| Keyboard workflow | Search, create room, join room, toolbox, focus composer, and room cycling without leaving the keyboard. |
| Chat export | Download the current room history as a UTF-8 text file directly from the browser. |
| Toolbox | Latency sampler, private/loopback-only port checker, streamed upload/download speed test, QR code for the LAN URL, Base64/URL/hash utilities, password generator, server statistics, and shortcuts. |
| Encryption at rest | Message text is sealed with HMAC-SHA256 CTR plus Encrypt-then-MAC. Data keys are random, wrapped in a vault, and rotated on a schedule and when project files are read, copied, opened, modified, added, or removed. |
| No external assets | The frontend ships with its own CSS and JavaScript. It does not load CDN scripts, fonts, or trackers. |

### What it is not

- It is not an end-to-end encrypted messenger. Messages are readable by the server process and by anyone who can intercept plain HTTP.
- It is not a public federation or a peer-to-peer overlay. Devices connect to one server.
- It is not a replacement for a hardened public chat service. If you expose it to the internet, put it behind TLS and a reverse proxy you trust.
- It does not send SMS and cannot verify that a phone number belongs to the person who entered it.

---

## Screenshots

| First-run owner setup | Supreme key shown once |
| --- | --- |
| ![Owner setup](docs/screenshots/00-setup.png) | ![Supreme key](docs/screenshots/01-supreme-key.png) |

| Lobby, rooms, and unread counts | File transfer in the chat timeline |
| --- | --- |
| ![Lobby and room list](docs/screenshots/02-lobby.png) | ![File transfer](docs/screenshots/03-file-transfer.png) |

| Room-history search with context jump | Integrated toolbox |
| --- | --- |
| ![Search](docs/screenshots/04-search.png) | ![Toolbox](docs/screenshots/05-toolbox.png) |

| Toolbox utilities | Preferences and shortcut reference |
| --- | --- |
| ![Toolbox utilities](docs/screenshots/05b-toolbox-tools.png) | ![Preferences](docs/screenshots/06-preferences.png) |

| Room announcement | Unread badges |
| --- | --- |
| ![Room topic](docs/screenshots/07-room-topic.png) | ![Unread badges](docs/screenshots/08-unread.png) |

| Mobile chat layout | Sign in / registration |
| --- | --- |
| ![Mobile layout](docs/screenshots/09-mobile-chat.png) | ![Sign in](docs/screenshots/10-sign-in.png) |

| iPhone-sized browser over LAN | Public tunnel published to everyone |
| --- | --- |
| ![iPhone-sized LAN view](docs/screenshots/11-iphone-safari-lan.png) | ![Public tunnel status on the sign-in page](docs/screenshots/12-public-tunnel.png) |

| Supreme panel with the owner-only tunnel control |
| --- |
| ![Supreme panel and tunnel control](docs/screenshots/13-supreme-tunnel.png) |

The screenshots are captured from the running 1.1.0 application with an automated Edge/Playwright session. The mobile views use an iPhone 13 device profile. The public-tunnel example shows the deliberate product rule: once the owner opens the tunnel, the address is published on every screen, including sign-in and setup; when it is closed, every screen says the tunnel is not open. Labels inside the product UI are Chinese; this README and every file under `docs/` are written in English.

---

## Architecture

![IPNexus architecture](docs/images/architecture.svg)

- The browser loads a static page from the Python server.
- `POST /api/login` creates a 30-day HttpOnly session cookie.
- The browser opens `GET /api/events?room=<id>` as an SSE stream. The server keeps one queue per browser connection and fans out room events.
- Messages are stored in SQLite (`messages`) and broadcast to connected members. Message text is encrypted before it reaches SQLite.
- File bodies never pass through SQLite. The server streams the request body to a temporary file, hashes it, fsyncs it, renames it atomically, then inserts metadata in `files` and a message row that points to it. Downloads are streamed from disk with `Content-Length` and `Range` support.
- The browser fetches `/api/security` for the current key generation and opens the security panel. Rotation events arrive over the same SSE stream.
- Presence is per SSE connection, so multiple tabs or devices for the same account are counted correctly.
- Room membership is stored **per account**, not per login session. Logging out and back in does not remove a user from their rooms.
- LAN discovery is a separate UDP broadcast on port `39001`; it does not expose the HTTP server outside the local subnet.

The only runtime dependency is Python 3.9 or newer. SQLite is part of Python's standard library.

---

## Quick start

### Windows

1. Install Python 3.9+ from <https://www.python.org/downloads/>. During installation, enable **Add python.exe to PATH**.
2. Put the whole `IPNexus` folder on the Desktop (or anywhere you like).
3. Double-click `start-windows.bat`. The console prints the local URL and the LAN URL.
4. Open `http://127.0.0.1:8765` in a browser.
5. The first visit asks for the **setup code**. It is stored in `data/setup_code.txt`.

Command-line equivalent:

```bat
cd /d "%USERPROFILE%\Desktop\IPNexus"
python server.py
```

### Linux

```sh
cd ~/Desktop/IPNexus
python3 server.py
```

or:

```sh
chmod +x start.sh
./start.sh
```

### macOS

```sh
cd ~/Desktop/IPNexus
python3 server.py
```

If `python3` is missing, install the Xcode Command Line Tools (`xcode-select --install`) or Python from <https://www.python.org/downloads/macos/>.

### Android (Termux)

```sh
pkg update
pkg install python
cd ~/storage/downloads/IPNexus   # or wherever the folder is
sh termux-start.sh
```

Open `http://127.0.0.1:8765` in the phone browser. Other devices on the same Wi-Fi use the phone's LAN address, for example `http://192.168.1.50:8765`.

### iOS (iSH)

```sh
apk update
apk add python3
cd /root/IPNexus
sh ish-start.sh
```

Open `http://127.0.0.1:8765` in Safari on the same device. iOS can suspend iSH when it is in the background; for a permanent server, run IPNexus on a computer or VPS and use the iPhone as a browser client.

### First-run setup

1. Open the local URL.
2. Enter the setup code from `data/setup_code.txt`.
3. Choose the owner username, display name, and password. A phone number is optional.
4. The server generates `keys/supreme.key` and shows it once. **Download or copy it now.** The server stores only a SHA-256 hash of the key; it cannot recover a lost key.
5. After setup, the setup code is deleted. The owner account exists, but supreme powers are **not** active until the key is imported.

---

## Platform support

| Platform | Server | Browser client | Launcher | Notes |
| --- | --- | --- | --- | --- |
| Windows 10/11 | Yes | Yes | `start-windows.bat` | Default port 8765. Allow Python through Windows Firewall on the active network profile. |
| Linux (x86_64/ARM) | Yes | Yes | `start.sh` | `python3` package. Open the chosen TCP port in the host firewall. |
| macOS | Yes | Yes | `start.sh` | The first run may show a firewall prompt for Python. Allow incoming connections. |
| Android / Termux | Yes | Yes | `termux-start.sh` | No root required. Use a port above 1024. Battery optimization may stop the server when the screen is off. |
| iOS / iSH | Yes, with limits | Yes (Safari) | `ish-start.sh` | iSH is Alpine Linux. iOS suspends background processes; not suitable for 24/7 hosting. |
| Any other OS with Python 3.9+ | Yes | Yes | run `server.py` | Only the standard library is required. |

Detailed commands, service units, and firewall examples: [docs/PLATFORMS.md](docs/PLATFORMS.md).

---

## Testing (79 checks)

The repository includes an isolated end-to-end smoke test. It starts its own server on a random localhost port, uses a temporary data directory, and never touches `data/`, `keys/`, or the instance you are running.

```sh
python tests/smoke_test.py
# or
python3 tests/smoke_test.py
```

It verifies exactly **79 checks** across the whole product, not a subset:

- setup-code gating, owner creation, portable supreme key generation and hash-only storage;
- registration, optional phone login alias, duplicate rejection, login failures, session logout;
- public lobby, private room 6-digit number + 8-character password, wrong number/password rejection, membership persistence;
- supreme key import, 8-hour activation, keyless owner rejection, locked-room bypass, owner immunity, kick/ban/unban, mute/unmute;
- SSE delivery, message POST latency, exact text round-trip, history limits, and multiple readers;
- manual key rotation, non-owner rejection, rotation SSE broadcast, at-rest ciphertext inspection, decryption after rotation, and an **external file read** triggering automatic rotation;
- streamed file upload with exact size and SHA-256, encrypted file message row, membership enforcement, Range request (`206` + correct `Content-Range`), and download counter;
- toolbox ping, server statistics, private/loopback port check, QR SVG, speed-test stream;
- room search, empty search, context jump (`around`), unread counter, mark-read clearing, topic permissions and live topic broadcast.

Expected final line:

```text
RESULT  passed=79 failed=0  port=<random>
```

On a normal local machine the message POST and SSE delivery medians are a few milliseconds. The smoke test fails if the POST median or SSE median exceeds 500 ms, or any SSE delivery exceeds 2000 ms. These thresholds are deliberately generous for slow phones and CI machines. The test also fails if any of the 79 named checks fails, so the count is a contract, not an estimate.

Additional checks:

```sh
python -m py_compile server.py
node --check web/app.js
curl -s http://127.0.0.1:8765/api/meta
```

The last command should return JSON containing `"app": "IPNexus"` and `"version": "1.1.0"`.

---

## Room access rules

| Situation | Result |
| --- | --- |
| Public lobby `000000` | Anyone can join. |
| Private room, correct number + correct password | Join succeeds. |
| Private room, correct number, missing/wrong password | Rejected. |
| Private room, password known, wrong number | Rejected. |
| Existing member (any new login session) | Can re-enter without re-entering the password. Membership is stored by account. |
| Supreme administrator with active key | Can enter any locked room without the password. |
| Supreme administrator without the key | Treated as the ordinary owner account and cannot bypass room locks. |
| Kicked user | Membership is deleted and the account is banned from that room. Only the supreme administrator can unban. |

Room passwords are stored as salted PBKDF2 hashes. The plaintext password is displayed only once, immediately after room creation, and can be reset later by the room creator or the supreme administrator.

---

## Files and attachments

Any room member can send files to the room. The browser attaches the file to the normal message composer; the server stores it once and broadcasts one message card with name, size, MIME type, SHA-256, and a download button.

- **No application-level size limit.** The only hard limit is free disk space minus a **64 MiB reserve**, so the server never fills the disk completely. A `507 disk_full` error explains the reserve.
- **No artificial speed limit.** The server reads the raw HTTP body in 1 MiB chunks and writes directly to disk. Upload speed is bounded by the client, the network, and the disk, not by IPNexus.
- **No base64 and no memory buffering.** A 20 GB upload uses the same memory as a 20 KB upload.
- **Integrity.** SHA-256 is computed while streaming. The digest is shown in the UI and stored in the database.
- **Atomicity.** Bytes go to a hidden `.part` file, are fsynced, then renamed. A failed upload leaves no visible file row.
- **Authorization.** Upload and download both require an authenticated account that is still a member of the room.
- **Resume and range.** `GET /api/files/<id>` supports `Range: bytes=start-end`, returns `206 Partial Content`, `Accept-Ranges: bytes`, and a correct `Content-Range`. Browsers and download managers can resume.
- **Encrypted metadata, plain bytes.** The message text is encrypted at rest. The uploaded file body is stored as-is under `data/uploads/`; enable full-disk encryption if file bytes must be protected at rest.
- **Disk layout.** Files are stored under random names; the original filename is only metadata. Path traversal is rejected.

The 79-check smoke test uploads a binary payload, verifies the exact byte count and SHA-256, verifies that the database message row is ciphertext, downloads a byte range, and checks the `Content-Range` header.

---

## Search, unread markers, and room announcements

### Search

Press `Ctrl+K` (Windows/Linux) or `Cmd+K` (macOS), or click the magnifier in the chat header. Search is server-side and scans the newest **4,000 messages** in the current room, decrypting them in memory only for the query. It matches message text and attachment filenames, returns up to 50 hits by default (100 maximum), and reports how many messages were scanned.

Each result shows the author, time, a snippet with the query highlighted, and an **Open** action. Opening a result fetches `?around=<message_id>`: 51 older messages plus 50 newer messages, then scrolls to the exact message and flashes it. This works even when the hit is far outside the default 200-message window.

### Unread markers

The server maintains `room_reads(user_id, room_id, last_id)`. The room list shows a numeric badge when a joined room has messages newer than your marker. The browser tab title is prefixed with the total, for example `(3) IPNexus`. Opening a room and receiving messages while the tab is visible marks it read after a short debounce; messages that arrive while the tab is hidden stay unread until you return.

Read markers are per account, not per tab, and survive logout and a different browser.

### Room announcements

A room can carry a topic/announcement of up to 200 characters. The room creator and the activated supreme administrator can edit it from the room information panel. The server strips control characters and broadcasts a `roominfo` SSE event, so every member sees the new text without reloading.

---

## Preferences, shortcuts, and chat export

Open **Preferences** from the bottom of the left sidebar. All preferences are local to the browser profile:

| Preference | Default | Behavior |
| --- | --- | --- |
| Notification sound | On | A short Web Audio ping for incoming messages in the open room. The audio context is created on the first pointer interaction, as browsers require. |
| Browser notifications | Off | Requests Notification permission only when you enable it. Notifications are shown only while the tab is hidden or unfocused. |
| Compact mode | Off | Reduces message padding and avatar size to fit more history on screen. |
| Auto-scroll | On | New messages scroll into view only when enabled. Turning it off lets you read older messages without being pulled down. |

Keyboard shortcuts:

| Shortcut | Action |
| --- | --- |
| `Ctrl/Cmd+K` | Open search |
| `Ctrl/Cmd+Alt+N` | Create a room |
| `Ctrl/Cmd+Alt+J` | Focus the join-room form |
| `Ctrl/Cmd+B` | Open the toolbox |
| `/` | Focus the message composer (when not already typing) |
| `Alt+↑` / `Alt+↓` | Cycle through joined rooms |
| `Enter` | Send; `Shift+Enter` inserts a newline |
| `Esc` | Close the open dialog |

**Export chat** downloads the room's default history window — up to 200 recent messages — as a UTF-8 text file named `IPNexus-chat-<room-number>.txt`. It contains timestamps, display names, message text, and attachment names/sizes/SHA-256. It is a client-side export of what your account is allowed to read; it is not a server-side full-archive dump. To capture a specific older region, open a search hit first and export after the context window loads.

---

## Integrated network toolbox

The toolbox is a client-side and server-side diagnostics panel, not a mock. Open it with `Ctrl/Cmd+B`.

| Tool | What it does |
| --- | --- |
| Link telemetry | Samples `GET /api/tool/ping` repeatedly and draws latency bars: average, minimum, maximum, and a quality label. Shows current origin, client IP, server port and HTTP mode, online sessions, uptime, key generation, and discovered LAN endpoints. |
| IP:port check | Verifies a **private, loopback, or link-local** TCP endpoint only. Public addresses are refused by design, so the tool cannot be used as an internet port scanner. |
| Bandwidth test | Streams 4/16/64 MiB to and from `/api/tool/speedtest` without writing a file and without creating a chat message. Reports throughput and duration. |
| Access QR | Builds a QR code for the current LAN URL (pure-Python QR encoder rendered as SVG) and offers a URL selector, copy, and open actions. |
| Encode / hash | Base64 encode/decode, URL encode/decode, and SHA-256 in the browser. Nothing is sent to the server. |
| Random password | Cryptographically random password from `crypto.getRandomValues`, length 8–64, optional symbols. |
| Server statistics | Counts of users, rooms, messages, files, online sessions, uptime, disk usage of uploads, and the active key generation. |
| Quick actions | Jump to file send, LAN discovery, the key vault, preferences, and the security panel. |

The speed test is intentionally streamed and discarded; it measures the same HTTP path that chat and file transfer use. It does not promise a particular number. Your link, Wi-Fi, and server disk determine the result.

---

## Encryption at rest and automatic key rotation

IPNexus 1.1.0 uses a dedicated field-encryption layer for message text. The design is deliberately modest and auditable with the standard library:

- **Cipher construction:** HKDF-SHA256 derives a per-message encryption key and MAC key. The plaintext is XORed with an HMAC-SHA256 counter-mode keystream. A 32-byte HMAC-SHA256 tag over `prefix || nonce || ciphertext` provides Encrypt-then-MAC integrity.
- **Envelope:** `enc:v1:<key_id>:<nonce_b64>:<tag_b64>:<cipher_b64>` in SQLite. The plaintext never appears in the database for new messages.
- **Vault:** `keys/vault.json` stores a random 32-byte master key and the data keys, each data key wrapped (encrypted) with the master. The file is written atomically and with mode `0600` where the OS supports it.
- **Rotation:** a new random data key and a new random master key are generated. The key generation number increases. Old keys are retained only while at least one stored message still references them, so old history remains decryptable. Orphaned keys are discarded.
- **Schedule:** automatic rotation every 180–420 seconds, chosen at random each cycle.
- **File watcher:** a lightweight watcher samples project file metadata every 0.7 seconds. A read, copy/open (which changes access metadata), modification, addition, or removal of a project file triggers rotation after a 4-second burst cooldown. Internal server reads use `read_guarded()` so the server does not rotate itself in a loop. The sentinel-atime trick is used on POSIX; Windows relies on native last-access metadata.
- **Manual rotation:** the activated supreme administrator can rotate from the security panel. A non-owner receives `403 supreme`. Every rotation broadcasts a `security` SSE event with the new generation.
- **Smoke coverage:** the 79-check test confirms ciphertext at rest, key IDs, decryption after rotation, manual rotation permissions, SSE broadcast, and an external `README.md` read causing a new generation.
- **Scope:** message text is encrypted at rest. Filenames, sizes, timestamps, usernames, room names, topics, sessions, and uploaded file bytes are not encrypted at rest. Transport remains HTTP unless you configure TLS. This is not end-to-end encryption: the running server must decrypt messages to display them.
- **Loss behavior:** if `keys/vault.json` is lost or deleted while the server is stopped, new keys are generated and old ciphertext cannot be recovered. Back it up with `data/`.

The gold owner key (`keys/supreme.key`) is separate and does **not** rotate automatically; rotating it would invalidate the owner's offline copy. The vault and the supreme key solve different problems.

---

## Supreme administrator and the key file

IPNexus deliberately separates **account identity** from **supreme authority**.

- The owner account is created during first-run setup.
- The file `keys/supreme.key` is generated at that moment and shown once.
- The server stores only `SHA-256(key)` in its database. A copied database does not reveal the key.
- To activate supreme powers, the owner imports the key file (file picker or paste). Activation lasts **8 hours** per import and can be locked immediately.
- Without the key, knowing the owner username, password, and phone number is not enough. There is no environment variable, command-line switch, console command, or API bypass.
- The key file is portable. It is not tied to a computer; it is tied to the owner account on that server installation.
- Keep an offline backup. If the key file is lost and no backup exists, supreme powers cannot be restored.
- The owner is immune to kick and mute. Server-side checks reject any attempt to moderate the owner.
- The owner has an exclusive gold avatar frame in the UI.

The key is a bearer secret. Anyone who obtains it and can log in as the owner can activate supreme powers. Protect it like a private key.

---

## Security model and limits

### Implemented protections

- Passwords: PBKDF2-HMAC-SHA256 with a random salt and a high iteration count.
- Session cookies: random 32-byte tokens, stored as SHA-256 hashes, `HttpOnly`, `SameSite=Lax`, 30-day expiry; `Secure` is added when TLS is enabled.
- Login failures and room join attempts are rate-limited per IP.
- Room passwords: PBKDF2 hashes, never returned after creation.
- Message text at rest: HMAC-SHA256 CTR + Encrypt-then-MAC with random per-message nonces and key IDs; data keys wrapped in `keys/vault.json`.
- Scheduled and file-access-triggered key rotation; old keys are retained only while still referenced by stored ciphertext.
- Supreme key: only a SHA-256 hash is stored on disk; activation requires the original file.
- Owner immunity is enforced in the API, not only hidden in the UI.
- Kicks create a per-room ban that survives new logins.
- File uploads require room membership, stream to a `.part` file with a 64 MiB disk reserve, are fsynced, atomically renamed, and hashed with SHA-256.
- Static file paths are resolved under `web/`; traversal outside the web root is rejected.
- Setup is gated by a one-time code and is disabled after the owner exists.
- Security headers are sent by the server (CSP, `X-Content-Type-Options`, `Referrer-Policy`).

### Important limitations

- **HTTP is plaintext by default.** Usernames, passwords, messages, cookies, and file bytes can be read by anyone who can sniff the network path. Use only on a trusted LAN. For internet exposure, terminate TLS with a reverse proxy or start the server with `--cert` and `--key`.
- There is **no end-to-end encryption**. The running server decrypts messages to display them, and the vault master key is on the same host. At-rest encryption protects stolen database files that do not include `keys/vault.json`; it does not protect a compromised running host.
- Uploaded file bodies, filenames, room names, topics, usernames, and metadata are **not** encrypted at rest. Use full-disk encryption for those.
- There is **no NAT traversal and no automatic public tunnel**. A server behind CGNAT is not reachable from the internet without a relay you control. The optional quick tunnel is opened manually by the supreme administrator and is never started by a normal account.
- Phone numbers are self-asserted; there is no SMS verification.
- There is no email/password recovery. The supreme administrator can reset a room password, but not a user's account password. A user who forgets their password cannot recover the account by design.
- The owner cannot be kicked or muted, but the owner's account can still be attacked through stolen credentials. The key file only gates supreme powers; it does not replace a strong password.
- SQLite and the web server are not hardened for hostile public exposure. Put a reverse proxy, TLS, and network controls in front if the server is public.
- The LAN discovery broadcast is visible to the local subnet. Do not enable it on untrusted networks if you do not want the service to be discoverable.

See [docs/SECURITY.md](docs/SECURITY.md) for the threat model and deployment checklist.

---

## Data, backup, and upgrade

Runtime files are created next to `server.py` by default:

```
data/
  ipnexus.db          SQLite database (accounts, rooms, messages, sessions, bans, mutes, file metadata)
  ipnexus.db-wal      SQLite write-ahead log (may exist while running)
  ipnexus.db-shm      SQLite shared-memory file (may exist while running)
  uploads/            Uploaded file bodies, stored under random names
  setup_code.txt      First-run setup code; deleted after setup
  access.log          HTTP access log
  security.log        Rotation and watcher events (generation, reason)
  server.log          Only when started by a launcher that redirects output
keys/
  supreme.key         Owner key file (plaintext bearer secret)
  vault.json          Master key + wrapped data keys for at-rest message encryption
web/
  index.html, app.js, styles.css, future.css
```

Back up the whole `data/` folder and both files under `keys/` while the server is stopped. The database without `vault.json` cannot decrypt message text; the database without `supreme.key` is fine for normal users but the owner loses supreme activation. Do not publish `data/`, `keys/`, `setup_code.txt`, `security.log`, or access logs to a repository.

Upgrade by replacing `server.py`, `web/`, the launchers, and the docs while keeping `data/` and `keys/`. Database migrations are applied automatically at startup. Stop the server before copying the database. A copy of both `ipnexus.db` and `vault.json` made while running may be inconsistent; stop the server or use SQLite's online backup.

---

## Network and firewall notes

### LAN

1. Start the server. It listens on `0.0.0.0:<port>` (default `8765`).
2. Find the LAN IPv4 address of the host:
   - Windows: `ipconfig`
   - Linux: `ip addr` or `hostname -I`
   - macOS: `ifconfig` or `ipconfig getifaddr en0`
   - Termux: `ifconfig` or `ip addr`
3. From another device on the same Wi-Fi/LAN, open `http://<LAN-IP>:8765`.
4. Allow inbound TCP 8765 (or your chosen port) through the host firewall.
5. For LAN discovery, allow inbound/outbound UDP 39001 on the same subnet.

The server does not open a public address by itself. LAN access works as soon as the server starts. For access across networks, either use your own port forward, VPS, VPN, or reverse proxy, or let the supreme administrator open the optional Cloudflare quick tunnel described below.

### Internet

To chat across networks you need one of:

- the optional quick tunnel in this repository,
- a server with a public IPv4/IPv6 address,
- a VPS,
- a router port-forward you control,
- a reverse proxy or VPN you control.

The quick tunnel terminates TLS at Cloudflare and forwards to your local server. Any other public exposure should use HTTPS/TLS. Do not expose a plain HTTP password prompt to the internet.

### Optional public tunnel (supreme administrator only)

IPNexus stays LAN-only until the **supreme administrator** opens the tunnel. The server never starts it automatically, and there is **no command-line start**. The start and stop endpoints require the owner account **and** an active session that has imported `keys/supreme.key`; every other account receives `403`.

1. Install the `cloudflared` binary on the **server host**:
   - Windows: `winget install --id Cloudflare.cloudflared`
   - macOS: `brew install cloudflared`
   - Linux: use the `.deb`/`.rpm` or the static binary from the official download page
   - Termux: `pkg install cloudflared` if your mirror provides it; otherwise run the tunnel on a computer
   - iOS/iSH: there is no supported cloudflared binary; use Safari on the iPhone as a client of a tunnel running on a computer
   - Local option: put `cloudflared` (or `cloudflared.exe`) in the project `tools/` directory, or set `CLOUDFLARED` to its path
2. Sign in to IPNexus with the owner account and import the key file in the **Supreme** panel.
3. Open the same panel and press **Open public tunnel**. The server launches cloudflared and waits for the random address.
4. The address appears in the Supreme panel, in the top banner, on the sign-in and setup pages, and in `data/tunnel.json`. It looks like `https://quiet-river-1234.trycloudflare.com`. Every visitor and every logged-in user sees the same published address within five seconds; the UI never hides it behind the owner account while the tunnel is active. This project-wide publication rule is the 1.1.0 behavior; the address is intentionally not treated as a secret inside the project.
5. When the tunnel is off, every screen shows **Public tunnel: not open / LAN only**. Press **Close public tunnel** in the panel, lock supreme powers, log out, or stop the server. Any of these actions closes the tunnel and removes the address; LAN access continues.

Hard limits:

- A normal user, even a room creator, cannot start or stop the tunnel. The UI hides the controls and the API re-checks the session on every request.
- The tunnel closes automatically when the last session with active supreme powers disappears, when the 8-hour activation expires, or when the server exits.
- The random address changes on every start and is valid only while the tunnel runs.
- The active address is intentionally public **inside the project**: it is shown to every visitor and user, including people who have not signed in. The project does not pretend the address is secret while the tunnel is open.
- Anyone who has the address can reach the login page, but authentication, rate limits, setup gating, and supreme-key checks still apply.
- A quick tunnel is intended for personal, temporary access. For an always-on public service, use a named Cloudflare tunnel or your own reverse proxy with a stable hostname, TLS, backups, and monitoring.
- Close the tunnel when you no longer need it; while it is open, the public address is exposed by design.

Diagnostics and local emergency stop:

```sh
python tunnel.py --status
python tunnel.py --stop
```

`--stop` only closes the tunnel; it cannot open one. Direct starting from the CLI is refused by design.

### iPhone / iPad

- Use **Safari**, not an embedded browser inside another app.
- The iPhone must be on the **same Wi-Fi** as the server.
- iOS asks for **Local Network** permission. Allow it for Safari (or the browser you use) in **Settings > Privacy & Security > Local Network**.
- Turn off VPN, iCloud Private Relay, HTTP proxies, and content blockers that force traffic off the LAN.
- Some routers enable **AP isolation / client isolation**. Disable it for the guest/client network, or use a network where clients can reach each other.
- If the LAN IP changes, use the new address printed by the server.

---

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `python` is not recognized | Reinstall Python with **Add python.exe to PATH**, or use `py -3` on Windows. |
| `Address already in use` | Another instance is running. Stop it or choose `--port 8800`. |
| Browser cannot connect from another device | Confirm the server is running, the LAN IP is correct, both devices are on the same network, and TCP 8765 is allowed inbound. |
| iPhone cannot open the LAN URL | Use Safari, allow Local Network, disable VPN/Private Relay/proxy, check AP isolation, and verify the server is still running. |
| Setup page does not appear | Open `http://127.0.0.1:<port>/` on the server itself; inspect `data/access.log`; check `data/setup_code.txt`. |
| Setup code rejected | The code is single-use and changes only on a fresh install. Copy it exactly from `data/setup_code.txt`. |
| Supreme import rejected | Use the original `keys/supreme.key` generated for this server and log in as the owner account. |
| "Supreme not active" banner | Import the key file; activation expires after 8 hours. |
| Message does not arrive | Check the connection badge; SSE reconnects automatically after a network interruption. Confirm the account is still a member and not muted. |
| Kicked user cannot rejoin | That is intentional: a kick creates a ban. The supreme administrator can unban from the moderation panel. |
| Room number is masked | You are not a member of that private room. Join with the number and password, or ask the room creator. |
| Time or session seems wrong | Ensure the host clock is correct. Sessions and supremes use server time. |

More detail: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

---

## Project layout

```
IPNexus/
  server.py                 Python HTTP/SSE/SQLite server (standard library only)
  web/
    index.html              Single-page UI
    app.js                  Client state, API calls, SSE, search, files, toolbox
    styles.css              Base dark glass theme and responsive layout
    future.css              Future-tech layer and new feature styling
  keys/vault.json          Runtime encryption vault (not committed)
  start-windows.bat         Windows launcher (ASCII, CRLF)
  start.sh                  Linux/macOS launcher
  termux-start.sh           Android Termux launcher
  ish-start.sh              iOS iSH launcher
  tunnel.py                 Tunnel manager: status/emergency stop only; start is supreme-only via API
  tunnel-windows.bat        Windows wrapper for tunnel.py diagnostics
  tunnel.sh                 Linux/macOS/Termux wrapper for tunnel.py diagnostics
  tests/
    smoke_test.py           Isolated end-to-end smoke test (exactly 79 checks)
  docs/
    MANUAL.md               Complete user manual
    PLATFORMS.md            Every platform's commands
    SECURITY.md             Threat model and deployment checklist
    TROUBLESHOOTING.md      Diagnostic guide
    API.md                  HTTP API reference
    images/architecture.svg Architecture diagram
    screenshots/            Product screenshots
  README.md
  LICENSE
```

Private runtime folders (`data/`, `keys/`) are intentionally ignored by Git. Never commit the supreme key, the setup code, the database, or access logs.

---

## Documentation

- [Complete manual](docs/MANUAL.md)
- [Platform commands](docs/PLATFORMS.md)
- [Security and deployment](docs/SECURITY.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [HTTP API](docs/API.md)

---

## License

MIT. See [LICENSE](LICENSE).

IPNexus is a self-hosted tool. You are responsible for the server, the network, the data, and the people you invite to it.
