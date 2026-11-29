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
    refreshingRooms: false,
    booted: false,
  };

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
      btn.addEventListener("click", () => selectRoom(room));
      list.appendChild(btn);
    });
    renderLobbyButton();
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

  function messageNode(msg) {
    const own = !!(state.me && msg.user_id === state.me.id);
    const row = el("div", "msg" + (own ? " own" : "") + (msg.is_owner ? " supreme" : ""));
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
    body.appendChild(el("div", "msg-bubble", msg.text));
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
    if (options.scroll !== false && (near || options.forceScroll)) scrollToBottom();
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

    es.onerror = () => {
      if (state.es !== es) return;
      setConn("off");
      if (es.readyState === EventSource.CLOSED) {
        scheduleReconnect(roomId);
      }
    };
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
        status.appendChild(document.createTextNode(" 服务器上的密钥文件似乎已不存在，请确认你已离线备份。"));
      }
    } else {
      status.appendChild(document.createTextNode("最高权限未激活。仅凭最高管理员账号、密码、手机号无法获得最高权限，必须导入密钥文件。"));
      if (!state.keyPresent) {
        status.appendChild(document.createTextNode(" 服务器上的密钥文件已不存在；如果你没有备份，将无法再次激活。"));
      }
    }
    $("#supreme-import-box").classList.toggle("hidden", state.supreme);
    $("#supreme-active-box").classList.toggle("hidden", !state.supreme);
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
    if (!text) { toast("请先选择或粘贴密钥文件内容", "err"); return; }
    const btn = $("#btn-supreme-activate");
    btn.disabled = true;
    try {
      await api("/api/supreme/import", { method: "POST", body: { key: text } });
      await refreshMe();
      await loadRooms({ silent: true });
      renderMembers();
      renderSupreme();
      toast("最高权限已激活，有效期 " + (state.meta && state.meta.supreme_hours ? state.meta.supreme_hours : 8) + " 小时", "gold", 5000);
    } catch (err) {
      if (err.code === "bad_key") {
        toast("密钥文件不匹配，最高权限未激活", "err", 5000);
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
      await api("/api/supreme/lock", { method: "POST", body: {} });
      await refreshMe();
      await loadRooms({ silent: true });
      renderMembers();
      renderSupreme();
      toast("最高权限已锁定", "ok");
    } catch (err) {
      toast(err.message, "err");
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

    const actions = el("div", "info-actions");
    if (!room.number_hidden) {
      const copyBtn = el("button", "btn-ghost", "复制房间号");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => {
        copyText(room.number).then((ok) => toast(ok ? "房间号已复制" : "复制失败", ok ? "ok" : "err"));
      });
      actions.appendChild(copyBtn);
    }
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
      $("#key-text").value = state.keyText;
      $("#key-path-line").textContent = "服务器密钥路径：" + (res.key_path || "keys/supreme.key");
      showScreen("key");
      toast("最高管理员已创建，请保存密钥文件", "gold", 6000);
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
      downloadText("IPNexus-最高权限密钥.key", state.keyText || $("#key-text").value || "");
      toast("密钥文件已下载，请妥善保管", "gold", 5000);
    });
    $("#btn-key-copy").addEventListener("click", () => {
      copyText(state.keyText || $("#key-text").value || "").then((ok) => {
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

    $("#supreme-file").addEventListener("change", async (event) => {
      const file = event.target.files && event.target.files[0];
      if (!file) return;
      if (file.size > 200000) { toast("文件太大，不像是密钥文件", "err"); return; }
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

    $("#profile-form").addEventListener("submit", saveProfile);
    $("#phone-form").addEventListener("submit", savePhone);
    $("#password-form").addEventListener("submit", savePassword);
    $("#btn-logout").addEventListener("click", logout);

    $("#btn-discover-scan").addEventListener("click", scanLan);

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && state.me) {
        refreshMe().catch(() => {});
        loadRooms({ silent: true });
      }
    });
    window.addEventListener("focus", () => {
      if (state.me) {
        refreshMe().catch(() => {});
        loadRooms({ silent: true });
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
