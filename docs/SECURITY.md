# Security and Deployment

IPNexus is a small self-hosted chat server. It is designed for a trusted private network. This document states what it protects, what it does not protect, and how to deploy it without creating a false sense of security.

---

## 1. Assets

| Asset | Where it lives | Impact if compromised |
| --- | --- | --- |
| User passwords | PBKDF2 hashes in `data/ipnexus.db` | Account takeover if a weak password is cracked |
| Session tokens | SHA-256 hashes in the database; raw token in an HttpOnly cookie | Session hijack until expiry/logout |
| Supreme key | `keys/supreme.key` (plaintext bearer secret); SHA-256 hash in settings | Full owner powers if the owner account can also be accessed |
| Room passwords | PBKDF2 hashes in the rooms table | Private room access |
| Messages | Plain text in SQLite | Privacy loss for everyone in the room |
| Setup code | `data/setup_code.txt` before setup | Unauthorized first-owner creation if exposed before setup |
| Access log | `data/access.log` | Metadata leakage (IPs, URLs, timestamps) |

---

## 2. Trust boundaries

```text
[Browser] --HTTP/SSE--> [Python server] --> [SQLite file]
     |                        |
     |                        +--> [keys/supreme.key]
     |
     +-- cookies / localStorage (room id only)
```

- The browser is untrusted input.
- The LAN is not assumed to be safe; plain HTTP can be sniffed.
- The server host is trusted. Anyone with file-level access to the host owns the installation.
- The supreme key is a bearer secret. Possession is authority, subject to logging in as the owner.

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

- Setup creates `keys/supreme.key` and stores only its SHA-256 hash.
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

### 3.6 Rate limiting

Per-IP limits are applied to:

- setup attempts,
- registrations,
- login failures,
- room joins,
- room creation,
- message sends,
- supreme key imports.

These limits reduce casual brute force and spam. They are in-memory, per process, and are not a substitute for a reverse-proxy rate limit.

---

## 4. Known limitations

1. **Plain HTTP by default.** Credentials and messages are readable on the wire. Use TLS for anything beyond a trusted LAN.
2. **No end-to-end encryption.** The server can read messages.
3. **No SMS verification.** A phone number is only a login alias.
4. **No account recovery.** Forgetting a password locks the account out. Plan accordingly.
5. **Bearer key.** A leaked `supreme.key` plus owner access is full compromise. There is no second factor.
6. **No CSRF token.** The application relies on `SameSite=Lax`, JSON content types, and origin checks. This is reasonable for this small app but is not a formal anti-CSRF framework.
7. **No audit trail for moderation.** The access log records requests, not who muted whom in a human-readable audit table.
8. **No encryption at rest.** SQLite, logs, and the key file are plaintext on the host.
9. **Single process.** In-memory rate limits and presence are not shared across multiple server instances.
10. **Denial of service is possible.** A flood can exhaust threads, memory, or disk. Use a reverse proxy and OS limits if exposed.
11. **Room enumeration.** A determined attacker can try numbers within rate limits; the password remains a second factor.
12. **No message deletion.** Users cannot delete messages; SQLite file access is required for administrative removal.

---

## 5. Deployment checklist

### Private LAN (recommended)

- [ ] Server and clients on a trusted WPA2/WPA3 network.
- [ ] Host firewall allows TCP 8765 only from the LAN.
- [ ] No router port forwarding.
- [ ] No public tunnel.
- [ ] Owner password is unique and long.
- [ ] `keys/supreme.key` backed up offline.
- [ ] `data/` backed up separately.
- [ ] Untrusted guests are on a separate isolated network.

### Internet-facing

- [ ] TLS terminated by a trusted reverse proxy, or a valid certificate on the server.
- [ ] HTTP port not exposed directly to the internet.
- [ ] Reverse proxy rate limits and request size limits.
- [ ] Firewall allow-list or VPN where possible.
- [ ] Strong owner password; no reuse.
- [ ] Supreme key kept offline except when activating.
- [ ] Backups protected with disk encryption.
- [ ] Log monitoring and disk-space alerts.
- [ ] A plan for abuse reports and account removal.

---

## 6. Threat scenarios

### Stolen owner password, no key

The attacker can log in as the owner but cannot activate supreme powers, cannot bypass room locks, and cannot kick or mute. The owner may still be able to reset room passwords for rooms they created, because that is a creator permission bound to the account. Treat the owner account as sensitive even without the key.

### Stolen key, no owner password

The key alone activates nothing. The attacker needs an owner session. This is why the key is not a replacement for a strong password.

### Stolen database, no key file

Passwords are PBKDF2 hashes; sessions are hashed; the supreme key is only a hash. The attacker can attempt offline password cracking. Messages and metadata are readable. They cannot recover the supreme key from the hash.

### Stolen database and key file

Full compromise of that installation. Rotate the key by reinstalling if you can; otherwise there is no built-in key rotation in 1.0.0.

### Malicious room member

They can read messages in rooms they joined and send spam within rate limits. The supreme administrator can mute or kick them. There is no per-room admin role in 1.0.0 besides the creator's password reset.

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
- Access logs grow indefinitely unless rotated externally.
- Sessions expire after 30 days.
- Bans and mutes remain until unbanned/unmuted or the database is edited.
- There is no automatic message expiry.

If you need retention controls, add a scheduled SQLite cleanup appropriate for your deployment, and back up before changing data.

---

## 9. Hardening ideas (not included)

- Put IPNexus behind Caddy/Nginx with TLS, HSTS, and request limits.
- Use WireGuard/Tailscale instead of exposing a port.
- Run under a dedicated OS user with read-only access to everything except `data/` and `keys/`.
- Use full-disk encryption for the host and backups.
- Rotate the supreme key by creating a fresh installation and migrating users deliberately.
- Add an audit table for moderation actions.
- Add TOTP as a second factor for the owner.

These are deployment or future-version choices, not claims about 1.0.0.
