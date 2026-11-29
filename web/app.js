(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const NS = "http://www.w3.org/2000/svg";

  const state = {
    meta: null,
    me: null,
    supreme: false,
    supremeUntil: 0,
    keyPresent: true,
    tunnelBusy: false,
    tunnelUrl: "",
    rooms: [],
    lobbyId: null,
    room: null,
    members: [],
    messages: [],
    seen: new Set(),
    lastDay: "",
    es: null,
    reconnectTimer: null,
    mutedUntil: null,
    lastCreated: null,
    keyText: "",
    keyFilename: "",
    refreshingRooms: false,
    booted: false,
    security: null,
    prefs: { sound: true, notify: false, compact: false, autoscroll: true },
    readTimer: null,
    readPending: {},
    searchBusy: false,
    audio: null,
  };

  const PREF_KEY = "ipn_prefs_v1";

  function loadPrefs() {
    const defaults = { sound: true, notify: false, compact: false, autoscroll: true };
    try {
      const raw = JSON.parse(localStorage.getItem(PREF_KEY) || "{}");
      state.prefs = Object.assign(defaults, raw && typeof raw === "object" ? raw : {});
    } catch (err) {
      state.prefs = defaults;
    }
    applyPrefs();
  }

  function applyPrefs() {
    document.body.classList.toggle("compact", !!state.prefs.compact);
    const map = {
      "#pref-sound": "sound",
      "#pref-notify": "notify",
      "#pref-compact": "compact",
      "#pref-autoscroll": "autoscroll",
    };
    Object.keys(map).forEach((sel) => {
      const box = $(sel);
      if (box) box.checked = !!state.prefs[map[sel]];
    });
  }

  function savePrefs() {
    try { localStorage.setItem(PREF_KEY, JSON.stringify(state.prefs)); } catch (err) {}
    applyPrefs();
  }

  function ensureAudio() {
    if (state.audio) return state.audio;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try { state.audio = new Ctx(); } catch (err) { state.audio = null; }
    return state.audio;
  }

  function playPing() {
    if (!state.prefs.sound) return;
    const ctx = ensureAudio();
    if (!ctx) return;
    try {
      if (ctx.state === "suspended") ctx.resume();
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(880, now);
      osc.frequency.exponentialRampToValueAtTime(1320, now + 0.09);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(0.08, now + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.22);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.24);
    } catch (err) {}
  }

  function maybeNotify(msg) {
    if (!msg || (state.me && msg.user_id === state.me.id)) return;
    const hidden = document.hidden || !document.hasFocus();
    if (!hidden) return;
    playPing();
    if (!state.prefs.notify || !("Notification" in window) || Notification.permission !== "granted") return;
    const roomName = state.room ? state.room.name : "IPNexus";
    const body = msg.text ? String(msg.text).slice(0, 160) : (msg.file ? "文件：" + msg.file.name : "新消息");
    try {
      const note = new Notification(msg.display_name + " · " + roomName, {
        body: body,
        tag: "ipnexus-" + msg.room_id + "-" + msg.id,
        silent: true,
      });
      note.onclick = () => { try { window.focus(); } catch (err) {} };
    } catch (err) {}
  }

  /* ---------------- 基础工具 ---------------- */

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function hueFor(value) {
    const str = String(value == null ? "?" : value);
    let h = 0;
    for (const ch of str) h = (h * 31 + (ch.codePointAt(0) || 0)) % 360;
    return h;
  }

  function initialOf(name) {
    const str = String(name || "?").trim();
    const chars = Array.from(str);
    return (chars[0] || "?").toUpperCase();
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function dateOf(ts) {
    return new Date(Number(ts || 0) * 1000);
  }

  function fmtTime(ts) {
    const d = dateOf(ts);
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  }

  function fmtBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return n + " B";
    const units = ["KB", "MB", "GB", "TB", "PB"];
    let value = n;
    let i = -1;
    do {
      value /= 1024;
      i += 1;
    } while (value >= 1024 && i < units.length - 1);
    return (value >= 100 ? value.toFixed(0) : value >= 10 ? value.toFixed(1) : value.toFixed(2)) + " " + units[i];
  }

  function fmtSpeed(bytesPerSecond) {
    return fmtBytes(bytesPerSecond) + "/s";
  }

  function shortSha(value) {
    const str = String(value || "");
    return str ? str.slice(0, 12) + "…" + str.slice(-8) : "—";
  }

  function fmtDateTime(ts) {
    if (!ts) return "—";
    const d = dateOf(ts);
    return (
      d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) +
      " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes())
    );
  }

  function dayLabel(ts) {
    const d = dateOf(ts);
    const now = new Date();
    const key = d.toDateString();
    if (key === now.toDateString()) return "今天";
    const yesterday = new Date(now.getTime() - 86400000);
    if (key === yesterday.toDateString()) return "昨天";
    return d.getFullYear() + "年" + (d.getMonth() + 1) + "月" + d.getDate() + "日";
  }

  function fmtRemain(until) {
    if (until === 0) return "永久";
    const sec = Math.max(0, Number(until) - Math.floor(Date.now() / 1000));
    if (sec <= 0) return "即将结束";
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (d > 0) return d + " 天 " + h + " 小时";
    if (h > 0) return h + " 小时 " + m + " 分";
    if (m > 0) return m + " 分 " + s + " 秒";
    return s + " 秒";
  }

  function isMutedNow() {
    if (state.mutedUntil === null || state.mutedUntil === undefined) return false;
    if (state.mutedUntil === 0) return true;
    return Number(state.mutedUntil) > Math.floor(Date.now() / 1000);
  }

  function toast(message, type = "", ms = 3400) {
    const root = $("#toast-root");
    if (!root) return;
    const node = el("div", "toast" + (type ? " " + type : ""), message);
    root.appendChild(node);
    const timer = setTimeout(() => node.remove(), ms);
    node.addEventListener("click", () => {
      clearTimeout(timer);
      node.remove();
    });
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {
      try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        ta.remove();
        return ok;
      } catch (err2) {
        return false;
      }
    }
  }

  function downloadText(filename, text) {
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }

  async function api(path, options = {}) {
    const opts = {
      method: options.method || "GET",
      credentials: "same-origin",
      headers: {},
    };
    if (options.body !== undefined && options.body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(options.body);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      const e = new Error("网络连接失败，请检查服务器是否还在运行");
      e.code = "network";
      throw e;
    }
    const raw = await res.text();
    let data = null;
    if (raw) {
      try { data = JSON.parse(raw); } catch (err) { data = null; }
    }
    if (!res.ok) {
      const e = new Error((data && data.error) || ("请求失败（" + res.status + "）"));
      e.status = res.status;
      e.code = data && data.code;
      e.data = data;
      if (res.status === 401 && !options.silent) handleAuthLoss();
      throw e;
    }
    return data || {};
  }

  /* ---------------- 图标 / 头像 ---------------- */

  function crownSvg() {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", "M3 8l4.2 3L12 5l4.8 6L21 8l-1.6 10H4.6L3 8z");
    path.setAttribute("fill", "currentColor");
    svg.appendChild(path);
    return svg;
  }

  function crownBadge() {
    const span = el("span", "crown-badge");
    span.appendChild(crownSvg());
    return span;
  }

  function makeAvatar(user, size = "") {
    const isOwner = !!(user && user.is_owner);
    const node = el("div", "avatar" + (size ? " " + size : "") + (isOwner ? " supreme" : ""));
    node.style.setProperty("--hue", String(hueFor(user && user.id != null ? user.id : (user && user.username))));
    node.textContent = initialOf((user && (user.display_name || user.username)) || "?");
    node.title = (user && (user.display_name || user.username)) || "";
    if (isOwner) node.appendChild(crownBadge());
    return node;
  }

  function makeRoomAvatar(room) {
    const node = el("div", "room-avatar");
    node.style.setProperty("--hue", String(hueFor(room.id)));
    node.textContent = initialOf(room.name);
    return node;
  }

  /* ---------------- 屏幕切换 ---------------- */

  const SCREENS = {
    setup: "#screen-setup",
    key: "#screen-key",
    auth: "#screen-auth",
    app: "#screen-app",
  };

  function showScreen(name) {
    Object.keys(SCREENS).forEach((key) => {
      const node = $(SCREENS[key]);
      if (!node) return;
      node.classList.toggle("hidden", key !== name);
    });
    if (name !== "app") closeDrawers();
  }

  function openDlg(selector) {
    const dlg = $(selector);
    if (!dlg) return;
    if (!dlg.open) dlg.showModal();
  }

  function closeDlg(selector) {
    const dlg = $(selector);
    if (dlg && dlg.open) dlg.close();
  }

  function closeDrawers() {
    const sidebar = $("#sidebar");
    const members = $("#members-panel");
    if (sidebar) sidebar.classList.remove("open");
    if (members) members.classList.remove("open");
  }

  /* ---------------- 登录状态 ---------------- */

  let authLossShown = false;

  function handleAuthLoss() {
    if (authLossShown) return;
    authLossShown = true;
    closeES();
    state.me = null;
    showScreen("auth");
    toast("登录已失效，请重新登录", "err");
    setTimeout(() => { authLossShown = false; }, 1600);
  }

  function applyMe(data) {
    state.me = data.user || null;
    state.supreme = !!data.supreme_active;
    state.supremeUntil = data.supreme_until || 0;
    if (data.key_present !== undefined) state.keyPresent = !!data.key_present;
    renderSidebarUser();
    updateSupremeBanner();
    const dlg = $("#dlg-supreme");
    if (dlg && dlg.open) renderSupreme();
  }

  async function refreshMe() {
    try {
      const data = await api("/api/me", { silent: true });
      applyMe(data);
      return data;
    } catch (err) {
      if (err.status === 401) handleAuthLoss();
      throw err;
    }
  }

  function updateSupremeBanner() {
    const banner = $("#supreme-banner");
    if (!banner) return;
    const show = !!(state.me && state.me.is_owner && !state.supreme);
    banner.classList.toggle("hidden", !show);
  }

  function renderSidebarUser() {
    const box = $("#sidebar-user");
    if (!box) return;
    box.textContent = "";
    if (!state.me) return;

    box.appendChild(makeAvatar(state.me, "sm"));
    const meta = el("div", "user-meta");
    const name = el("div", "user-name" + (state.me.is_owner ? " gold-name" : ""));
    name.appendChild(document.createTextNode(state.me.display_name));
    meta.appendChild(name);
    let sub;
    if (state.me.is_owner) {
      sub = state.supreme
        ? "最高管理员 · 权限已激活"
        : "最高管理员 · 密钥未导入";
    } else {
      sub = "普通用户 · @" + state.me.username;
    }
    meta.appendChild(el("div", "user-sub", sub));
    box.appendChild(meta);

    const btns = el("div", "user-btns");
    if (state.me.is_owner) {
      const spp = el("button", "small-icon" + (state.supreme ? " gold" : ""), "权");
      spp.type = "button";
      spp.title = state.supreme ? "最高权限已激活" : "导入密钥激活最高权限";
      spp.addEventListener("click", openSupreme);
      btns.appendChild(spp);
    }
    const acc = el("button", "small-icon", "账");
    acc.type = "button";
    acc.title = "账号设置";
    acc.addEventListener("click", openAccount);
    btns.appendChild(acc);
    box.appendChild(btns);
  }

  /* ---------------- 服务器信息 ---------------- */

  function renderServerInfo() {
    const box = $("#auth-server-info");
    if (!box) return;
    box.textContent = "";
    if (!state.meta) return;
    const urls = Array.isArray(state.meta.lan_urls) ? state.meta.lan_urls : [];
    if (urls.length) {
      box.appendChild(document.createTextNode("同一局域网可访问："));
      urls.forEach((url) => {
        const code = el("code", "", url);
        box.appendChild(code);
        box.appendChild(document.createTextNode(" "));
      });
    } else {
      box.appendChild(document.createTextNode("当前地址：" + location.origin));
    }
    box.appendChild(el("div", "", "服务端口 " + (state.meta.port || location.port || "8765") + " · v" + (state.meta.version || "")));
  }

  function applyTunnel(tunnel) {
    const url = tunnel && tunnel.active ? String(tunnel.url || "") : "";
    if (state.meta) state.meta.tunnel = tunnel;
    state.tunnelUrl = url;

    const banner = $("#tunnel-banner");
    if (banner) {
      banner.classList.toggle("off", !url);
      banner.classList.toggle("on", !!url);
      const label = $("#tunnel-banner-label");
      if (label) {
        label.textContent = url
          ? "公网隧道已开启：所有人可见（含登录页）"
          : "公网隧道未开启：当前仅局域网";
      }
      const link = $("#tunnel-link");
      const copy = $("#btn-tunnel-copy");
      if (url) {
        if (link) {
          link.textContent = url;
          link.href = url;
          link.classList.remove("hidden");
        }
        if (copy) copy.classList.remove("hidden");
      } else {
        if (link) {
          link.removeAttribute("href");
          link.textContent = "";
          link.classList.add("hidden");
        }
        if (copy) copy.classList.add("hidden");
      }
    }

    $$("[data-public-tunnel]").forEach((block) => {
      block.classList.toggle("on", !!url);
      block.classList.toggle("off", !url);
      const stateText = block.querySelector("[data-pt-state]");
      const note = block.querySelector("[data-pt-note]");
      const link = block.querySelector("[data-pt-link]");
      const copy = block.querySelector("[data-pt-copy]");
      if (stateText) stateText.textContent = url ? "已开启" : "未开启";
      if (note) note.textContent = url ? "所有人可访问" : "当前仅局域网";
      if (link) {
        if (url) {
          link.textContent = url;
          link.href = url;
          link.classList.remove("hidden");
        } else {
          link.removeAttribute("href");
          link.textContent = "";
          link.classList.add("hidden");
        }
      }
      if (copy) copy.classList.toggle("hidden", !url);
    });

    renderTunnelControls();
  }

  function renderTunnelControls() {
    const start = $("#btn-tunnel-start");
    if (!start) return;
    const stop = $("#btn-tunnel-stop");
    const status = $("#tunnel-control-status");
    const link = $("#tunnel-open-link");
    const feedback = $("#tunnel-control-feedback");
    const allowed = !!(state.me && state.me.is_owner && state.supreme);
    const tunnel = state.meta && state.meta.tunnel;
    const url = tunnel && tunnel.active ? String(tunnel.url || "") : "";
    start.classList.toggle("hidden", !allowed || !!url);
    stop.classList.toggle("hidden", !allowed || !url);
    link.classList.toggle("hidden", !allowed || !url);
    start.disabled = !allowed || !!state.tunnelBusy;
    stop.disabled = !allowed || !!state.tunnelBusy;
    if (status) {
      status.textContent = url ? "已开启" : "未开启";
      status.classList.toggle("on", !!url);
    }
    if (url) {
      link.href = url;
      link.textContent = "打开公网地址";
    } else {
      link.removeAttribute("href");
    }
    if (feedback) {
      if (!allowed) feedback.textContent = "仅最高权限可管理";
      else if (url) feedback.textContent = "临时地址对拿到它的人生效；锁定、退出或超时后隧道自动关闭。";
      else feedback.textContent = "开启后生成随机 https 地址；只有你能开启。";
    }
  }

  async function startPublicTunnel() {
    if (!state.me || !state.me.is_owner || !state.supreme) {
      toast("只有最高权限可以开启公网隧道", "err", 5000);
      return;
    }
    const feedback = $("#tunnel-control-feedback");
    state.tunnelBusy = true;
    renderTunnelControls();
    if (feedback) feedback.textContent = "正在启动 cloudflared，等待随机公网地址…";
    let error = "";
    try {
      const data = await api("/api/tunnel/start", { method: "POST", body: {} });
      applyTunnel(data.tunnel);
      toast("公网隧道已开启：" + (data.url || ""), "gold", 7000);
    } catch (err) {
      error = err.message;
      toast(err.message, "err", 7000);
    } finally {
      state.tunnelBusy = false;
      renderTunnelControls();
      if (error && feedback) feedback.textContent = error;
    }
  }

  async function stopPublicTunnel() {
    if (!state.me || !state.me.is_owner || !state.supreme) {
      toast("只有最高权限可以关闭公网隧道", "err", 5000);
      return;
    }
    const feedback = $("#tunnel-control-feedback");
    state.tunnelBusy = true;
    renderTunnelControls();
    if (feedback) feedback.textContent = "正在关闭公网隧道…";
    let error = "";
    try {
      const data = await api("/api/tunnel/stop", { method: "POST", body: {} });
      applyTunnel(data.tunnel);
      toast("公网隧道已关闭，恢复仅局域网", "ok", 5000);
    } catch (err) {
      error = err.message;
      toast(err.message, "err", 6000);
    } finally {
      state.tunnelBusy = false;
      renderTunnelControls();
      if (error && feedback) feedback.textContent = error;
    }
  }

  async function refreshTunnel() {
    try {
      const meta = await api("/api/meta", { silent: true });
      state.meta = state.meta || meta;
      if (state.meta) state.meta.tunnel = meta.tunnel;
      applyTunnel(meta.tunnel);
    } catch (err) {
      /* keep the last known state */
    }
  }

  function copyPublicTunnel() {
    const url = state.tunnelUrl || ($("#tunnel-link") && $("#tunnel-link").textContent) || "";
    if (!url) return;
    copyText(url).then((ok) => toast(ok ? "公网地址已复制" : "复制失败，请手动选择", ok ? "ok" : "err"));
  }

  function fillGuideUrls() {
    const box = $("#guide-urls");
    if (!box) return;
    box.textContent = "";
    const urls = (state.meta && Array.isArray(state.meta.lan_urls)) ? state.meta.lan_urls.slice() : [];
    if (!urls.length) urls.push(location.origin);
    box.appendChild(document.createTextNode("把下面地址发给同一网络的人："));
    const line = el("div");
    urls.forEach((url) => {
      line.appendChild(el("code", "", url));
    });
    box.appendChild(line);
  }

  /* ---------------- 房间列表 ---------------- */

  function renderLobbyButton() {
    const btn = $("#btn-lobby");
    const online = $("#lobby-online");
    if (!btn) return;
    const lobby = state.rooms.find((r) => r.is_public) || null;
    if (lobby) {
      online.textContent = lobby.online > 0 ? lobby.online + " 在线" : "开放";
    } else {
      online.textContent = "";
    }
    const badge = $("#lobby-unread");
    if (badge) {
      const unread = lobby ? Math.max(0, Number(lobby.unread) || 0) : 0;
      badge.textContent = unread > 99 ? "99+" : String(unread);
      badge.classList.toggle("hidden", unread <= 0);
    }
    btn.classList.toggle("active", !!(state.room && lobby && state.room.id === lobby.id));
  }

  function renderRoomList() {
    const list = $("#room-list");
    if (!list) return;
    list.textContent = "";
    const rooms = state.rooms.filter((r) => !r.is_public);
    if (!rooms.length) {
      list.appendChild(el("div", "room-empty", "还没有私密房间。创建一个，或用房间号加入。"));
      renderLobbyButton();
      updateUnreadTitle();
      return;
    }
    rooms.forEach((room) => {
      const btn = el("button", "room-item" + (state.room && state.room.id === room.id ? " active" : ""));
      btn.type = "button";
      btn.appendChild(makeRoomAvatar(room));
      const meta = el("div", "room-meta");
      meta.appendChild(el("span", "room-name", room.name));
      const sub = el("div", "room-sub");
      sub.appendChild(el("span", "", room.number_hidden ? "••••••" : room.number));
      sub.appendChild(el("span", "dot"));
      sub.appendChild(el("span", "", (room.online || 0) + " 人在线"));
      if (room.mine) {
        sub.appendChild(el("span", "dot"));
        sub.appendChild(el("span", "mine-tag", "我的"));
      } else if (room.joined) {
        sub.appendChild(el("span", "dot"));
        sub.appendChild(el("span", "", "已加入"));
      }
      meta.appendChild(sub);
      btn.appendChild(meta);
      const unread = Math.max(0, Number(room.unread) || 0);
      if (unread > 0) {
        const badge = el("span", "room-unread", unread > 99 ? "99+" : String(unread));
        badge.title = unread + " 条未读消息";
        btn.appendChild(badge);
      }
      btn.addEventListener("click", () => selectRoom(room));
      list.appendChild(btn);
    });
    renderLobbyButton();
    updateUnreadTitle();
  }

  function updateUnreadTitle() {
    const total = state.rooms.reduce((sum, room) => sum + Math.max(0, Number(room.unread) || 0), 0);
    document.title = total > 0 ? "(" + total + ") IPNexus · IP 直连聊天" : "IPNexus · IP 直连聊天";
  }

  function setRoomUnread(roomId, count) {
    const room = state.rooms.find((r) => r.id === roomId);
    if (!room) return;
    room.unread = Math.max(0, Number(count) || 0);
    if (state.room && state.room.id === roomId) state.room.unread = room.unread;
    renderRoomList();
  }

  function markRoomRead(roomId, lastId) {
    if (!roomId) return;
    setRoomUnread(roomId, 0);
    state.readPending[roomId] = Math.max(
      Number(lastId) || 0,
      Number(state.readPending[roomId] || 0)
    );
    if (state.readTimer) clearTimeout(state.readTimer);
    state.readTimer = setTimeout(async () => {
      state.readTimer = null;
      const batch = state.readPending;
      state.readPending = {};
      for (const [rid, marker] of Object.entries(batch)) {
        try {
          await api("/api/rooms/" + rid + "/read", {
            method: "POST",
            body: { last_id: marker },
            silent: true,
          });
          setRoomUnread(Number(rid), 0);
        } catch (err) {}
      }
    }, 450);
  }

  async function loadRooms(options = {}) {
    if (state.refreshingRooms) return;
    state.refreshingRooms = true;
    try {
      const data = await api("/api/rooms", { silent: options.silent });
      state.rooms = Array.isArray(data.rooms) ? data.rooms : [];
      state.lobbyId = data.lobby_id || null;
      if (state.room) {
        const fresh = state.rooms.find((r) => r.id === state.room.id);
        if (fresh) {
          state.room = Object.assign({}, state.room, fresh);
          renderHeader();
        }
      }
      renderRoomList();
    } catch (err) {
      if (!options.silent && err.code !== "auth") toast(err.message, "err");
    } finally {
      state.refreshingRooms = false;
    }
  }

  function renderHeader() {
    const title = $("#chat-title");
    const sub = $("#chat-sub");
    if (!title || !sub) return;
    const room = state.room;
    if (!room) {
      title.textContent = "IPNexus";
      sub.textContent = "选择一个房间开始聊天";
      renderTopic();
      return;
    }
    title.textContent = room.name;
    const parts = [];
    if (room.is_public) {
      parts.push("公开大厅 · 任何人可加入");
    } else {
      parts.push(room.number_hidden ? "房间号 ••••••" : "房间号 " + room.number);
      parts.push("需要密码");
    }
    parts.push((room.online || 0) + " 人在线");
    parts.push((room.members || 0) + " 位成员");
    if (room.mine) parts.push("我的房间");
    sub.textContent = parts.join(" · ");
    renderTopic();
  }

  function renderTopic() {
    const bar = $("#room-topic");
    const text = $("#room-topic-text");
    if (!bar || !text) return;
    const topic = state.room && state.room.topic ? String(state.room.topic).trim() : "";
    text.textContent = topic;
    bar.classList.toggle("hidden", !topic);
  }

  function findLobby() {
    return state.rooms.find((r) => r.is_public) || null;
  }

  async function selectRoom(room, options = {}) {
    if (!room) return;
    closeDrawers();
    if (state.room && state.room.id === room.id && state.es) {
      renderHeader();
      return;
    }
    try {
      const res = await api("/api/rooms/join", {
        method: "POST",
        body: { room_id: room.id },
      });
      await openRoom(res.room, { bypass: res.bypass, auto: options.auto });
    } catch (err) {
      if (err.code === "need_credentials") {
        if (options.auto) {
          const lobby = findLobby();
          if (lobby && lobby.id !== room.id) return selectRoom(lobby, { auto: true });
        }
        openJoinDialog(room.number_hidden ? "" : room.number);
        return;
      }
      if (err.code === "banned") {
        toast("你已被最高管理员移出该房间，无法再次加入", "err", 5000);
        return;
      }
      if (err.code === "auth") return;
      toast(err.message, "err");
    }
  }

  async function openRoom(room, options = {}) {
    if (!room) return;
    closeES();
    cancelUploads();
    state.room = room;
    state.messages = [];
    state.seen = new Set();
    state.members = [];
    state.mutedUntil = null;
    state.lastDay = "";
    try { localStorage.setItem("ipn_room", String(room.id)); } catch (err) {}
    renderRoomList();
    renderHeader();
    renderMembers();
    setConn("conn");
    showMessagesLoading();
    resetComposer();

    let memberData = null;
    let messageData = null;
    try {
      const results = await Promise.all([
        api("/api/rooms/" + room.id + "/members"),
        api("/api/rooms/" + room.id + "/messages"),
      ]);
      memberData = results[0];
      messageData = results[1];
    } catch (err) {
      if (err.code === "not_member") {
        state.room = null;
        toast("你已不在该房间，请重新加入", "err");
        await loadRooms();
        const lobby = findLobby();
        if (lobby) selectRoom(lobby, { auto: true });
        return;
      }
      if (err.code === "auth") return;
      toast("加载房间失败：" + err.message, "err");
    }

    if (!state.room || state.room.id !== room.id) return;
    state.members = (memberData && Array.isArray(memberData.members)) ? memberData.members : [];
    renderMembers();
    const msgs = (messageData && Array.isArray(messageData.messages)) ? messageData.messages : [];
    state.messages = msgs;
    state.seen = new Set(msgs.map((m) => m.id));
    renderMessages();
    connectES(room.id);
    if (options.bypass) {
      toast("最高权限已生效：已免密进入上锁房间", "gold", 4200);
    }
    requestAnimationFrame(scrollToBottom);
    markRoomRead(room.id, msgs.length ? msgs[msgs.length - 1].id : 0);
  }

  async function leaveCurrentRoom() {
    if (!state.room) return;
    const room = state.room;
    if (room.is_public) {
      closeDlg("#dlg-roominfo");
      return;
    }
    if (!window.confirm("确定退出“" + room.name + "”？退出后必须重新输入房间号和密码才能加入。")) return;
    try {
      await api("/api/rooms/" + room.id + "/leave", { method: "POST", body: {} });
      closeDlg("#dlg-roominfo");
      closeES();
      state.room = null;
      state.messages = [];
      state.members = [];
      state.seen = new Set();
      try { localStorage.removeItem("ipn_room"); } catch (err) {}
      renderHeader();
      renderMembers();
      renderRoomList();
      await loadRooms();
      const lobby = findLobby();
      if (lobby) selectRoom(lobby);
      toast("已退出房间", "ok");
    } catch (err) {
      toast(err.message, "err");
    }
  }

  /* ---------------- 消息渲染 ---------------- */

  function emptyState(title, desc) {
    const wrap = el("div", "empty-state");
    wrap.appendChild(el("div", "empty-orb"));
    wrap.appendChild(el("h3", "", title));
    wrap.appendChild(el("p", "", desc));
    return wrap;
  }

  function showMessagesLoading() {
    const box = $("#messages");
    if (!box) return;
    box.textContent = "";
    box.appendChild(emptyState("正在加载消息…", "从服务器读取这个房间最近的聊天记录。"));
  }

  function renderMessages() {
    const box = $("#messages");
    if (!box) return;
    box.textContent = "";
    state.lastDay = "";
    if (!state.messages.length) {
      box.appendChild(emptyState("还没有消息", "发第一句话，让这个房间热闹起来。房间号与密码只有成员知道。"));
      return;
    }
    state.messages.forEach((msg) => appendMessageNode(msg));
    scrollToBottom();
  }

  function fileCard(file) {
    const card = el("div", "msg-file");
    const ext = String(file.name || "").includes(".")
      ? String(file.name).split(".").pop().slice(0, 4).toUpperCase()
      : "FILE";
    const icon = el("div", "file-icon", ext || "FILE");
    const main = el("div", "file-main");
    const name = el("div", "file-name", file.name);
    name.title = file.name;
    main.appendChild(name);
    const meta = el("div", "file-meta");
    meta.appendChild(el("span", "", fmtBytes(file.size)));
    meta.appendChild(el("span", "file-dot", "·"));
    meta.appendChild(el("span", "file-sha", "SHA " + shortSha(file.sha256)));
    if (Number(file.downloads) > 0) {
      meta.appendChild(el("span", "file-dot", "·"));
      meta.appendChild(el("span", "", Number(file.downloads) + " 次下载"));
    }
    main.appendChild(meta);
    const actions = el("div", "file-actions");
    const link = document.createElement("a");
    link.className = "file-dl";
    link.href = file.url;
    link.setAttribute("download", file.name || "download");
    link.textContent = "下载";
    actions.appendChild(link);
    const copy = el("button", "file-copy", "哈希");
    copy.type = "button";
    copy.title = "复制 SHA-256 校验值";
    copy.addEventListener("click", async () => {
      const ok = await copyText(String(file.sha256 || ""));
      toast(ok ? "SHA-256 已复制" : "复制失败，请手动选择", ok ? "ok" : "err");
    });
    actions.appendChild(copy);
    card.appendChild(icon);
    card.appendChild(main);
    card.appendChild(actions);
    return card;
  }

  function messageNode(msg) {
    const own = !!(state.me && msg.user_id === state.me.id);
    const row = el("div", "msg" + (own ? " own" : "") + (msg.is_owner ? " supreme" : ""));
    row.dataset.msgId = String(msg.id);
    const user = {
      id: msg.user_id,
      username: msg.username,
      display_name: msg.display_name,
      is_owner: msg.is_owner,
    };
    row.appendChild(makeAvatar(user, "sm"));
    const body = el("div", "msg-body");
    const head = el("div", "msg-head");
    head.appendChild(el("span", "msg-name" + (msg.is_owner ? " gold" : ""), msg.display_name));
    if (msg.is_owner) head.appendChild(el("span", "msg-tag", "最高"));
    head.appendChild(el("span", "msg-time", fmtTime(msg.created_at)));
    body.appendChild(head);
    if (msg.file) body.appendChild(fileCard(msg.file));
    if (msg.text) body.appendChild(el("div", "msg-bubble", msg.text));
    row.appendChild(body);
    return row;
  }

  function appendMessageNode(msg) {
    const box = $("#messages");
    if (!box) return;
    const key = dateOf(msg.created_at).toDateString();
    if (key !== state.lastDay) {
      state.lastDay = key;
      box.appendChild(el("div", "day-sep", dayLabel(msg.created_at)));
    }
    const empty = box.querySelector(".empty-state");
    if (empty) empty.remove();
    box.appendChild(messageNode(msg));
  }

  function addMessage(msg, options = {}) {
    if (!msg || msg.id == null) return;
    if (!state.room || msg.room_id !== state.room.id) return;
    if (state.seen.has(msg.id)) return;
    state.seen.add(msg.id);
    state.messages.push(msg);
    const near = nearBottom();
    appendMessageNode(msg);
    const follow = options.forceScroll || (state.prefs.autoscroll !== false && near);
    if (options.scroll !== false && follow) scrollToBottom();
    const own = !!(state.me && msg.user_id === state.me.id);
    maybeNotify(msg);
    if (document.hidden || !document.hasFocus()) {
      if (!own) {
        const current = Number(state.room.unread) || 0;
        setRoomUnread(state.room.id, current + 1);
      }
    } else if (!own) {
      markRoomRead(state.room.id, msg.id);
    }
  }

  function nearBottom() {
    const box = $("#messages");
    if (!box) return true;
    return box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  }

  function scrollToBottom() {
    const box = $("#messages");
    if (box) box.scrollTop = box.scrollHeight;
  }

  function resetComposer() {
    const input = $("#msg-input");
    if (!input) return;
    input.value = "";
    input.style.height = "";
    updateMuteUI();
    input.focus();
  }

  function updateMuteUI() {
    const bar = $("#muted-bar");
    const input = $("#msg-input");
    const send = $("#btn-send");
    const muted = isMutedNow();
    if (muted && state.mutedUntil !== null && state.mutedUntil !== 0 && Number(state.mutedUntil) <= Math.floor(Date.now() / 1000)) {
      state.mutedUntil = null;
    }
    const active = isMutedNow();
    if (input) input.disabled = active;
    if (send) send.disabled = active;
    if (!bar) return;
    bar.classList.toggle("hidden", !active);
    if (active) {
      bar.textContent = state.mutedUntil === 0
        ? "你已被最高管理员永久禁言，无法在本房间发言。"
        : "你已被最高管理员禁言，剩余 " + fmtRemain(state.mutedUntil) + "。";
    }
    updateAttachUI();
  }

  function applySelfMuteFromMembers() {
    if (!state.me) return;
    const me = state.members.find((m) => m.id === state.me.id);
    if (me && me.muted_until !== null && me.muted_until !== undefined) {
      state.mutedUntil = me.muted_until;
    } else {
      state.mutedUntil = null;
    }
    updateMuteUI();
  }

  async function sendMessage() {
    if (!state.me) return;
    if (!state.room) { toast("请先选择房间", "err"); return; }
    if (isMutedNow()) { updateMuteUI(); toast("你已被禁言，暂时不能发言", "err"); return; }
    const input = $("#msg-input");
    const button = $("#btn-send");
    const text = input.value.replace(/\r/g, "").trim();
    if (!text) return;
    if (text.length > 2000) { toast("消息最多 2000 个字符", "err"); return; }
    button.disabled = true;
    try {
      const res = await api("/api/rooms/" + state.room.id + "/messages", {
        method: "POST",
        body: { text },
      });
      input.value = "";
      input.style.height = "";
      if (res && res.message) addMessage(res.message, { forceScroll: true });
      input.focus();
    } catch (err) {
      if (err.code === "mute") {
        state.mutedUntil = err.data && err.data.muted_until !== undefined ? err.data.muted_until : 0;
        updateMuteUI();
        toast("你已被禁言", "err");
      } else if (err.code === "not_member") {
        toast("你已不在这个房间", "err");
        loadRooms();
      } else if (err.code === "auth") {
        return;
      } else {
        toast(err.message, "err");
      }
    } finally {
      button.disabled = isMutedNow();
    }
  }

  /* ---------------- 文件传输 ---------------- */

  const uploadQueue = [];
  let uploadBusy = false;

  function trayVisible(show) {
    const tray = $("#upload-tray");
    if (tray) tray.classList.toggle("hidden", !show);
  }

  function removeUploadItem(item) {
    if (!item || !item.parentNode) return;
    item.remove();
    const tray = $("#upload-tray");
    if (tray && !tray.children.length) trayVisible(false);
  }

  function createUploadItem(file) {
    const item = el("div", "upload-item");
    const top = el("div", "up-top");
    const name = el("span", "up-name", file.name || "file");
    name.title = file.name || "file";
    const status = el("span", "up-status", "排队中");
    top.appendChild(name);
    top.appendChild(status);
    const track = el("div", "up-track");
    const bar = el("i", "up-bar");
    track.appendChild(bar);
    const meta = el("div", "up-meta");
    const size = el("span", "", fmtBytes(file.size));
    const speed = el("span", "up-speed", "等待中");
    const cancel = el("button", "up-cancel", "取消");
    cancel.type = "button";
    meta.appendChild(size);
    meta.appendChild(speed);
    meta.appendChild(cancel);
    item.appendChild(top);
    item.appendChild(track);
    item.appendChild(meta);
    item._status = status;
    item._bar = bar;
    item._speed = speed;
    item._cancel = cancel;
    item._file = file;
    cancel.addEventListener("click", () => {
      item._canceled = true;
      if (item._xhr) {
        try { item._xhr.abort(); } catch (err) {}
      }
      status.textContent = "已取消";
      speed.textContent = "—";
      item.classList.add("canceled");
      setTimeout(() => {
        removeUploadItem(item);
        pumpUploads();
      }, 900);
    });
    const tray = $("#upload-tray");
    if (tray) {
      tray.appendChild(item);
      trayVisible(true);
    }
    return item;
  }

  function enqueueFiles(fileList) {
    if (!state.room) { toast("请先选择房间再发送文件", "err"); return; }
    if (isMutedNow()) { updateMuteUI(); toast("你已被禁言，暂时不能发送文件", "err"); return; }
    const files = Array.from(fileList || []).filter((f) => f && typeof f.size === "number");
    if (!files.length) return;
    files.forEach((file) => {
      const item = createUploadItem(file);
      uploadQueue.push({ file, item });
    });
    pumpUploads();
  }

  function pumpUploads() {
    if (uploadBusy) return;
    let next = null;
    while (uploadQueue.length) {
      const candidate = uploadQueue.shift();
      if (candidate.item._canceled) {
        removeUploadItem(candidate.item);
        continue;
      }
      next = candidate;
      break;
    }
    if (!next) return;
    uploadBusy = true;
    startUpload(next.file, next.item);
  }

  function startUpload(file, item) {
    const room = state.room;
    if (!room) {
      item._status.textContent = "房间已关闭";
      uploadBusy = false;
      return;
    }
    const xhr = new XMLHttpRequest();
    item._xhr = xhr;
    const started = performance.now();
    let lastTick = started;
    let lastLoaded = 0;
    let lastSpeed = 0;
    item._status.textContent = "连接中…";
    xhr.open("POST", "/api/rooms/" + room.id + "/files");
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name || "file"));
    xhr.setRequestHeader("X-File-Mime", file.type || "application/octet-stream");
    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable) return;
      const now = performance.now();
      const elapsed = Math.max(1, now - lastTick);
      const delta = ev.loaded - lastLoaded;
      if (elapsed >= 120 || ev.loaded >= ev.total) {
        const instant = (delta * 1000) / elapsed;
        lastSpeed = lastSpeed ? lastSpeed * 0.65 + instant * 0.35 : instant;
        lastTick = now;
        lastLoaded = ev.loaded;
      }
      const percent = ev.total ? Math.min(100, (ev.loaded / ev.total) * 100) : 0;
      item._bar.style.width = percent.toFixed(1) + "%";
      item._status.textContent = "上传中 " + percent.toFixed(0) + "%";
      const totalElapsed = Math.max(0.001, (now - started) / 1000);
      const avg = ev.loaded / totalElapsed;
      const speedNow = lastSpeed || avg;
      const remain = speedNow > 0 ? Math.max(0, (ev.total - ev.loaded) / speedNow) : 0;
      item._speed.textContent = fmtSpeed(speedNow) + (ev.loaded < ev.total ? " · 剩余 " + fmtRemainSeconds(remain) : "");
    };
    xhr.onload = () => {
      uploadBusy = false;
      item._xhr = null;
      let data = null;
      try { data = JSON.parse(xhr.responseText || "null"); } catch (err) {}
      if (xhr.status >= 200 && xhr.status < 300 && data && data.message) {
        const seconds = Math.max(0.001, (performance.now() - started) / 1000);
        const avg = file.size / seconds;
        item._bar.style.width = "100%";
        item._status.textContent = "传输完成";
        item._speed.textContent = fmtBytes(file.size) + " · 平均 " + fmtSpeed(avg) + " · " + seconds.toFixed(seconds < 10 ? 1 : 0) + "s";
        item.classList.add("done");
        addMessage(data.message, { forceScroll: true });
        setTimeout(() => removeUploadItem(item), 4500);
      } else {
        const message = (data && data.error) || ("上传失败（" + xhr.status + "）");
        item._status.textContent = "失败";
        item._speed.textContent = message;
        item.classList.add("failed");
        if (xhr.status === 401) {
          handleAuthLoss();
          return;
        }
        if (data && data.code === "mute") {
          state.mutedUntil = data.muted_until !== undefined ? data.muted_until : 0;
          updateMuteUI();
        }
        toast(message, "err", 5200);
        setTimeout(() => removeUploadItem(item), 9000);
      }
      pumpUploads();
      updateAttachUI();
    };
    xhr.onerror = () => {
      uploadBusy = false;
      item._xhr = null;
      item._status.textContent = "网络中断";
      item._speed.textContent = "请检查服务器是否仍在运行";
      item.classList.add("failed");
      pumpUploads();
    };
    xhr.onabort = () => {
      if (uploadBusy) uploadBusy = false;
      item._xhr = null;
      item._status.textContent = "已取消";
      item._speed.textContent = "—";
      setTimeout(() => removeUploadItem(item), 700);
      pumpUploads();
    };
    xhr.send(file);
  }

  function fmtRemainSeconds(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return sec + " 秒";
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    if (m < 60) return m + " 分 " + pad2(s) + " 秒";
    const h = Math.floor(m / 60);
    return h + " 小时 " + pad2(m % 60) + " 分";
  }

  function cancelUploads() {
    uploadQueue.length = 0;
    const tray = $("#upload-tray");
    if (tray) {
      Array.from(tray.children).forEach((item) => {
        if (item._xhr) {
          try { item._xhr.abort(); } catch (err) {}
        }
      });
      tray.textContent = "";
      trayVisible(false);
    }
    uploadBusy = false;
  }

  function updateAttachUI() {
    const btn = $("#btn-attach");
    if (!btn) return;
    btn.disabled = !state.room || isMutedNow();
  }

  /* ---------------- SSE ---------------- */

  function setConn(mode) {
    const badge = $("#conn-badge");
    const warn = $("#conn-warning");
    if (badge) {
      badge.classList.toggle("on", mode === "on");
      badge.classList.toggle("off", mode !== "on");
      badge.textContent = mode === "on" ? "已连接" : (mode === "conn" ? "连接中" : "重连中");
    }
    if (warn) warn.classList.toggle("hidden", mode !== "off");
  }

  function closeES() {
    if (state.reconnectTimer) {
      clearTimeout(state.reconnectTimer);
      state.reconnectTimer = null;
    }
    if (state.es) {
      try { state.es.close(); } catch (err) {}
      state.es = null;
    }
  }

  function scheduleReconnect(roomId) {
    if (state.reconnectTimer) clearTimeout(state.reconnectTimer);
    state.reconnectTimer = setTimeout(async () => {
      state.reconnectTimer = null;
      if (!state.room || state.room.id !== roomId) return;
      try { await refreshMe(); } catch (err) {}
      if (state.me && !state.es) connectES(roomId);
    }, 4000);
  }

  function connectES(roomId) {
    closeES();
    setConn("conn");
    let es;
    try {
      es = new EventSource("/api/events?room=" + encodeURIComponent(roomId));
    } catch (err) {
      setConn("off");
      scheduleReconnect(roomId);
      return;
    }
    state.es = es;

    es.addEventListener("hello", () => {
      if (state.es !== es) return;
      setConn("on");
    });

    es.addEventListener("presence", (ev) => {
      if (state.es !== es) return;
      let data;
      try { data = JSON.parse(ev.data); } catch (err) { return; }
      if (!state.room || state.room.id !== roomId) return;
      state.members = Array.isArray(data.members) ? data.members : [];
      renderMembers();
      applySelfMuteFromMembers();
    });

    es.addEventListener("message", (ev) => {
      if (state.es !== es) return;
      let data;
      try { data = JSON.parse(ev.data); } catch (err) { return; }
      if (data && data.message) addMessage(data.message);
    });

    es.addEventListener("kicked", (ev) => {
      if (state.es !== es) return;
      let data = {};
      try { data = JSON.parse(ev.data); } catch (err) {}
      const kickedRoom = data.room_id || roomId;
      toast(data.text || "你已被最高管理员移出房间", "err", 6000);
      if (state.room && state.room.id === kickedRoom) {
        closeES();
        state.room = null;
        state.messages = [];
        state.members = [];
        state.seen = new Set();
        state.mutedUntil = null;
        try { localStorage.removeItem("ipn_room"); } catch (err) {}
        renderHeader();
        renderMembers();
        showMessagesLoading();
        loadRooms().then(() => {
          const lobby = findLobby();
          if (lobby) selectRoom(lobby);
        });
      } else {
        loadRooms({ silent: true });
      }
    });

    es.addEventListener("muted", (ev) => {
      if (state.es !== es) return;
      let data = {};
      try { data = JSON.parse(ev.data); } catch (err) {}
      if (state.room && state.room.id === roomId) {
        state.mutedUntil = data.until_ts === undefined ? 0 : data.until_ts;
        updateMuteUI();
        toast("你已被最高管理员禁言：" + fmtRemain(state.mutedUntil), "err", 5200);
      }
    });

    es.addEventListener("unmuted", (ev) => {
      if (state.es !== es) return;
      if (state.room && state.room.id === roomId) {
        state.mutedUntil = null;
        updateMuteUI();
        toast("禁言已解除", "ok");
      }
    });

    es.addEventListener("roominfo", (ev) => {
      if (state.es !== es) return;
      let data;
      try { data = JSON.parse(ev.data); } catch (err) { return; }
      if (!data || !state.room || state.room.id !== roomId) return;
      state.room.topic = String(data.topic || "");
      const listed = state.rooms.find((r) => r.id === roomId);
      if (listed) listed.topic = state.room.topic;
      renderTopic();
      toast("房间公告已更新", "gold", 2600);
    });

    es.addEventListener("security", (ev) => {
      if (state.es !== es) return;
      let data;
      try { data = JSON.parse(ev.data); } catch (err) { return; }
      if (!data) return;
      const previous = state.security ? Number(state.security.generation || 0) : -1;
      if (state.security && state.security.can_rotate !== undefined) {
        data.can_rotate = state.security.can_rotate;
      }
      state.security = data;
      renderSecurity();
      const next = Number(data.generation || 0);
      if (previous >= 0 && next > previous) {
        toast("加密密钥已轮换 · 第 " + next + " 代", "gold", 2600);
      }
    });

    es.onerror = () => {
      if (state.es !== es) return;
      setConn("off");
      if (es.readyState === EventSource.CLOSED) {
        scheduleReconnect(roomId);
      }
    };
  }

  /* ---------------- 加密保险库 ---------------- */

  function securityReasonLabel(reason) {
    const text = String(reason || "");
    if (!text) return "尚未记录";
    if (text === "startup") return "服务器启动 · 自动轮换";
    if (text.indexOf("file:") === 0) return "项目文件被读取 / 复制 / 打开";
    if (text.indexOf("interval") === 0) return "定时随机轮换";
    if (text.indexOf("manual:") === 0) return "最高管理员手动轮换";
    if (text.indexOf("migrate") === 0) return "历史消息迁移";
    return text;
  }

  function securityRow(parent, label, value, tone) {
    const row = el("div", "sec-vault-row" + (tone ? " " + tone : ""));
    row.appendChild(el("span", "sec-vault-label", label));
    row.appendChild(el("b", "sec-vault-value", value));
    parent.appendChild(row);
  }

  function renderSecurity() {
    const sec = state.security;
    const chip = $("#btn-security");
    const chipGen = $("#security-gen");
    if (!sec) {
      if (chipGen) chipGen.textContent = "--";
      return;
    }
    const generation = Number(sec.generation || 0);
    if (chipGen) chipGen.textContent = String(generation).padStart(2, "0");
    if (chip) {
      chip.classList.add("armed");
      chip.title = "加密保险库第 " + generation + " 代 · 点击查看";
    }
    const big = $("#security-gen-big");
    if (big) big.textContent = String(generation).padStart(2, "0");

    const box = $("#security-vault-rows");
    if (!box) return;
    box.textContent = "";
    securityRow(box, "消息静态加密", sec.at_rest === "message text" ? "已启用 · 每条消息独立加密" : String(sec.at_rest || "—"), "good");
    securityRow(box, "密码算法", String(sec.cipher || "—"));
    securityRow(box, "密钥派生", String(sec.kdf || "—"));
    securityRow(box, "当前密钥代", "GEN " + String(generation).padStart(2, "0"));
    securityRow(box, "当前密钥 ID", String(sec.active_key || "—"), "mono");
    securityRow(box, "保留历史密钥", String(sec.keys_retained || 0) + " 把 · 仅供旧消息解密");
    securityRow(box, "最近轮换", fmtDateTime(sec.rotated_at) + " · " + securityReasonLabel(sec.last_reason));
    securityRow(box, "文件哨兵", String(sec.watch_files || 0) + " 个文件 · 每 " + String(sec.watch_interval_ms || 0) + " ms 巡检");
    const interval = Array.isArray(sec.auto_rotation_seconds) ? sec.auto_rotation_seconds : [];
    securityRow(box, "随机轮换周期", interval.length === 2 ? interval[0] + " – " + interval[1] + " 秒" : "—");
    securityRow(box, "传输通道", String(sec.transport || "—"), sec.transport === "TLS" ? "good" : "warn");
    securityRow(box, "所有者文件（.tsowner）", "独立保管 · 手动轮换", "gold");

    const errorBox = $("#security-error");
    if (errorBox) {
      errorBox.textContent = "";
      if (sec.initial_error) {
        errorBox.textContent = "保险库异常：" + sec.initial_error;
        errorBox.classList.remove("hidden");
      } else {
        errorBox.classList.add("hidden");
      }
    }
    const rotate = $("#btn-security-rotate");
    if (rotate) {
      const canRotate = !!sec.can_rotate;
      rotate.disabled = !canRotate;
      rotate.textContent = canRotate ? "立即轮换全部数据密钥" : "仅最高权限可手动轮换";
    }
  }

  async function loadSecurity(showErrors) {
    try {
      const data = await api("/api/security", { silent: true });
      state.security = data;
      renderSecurity();
      return data;
    } catch (err) {
      if (showErrors) toast("加密状态读取失败：" + err.message, "err");
      return null;
    }
  }

  function openSecurity() {
    renderSecurity();
    openDlg("#dlg-security");
    loadSecurity(true).catch(() => {});
  }

  async function rotateSecurity(button) {
    if (!state.security || !state.security.can_rotate) {
      toast("只有激活最高权限的最高管理员可以手动轮换", "err");
      return;
    }
    button.disabled = true;
    const oldLabel = button.textContent;
    button.textContent = "正在生成新密钥…";
    try {
      const res = await api("/api/security/rotate", { method: "POST", body: {} });
      if (res.security) {
        const keep = state.security.can_rotate;
        state.security = res.security;
        state.security.can_rotate = keep;
        renderSecurity();
      } else {
        await loadSecurity();
      }
      toast("密钥轮换完成 · 新消息使用全新密钥", "ok", 4200);
    } catch (err) {
      toast(err.message, "err", 4200);
    } finally {
      button.disabled = false;
      if (button.textContent === "正在生成新密钥…") button.textContent = oldLabel;
      renderSecurity();
    }
  }

  /* ---------------- 万能工具箱 ---------------- */

  const toolboxState = {
    ping: null,
    stats: null,
    port: null,
    speed: null,
    password: "",
  };
  let toolboxPingBusy = false;
  let toolboxSpeedBusy = false;

  function toolboxUrls() {
    const urls = [];
    const push = (u) => {
      if (!u) return;
      const text = String(u).replace(/\/+$/, "");
      if (text && urls.indexOf(text) === -1) urls.push(text);
    };
    push(location.origin);
    if (state.meta && Array.isArray(state.meta.lan_urls)) {
      state.meta.lan_urls.forEach(push);
    }
    return urls;
  }

  function fillToolboxUrls() {
    const select = $("#tool-qr-select");
    if (!select) return;
    const current = select.value;
    const urls = toolboxUrls();
    select.textContent = "";
    urls.forEach((url) => {
      const option = document.createElement("option");
      option.value = url;
      option.textContent = url;
      select.appendChild(option);
    });
    if (current && urls.indexOf(current) !== -1) select.value = current;
    if (!select.value && urls.length) select.value = urls[0];
    updateToolboxQr();
  }

  function updateToolboxQr() {
    const select = $("#tool-qr-select");
    const img = $("#tool-qr-img");
    const link = $("#tool-open-url");
    if (!select || !img) return;
    const url = select.value;
    if (!url) {
      img.removeAttribute("src");
      return;
    }
    img.src = "/api/tool/qr?text=" + encodeURIComponent(url) + "&t=" + Date.now();
    img.alt = "二维码：" + url;
    if (link) link.href = url;
  }

  function toolboxChip(label, value, cls) {
    const chip = el("span", "toolbox-chip" + (cls ? " " + cls : ""));
    chip.appendChild(el("i", "toolbox-chip-dot"));
    chip.appendChild(document.createTextNode(label + " "));
    chip.appendChild(el("b", "", value));
    return chip;
  }

  function renderToolboxChips() {
    const box = $("#toolbox-chips");
    if (!box) return;
    const stats = toolboxState.stats;
    const ping = toolboxState.ping;
    const sec = stats && stats.security ? stats.security : state.security;
    box.textContent = "";
    box.appendChild(toolboxChip("LINK", ping ? Math.round(ping.avg) + " MS" : "…", ping && ping.avg > 120 ? "warn" : "good"));
    box.appendChild(toolboxChip("GEN", sec && sec.generation != null ? String(sec.generation) : "--", "gold"));
    box.appendChild(toolboxChip("ONLINE", stats ? String(stats.online_sessions) : "…", ""));
    box.appendChild(toolboxChip("PORT", stats ? String(stats.port) : (state.meta && state.meta.port) || "--", ""));
    box.appendChild(toolboxChip("LINK MODE", stats ? (stats.tls ? "TLS" : "HTTP") : "…", stats && !stats.tls ? "warn" : "good"));
  }

  function fmtUptime(seconds) {
    let sec = Math.max(0, Math.floor(Number(seconds) || 0));
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    if (d > 0) return d + " 天 " + h + " 小时";
    if (h > 0) return h + " 小时 " + m + " 分";
    if (m > 0) return m + " 分 " + (sec % 60) + " 秒";
    return sec + " 秒";
  }

  async function toolboxPing() {
    if (toolboxPingBusy) return;
    toolboxPingBusy = true;
    const button = $("#tool-ping-run");
    const result = $("#tool-ping-result");
    if (button) button.disabled = true;
    if (result) {
      result.textContent = "正在测量到服务器的往返延迟…";
      result.className = "tool-readout";
    }
    const samples = [];
    let uptime = 0;
    for (let i = 0; i < 6; i += 1) {
      const started = performance.now();
      try {
        const data = await api("/api/tool/ping?t=" + Date.now() + "&i=" + i, { silent: true });
        samples.push(performance.now() - started);
        uptime = Number(data.uptime || uptime);
      } catch (err) {
        if (err.status === 401) {
          if (button) button.disabled = false;
          toolboxPingBusy = false;
          handleAuthLoss();
          return;
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 55));
    }
    toolboxPingBusy = false;
    if (button) button.disabled = false;
    if (!samples.length) {
      if (result) {
        result.textContent = "测量失败：无法连接服务器";
        result.className = "tool-readout bad";
      }
      return;
    }
    const min = Math.min.apply(null, samples);
    const max = Math.max.apply(null, samples);
    const avg = samples.reduce((a, b) => a + b, 0) / samples.length;
    let jitter = 0;
    for (let i = 1; i < samples.length; i += 1) {
      jitter += Math.abs(samples[i] - samples[i - 1]);
    }
    jitter = jitter / Math.max(1, samples.length - 1);
    toolboxState.ping = { samples, min, max, avg, jitter, uptime };
    const bars = $("#tool-ping-bars");
    if (bars) {
      bars.textContent = "";
      samples.forEach((value, index) => {
        const bar = el("i", "ping-bar");
        const height = Math.max(12, Math.min(100, 100 - value * 0.55));
        bar.style.height = height + "%";
        bar.style.animationDelay = (index * 40) + "ms";
        if (value > 150) bar.classList.add("bad");
        else if (value > 60) bar.classList.add("warn");
        bar.title = "样本 " + (index + 1) + "：" + value.toFixed(1) + " ms";
        bars.appendChild(bar);
      });
    }
    const quality = avg < 15 ? "极佳" : avg < 60 ? "良好" : avg < 150 ? "一般" : "偏高";
    if (result) {
      result.textContent = "平均 " + avg.toFixed(1) + " ms · 最小 " + min.toFixed(1) + " ms · 最大 " + max.toFixed(1) + " ms · " + quality;
      result.className = "tool-readout " + (avg < 60 ? "good" : avg < 150 ? "warn" : "bad");
    }
    renderToolboxChips();
    const link = $("#tool-link-info");
    if (link && toolboxState.stats) renderToolboxLinkInfo();
  }

  function renderToolboxLinkInfo() {
    const box = $("#tool-link-info");
    if (!box) return;
    const stats = toolboxState.stats;
    if (!stats) {
      box.textContent = "";
      box.appendChild(el("div", "tool-kv-empty", "正在读取服务器信息…"));
      return;
    }
    const rows = [
      ["当前地址", location.origin],
      ["客户端 IP", stats.client_ip || "—"],
      ["服务端口", String(stats.port) + (stats.tls ? " · TLS" : " · HTTP")],
      ["在线会话", String(stats.online_sessions)],
      ["运行时长", fmtUptime(stats.uptime)],
      ["密钥世代", stats.security && stats.security.generation != null ? "GEN " + stats.security.generation : "—"],
      ["局域网实例", String((stats.lan_urls || []).length) + " 个地址"],
    ];
    box.textContent = "";
    rows.forEach(([label, value]) => {
      const row = el("div", "tool-kv-row");
      row.appendChild(el("span", "tool-kv-label", label));
      row.appendChild(el("span", "tool-kv-value", value));
      box.appendChild(row);
    });
  }

  function toolStat(label, value, sub, cls) {
    const cell = el("div", "tool-stat" + (cls ? " " + cls : ""));
    cell.appendChild(el("span", "tool-stat-label", label));
    cell.appendChild(el("b", "tool-stat-value", value));
    if (sub) cell.appendChild(el("small", "tool-stat-sub", sub));
    return cell;
  }

  function renderToolboxStats() {
    const box = $("#tool-stats");
    if (!box) return;
    const stats = toolboxState.stats;
    if (!stats) {
      box.textContent = "";
      box.appendChild(el("div", "tool-stat-empty", "读取失败，请刷新"));
      return;
    }
    box.textContent = "";
    const counts = stats.counts || {};
    box.appendChild(toolStat("在线会话", String(stats.online_sessions), "实时 SSE 连接"));
    box.appendChild(toolStat("注册用户", String(counts.users || 0), "服务器账号总数"));
    box.appendChild(toolStat("房间", String(counts.rooms || 0), "公开 + 私密"));
    box.appendChild(toolStat("消息", String(counts.messages || 0), "静态加密存储"));
    box.appendChild(toolStat("文件", String(counts.files || 0), fmtBytes(counts.file_bytes || 0), "gold"));
    box.appendChild(toolStat("数据库", fmtBytes(stats.db_bytes), "SQLite WAL"));
    box.appendChild(toolStat("磁盘剩余", fmtBytes(stats.disk ? stats.disk.free : 0), stats.disk ? "已用 " + stats.disk.percent + "%" : "", stats.disk && stats.disk.percent > 90 ? "bad" : ""));
    box.appendChild(toolStat("运行时长", fmtUptime(stats.uptime), "v" + (stats.version || "")));
    renderToolboxLinkInfo();
    renderToolboxChips();
  }

  async function loadToolboxStats() {
    try {
      const data = await api("/api/tool/stats", { silent: true });
      toolboxState.stats = data;
      renderToolboxStats();
    } catch (err) {
      if (err.status === 401) {
        handleAuthLoss();
        return;
      }
      const box = $("#tool-stats");
      if (box) {
        box.textContent = "";
        box.appendChild(el("div", "tool-stat-empty", "读取失败：" + err.message));
      }
    }
  }

  function openToolbox() {
    openDlg("#dlg-toolbox");
    const form = $("#tool-port-form");
    if (form) {
      const host = form.elements.host;
      const port = form.elements.port;
      if (host && !host.value) host.value = location.hostname || "127.0.0.1";
      if (port && !port.value) port.value = String((state.meta && state.meta.port) || location.port || 8765);
    }
    fillToolboxUrls();
    renderToolboxChips();
    for (let i = 0; i < 6; i += 1) {
      const bar = el("i", "ping-bar");
      bar.style.height = "20%";
      const bars = $("#tool-ping-bars");
      if (bars && !bars.children.length) bars.appendChild(bar);
    }
    toolboxPing();
    loadToolboxStats();
    if (!toolboxState.password) toolboxGeneratePassword();
  }

  async function toolboxPortCheck(event) {
    if (event) event.preventDefault();
    const form = $("#tool-port-form");
    const result = $("#tool-port-result");
    if (!form) return;
    const submit = form.querySelector("button[type=submit]");
    const host = String(form.elements.host.value || "").trim();
    const port = Number(form.elements.port.value || 0);
    if (!host || !port) {
      toast("请填写主机和端口", "err");
      return;
    }
    submit.disabled = true;
    result.className = "tool-result";
    result.textContent = "正在建立 TCP 连接…";
    try {
      const data = await api("/api/tool/portcheck", {
        method: "POST",
        body: { host, port },
      });
      toolboxState.port = data;
      if (data.reachable) {
        result.className = "tool-result good";
        result.textContent = "可达 · " + data.address + ":" + data.port + " · " + data.latency_ms + " ms";
      } else {
        result.className = "tool-result bad";
        result.textContent = "不可达 · " + (data.error || "连接失败");
      }
    } catch (err) {
      result.className = "tool-result bad";
      result.textContent = err.message;
    } finally {
      submit.disabled = false;
    }
  }

  function toolboxFillCurrentServer() {
    const form = $("#tool-port-form");
    if (!form) return;
    form.elements.host.value = location.hostname || "127.0.0.1";
    form.elements.port.value = String((state.meta && state.meta.port) || location.port || 8765);
  }

  function toolSpeedSize() {
    const select = $("#tool-speed-size");
    return select ? Math.max(1, Number(select.value) || 8192) : 8 * 1024 * 1024;
  }

  function toolSpeedProgress(loaded, total, prefix) {
    const bar = $("#tool-speed-bar");
    const result = $("#tool-speed-result");
    const percent = total > 0 ? Math.min(100, (loaded / total) * 100) : 0;
    if (bar) bar.style.width = percent.toFixed(1) + "%";
    if (result) {
      result.className = "tool-readout";
      result.textContent = prefix + " " + fmtBytes(loaded) + " / " + fmtBytes(total) + " · " + percent.toFixed(0) + "%";
    }
  }

  function makeSpeedBlob(size) {
    const seed = new Uint8Array(65536);
    if (window.crypto && window.crypto.getRandomValues) window.crypto.getRandomValues(seed);
    else for (let i = 0; i < seed.length; i += 1) seed[i] = i % 251;
    const parts = [];
    let left = size;
    while (left > 0) {
      const take = Math.min(seed.length, left);
      parts.push(take === seed.length ? seed : seed.subarray(0, take));
      left -= take;
    }
    return new Blob(parts, { type: "application/octet-stream" });
  }

  function toolboxSpeedUpload() {
    if (toolboxSpeedBusy) return;
    const size = toolSpeedSize();
    const blob = makeSpeedBlob(size);
    const xhr = new XMLHttpRequest();
    toolboxSpeedBusy = true;
    const upBtn = $("#tool-speed-up");
    const downBtn = $("#tool-speed-down");
    if (upBtn) upBtn.disabled = true;
    if (downBtn) downBtn.disabled = true;
    toolSpeedProgress(0, size, "正在上传");
    const started = performance.now();
    xhr.open("POST", "/api/tool/speedtest");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) toolSpeedProgress(ev.loaded, ev.total, "正在上传");
    };
    xhr.onload = () => {
      toolboxSpeedBusy = false;
      if (upBtn) upBtn.disabled = false;
      if (downBtn) downBtn.disabled = false;
      const elapsed = Math.max(0.001, (performance.now() - started) / 1000);
      const bytes = size;
      const speed = bytes / elapsed;
      const bar = $("#tool-speed-bar");
      const result = $("#tool-speed-result");
      if (xhr.status >= 200 && xhr.status < 300) {
        if (bar) bar.style.width = "100%";
        toolboxState.speed = { direction: "上传", bytes, seconds: elapsed, bytesPerSecond: speed };
        result.className = "tool-readout good";
        result.textContent = "上传 " + fmtSpeed(speed) + " · " + ((bytes * 8) / elapsed / 1e6).toFixed(1) + " Mbps · " + elapsed.toFixed(2) + " 秒";
      } else {
        let message = "上传测速失败（" + xhr.status + "）";
        try {
          const data = JSON.parse(xhr.responseText || "null");
          if (data && data.error) message = data.error;
        } catch (err) {}
        result.className = "tool-readout bad";
        result.textContent = message;
      }
    };
    xhr.onerror = () => {
      toolboxSpeedBusy = false;
      if (upBtn) upBtn.disabled = false;
      if (downBtn) downBtn.disabled = false;
      const result = $("#tool-speed-result");
      result.className = "tool-readout bad";
      result.textContent = "上传测速失败：网络中断";
    };
    xhr.send(blob);
  }

  function toolboxSpeedDownload() {
    if (toolboxSpeedBusy) return;
    const size = toolSpeedSize();
    const xhr = new XMLHttpRequest();
    toolboxSpeedBusy = true;
    const upBtn = $("#tool-speed-up");
    const downBtn = $("#tool-speed-down");
    if (upBtn) upBtn.disabled = true;
    if (downBtn) downBtn.disabled = true;
    toolSpeedProgress(0, size, "正在下载");
    const started = performance.now();
    xhr.open("GET", "/api/tool/speedtest?bytes=" + size + "&t=" + Date.now());
    xhr.responseType = "arraybuffer";
    xhr.onprogress = (ev) => {
      if (ev.lengthComputable) toolSpeedProgress(ev.loaded, ev.total, "正在下载");
    };
    xhr.onload = () => {
      toolboxSpeedBusy = false;
      if (upBtn) upBtn.disabled = false;
      if (downBtn) downBtn.disabled = false;
      const elapsed = Math.max(0.001, (performance.now() - started) / 1000);
      const result = $("#tool-speed-result");
      const bar = $("#tool-speed-bar");
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response) {
        const bytes = xhr.response.byteLength || size;
        const speed = bytes / elapsed;
        if (bar) bar.style.width = "100%";
        toolboxState.speed = { direction: "下载", bytes, seconds: elapsed, bytesPerSecond: speed };
        result.className = "tool-readout good";
        result.textContent = "下载 " + fmtSpeed(speed) + " · " + ((bytes * 8) / elapsed / 1e6).toFixed(1) + " Mbps · " + elapsed.toFixed(2) + " 秒";
      } else {
        result.className = "tool-readout bad";
        result.textContent = "下载测速失败（" + xhr.status + "）";
      }
    };
    xhr.onerror = () => {
      toolboxSpeedBusy = false;
      if (upBtn) upBtn.disabled = false;
      if (downBtn) downBtn.disabled = false;
      const result = $("#tool-speed-result");
      result.className = "tool-readout bad";
      result.textContent = "下载测速失败：网络中断";
    };
    xhr.send();
  }

  function bytesToB64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function b64ToText(value) {
    const clean = String(value || "").replace(/\s+/g, "");
    const binary = atob(clean);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }

  function sha256Hex(value) {
    const K = [
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    const rotr = (x, n) => ((x >>> n) | (x << (32 - n))) >>> 0;
    const data = new TextEncoder().encode(String(value || ""));
    const paddedLength = (((data.length + 9 + 63) >> 6) << 6);
    const padded = new Uint8Array(paddedLength);
    padded.set(data);
    padded[data.length] = 0x80;
    const view = new DataView(padded.buffer);
    const bits = data.length * 8;
    view.setUint32(paddedLength - 8, Math.floor(bits / 0x100000000));
    view.setUint32(paddedLength - 4, bits >>> 0);
    const w = new Uint32Array(64);
    for (let offset = 0; offset < paddedLength; offset += 64) {
      for (let i = 0; i < 16; i += 1) w[i] = view.getUint32(offset + i * 4);
      for (let i = 16; i < 64; i += 1) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, h] = H;
      for (let i = 0; i < 64; i += 1) {
        const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const ch = (e & f) ^ (~e & g);
        const temp1 = (h + S1 + ch + K[i] + w[i]) >>> 0;
        const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const temp2 = (S0 + maj) >>> 0;
        h = g;
        g = f;
        f = e;
        e = (d + temp1) >>> 0;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0;
      H[1] = (H[1] + b) >>> 0;
      H[2] = (H[2] + c) >>> 0;
      H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0;
      H[5] = (H[5] + f) >>> 0;
      H[6] = (H[6] + g) >>> 0;
      H[7] = (H[7] + h) >>> 0;
    }
    return H.map((x) => x.toString(16).padStart(8, "0")).join("");
  }

  async function toolboxCodeAction(mode) {
    const input = $("#tool-text");
    const output = $("#tool-text-result");
    if (!input || !output) return;
    const text = input.value;
    try {
      if (mode === "b64e") {
        output.textContent = bytesToB64(new TextEncoder().encode(text));
      } else if (mode === "b64d") {
        output.textContent = b64ToText(text);
      } else if (mode === "urle") {
        output.textContent = encodeURIComponent(text);
      } else if (mode === "urld") {
        output.textContent = decodeURIComponent(text);
      } else if (mode === "sha") {
        output.textContent = sha256Hex(text);
      } else if (mode === "copy") {
        const ok = await copyText(output.textContent || "");
        toast(ok ? "结果已复制" : "复制失败", ok ? "ok" : "err");
      }
    } catch (err) {
      output.textContent = "处理失败：" + (err && err.message ? err.message : "输入格式不正确");
    }
  }

  function toolboxRandomInt(max) {
    if (window.crypto && window.crypto.getRandomValues) {
      const value = new Uint32Array(1);
      const limit = Math.floor(0x100000000 / max) * max;
      do {
        window.crypto.getRandomValues(value);
      } while (value[0] >= limit);
      return value[0] % max;
    }
    return Math.floor(Math.random() * max);
  }

  function toolboxGeneratePassword() {
    const sizeInput = $("#tool-pw-size");
    const lengthLabel = $("#tool-pw-len");
    const symbols = $("#tool-pw-symbols");
    const output = $("#tool-pw");
    if (!output) return;
    const length = Math.max(8, Math.min(64, Number(sizeInput ? sizeInput.value : 24) || 24));
    if (lengthLabel) lengthLabel.textContent = String(length);
    const lower = "abcdefghijkmnopqrstuvwxyz";
    const upper = "ABCDEFGHJKLMNPQRSTUVWXYZ";
    const digits = "23456789";
    const special = "!@#$%^&*()-_=+[]{}:,.?";
    const classes = [lower, upper, digits];
    if (!symbols || symbols.checked) classes.push(special);
    const chars = [];
    classes.forEach((cls) => chars.push(cls[toolboxRandomInt(cls.length)]));
    const pool = classes.join("");
    while (chars.length < length) chars.push(pool[toolboxRandomInt(pool.length)]);
    for (let i = chars.length - 1; i > 0; i -= 1) {
      const j = toolboxRandomInt(i + 1);
      const tmp = chars[i];
      chars[i] = chars[j];
      chars[j] = tmp;
    }
    toolboxState.password = chars.slice(0, length).join("");
    output.textContent = toolboxState.password;
  }

  async function toolboxCopy(which) {
    let value = "";
    if (which === "url") {
      const select = $("#tool-qr-select");
      value = select ? select.value : "";
    } else if (which === "password") {
      value = toolboxState.password;
    }
    if (!value) {
      toast("没有可复制的内容", "err");
      return;
    }
    const ok = await copyText(value);
    toast(ok ? "已复制" : "复制失败，请手动选择", ok ? "ok" : "err");
  }

  function toolboxReport() {
    const stats = toolboxState.stats || {};
    const counts = stats.counts || {};
    const ping = toolboxState.ping;
    const lines = [
      "IPNexus diagnostic report",
      "Generated: " + new Date().toISOString(),
      "Page: " + location.origin,
      "Version: " + (stats.version || (state.meta && state.meta.version) || "?"),
      "Client IP: " + (stats.client_ip || "?"),
      "Server port: " + (stats.port || "?"),
      "Transport: " + (stats.tls ? "TLS" : "HTTP"),
      "Uptime: " + fmtUptime(stats.uptime || 0),
      "Online sessions: " + (stats.online_sessions || 0),
      "Users / rooms / messages: " + (counts.users || 0) + " / " + (counts.rooms || 0) + " / " + (counts.messages || 0),
      "Files / bytes: " + (counts.files || 0) + " / " + fmtBytes(counts.file_bytes || 0),
      "Disk free: " + fmtBytes(stats.disk ? stats.disk.free : 0),
      "Security generation: " + (stats.security && stats.security.generation != null ? stats.security.generation : "?"),
      "Ping avg/min/max ms: " + (ping ? ping.avg.toFixed(1) + " / " + ping.min.toFixed(1) + " / " + ping.max.toFixed(1) : "not measured"),
      "Port check: " + (toolboxState.port ? (toolboxState.port.reachable ? "reachable " + toolboxState.port.latency_ms + "ms" : "unreachable " + (toolboxState.port.error || "")) : "not run"),
      "Speed test: " + (toolboxState.speed ? toolboxState.speed.direction + " " + fmtSpeed(toolboxState.speed.bytesPerSecond) + " in " + toolboxState.speed.seconds.toFixed(2) + "s" : "not run"),
    ];
    return lines.join("\n");
  }

  async function toolboxCopyReport() {
    const ok = await copyText(toolboxReport());
    toast(ok ? "诊断报告已复制" : "复制失败", ok ? "ok" : "err");
  }

  /* ---------------- 成员 ---------------- */

  function renderMembers() {
    const box = $("#member-list");
    const count = $("#member-count");
    const note = $("#members-note");
    if (!box) return;
    box.textContent = "";
    if (count) count.textContent = String(state.members.length);

    const onlineCount = state.members.filter((m) => m.online).length;
    if (state.room) {
      state.room.online = onlineCount;
      const listed = state.rooms.find((r) => r.id === state.room.id);
      if (listed) listed.online = onlineCount;
      renderHeader();
      renderLobbyButton();
    }

    if (!state.members.length) {
      box.appendChild(el("div", "room-empty", "还没有成员。"));
      return;
    }

    state.members.forEach((member) => {
      const row = el("div", "member-row" + (member.is_owner ? " supreme-row" : ""));
      row.appendChild(makeAvatar(member));
      const meta = el("div", "member-meta");
      const name = el("div", "member-name" + (member.is_owner ? " gold-name" : ""));
      name.appendChild(document.createTextNode(member.display_name));
      if (state.me && member.id === state.me.id) {
        const you = el("span", "", "（你）");
        you.style.color = "var(--dim)";
        you.style.fontWeight = "400";
        you.style.fontSize = "10px";
        name.appendChild(you);
      }
      meta.appendChild(name);

      const stateLine = el("div", "member-state");
      if (member.is_owner) {
        stateLine.appendChild(document.createTextNode("最高管理员"));
      } else if (member.online) {
        stateLine.textContent = "在线" + (member.sessions > 1 ? " · " + member.sessions + " 个窗口" : "");
        stateLine.classList.add("online");
      } else {
        stateLine.textContent = "离线";
      }
      let mutedText = "";
      if (member.muted_until !== null && member.muted_until !== undefined) {
        mutedText = member.muted_until === 0
          ? "永久禁言"
          : "禁言至 " + fmtTime(member.muted_until) + (dateOf(member.muted_until).toDateString() !== new Date().toDateString() ? "（" + dayLabel(member.muted_until) + "）" : "");
      }
      if (mutedText) {
        stateLine.appendChild(document.createTextNode((stateLine.textContent ? " · " : "") + mutedText));
        stateLine.classList.add("muted");
        stateLine.classList.remove("online");
      }
      meta.appendChild(stateLine);
      row.appendChild(meta);

      if (state.supreme && !member.is_owner && state.me && member.id !== state.me.id) {
        const actions = el("div", "member-actions");
        const manage = el("button", "manage-dot", "⋯");
        manage.type = "button";
        manage.title = "管理 " + member.display_name;
        manage.addEventListener("click", () => openMemberManage(member));
        actions.appendChild(manage);
        row.appendChild(actions);
      }
      box.appendChild(row);
    });

    if (note) {
      note.textContent = state.supreme
        ? "点成员右侧的 ⋯ 可禁言或移出房间。你拥有最高权限，任何人无法对你执行管理操作。"
        : "金色头像框为最高管理员，其他人无法对其执行任何管理操作。";
    }
  }

  /* ---------------- 搜索 / 定位 ---------------- */

  function openSearch() {
    if (!state.room) { toast("请先选择房间", "err"); return; }
    const input = $("#search-input");
    const results = $("#search-results");
    if (results) {
      results.textContent = "";
      results.appendChild(el("div", "search-empty",
        "在“" + state.room.name + "”中搜索全部历史消息与文件名。输入关键词后回车。"));
    }
    openDlg("#dlg-search");
    setTimeout(() => { if (input) input.focus(); }, 60);
  }

  function renderSearchResults(data) {
    const box = $("#search-results");
    if (!box) return;
    box.textContent = "";
    const list = (data && Array.isArray(data.messages)) ? data.messages : [];
    if (!list.length) {
      box.appendChild(el("div", "search-empty",
        "没有找到匹配消息。已扫描 " + (data ? Number(data.scanned || 0) : 0) + " 条记录。"));
      return;
    }
    const head = el("div", "search-hint",
      "找到 " + list.length + " 条结果 · 已扫描 " + Number(data.scanned || 0) + " 条 · 点击可定位");
    box.appendChild(head);
    list.forEach((hit) => {
      const btn = el("button", "search-result");
      btn.type = "button";
      const top = el("div", "sr-top");
      top.appendChild(el("span", "sr-name" + (hit.is_owner ? " gold" : ""), hit.display_name || "?"));
      if (hit.is_owner) top.appendChild(el("span", "sr-tag", "最高"));
      top.appendChild(el("span", "", fmtDateTime(hit.created_at)));
      btn.appendChild(top);
      if (hit.text) btn.appendChild(el("div", "sr-text", hit.text));
      if (hit.file) btn.appendChild(el("div", "sr-file", "文件 · " + hit.file.name));
      btn.addEventListener("click", () => jumpToMessage(hit.id));
      box.appendChild(btn);
    });
  }

  async function runSearch() {
    if (!state.room) return;
    const input = $("#search-input");
    const button = $("#search-go");
    const box = $("#search-results");
    const query = input ? input.value.trim() : "";
    if (!query) {
      if (box) {
        box.textContent = "";
        box.appendChild(el("div", "search-empty", "请输入关键词。"));
      }
      return;
    }
    if (state.searchBusy) return;
    state.searchBusy = true;
    if (button) button.disabled = true;
    if (box) {
      box.textContent = "";
      box.appendChild(el("div", "search-empty", "正在搜索…"));
    }
    try {
      const data = await api(
        "/api/rooms/" + state.room.id + "/search?q=" + encodeURIComponent(query)
      );
      renderSearchResults(data);
    } catch (err) {
      if (box) {
        box.textContent = "";
        box.appendChild(el("div", "search-empty", "搜索失败：" + err.message));
      }
    } finally {
      state.searchBusy = false;
      if (button) button.disabled = false;
    }
  }

  async function jumpToMessage(msgId) {
    const room = state.room;
    if (!room || !msgId) return;
    closeDlg("#dlg-search");
    try {
      const data = await api("/api/rooms/" + room.id + "/messages?around=" + encodeURIComponent(msgId));
      if (!state.room || state.room.id !== room.id) return;
      const msgs = Array.isArray(data.messages) ? data.messages : [];
      state.messages = msgs;
      state.seen = new Set(msgs.map((m) => m.id));
      renderMessages();
      const node = document.querySelector('.msg[data-msg-id="' + Number(msgId) + '"]');
      if (node) {
        node.scrollIntoView({ block: "center" });
        node.classList.add("flash");
        setTimeout(() => node.classList.remove("flash"), 2600);
      }
      markRoomRead(room.id, msgId);
    } catch (err) {
      toast("无法定位这条消息：" + err.message, "err");
    }
  }

  /* ---------------- 偏好设置 ---------------- */

  function openPrefs() {
    applyPrefs();
    openDlg("#dlg-prefs");
  }

  function setPref(key, value) {
    state.prefs[key] = !!value;
    savePrefs();
  }

  function bindPrefs() {
    const sound = $("#pref-sound");
    const notify = $("#pref-notify");
    const compact = $("#pref-compact");
    const autoscroll = $("#pref-autoscroll");
    if (sound) {
      sound.addEventListener("change", () => {
        setPref("sound", sound.checked);
        if (sound.checked) playPing();
      });
    }
    if (notify) {
      notify.addEventListener("change", async () => {
        if (!notify.checked) {
          setPref("notify", false);
          return;
        }
        if (!("Notification" in window)) {
          notify.checked = false;
          setPref("notify", false);
          toast("这个浏览器不支持系统通知", "err");
          return;
        }
        let permission = Notification.permission;
        if (permission === "default") {
          try { permission = await Notification.requestPermission(); } catch (err) { permission = "denied"; }
        }
        if (permission !== "granted") {
          notify.checked = false;
          setPref("notify", false);
          toast("通知权限未授予，已保持关闭", "err");
          return;
        }
        setPref("notify", true);
        toast("系统通知已开启", "ok");
      });
    }
    if (compact) compact.addEventListener("change", () => setPref("compact", compact.checked));
    if (autoscroll) autoscroll.addEventListener("change", () => setPref("autoscroll", autoscroll.checked));
    const reset = $("#btn-prefs-reset");
    if (reset) {
      reset.addEventListener("click", () => {
        state.prefs = { sound: true, notify: false, compact: false, autoscroll: true };
        savePrefs();
        toast("偏好已恢复默认", "ok");
      });
    }
    const close = $("#btn-prefs-close");
    if (close) close.addEventListener("click", () => closeDlg("#dlg-prefs"));
  }

  function cycleRoom(delta) {
    if (!state.rooms.length) return;
    const lobby = state.rooms.find((r) => r.is_public) || null;
    const ordered = (lobby ? [lobby] : []).concat(state.rooms.filter((r) => !r.is_public));
    if (!ordered.length) return;
    let index = ordered.findIndex((r) => state.room && r.id === state.room.id);
    if (index === -1) index = 0;
    index = (index + delta + ordered.length) % ordered.length;
    const target = ordered[index];
    if (target.is_public) selectRoom(target);
    else selectRoom(target);
  }

  /* ---------------- 弹窗：加入 / 创建 ---------------- */

  function openJoinDialog(number) {
    const form = $("#join-form");
    if (form) {
      form.reset();
      if (number) form.elements.number.value = number;
    }
    openDlg("#dlg-join");
    setTimeout(() => {
      if (!number) {
        const input = form && form.elements.number;
        if (input) input.focus();
      } else {
        const pwd = form && form.elements.password;
        if (pwd) pwd.focus();
      }
    }, 40);
  }

  async function joinRoomSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const number = String(form.elements.number.value || "").trim();
    const password = String(form.elements.password.value || "");
    if (!/^\d{6}$/.test(number)) { toast("房间号必须是 6 位数字", "err"); return; }
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const res = await api("/api/rooms/join", {
        method: "POST",
        body: { number, password },
      });
      closeDlg("#dlg-join");
      form.reset();
      await loadRooms();
      await openRoom(res.room, { bypass: res.bypass });
    } catch (err) {
      if (err.code === "auth") return;
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  }

  async function createRoomSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(form.elements.name.value || "").trim();
    if (!name) { toast("请输入房间名", "err"); return; }
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const res = await api("/api/rooms", { method: "POST", body: { name } });
      state.lastCreated = res;
      closeDlg("#dlg-create");
      form.reset();
      $("#created-number").textContent = res.room.number;
      $("#created-password").textContent = res.password;
      await loadRooms({ silent: true });
      openDlg("#dlg-created");
      toast("房间已创建，请立即保存房间号和密码", "gold", 5000);
    } catch (err) {
      if (err.code === "auth") return;
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  }

  function createdCopy() {
    const cred = state.lastCreated;
    if (!cred) return;
    const text =
      "IPNexus 房间凭证\n" +
      "房间名：" + cred.room.name + "\n" +
      "房间号：" + cred.room.number + "\n" +
      "房间密码：" + cred.password + "\n" +
      "服务器：" + location.origin + "\n" +
      "提示：房间号和密码缺一不可；请通过可信渠道发给要邀请的人。\n";
    copyText(text).then((ok) => toast(ok ? "房间号+密码已复制" : "复制失败，请手动选择", ok ? "ok" : "err"));
  }

  function createdDownload() {
    const cred = state.lastCreated;
    if (!cred) return;
    const text =
      "IPNexus 房间凭证\n" +
      "================\n" +
      "房间名：" + cred.room.name + "\n" +
      "房间号：" + cred.room.number + "\n" +
      "房间密码：" + cred.password + "\n" +
      "服务器：" + location.origin + "\n" +
      "创建时间：" + fmtDateTime(cred.room.created_at) + "\n";
    downloadText("IPNexus-房间-" + cred.room.number + ".txt", text);
    toast("凭证已下载", "ok");
  }

  async function createdEnter() {
    const cred = state.lastCreated;
    if (!cred) { closeDlg("#dlg-created"); return; }
    closeDlg("#dlg-created");
    const room = state.rooms.find((r) => r.id === cred.room.id) || cred.room;
    await selectRoom(room);
  }

  /* ---------------- 弹窗：最高权限 ---------------- */

  async function renderSupreme() {
    const status = $("#supreme-status");
    if (!status) return;
    status.textContent = "";
    status.className = "supreme-status" + (state.supreme ? " active" : "");
    if (state.supreme) {
      status.appendChild(document.createTextNode("最高权限已激活，有效至 " + fmtDateTime(state.supremeUntil) + "（剩余 " + fmtRemain(state.supremeUntil) + "）。"));
      if (!state.keyPresent) {
        status.appendChild(document.createTextNode(" 服务器上的所有者文件似乎已不存在，请确认你已离线备份。"));
      }
    } else {
      status.appendChild(document.createTextNode("最高权限未激活。仅凭最高管理员账号、密码、手机号无法获得最高权限，必须导入所有者文件。"));
      if (!state.keyPresent) {
        status.appendChild(document.createTextNode(" 服务器上的所有者文件已不存在；如果你没有备份，将无法再次激活。"));
      }
    }
    $("#supreme-import-box").classList.toggle("hidden", state.supreme);
    $("#supreme-active-box").classList.toggle("hidden", !state.supreme);
    renderTunnelControls();
    if (state.supreme) await loadModeration();
  }

  async function openSupreme() {
    if (!state.me || !state.me.is_owner) {
      toast("只有最高管理员账号可以打开", "err");
      return;
    }
    await renderSupreme();
    openDlg("#dlg-supreme");
  }

  async function activateSupreme() {
    const text = String($("#supreme-key-text").value || "").trim();
    if (!text) { toast("请先选择或粘贴所有者文件内容", "err"); return; }
    const btn = $("#btn-supreme-activate");
    btn.disabled = true;
    try {
      await api("/api/supreme/import", { method: "POST", body: { key: text } });
      await refreshMe();
      await loadRooms({ silent: true });
      renderMembers();
      renderSupreme();
      loadSecurity().catch(() => {});
      toast("最高权限已激活，有效期 " + (state.meta && state.meta.supreme_hours ? state.meta.supreme_hours : 8) + " 小时", "gold", 5000);
    } catch (err) {
      if (err.code === "bad_key") {
        toast("所有者文件不匹配，最高权限未激活", "err", 5000);
      } else if (err.code === "auth") {
        return;
      } else {
        toast(err.message, "err");
      }
    } finally {
      btn.disabled = false;
    }
  }

  async function lockSupreme() {
    try {
      const data = await api("/api/supreme/lock", { method: "POST", body: {} });
      if (data && data.tunnel) applyTunnel(data.tunnel);
      await refreshMe();
      await loadRooms({ silent: true });
      renderMembers();
      renderSupreme();
      toast("最高权限已锁定，公网隧道已关闭", "ok");
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function rotateSupreme() {
    if (!window.confirm("确定轮换所有者文件？旧文件会立即失效，新文件只显示一次，请准备好立即下载。")) return;
    const btn = $("#btn-supreme-rotate");
    btn.disabled = true;
    try {
      const data = await api("/api/supreme/rotate", { method: "POST", body: {} });
      state.rotatedKeyText = data.key_file || "";
      state.rotatedKeyFilename = data.key_filename || "IPNexus-owner.tsowner";
      $("#supreme-rotate-key").textContent = state.rotatedKeyText;
      $("#supreme-rotate-result").classList.remove("hidden");
      toast("所有者文件已轮换，请立刻下载新文件", "gold", 6000);
    } catch (err) {
      if (err.code === "auth") return;
      toast("轮换失败：" + err.message, "err", 5000);
    } finally {
      btn.disabled = false;
    }
  }

  async function loadModeration() {
    const bansBox = $("#moderation-bans");
    const mutesBox = $("#moderation-mutes");
    if (!bansBox || !mutesBox) return;
    bansBox.textContent = "";
    mutesBox.textContent = "";
    if (!state.room) {
      bansBox.appendChild(el("div", "mod-empty", "请先进入一个房间。"));
      mutesBox.appendChild(el("div", "mod-empty", "请先进入一个房间。"));
      return;
    }
    try {
      const data = await api("/api/rooms/" + state.room.id + "/moderation");
      const bans = Array.isArray(data.bans) ? data.bans : [];
      const mutes = Array.isArray(data.mutes) ? data.mutes : [];
      if (!bans.length) {
        bansBox.appendChild(el("div", "mod-empty", "当前房间没有封禁记录。"));
      } else {
        bans.forEach((ban) => {
          const row = el("div", "mod-row");
          const who = el("div", "who");
          who.appendChild(el("b", "", ban.display_name));
          who.appendChild(el("small", "", "@" + ban.username + " · 封禁于 " + fmtDateTime(ban.created_at) + (ban.by_name ? " · 操作人 " + ban.by_name : "")));
          row.appendChild(who);
          const btn = el("button", "", "解除封禁");
          btn.type = "button";
          btn.addEventListener("click", () => unbanUser(ban.user_id));
          row.appendChild(btn);
          bansBox.appendChild(row);
        });
      }
      if (!mutes.length) {
        mutesBox.appendChild(el("div", "mod-empty", "当前房间没有禁言记录。"));
      } else {
        mutes.forEach((mute) => {
          const row = el("div", "mod-row");
          const who = el("div", "who");
          who.appendChild(el("b", "", mute.display_name));
          who.appendChild(el("small", "", "@" + mute.username + " · " + (mute.until_ts === 0 ? "永久禁言" : "禁言至 " + fmtDateTime(mute.until_ts)) + (mute.by_name ? " · 操作人 " + mute.by_name : "")));
          row.appendChild(who);
          const btn = el("button", "", "解除禁言");
          btn.type = "button";
          btn.addEventListener("click", () => unmuteUser(mute.user_id));
          row.appendChild(btn);
          mutesBox.appendChild(row);
        });
      }
    } catch (err) {
      if (err.code === "supreme") {
        await refreshMe();
        renderSupreme();
      } else if (err.code !== "auth") {
        bansBox.appendChild(el("div", "mod-empty", "读取封禁名单失败：" + err.message));
      }
    }
  }

  async function unbanUser(userId) {
    if (!state.room) return;
    try {
      await api("/api/rooms/" + state.room.id + "/unban", { method: "POST", body: { user_id: userId } });
      toast("已解除封禁", "ok");
      await loadModeration();
    } catch (err) { toast(err.message, "err"); }
  }

  async function unmuteUser(userId) {
    if (!state.room) return;
    try {
      await api("/api/rooms/" + state.room.id + "/unmute", { method: "POST", body: { user_id: userId } });
      toast("已解除禁言", "ok");
      await loadModeration();
    } catch (err) { toast(err.message, "err"); }
  }

  /* ---------------- 弹窗：成员管理 ---------------- */

  function openMemberManage(member) {
    if (!state.supreme) {
      toast("需要先导入密钥激活最高权限", "gold");
      return;
    }
    if (member.is_owner) {
      toast("最高管理员不能被禁言或移出", "gold");
      return;
    }
    const box = $("#member-manage");
    if (!box) return;
    box.textContent = "";

    const head = el("div", "manage-head");
    head.appendChild(makeAvatar(member, "lg"));
    const meta = el("div");
    meta.appendChild(el("div", "name" + (member.is_owner ? " gold-name" : ""), member.display_name));
    meta.appendChild(el("div", "sub", "@" + member.username + " · " + (member.online ? "在线" : "离线")));
    if (member.muted_until !== null && member.muted_until !== undefined) {
      meta.appendChild(el("div", "sub", member.muted_until === 0 ? "当前：永久禁言" : "当前：禁言至 " + fmtDateTime(member.muted_until)));
    }
    head.appendChild(meta);
    box.appendChild(head);

    const actions = el("div", "manage-actions");
    const durations = [
      [10, "禁言 10 分钟"],
      [60, "禁言 1 小时"],
      [1440, "禁言 1 天"],
      [0, "永久禁言"],
    ];
    durations.forEach(([minutes, label]) => {
      const btn = el("button", "gold", label);
      btn.type = "button";
      btn.addEventListener("click", () => muteMember(member, minutes));
      actions.appendChild(btn);
    });
    if (member.muted_until !== null && member.muted_until !== undefined) {
      const un = el("button", "", "解除禁言");
      un.type = "button";
      un.addEventListener("click", () => unmuteUser(member.id));
      actions.appendChild(un);
    }
    const kick = el("button", "danger", "移出房间");
    kick.type = "button";
    let armed = false;
    let timer = null;
    kick.addEventListener("click", async () => {
      if (!armed) {
        armed = true;
        kick.textContent = "再点一次确认：移出并封禁";
        timer = setTimeout(() => {
          armed = false;
          kick.textContent = "移出房间";
        }, 4000);
        return;
      }
      clearTimeout(timer);
      await kickMember(member, kick);
    });
    actions.appendChild(kick);
    box.appendChild(actions);
    box.appendChild(el("div", "manage-note", "禁言与移出只作用于本房间。被移出的用户会被封禁，无法用房间号+密码重新进入；你可以在最高权限面板里解除封禁。最高管理员本人不受任何管理操作影响。"));
    openDlg("#dlg-member");
  }

  async function muteMember(member, minutes) {
    if (!state.room) return;
    try {
      await api("/api/rooms/" + state.room.id + "/mute", {
        method: "POST",
        body: { user_id: member.id, minutes },
      });
      closeDlg("#dlg-member");
      toast("已禁言 " + member.display_name + (minutes === 0 ? "（永久）" : "（" + minutes + " 分钟）"), "gold", 4200);
      if (state.supreme) loadModeration();
      loadRooms({ silent: true });
    } catch (err) {
      if (err.code === "supreme") {
        await refreshMe();
        closeDlg("#dlg-member");
      }
      toast(err.message, "err");
    }
  }

  async function kickMember(member, btn) {
    if (!state.room) return;
    btn.disabled = true;
    btn.textContent = "正在移出…";
    try {
      await api("/api/rooms/" + state.room.id + "/kick", {
        method: "POST",
        body: { user_id: member.id },
      });
      closeDlg("#dlg-member");
      toast("已将 " + member.display_name + " 移出并封禁", "gold", 4600);
      if (state.supreme) loadModeration();
      loadRooms({ silent: true });
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "移出房间";
      if (err.code === "supreme") {
        await refreshMe();
        closeDlg("#dlg-member");
      }
      toast(err.message, "err");
    }
  }

  /* ---------------- 弹窗：房间信息 ---------------- */

  function infoRow(parent, label, value, mono) {
    const row = el("div", "info-row");
    row.appendChild(el("span", "", label));
    const b = el("b", "", value);
    if (mono) b.style.fontFamily = "Consolas, monospace";
    row.appendChild(b);
    parent.appendChild(row);
    return b;
  }

  function openRoomInfo() {
    const room = state.room;
    if (!room) return;
    const body = $("#roominfo-body");
    if (!body) return;
    body.textContent = "";
    infoRow(body, "房间名称", room.name);
    infoRow(body, "房间号", room.number_hidden ? "••••••（加入后可见）" : room.number, true);
    infoRow(body, "类型", room.is_public ? "公开大厅 · 无需密码" : "私密房间 · 房间号 + 密码");
    infoRow(body, "在线 / 成员", (room.online || 0) + " / " + (room.members || 0));
    infoRow(body, "房主", room.created_by_name || "系统");
    infoRow(body, "创建时间", fmtDateTime(room.created_at));
    infoRow(body, "服务器", location.origin);
    if (room.topic) infoRow(body, "房间公告", room.topic);

    if (room.mine || state.supreme) {
      const topicForm = el("form", "topic-editor");
      const label = el("label", "", "房间公告（所有成员可见，最多 200 字）");
      const input = document.createElement("textarea");
      input.name = "topic";
      input.maxLength = 200;
      input.rows = 2;
      input.placeholder = "例如：今晚 8 点讨论部署方案；文件请放在共享目录。";
      input.value = room.topic || "";
      label.appendChild(input);
      topicForm.appendChild(label);
      const save = el("button", "btn-ghost", "保存公告");
      save.type = "submit";
      topicForm.appendChild(save);
      topicForm.addEventListener("submit", (event) => saveRoomTopic(event, save));
      body.appendChild(topicForm);
    }

    const actions = el("div", "info-actions");
    if (!room.number_hidden) {
      const copyBtn = el("button", "btn-ghost", "复制房间号");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => {
        copyText(room.number).then((ok) => toast(ok ? "房间号已复制" : "复制失败，请手动选择", ok ? "ok" : "err"));
      });
      actions.appendChild(copyBtn);
      const inviteBtn = el("button", "btn-ghost", "复制邀请文案");
      inviteBtn.type = "button";
      inviteBtn.addEventListener("click", () => copyRoomInvite(room, inviteBtn));
      actions.appendChild(inviteBtn);
    }
    const exportBtn = el("button", "btn-ghost", "导出聊天记录");
    exportBtn.type = "button";
    exportBtn.addEventListener("click", () => exportChatLog(room, exportBtn));
    actions.appendChild(exportBtn);
    if (!room.is_public && (room.mine || state.supreme)) {
      const resetBtn = el("button", "btn-ghost", "重置房间密码");
      resetBtn.type = "button";
      resetBtn.addEventListener("click", () => resetRoomPassword(resetBtn));
      actions.appendChild(resetBtn);
    }
    if (!room.is_public && room.joined) {
      const leaveBtn = el("button", "danger-btn", "退出房间");
      leaveBtn.type = "button";
      leaveBtn.addEventListener("click", leaveCurrentRoom);
      actions.appendChild(leaveBtn);
    }
    body.appendChild(actions);
    openDlg("#dlg-roominfo");
  }

  async function saveRoomTopic(event, button) {
    event.preventDefault();
    if (!state.room) return;
    const form = event.currentTarget;
    const topic = String(form.elements.topic.value || "").trim();
    button.disabled = true;
    try {
      const res = await api("/api/rooms/" + state.room.id + "/topic", {
        method: "POST",
        body: { topic: topic },
      });
      state.room.topic = res.topic || "";
      const listed = state.rooms.find((r) => r.id === state.room.id);
      if (listed) listed.topic = state.room.topic;
      renderTopic();
      toast("房间公告已保存", "ok");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      button.disabled = false;
    }
  }

  function copyRoomInvite(room, button) {
    if (!room || room.number_hidden) return;
    const lines = [
      "IPNexus 房间邀请",
      "服务器：" + location.origin,
      "房间名：" + room.name,
      "房间号：" + room.number,
    ];
    if (room.is_public) {
      lines.push("类型：公开大厅（无需密码）");
    } else {
      lines.push("密码：请通过可信渠道向房主单独索取（房间号和密码缺一不可）");
    }
    if (room.topic) lines.push("公告：" + room.topic);
    copyText(lines.join("\n")).then((ok) => {
      toast(ok ? "邀请文案已复制" : "复制失败，请手动选择", ok ? "ok" : "err");
    });
  }

  async function exportChatLog(room, button) {
    if (!room) return;
    button.disabled = true;
    button.textContent = "正在导出…";
    try {
      const data = await api("/api/rooms/" + room.id + "/messages");
      const msgs = Array.isArray(data.messages) ? data.messages : [];
      const lines = [
        "IPNexus chat log",
        "Room: " + room.name + " (" + (room.number_hidden ? "room number hidden" : room.number) + ")",
        "Server: " + location.origin,
        "Exported: " + fmtDateTime(Math.floor(Date.now() / 1000)),
        "Messages: " + msgs.length,
        "================================================================",
        "",
      ];
      msgs.forEach((msg) => {
        lines.push("[" + fmtDateTime(msg.created_at) + "] " + msg.display_name + (msg.is_owner ? " (supreme administrator)" : ""));
        if (msg.file) {
          lines.push("  <file> " + msg.file.name + " - " + fmtBytes(msg.file.size) + " - SHA-256 " + msg.file.sha256);
        }
        if (msg.text) lines.push("  " + String(msg.text).replace(/\r/g, ""));
        lines.push("");
      });
      downloadText("IPNexus-chat-" + room.number + ".txt", lines.join("\n"));
      toast("聊天记录已导出", "ok");
    } catch (err) {
      toast("导出失败：" + err.message, "err");
    } finally {
      button.disabled = false;
      button.textContent = "导出聊天记录";
    }
  }

  async function resetRoomPassword(button) {
    if (!state.room) return;
    button.disabled = true;
    try {
      const res = await api("/api/rooms/" + state.room.id + "/reset_password", {
        method: "POST",
        body: {},
      });
      const box = el("div", "newpass-box");
      box.appendChild(document.createTextNode("新密码（只显示这一次）："));
      const code = el("b", "", res.password);
      box.appendChild(code);
      const copy = el("button", "btn-ghost", "复制");
      copy.type = "button";
      copy.style.marginLeft = "10px";
      copy.addEventListener("click", () => {
        copyText(res.password).then((ok) => toast(ok ? "新密码已复制" : "复制失败", ok ? "ok" : "err"));
      });
      box.appendChild(copy);
      $("#roominfo-body").appendChild(box);
      toast("房间密码已重置，请保存新密码", "gold", 5000);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      button.disabled = false;
    }
  }

  /* ---------------- 弹窗：账号 ---------------- */

  async function openAccount() {
    if (!state.me) return;
    try { await refreshMe(); } catch (err) {}
    renderAccount();
    openDlg("#dlg-account");
  }

  function renderAccount() {
    const box = $("#account-summary");
    if (!box || !state.me) return;
    box.textContent = "";
    box.appendChild(makeAvatar(state.me, "lg"));
    const meta = el("div");
    const nameLine = el("div", "name");
    nameLine.appendChild(document.createTextNode(state.me.display_name));
    if (state.me.is_owner) nameLine.appendChild(el("span", "owner-pill", "最高管理员"));
    meta.appendChild(nameLine);
    meta.appendChild(el("div", "sub", "@" + state.me.username + " · 手机 " + (state.me.phone || "未绑定") + " · " + (state.me.is_owner ? (state.supreme ? "最高权限已激活" : "最高权限未激活") : "普通用户")));
    box.appendChild(meta);
    const profile = $("#profile-form");
    if (profile) profile.elements.display_name.value = state.me.display_name;
    const phone = $("#phone-form");
    if (phone) {
      phone.elements.phone.value = "";
      phone.elements.password.value = "";
      phone.elements.phone.placeholder = state.me.phone ? "当前 " + state.me.phone + "（留空并输密码解绑）" : "未绑定，可输入手机号";
    }
    const pwd = $("#password-form");
    if (pwd) pwd.reset();
  }

  async function saveProfile(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const displayName = String(form.elements.display_name.value || "").trim();
    if (!displayName) { toast("昵称不能为空", "err"); return; }
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const res = await api("/api/account/profile", { method: "POST", body: { display_name: displayName } });
      if (state.me) state.me.display_name = res.display_name;
      renderSidebarUser();
      renderAccount();
      toast("昵称已更新", "ok");
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; }
  }

  async function savePhone(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const phone = String(form.elements.phone.value || "").trim();
    const password = String(form.elements.password.value || "");
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const res = await api("/api/account/phone", { method: "POST", body: { phone: phone || null, password } });
      if (state.me) state.me.phone = res.phone;
      renderAccount();
      toast(res.phone ? "手机号已绑定" : "手机号已解绑", "ok");
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; }
  }

  async function savePassword(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const oldPwd = String(form.elements.old_password.value || "");
    const newPwd = String(form.elements.new_password.value || "");
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await api("/api/account/password", { method: "POST", body: { old_password: oldPwd, new_password: newPwd } });
      form.reset();
      toast("密码已修改，其他设备已退出登录", "ok", 4200);
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; }
  }

  async function logout() {
    try { await api("/api/logout", { method: "POST", body: {} }); } catch (err) {}
    closeES();
    state.me = null;
    state.supreme = false;
    state.rooms = [];
    state.room = null;
    state.messages = [];
    state.members = [];
    state.seen = new Set();
    state.mutedUntil = null;
    try { localStorage.removeItem("ipn_room"); } catch (err) {}
    closeDlg("#dlg-account");
    showScreen("auth");
    toast("已退出登录", "ok");
  }

  /* ---------------- 发现 / 指南 ---------------- */

  async function scanLan() {
    const btn = $("#btn-discover-scan");
    const list = $("#discover-list");
    if (!btn || !list) return;
    btn.disabled = true;
    btn.textContent = "正在广播扫描…";
    list.textContent = "";
    list.appendChild(el("div", "discover-empty", "等待局域网服务器回应（约 2 秒）…"));
    try {
      const res = await api("/api/discover", { method: "POST", body: {} });
      const servers = Array.isArray(res.servers) ? res.servers : [];
      list.textContent = "";
      if (!servers.length) {
        list.appendChild(el("div", "discover-empty", "没有发现其他 IPNexus 服务器。确认对方已启动、处于同一局域网，且没有被防火墙拦截。"));
      } else {
        servers.forEach((server) => {
          const item = el("div", "discover-item");
          item.appendChild(el("div", "discover-icon", "IP"));
          const meta = el("div", "discover-meta");
          meta.appendChild(el("b", "", server.name || "IPNexus"));
          meta.appendChild(el("small", "", server.ip + ":" + server.port + (server.version ? " · v" + server.version : "")));
          item.appendChild(meta);
          const a = el("a", "", "打开");
          a.href = server.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          item.appendChild(a);
          list.appendChild(item);
        });
      }
    } catch (err) {
      list.textContent = "";
      list.appendChild(el("div", "discover-empty", "扫描失败：" + err.message));
    } finally {
      btn.disabled = false;
      btn.textContent = "重新扫描";
    }
  }

  function openDiscover() {
    openDlg("#dlg-discover");
    scanLan();
  }

  function openGuide() {
    fillGuideUrls();
    openDlg("#dlg-guide");
  }

  /* ---------------- 登录 / 安装提交 ---------------- */

  function setBusy(button, busy, busyText, normalText) {
    if (!button) return;
    button.disabled = busy;
    button.textContent = busy ? busyText : normalText;
  }

  async function setupSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = {
      setup_code: String(form.elements.setup_code.value || "").trim(),
      username: String(form.elements.username.value || "").trim(),
      display_name: String(form.elements.display_name.value || "").trim(),
      password: String(form.elements.password.value || ""),
      phone: String(form.elements.phone.value || "").trim() || null,
    };
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const res = await api("/api/setup", { method: "POST", body: data });
      state.me = res.user;
      state.supreme = false;
      state.supremeUntil = 0;
      state.keyText = res.key_file || "";
      state.keyFilename = res.key_filename || "IPNexus-owner.tsowner";
      $("#key-text").textContent = state.keyText;
      showScreen("key");
      toast("最高管理员已创建，请保存所有者文件", "gold", 6000);
    } catch (err) {
      if (err.code === "setup_done") {
        toast("安装已完成，正在刷新", "gold");
        setTimeout(() => location.reload(), 900);
      } else {
        toast(err.message, "err", 4600);
      }
    } finally {
      btn.disabled = false;
    }
  }

  async function loginSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const res = await api("/api/login", {
        method: "POST",
        silent: true,
        body: {
          identifier: String(form.elements.identifier.value || "").trim(),
          password: String(form.elements.password.value || ""),
        },
      });
      form.reset();
      applyMe(res);
      showScreen("app");
      await enterApp();
      toast("欢迎回来，" + state.me.display_name, "ok");
    } catch (err) {
      if (err.code === "setup") {
        toast(err.message, "gold");
        setTimeout(() => location.reload(), 900);
      } else {
        toast(err.message, "err");
      }
    } finally {
      button.disabled = false;
    }
  }

  async function registerSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const res = await api("/api/register", {
        method: "POST",
        silent: true,
        body: {
          username: String(form.elements.username.value || "").trim(),
          display_name: String(form.elements.display_name.value || "").trim(),
          password: String(form.elements.password.value || ""),
          phone: String(form.elements.phone.value || "").trim() || null,
        },
      });
      form.reset();
      applyMe(res);
      showScreen("app");
      await enterApp();
      toast("注册成功，欢迎 " + state.me.display_name, "ok");
    } catch (err) {
      toast(err.message, "err", 4200);
    } finally {
      button.disabled = false;
    }
  }

  async function enterApp() {
    if (!state.me) return;
    renderSidebarUser();
    updateSupremeBanner();
    loadSecurity().catch(() => {});
    await loadRooms();
    let wantedId = 0;
    try { wantedId = Number(localStorage.getItem("ipn_room") || 0); } catch (err) {}
    let target = state.rooms.find((r) => r.id === wantedId) || null;
    if (!target) target = findLobby();
    if (target) {
      await selectRoom(target, { auto: true });
    } else {
      showMessagesLoading();
    }
    if (location.hash === "#security") openSecurity();
  }

  function switchAuthTab(tab) {
    $$(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.authTab === tab));
    $("#login-form").classList.toggle("hidden", tab !== "login");
    $("#register-form").classList.toggle("hidden", tab !== "register");
  }

  function autoGrowInput() {
    const input = $("#msg-input");
    if (!input) return;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 150) + "px";
  }

  function bindEvents() {
    $("#setup-form").addEventListener("submit", setupSubmit);
    $("#login-form").addEventListener("submit", loginSubmit);
    $("#register-form").addEventListener("submit", registerSubmit);
    $$(".tab").forEach((btn) => {
      btn.addEventListener("click", () => switchAuthTab(btn.dataset.authTab || "login"));
    });

    $("#btn-key-download").addEventListener("click", () => {
      downloadText(state.keyFilename || "IPNexus-owner.tsowner", state.keyText || $("#key-text").textContent || "");
      toast("所有者文件已下载，请妥善保管", "gold", 5000);
    });
    $("#btn-key-copy").addEventListener("click", () => {
      copyText(state.keyText || $("#key-text").textContent || "").then((ok) => {
        toast(ok ? "密钥内容已复制" : "复制失败，请手动选择", ok ? "ok" : "err");
      });
    });
    $("#btn-key-continue").addEventListener("click", async () => {
      showScreen("app");
      await enterApp();
    });

    $("#btn-lobby").addEventListener("click", () => {
      const lobby = findLobby();
      if (lobby) selectRoom(lobby);
      else toast("大厅不存在，请刷新", "err");
    });
    $("#btn-create").addEventListener("click", () => openDlg("#dlg-create"));
    $("#btn-join-number").addEventListener("click", () => openJoinDialog(""));
    $("#btn-discover").addEventListener("click", openDiscover);
    $("#btn-guide").addEventListener("click", openGuide);
    $("#btn-banner-activate").addEventListener("click", openSupreme);
    $("#btn-tunnel-copy").addEventListener("click", copyPublicTunnel);
    $$("[data-pt-copy]").forEach((btn) => {
      btn.addEventListener("click", copyPublicTunnel);
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshTunnel();
    });

    $("#join-form").addEventListener("submit", joinRoomSubmit);
    $("#create-form").addEventListener("submit", createRoomSubmit);
    $("#btn-created-copy").addEventListener("click", createdCopy);
    $("#btn-created-download").addEventListener("click", createdDownload);
    $("#btn-created-enter").addEventListener("click", createdEnter);

    $("#btn-room-info").addEventListener("click", openRoomInfo);
    $("#btn-members-toggle").addEventListener("click", () => {
      const panel = $("#members-panel");
      if (panel) panel.classList.toggle("open");
    });
    $("#btn-members-close").addEventListener("click", () => {
      const panel = $("#members-panel");
      if (panel) panel.classList.remove("open");
    });
    $("#btn-sidebar-open").addEventListener("click", () => {
      const bar = $("#sidebar");
      if (bar) bar.classList.add("open");
    });
    $("#btn-sidebar-close").addEventListener("click", () => {
      const bar = $("#sidebar");
      if (bar) bar.classList.remove("open");
    });

    $("#composer").addEventListener("submit", (event) => {
      event.preventDefault();
      sendMessage();
    });
    $("#msg-input").addEventListener("input", autoGrowInput);
    $("#msg-input").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (!isMutedNow()) sendMessage();
      }
    });

    $("#btn-attach").addEventListener("click", () => $("#file-input").click());
    $("#file-input").addEventListener("change", (event) => {
      enqueueFiles(event.target.files);
      event.target.value = "";
    });
    $("#msg-input").addEventListener("paste", (event) => {
      const files = event.clipboardData && event.clipboardData.files;
      if (files && files.length) {
        event.preventDefault();
        enqueueFiles(files);
      }
    });

    let dragDepth = 0;
    const chatPane = $(".chat");
    const dropOverlay = $("#drop-overlay");
    const hasFiles = (event) => {
      const types = event.dataTransfer && event.dataTransfer.types;
      return types && Array.from(types).indexOf("Files") !== -1;
    };
    if (chatPane && dropOverlay) {
      chatPane.addEventListener("dragenter", (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        dragDepth += 1;
        dropOverlay.classList.remove("hidden");
      });
      chatPane.addEventListener("dragover", (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      });
      chatPane.addEventListener("dragleave", (event) => {
        if (!hasFiles(event)) return;
        dragDepth = Math.max(0, dragDepth - 1);
        if (!dragDepth) dropOverlay.classList.add("hidden");
      });
      chatPane.addEventListener("drop", (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        dragDepth = 0;
        dropOverlay.classList.add("hidden");
        enqueueFiles(event.dataTransfer.files);
      });
      window.addEventListener("blur", () => {
        dragDepth = 0;
        dropOverlay.classList.add("hidden");
      });
    }

    $("#supreme-file").addEventListener("change", async (event) => {
      const file = event.target.files && event.target.files[0];
      if (!file) return;
      if (file.size > 200000) { toast("文件太大，不像是所有者文件", "err"); return; }
      try {
        const text = await file.text();
        $("#supreme-key-text").value = text;
        toast("已读取：" + file.name, "ok");
      } catch (err) {
        toast("读取文件失败", "err");
      }
    });
    $("#btn-supreme-activate").addEventListener("click", activateSupreme);
    $("#btn-supreme-lock").addEventListener("click", lockSupreme);
    $("#btn-supreme-rotate").addEventListener("click", rotateSupreme);
    $("#btn-supreme-rotate-download").addEventListener("click", () => {
      const text = state.rotatedKeyText || $("#supreme-rotate-key").textContent || "";
      if (!text) return;
      downloadText(state.rotatedKeyFilename || "IPNexus-owner.tsowner", text);
      toast("新的所有者文件已下载", "gold", 5000);
    });
    $("#btn-tunnel-start").addEventListener("click", startPublicTunnel);
    $("#btn-tunnel-stop").addEventListener("click", stopPublicTunnel);

    $("#profile-form").addEventListener("submit", saveProfile);
    $("#phone-form").addEventListener("submit", savePhone);
    $("#password-form").addEventListener("submit", savePassword);
    $("#btn-logout").addEventListener("click", logout);

    $("#btn-discover-scan").addEventListener("click", scanLan);

    $("#btn-security").addEventListener("click", openSecurity);
    $("#btn-search").addEventListener("click", openSearch);
    $("#search-go").addEventListener("click", runSearch);
    $("#search-input").addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        runSearch();
      }
    });
    $("#btn-prefs").addEventListener("click", openPrefs);
    bindPrefs();
    $("#btn-security-rotate").addEventListener("click", (event) => rotateSecurity(event.currentTarget));
    $("#btn-security-refresh").addEventListener("click", () => {
      loadSecurity(true).then((data) => {
        if (data) toast("加密状态已刷新", "ok", 1800);
      });
    });

    $("#btn-toolbox").addEventListener("click", openToolbox);
    $("#tool-ping-run").addEventListener("click", toolboxPing);
    $("#tool-stats-refresh").addEventListener("click", loadToolboxStats);
    $("#tool-port-form").addEventListener("submit", toolboxPortCheck);
    $("#tool-port-current").addEventListener("click", toolboxFillCurrentServer);
    $("#tool-qr-select").addEventListener("change", updateToolboxQr);
    $("#tool-copy-url").addEventListener("click", () => toolboxCopy("url"));
    $("#tool-speed-up").addEventListener("click", toolboxSpeedUpload);
    $("#tool-speed-down").addEventListener("click", toolboxSpeedDownload);
    $$("[data-tool-code]").forEach((btn) => {
      btn.addEventListener("click", () => toolboxCodeAction(btn.dataset.toolCode));
    });
    $("#tool-pw-size").addEventListener("input", () => {
      const value = $("#tool-pw-size").value;
      $("#tool-pw-len").textContent = value;
    });
    $("#tool-pw-gen").addEventListener("click", toolboxGeneratePassword);
    $("#tool-pw-copy").addEventListener("click", () => toolboxCopy("password"));
    $("#tool-copy-report").addEventListener("click", toolboxCopyReport);
    $("#tool-open-transfer").addEventListener("click", () => {
      closeDlg("#dlg-toolbox");
      if (!state.room) {
        toast("请先选择房间", "err");
        return;
      }
      if (isMutedNow()) {
        toast("你已被禁言，暂时不能发送文件", "err");
        return;
      }
      $("#file-input").click();
    });
    $("#tool-open-discover").addEventListener("click", () => {
      closeDlg("#dlg-toolbox");
      openDiscover();
    });
    $("#tool-open-security").addEventListener("click", () => {
      closeDlg("#dlg-toolbox");
      openSecurity();
    });
    $("#tool-open-guide").addEventListener("click", () => {
      closeDlg("#dlg-toolbox");
      openGuide();
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && state.me) {
        refreshMe().catch(() => {});
        loadRooms({ silent: true });
        if (state.room && state.messages.length) {
          markRoomRead(state.room.id, state.messages[state.messages.length - 1].id);
        }
      }
    });
    window.addEventListener("focus", () => {
      if (state.me) {
        refreshMe().catch(() => {});
        loadRooms({ silent: true });
        if (state.room && state.messages.length) {
          markRoomRead(state.room.id, state.messages[state.messages.length - 1].id);
        }
      }
    });
    document.addEventListener("pointerdown", () => { ensureAudio(); }, { once: true });

    document.addEventListener("keydown", (event) => {
      const mod = event.ctrlKey || event.metaKey;
      const key = String(event.key || "").toLowerCase();
      const active = document.activeElement;
      const typing = !!active && (
        active.tagName === "INPUT" ||
        active.tagName === "TEXTAREA" ||
        active.isContentEditable
      );
      if (mod && !event.altKey && !event.shiftKey && key === "k") {
        event.preventDefault();
        openSearch();
        return;
      }
      if (mod && event.altKey && key === "n") {
        event.preventDefault();
        openDlg("#dlg-create");
        return;
      }
      if (mod && event.altKey && key === "j") {
        event.preventDefault();
        openJoinDialog("");
        return;
      }
      if (mod && !event.altKey && key === "b") {
        event.preventDefault();
        openToolbox();
        return;
      }
      if (!typing && key === "/" && !mod && !event.altKey) {
        event.preventDefault();
        const input = $("#msg-input");
        if (input) input.focus();
        return;
      }
      if (event.altKey && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
        if (typing && active && active.id !== "msg-input") return;
        event.preventDefault();
        cycleRoom(event.key === "ArrowUp" ? -1 : 1);
      }
    });
    setInterval(() => {
      if (document.hidden || !state.me) return;
      loadRooms({ silent: true });
    }, 60000);
    setInterval(() => {
      if (state.mutedUntil !== null) updateMuteUI();
    }, 15000);
  }

  async function boot() {
    loadPrefs();
    bindEvents();
    renderHeader();
    try {
      state.meta = await api("/api/meta", { silent: true });
    } catch (err) {
      toast("无法连接服务器，请确认程序仍在运行", "err", 6000);
      showScreen("auth");
      return;
    }
    renderServerInfo();
    applyTunnel(state.meta.tunnel);
    setInterval(refreshTunnel, 5000);
    if (state.meta.setup_required) {
      showScreen("setup");
      state.booted = true;
      return;
    }
    try {
      const meData = await api("/api/me", { silent: true });
      applyMe(meData);
      showScreen("app");
      await enterApp();
    } catch (err) {
      if (err.status === 401) {
        showScreen("auth");
      } else {
        toast("加载失败：" + err.message, "err", 5000);
        showScreen("auth");
      }
    }
    state.booted = true;
  }

  boot();
})();
