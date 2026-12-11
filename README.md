# 🎬 VideoAgent Studio

**An AI agent that creates 3D-animated YouTube Shorts end-to-end** — script → AI images →
narration → rendered vertical video with captions & music — inside a beautiful chat UI.
Connect it to **any OpenAI-compatible API** (NVIDIA NIM, OpenAI, OpenRouter, Ollama, LM Studio…).

![home](tests/ui_desktop_home.png)

## ✨ Features

- 🤖 **Autonomous video agent** — type *"create a 50 second Lagos Nigeria YT 3d animation short"* and it does everything
- 🧠 **Thinking display** — watch the model plan in real time (`reasoning_content`)
- ⚡ **Streaming** — SSE token streaming, stop button, live elapsed timer
- 🔌 **Any OpenAI-compatible endpoint** — Base URL + API key + model, with **Test connection** & model browser
- 📚 **High context + auto-compaction** — live token meter, auto or manual summarization
- 🗂️ **Multi-session** — persistent chats, auto-titles, delete/rename
- 🤝 **Subagents** — delegate research/asset tasks with their own context
- 🖼️ **Vision** — attach/paste/drag images into chat (the model can see them)
- 📱 **Mobile-first layout** — works great in Termux + browser on Android
- 📥 **Downloads everywhere** — per-file ⬇ buttons + one-click **.zip** of a session
- 🎛️ **Max tool steps 1–1000** — long autonomous runs

## 🛠️ 24 built-in tools

| | |
|---|---|
| **Media** | `generate_image` · `edit_image` · `image_variations` · `generate_speech` · `list_tts_voices` |
| **Video** | `render_video` (Ken Burns + crossfades + captions + music) · `video_info` · `trim_video` · `concat_videos` · `extract_audio` · `mix_audio` · `ffmpeg_run` |
| **Web** | `web_search` · `web_fetch` · `web_screenshot` · `download_url` |
| **Workspace** | `write_file` · `read_file` · `list_files` · `zip_files` · `run_python` |
| **Utility** | `calculate` · `current_datetime` · `spawn_subagent` |

## 🖼️ Screenshots

| Chat | Settings | Dark mode |
|---|---|---|
| ![chat](tests/d_lagos_final.png) | ![settings](tests/ui_desktop_settings.png) | ![dark](tests/ui_desktop_dark.png) |

| Mobile home | Mobile chat | Mobile settings |
|---|---|---|
| ![mhome](tests/m_home.png) | ![mchat](tests/m_chat.png) | ![mset](tests/m_settings.png) |

---

# 📱 Install on Termux (Android) — step by step

> Install Termux from **F-Droid** or **GitHub** (NOT the Play Store — it's outdated).

```bash
# 1. Update Termux
pkg update && pkg upgrade -y

# 2. Install core packages (build-essential + rust = compilers for Python packages)
pkg install -y python git ffmpeg build-essential rust
pkg install -y python-numpy python-pillow

# 3. Install Python libraries (NOTE: plain "uvicorn", NOT "uvicorn[standard]"
#    — the [standard] extras (uvloop/watchfiles) cannot build on Android)
pip install --upgrade pip setuptools wheel
pip install fastapi uvicorn httpx edge-tts

# 4. Clone this repo
git clone https://github.com/YOUR_USERNAME/videoagent-studio.git
cd videoagent-studio

# 5. (Optional) let it save videos to your phone's storage
termux-setup-storage

# 6. Start the server
python3 -m uvicorn server:app --host 0.0.0.0 --port 8000
```

**7. Open the app:** on your phone's browser go to → `http://localhost:8000`

**8. Connect your model:** tap the **⚙️ Settings** button (bottom-left) →
*Connection* → fill in **Base URL**, **API key**, **Model** → tap **Test connection**
→ it should show "✓ connected" → tap **Done**.

Example for NVIDIA NIM:
- Base URL: `https://integrate.api.nvidia.com/v1`
- Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`

**9. Make something!** Try:
> *create a 50 second Lagos Nigeria YT 3d animation short*

### 🔧 Termux troubleshooting

| Error | Fix |
|---|---|
| `watchfiles` / `uvloop` / `maturin` / "Target triple not supported by rustup" | You installed `uvicorn[standard]` — its optional speed-ups don't build on Android. Use plain `uvicorn` (step 3 above). |
| `pydantic-core` builds slowly / "cargo" errors | That's normal — it compiles from source on Android. Make sure `pkg install rust build-essential` succeeded first, then retry. It only happens once (~10–20 min on a phone). |
| `error: externally-managed-environment` | Use `pip install --break-system-packages …` or `pip install --user …` |
| `imageio-ffmpeg` can't find ffmpeg | Not needed on Termux — `pkg install ffmpeg` is detected automatically. |

### 💡 Termux tips
- **Keep Termux alive:** enable *"Acquired wakelock"* from Termux's notification while rendering long videos
- **ffmpeg** comes from `pkg install ffmpeg` (the app auto-detects it if `imageio-ffmpeg` has no binary for your CPU)
- `web_screenshot` needs Playwright which is optional/complex on Android — everything else works without it
- Files land in `video-agent/data/workspaces/<session>/` (or use the ⬇/zip buttons)
- Stop the server with `Ctrl+C` (or close Termux)

---

# 💻 Install on desktop (Linux/macOS/Windows)

```bash
git clone https://github.com/YOUR_USERNAME/videoagent-studio.git
cd videoagent-studio
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install fastapi "uvicorn[standard]" httpx edge-tts pillow numpy imageio-ffmpeg playwright
python3 -m playwright install chromium               # optional (web_screenshot tool)
python3 -m uvicorn server:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` and connect your model in Settings.

---

## ⚙️ Configuration

Everything is editable in the Settings modal (stored in `data/config.json`, **never commit this file**):

| Setting | What it does |
|---|---|
| Base URL / API key / Model | Any OpenAI-compatible chat endpoint |
| Temperature · Max output tokens | Generation behaviour |
| Streaming / Thinking display / Auto-compaction | Engine toggles |
| Context window · Auto-compact at % | Compaction thresholds |
| **Max tool steps / turn (1–1000)** | How long the agent may work autonomously |
| Image provider | pollinations (free) or your endpoint's image API |
| TTS voice | edge-tts voices for narration |
| Video size | Default 1080×1920 vertical |
| Color mode | Light / Dark / System |

## 🧪 Tests

```bash
export VIDEOAGENT_API_KEY="your-key"
python3 tests/probe.py     # streaming / thinking / tools capability probe
python3 tests/smoke.py     # end-to-end: config -> connection -> agent turn
python3 tests/shots.py     # playwright screenshots of the UI
```

## 📁 Project layout

```
server.py            FastAPI app (SSE chat, sessions, media, downloads)
engine/
  agent.py           tool loop · compaction · subagents · text-protocol fallback
  llm.py             OpenAI-compatible client (streaming, tools, thinking)
  tools.py           24 tool schemas + executor
  videogen.py        ffmpeg video pipeline (Ken Burns, captions, music)
  store.py           multi-session persistence
  config.py          settings
static/              web UI (HTML/CSS/JS + fonts)
tests/               probes, smoke tests, screenshots
```

## 🔐 Security notes

- `data/` holds your **API key** and session files — it's gitignored. Never commit it.
- The app binds to `0.0.0.0` so your phone/desktop can reach it — don't expose it to the public internet without a proxy/auth.
- If you ever paste a token into a chat/README, **rotate it afterwards**.

## 📄 License

MIT — do whatever you want, credits appreciated. Have fun creating! 🎬
