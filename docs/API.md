# HTTP API Reference

IPNexus 1.0.0 exposes a small JSON API used by its own browser client. The API is stable enough for scripts and diagnostics, but it is not a public federation protocol. All endpoints are same-origin and require the session cookie issued at login.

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
  "version": "1.0.0",
  "setup_required": false,
  "lan_urls": ["http://192.168.1.20:8765"],
  "discovery_port": 39001,
  "supreme_hours": 8
}
```

`setup_required` is `true` only before the owner account exists.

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

Owner account only. Clears the current session's supreme flag immediately.

```json
{"ok": true, "supreme_active": false, "supreme_until": 0}
```

Supreme state is per session, not per account. Logging in elsewhere does not inherit it.

---

## Rooms

Room objects returned to clients:

```json
{
  "id": 1,
  "number": "482913",
  "number_hidden": false,
  "name": "World Lobby",
  "is_public": true,
  "online": 3,
  "members": 12,
  "joined": true,
  "mine": false,
  "created_by": null,
  "created_by_name": "",
  "created_at": 1760000000
}
```

- `number` is masked as `••••••` when the viewer is not a member, not the creator, not supreme, and the room is private.
- `online` counts distinct accounts with an open SSE stream.
- `members` counts account memberships.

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

### `GET /api/rooms/{id}/messages[?after=<id>]`

Requires membership.

- Without `after`: the latest 200 messages in ascending order.
- With `after`: up to 500 messages with a higher id, ascending.

```json
{
  "messages": [
    {
      "id": 41,
      "room_id": 1,
      "text": "Hello",
      "created_at": 1760000000,
      "user_id": 2,
      "username": "alice",
      "display_name": "Alice",
      "is_owner": false,
      "frame": ""
    }
  ]
}
```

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

A comment line `: ping` is sent every 15 seconds to keep intermediaries alive. Clients should reconnect with backoff and reload messages after reconnecting.

---

## LAN discovery

### `POST /api/discover`

Requires a session. Opens a short UDP broadcast on port 39001 and collects replies for a few seconds.

```json
{
  "servers": [
    {"ip": "192.168.1.20", "port": 8765, "name": "IPNexus", "version": "1.0.0", "url": "http://192.168.1.20:8765"}
  ]
}
```

Discovery is LAN-only. Routers normally do not forward the broadcast. It is not a public directory.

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
