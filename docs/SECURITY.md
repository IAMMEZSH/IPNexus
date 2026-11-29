# Security and Deployment

IPNexus is a small self-hosted chat server. It is designed for a trusted private network. This document states what it protects, what it does not protect, and how to deploy it without creating a false sense of security.

---

## 1. Assets

| Asset | Where it lives | Impact if compromised |
| --- | --- | --- |
| User passwords | PBKDF2 hashes in `data/ipnexus.db` | Account takeover if a weak password is cracked |
| Session tokens | SHA-256 hashes in the database; raw token in an HttpOnly cookie | Session hijack until expiry/logout |
| Owner file | `keys/owner.tsowner` (plaintext bearer secret); SHA-256 hash in settings | Full owner powers if the owner account can also be accessed |
| Room passwords | PBKDF2 hashes in the rooms table | Private room access |
| Message text | `enc:v1:` ciphertext in SQLite, data keys in `keys/vault.json` | Privacy loss if the database and vault are both stolen |
| File bytes | Plain files under `data/uploads/` | Anyone with the bytes can read the file |
| Encryption vault | `keys/vault.json` (master key + wrapped data keys) | Decrypts all retained message keys |
| Setup code | `data/setup_code.txt` before setup | Unauthorized first-owner creation if exposed before setup |
| Access and security logs | `data/access.log`, `data/security.log` | Metadata leakage (IPs, URLs, timestamps, rotation reasons) |

---

## 2. Trust boundaries

```text
[Browser] --HTTP/SSE--> [Python server] --> [SQLite file]
     |                        |
     |                        +--> [keys/owner.tsowner]  owner activation
     |                        +--> [keys/vault.json]   at-rest message keys
     |                        +--> [data/uploads/]     plain file bytes
     |
     +-- cookies / localStorage (room id, preferences)
```

- The browser is untrusted input.
- The LAN is not assumed to be safe; plain HTTP can be sniffed.
- The server host is trusted. Anyone with file-level access to the host owns the installation.
- The owner file is a bearer secret. Possession is authority, subject to logging in as the owner.
- The vault master key is stored on the same host; at-rest encryption protects a stolen database that does not include the vault, not a compromised running host.
- The optional quick tunnel is a **public ingress** while it runs. Cloudflare terminates TLS and forwards requests to the loopback server. It can be opened and closed only by the owner account with an active supreme session (imported key file); the API re-checks this on every call, the UI hides the controls from everyone else, and the tunnel closes automatically on lock, logout, supreme expiry, or server shutdown. The random URL is a capability to reach the login page, not an authentication bypass: sessions, rate limits, setup code, and supreme-key checks still apply. When the tunnel is off, no ingress exists.

---

## 3. Implemented controls

### 3.1 Password storage

- PBKDF2-HMAC-SHA256.
- Random per-password salt.
- A high iteration count.
- Constant-time verification with `hmac.compare_digest`.
- Passwords are never logged or returned by the API.

### 3.2 Sessions

- 32 random bytes from `secrets.token_urlsafe`.
- Only the SHA-256 hash is stored.
- Cookie flags: `HttpOnly`, `SameSite=Lax`, `Path=/`, 30-day `Max-Age`; `Secure` is added under TLS.
- Logout deletes the session row.
- Password change deletes all other sessions.
- Expired sessions are cleaned at startup and when the server checks them.

### 3.3 Supreme authority

- Setup creates `keys/owner.tsowner` and stores only its SHA-256 hash.
- Import compares hashes with `hmac.compare_digest`.
- Activation is stored as `supreme_until` on the session, limited to 8 hours.
- The server checks `is_owner`, active `supreme_until`, and target identity on every moderation call.
- There is no environment variable, command-line flag, debug endpoint, or console command that grants supreme authority.
- The owner account is immune to kick and mute at the API layer.

### 3.4 Rooms

- Private room numbers are random 6-digit values.
- Room passwords are 8 characters from a fixed alphabet and are stored as PBKDF2 hashes.
- A private room requires both the number and the password.
- The room number is masked for non-members.
- A wrong room number and a wrong password both return the same generic error.
- Join attempts are rate-limited per client IP.
- Kicks create a per-room ban that survives logout/login.

### 3.5 HTTP

- `Content-Security-Policy` restricts scripts to the same origin.
- `X-Content-Type-Options: nosniff`.
- `Referrer-Policy: no-referrer`.
- JSON APIs reject non-JSON bodies.
- State-changing POSTs validate the `Origin`/`Referer` when present.
- Static file paths are resolved under `web/`; traversal is rejected.
- `keys/` and `data/` are not served by the static handler.

### 3.6 Message encryption at rest

- Construction: HKDF-SHA256 for key derivation; HMAC-SHA256 counter-mode keystream for encryption; HMAC-SHA256 Encrypt-then-MAC tag. This is a custom composition, not a standard AEAD library.
- Envelope: `enc:v1:<key_id>:<nonce_b64>:<tag_b64>:<cipher_b64>`.
- Each message gets a fresh random 16-byte nonce.
- The tag is verified with `hmac.compare_digest` before decryption. Tampered rows are reported as unreadable, not returned as corrupted plaintext.
- `keys/vault.json` stores the master key and each data key wrapped with the master. The vault is written atomically and `0600` on POSIX.
- Rotation generates a new master key and data key every 180–420 seconds, on project file access/modification, and on manual supreme request. Old keys are retained only while referenced by stored messages.
- Migration encrypts pre-existing plaintext message rows at startup.

Limits: file bytes, filenames, usernames, room names, topics, timestamps, and the vault itself are not covered by this layer. The running server holds plaintext in memory. This is not end-to-end encryption. The file watcher is best-effort: on Windows volumes with last-access updates disabled, a pure read may not be observed, although writes, additions, and removals are. Scheduled rotation is independent.

### 3.7 File transfer controls

- Upload and download require authenticated membership in the target room.
- Raw streaming upload, not multipart; 1 MiB chunks; constant memory.
- The server refuses a file that would leave less than 64 MiB free (`507 disk_full`).
- The body is written to a hidden `.part` file, fsynced, and atomically renamed. A failed upload leaves no visible `files` row.
- SHA-256 is computed while streaming and stored for verification.
- Filenames are stripped of path separators and control characters, normalized, and truncated to 180 characters. Stored names are random.
- Downloads support `Range` and return `206`/`416` correctly; the server streams from disk.
- File bytes are **not** encrypted at rest and are not scanned for malware. Do not accept files from untrusted users on a host you care about.

### 3.8 Rate limiting

Per-IP limits are applied to:

- setup attempts,
- registrations,
- login failures,
- room joins,
- room creation,
- message sends,
- owner-file imports,
- toolbox port checks,
- toolbox speed-test uploads and downloads.

These limits reduce casual brute force and spam. They are in-memory, per process, and are not a substitute for a reverse-proxy rate limit.

### 3.9 Supreme-only public tunnel

- `POST /api/tunnel/start` and `POST /api/tunnel/stop` require a valid session for the owner account **and** active supreme authority (`supreme_until > now`, granted only by importing `keys/owner.tsowner`). Anonymous users get `401`; normal users and room creators get `403`.
- The web controls are rendered only inside the Supreme panel when both conditions are true. Hiding the UI is cosmetic; the server check is authoritative and runs on every call.
- There is no command-line start. `tunnel.py` refuses to open a tunnel and only reports status or performs a local emergency stop.
- The tunnel closes automatically when the owner locks supreme powers, logs out, loses the last active supreme session, the 8-hour activation expires (watchdog, about 10 seconds), or the server exits. The child cloudflared process is terminated, not left as an orphan.
- State is written to `data/tunnel.json` with a 5-second heartbeat; `/api/meta` exposes the URL only while the heartbeat is fresh (30 seconds). The URL is a **public field**: every visitor, including unauthenticated visitors on the sign-in and setup pages, receives it so the project can publish the tunnel to everyone. When no tunnel is active, the same UI displays the tunnel-not-open state.
- Start and stop events are recorded in `security.log` with the owner username and process id, never with cookies or passwords.
- Boundary: this controls every path inside IPNexus. A person with full OS-level access to the host can always run `cloudflared` themselves; no application can prevent that. Host access is already equivalent to full compromise in the threat model.

---

## 4. Known limitations

1. **Plain HTTP by default.** Credentials and messages are readable on the wire. Use TLS for anything beyond a trusted LAN.
2. **No end-to-end encryption.** The server can read messages.
3. **No SMS verification.** A phone number is only a login alias.
4. **No account recovery.** Forgetting a password locks the account out. Plan accordingly.
5. **Bearer key.** A leaked `owner.tsowner` plus owner access is full compromise. There is no second factor. The activated owner can rotate the file from the Supreme panel; rotation issues a new random key and makes every previous copy useless immediately.
6. **No CSRF token.** The application relies on `SameSite=Lax`, JSON content types, and origin checks. This is reasonable for this small app but is not a formal anti-CSRF framework.
7. **No audit trail for moderation.** The access log records requests, not who muted whom in a human-readable audit table.
8. **Partial encryption at rest only.** Message text is encrypted, but file bytes, filenames, usernames, room names/topics, logs, the vault, and the owner file are plaintext on the host.
9. **Custom crypto composition.** The keystream/MAC construction is implemented with the standard library and tested against known behavior, but it is not a formally audited AEAD library. Do not treat it as equivalent to age, libsodium, or TLS.
10. **Watcher is best-effort.** Reads may not be observed on Windows volumes with last-access updates disabled. Writes/additions/removals and scheduled rotation still work. It is not an access-control boundary.
11. **Single process.** In-memory rate limits and presence are not shared across multiple server instances.
12. **Denial of service is possible.** A flood can exhaust threads, memory, or disk. Uploads are bounded by a 64 MiB disk reserve but can still fill the remaining volume. Use a reverse proxy and OS limits if exposed.
13. **Room enumeration.** A determined attacker can try numbers within rate limits; the password remains a second factor.
14. **No message or file deletion.** Users cannot delete messages or uploaded files; SQLite/filesystem access is required for administrative removal.
15. **No malware scanning.** Uploaded files are stored and served as-is. The browser can also be tricked into downloading an HTML/SVG file; `Content-Disposition: attachment` is used, but do not trust unknown files.
16. **Host-level tunnel bypass.** IPNexus exposes no tunnel start to normal accounts and no CLI start at all, but anyone who fully controls the server operating system can run cloudflared independently. Protect the host account and disk.

---

## 5. Deployment checklist

### Private LAN (recommended)

- [ ] Server and clients on a trusted WPA2/WPA3 network.
- [ ] Host firewall allows TCP 8765 only from the LAN.
- [ ] No router port forwarding.
- [ ] Optional tunnel is off: `python tunnel.py --status` reports `Tunnel: OFF`. Only the owner with active supreme powers can open it. While it is on, the random address is intentionally published to every visitor in the UI; close it when finished.
- [ ] Owner password is unique and long.
- [ ] `keys/owner.tsowner` backed up offline.
- [ ] `keys/vault.json` backed up with the database; without it, message text is unrecoverable.
- [ ] `data/` including `uploads/` backed up separately.
- [ ] Untrusted guests are on a separate isolated network.
- [ ] Upload quota and disk-space monitoring are in place; the 64 MiB reserve is not a quota.

### Internet-facing

- [ ] TLS terminated by a trusted reverse proxy, or a valid certificate on the server.
- [ ] HTTP port not exposed directly to the internet.
- [ ] Reverse proxy rate limits and request size limits.
- [ ] Firewall allow-list or VPN where possible.
- [ ] Strong owner password; no reuse.
- [ ] Owner file kept offline except when activating.
- [ ] Backups protected with disk encryption.
- [ ] Log monitoring and disk-space alerts.
- [ ] A plan for abuse reports and account removal.

For the optional quick tunnel specifically:

- [ ] Start it only from the Supreme panel when needed; close it with the panel button, lock supreme powers, or `python tunnel.py --stop`.
- [ ] Expect the random address to be visible to everyone in the project while it is active; this is a deliberate product requirement, not a leak. It changes on every start.
- [ ] Remember that Cloudflare terminates TLS and can observe connection metadata.
- [ ] Keep the owner password strong; the public login page is reachable by anyone with the address.
- [ ] Use a named tunnel or your own reverse proxy for stable, long-running public service.

---

## 6. Threat scenarios

### Stolen owner password, no owner file

The attacker can log in as the owner but cannot activate supreme powers, cannot bypass room locks, and cannot kick or mute. The owner may still be able to reset room passwords for rooms they created, because that is a creator permission bound to the account. Treat the owner account as sensitive even without the key.

### Stolen owner file, no owner password

The key alone activates nothing. The attacker needs an owner session. This is why the key is not a replacement for a strong password.

### Stolen database, no vault and no owner file

Passwords are PBKDF2 hashes; sessions are hashed; the owner file is only a hash. The attacker can attempt offline password cracking. Message text is ciphertext without `keys/vault.json`; metadata (who, when, room, filenames, sizes) is still readable. They cannot recover the owner file from the hash.

### Stolen database and vault, no owner file

The attacker can decrypt retained message text offline. They cannot use the vault to become owner or activate supreme powers. Treat this as a message-history breach and rotate the vault only if you accept losing old history; manual rotation keeps referenced keys, so it does not erase history by itself.

### Stolen database, vault, and owner file

Full compromise of that installation. If the owner file leaked, rotate it from the Supreme panel: a brand-new random key is issued and every previous copy stops matching immediately. If the whole host is compromised, rebuild the installation and migrate deliberately. The vault rotates automatically; the owner file rotates only on your command.

### Malicious room member

They can read messages and download files in rooms they joined, upload files, and send spam within rate limits. The supreme administrator can mute or kick them. There is no per-room admin role in 1.1.0 besides the creator's password reset and topic edit. An uploaded file is not scanned; a malicious HTML/SVG file is served with `Content-Disposition: attachment`, but users should still treat unknown files as untrusted.

### Network sniffer on the LAN

Plain HTTP exposes cookies and messages. Use TLS or a trusted network.

---

## 7. Reporting a vulnerability

Do not publish an exploitable issue before the maintainer has had a chance to respond. Use the repository's private security advisory or a direct maintainer contact if one is listed. Include:

- affected version,
- reproduction steps,
- impact,
- suggested fix if known.

There is no bug bounty program.

---

## 8. Data retention

- Messages are retained until the database is deleted or edited manually.
- Uploaded files are retained until `data/uploads/` and their metadata rows are removed administratively.
- Access and security logs grow indefinitely unless rotated externally.
- Sessions expire after 30 days.
- Bans and mutes remain until unbanned/unmuted or the database is edited.
- Read markers and room topics remain until the room or account is removed.
- There is no automatic message expiry.

If you need retention controls, add a scheduled SQLite cleanup appropriate for your deployment, and back up before changing data.

---

## 9. Hardening ideas (not included)

- Put IPNexus behind Caddy/Nginx with TLS, HSTS, and request limits.
- Use WireGuard/Tailscale instead of exposing a port.
- Run under a dedicated OS user with read-only access to everything except `data/` and `keys/`.
- Use full-disk encryption for the host and backups.
- Rotate the owner file from the Supreme panel; rebuild the installation if the whole host was compromised.
- Add an audit table for moderation actions.
- Add TOTP as a second factor for the owner.

These are deployment or future-version choices, not claims about 1.1.0.
