# HTTP API Reference

IPNexus 1.1.0 exposes a small JSON API used by its own browser client. The API is stable enough for scripts and diagnostics, but it is not a public federation protocol. All endpoints are same-origin and require the session cookie issued at login.

Base URL examples:

```text
http://127.0.0.1:8765
http://192.168.1.20:8765
https://chat.example.com        (only behind a TLS reverse proxy)
```

- Request and response bodies are UTF-8 JSON unless noted.
- Requests must send `Content-Type: application/json`.
- The session cookie is `HttpOnly` and `SameSite=Lax`.
- Unknown `/api/*` paths return `404` with `{"error": "...", "code": "not_found"}`.
- Errors use `{"error": "human readable message", "code": "machine_code"}` plus optional extra fields.

Example error:

```json
{"error": "Not a member of this room", "code": "not_member"}
```

The human-readable `error` strings are localized by the server; `code` is stable and language-neutral. Use `code` in automation.

---

## Authentication model

1. Complete first-run setup (`POST /api/setup`) or register (`POST /api/register`).
2. The server sets a cookie in the response.
3. Send the cookie on every subsequent request.
4. `GET /api/me` confirms the session.
5. Supreme powers are a separate, per-session flag activated by importing the key file.

There are no bearer tokens. Do not put the key file or password in a URL.

---

## Meta and session

### `GET /api/meta`

Public. Returns application metadata.

```json
{
  "app": "IPNexus",
  "version": "1.1.0",
  "setup_required": false,
  "lan_urls": ["http://192.168.1.20:8765"],
  "tunnel": {
    "active": false,
    "url": null
  },
  "port": 8765,
  "tls": false,
  "discovery_port": 39001,
  "supreme_hours": 8,
  "encryption": "HMAC-SHA256 CTR + ETM",
  "key_rotation": true,
  "file_transfer": true,
  "max_file_bytes": null,
  "file_note": "streamed at network speed, no artificial throttle"
}
```

`setup_required` is `true` only before the owner account exists. `max_file_bytes` is `null` because the application does not cap file size; the practical limit is free disk space minus the 64 MiB reserve.

`tunnel` reflects the optional Cloudflare quick tunnel. `active` becomes `true` only while the server-managed tunnel is running and its heartbeat in `data/tunnel.json` is fresh (30 seconds). `url` is the random `https://*.trycloudflare.com` address or `null`. **This endpoint is public:** while a tunnel is active, the URL is returned to every visitor, including unauthenticated callers, because the UI must publish it on the sign-in, setup, and in-app screens. When no tunnel is active, `active` is `false` and `url` is `null`, and the UI displays the tunnel-not-open state. The tunnel can be started only by the owner with active supreme powers through `POST /api/tunnel/start`; there is no CLI start. A stale, malformed, or unmanaged file is reported as inactive.

### `GET /api/me`

Requires a session.

```json
{
  "user": {
    "id": 1,
    "username": "owner",
    "display_name": "Owner",
    "is_owner": true,
    "frame": "supreme",
    "phone": "138****8000"
  },
  "supreme_active": false,
  "supreme_until": 0,
  "supreme_hours": 8,
  "key_present": true
}
```

`key_present` reports whether `keys/supreme.key` exists on the server. It does not mean the current session is activated.

---

## First-run setup

### `POST /api/setup`

Allowed only while no owner exists. Requires the setup code printed at startup.

Request:

```json
{
  "setup_code": "ABCD-EFGH",
  "username": "owner",
  "display_name": "Owner",
  "password": "at-least-6-characters",
  "phone": "13800138000"
}
```

`phone` is optional, but it is not SMS-verified; it is a login alias.

Response `200` sets the session cookie and returns the key text once:

```json
{
  "user": {"id": 1, "username": "owner", "display_name": "Owner", "is_owner": true, "frame": "supreme", "phone": "138****8000"},
  "supreme_active": false,
  "supreme_until": 0,
  "key_file": "IPNEXUS SUPREME KEY\n...\nkey: ...\n",
  "key_path": "/abs/path/keys/supreme.key",
  "key_filename": "<suggested download filename>"
}
```

After success the server deletes `data/setup_code.txt` and the database setup code.

Errors: `403 setup_done`, `403 setup_code`, `409 username_taken`, `409 phone_taken`, `429 rate`, `400` validation.

---

## Accounts

### `POST /api/register`

Requires setup to be complete. Max 10 registrations per IP per hour.

```json
{"username": "alice", "display_name": "Alice", "password": "secret123", "phone": ""}
```

Response `200` sets the cookie:

```json
{"user": {"id": 2, "username": "alice", "display_name": "Alice", "is_owner": false, "frame": "", "phone": ""}, "supreme_active": false, "supreme_until": 0}
```

Errors: `403 setup`, `409 username_taken`, `409 phone_taken`, `429 rate`.

### `POST /api/login`

```json
{"identifier": "alice", "password": "secret123"}
```

`identifier` may be a username or a bound phone number. On success the response shape matches registration. On failure: `401 bad_credentials`. After repeated failures: `429 rate`. Limits: 30 failures per IP per 10 minutes, 10 failures per identifier per 10 minutes.

### `POST /api/logout`

Deletes the current session and presence, keeps memberships. Returns `{"ok": true}` and clears the cookie.

### `POST /api/account/profile`

```json
{"display_name": "New name"}
```

Returns `{"ok": true, "display_name": "New name"}`. Live presence is updated and broadcast.

### `POST /api/account/phone`

```json
{"password": "current-password", "phone": "13900139000"}
```

Send `"phone": ""` to unbind. Returns `{"ok": true, "phone": "139****9000"}`.

### `POST /api/account/password`

```json
{"old_password": "old", "new_password": "new-secret"}
```

Returns `{"ok": true}`. All other sessions for this account are deleted; the current session stays valid.

---

## Supreme authority

### `POST /api/supreme/import`

Owner account only.

```json
{"key": "IPNEXUS SUPREME KEY\n...\nkey: ...\n"}
```

The server extracts the token, compares its SHA-256 with the stored hash, and sets `supreme_until` on the current session for 8 hours.

Success:

```json
{"ok": true, "supreme_active": true, "supreme_until": 1760000000}
```

Errors: `403 not_owner`, `403 bad_key`, `429 rate`.

The key is portable between machines but bound to the installation's stored hash. A key from another installation does not work.

### `POST /api/supreme/lock`

Owner account only. Clears the current session's supreme flag immediately and closes the public tunnel if it was open.

```json
{"ok": true, "supreme_active": false, "supreme_until": 0, "tunnel": {"active": false, "url": null}}
```

Supreme state is per session, not per account. Logging in elsewhere does not inherit it. Owner logout also closes the tunnel.

---

## Public tunnel (supreme only)

These endpoints are the only way to open the optional Cloudflare quick tunnel. Both require a session for the owner account **and** active supreme authority (`supreme_until > now`). Anonymous requests receive `401 auth`; normal users and room creators receive `403 not_owner`; the owner without an imported key receives `403 supreme`. The checks run on every call, independently of the UI.

### `POST /api/tunnel/start`

```json
{}
```

The server launches `cloudflared tunnel --url http://127.0.0.1:<port> --no-autoupdate` and waits up to 30 seconds for the random address. It finds the binary on `PATH`, in the project directory, in `tools/`, or via `CLOUDFLARED`.

Success:

```json
{
  "ok": true,
  "url": "https://quiet-river-1234.trycloudflare.com",
  "tunnel": {"active": true, "url": "https://quiet-river-1234.trycloudflare.com", "started_at": 1760000000}
}
```

Errors:

- `400 cloudflared_missing` — install cloudflared on the server host.
- `400 failed` — cloudflared exited; the message includes the last output line (for example a Cloudflare `429`).
- `400 timeout` — no address within 30 seconds.
- `409 active` / `409 starting` — one tunnel is already active or being started.

### `POST /api/tunnel/stop`

```json
{}
```

Closes the server-managed tunnel and removes `data/tunnel.json`.

```json
{"ok": true, "stopped": true, "tunnel": {"active": false, "url": null}}
```

Automatic close: the tunnel is stopped when supreme powers are locked, when the owner logs out, when no live session with `supreme_until > now` remains (watchdog checks every 10 seconds), or when the server shuts down. `tunnel.py --stop` is a local emergency stop only; `tunnel.py` has no start mode.

---

## Rooms

Room objects returned to clients:

```json
{
  "id": 1,
  "number": "482913",
  "number_hidden": false,
  "name": "World Lobby",
  "topic": "",
  "is_public": true,
  "online": 3,
  "members": 12,
  "joined": true,
  "mine": false,
  "unread": 0,
  "created_by": null,
  "created_by_name": "",
  "created_at": 1760000000
}
```

- `number` is masked as `••••••` when the viewer is not a member, not the creator, not supreme, and the room is private.
- `online` counts distinct accounts with an open SSE stream.
- `members` counts account memberships.
- `topic` is the room announcement, up to 200 characters.
- `unread` is the count of messages newer than the viewer's read marker, excluding the viewer's own messages. It is `0` for non-members.

### `GET /api/rooms`

Returns all rooms and the public lobby id:

```json
{"rooms": [ ... ], "lobby_id": 1}
```

### `POST /api/rooms`

Create a private room. Max 10 rooms per account; 10 creations per account per hour.

```json
{"name": "Project room"}
```

Response:

```json
{
  "room": {"id": 7, "number": "482913", "number_hidden": false, "name": "Project room", "is_public": false, "online": 0, "members": 1, "joined": true, "mine": true, "created_by": 2, "created_by_name": "Alice", "created_at": 1760000000},
  "password": "Ab3xY9Qz"
}
```

The room number and password are shown once. Store them before closing the dialog. The response also contains a localized confirmation message. The password can later be reset by the creator or the supreme administrator.

### `POST /api/rooms/join`

Join by number and password:

```json
{"number": "482913", "password": "Ab3xY9Qz"}
```

Join by id (used for lobby and rooms already known):

```json
{"room_id": 1}
```

Rules:

- Public lobby: no password.
- Private room: number + password unless already a member.
- Activated supreme administrator: may join a private room without the password; response contains `"bypass": true`.
- Banned account: `403 banned`, even with the correct password.
- Password is not required again for an existing membership.

Success:

```json
{"room": { ... }, "bypass": false}
```

Errors: `400 bad_number`, `403 bad_room_password`, `403 banned`, `403 need_credentials`, `404 room_not_found`, `429 rate`.

### `POST /api/rooms/{id}/leave`

Removes the account's membership. Returns `{"ok": true}`. It does not delete messages or the room.

### `POST /api/rooms/{id}/reset_password`

Room creator or activated supreme administrator.

```json
{"ok": true, "password": "NewPass9", "room_id": 7}
```

`400 public` for the lobby.

---

## Messages

### `GET /api/rooms/{id}/messages[?after=<id>][&before=<id>][&around=<id>]`

Requires membership. Returns messages in ascending order.

- No parameter: the latest 200 messages.
- `after=<id>`: up to 500 messages with a higher id.
- `before=<id>`: up to 200 messages with a lower id.
- `around=<id>`: 51 messages at or before the anchor plus 50 after it. Used by search result jump.

```json
{
  "messages": [
    {
      "id": 41,
      "room_id": 1,
      "text": "Hello",
      "encrypted": true,
      "created_at": 1760000000,
      "user_id": 2,
      "username": "alice",
      "display_name": "Alice",
      "is_owner": false,
      "frame": "",
      "file": null
    }
  ]
}
```

Message text is decrypted transparently for authorized room members. `encrypted` reports whether the stored row uses the `enc:v1:` envelope. `file` is either `null` or:

```json
{"id": 9, "name": "report.pdf", "size": 1234567, "mime": "application/pdf", "sha256": "…", "downloads": 3, "url": "/api/files/9"}
```

### `GET /api/rooms/{id}/search?q=<text>&limit=<n>`

Requires membership. Server-side search across the newest 4,000 messages in the room; matches message text and attachment filename, case-insensitively.

- `q`: 1–80 characters.
- `limit`: 1–100, default 50.

```json
{
  "q": "budget",
  "scanned": 4000,
  "messages": [
    {"id": 41, "created_at": 1760000000, "user_id": 2, "display_name": "Alice", "is_owner": false, "text": "budget plan", "file": null}
  ]
}
```

`text` in each hit is a snippet up to 240 characters. File-only hits use a file label as the snippet. Errors: `403 not_member`, `400 empty_query`, `400 query_too_long`.

### `POST /api/rooms/{id}/read`

Requires membership. Upserts the caller's read marker; the value is clamped to the room's latest message id, and the stored value never decreases.

```json
{"last_id": 42}
```

Response: `{"ok": true, "last_id": 42}`. This clears the `unread` count for the room up to that id.

### `POST /api/rooms/{id}/topic`

Room creator or activated supreme administrator. Sets the announcement; control characters are stripped and the result is limited to 200 characters.

```json
{"topic": "Release freeze at 18:00"}
```

Response: `{"ok": true, "room_id": 7, "topic": "Release freeze at 18:00"}`. Broadcasts SSE `roominfo`. Errors: `403` for other members, `404` for an unknown room.

### `POST /api/rooms/{id}/messages`

```json
{"text": "Hello"}
```

Limits: 1-2000 characters after trimming; no NUL; 12 messages per account per room per 10 seconds.

Response `200`:

```json
{"message": {"id": 42, "room_id": 1, "text": "Hello", "created_at": 1760000000, "user_id": 2, "username": "alice", "display_name": "Alice", "is_owner": false, "frame": ""}}
```

Errors: `403 not_member`, `403 mute` (with `muted_until`), `429 rate`, `400 empty`, `400 too_long`.

---

## Files

### `POST /api/rooms/{id}/files`

Requires membership. Raw streaming upload; **not JSON and not multipart**.

Headers:

```text
Content-Type: application/octet-stream
Content-Length: <exact byte count>
X-File-Name: <percent-encoded filename>
X-File-Mime: <optional MIME type>
```

The request body is the file itself. `Transfer-Encoding: chunked` is rejected with `411`. If the declared body is incomplete, the connection is closed and the temporary file is removed.

Server behavior:

- refuses if accepting the file would leave less than 64 MiB free (`507 disk_full`);
- streams to `data/uploads/<random>.part.<random>` in 1 MiB chunks;
- computes SHA-256 while streaming;
- fsyncs, atomically renames, inserts a `files` row and a ciphertext message row, broadcasts SSE `message`;
- returns the new message and file metadata.

```json
{
  "message": {"id": 43, "room_id": 1, "text": "", "encrypted": true, "created_at": 1760000000, "user_id": 2, "username": "alice", "display_name": "Alice", "is_owner": false, "frame": "", "file": {...}},
  "file": {"id": 9, "name": "report.pdf", "size": 1234567, "mime": "application/pdf", "sha256": "…", "downloads": 0, "url": "/api/files/9"}
}
```

There is no application-level size cap. Disk space is the limit. Filenames are stripped of path components and control characters, truncated to 180 characters, and stored only as metadata. File bytes are not encrypted at rest.

### `GET /api/files/{file_id}`

Requires membership in the file's room.

- No `Range`: `200` with the full body, `Content-Length`, `Content-Disposition`, `Accept-Ranges: bytes`.
- Valid `Range: bytes=start-end`, `bytes=start-`, or `bytes=-suffix`: `206` with `Content-Range: bytes start-end/total` and the partial body.
- Invalid or unsatisfiable range: `416` with `Content-Range: bytes */total`.
- Missing stored bytes: `410 file_missing`.
- Increments the download counter after a successful response.

---

## Members and moderation

### `GET /api/rooms/{id}/members`

Requires membership.

```json
{
  "members": [
    {"id": 1, "username": "owner", "display_name": "Owner", "is_owner": true, "online": true, "sessions": 1, "muted_until": 0, "frame": "supreme"}
  ]
}
```

`online` means at least one SSE connection; `sessions` counts connections. `muted_until` is `0` when not muted or when the mute is permanent.

### `GET /api/rooms/{id}/moderation`

Supreme session only. Returns current bans and active mutes:

```json
{
  "bans": [{"user_id": 3, "created_at": 1760000000, "username": "bob", "display_name": "Bob", "by_name": "Owner"}],
  "mutes": [{"user_id": 4, "until_ts": 1760003600, "created_at": 1760000000, "username": "carol", "display_name": "Carol", "by_name": "Owner"}]
}
```

### `POST /api/rooms/{id}/kick`

Supreme session only.

```json
{"user_id": 3}
```

Removes membership, clears mutes, adds a ban, disconnects presence, and sends a `kicked` event. Returns `{"ok": true}`.

Errors:

- `403 owner_immune` — target is the owner.
- `400 self` — target is yourself.
- `403 not_in_room` — the supreme account has not entered this room.
- `404 no_user`, `404 room_not_found`.

### `POST /api/rooms/{id}/mute`

Supreme session only.

```json
{"user_id": 4, "minutes": 10}
```

`minutes: 0` means permanent. Maximum 525600 (one year). Returns `{"ok": true, "until_ts": 1760003600}` (0 for permanent).

Errors include `404 not_in_room` when the target has no membership.

### `POST /api/rooms/{id}/unmute`

```json
{"user_id": 4}
```

Returns `{"ok": true}`.

### `POST /api/rooms/{id}/unban`

```json
{"user_id": 3}
```

Returns `{"ok": true}`.

All moderation endpoints require an activated supreme session. Every attempt against the owner is refused server-side, including by another owner session.

---

## Live events (SSE)

### `GET /api/events?room=<id>`

Requires membership. Response is `text/event-stream`.

Initial bytes:

```text
retry: 3000

event: hello
data: {"room_id":1,"user_id":2}
```

Events:

| Event | Data | Meaning |
| --- | --- | --- |
| `hello` | `{"room_id", "user_id"}` | Stream established |
| `message` | `{"message": {...}}` | New chat message |
| `presence` | `{"members": [...]}` | Member list or online state changed |
| `kicked` | `{"room_id", "by", "text"}` | You were removed and banned |
| `muted` | `{"room_id", "until_ts", "by"}` | You were muted |
| `unmuted` | `{"room_id"}` | Your mute was cleared |
| `roominfo` | `{"room_id", "topic"}` | Room announcement changed |
| `security` | security status object | Key rotation or security status change |

File messages use the normal `message` event with a non-null `file` object.

A comment line `: ping` is sent every 15 seconds to keep intermediaries alive. Clients should reconnect with backoff and reload messages after reconnecting.

---

## LAN discovery

### `POST /api/discover`

Requires a session. Opens a short UDP broadcast on port 39001 and collects replies for a few seconds.

```json
{
  "servers": [
    {"ip": "192.168.1.20", "port": 8765, "name": "IPNexus", "version": "1.1.0", "url": "http://192.168.1.20:8765"}
  ]
}
```

Discovery is LAN-only. Routers normally do not forward the broadcast. It is not a public directory.

---

## Security and key rotation

### `GET /api/security`

Requires a session.

```json
{
  "enabled": true,
  "cipher": "HMAC-SHA256 CTR + HMAC-SHA256 Encrypt-then-MAC",
  "kdf": "HKDF-SHA256",
  "generation": 7,
  "active_key": "a1b2c3d4",
  "keys_retained": 3,
  "rotated_at": 1760000000,
  "last_reason": "interval:311s",
  "watch_files": 42,
  "watch_interval_ms": 700,
  "auto_rotation_seconds": [180, 420],
  "trigger": "read/copy/open/modify + startup + interval + manual",
  "at_rest": "message text",
  "transport": "HTTP (use TLS on untrusted networks)",
  "supreme_key_rotates": false,
  "initial_error": ""
}
```

### `POST /api/security/rotate`

Requires an **activated supreme** session. Body `{}`. Generates a new master key and data key, retains old data keys still referenced by stored messages, writes `keys/vault.json`, broadcasts SSE `security`, and returns `{"security": {...}}`. A normal user receives `403 supreme`.

Rotation also runs automatically every 180–420 seconds and when the project file watcher observes a read/copy/open/modify/add/remove. See [SECURITY.md](SECURITY.md) for limits.

---

## Toolbox

All toolbox endpoints require a session.

### `GET /api/tool/ping`

Returns `{"pong": <epoch_ms>, "server_time": <unix_seconds>, "uptime": <seconds>}`. Cheap latency probe; `pong` is a millisecond timestamp, not a second timestamp.

### `GET /api/tool/stats`

Returns aggregate server counts and security status:

```json
{
  "app": "IPNexus",
  "version": "1.1.0",
  "uptime": 3600,
  "server_time": 1760000000,
  "client_ip": "192.168.1.30",
  "port": 8765,
  "tls": false,
  "lan_urls": ["http://192.168.1.20:8765"],
  "counts": {"users": 4, "rooms": 3, "messages": 120, "files": 2, "file_bytes": 1234567, "memberships": 9, "sessions": 5},
  "online_sessions": 2,
  "disk": {"total": 500000000000, "used": 100000000000, "free": 400000000000, "percent": 20.0},
  "db_bytes": 65536,
  "security": {"generation": 7, "active_key": "a1b2c3d4"},
  "discovery_port": 39001
}
```

No usernames, message text, or file names are included. `disk` describes the volume containing the data directory, not only uploads.

### `POST /api/tool/portcheck`

```json
{"host": "192.168.1.20", "port": 8765}
```

Resolves the host and connects over TCP. Every resolved address must be private, loopback, or link-local; public, multicast, and unspecified addresses are refused. Rate limit: 24 per account per minute.

```json
{"ok": true, "reachable": true, "host": "192.168.1.20", "port": 8765, "address": "192.168.1.20", "latency_ms": 3.01}
```

### `POST /api/tool/speedtest`

Raw upload speed test. Body is arbitrary bytes with `Content-Length`; maximum 64 MiB; 12 per account per minute. Returns measured bytes, seconds, and bytes per second. Nothing is stored.

### `GET /api/tool/speedtest?bytes=<n>`

Download speed test. Returns random bytes up to 64 MiB; 20 per account per minute. Nothing is stored.

### `GET /api/tool/qr?text=<url>`

Requires a session. Returns `image/svg+xml` with a QR code. Payload limit is roughly 230 bytes (QR versions 1–9). `Cache-Control: no-store`.

---

## Rate limits and cookies

| Action | Limit |
| --- | --- |
| Setup attempts | 10 per IP per 10 minutes |
| Registrations | 10 per IP per hour |
| Login failures | 30 per IP and 10 per identifier per 10 minutes |
| Room joins | 40 per IP per 10 minutes |
| Room creation | 10 per account per hour |
| Messages | 12 per account per room per 10 seconds |
| Supreme key imports | 20 per account per hour |
| Toolbox port checks | 24 per account per minute |
| Toolbox speed uploads | 12 per account per minute |
| Toolbox speed downloads | 20 per account per minute |

Cookie attributes: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` equal to the session lifetime. With `--cert/--key`, `Secure` is added.

CSRF: state-changing requests are checked against `Origin`/`Host`; requests with a foreign origin are rejected with `403 origin`. JSON content type is required for POST bodies.

---

## Debugging with the API

Set `COOKIE` after login:

```sh
curl -i -c cookie.txt -H "Content-Type: application/json" \
  -d '{"identifier":"alice","password":"secret123"}' \
  http://127.0.0.1:8765/api/login

curl -b cookie.txt http://127.0.0.1:8765/api/me
curl -b cookie.txt http://127.0.0.1:8765/api/rooms
```

Watch events:

```sh
curl -N -b cookie.txt "http://127.0.0.1:8765/api/events?room=1"
```

Send a message:

```sh
curl -b cookie.txt -H "Content-Type: application/json" \
  -d '{"text":"hello from curl"}' \
  http://127.0.0.1:8765/api/rooms/1/messages
```

Do not test against a production database with destructive moderation calls unless you intend to ban real accounts.
