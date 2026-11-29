# Platform Guide

Every command in this guide assumes the project folder is named `IPNexus`. Adjust the path if you renamed it.

The server has **no third-party Python packages**. Python 3.9 or newer is the only runtime requirement. The browser UI has no build step.

Default address: `http://127.0.0.1:8765` on the server machine.
Default listening port: `8765` (`0.0.0.0`, all interfaces).
LAN discovery port: `39001/UDP`.

---

## 1. Before you start

### 1.1 Check Python

| Platform | Command | Expected |
| --- | --- | --- |
| Windows (cmd) | `python --version` | Python 3.9.x or newer |
| Windows (py launcher) | `py -3 --version` | Python 3.9.x or newer |
| Linux | `python3 --version` | Python 3.9.x or newer |
| macOS | `python3 --version` | Python 3.9.x or newer |
| Termux | `python --version` | Python 3.9.x or newer |
| iSH | `python3 --version` | Python 3.9.x or newer |

If the command is missing, install Python using the section for your platform.

### 1.2 Check the files

```text
server.py
web/index.html
web/app.js
web/styles.css
```

All four files are required. `data/` and `keys/` are created automatically on first run.

---

## 2. Windows 10 / 11

### 2.1 Install Python

1. Download Python 3.9+ from <https://www.python.org/downloads/windows/>.
2. Run the installer.
3. Tick **Add python.exe to PATH** on the first screen.
4. Choose **Install Now**.
5. Open a new Command Prompt and run:

```bat
python --version
```

If `python` opens the Microsoft Store, disable the app execution alias or use:

```bat
py -3 --version
```

### 2.2 Start the server

Double-click:

```text
start-windows.bat
```

The launcher uses `python` when available, otherwise `py -3`. It passes any arguments to `server.py`.

Command Prompt:

```bat
cd /d "%USERPROFILE%\Desktop\IPNexus"
python server.py
```

PowerShell:

```powershell
Set-Location "$env:USERPROFILE\Desktop\IPNexus"
python .\server.py
```

Useful options:

```bat
python server.py --port 8800
python server.py --no-browser
python server.py --data-dir D:\IPNexusData
python server.py --keys-dir D:\IPNexusKeys
```

### 2.3 Find the LAN address

```bat
ipconfig
```

Look for the active Wi-Fi or Ethernet adapter and its **IPv4 Address**, for example `192.168.1.20`. Do not use `169.254.x.x` (link-local) or `172.x.x.x` from a virtual switch unless you know it is the correct network.

PowerShell:

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' } |
  Select-Object IPAddress, InterfaceAlias
```

### 2.4 Open the firewall (administrator)

The first time Python listens, Windows may show a firewall prompt. Allow **Private networks** at minimum. To create an explicit rule for TCP 8765, open an elevated Command Prompt:

```bat
netsh advfirewall firewall add rule name="IPNexus TCP 8765" dir=in action=allow protocol=TCP localport=8765 profile=private
```

If the active network is marked Public and you understand the risk, use `profile=any` instead of `profile=private`. Do not expose the port to the internet with a plain HTTP password page.

UDP 39001 is needed only for LAN discovery:

```bat
netsh advfirewall firewall add rule name="IPNexus Discovery 39001" dir=in action=allow protocol=UDP localport=39001 profile=private
```

### 2.5 Verify from the same computer

```bat
curl http://127.0.0.1:8765/api/meta
```

PowerShell alternative:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/meta
```

### 2.6 Verify from another device

```powershell
Test-NetConnection -ComputerName 192.168.1.20 -Port 8765
```

`TcpTestSucceeded : True` means the TCP path is open. Then open `http://192.168.1.20:8765` in the other device's browser.

### 2.7 Stop the server

Press `Ctrl+C` in its console window, or close the window. Do not kill SQLite in the middle of a write if you can avoid it.

---

## 3. Linux

These examples cover Debian/Ubuntu, Fedora, and Arch. The commands are run as your normal user unless marked `sudo`.

### 3.1 Install Python

Debian / Ubuntu / Linux Mint:

```sh
sudo apt update
sudo apt install -y python3
```

Fedora:

```sh
sudo dnf install -y python3
```

Arch / Manjaro:

```sh
sudo pacman -S --needed python
```

Verify:

```sh
python3 --version
```

### 3.2 Start the server

```sh
cd ~/Desktop/IPNexus
python3 server.py
```

or:

```sh
chmod +x start.sh
./start.sh
```

Run without opening a browser:

```sh
python3 server.py --no-browser
```

Change the port:

```sh
python3 server.py --port 8800
```

### 3.3 Find the LAN address

```sh
ip -4 addr show
```

or:

```sh
hostname -I
```

Use the address on the active Wi-Fi/Ethernet interface, for example `192.168.1.20`.

### 3.4 Firewall

UFW (Ubuntu/Debian):

```sh
sudo ufw allow 8765/tcp
sudo ufw allow 39001/udp
sudo ufw status
```

firewalld (Fedora):

```sh
sudo firewall-cmd --permanent --add-port=8765/tcp
sudo firewall-cmd --permanent --add-port=39001/udp
sudo firewall-cmd --reload
sudo firewall-cmd --list-ports
```

nftables/iptables users: allow inbound TCP 8765 and, if discovery is wanted, UDP 39001 on the LAN interface.

### 3.5 Verify

```sh
curl http://127.0.0.1:8765/api/meta
curl http://192.168.1.20:8765/api/meta
```

From a second Linux machine:

```sh
nc -vz 192.168.1.20 8765
```

### 3.6 Optional systemd service

Create `/etc/systemd/system/ipnexus.service`:

```ini
[Unit]
Description=IPNexus chat server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=YOUR_USER
WorkingDirectory=/home/YOUR_USER/Desktop/IPNexus
ExecStart=/usr/bin/python3 /home/YOUR_USER/Desktop/IPNexus/server.py --no-browser
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Replace `YOUR_USER` and the paths. Then:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now ipnexus
sudo systemctl status ipnexus
sudo journalctl -u ipnexus -f
```

Stop/restart:

```sh
sudo systemctl stop ipnexus
sudo systemctl restart ipnexus
```

The service runs as your user so that `data/` and `keys/` remain writable. Do not run as root.

---

## 4. macOS

### 4.1 Install Python

macOS may include a Python 3 command from the Command Line Tools:

```sh
xcode-select --install
python3 --version
```

Or install the official package from <https://www.python.org/downloads/macos/>.

Homebrew users:

```sh
brew install python
python3 --version
```

### 4.2 Start the server

```sh
cd ~/Desktop/IPNexus
python3 server.py
```

or:

```sh
chmod +x start.sh
./start.sh
```

The first time the server listens, macOS may ask whether Python should accept incoming connections. Allow it. If you denied it, open **System Settings > Network > Firewall > Options** and allow Python.

### 4.3 Find the LAN address

```sh
ipconfig getifaddr en0
```

`en0` is usually Wi-Fi. If that returns nothing:

```sh
ifconfig
```

or:

```sh
networksetup -listallhardwareports
```

Use the IPv4 address of the active interface, for example `192.168.1.20`.

### 4.4 Firewall

If the application firewall is on, allow the Python binary:

1. **System Settings > Network > Firewall**.
2. **Options**.
3. Add or allow the Python executable used to run the server.

The command-line packet filter (`pf`) is normally off for incoming traffic on a home network; you do not need to change it for a trusted LAN.

### 4.5 Verify

```sh
curl http://127.0.0.1:8765/api/meta
curl http://192.168.1.20:8765/api/meta
```

From another Mac:

```sh
nc -vz 192.168.1.20 8765
```

### 4.6 Optional launchd agent

Create `~/Library/LaunchAgents/com.example.ipnexus.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.example.ipnexus</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>/Users/YOUR_USER/Desktop/IPNexus/server.py</string>
    <string>--no-browser</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/YOUR_USER/Desktop/IPNexus</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
```

Then:

```sh
launchctl load ~/Library/LaunchAgents/com.example.ipnexus.plist
launchctl start com.example.ipnexus
```

Replace `YOUR_USER`. Unload with:

```sh
launchctl unload ~/Library/LaunchAgents/com.example.ipnexus.plist
```

---

## 5. Android / Termux

### 5.1 Install Termux

Install Termux from F-Droid or the official GitHub releases. The Play Store build is outdated; package installation may fail.

### 5.2 Install Python

```sh
pkg update -y
pkg install -y python
python --version
```

### 5.3 Move the project into Termux

If the project is in shared storage:

```sh
termux-setup-storage
mkdir -p ~/IPNexus
cp -r ~/storage/downloads/IPNexus/. ~/IPNexus/
cd ~/IPNexus
```

If you copied a ZIP:

```sh
pkg install -y unzip
unzip ~/storage/downloads/IPNexus.zip -d ~/
cd ~/IPNexus
```

### 5.4 Start the server

```sh
sh termux-start.sh
```

The script installs Python if needed, takes a wake lock when `termux-wake-lock` is available, and starts with `--no-browser`.

Manual command:

```sh
python server.py --no-browser
```

Open `http://127.0.0.1:8765` in the Android browser on the same phone.

### 5.5 Use a port above 1024

Android does not allow unprivileged processes to bind ports below 1024. The default `8765` is fine. Do not change it to `80` unless the device is rooted and you understand the risk.

### 5.6 Find the phone's LAN address

```sh
ifconfig
```

or:

```sh
ip -4 addr show
```

Look for `wlan0` and an address such as `192.168.1.50`. From another device on the same Wi-Fi, open `http://192.168.1.50:8765`.

### 5.7 Keep it alive

- Disable battery optimization for Termux in Android settings.
- Keep the Termux notification/wake lock active.
- Some vendors (Xiaomi, Huawei, Samsung) aggressively kill background apps; allow Termux to run in the background.
- A phone is not a reliable 24/7 server. Use a computer or VPS for permanent hosting.

### 5.8 Optional SSH from a computer

Termux:

```sh
pkg install -y openssh
sshd
```

Then connect from the computer with the port and username shown by Termux. This is optional and not required by IPNexus.

---

## 6. iOS / iSH

### 6.1 What iSH is

iSH is an Alpine Linux emulator for iOS. It can run Python and IPNexus, but iOS may suspend the app when it is in the background or when the screen is locked. Treat it as a local demo or test server, not a production server.

### 6.2 Install Python

Open iSH and run:

```sh
apk update
apk add python3
python3 --version
```

### 6.3 Get the project into iSH

Copy the project into iSH through the Files app or a share sheet, then `cd` to that directory. If a Release ZIP is available, download it with Safari, use **Share > Save to Files**, and unzip it inside iSH:

```sh
apk add unzip
unzip ~/IPNexus.zip -d ~/
cd ~/IPNexus
```

Do not paste a URL that you have not verified; there is no public download endpoint other than the repository's own Releases page.

### 6.4 Start the server

```sh
sh ish-start.sh
```

Manual command:

```sh
python3 server.py --no-browser
```

Open `http://127.0.0.1:8765` in Safari on the same iPhone or iPad.

### 6.5 Important iOS limits

- The iSH process is suspended when iOS decides to reclaim it. The server stops responding until iSH is reopened.
- Other devices usually cannot reach a server running inside iSH because of the iOS sandbox and iSH's network model.
- For a reliable server, run IPNexus on a computer, NAS, Raspberry Pi, or VPS and use Safari on the iPhone as the client.
- The iPhone client only needs a browser. Python and Node.js on the iPhone are **not** required for normal use.

### 6.6 iPhone Safari checklist

1. iPhone and server are on the same Wi-Fi.
2. Use **Safari**, not an embedded browser inside another app.
3. Allow **Settings > Privacy & Security > Local Network > Safari**.
4. Turn off VPN, iCloud Private Relay, HTTP proxy, and content blockers for the LAN.
5. Use the server's LAN IPv4 address, for example `http://192.168.1.20:8765`.
6. If the router has **AP isolation / client isolation**, disable it for the Wi-Fi.
7. Confirm the server is still running and `http://127.0.0.1:8765` works on the server itself.

### 6.7 iPhone connectivity probes

If Safari still fails, run one of these in iSH, Pythonista, a-Shell, or any terminal on the iPhone. Replace the address with the server's LAN address.

Python:

```sh
python3 -c "import urllib.request;print(urllib.request.urlopen('http://192.168.1.20:8765/api/meta',timeout=5).read().decode())"
```

Node.js:

```sh
node -e "fetch('http://192.168.1.20:8765/api/meta').then(r=>r.text()).then(console.log).catch(e=>console.error(e.message))"
```

- A JSON response means the network path and server are fine; the remaining problem is Safari permission, proxy, or the URL.
- A timeout means the iPhone cannot reach the host: check Wi-Fi, IP, firewall, AP isolation, or VPN.
- `Connection refused` means the server is not listening on that address/port.

---

## 7. Any other system

If Python 3.9+ is available:

```sh
python3 server.py --no-browser
```

Options:

```text
--port 8765          HTTP port
--data-dir PATH      SQLite, logs, setup code
--keys-dir PATH      supreme.key
--no-browser         do not open a browser on start
--cert FILE          TLS certificate (PEM)
--key FILE           TLS private key (PEM)
```

Example with TLS:

```sh
python3 server.py --cert /path/cert.pem --key /path/key.pem
```

Self-signed certificates produce browser warnings. For a public deployment, use a trusted certificate from a reverse proxy such as Caddy, Nginx, or Traefik.

---

## 8. Command quick reference

### Start/stop

```sh
python3 server.py                 # Linux/macOS/iSH
python server.py                  # Windows/Termux
start-windows.bat                 # Windows launcher
./start.sh                        # Linux/macOS launcher
sh termux-start.sh                # Termux
sh ish-start.sh                   # iSH
```

Stop with `Ctrl+C` or close the console.

### Health check

```sh
curl http://127.0.0.1:8765/api/meta
curl http://192.168.1.20:8765/api/meta
```

### Port check from another machine

Linux/macOS:

```sh
nc -vz 192.168.1.20 8765
```

Windows PowerShell:

```powershell
Test-NetConnection 192.168.1.20 -Port 8765
```

### Find the IP

```bat
ipconfig
```

```sh
ip -4 addr show
hostname -I
ipconfig getifaddr en0
ifconfig
```

### Firewall

```bat
netsh advfirewall firewall add rule name="IPNexus TCP 8765" dir=in action=allow protocol=TCP localport=8765 profile=private
```

```sh
sudo ufw allow 8765/tcp
sudo firewall-cmd --permanent --add-port=8765/tcp
```

### Reset a development instance

Stop the server first, then move the runtime folders aside:

```sh
mv data data_backup
mv keys keys_backup
```

Starting again creates a new setup code and a new owner key. **This deletes accounts and messages only if you remove the folders; moving them keeps a backup.**

---

## 9. Port selection

| Port | Use |
| --- | --- |
| `8765` | Default, unprivileged, easy to remember |
| `8800` | Alternative for a second instance |
| `80` | Needs privileges; not recommended on Termux/iSH |
| `443` | Needs privileges and a certificate; use a reverse proxy |

Only one process can listen on the same port on the same interface. If you see `Address already in use`, stop the other instance or choose another port:

```sh
python3 server.py --port 8800
```

---

## 10. What to give other people

For a LAN:

```text
http://192.168.1.20:8765
```

They register their own account on your server. They do not need your account, your key, or your database.

For a private room, give them:

- the 6-digit room number,
- the room password.

Both are required. Never give them `keys/supreme.key` or your owner password.

For access across networks without port forwarding, the supreme administrator can open the optional quick tunnel described in section 11 and share the random `https://*.trycloudflare.com` address while it is running.

---

## 11. Optional public tunnel per platform

The tunnel is never started automatically, and **only the supreme administrator can open it**. Install `cloudflared` on the server host, then sign in with the owner account, import `keys/supreme.key`, and press **Open public tunnel** in the Supreme panel. Every other account receives `403`; there is no CLI start. The address is random and changes on every start.

Common rules:

- start and stop from the Supreme panel, never from a normal account;
- closing the tunnel, locking supreme powers, logging out, session expiry, or stopping the server closes the tunnel;
- `python tunnel.py --status` and `python tunnel.py --stop` are diagnostics/emergency-only and cannot open a tunnel.

### 11.1 Windows

```bat
winget install --id Cloudflare.cloudflared
python tunnel.py --status
```

Alternatively copy `cloudflared.exe` into the project `tools\` directory, or set the `CLOUDFLARED` environment variable to its full path. Then use the Supreme panel in the browser.

### 11.2 Linux

```sh
# Example: static binary
sudo curl -L -o /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
sudo chmod +x /usr/local/bin/cloudflared
python3 tunnel.py --status
```

Use your distribution package if it provides one. Open/close the tunnel only in the Supreme panel; the optional local emergency stop is `python3 tunnel.py --stop`.

### 11.3 macOS

```sh
brew install cloudflared
python3 tunnel.py --status
```

Start and stop the tunnel in the Supreme panel.

### 11.4 Android / Termux

```sh
pkg install cloudflared
python tunnel.py --status
```

If your Termux mirror does not provide `cloudflared`, run the tunnel on a computer and use Termux as a client on the same LAN. Keep Termux awake with `termux-wake-lock` while the server runs.

### 11.5 iOS / iSH

Cloudflare does not provide a supported `cloudflared` binary for iSH. Run IPNexus and the tunnel on a Windows/Linux/macOS computer; the iPhone connects to the public URL in Safari. The iSH server itself remains LAN-only unless you use another tunnel that you install yourself.

### 11.6 Verify and stop

```sh
python tunnel.py --status    # Tunnel: ON / OFF
python tunnel.py --stop      # local emergency stop only
```

While the tunnel is active, `http://127.0.0.1:8765/api/meta` contains a `tunnel` object with `active: true` and the URL. The Supreme panel and the main banner show the same address. When the tunnel stops, the banner disappears within one polling interval (20 seconds), and a manual refresh hides it immediately.

---

## 12. Verification on every platform

The smoke test is safe to run while the real server is running. It starts its own instance on a random port with temporary data.

Windows:

```bat
python tests\smoke_test.py
```

Linux:

```sh
python3 tests/smoke_test.py
```

macOS:

```sh
python3 tests/smoke_test.py
```

Termux:

```sh
python tests/smoke_test.py
```

iSH:

```sh
python3 tests/smoke_test.py
```

Expected:

```text
RESULT  passed=79 failed=0  port=<random>
```

The test checks setup, accounts, lobby, SSE delivery, message latency, private room credentials, supreme activation, password bypass, mute, kick, ban, unban, owner immunity, membership persistence, message encryption and rotation, external file-read rotation, streamed file upload/Range download, toolbox endpoints, search, unread markers, and room topics. It exits 0 only when all 79 checks pass, and it asserts the count.

The same browser client runs on Windows, Linux, macOS, Android (Chrome/Termux-hosted server), and iOS Safari. Feature parity notes:

- File upload and download use `fetch`/XHR and streaming; mobile browsers may show their own progress UI. Very large files are limited by device storage and battery, not by IPNexus.
- Browser notifications require permission and are unavailable in some embedded browsers. The in-app unread badge and sound still work.
- Clipboard copy and the Web Share sheet depend on HTTPS or localhost on some browsers; if copy is blocked, select the text manually.
- The speed test caps each request at 64 MiB and is intended for a quick measurement, not a formal throughput certification.

Basic runtime probe for any host:

```sh
curl -s http://127.0.0.1:8765/api/meta
```

Expected JSON fields include `"app": "IPNexus"`, `"version": "1.1.0"`, and `"setup_required"`.

Syntax checks:

```sh
python3 -m py_compile server.py
node --check web/app.js   # optional; requires Node.js
```

Do not point the smoke test at `data/` or `keys/`; it deliberately creates and removes its own temporary directories.
