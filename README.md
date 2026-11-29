# IPNexus

**A self-hosted, IP:port chat server with a browser UI for local networks and private deployments.**

IPNexus lets two or more devices talk to each other through a server you control. Start one Python process, open the web UI from any device, create a room, and share the address. No cloud account, no external database, no third-party JavaScript, and no build step are required.

The server is intentionally small: Python 3.9+ standard library only, one SQLite database, HTTP + Server-Sent Events (SSE), and a static single-page frontend. It runs on Windows, Linux, macOS, Android (Termux), and iOS (iSH). The browser client runs on any modern desktop or mobile browser.

> **Private-network first.** IPNexus does **not** create or enable a public tunnel. LAN chatting works out of the box. Chatting across the internet requires a server that is genuinely reachable (public IP / VPS / port forwarding / your own reverse proxy). There is no NAT traversal.

---

## Contents

- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Platform support](#platform-support)
- [Testing](#testing)
- [Room access rules](#room-access-rules)
- [Supreme administrator and the key file](#supreme-administrator-and-the-key-file)
- [Security model and limits](#security-model-and-limits)
- [Data, backup, and upgrade](#data-backup-and-upgrade)
- [Network and firewall notes](#network-and-firewall-notes)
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
| Real-time presence | Online state, multiple browser windows, join/leave, kick, mute, and message events are delivered over SSE. |
| Supreme administrator | A file-gated owner account. The owner has a gold avatar frame and is immune to kick/mute. The owner can enter locked rooms without the room password when supreme authority is active. |
| Moderation | The activated supreme administrator can kick a user from any room (which also bans that user from re-entering) and mute a user temporarily or permanently. |
| No external assets | The frontend ships with its own CSS and JavaScript. It does not load CDN scripts, fonts, or trackers. |

### What it is not

- It is not an end-to-end encrypted messenger. Messages are readable by the server process and by anyone who can intercept plain HTTP.
- It is not a public federation or a peer-to-peer overlay. Devices connect to one server.
- It is not a replacement for a hardened public chat service. If you expose it to the internet, put it behind TLS and a reverse proxy you trust.
- It does not send SMS and cannot verify that a phone number belongs to the person who entered it.

---

## Screenshots

| Sign in | Public lobby and rooms |
| --- | --- |
| ![Sign-in screen](docs/screenshots/01-sign-in.png) | ![Lobby and room list](docs/screenshots/02-lobby.png) |

| Supreme authority activated | Member moderation |
| --- | --- |
| ![Supreme authority panel](docs/screenshots/03-supreme-key.png) | ![Member management dialog](docs/screenshots/04-member-management.png) |

| Mobile chat layout |
| --- |
| ![Mobile layout](docs/screenshots/05-mobile-chat.png) |

The screenshots are captured from the running application. Labels inside the product UI are currently Chinese; this README and all documentation are written in English.

---

## Architecture

![IPNexus architecture](docs/images/architecture.svg)

- The browser loads a static page from the Python server.
- `POST /api/login` creates a 30-day HttpOnly session cookie.
- The browser opens `GET /api/events?room=<id>` as an SSE stream. The server keeps one queue per browser connection and fans out room events.
- Messages are stored in SQLite (`messages`) and broadcast to connected members.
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

## Testing

The repository includes an isolated end-to-end smoke test. It starts its own server on a random localhost port, uses a temporary data directory, and never touches `data/`, `keys/`, or the instance you are running.

```sh
python tests/smoke_test.py
# or
python3 tests/smoke_test.py
```

It verifies 48 checks: setup-code gating, owner creation, key generation, registration, login failures, the public lobby, SSE delivery, message latency, private-room number + password rules, supreme key activation, password bypass, mute, kick, ban, unban, owner immunity, and membership persistence after logout/login.

Expected final line:

```text
RESULT  passed=48 failed=0  port=<random>
```

On a normal local machine the message POST and SSE delivery medians are a few milliseconds. The smoke test fails if the POST median or SSE median exceeds 500 ms, or any SSE delivery exceeds 2000 ms. These thresholds are deliberately generous for slow phones and CI machines.

Additional checks:

```sh
python -m py_compile server.py
node --check web/app.js
curl -s http://127.0.0.1:8765/api/meta
```

The last command should return JSON containing `"app": "IPNexus"` and `"version": "1.0.0"`.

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
- Supreme key: only a SHA-256 hash is stored on disk; activation requires the original file.
- Owner immunity is enforced in the API, not only hidden in the UI.
- Kicks create a per-room ban that survives new logins.
- Static file paths are resolved under `web/`; traversal outside the web root is rejected.
- Setup is gated by a one-time code and is disabled after the owner exists.
- Security headers are sent by the server (CSP, `X-Content-Type-Options`, `Referrer-Policy`).

### Important limitations

- **HTTP is plaintext by default.** Usernames, passwords, messages, and cookies can be read by anyone who can sniff the network path. Use only on a trusted LAN. For internet exposure, terminate TLS with a reverse proxy or start the server with `--cert` and `--key`.
- There is **no end-to-end encryption**. The server operator can read messages.
- There is **no NAT traversal and no public tunnel**. A server behind CGNAT is not reachable from the internet without a relay you control.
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
  ipnexus.db          SQLite database (accounts, rooms, messages, sessions, bans, mutes)
  ipnexus.db-wal      SQLite write-ahead log (may exist while running)
  ipnexus.db-shm      SQLite shared-memory file (may exist while running)
  setup_code.txt      First-run setup code; deleted after setup
  access.log          HTTP access log
  server.log          Only when started by a launcher that redirects output
keys/
  supreme.key         Owner key file (plaintext bearer secret)
web/
  index.html, app.js, styles.css
```

Back up the whole `data/` folder and `keys/supreme.key` while the server is stopped. Do not publish `data/`, `keys/`, `setup_code.txt`, or access logs to a repository.

Upgrade by replacing `server.py` and `web/` while keeping `data/` and `keys/`. Database migrations are applied automatically at startup. Stop the server before copying the database.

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

The server does not choose a public address and does not open a tunnel. If you see a `trycloudflare.com` or similar URL anywhere, it is not from this project.

### Internet

To chat across networks you need one of:

- a server with a public IPv4/IPv6 address,
- a VPS,
- a router port-forward you control,
- a reverse proxy or VPN you control.

Use HTTPS/TLS in that case. Do not expose a plain HTTP password prompt to the internet.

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
    app.js                  Client state, API calls, SSE, dialogs
    styles.css              Dark glass theme and responsive layout
  start-windows.bat         Windows launcher (ASCII, CRLF)
  start.sh                  Linux/macOS launcher
  termux-start.sh           Android Termux launcher
  ish-start.sh              iOS iSH launcher
  tests/
    smoke_test.py           Isolated end-to-end smoke test (48 checks)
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
