# 🎬 VideoAgent Studio

**An AI agent that creates narrated Shorts from AI-generated still images** — script → AI images →
narration → rendered vertical video with captions & music — inside a beautiful chat UI.
Connect it to **any OpenAI-compatible API** (NVIDIA NIM, OpenAI, OpenRouter, Ollama, LM Studio…).

🪶 **Pure Python server — NO Rust, NO compilers, NO pydantic.** Runs on a phone (Termux).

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
- 🧼 **Provider-logo detection** — attempts to detect and remove known logos; review output because detection can miss or affect image details
- 🪶 **Phone-friendly rendering** — automatic low-memory mode on Termux/Android; device stability depends on available memory
- ✨ **Creative brief** — choose topic, duration, mood, visual style and captions, then edit the prompt before sending
- ⏱️ **Speech-synced captions** — matching Edge TTS word timestamps drive captions and scene changes; an editable SRT is saved alongside the video (fallback: estimated timing)
- 🎥 **Flexible rendering** — still (default), gentle or cinematic camera motion; bold, clean or cinematic captions
- 🔎 **Image checks** — detect unreadable files, low resolution, extreme brightness and exact duplicates; not a content or anatomy check
- 🧠 **Thinking that auto-collapses** — expandable on tap, out of the way when done

> Videos use still images with camera motion, not animated characters. Captions use speech word timestamps when generated narration and scene text match; otherwise timing is estimated from word counts. A separate SRT subtitle file is exported. Review results before publishing.

## 🛠️ 29 built-in tools

| | |
|---|---|
| **Android** | `android_build_environment` · `create_android_icon` · `build_android_apk` · `inspect_android_apk` |
| **Media** | `generate_image` · `inspect_images` · `edit_image` · `image_variations` · `generate_speech` · `list_tts_voices` |
| **Video** | `render_video` (Ken Burns + crossfades + captions + music) · `video_info` · `trim_video` · `concat_videos` · `extract_audio` · `mix_audio` · `ffmpeg_run` |
| **Web** | `web_search` · `web_fetch` · `web_screenshot` · `download_url` |
| **Workspace** | `write_file` · `read_file` · `list_files` · `zip_files` · `run_python` |
| **Utility** | `calculate` · `current_datetime` · `spawn_subagent` |

## 📱 Build simple Android APKs on Termux

The agent can generate and build **Java + Android framework** projects with a manifest, `src/`, optional `res/`, `assets/`, and locally supplied plain Java `.jar` libraries in `libs/`. It can generate launcher icon resources for different screen densities from a workspace image and inspect an APK’s package, permissions, icon and signatures. JAR libraries are limited to 10 files, 20 MB each, and are not automatically downloaded. This is not a Gradle/Kotlin/Compose builder and does not merge Android AAR resources/manifests, so many AndroidX libraries and arbitrary dependencies are not supported. It runs `aapt2`, `ecj` (or `javac`), `d8` and `apksigner`, verifies v1/v2/v3 signatures and gives you a downloadable APK. Before signing, the builder checks that custom layout view classes and manifest components are present; this catches some startup-crash causes, but cannot prove the app runs. Signature and manifest inspection is not a security scan. Device installation and runtime behavior still need testing on an Android device.

Install tools in Termux:
```bash
pkg install -y openjdk-17 aapt2 apksigner ecj d8 curl unzip
# Optional but recommended for aligned APKs:
pkg install -y zipalign
```
Check that `keytool` exists (`command -v keytool`); it normally comes with the JDK. You also need an **Android SDK platform 35 `android.jar`**. If you already have it, set `ANDROID_JAR` to its path. Otherwise, this optional command downloads Google's Android 35 platform archive (~62 MB) and extracts only `android.jar` (~26 MB). Review the Android SDK license/terms before downloading:

```bash
mkdir -p "$HOME/android-sdk/platforms/android-35"
curl -fL https://dl.google.com/android/repository/platform-35_r02.zip -o "$HOME/android-platform-35.zip"
unzip -oj "$HOME/android-platform-35.zip" android-35/android.jar -d "$HOME/android-sdk/platforms/android-35"
rm "$HOME/android-platform-35.zip"
```

To set a custom logo, ask the agent to create one or attach an image, then use `create_android_icon`. Its returned `android:icon` and `android:roundIcon` attributes must be included in the application manifest. The tool does not modify your manifest and refuses to overwrite icon resources unless requested.

The default SDK location is detected automatically. Restart Studio and ask: *"Check the Android build environment, then create and build a simple offline notes APK."* The APK appears in the tool result and Assets gallery.

**Signing and security:** Studio creates a unique, self-signed local key per package in `data/apk_signing/`, outside downloadable projects and the repository. Keys are reused for future versions. They are **not automatically backed up**: keep that entire directory in a secure private backup, including the password files. Anyone with the key and password can sign your app; do not share them. Losing the key generally prevents updating an already-installed app signed with it. Local self-signed APKs are for testing; configure your own secure release/Play signing workflow for distribution. Android may show installation warnings.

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

# 2. Install core packages (all prebuilt binaries — nothing compiles)
pkg install -y python git ffmpeg python-numpy python-pillow

# 3. Install Python libraries (pure Python wheels — NO Rust, NO build tools)
pip install --upgrade pip
pip install httpx edge-tts

# 4. Clone this repo
git clone https://github.com/bageltrade/videoagent-studio.git
cd videoagent-studio

# 5. (Optional) let it save videos to your phone's storage
termux-setup-storage

# 6. Start the server
python3 server.py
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
| Any error mentioning `rust`, `cargo`, `maturin`, `pydantic-core`, `watchfiles`, `uvloop` | You followed an OLD version of this guide. This app needs NO compilation — just `pip install httpx edge-tts`. Start from step 3. |
| `error: externally-managed-environment` | Use `pip install --break-system-packages httpx edge-tts` |
| `imageio-ffmpeg` / ffmpeg not found | Not needed — `pkg install ffmpeg` is auto-detected |
| Videos won't play in browser | Make sure you opened `http://localhost:8000` (not the file system) |
| Termux crashed/closed **while rendering** | Update (`git pull`) — rendering now auto-uses a low-memory pipeline on Android. Also: Termux notification → **Acquired wakelock**, and on Android 12+ disable **Phantom process killer** (Developer options). |
| Generated images show a provider logo | Update (`git pull`) — watermarks are now auto-removed from every generated image. |

### 💡 Termux tips
- **Keep Termux alive:** enable *"Acquired wakelock"* from Termux's notification while rendering long videos
- **Stop Android from killing renders:** Settings → About → tap *Build number* 7× → Developer options → search **"Phantom process killer"** → turn it OFF (Android 12+). This is the #1 reason Termux "crashes" during heavy ffmpeg work.
- Files land in `video-agent/data/workspaces/<session>/` (or use the ⬇/zip buttons)
- Stop the server with `Ctrl+C` (or close Termux)

---

# 💻 Install on desktop (Linux/macOS/Windows)

```bash
git clone https://github.com/bageltrade/videoagent-studio.git
cd videoagent-studio
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install httpx edge-tts pillow numpy playwright
python3 -m playwright install chromium               # optional (web_screenshot tool)
python3 server.py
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
| `low_memory` | `auto` (detects Termux/Android) / `on` / `off` — lean video rendering |
| `image_scrub_watermark` | Remove provider logos from generated images (default on) |

## 🧪 Tests

```bash
export VIDEOAGENT_API_KEY="your-key"
python3 tests/probe.py     # streaming / thinking / tools capability probe
python3 tests/smoke.py     # end-to-end: config -> connection -> agent turn
python3 tests/shots.py     # playwright screenshots of the UI
```

## 📁 Project layout

```
server.py            pure-stdlib HTTP server (SSE chat, sessions, media, downloads)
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
