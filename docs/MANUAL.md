# IPNexus User Manual

This is the complete operating manual for IPNexus 1.1.0. It assumes no prior knowledge of Python, SQLite, HTTP, or networking. Commands for each operating system are in [PLATFORMS.md](PLATFORMS.md).

All documentation is in English. The product interface is a single-page web application; buttons are described by function, position, and effect rather than by a specific translation.

---

## Table of contents

1. [What IPNexus is](#1-what-ipnexus-is)
2. [Key concepts](#2-key-concepts)
3. [Requirements](#3-requirements)
4. [First run and owner creation](#4-first-run-and-owner-creation)
5. [Daily startup](#5-daily-startup)
6. [Accounts](#6-accounts)
7. [The public lobby](#7-the-public-lobby)
8. [Private rooms](#8-private-rooms)
9. [Chatting](#9-chatting)
10. [Presence and multiple windows](#10-presence-and-multiple-windows)
11. [Supreme authority](#11-supreme-authority)
12. [Moderation](#12-moderation)
13. [LAN discovery](#13-lan-discovery)
14. [Phone and tablet access](#14-phone-and-tablet-access)
15. [Network planning](#15-network-planning)
16. [TLS and reverse proxies](#16-tls-and-reverse-proxies)
17. [Data, backup, restore, and migration](#17-data-backup-restore-and-migration)
18. [Security and privacy](#18-security-and-privacy)
19. [Troubleshooting](#19-troubleshooting)
20. [Limits and design decisions](#20-limits-and-design-decisions)
21. [Glossary](#21-glossary)
22. [Testing and verification](#22-testing-and-verification)
23. [Files and large transfers](#23-files-and-large-transfers)
24. [Search, unread state, topics, preferences, and export](#24-search-unread-state-topics-preferences-and-export)
25. [Integrated network toolbox](#25-integrated-network-toolbox)
26. [Encryption at rest and key rotation](#26-encryption-at-rest-and-key-rotation)
27. [Optional public tunnel](#27-optional-public-tunnel)

---

## 1. What IPNexus is

IPNexus is a chat server you run yourself. A browser talks to the server over an address and a port, for example:

```text
http://192.168.1.20:8765
```

The server stores accounts, rooms, messages, bans, and mutes in a local SQLite database. It pushes new messages and presence changes to connected browsers with Server-Sent Events (SSE). There is no cloud service in the middle.

The project is designed around three ideas:

1. **A real IP:port server.** The address is not a metaphor; the server listens on a TCP port and serves the UI and API from it.
2. **Private by default.** It works on a LAN without a public tunnel. It never creates a public ingress automatically; the optional tunnel can be opened only by the activated supreme administrator from the web UI.
3. **A file-gated owner.** The owner account is not automatically all-powerful. Supreme authority requires a key file that is shown once and stored only as a hash.

---

## 2. Key concepts

| Term | Meaning |
| --- | --- |
| Server | The Python process started by `server.py`. It owns the port and the database. |
| Client | A browser tab or window that loads the UI from the server. |
| Account | A username + password. A phone number can be added as a second login identifier. |
| Display name | The name shown in rooms and member lists. It can be changed without changing the username. |
| Public lobby | Room `000000`. Everyone can join. It is created automatically. |
| Private room | A room with a 6-digit number and an 8-character password. Both are needed to join. |
| Membership | The server's record that an account belongs to a room. It is stored per account and survives logout/login. |
| Ban | A per-room block created by a kick. The user cannot rejoin until a supreme administrator unbans them. |
| Mute | A per-room restriction that prevents sending messages until a timestamp, or permanently. |
| Supreme key | `keys/supreme.key`. A portable bearer file that activates owner-only powers for 8 hours. |
| Setup code | A one-time code in `data/setup_code.txt` used only to create the first owner. |
| SSE | Server-Sent Events. A one-way HTTP stream the browser keeps open so the server can push events immediately. |

---

## 3. Requirements

### 3.1 Server

- Python 3.9 or newer.
- About 20 MB of free disk space for the code and a small database; messages and logs grow over time.
- A TCP port, default `8765`, that clients can reach.
- For LAN discovery, UDP port `39001` on the same subnet.
- No `pip install`, no Node.js, no database server, no compiler.

### 3.2 Client

A modern browser:

- Chrome, Edge, Firefox, Safari, or a Chromium-based browser.
- JavaScript enabled.
- Cookies enabled for the server address (the session cookie is required).
- On iOS, use Safari and grant Local Network permission.

### 3.3 Network

- LAN: all devices on the same Wi-Fi or wired network.
- Internet: a genuinely reachable server address. IPNexus does not perform NAT traversal; the optional Cloudflare quick tunnel can be opened only by the activated supreme administrator from the Supreme panel.

---

## 4. First run and owner creation

### 4.1 Start the server

Follow [PLATFORMS.md](PLATFORMS.md) for your OS. The first start creates:

```text
data/ipnexus.db
data/setup_code.txt
keys/          (empty until the owner is created)
```

The console prints a local URL and one or more LAN URLs. Open the local URL on the server machine:

```text
http://127.0.0.1:8765
```

### 4.2 Enter the setup code

The first page asks for a setup code. Open `data/setup_code.txt` in a text editor and copy the code exactly. The file contains a line similar to:

```text
IPNexus first-run setup code: ABCD-EFGH
```

The code is case-insensitive and is deleted after a successful setup. It is not the supreme key.

### 4.3 Create the owner

Fill in:

- **Owner username** — the permanent login name.
- **Display name** — can be changed later.
- **Password** — at least 6 characters; use a long, unique password.
- **Phone** — optional. It is an alternate login identifier, not an SMS verification.

On success, the server:

1. creates the owner account,
2. writes `keys/supreme.key`,
3. displays the key content once,
4. deletes the setup code,
5. marks setup as complete.

**Save the key file before closing the page.** Use the download button or copy the text into an offline file. The server stores only a SHA-256 hash and cannot show the key again.

### 4.4 Understand the two states

| State | Account exists | Key imported | Gold frame | Bypass locked rooms | Kick/mute |
| --- | --- | --- | --- | --- | --- |
| Owner, key not active | Yes | No | Yes (owner identity) | No | No |
| Owner, key active | Yes | Yes | Yes | Yes | Yes |
| Normal user | Yes | No | No | No | No |

The owner account is identified by the gold frame even when supreme authority is not active. The frame does not grant powers by itself.

### 4.5 If you lose the key

If the key file is lost and no copy exists:

- supreme powers cannot be activated again on that installation,
- the owner account still works as a normal account,
- room locks can no longer be bypassed by the owner,
- kicking, muting, and unbanning are unavailable.

There is no recovery API and no hidden master password. This is intentional.

---

## 5. Daily startup

1. Start `server.py` (or the launcher for your platform).
2. Wait for the console to print the URL and port.
3. Open `http://127.0.0.1:8765` on the server, or `http://<LAN-IP>:8765` from another device.
4. Log in.
5. If you need supreme powers, import `keys/supreme.key`; activation lasts 8 hours.

The database and memberships persist between starts. Messages persist. Sessions last up to 30 days unless the password is changed, the user logs out, or the session expires.

To stop the server, press `Ctrl+C` in its console or close the console window. Stop it before copying the database files.

---

## 6. Accounts

### 6.1 Registration

Open the register tab and provide:

- **Username** — 3-20 characters, letters, digits, underscore. Unique, case-insensitive.
- **Display name** — up to 24 characters, shown in the UI.
- **Password** — 6-128 characters.
- **Phone** — optional, up to 24 characters. Only one account can use a given phone.

There is no email field, no captcha, and no SMS. The server is intended for a known group of people, not anonymous public signup at internet scale.

### 6.2 Login

You can log in with either the username or the attached phone number, plus the password.

A successful login creates a new 30-day session. Logging in on another device does not log out the first device. Logging out deletes only the current session; it does not remove you from rooms.

### 6.3 Display name

Open **Account settings** (the account button at the bottom of the left sidebar) and edit the display name. The change is visible the next time member lists and messages are rendered. The username cannot be changed.

### 6.4 Phone number

The phone number is a login alias. It is stored in the database and shown masked in your own account settings. It is not verified by SMS. Anyone who knows the phone number and password can log in; treat it as public if you share it.

### 6.5 Password change

Account settings contains a password change form. It requires the current password. After a successful change, all other sessions for that account are invalidated. Room memberships are retained.

### 6.6 Logout

Logout deletes the current session cookie and closes that browser's presence. Other sessions stay logged in. You remain a member of your rooms.

---

## 7. The public lobby

Room `000000` is created automatically and is visible to every logged-in account. It is intended for introductions and general chat.

- Anyone can join.
- There is no room password.
- Messages are visible to members of the lobby.
- The lobby cannot be deleted through the UI.
- The lobby's number is always shown, because it is public.

Messages sent to the lobby are stored in the same database and broadcast to every connected lobby member.

---

## 8. Private rooms

### 8.1 Create a room

Open **Create room** (plus button next to the room list). Provide a room name of 1-30 characters. The server generates:

- a random **6-digit room number**,
- a random **8-character room password**.

Both are shown once in a credentials dialog. Download or copy them immediately. The plaintext password is not stored; only a salted hash is kept. If you lose it, reset it as the room creator.

Rules:

- Each account can create up to 10 rooms.
- The creator is automatically a member.
- The room is private by default (`is_public = false`).
- The room number is unique. The password is not reused deliberately.

### 8.2 Join a room

Open **Join room** and enter:

- the 6-digit number,
- the password.

Both are required for a private room. A wrong number and a wrong password produce the same generic error, so an attacker cannot easily enumerate valid room numbers.

If you are already a member, the password is not required again. Membership is per account, not per browser session.

The supreme administrator with active key can join a locked room without the password; the UI reports that the room was entered with the supreme bypass.

### 8.3 Room number visibility

| Viewer | Number visible? |
| --- | --- |
| Member of the room | Yes |
| Room creator | Yes |
| Supreme administrator with active key | Yes |
| Other logged-in users | No, shown as `••••••` |
| Logged-out visitor | No |

The room name, member count, and online count may still be visible. Do not use a sensitive room name.

### 8.4 Room membership

Membership is stored as `(user_id, room_id)`. It survives:

- logout and login,
- new browser sessions,
- server restarts,
- password changes,
- opening a second tab.

It is removed when:

- you leave the room,
- the supreme administrator kicks you (which also creates a ban),
- the room is deleted by some external database operation.

### 8.5 Leave a room

Open the room information panel and choose **Leave room**. Your membership is deleted. To return, you need the room number and password again. The owner cannot be kicked or muted, but the owner can leave voluntarily.

### 8.6 Reset a room password

The room creator or an activated supreme administrator can reset the password from the room information panel. The server generates a new 8-character password and returns it once. Existing members remain members; people who have not joined need the new password. The old password immediately stops working.

### 8.7 Room information

The room information panel shows:

- room number (if permitted),
- name,
- member count,
- online count,
- creation time,
- creator display name,
- password reset and leave actions where allowed.

---

## 9. Chatting

### 9.1 Sending a message

Type in the composer at the bottom and press `Enter` to send. `Shift+Enter` inserts a newline. The send button does the same thing as `Enter`.

Limits:

- 2000 characters per message,
- 12 messages per 10 seconds per account per room (server-side rate limit),
- messages are stored as plain text (HTML is escaped by the client; it is not rendered as markup).

### 9.2 Receiving messages

The browser opens an SSE stream for the selected room. New messages arrive as events:

```text
event: message
data: {"message": {...}}
```

The client de-duplicates by message id. If the stream drops, the browser reconnects automatically and reloads recent messages. A connection badge shows the current state.

### 9.3 History

When you open a room, the server returns the most recent 200 messages. Reconnection with an `after` cursor requests messages newer than the last seen id, up to 500 at a time. Older regions can be reached through room search and its context jump (chapter 24); search scans the newest 4,000 messages. There is no continuous infinite-scroll loader; the search window and `around` query are the supported way to inspect older messages.

Message text is encrypted at rest; the API decrypts it for room members transparently. See chapter 26 for the encryption and rotation model.

### 9.4 Muted state

If you are muted in a room:

- the server rejects message sends with a `mute` error,
- the composer shows a muted notice,
- the notice includes the expiry time when the mute is temporary,
- a permanent mute has no expiry until the supreme administrator unmutes you.

### 9.5 Message format

Messages are plain text. The UI renders them with `textContent`, not HTML. Line breaks are preserved. Links are not auto-clicked.

---

## 10. Presence and multiple windows

Presence is tracked per SSE connection, not merely per account.

- Opening two tabs for the same account shows the account online with `2 windows`.
- Closing one tab keeps the account online through the other.
- Opening the same account on a phone and a computer counts as two sessions.
- Logout removes only that connection's presence.
- Kicking a user removes all of that user's presence in that room.

The member list shows:

- display name,
- username in management dialogs,
- online/offline state,
- number of windows when greater than one,
- muted state and remaining time,
- the owner's gold frame.

Presence is not a guarantee of delivery. A client that is online but has a broken network may miss an event until SSE reconnects.

---

## 11. Supreme authority

### 11.1 What the key changes

When the owner imports the key:

- supreme powers are active for 8 hours,
- the owner can enter any locked room without the password,
- the owner can kick and mute users in any room,
- the owner can view and clear moderation records,
- the UI shows an active status and the remaining time.

When the key is not imported or has expired:

- the owner is still the owner and still has the gold frame,
- the owner cannot bypass room locks,
- kick, mute, unban, and moderation APIs return `403 supreme`,
- the UI shows a warning banner.

### 11.2 Importing the key

1. Log in as the owner.
2. Open the supreme panel (warning banner or account area).
3. Choose the key file `keys/supreme.key`, or paste its text.
4. Press **Import and activate**.

The server compares the SHA-256 of the submitted content with the stored hash using a constant-time comparison. A mismatch activates nothing.

The key file is portable across machines for the same server installation, but it is bound to the owner account. Copying it to a different IPNexus installation with a different owner key does not work.

### 11.3 Expiry and locking

- Each activation is valid for **8 hours** from import.
- Importing again resets the 8-hour window.
- **Lock now** clears the activation immediately.
- Restarting the server does not extend the window; the timestamp is stored in the session row.
- Logging out or changing the password removes the session and its activation.

### 11.4 Key storage

The server keeps:

- `keys/supreme.key` — the plaintext bearer file,
- `SHA-256(key)` in the `settings` table.

The key is not stored in the user table in plaintext. The database alone is not enough to reconstruct the key. However, anyone with read access to `keys/supreme.key` can activate supreme powers if they can log in as the owner. Protect the file.

### 11.5 Owner immunity

The API checks the target account before any moderation action:

- kick the owner → `403 owner_immune`,
- mute the owner → `403 owner_immune`,
- self-kick or self-mute → rejected,
- normal users calling moderation APIs → `403 supreme`.

The UI hides moderation buttons for the owner and for users without supreme authority, but the server enforcement is authoritative.

---

## 12. Moderation

### 12.1 Kick

The activated supreme administrator can kick a non-owner member from any room.

Effects:

1. The target receives a `kicked` event.
2. Their membership in that room is deleted.
3. Their presence in that room is removed.
4. A ban row is inserted for `(room_id, user_id)`.
5. The member list is broadcast to remaining members.
6. The target cannot rejoin with the correct room number and password; the server returns `banned`.

Kicking is per room. It does not delete the account or affect other rooms.

### 12.2 Unban

The moderation panel lists bans for the current room. **Unban** deletes the ban row. The user can then rejoin if they have the room number and password, or if they are a member again.

Unban requires active supreme authority.

### 12.3 Mute

The supreme administrator can mute a non-owner member for:

- 10 minutes,
- 1 hour,
- 1 day,
- permanently.

Effects:

- the target receives a `muted` event with the expiry timestamp,
- sends are rejected with `403 mute`,
- the member list shows the mute state,
- a later unmute removes the row immediately.

Mutes are per room. A permanent mute is stored as `until_ts = 0`. A temporary mute expires automatically; an expired row is ignored and deleted when the user next sends a message.

### 12.4 Unmute

The moderation panel lists active mutes. **Unmute** deletes the mute row and broadcasts an `unmuted` event. The target can speak again immediately.

### 12.5 What moderation cannot do

- It cannot target the owner.
- It cannot target the acting administrator's own account.
- It cannot delete messages or edit history.
- It cannot reset a user's account password.
- It cannot transfer ownership.
- It has no effect outside the selected room (except that kicks create a room-local ban).

---

## 13. LAN discovery

The **LAN** action in the sidebar sends a UDP broadcast to port `39001`. Servers on the same subnet reply with:

- application name and version,
- HTTP port,
- address of the responder.

The UI lists discovered servers. Selecting one opens its origin in the browser. You still need an account **on that server**; accounts are local to each installation.

Discovery requirements:

- UDP 39001 allowed inbound and outbound on the host firewall,
- clients and server on the same subnet,
- broadcast not blocked by the access point,
- no VLAN isolation or client isolation.

Discovery is a convenience, not a security boundary. It reveals the service to the local subnet. Disable the discovery feature at the network level if that is not acceptable.

---

## 14. Phone and tablet access

### 14.1 Same Wi-Fi

The most reliable phone setup:

1. Run the server on a computer connected to Wi-Fi or Ethernet.
2. Find the computer's LAN IPv4 address, for example `192.168.1.20`.
3. On the phone, connect to the **same Wi-Fi network**.
4. Open `http://192.168.1.20:8765` in the phone browser.
5. Allow Local Network access on iOS if prompted.

### 14.2 iPhone specifics

- Use Safari. Embedded browsers in chat apps may block local HTTP or lack Local Network permission.
- **Settings > Privacy & Security > Local Network** must allow Safari (or the browser you use).
- Disable VPN, iCloud Private Relay, HTTP proxies, and aggressive content blockers for this test.
- Do not use a `169.254.x.x` address.
- If the server is on a 5 GHz network and the phone on a guest network, they may be isolated even though both have internet.

### 14.3 Using the iPhone as the server

iOS can run Python through iSH or a similar environment, but:

- iOS suspends background apps,
- the iSH network stack is not a general-purpose LAN server,
- other devices usually cannot reach a server running inside iSH.

Use the iPhone as a **client**. Run the server on a computer, NAS, Raspberry Pi, or VPS for reliability.

### 14.4 iPhone probes

Python (iSH, Pythonista, a-Shell):

```sh
python3 -c "import urllib.request;print(urllib.request.urlopen('http://192.168.1.20:8765/api/meta',timeout=5).read().decode())"
```

Node.js:

```sh
node -e "fetch('http://192.168.1.20:8765/api/meta').then(r=>r.text()).then(console.log).catch(e=>console.error(e.message))"
```

If the probe works but Safari does not, the issue is Safari permission, VPN/proxy, or the URL. If the probe times out, the issue is the network path, firewall, or server address.

### 14.5 QR code

Any QR generator can encode the LAN URL. The repository does not embed a QR image because the address is installation-specific. Generate one locally if desired; do not publish a QR that reveals a private address.

---

## 15. Network planning

### 15.1 LAN mode (recommended default)

```text
Phone / laptop  ──Wi-Fi──►  Router  ──►  Server 192.168.1.20:8765
```

- No router port forwarding.
- No automatic public tunnel. The optional tunnel remains off until the activated supreme administrator opens it in the web UI.
- No exposure to the internet while the tunnel is off.
- Works when all devices are on the same subnet and client isolation is off.

### 15.2 Internet mode

To let people outside your LAN connect, the server must be reachable. Options:

1. **VPS** with a public IPv4/IPv6 address.
2. **Home server + port forwarding** on the router, plus a static/public address or dynamic DNS.
3. **VPN** such as WireGuard or Tailscale that puts clients on the same private network.
4. **Your own reverse proxy** with TLS.
5. **The optional quick tunnel** in this repository: only the activated supreme administrator can open it from the Supreme panel; the random `https://*.trycloudflare.com` address works while the tunnel is active. See chapter 27.

IPNexus itself has no NAT traversal and no relay, and it never starts a tunnel on its own. The optional quick tunnel can be opened only by the activated supreme administrator in the web UI. If the network cannot reach the server, the chat cannot work; this is a network limitation, not a UI bug.

### 15.3 Ports

| Port | Protocol | Purpose |
| --- | --- | --- |
| 8765 | TCP | HTTP UI, API, SSE |
| 39001 | UDP | LAN discovery broadcast |

Use a port above 1024 on Android/Termux. On Linux/macOS/Windows, any unused port is fine.

### 15.4 Address changes

DHCP may change the server's LAN address. If the phone bookmark stops working:

1. Check the server console; it prints the current URLs at startup.
2. Run `ipconfig` / `ip addr` / `ifconfig`.
3. Use the new address.
4. Optionally reserve a DHCP lease for the server in the router.

---

## 16. TLS and reverse proxies

By default IPNexus serves HTTP. That is acceptable only on a trusted LAN.

### 16.1 Built-in TLS

```sh
python3 server.py --cert /path/fullchain.pem --key /path/privkey.pem
```

The server passes these files to Python's `ssl` module. The session cookie gets the `Secure` flag. A self-signed certificate produces browser warnings and is not suitable for other people.

### 16.2 Reverse proxy

Put Caddy, Nginx, or Traefik in front, terminate TLS there, and proxy to `http://127.0.0.1:8765`.

Caddy example:

```caddyfile
chat.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

Nginx example:

```nginx
server {
    listen 443 ssl;
    server_name chat.example.com;

    ssl_certificate     /etc/letsencrypt/live/chat.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/chat.example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
}
```

SSE requires buffering off and a long read timeout. Test with a real second browser, not only `curl`.

### 16.3 Do not expose plain HTTP

Passwords and session cookies are sent in clear text over plain HTTP. A public deployment without TLS is unsafe even if the UI looks fine.

---

## 17. Data, backup, restore, and migration

### 17.1 Files

| Path | Contents |
| --- | --- |
| `data/ipnexus.db` | SQLite database |
| `data/ipnexus.db-wal` | Write-ahead log (may contain recent commits) |
| `data/ipnexus.db-shm` | SQLite shared memory |
| `data/setup_code.txt` | First-run code; deleted after setup |
| `data/access.log` | Per-request access log |
| `data/security.log` | Key generation changes and watcher events |
| `data/uploads/` | Uploaded file bodies under random storage names |
| `keys/supreme.key` | Owner bearer key |
| `keys/vault.json` | Master key and wrapped data keys for at-rest message encryption |
| `web/` | Static frontend (`index.html`, `app.js`, `styles.css`, `future.css`) |
| `server.py` | Server code |

### 17.2 Backup while stopped

```sh
# stop the server first
cp -a data data-backup-2026-11-29
cp -a keys keys-backup-2026-11-29
```

On Windows, copy the folders with File Explorer after stopping the server. The WAL file must be included; copying only `ipnexus.db` may miss recent commits.

### 17.3 Backup while running

Use SQLite's online backup:

```sh
python3 -c "import sqlite3; s=sqlite3.connect('data/ipnexus.db'); d=sqlite3.connect('data/backup.db'); s.backup(d); d.close(); s.close()"
```

Then back up `data/backup.db`, `data/uploads/`, `keys/supreme.key`, and `keys/vault.json`. The database snapshot does not include uploaded file bodies, and encrypted message text cannot be read without the vault file. The vault file is written atomically, but copy it only after the backup query completes so its key generation is at least as new as the database snapshot.

### 17.4 Restore

1. Stop the server.
2. Move the current `data/` and `keys/` aside.
3. Restore the backup folders to the same paths.
4. Start the server.
5. Verify `/api/meta`, login, and a test message.

If the key is missing but the database is intact, the owner account still exists; supreme powers require a key whose SHA-256 matches the stored hash. A backup that excludes `keys/supreme.key` is incomplete for owner recovery.

If `keys/vault.json` is missing, the server starts with a new vault and previously encrypted message text becomes permanently unreadable (a clear unreadable-message marker). A backup that excludes the vault is incomplete for message history. Uploaded files do not depend on the vault.

### 17.5 Migration to another machine

Copy:

- `server.py`
- `web/`
- `data/`
- `keys/`

The hostname and IP can change. The session cookie is bound to the browser's stored cookie and the server address; after changing the address, users may need to log in again. Accounts, rooms, messages, uploaded files, and both keys remain.

Do not copy `data/` while the server is writing unless you used the SQLite backup method. `data/uploads/` must be copied together with the database; otherwise file cards point to missing bytes. `keys/vault.json` must be copied with the database; otherwise encrypted message text is unreadable.

### 17.6 Upgrade

1. Stop the server.
2. Back up `data/` and `keys/` (including `uploads/` and `vault.json`).
3. Replace `server.py`, `web/`, the launchers, and the docs with the new version.
4. Start the server.
5. Check `/api/meta`, `/api/security`, login, a test message, and a test file download.

Database schema changes are applied automatically. The old `members` table, if present, is migrated to account-based `memberships` on first start. Existing plaintext messages are encrypted in place during startup migration; keep the vault file with the database from that point onward.

### 17.7 Reset

To create a completely new installation:

1. Stop the server.
2. Rename `data/` and `keys/` to `data-old/` and `keys-old/` (do not delete them until you are sure).
3. Start the server.
4. A new setup code, a new owner key, and a new encryption vault are generated.

This is destructive from the application's point of view. There is no in-app "reset all data" button. Old encrypted messages cannot be read with a new vault, even if you later copy the old database back without its matching `vault.json`.

---

## 18. Security and privacy

### 18.1 What is protected

- Passwords are hashed with PBKDF2-HMAC-SHA256 and a random salt.
- Session tokens are random and stored as hashes.
- The supreme key is stored as a hash; the plaintext key exists only in `keys/supreme.key` and in the owner's import request.
- Room passwords are hashed.
- Message text is encrypted at rest with per-message keys and an Encrypt-then-MAC tag.
- Data keys rotate every 180–420 seconds and when project files are read, copied/opened, modified, added, or removed.
- File uploads require membership, are streamed to a temporary file with a 64 MiB disk reserve, are fsynced, atomically renamed, and SHA-256 hashed.
- Owner immunity and supreme checks are enforced server-side.
- Static file serving is rooted at `web/`.
- Setup is one-time and setup-code gated.

### 18.2 What is not protected

- Plain HTTP traffic can be intercepted, including cookies and file bytes.
- The server operator can read messages while the server is running, and holds the vault master key.
- A stolen database plus `keys/vault.json` exposes message text; a stolen database alone does not.
- Uploaded file bodies, filenames, room names, topics, usernames, sizes, and timestamps are not encrypted at rest.
- A stolen owner password plus a stolen supreme key gives full control.
- A stolen supreme key file alone does nothing without an owner session.
- Phone numbers are self-asserted and unverified.
- There is no account recovery, no 2FA, and no human-readable audit log beyond HTTP access and rotation logs.

### 18.3 Recommended deployment

- LAN only, trusted Wi-Fi, WPA2/WPA3.
- Do not reuse your owner password anywhere else.
- Keep `keys/supreme.key` offline when not in use.
- Back up `data/` and `keys/` separately.
- If internet-facing: TLS, reverse proxy, strong passwords, firewall allow-list, and monitoring.
- Do not publish `data/`, `keys/`, setup codes, access logs, or database backups.

### 18.4 Privacy

Messages and account data are stored on the server you run. There is no analytics, no telemetry, no external font/CDN request, and no third-party service. The server does write an access log with client IP, time, and request line.

---

## 19. Troubleshooting

### 19.1 Server does not start

| Error | Meaning | Fix |
| --- | --- | --- |
| `python: command not found` | Python is not installed or not on PATH | Install Python 3.9+ and reopen the terminal |
| `Address already in use` | Another process owns the port | Stop it or use `--port 8800` |
| `Permission denied` | Port below 1024 or file permission issue | Use a port above 1024; check folder permissions |
| `ModuleNotFoundError` | Wrong Python or corrupted files | Use Python 3.9+; all modules are standard library |
| `database is locked` | Two servers using the same data directory | Stop the duplicate instance |

### 19.2 Browser cannot connect

Check in this order:

1. Is the server process still running?
2. Does `curl http://127.0.0.1:8765/api/meta` work on the server?
3. Does `curl http://<LAN-IP>:8765/api/meta` work on the server?
4. From another device, can it reach the LAN IP and TCP port?
5. Is the firewall allowing inbound TCP 8765 on the active profile?
6. Are both devices on the same subnet?
7. Is AP/client isolation enabled on the router?
8. Is a VPN or proxy redirecting the traffic?

### 19.3 Setup code problems

- The setup code is in `data/setup_code.txt`.
- It is deleted after setup; there is no "show setup code" API.
- If you lost it before setup, stop the server, move `data/` aside, and start again (this creates a new empty installation).
- The setup code is not the supreme key.

### 19.4 Supreme import problems

- Confirm you are logged in as the owner.
- Confirm the file is the `supreme.key` from this installation, not another server.
- Paste the complete file content, including the header and footer lines shown in the file.
- A bad key returns `bad_key`; nothing is activated.
- After 8 hours, import again. The key does not expire, the activation does.
- If the file is gone and you have no backup, supreme powers cannot be recovered.

### 19.5 Room join problems

| Symptom | Cause |
| --- | --- |
| `need_credentials` | Trying to join a private room without both number and password |
| `bad_room` | Number does not exist |
| `bad_room_password` | Number exists but the password is wrong |
| `banned` | A previous kick created a ban; only supreme unban can clear it |
| Number shows `••••••` | You are not a member and not the creator |
| Password reset fails | Only the creator or an activated supreme administrator can reset |

### 19.6 Messages do not appear

- Check the connection badge. If it says disconnected, the SSE stream is down; wait for reconnect or refresh.
- Confirm you are a member of the room.
- Confirm you are not muted.
- Confirm the message is under 2000 characters and you are under the rate limit.
- Check `data/access.log` for the POST request and status.
- The server may be behind a proxy that buffers SSE; set buffering off and a long read timeout.

### 19.7 iPhone cannot open the LAN URL

1. Use Safari, not an embedded browser.
2. Allow Local Network permission.
3. Disable VPN, Private Relay, proxy, and content blockers.
4. Confirm the same Wi-Fi and subnet.
5. Confirm the server is listening and the firewall allows the port.
6. Run the Python or Node probe from the phone. This distinguishes network from browser.
7. Check the router for AP isolation.

### 19.8 `data/access.log`

The access log contains lines such as:

```text
2026-11-29 17:10:27 192.168.2.140 "GET /api/meta HTTP/1.1" 200 -
```

If a phone request never appears, the request never reached the server. If it appears with a 4xx/5xx, the server saw it and the issue is credentials, routing, or application state.

---

## 20. Limits and design decisions

- Single server process, single SQLite database. No horizontal scaling.
- Messages are plain text, not HTML or Markdown.
- History is limited per request (200 recent, 500 incremental).
- Files are generic attachments; there is no inline image preview, voice message, or video player.
- No typing indicator, read receipt, or message editing.
- No account deletion in the UI.
- No password recovery without an existing session.
- No E2E encryption.
- No automatic NAT traversal or automatic tunnel; the optional quick tunnel can be opened only by the activated supreme administrator in the web UI.
- No SMS verification.
- Room passwords are 8 characters from a fixed alphabet; suitable for a private group, not a high-security secret.
- The owner key is a bearer file; there is no hardware token or second factor.

These are deliberate scope choices for a small, auditable, dependency-free server.

---

## 21. Glossary

| Term | Definition |
| --- | --- |
| Bearer key | A secret that grants access to whoever possesses it; no additional identity proof. |
| CSP | Content-Security-Policy. A browser security header restricting what the page may load. |
| Hashed | Transformed one-way with a cryptographic function; the original cannot be recovered from the hash alone. |
| HttpOnly | A cookie attribute that prevents JavaScript from reading the cookie. |
| LAN | Local Area Network; devices on the same local network. |
| PBKDF2 | Password-Based Key Derivation Function 2; a deliberately slow hash for passwords. |
| SSE | Server-Sent Events; a long-lived HTTP response that pushes messages from server to browser. |
| SameSite | A cookie attribute that limits cross-site sending. |
| SQLite | An embedded file-based SQL database. |
| TLS | Transport Layer Security; encryption for HTTP (HTTPS). |
| WAL | SQLite write-ahead log; improves concurrency and crash safety. |

---

## 22. Testing and verification

The project ships with `tests/smoke_test.py`. It is a real end-to-end test, not a mock. It starts a second IPNexus process on a random localhost port, creates a temporary database and key directory, then walks through the critical user journeys.

Run it while your real server is running; the two do not interfere.

Windows:

```bat
cd /d C:\path\to\IPNexus
python tests\smoke_test.py
```

Linux, macOS, Termux, iSH:

```sh
cd ~/IPNexus
python3 tests/smoke_test.py
```

Expected final line:

```text
RESULT  passed=79 failed=0  port=41234
```

The suite covers exactly 79 named checks:

- meta/version, fresh-instance setup requirement, setup-code rejection, owner creation, key-once response, setup lockout, and `/keys/` not being web-served;
- registration, duplicate username, optional phone alias, wrong password, login, logout, session handling;
- public lobby, private room number + password generation, non-member rejection, wrong password rejection, correct join, membership persistence;
- SSE hello, real-time delivery, message round-trip, two latency checks, history window;
- supreme import, hash-only storage, 8-hour activation, keyless owner denial, locked-room bypass, owner immunity;
- kick, ban, re-entry denial, unban, mute, blocked send, unmute;
- `/api/security` cipher metadata, non-owner rotation denial, supreme rotation, generation increase, rotation SSE, ciphertext inspection, key-id presence, decrypt-after-rotation, external file-read-triggered rotation;
- streamed binary upload, exact size, SHA-256, encrypted file message row, membership-protected download, `206` Range response with correct `Content-Range`;
- toolbox ping, server stats, loopback/private port check, QR SVG, streamed speed test;
- room search, empty search, context jump (`around`), unread counter, mark-read clearing, topic permission denial, owner topic update, topic SSE broadcast, topic in room list.

If a check fails, the script prints the failing check name, keeps the temporary directory, and prints the server log tail. The count 79 is asserted; adding or removing a check changes the expected total and the suite reports a mismatch.

On a normal desktop, POST and SSE medians are a few milliseconds. A failure of the latency check on a very slow phone or emulator should be re-run on a desktop before treating it as a server defect.

Additional static checks:

```sh
python -m py_compile server.py
node --check web/app.js
```

If `node` is not installed, skip the second command; it only checks browser JavaScript syntax.

If a latency check fails on a very slow phone or emulator, first run the test on a desktop. A failure on desktop indicates a real server or network problem; a failure only inside iSH or Termux usually reflects CPU scheduling, not chat correctness.

Never run the smoke test against your production data directory; it always creates its own temporary data by design.

---

## 23. Files and large transfers

### 23.1 Sending a file

1. Open a room you have joined.
2. Click the paperclip button next to the composer, or drag one or more files onto the message area. A drop overlay appears while dragging.
3. Each file enters the upload tray and is uploaded one at a time; the queue shows per-file progress, transferred bytes, total bytes, and percentage.
4. When the upload finishes, a file message appears in the room for everyone: filename, human-readable size, MIME type, SHA-256, and a download control. The uploader sees the same card.
5. A file message can share the room with normal text. Uploading a file does not require a text caption.

Files are sent to the server, not directly to the other browser. Both peers need to reach the same IP:port.

### 23.2 Size, speed, and memory

- IPNexus imposes **no application-level maximum file size**.
- The server refuses an upload only when accepting it would leave less than **64 MiB** free on the upload volume. The response is `507` with code `disk_full`.
- The request is read in 1 MiB chunks and written to a hidden temporary file. Memory use is effectively constant regardless of file size.
- There is no throttle, token bucket, compression, or acceleration. The complete file takes as long as the slower of the client uplink, server link, server disk, and client downlink.
- A typical LAN at 1 Gbit/s moves roughly 100–120 MB/s; Wi-Fi results depend heavily on signal and channel. The toolbox bandwidth test measures the same path with no disk write.

### 23.3 Integrity and resume

The server computes SHA-256 while streaming. The digest is stored in the database and shown on the file card. To verify a download outside the browser:

```sh
sha256sum downloaded-file.bin
```

```bat
certutil -hashfile downloaded-file.bin SHA256
```

`GET /api/files/<id>` supports HTTP Range. A browser may resume a partial download, and tools such as `curl -C -` work:

```sh
curl -C - -b cookie.txt -o partial.bin http://192.168.1.20:8765/api/files/42
```

A range response is `206` with `Content-Range: bytes start-end/total` and `Accept-Ranges: bytes`.

### 23.4 Permissions and retention

- Only authenticated members of the room may upload or download. Leaving or being kicked removes access.
- A file message is visible only in its room's history.
- Files are stored under random names in `data/uploads/`. Renaming a message's display name in the database is not supported through the UI.
- There is no in-app delete-file feature. To remove bytes administratively, stop the server, remove the file from `data/uploads/`, and remove or edit the corresponding `files` and `messages` rows. Back up first.
- Uploaded bytes are **not encrypted at rest** by IPNexus. Message text and filenames are metadata; the bytes are the original file. Use disk encryption if required.

### 23.5 Common file problems

| Symptom | Cause | Action |
| --- | --- | --- |
| Upload button does nothing | No room selected or you left the room | Open a joined room first |
| `507` disk full | Less than 64 MiB free | Free disk space on the server |
| Upload stops at 100% then errors | Database write or disk sync failed | Check `data/` permissions and server log |
| Download says 403 | Account is not a member | Rejoin the room if allowed |
| File card exists, bytes missing (`410`) | `data/uploads/` was deleted or not restored | Restore from backup |
| Very slow transfer | Wi-Fi, VPN, disk, or a proxy | Test with the toolbox; try a cable |

---

## 24. Search, unread state, topics, preferences, and export

### 24.1 Searching room history

1. Open the room.
2. Press `Ctrl+K` / `Cmd+K`, or click the magnifier.
3. Type at least one character. Press Enter or click Search.
4. Results show author, timestamp, a highlighted snippet, and attachment names. The footer reports the number of hits and how many messages were scanned.
5. Click a result. The client requests 51 messages older and 50 newer than the hit, renders them, scrolls the hit into view, and flashes it briefly.

Search is performed on the server and scans the newest **4,000 messages** in that room. It decrypts message text in memory to match. It does not search other rooms, uploaded file contents, or messages older than the 4,000-message window. The default result limit is 50; the API accepts up to 100.

### 24.2 Unread markers

- A numeric badge appears next to a joined room when messages newer than your read marker exist.
- The browser tab title is prefixed with the total, for example `(3) IPNexus`.
- A room is marked read when you open it and when messages arrive while the tab is visible. The write is debounced to avoid a request per message.
- Messages that arrive while the tab is hidden remain unread until you return.
- Markers are per account and stored in SQLite, so they survive logout and different browsers.

### 24.3 Room announcement/topic

The room creator and the activated supreme administrator see an edit control in the room information panel. Enter up to 200 characters. Control characters and line breaks are stripped by the server. The topic appears under the room title for every member and updates live through SSE. Other members receive `403` if they try to change it.

### 24.4 Preferences

Open Preferences from the sidebar. The settings are stored in `localStorage` under `ipn_prefs_v1` and never sent to the server:

- **Sound** (default on): a short synthesized ping for incoming messages. Browsers require a user gesture before audio; the context unlocks on the first pointer interaction.
- **Browser notifications** (default off): enabling requests permission. Notifications are shown only when the page is hidden or unfocused.
- **Compact mode** (default off): tighter message spacing and smaller avatars.
- **Auto-scroll** (default on): when off, new messages do not pull the view down.

The reset button restores these four defaults. Clearing site data also resets them.

### 24.5 Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl/Cmd+K` | Search |
| `Ctrl/Cmd+Alt+N` | Create room |
| `Ctrl/Cmd+Alt+J` | Focus join form |
| `Ctrl/Cmd+B` | Toolbox |
| `/` | Focus composer when not typing |
| `Alt+↑` / `Alt+↓` | Previous/next joined room |
| `Enter` / `Shift+Enter` | Send / newline |
| `Esc` | Close dialog |

`Ctrl/Cmd+B` is intercepted only when the focus is not inside a text field where a browser shortcut should win.

### 24.6 Exporting chat

The room information panel has **Export chat**. It fetches the default history window (up to 200 recent messages) and downloads a UTF-8 `.txt` file named `IPNexus-chat-<room-number>.txt`. The file includes room name, server origin, export time, message count, timestamps, display names, owner markers, message text, and attachment name/size/SHA-256.

This is a convenience export of the current window, not a full database archive. For a complete archive, back up the database and vault as described in chapter 17.

### 24.7 Copy invitation

The room information panel also has a copy-invite action. It copies a short invitation containing the server origin, room number, and room name. It does **not** copy the password automatically; send the password through a separate channel.

---

## 25. Integrated network toolbox

Open with `Ctrl/Cmd+B` or the toolbox button. Every tool runs locally in the browser or against the IPNexus server; no third-party service is contacted.

### 25.1 Link telemetry

The client samples `GET /api/tool/ping` several times and draws a bar chart. It reports average, minimum, and maximum round-trip time plus a qualitative label. It also displays:

- current page origin, client IP as seen by the server, server port, HTTP/TLS mode;
- online SSE sessions, server uptime, encryption generation;
- LAN addresses discovered by the server.

This is HTTP round-trip time, not ICMP ping. A reverse proxy adds its own latency.

### 25.2 IP:port connectivity check

Enter a host and TCP port. The server resolves the host and verifies that **every** resolved address is private (RFC1918), loopback, or link-local. Public, multicast, and unspecified addresses are refused. Connections use a short timeout. Limit: 24 probes per minute per account.

Use it to test whether this server's own port is reachable from the server host, or whether another LAN device exposes a service. It cannot scan the internet by design.

### 25.3 Bandwidth test

Choose 4, 16, or 64 MiB.

- **Upload test** streams random data to the server; the server reads and discards it. It does not write a file or create a chat message. Limit: 12 uploads per minute per account, maximum 64 MiB per request.
- **Download test** streams random data from the server to the browser. Limit: 20 downloads per minute per account, maximum 64 MiB per request.

The result is the measured bytes divided by elapsed time. Browser scheduling, Wi-Fi, and a slow disk on the client can affect it. For a fair comparison, run it twice and use the second result.

### 25.4 Access QR

The QR contains the selected LAN URL. It is generated with a pure-Python encoder and served as SVG by `/api/tool/qr`. The encoder supports payloads up to roughly 230 bytes; a normal `http://192.168.x.x:8765` URL is far below that. The URL selector is populated from `/api/meta` `lan_urls`; the copy and open actions use the selected entry.

If a phone cannot scan the QR, type the URL manually. Some camera apps refuse a plain HTTP URL; Safari accepts it after confirmation.

### 25.5 Encoding and hashing

The panel performs Base64 encode/decode, percent-encoding/decoding, and SHA-256 entirely in browser JavaScript. Input is never sent to the server. The SHA-256 implementation is pure JavaScript and matches standard test vectors. Use it to compare a pasted file digest, not to hash multi-gigabyte files in the browser.

### 25.6 Password generator

Uses `crypto.getRandomValues`, length 8–64, optional punctuation. The value is displayed in a monospace box and can be copied. It is generated locally and is not logged.

### 25.7 Server statistics

`GET /api/tool/stats` returns counts of users, rooms, messages, files, online sessions, uptime, upload disk usage, database size, and security generation. Any logged-in user can see aggregate counts; no message contents, usernames, or file names are exposed.

### 25.8 Quick actions

Buttons jump to sending a file, LAN discovery, the key vault, preferences, and the security panel. They are shortcuts, not separate features.

---

## 26. Encryption at rest and key rotation

### 26.1 What is encrypted

For every new text message (including the empty text on a file message):

1. A random 16-byte nonce is generated.
2. HKDF-SHA256 derives an encryption key and a MAC key from the active 32-byte data key and the nonce.
3. The UTF-8 plaintext is XORed with an HMAC-SHA256 counter-mode keystream.
4. An HMAC-SHA256 tag covers `IPNexus-msg-v1|<key_id>|nonce|ciphertext`.
5. SQLite stores `enc:v1:<key_id>:<nonce>:<tag>:<ciphertext>` and the key id in `messages.key_id`.

Decryption verifies the tag with `hmac.compare_digest` before returning plaintext. A tampered row returns a failure marker, not corrupted text.

### 26.2 The vault

`keys/vault.json` contains:

- a random 32-byte master key;
- the active key id and generation;
- each retained data key, wrapped with the master key (nonce + tag + ciphertext, base64);
- timestamps and the last rotation reason.

It is written atomically and `0600` on POSIX. The master key is stored in this file, so the vault and database must be protected together.

### 26.3 Rotation triggers

A new master key and data key are generated:

- at startup when no vault exists;
- every 180–420 seconds, with a fresh random interval each cycle;
- when the file watcher sees a project file read, copied/opened (access metadata change), modified, added, or removed;
- when the activated supreme administrator presses Rotate in the security panel.

A 4-second cooldown coalesces bursts, so a single rotation covers a copy operation that touches several files. The watcher excludes `keys/`, `data/`, `.git`, `__pycache__`, dependency folders, logs, and database files. Internal reads use `read_guarded()` and re-arm the watcher baseline so the server does not rotate itself forever.

On POSIX, a sentinel atime is applied to make a read visible even under `relatime`. On Windows, the watcher relies on native last-access metadata; if the volume has last-access updates disabled, reads may not be detected, while modifications, copies that change metadata, additions, and removals still are. This is a best-effort trigger, not a mandatory access-control mechanism. The scheduled rotation still runs regardless.

### 26.4 Old keys and history

Rotation keeps old data keys that are still referenced by at least one message. This is what allows old history to remain readable. Once no message references a key, it is discarded. A message whose key is missing renders a clear unreadable marker rather than garbage.

### 26.5 What rotation does not do

- It does not re-encrypt existing messages. Old rows stay encrypted with their original key id and key, as long as that key is retained.
- It does not rotate `keys/supreme.key`. That key is an offline bearer secret for owner activation and must remain stable.
- It does not encrypt uploaded file bytes, filenames, usernames, room names, topics, or metadata.
- It does not protect against a host compromise while the server is running; the vault is readable by the server process.
- It does not replace TLS. HTTP traffic is still plaintext.

### 26.6 Operating the security panel

The security panel displays generation, active key id, retained key count, last rotation reason, watcher count, rotation interval, and TLS status. The supreme administrator sees a manual rotate button; ordinary users can view status but cannot rotate. A rotation broadcasts a `security` SSE event and the panel updates without reloading.

`data/security.log` records timestamps, generation, reason, and retained key count. It does not record message text or key bytes.

---

## 27. Optional public tunnel (supreme administrator only)

### 27.1 What it is

IPNexus includes a small standard-library tunnel manager that wraps the Cloudflare `cloudflared` binary. When the supreme administrator opens it, it creates a **quick tunnel**: an outbound connection from the server host to Cloudflare that receives a random `https://<words>.trycloudflare.com` address and forwards requests to `http://127.0.0.1:8765`.

The tunnel is always opt-in and restricted:

- the server never starts it automatically;
- the server never downloads `cloudflared`;
- only the owner account with an active supreme session (imported `keys/supreme.key`) can start or stop it;
- normal users, room creators, and anonymous visitors receive `403` from the start/stop API and never see the controls, but they **do see the published address while it is active**;
- while it is off, IPNexus is LAN-only and every screen displays the tunnel-not-open state;
- while it is on, the random address works from any network, including cellular data, and is shown on the setup, sign-in, and in-app screens to everyone;
- when it stops, the address stops working and every screen returns to the tunnel-not-open state.

### 27.2 Install cloudflared

Install it on the **server host**:

| Platform | Command |
| --- | --- |
| Windows | `winget install --id Cloudflare.cloudflared` |
| macOS | `brew install cloudflared` |
| Debian/Ubuntu | follow the official `.deb` repository instructions |
| Other Linux | download the static binary from Cloudflare's download page and put it on `PATH` |
| Termux | `pkg install cloudflared` if available; otherwise run the tunnel on a computer |
| iOS/iSH | not supported by Cloudflare; use the iPhone as a client of a tunnel running on a computer |

Official page: `https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/`

The server finds `cloudflared` on `PATH`, in the project directory, in `tools/`, or via the `CLOUDFLARED` environment variable.

### 27.3 Start and stop

1. Sign in with the owner account.
2. Open the **Supreme** panel and import `keys/supreme.key` (8-hour activation).
3. In the same panel, press **Open public tunnel**. The server itself launches cloudflared and waits up to 30 seconds for the address.
4. When the address is ready it appears in the panel, in the top banner, on the setup and sign-in pages, and in `data/tunnel.json`. Every connected browser polls `/api/meta` every five seconds, so all users see the published address shortly after it opens.

There is **no command-line start**. Running `python tunnel.py` without flags prints instructions and exits; this is deliberate so no ordinary account or casual script can open a public ingress.

Close the tunnel with:

- **Close public tunnel** in the Supreme panel;
- **Lock supreme powers** — closing the tunnel is part of the lock operation;
- **Logout** of the owner account;
- waiting for the 8-hour supreme activation to expire (the watchdog closes it within about 10 seconds);
- stopping the server (the child cloudflared process is terminated).

Local diagnostics and emergency stop:

```sh
python tunnel.py --status
python tunnel.py --stop
```

`--stop` only closes an existing tunnel. It cannot open one.

### 27.4 What the address means

- It is public: anyone who knows it can load the login and registration page.
- The active address is published to **every visitor in the project**, including people who have not signed in. This is a deliberate requirement: when the tunnel is on, nobody has to ask the owner for the address.
- When the tunnel is off, the same UI displays **Public tunnel: not open / LAN only**; it never leaves the state ambiguous.
- It is random and changes on every start; it is not a stable hostname.
- Registration, login, setup, and message sending keep all existing rate limits.
- The first-run setup code is still required; an exposed setup page is not an open owner account.
- Supreme powers still require `keys/supreme.key`; the tunnel does not change authority.
- The quick tunnel terminates TLS at Cloudflare, so the browser uses HTTPS. Cloudflare can see traffic metadata and, by definition, forwards plaintext HTTP to your local server.
- Close the tunnel when you no longer need it; while it is open, the address is exposed by design.

### 27.5 When to use something else

Use a named Cloudflare tunnel, a VPS with a reverse proxy, or a VPN when you need:

- a stable hostname;
- access control at the edge;
- multiple simultaneous services;
- long-running availability;
- an audit trail or WAF rules.

A quick tunnel is for temporary personal access, not a production hosting platform.

### 27.6 Troubleshooting

| Symptom | Check |
| --- | --- |
| `cloudflared is not installed` | Install it on the server host, put it on `PATH`, copy it into `tools/`, or set `CLOUDFLARED`. |
| No URL appears | cloudflared may be blocked by a firewall/proxy or rate-limited by Cloudflare. The UI shows the last cloudflared output line; a `429` means too many quick tunnels were requested recently — wait and retry. |
| `403 not_owner` or `403 supreme` | Only the owner account with active supreme powers can open the tunnel. Import the key file first. |
| URL returns 502 | IPNexus is not running on the chosen port, or the port is wrong. |
| URL worked, then stopped | The supreme session was locked, logged out, expired, the server stopped, or cloudflared exited. Start it again; the address changes. |
| UI banner not showing | The server checks `data/tunnel.json` freshness (30 seconds). The browser polls every five seconds; refresh the page or wait for the next poll. When the tunnel is off, the banner and the public status blocks display the tunnel-not-open state instead. |
| Tunnel starts but phone cannot log in | The page is reachable; check credentials, rate limits, and cookies. The tunnel does not bypass authentication. |

---

End of manual.

---

## Ownership and legal notice / 所有权与法律声明

![Copyright and legal ownership notice](legal-ownership.svg)

**Copyright © 2026 TENSAINT-73-936. All rights reserved.** 版权所有 © 2026 TENSAINT-73-936，保留一切权利。

TENSAINT-73-936 owns the original source code, documentation, diagrams, screenshots and release packaging of the eight projects: TenSaint73OS, IPNexus, CodeForge-AI, aether-os, wanjuan-ge, global-reading-room, geo-position-workstation and BATCAVE-OS. This project is distributed under the MIT License; third-party components remain under their own licenses.

Unauthorized cracking, circumvention, removal of notices, or misrepresentation of an old or modified build as official is prohibited. Old versions are revoked from official support. US: 17 U.S.C. §§ 101, 106, 501, 512, 1201; UK: CDPA 1988; China: 《著作权法》《计算机软件保护条例》《反不正当竞争法》《民法典》; UN: UDHR Art. 27(2), ICESCR Art. 15(1)(c), Berne Convention/WIPO. No patent is claimed or granted.

Only the latest official release on GitHub and GitCode is supported. Full notice: [../LEGAL.md](../LEGAL.md). This is informational, not legal advice.

---

## Ownership and legal notice / 所有权与法律声明

![Copyright and legal ownership notice](legal-ownership.svg)

**Copyright © 2026 TENSAINT-73-936. All rights reserved.** 版权所有 © 2026 TENSAINT-73-936，保留一切权利。

TENSAINT-73-936 owns the original source code, documentation, diagrams, screenshots and release packaging of the eight projects: TenSaint73OS, IPNexus, CodeForge-AI, aether-os, wanjuan-ge, global-reading-room, geo-position-workstation and BATCAVE-OS. This project is distributed under the MIT License; third-party components remain under their own licenses.

Unauthorized cracking, circumvention, removal of notices, or misrepresentation of an old or modified build as official is prohibited. Old versions are revoked from official support. US: 17 U.S.C. §§ 101, 106, 501, 512, 1201; UK: CDPA 1988; China: 《著作权法》《计算机软件保护条例》《反不正当竞争法》《民法典》; UN: UDHR Art. 27(2), ICESCR Art. 15(1)(c), Berne Convention/WIPO. No patent is claimed or granted.

Only the latest official release on GitHub and GitCode is supported. Full notice: [../LEGAL.md](../LEGAL.md). This is informational, not legal advice.

---

## Ownership and legal notice / 所有权与法律声明

![Copyright and legal ownership notice](legal-ownership.svg)

**Copyright © 2026 TENSAINT-73-936. All rights reserved.** 版权所有 © 2026 TENSAINT-73-936，保留一切权利。

TENSAINT-73-936 owns the original source code, documentation, diagrams, screenshots and release packaging of the eight projects: TenSaint73OS, IPNexus, CodeForge-AI, aether-os, wanjuan-ge, global-reading-room, geo-position-workstation and BATCAVE-OS. This project is distributed under the MIT License; third-party components remain under their own licenses.

Unauthorized cracking, circumvention, removal of notices, or misrepresentation of an old or modified build as official is prohibited. Old versions are revoked from official support. US: 17 U.S.C. §§ 101, 106, 501, 512, 1201; UK: CDPA 1988; China: 《著作权法》《计算机软件保护条例》《反不正当竞争法》《民法典》; UN: UDHR Art. 27(2), ICESCR Art. 15(1)(c), Berne Convention/WIPO. No patent is claimed or granted.

Only the latest official release on GitHub and GitCode is supported. Full notice: [../LEGAL.md](../LEGAL.md). This is informational, not legal advice.
