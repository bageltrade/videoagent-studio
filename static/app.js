/* VideoAgent Studio — Claude-style frontend (feature-complete) */
"use strict";

const $ = (s) => document.querySelector(s);
const state = {
  sessionId: null, sessions: [], config: {}, streaming: false,
  abort: null, attachments: [], ctxTokens: 0, ctxWindow: 128000,
  theme: "light", lastUserText: "", lastUserImages: [],
};

/* ---------------- helpers ---------------- */
async function api(path, opts = {}) {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!r.ok) throw new Error(`${r.status}: ${await r.text()}`);
  return r.json();
}
function toast(msg, cls = "") {
  const t = document.createElement("div");
  t.className = `toast ${cls}`;
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity .4s"; }, 4000);
  setTimeout(() => t.remove(), 4500);
}
function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function md(src) {
  if (!src) return "";
  const fences = [];
  let s = src.replace(/```(\w*)\n([\s\S]*?)```/g, (m, lang, code) => {
    fences.push(`<pre><code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000F${fences.length - 1}\u0000`;
  });
  s = esc(s);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/^### (.+)$/gm, "<h3>$1</h3>")
       .replace(/^## (.+)$/gm, "<h2>$1</h2>")
       .replace(/^# (.+)$/gm, "<h1>$1</h1>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
       .replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  s = s.replace(/^(\s*)([-*]) (.+)$/gm, "$1<li>$3</li>");
  s = s.replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, "<ul>$1</ul>");
  s = s.replace(/\n{2,}/g, "</p><p>").replace(/\n/g, "<br>");
  s = `<p>${s}</p>`.replace(/<p><\/p>/g, "");
  s = s.replace(/\u0000F(\d+)\u0000/g, (m, i) => fences[+i]);
  return s;
}
function fileUrl(rel, dl = false) {
  return `/files/${state.sessionId}/${encodeURIComponent(rel).replace(/%2F/g, "/")}` +
    (dl ? "?download=1" : "");
}
function isImg(p) { return /\.(png|jpe?g|webp|gif)$/i.test(p); }
function isVid(p) { return /\.mp4$/i.test(p); }
function isAud(p) { return /\.(mp3|wav|ogg|m4a)$/i.test(p); }

/* ---------------- theme ---------------- */
function applyTheme() {
  let t = state.theme;
  if (t === "system") {
    t = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  document.body.dataset.theme = t;
}

/* ---------------- sessions ---------------- */
async function loadSessions() {
  const d = await api("/api/sessions");
  state.sessions = d.sessions || [];
  renderSessions();
  const cur = state.sessions.find((s) => s.id === state.sessionId);
  if (cur && cur.title && $("#topTitle").textContent !== cur.title) {
    $("#topTitle").textContent = cur.title;
  }
}
function renderSessions() {
  const box = $("#sessionList");
  box.innerHTML = "";
  for (const s of state.sessions) {
    const el = document.createElement("div");
    el.className = "session-item" + (s.id === state.sessionId ? " active" : "");
    const when = new Date((s.updated_at || 0) * 1000).toLocaleString([], {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    el.innerHTML = `<div class="s-title"></div><div class="s-meta">${when}</div>
      <button class="s-del" title="Delete">✕</button>`;
    el.querySelector(".s-title").textContent = s.title || "Untitled";
    el.addEventListener("click", (e) => {
      if (e.target.closest(".s-del")) return;
      openSession(s.id);
      closeSidebar();
    });
    el.querySelector(".s-del").addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Delete this session and its files?")) return;
      await api(`/api/sessions/${s.id}`, { method: "DELETE" });
      if (state.sessionId === s.id) { state.sessionId = null; await newSession(); }
      loadSessions();
    });
    box.appendChild(el);
  }
}
async function newSession() {
  const s = await api("/api/sessions", { method: "POST", body: { title: "New chat" } });
  state.sessionId = s.id;
  $("#topTitle").textContent = s.title;
  $("#chat").querySelectorAll(".msg, .compaction-note").forEach((m) => m.remove());
  $("#welcome").classList.remove("hidden");
  loadSessions();
  closeSidebar();
  return s;
}
async function openSession(id) {
  state.sessionId = id;
  const s = await api(`/api/sessions/${id}`);
  $("#topTitle").textContent = s.title || "Untitled";
  const chat = $("#chat");
  chat.querySelectorAll(".msg, .compaction-note").forEach((m) => m.remove());
  if ((s.messages || []).length) {
    $("#welcome").classList.add("hidden");
    for (const m of s.messages) {
      if (m.role === "user") renderUserMsg(m.content, m.images || [], false);
      else if (m.role === "assistant" && (m.content || m.tool_calls)) {
        const card = newAssistantCard();
        if (m.thinking && state.config.thinking_display) card.setThinking(m.thinking, false);
        if (m.content) card.appendContent(m.content);
        card.finalize(0);
      }
    }
    chat.scrollTop = chat.scrollHeight;
  } else {
    $("#welcome").classList.remove("hidden");
  }
  renderSessions();
}

/* ---------------- message rendering ---------------- */
function scrollChat() {
  const c = $("#chat");
  c.scrollTop = c.scrollHeight;
}
function renderUserMsg(text, images = [], scroll = true) {
  $("#welcome").classList.add("hidden");
  const el = document.createElement("div");
  el.className = "msg user";
  let imgsHtml = "";
  if (images.length) {
    imgsHtml = `<div class="user-imgs">` + images.map((im) => {
      const src = typeof im === "string"
        ? `/files/${state.sessionId}/${im}`
        : `data:image/png;base64,${im.b64}`;
      return `<img src="${src}" alt="">`;
    }).join("") + `</div>`;
  }
  el.innerHTML = `<div class="bubble">${imgsHtml}<div class="content"></div></div>`;
  el.querySelector(".content").innerHTML = md(text);
  $("#chat").appendChild(el);
  if (scroll) scrollChat();
}

const ACT_ICONS = {
  copy: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M16 8V5.5A2.5 2.5 0 0 0 13.5 3h-8A2.5 2.5 0 0 0 3 5.5v8A2.5 2.5 0 0 0 5.5 16H8" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3zm3-7l-1 7h8.3a2 2 0 0 1 2 2.4l-1.3 6A2 2 0 0 1 16 21h-6V4z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M7 13V4H4a1 1 0 0 0-1 1v7a1 1 0 0 0 1 1h3zm3 7l-1-7h8.3a2 2 0 0 0 2-2.4l-1.3-6A2 2 0 0 0 16 3h-6v17z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
  regen: '<svg viewBox="0 0 24 24"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  dl: '<svg viewBox="0 0 24 24"><path d="M12 4v11m0 0l-4-4m4 4l4-4M5 20h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
};

function mediaEl(rel) {
  const wrap = document.createElement("div");
  wrap.className = "media-wrap";
  let inner;
  if (isImg(rel)) {
    inner = document.createElement("img");
    inner.src = fileUrl(rel); inner.loading = "lazy";
  } else if (isVid(rel)) {
    inner = document.createElement("video");
    inner.src = fileUrl(rel); inner.controls = true;
  } else if (isAud(rel)) {
    inner = document.createElement("audio");
    inner.src = fileUrl(rel); inner.controls = true;
  } else if (/\.apk$/i.test(rel)) {
    inner = document.createElement("div"); inner.className = "zip-chip";
    inner.textContent = "📱 Android APK · " + rel.split("/").pop();
  } else if (/\.zip$/i.test(rel)) {
    inner = document.createElement("div");
    inner.className = "zip-chip";
    inner.textContent = "📦 " + rel.split("/").pop();
  } else {
    inner = document.createElement("div");
    inner.className = "zip-chip";
    inner.textContent = "📄 " + rel.split("/").pop();
  }
  wrap.appendChild(inner);
  const a = document.createElement("a");
  a.className = "dl";
  a.href = fileUrl(rel, true);
  a.title = "Download";
  a.innerHTML = ACT_ICONS.dl;
  wrap.appendChild(a);
  return wrap;
}

function newAssistantCard() {
  const el = document.createElement("div");
  el.className = "msg assistant";
  el.innerHTML = `
    <div class="status-line"><div class="shimmer"></div><span class="status-text">Working…</span></div>
    <div class="think-wrap"></div>
    <div class="tools-wrap"></div>
    <div class="content prose"></div>
    <div class="action-row hidden"></div>
    <div class="msg-foot"></div>`;
  $("#chat").appendChild(el);
  scrollChat();

  const statusLine = el.querySelector(".status-line");
  const statusText = el.querySelector(".status-text");
  const thinkWrap = el.querySelector(".think-wrap");
  const toolsWrap = el.querySelector(".tools-wrap");
  const contentEl = el.querySelector(".content");
  const actionRow = el.querySelector(".action-row");
  const footEl = el.querySelector(".msg-foot");
  let rawContent = "", thinkEl = null, thinkRaw = "", pending = false;
  let baseStatus = "Working…", t0 = Date.now();
  const timer = setInterval(() => {
    if (statusText && document.body.contains(statusText)) {
      statusText.textContent = `${baseStatus} ${Math.round((Date.now() - t0) / 1000)}s`;
    } else clearInterval(timer);
  }, 1000);

  function rerender() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      contentEl.innerHTML = md(rawContent);
      scrollChat();
    });
  }
  function buildActions() {
    actionRow.classList.remove("hidden");
    actionRow.innerHTML = `
      <button class="act-btn" data-a="copy" title="Copy">${ACT_ICONS.copy}</button>
      <button class="act-btn" data-a="up" title="Good response">${ACT_ICONS.up}</button>
      <button class="act-btn" data-a="down" title="Bad response">${ACT_ICONS.down}</button>
      <button class="act-btn" data-a="regen" title="Regenerate">${ACT_ICONS.regen}</button>`;
    actionRow.querySelectorAll(".act-btn").forEach((b) =>
      b.addEventListener("click", () => {
        const a = b.dataset.a;
        if (a === "copy") {
          navigator.clipboard?.writeText(rawContent).then(() => toast("Copied", "ok"));
        } else if (a === "regen") {
          if (state.lastUserText && !state.streaming) {
            el.remove();
            $("#input").value = state.lastUserText;
            state.attachments = state.lastUserImages.map((x) => ({ name: x.name, b64: x.b64 }));
            renderAttachments();
            send(true);
          }
        } else {
          b.classList.toggle("on");
        }
      }));
  }

  return {
    el,
    setStatus(msg) {
      baseStatus = msg || "Working…";
      statusText.textContent = `${baseStatus} ${Math.round((Date.now() - t0) / 1000)}s`;
    },
    setThinking(text, streaming = true) {
      if (!state.config.thinking_display) return;
      if (!thinkEl) {
        document.querySelectorAll("details.thinking[open]").forEach((d) => {
          d.removeAttribute("open");
          d.classList.remove("streaming");
        });
        thinkEl = document.createElement("details");
        thinkEl.className = "thinking" + (streaming ? " streaming" : "");
        thinkEl.innerHTML = `<summary><div class="shimmer"></div><span class="t-label">Thinking</span></summary>
          <div class="think-body"></div>`;
        thinkWrap.appendChild(thinkEl);
        thinkEl.open = streaming;   // history entries load collapsed
      }
      thinkRaw += text;
      thinkEl.querySelector(".think-body").textContent = thinkRaw;
      scrollChat();
    },
    collapseThinking() {
      if (thinkEl) {
        thinkEl.removeAttribute("open");
        thinkEl.classList.remove("streaming");
      }
    },
    appendContent(text) { rawContent += text; rerender(); },
    addTool(name, args, id) {
      const icons = {
        generate_image: "🖼️", generate_speech: "🎙️", render_video: "🎞️",
        edit_image: "✂️", image_variations: "🎨", web_search: "🔍", web_fetch: "🌐",
        web_screenshot: "📷", download_url: "⬇️", video_info: "ℹ️", trim_video: "✂️",
        concat_videos: "🔗", extract_audio: "🎧", mix_audio: "🎚️", ffmpeg_run: "⚙️",
        write_file: "📝", read_file: "📖", list_files: "📂", zip_files: "🗜️",
        run_python: "🐍", calculate: "🧮", current_datetime: "🕐", list_tts_voices: "🗣️",
        spawn_subagent: "🤖",
      };
      const card = document.createElement("div");
      card.className = "tool-card running";
      card.dataset.id = id;
      const argsStr = Object.entries(args || {})
        .map(([k, v]) => `${k}=${typeof v === "string" ? v.slice(0, 60) : JSON.stringify(v).slice(0, 60)}`)
        .join("  ");
      card.innerHTML = `
        <div class="tool-head">
          <span class="t-icon">${icons[name] || "🔧"}</span>
          <span class="t-name">${name}</span>
          <span class="t-args"></span>
          <span class="t-status">running…</span>
        </div>
        <div class="tool-body hidden"></div>
        <div class="tool-media"></div>`;
      card.querySelector(".t-args").textContent = argsStr;
      card.querySelector(".tool-head").addEventListener("click", () =>
        card.querySelector(".tool-body").classList.toggle("hidden"));
      toolsWrap.appendChild(card);
      scrollChat();
      return card;
    },
    endTool(card, result, files) {
      card.classList.remove("running");
      const ok = result && result.ok;
      if (!ok) card.classList.add("err");
      card.querySelector(".t-status").textContent = ok ? "✓ done" : "✗ failed";
      card.querySelector(".tool-body").textContent = JSON.stringify(result, null, 1);
      const media = card.querySelector(".tool-media");
      const urls = new Set();
      if (result && result.file) urls.add(result.file);
      for (const f of (result && result.files) || []) if (f) urls.add(f);
      for (const f of files || []) if (f) urls.add(f);
      for (const rel of urls) media.appendChild(mediaEl(rel));
      scrollChat();
    },
    addSubagent(label, text) {
      const card = document.createElement("div");
      card.className = "subagent-card";
      card.innerHTML = `<div class="sa-title">✳ Subagent · ${esc(label)}</div><div class="sa-body"></div>`;
      card.querySelector(".sa-body").textContent = text;
      toolsWrap.appendChild(card);
      scrollChat();
      return card;
    },
    finalize(elapsedSec) {
      clearInterval(timer);
      if (statusLine.isConnected) statusLine.remove();
      if (thinkEl) thinkEl.classList.remove("streaming");
      buildActions();
      footEl.innerHTML = elapsedSec ? `<span>⏱ ${elapsedSec}s</span>` : "";
      scrollChat();
    },
    error(msg) {
      clearInterval(timer);
      if (statusLine.isConnected) statusLine.remove();
      contentEl.innerHTML += `<p style="color:var(--err)">⚠️ ${esc(msg)}</p>`;
      buildActions();
    },
  };
}

/* ---------------- streaming send ---------------- */
function setStreamingUI(on) {
  const btn = $("#sendBtn");
  btn.classList.toggle("stop-mode", on);
  btn.title = on ? "Stop" : "Send";
  btn.innerHTML = on
    ? '<svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/></svg>'
    : '<svg viewBox="0 0 24 24"><path d="M12 19V5m0 0l-6 6m6-6l6 6" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>';
}

async function send(keepInput = false) {
  if (state.streaming) {
    state.abort?.abort();
    return;
  }
  const input = $("#input");
  const text = input.value.trim();
  if (!text && !state.attachments.length) return;
  if (!state.sessionId) await newSession();

  const atts = state.attachments.slice();
  if (!keepInput) {
    input.value = "";
    input.style.height = "auto";
    clearAttachments();
    renderUserMsg(text || "(image)", atts);
    state.lastUserText = text || "Please describe this image.";
    state.lastUserImages = atts.map((a) => ({ name: a.name, b64: a.b64 }));
  }

  const card = newAssistantCard();
  state.streaming = true;
  state.abort = new AbortController();
  setStreamingUI(true);

  try {
    const r = await fetch(`/api/sessions/${state.sessionId}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text || "Please describe this image.",
        images: atts.map((a) => ({ name: a.name, data_b64: a.b64 })),
      }),
      signal: state.abort.signal,
    });
    if (!r.ok) throw new Error(await r.text());
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop();
      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith("data:")) continue;
        let ev;
        try { ev = JSON.parse(line.slice(5)); } catch { continue; }
        handleEvent(card, ev);
      }
    }
    card.finalize(card._elapsed || 0);
  } catch (e) {
    if (e.name !== "AbortError") {
      card.error(e.message || String(e));
      toast("Generation failed", "err");
    } else {
      card.error("Stopped by user");
    }
  } finally {
    state.streaming = false;
    setStreamingUI(false);
    state.abort = null;
    loadSessions();
  }
}

function handleEvent(card, ev) {
  switch (ev.type) {
    case "status": card.setStatus(ev.message || "Working…"); break;
    case "thinking": card.setThinking(ev.delta, true); break;
    case "content": card.collapseThinking(); card.setStatus("Writing…"); card.appendContent(ev.delta); break;
    case "tool_start":
      card.collapseThinking();
      card.setStatus(`Running ${ev.name}…`);
      card._tool = card.addTool(ev.name, ev.args, ev.id);
      break;
    case "tool_end":
      if (card._tool) card.endTool(card._tool, ev.result, ev.files);
      card.setStatus("Working…");
      break;
    case "subagent": {
      const e2 = ev.event || {};
      if (e2.type === "content") {
        card[`_sa_${ev.label}`] =
          card.addSubagent(ev.label, (card[`_sa_${ev.label}`]?.textContent || "") + e2.delta);
      } else if (e2.type === "status") {
        card.addSubagent(ev.label, e2.message);
      }
      break;
    }
    case "usage": state.ctxTokens += (ev.last || {}).total_tokens || 0; break;
    case "compaction":
      toast(`Context compacted — ${ev.replaced} messages summarized`, "ok");
      state.ctxTokens = Math.round(state.ctxTokens * 0.35);
      break;
    case "done": card.collapseThinking(); card._elapsed = ev.elapsed; card.finalize(ev.elapsed); break;
    case "error": card.error(ev.message); toast(ev.message, "err"); break;
  }
}

/* ---------------- attachments (upload / paste / drop) ---------------- */
function clearAttachments() {
  state.attachments = [];
  $("#attachPreview").innerHTML = "";
  $("#attachPreview").classList.add("hidden");
}
function addAttachments(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/")) continue;
    const rd = new FileReader();
    rd.onload = () => {
      state.attachments.push({ name: f.name || "pasted.png", b64: rd.result.split(",")[1] });
      renderAttachments();
      toast("Image attached — send it with your message");
    };
    rd.readAsDataURL(f);
  }
}
function renderAttachments() {
  const box = $("#attachPreview");
  box.innerHTML = "";
  box.classList.toggle("hidden", !state.attachments.length);
  state.attachments.forEach((a, i) => {
    const d = document.createElement("div");
    d.className = "att";
    d.innerHTML = `<img src="data:image/png;base64,${a.b64}"><button class="att-x">✕</button>`;
    d.querySelector(".att-x").addEventListener("click", () => {
      state.attachments.splice(i, 1);
      renderAttachments();
    });
    box.appendChild(d);
  });
}

/* ---------------- media gallery ---------------- */
async function openGallery(kind) {
  let data;
  try { data = await api("/api/media"); } catch (e) { toast(e.message, "err"); return; }
  let items = data.items || [];
  if (kind === "videos") items = items.filter((x) => /\.mp4$/i.test(x.path));
  let ov = document.getElementById("galleryModal");
  if (ov) ov.remove();
  ov = document.createElement("div");
  ov.id = "galleryModal";
  ov.className = "modal-backdrop";
  const label = kind === "videos" ? "Videos" : "Assets";
  ov.innerHTML = `<div class="modal">
    <div class="modal-head"><h2>${label}</h2>
      <button class="icon-btn" id="closeGallery">✕</button></div>
    <div class="modal-body"><div class="tool-media grid" id="galleryGrid"></div>
      <div id="galleryEmpty" class="hidden" style="text-align:center;color:var(--text-3);padding:30px;font-size:14px">
        Nothing here yet — ask VideoAgent to create something!</div></div></div>`;
  document.body.appendChild(ov);
  const grid = ov.querySelector("#galleryGrid");
  if (!items.length) ov.querySelector("#galleryEmpty").classList.remove("hidden");
  for (const it of items.slice(0, 60)) {
    const url = `/files/${it.session}/${encodeURIComponent(it.path).replace(/%2F/g, "/")}`;
    const wrap = document.createElement("div");
    wrap.className = "media-wrap";
    let inner;
    if (isImg(it.path)) {
      inner = document.createElement("img");
      inner.src = url; inner.loading = "lazy";
    } else if (isVid(it.path)) {
      inner = document.createElement("video");
      inner.src = url; inner.controls = true;
    } else if (isAud(it.path)) {
      inner = document.createElement("audio");
      inner.src = url; inner.controls = true;
    } else {
      inner = document.createElement("div");
      inner.className = "zip-chip";
      inner.textContent = (it.path.toLowerCase().endsWith(".srt") ? "💬 " : it.path.toLowerCase().endsWith(".apk") ? "📱 " : "📦 ") + it.path.split("/").pop();
    }
    wrap.appendChild(inner);
    const a = document.createElement("a");
    a.className = "dl";
    a.href = url + "?download=1";
    a.innerHTML = ACT_ICONS.dl;
    wrap.appendChild(a);
    grid.appendChild(wrap);
  }
  ov.querySelector("#closeGallery").addEventListener("click", () => ov.remove());
  ov.addEventListener("click", (e) => { if (e.target === ov) ov.remove(); });
  closeSidebar();
}

/* ---------------- sidebar (mobile) ---------------- */
function openSidebar() {
  $("#sidebar").classList.add("open");
  $("#sidebarScrim").classList.add("show");
}
function closeSidebar() {
  $("#sidebar").classList.remove("open");
  $("#sidebarScrim").classList.remove("show");
}

/* ---------------- settings ---------------- */
function fillSettings() {
  const c = state.config;
  $("#setDisplayName").value = c.display_name || "Vicky";
  $("#setBaseUrl").value = c.base_url || "";
  $("#setApiKey").value = c.api_key || "";
  $("#setModel").value = c.model || "";
  $("#setTemp").value = c.temperature ?? 0.7;
  $("#tempVal").textContent = c.temperature ?? 0.7;
  $("#setMaxTokens").value = c.max_tokens || 4096;
  $("#setMaxSteps").value = c.max_steps || 100;
  $("#setStreaming").checked = !!c.streaming;
  $("#setThinking").checked = !!c.thinking_display;
  $("#setAutoCompact").checked = !!c.auto_compact;
  $("#setCtxWindow").value = c.context_window || 128000;
  $("#setCompactPct").value = c.auto_compact_pct || 70;
  $("#setImageProvider").value = c.image_provider || "auto";
  $("#setVoice").value = c.tts_voice || "en-US-GuyNeural";
  $("#setVidW").value = c.video_width || 1080;
  $("#setVidH").value = c.video_height || 1920;
  document.querySelectorAll("#themeSeg button").forEach((b) =>
    b.classList.toggle("active", b.dataset.theme === state.theme));
}
async function loadSettings() {
  try {
    const c = await api("/api/config");
    state.config = c;
    state.ctxWindow = c.context_window || 128000;
    state.theme = c.theme || "light";
    applyTheme();
    fillSettings();
    updateChrome();
  } catch (e) { /* first boot */ }
}
function updateChrome() {
  const name = state.config.display_name || "Vicky";
  const h = new Date().getHours();
  const period = h < 5 ? "Evening" : h < 12 ? "Morning" : h < 18 ? "Afternoon" : "Evening";
  $("#greeting").textContent = `${period}, ${name}`;
  const m = state.config.model || "model";
  $("#modelPillText").textContent = m.length > 24 ? m.slice(0, 22) + "…" : m;
  const k = state.config.api_key;
  $("#connSummary").textContent =
    (state.config.base_url || "OpenAI-compatible API") + (k ? " · key set" : "");
}
async function saveSettings() {
  const body = {
    display_name: $("#setDisplayName").value.trim() || "Vicky",
    base_url: $("#setBaseUrl").value.trim(),
    api_key: $("#setApiKey").value.trim(),
    model: $("#setModel").value.trim(),
    temperature: parseFloat($("#setTemp").value),
    max_tokens: parseInt($("#setMaxTokens").value) || 4096,
    max_steps: Math.min(1000, Math.max(1, parseInt($("#setMaxSteps").value) || 100)),
    streaming: $("#setStreaming").checked,
    thinking_display: $("#setThinking").checked,
    auto_compact: $("#setAutoCompact").checked,
    context_window: parseInt($("#setCtxWindow").value) || 128000,
    auto_compact_pct: parseInt($("#setCompactPct").value) || 70,
    image_provider: $("#setImageProvider").value,
    tts_voice: $("#setVoice").value,
    video_width: parseInt($("#setVidW").value) || 1080,
    video_height: parseInt($("#setVidH").value) || 1920,
    theme: state.theme,
  };
  await api("/api/config", { method: "POST", body });
  state.config = { ...state.config, ...body };
  state.ctxWindow = body.context_window;
  $("#settingsModal").classList.add("hidden");
  updateChrome();
  toast("Settings saved", "ok");
}
async function testConnection() {
  const btn = $("#testConn"), res = $("#testResult");
  btn.disabled = true;
  res.textContent = "testing…"; res.className = "test-result";
  try {
    const d = await api("/api/test-connection", {
      method: "POST",
      body: {
        base_url: $("#setBaseUrl").value.trim(),
        api_key: $("#setApiKey").value.trim(),
        model: $("#setModel").value.trim(),
      },
    });
    if (d.ok) {
      res.textContent = `✓ connected · ${d.latency_ms} ms` +
        (d.model_found ? " · model found" : d.models.length ? " · model NOT in list" : "");
      res.className = "test-result ok";
    } else {
      res.textContent = `✗ ${d.error || "failed"}`;
      res.className = "test-result err";
    }
  } catch (e) {
    res.textContent = `✗ ${e.message}`;
    res.className = "test-result err";
  }
  btn.disabled = false;
}
async function fetchModels() {
  try {
    const d = await api(`/api/models?base_url=${encodeURIComponent($("#setBaseUrl").value.trim())}` +
      `&api_key=${encodeURIComponent($("#setApiKey").value.trim())}`);
    const dl = $("#modelList");
    dl.innerHTML = "";
    if (d.ok) {
      for (const m of d.models.slice(0, 200)) {
        const o = document.createElement("option");
        o.value = m;
        dl.appendChild(o);
      }
      toast(`${d.models.length} models loaded`, "ok");
    } else toast(d.error, "err");
  } catch (e) { toast(e.message, "err"); }
}

/* ---------------- voice dictation ---------------- */
function startDictation() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast("Voice input isn't supported in this browser"); return; }
  const r = new SR();
  r.lang = "en-US"; r.interimResults = true;
  $("#micBtn").classList.add("on");
  r.onresult = (e) => {
    $("#input").value = Array.from(e.results).map((x) => x[0].transcript).join("");
  };
  r.onend = () => $("#micBtn").classList.remove("on");
  r.onerror = () => { $("#micBtn").classList.remove("on"); toast("Mic error", "err"); };
  r.start();
  toast("Listening…");
}

/* ---------------- wiring ---------------- */
function init() {
  // zip download button in topbar
  const zipBtn = document.createElement("button");
  zipBtn.className = "icon-btn";
  zipBtn.id = "zipBtn";
  zipBtn.title = "Download all session files (.zip)";
  zipBtn.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 3v10m0 0l-3.5-3.5M12 13l3.5-3.5M5 17v2a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  zipBtn.addEventListener("click", () => {
    if (!state.sessionId) return;
    window.location.href = `/api/sessions/${state.sessionId}/zip`;
    toast("Preparing zip download…");
  });
  $("#compactBtn").before(zipBtn);

  $("#newSession").addEventListener("click", newSession);
  $("#sendBtn").addEventListener("click", () => send());
  $("#input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  $("#input").addEventListener("input", (e) => {
    e.target.style.height = "auto";
    e.target.style.height = Math.min(e.target.scrollHeight, 170) + "px";
  });
  $("#menuBtn").addEventListener("click", openSidebar);
  $("#closeSidebar").addEventListener("click", closeSidebar);
  $("#sidebarScrim").addEventListener("click", closeSidebar);
  $("#settingsBtn").addEventListener("click", () => {
    fillSettings();
    $("#settingsModal").classList.remove("hidden");
    closeSidebar();
  });
  $("#closeSettings").addEventListener("click", () => $("#settingsModal").classList.add("hidden"));
  $("#saveSettings").addEventListener("click", saveSettings);
  $("#testConn").addEventListener("click", testConnection);
  $("#fetchModels").addEventListener("click", fetchModels);
  $("#setTemp").addEventListener("input", (e) => $("#tempVal").textContent = e.target.value);
  $("#modelPill").addEventListener("click", () => {
    fillSettings();
    $("#settingsModal").classList.remove("hidden");
    $("#accConn").classList.remove("hidden");
    document.querySelector('[data-acc="accConn"]').classList.add("open");
  });
  $("#micBtn").addEventListener("click", startDictation);
  $("#compactBtn").addEventListener("click", async () => {
    if (!state.sessionId) return;
    try {
      const d = await api(`/api/sessions/${state.sessionId}/compact`, { method: "POST", body: {} });
      toast(d.compacted ? "Context compacted" : "Nothing to compact yet", "ok");
      state.ctxTokens = Math.round(state.ctxTokens * 0.35);
    } catch (e) { toast(e.message, "err"); }
  });

  // rename chat title
  const title = $("#topTitle");
  title.addEventListener("click", () => {
    title.contentEditable = "true";
    title.focus();
    document.execCommand?.("selectAll", false, null);
  });
  title.addEventListener("blur", async () => {
    title.contentEditable = "false";
    const t = title.textContent.trim() || "Untitled";
    title.textContent = t;
    if (state.sessionId) {
      await api(`/api/sessions/${state.sessionId}`, { method: "PATCH", body: { title: t } });
      loadSessions();
    }
  });
  title.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); title.blur(); } });

  // accordions
  document.querySelectorAll(".toggle-row[data-acc]").forEach((row) =>
    row.addEventListener("click", () => {
      const acc = document.getElementById(row.dataset.acc);
      acc.classList.toggle("hidden");
      row.classList.toggle("open");
    }));

  // theme segmented
  document.querySelectorAll("#themeSeg button").forEach((b) =>
    b.addEventListener("click", () => {
      state.theme = b.dataset.theme;
      document.querySelectorAll("#themeSeg button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      applyTheme();
    }));

  // Creative brief: creates an editable prompt; it never sends without approval.
  const briefModal = $("#briefModal");
  $("#briefOpen").addEventListener("click", () => { briefModal.classList.remove("hidden"); $("#briefTopic").focus(); });
  $("#briefClose").addEventListener("click", () => briefModal.classList.add("hidden"));
  briefModal.addEventListener("click", (e) => { if (e.target === briefModal) briefModal.classList.add("hidden"); });
  $("#briefUse").addEventListener("click", () => {
    const topic = $("#briefTopic").value.trim();
    if (!topic) { toast("Add a video topic first", "err"); $("#briefTopic").focus(); return; }
    const secs = $("#briefLength").value, mood = $("#briefMood").value;
    const style = $("#briefStyle").value, captions = $("#briefCaptions").value, motion = $("#briefMotion").value;
    $("#input").value = `Create a ${secs}-second vertical YouTube Short about: ${topic}\n\nMood: ${mood}. Visual style: ${style}. Use consistent recurring characters, a clear hook and distinct visual shots. Research factual claims, write the script, generate images and narration, then render a video with ${captions} captions and ${motion} camera motion. Verify the final video with video_info and report its path and duration. Report the caption timing method and subtitle file.`;
    $("#input").dispatchEvent(new Event("input"));
    briefModal.classList.add("hidden"); $("#input").focus();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !briefModal.classList.contains("hidden")) { briefModal.classList.add("hidden"); $("#briefOpen").focus(); } });

  // suggestions
  document.querySelectorAll(".sugg-row").forEach((c) =>
    c.addEventListener("click", () => {
      $("#input").value = c.dataset.s;
      $("#input").focus();
    }));

  // nav views
  document.querySelectorAll(".nav-item").forEach((n) =>
    n.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((x) => x.classList.remove("active"));
      n.classList.add("active");
      const v = n.dataset.view;
      if (v === "videos") openGallery("videos");
      else if (v === "assets") openGallery("assets");
    }));

  // attachments: button + paste + drag&drop
  $("#attachBtn").addEventListener("click", () => $("#fileInput").click());
  $("#fileInput").addEventListener("change", (e) => {
    addAttachments(e.target.files);
    e.target.value = "";
  });
  document.addEventListener("paste", (e) => {
    if (e.clipboardData?.files?.length) addAttachments(e.clipboardData.files);
  });
  ["dragover", "drop"].forEach((ev) =>
    document.addEventListener(ev, (e) => {
      e.preventDefault();
      if (ev === "drop" && e.dataTransfer?.files?.length) addAttachments(e.dataTransfer.files);
    }));

  (async () => {
    await loadSettings();
    await loadSessions();
    if (!state.sessions.length) await newSession();
    else await openSession(state.sessions[0].id);
  })();
}
document.addEventListener("DOMContentLoaded", init);
