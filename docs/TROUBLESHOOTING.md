# Troubleshooting

This guide is ordered from the server outward. Diagnose one layer at a time; do not change several things at once.

---

## 1. Quick decision tree

```text
Server console running?
├─ No  → start it; read the error
└─ Yes
   └─ http://127.0.0.1:8765/api/meta works on the server?
      ├─ No  → port/path/Python/database problem
      └─ Yes
         └─ http://<LAN-IP>:8765/api/meta works on the server?
            ├─ No  → LAN IP/firewall/listening problem
            └─ Yes
               └─ Another device can reach it?
                  ├─ No  → Wi-Fi/subnet/firewall/AP isolation/VPN
                  └─ Yes
                     └─ Browser renders the page?
                        ├─ No  → browser/cookie/JS/CSP problem
                        └─ Yes → account/room/SSE problem
```

---

## 2. Server will not start

### 2.1 Check Python

Windows:

```bat
python --version
py -3 --version
```

Linux/macOS:

```sh
python3 --version
```

Termux:

```sh
python --version
```

iSH:

```sh
python3 --version
```

You need 3.9 or newer. If Python opens the Microsoft Store on Windows, disable the App Execution Alias or use `py -3`.

### 2.2 Run from the project directory

The server looks for `web/` relative to the script:

```bat
cd /d C:\path\to\IPNexus
python server.py
```

```sh
cd /path/to/IPNexus
python3 server.py
```

If `web/` is missing, the server replies 404 to `/` or reports a missing file.

### 2.3 Address already in use

```text
OSError: [WinError 10048] Only one usage of each socket address is normally permitted
```

or:

```text
OSError: [Errno 98] Address already in use
```

Find the process:

Windows:

```bat
netstat -ano | findstr :8765
tasklist /FI "PID eq <PID>"
```

Linux:

```sh
ss -ltnp | grep 8765
```

macOS:

```sh
lsof -nP -iTCP:8765 -sTCP:LISTEN
```

Stop the old instance or use another port:

```bat
python server.py --port 8800
```

### 2.4 Permission denied

- Ports below 1024 require privileges on many systems.
- Use 8765 or another port above 1024.
- On Linux, do not run the server as root just to use port 80; use a reverse proxy.

### 2.5 Database locked

If two servers share the same `data/` directory, stop one. SQLite allows concurrent readers but one writer. Do not run the same data directory from two processes.

### 2.6 Python traceback

Read the first error line, not only the last. Common causes:

- file permission,
- missing `web/index.html`,
- corrupted database,
- port in use,
- TLS certificate path wrong.

Back up `data/` before attempting repairs.

---

## 3. Local HTTP does not respond

On the server:

```sh
curl -i http://127.0.0.1:8765/api/meta
```

Expected:

```http
HTTP/1.1 200 OK
Content-Type: application/json; charset=utf-8
```

with a JSON object containing `"app": "IPNexus"`.

If this fails:

1. Confirm the port in the console matches the URL.
2. Try `http://127.0.0.1:<port>/` in a browser.
3. Check that no proxy is configured for localhost.
4. Check the console for a Python traceback.
5. Try another port.

Windows PowerShell alternative:

```powershell
Invoke-WebRequest http://127.0.0.1:8765/api/meta -UseBasicParsing
```

---

## 4. LAN IP does not respond on the server

```sh
curl -i http://192.168.1.20:8765/api/meta
```

Replace the address with the real LAN IPv4.

If localhost works but the LAN IP does not:

- the server may be bound to `127.0.0.1` only (IPNexus binds `0.0.0.0` by default, so this is unlikely unless the file was modified),
- a firewall rule may block the interface,
- the IP may belong to a virtual adapter.

Find the real address:

Windows:

```bat
ipconfig
```

PowerShell:

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' } |
  Select-Object IPAddress, InterfaceAlias, PrefixOrigin
```

Linux:

```sh
ip -4 addr show
```

macOS:

```sh
ipconfig getifaddr en0
ifconfig
```

Termux:

```sh
ifconfig
ip -4 addr show
```

Avoid `169.254.x.x` (link-local) unless the whole network uses it. Avoid `172.x.x.x` from Docker/WSL/vEthernet unless that is the intended network.

---

## 5. Another device cannot connect

### 5.1 Same network?

- Same Wi-Fi SSID and band, or same wired LAN.
- A phone on cellular data is not on the LAN.
- A "guest Wi-Fi" often isolates clients from the main LAN.

### 5.2 Firewall

Windows (administrator):

```bat
netsh advfirewall firewall show rule name="IPNexus TCP 8765"
```

If missing:

```bat
netsh advfirewall firewall add rule name="IPNexus TCP 8765" dir=in action=allow protocol=TCP localport=8765 profile=private
```

If the active network profile is Public, either change the rule profile to `any` (less restrictive, understand the risk) or set the network to Private.

Linux UFW:

```sh
sudo ufw status verbose
sudo ufw allow 8765/tcp
```

firewalld:

```sh
sudo firewall-cmd --list-all
sudo firewall-cmd --permanent --add-port=8765/tcp
sudo firewall-cmd --reload
```

macOS: allow Python in **System Settings > Network > Firewall > Options**.

### 5.3 Port tests

From a Linux/macOS client:

```sh
nc -vz 192.168.1.20 8765
```

From Windows PowerShell:

```powershell
Test-NetConnection 192.168.1.20 -Port 8765
```

From another Windows machine:

```bat
curl -v http://192.168.1.20:8765/api/meta
```

`Connection refused` usually means nothing is listening or a firewall is rejecting. A timeout suggests routing, AP isolation, or a silent drop.

### 5.4 AP isolation

Router settings may call it:

- AP Isolation,
- Client Isolation,
- Wireless Isolation,
- Guest Network Isolation,
- Station Isolation.

Turn it off for the network that contains the server and clients, or connect both to the same non-isolated network.

### 5.5 VPN and proxy

- Turn off VPNs on both devices.
- On iOS, turn off iCloud Private Relay for the Wi-Fi.
- Disable HTTP proxies.
- Disable DNS-based content filters that might rewrite local addresses.

### 5.6 Multiple network interfaces

A laptop may have Wi-Fi, Ethernet, Docker, WSL, VPN, and virtual adapters. Use the IPv4 address of the interface that is on the same subnet as the client. Do not give the client a Docker bridge address.

---

## 6. iPhone / iPad

### 6.1 Safari checklist

1. iPhone and server on the same Wi-Fi.
2. Use Safari.
3. **Settings > Privacy & Security > Local Network**: enable Safari (or the browser you use).
4. Turn off VPN, Private Relay, and proxies.
5. Open `http://<LAN-IP>:8765`, not `https://` and not a search query.
6. If the URL was previously opened with a typo, close the tab and type it again.

### 6.2 iPhone probes

If the phone has Python (iSH, Pythonista, a-Shell):

```sh
python3 -c "import urllib.request;print(urllib.request.urlopen('http://192.168.1.20:8765/api/meta',timeout=5).read().decode())"
```

If the phone has Node.js:

```sh
node -e "fetch('http://192.168.1.20:8765/api/meta').then(r=>r.text()).then(console.log).catch(e=>console.error(e.message))"
```

Interpretation:

| Result | Meaning |
| --- | --- |
| JSON with `"app": "IPNexus"` | Network path and server are fine; Safari permission/proxy/URL is the problem |
| Timeout | Phone cannot reach the host: Wi-Fi, IP, firewall, AP isolation, VPN |
| Connection refused | Server is not listening on that address/port |
| DNS error | You used a hostname that does not resolve; use the IP |

### 6.3 iSH limits

A server running inside iSH is often not reachable from other devices, and iOS suspends it in the background. Run the server on a computer and use Safari on the iPhone as the client.

### 6.4 "Private Wi-Fi Address"

iOS may rotate the private Wi-Fi MAC. That does not normally break LAN HTTP. If your router has MAC-based access control, allow the current private address or disable the feature for that network.

---

## 7. Page loads but login fails

- Confirm the username or phone and password.
- Check Caps Lock.
- A phone number must be attached to the account first.
- Login failures are rate-limited; wait and retry.
- Check `data/access.log`: a `POST /api/login 401` means the server received the attempt and rejected the credentials. No line means the request did not reach the server.
- If the account was created before a database restore, it may not exist in the restored database.

---

## 8. Setup problems

### 8.1 Setup page does not appear

If an owner already exists, the UI shows login instead of setup. That is expected. Check:

```sh
curl http://127.0.0.1:8765/api/meta
```

`"setup_required": false` means setup is complete.

### 8.2 Setup code rejected

- Copy the code exactly from `data/setup_code.txt`.
- The code is deleted after setup.
- Repeated wrong attempts are rate-limited.
- If setup never completed and you lost the code, stop the server, move `data/` aside, and start fresh. This creates a new empty database.

### 8.3 Key never appeared

The key is shown once after owner creation and written to `keys/supreme.key`. If the page was closed, check the file. If the file is also missing and you have no backup, supreme powers cannot be activated on that installation.

---

## 9. Supreme authority problems

| Symptom | Check |
| --- | --- |
| No warning banner, but no moderation buttons | You may not be the owner; log in as the owner account |
| "Supreme not active" | Import `keys/supreme.key` |
| Import says bad key | Wrong file, wrong installation, or altered content |
| Activation expired | 8 hours passed; import again |
| Locked room cannot be entered | Activate supreme first, then join |
| Moderation returns `403 supreme` | Key not active or expired |
| Moderation returns `403 owner_immune` | The target is the owner; this is intentional |
| Moderation returns `403 not_in_room` | The supreme owner is not a member of that room; enter it first |

After activation, the server writes `supreme_until` into the current session. Restarting the server does not extend it. Logging out removes it.

---

## 10. Room problems

### 10.1 Room number is masked

The server hides the number from non-members. Join with number + password, or ask the creator. An activated supreme administrator can see it.

### 10.2 Join fails even with the right password

- Confirm the number is exactly 6 digits.
- Confirm the password has no leading/trailing spaces.
- If you were kicked, the ban blocks re-entry even with the correct password. Only supreme unban clears it.
- If the creator reset the password, the old password no longer works.
- Check `data/access.log` for the status and error code.

### 10.3 Room disappeared

Rooms are not automatically deleted. Check that you are looking at the correct server/address. A different server has a different database. Also check whether the room list needs a refresh.

### 10.4 "Maximum 10 rooms"

Each account can create 10 rooms. Leave or delete rooms outside the app if you need a larger limit; there is no UI to delete rooms in 1.1.0.

---

## 11. Messages and SSE

### 11.1 Connection badge is disconnected

- Refresh the page.
- Check the server console and `data/access.log`.
- A proxy in front of the server may be buffering SSE. Disable buffering and set a long read timeout.
- A VPN or network change can break the stream; SSE reconnects automatically.

### 11.2 A message is rejected

| Code | Meaning |
| --- | --- |
| `not_member` | You left or were kicked; rejoin if allowed |
| `mute` | You are muted; wait or ask for unmute |
| `rate` | More than 12 messages in 10 seconds |
| `auth` | Session expired; log in again |

### 11.3 Messages appear twice

The client de-duplicates by message id. If you see duplicates across a refresh, note the ids and check whether two server instances are writing to the same data directory.

### 11.4 History is missing

The initial load returns the most recent 200 messages. Older messages remain in SQLite. Use search and the result's context jump to load 51 older + 50 newer messages around a hit. Search itself scans only the newest 4,000 messages in that room; older-than-4,000 history is not searchable from the UI.

### 11.5 After a key rotation, old messages show an unreadable marker

The active key changed, but a message's original data key is missing from `keys/vault.json`. This happens if the vault was deleted, replaced, restored from a different installation, or a row's `key_id` was edited. It cannot be repaired without the matching vault. Restore `keys/vault.json` from the backup that was taken with the database.

---

## 12. Files and transfers

### 12.1 Upload button does nothing

- Confirm a room is open and the account is still a member.
- Look at the upload tray for a queued item.
- Open the browser console and check the network request to `/api/rooms/<id>/files`.
- A `403 origin` means the page was loaded from a different origin or a proxy rewrote `Host`; use the address the server actually prints.

### 12.2 `507 disk_full`

The server keeps 64 MiB free and refuses a file that would consume the reserve. Free space on the volume that contains `data/`. This reserve is not a per-user quota; a determined user can still fill the remaining disk.

### 12.3 Upload stops or `upload_interrupted`

The connection was interrupted, the browser slept, or the server closed the socket. The partial `.part` file is removed. Retry; for very large files prefer a cable/stable Wi-Fi and keep the tab awake.

### 12.4 Download is `403`, `404`, `410`, or `416`

| Status | Meaning |
| --- | --- |
| `403 not_member` | Your account is not a member of the file's room |
| `404 file_not_found` | The metadata row or stored name is invalid |
| `410 file_missing` | The `files` row exists but bytes under `data/uploads/` are gone |
| `416` | The Range header is unsatisfiable; retry without Range or with a valid byte range |

### 12.5 Download is much slower than upload

Check the client's Wi-Fi, the server's disk, and any reverse proxy. The server streams with no throttle. A proxy may buffer or rate-limit; bypass it on the LAN.

### 12.6 File exists but list/search does not show it

Files appear through their message row. If that row was manually deleted, the file is orphaned. Restore the database or add a matching row deliberately; do not edit live production tables without a backup.

---

## 13. Encryption and rotation

### 13.1 Generation rotates constantly

The watcher is intentionally sensitive. An editor, backup tool, antivirus, or indexer that repeatedly touches project files can trigger rotations after each 4-second cooldown. Check `data/security.log` for the `file:` reason. If a tool is the cause, exclude the project directory from that tool or accept the rotations; chat remains functional.

### 13.2 Generation never rotates

- Check `/api/security` for `generation` and `last_reason`.
- Confirm the server process is the current build and `keys/vault.json` exists.
- A manual rotation requires an activated supreme session; ordinary accounts get `403`.
- On Windows, a pure read may not update last-access metadata. A write, copy, add, or remove should still trigger; the 180–420 second scheduled rotation is independent.

### 13.3 Messages are unreadable after moving the project

You copied `data/ipnexus.db` without `keys/vault.json`, or replaced the vault. Restore the matching vault. A new vault cannot decrypt old ciphertext.

### 13.4 `security.log` says `vault_recovery`

The existing vault could not be decoded at startup and a new one was created. The old ciphertext is now unreadable. Stop the server, restore `keys/vault.json` from backup, and restart before accepting new messages.

### 13.5 Does this protect files?

No. Only message text is encrypted at rest. Uploaded file bytes, filenames, room names, usernames, and logs are plaintext on the host. Use full-disk encryption for those.

---

## 14. Search, unread markers, topics, and toolbox

### 14.1 Search finds nothing

- Search scans only the current room's newest 4,000 messages.
- The query must be 1–80 characters.
- It matches text and attachment filenames, not file contents, usernames, or other rooms.
- If the message is older than the window, it cannot be found.
- A non-member receives `403`.

### 14.2 Clicking a search result does not scroll or flash

The context window requests `around=<id>`. If the message was deleted manually or the network failed, the client cannot position it. Reload the room and retry. Check the browser console for `/api/rooms/<id>/messages?around=...`.

### 14.3 The unread badge does not clear

Opening the room and receiving messages while the tab is visible should mark it read. If it does not:

- confirm the account is a member;
- check the network request to `/api/rooms/<id>/read`;
- the server clamps `last_id` to the latest message and never decreases it;
- a second browser tab for the same account may mark messages read while the first is hidden, because markers are per account.

### 14.4 I cannot edit the room topic

Only the room creator or an activated supreme administrator may set it. Other members receive `403`.

### 14.5 Toolbox port check refuses a public address

That is intentional. The endpoint resolves the host and requires every address to be private, loopback, or link-local. It is a LAN diagnostic, not an internet port scanner.

### 14.6 Toolbox speed test is capped

Each speed-test request is limited to 64 MiB, and upload/download calls are rate-limited. It is a quick measurement, not a bandwidth certification. Use a large real file transfer for sustained throughput.

### 14.7 QR code is not accepted by a camera

The QR contains a plain `http://` LAN URL. Some camera apps refuse non-HTTPS links. Type the URL into Safari, or scan with a QR app that allows HTTP. Ensure the phone is on the same Wi-Fi and the URL uses the current LAN IP.

---

## 15. Optional public tunnel

The tunnel is off unless the activated supreme administrator opens it from the Supreme panel. A LAN-only server is the default and is not a fault.

### 15.1 Check the state

```sh
python tunnel.py --status
```

- `Tunnel: OFF (LAN only)` — nothing is exposed; use the LAN address.
- `Tunnel: ON` with a URL — cloudflared is running, the heartbeat is fresh, and an active supreme session opened it.

The CLI never opens a tunnel. Running `python tunnel.py` without flags prints instructions and exits.

### 15.2 `403 not_owner` or `403 supreme`

Only the owner account with active supreme powers can start or stop the tunnel:

1. sign in as the owner;
2. import `keys/supreme.key` in the Supreme panel;
3. press **Open public tunnel** there.

A normal account, room creator, or anonymous request always receives `403`/`401`; this is intentional, not a bug.

### 15.3 `cloudflared is not installed`

Install it on the server host (`winget`, `brew`, distribution package, or the official static binary), put it on `PATH`, copy it into the project `tools/` directory, or set the `CLOUDFLARED` environment variable. The UI shows the reason returned by the server. On iOS/iSH there is no supported binary; run the tunnel on a computer.

### 15.4 No URL appears

The UI shows the last cloudflared output line. Common causes:

- outbound HTTPS to Cloudflare is blocked by a firewall, proxy, or DNS filter;
- Cloudflare returns `429` for too many quick-tunnel requests from the same network; wait and retry;
- the binary is present but cannot run on this platform.

You can run cloudflared manually to see the full log:

```sh
cloudflared tunnel --url http://127.0.0.1:8765 --no-autoupdate
```

The IPNexus server does not need any inbound port for a quick tunnel.

### 15.5 The URL returns 502 or times out

- Confirm IPNexus is running on the same port the server launched the tunnel for.
- The tunnel forwards to `127.0.0.1:<port>`; the server must be listening on that port.
- Restart the tunnel after changing the server port.

### 15.6 The banner does not appear

The server reports the tunnel only when `data/tunnel.json` is fresh (30 seconds) and the URL ends in `.trycloudflare.com`. Refresh the page; the client also polls every 20 seconds. Check `/api/meta` for the `tunnel` object.

### 15.7 The address stopped working

Any of these closes the tunnel and removes the address:

- **Close public tunnel** in the Supreme panel;
- locking supreme powers;
- owner logout;
- the 8-hour supreme activation expiring (watchdog, about 10 seconds);
- server shutdown;
- a cloudflared crash.

Start it again from the Supreme panel; the address is random and will be different.

### 15.8 Security expectations

The address is public while active and is intentionally published on every screen, including the sign-in and setup pages, so all users can see it. Authentication, rate limits, the setup code, and supreme-key checks still apply. No normal account has a start path in the UI or API, and the CLI has no start. Close the tunnel when finished; while it is open, the address is exposed by design. Cloudflare terminates TLS and can observe connection metadata. Someone with full control of the server operating system can still run cloudflared outside IPNexus; protect the host account.

---

## 16. Access log

`data/access.log` records the client IP, time, request line, status code, and user agent (if sent).

Examples:

```text
2026-11-29 17:10:27 127.0.0.1 "GET /api/meta HTTP/1.1" 200 -
2026-11-29 17:10:31 192.168.1.20 "GET / HTTP/1.1" 200 -
2026-11-29 17:10:35 192.168.1.20 "POST /api/login HTTP/1.1" 401 -
```

Diagnosis:

- No line from the phone: the request never reached the server.
- A line with 200 but no UI: browser rendering/JavaScript/cookie issue.
- 401: bad credentials or expired session.
- 403: permission, origin, banned, or not a member.
- 429: rate limit.
- 500: server bug; check the console traceback.

The log grows. Rotate or truncate it if disk space matters.

---

## 17. Resetting a development instance

Stop the server. Then:

```sh
mv data data-backup
mv keys keys-backup
```

Start again. This creates a fresh setup code, a fresh owner key, and a fresh encryption vault. Do not do this on a production installation without a backup. Old encrypted messages cannot be read with the new vault.

To reset only sessions, delete rows from the `sessions` table with SQLite; this logs everyone out but keeps accounts and rooms. Back up first.

---

## 18. Collecting a useful report

If you need help, include:

- operating system and Python version,
- exact command used to start the server,
- the full traceback (redact secrets),
- whether localhost and LAN IP work,
- the output of `/api/meta` and `/api/security`,
- the relevant lines of `data/access.log` and `data/security.log` (redact IPs if needed),
- browser and device,
- whether a VPN/proxy is active,
- whether the optional tunnel is on (`python tunnel.py --status`) and, if relevant, a redacted cloudflared log line.

Never include `keys/supreme.key`, `keys/vault.json`, passwords, session cookies, or a full database dump in a public issue. The vault decrypts private message history.
