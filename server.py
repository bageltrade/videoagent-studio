"""VideoAgent Studio — pure-stdlib HTTP server.

No FastAPI / no pydantic / no Rust — runs on plain Python 3.10+
(works on Termux/Android). Dependencies for the server: none beyond the
engine's httpx + edge-tts + numpy + Pillow.

Routes (identical to the old FastAPI app):
  GET    /                                   -> UI
  GET    /static/{path}                      -> static assets
  GET    /api/health
  GET    /api/config                         (api_key masked)
  POST   /api/config
  POST   /api/test-connection
  GET    /api/models?url&key
  GET    /api/sessions
  POST   /api/sessions
  GET    /api/sessions/{sid}
  DELETE /api/sessions/{sid}
  PATCH  /api/sessions/{sid}                 (rename)
  POST   /api/sessions/{sid}/compact
  GET    /api/sessions/{sid}/zip
  POST   /api/sessions/{sid}/chat            -> text/event-stream
  GET    /files/{sid}/{path}[?download=1]    (Range supported)
  GET    /api/media
"""
import asyncio
import base64
import io
import json
import mimetypes
import os
import queue
import re
import shutil
import threading
import time
import traceback
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from engine import config as cfgmod
from engine import store
from engine.agent import AgentEngine
from engine.llm import LLMClient
from engine.tools import ToolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
WS_ROOT = os.path.join(ROOT, "data", "workspaces")

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/event-stream", ".sse")
mimetypes.add_type("application/javascript", ".js")


def ws_for(sid: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", sid)
    p = os.path.join(WS_ROOT, safe)
    os.makedirs(p, exist_ok=True)
    return p


def make_llm(cfg: dict) -> LLMClient:
    return LLMClient(cfg)


# ============================ handlers ============================

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "VideoAgentStudio/2.0"

    # ---------- plumbing ----------
    def log_message(self, fmt, *args):
        print(f"[{time.strftime('%H:%M:%S')}] {self.address_string()} {fmt % args}")

    def _headers(self, status=200, ctype="application/json", extra=None, length=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        if length is not None:
            self.send_header("Content-Length", str(length))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, obj, status=200):
        data = json.dumps(obj).encode()
        self._headers(status, "application/json; charset=utf-8", length=len(data))
        self.wfile.write(data)

    def _body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_OPTIONS(self):
        self._headers(204, length=0)

    # ---------- routing ----------
    def _dispatch(self, method):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)

        if method == "GET":
            if path == "/":
                return self._serve_static("index.html")
            m = re.match(r"^/static/(.+)$", path)
            if m:
                return self._serve_static(unquote(m.group(1)))
            if path == "/api/health":
                return self._json({"ok": True, "time": time.time()})
            if path == "/api/config":
                return self._h_get_config()
            if path == "/api/models":
                return self._h_models(qs)
            if path == "/api/sessions":
                return self._json({"sessions": store.list_sessions()})
            if path == "/api/media":
                return self._h_media()
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)$", path)
            if m:
                return self._h_get_session(m.group(1))
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/zip$", path)
            if m:
                return self._h_zip(m.group(1))
            m = re.match(r"^/files/([a-zA-Z0-9_-]+)/(.+)$", path)
            if m:
                dl = (qs.get("download") or ["0"])[0]
                return self._h_files(m.group(1), unquote(m.group(2)), dl)
            return self._json({"error": "not found"}, 404)

        if method == "POST":
            if path == "/api/config":
                return self._h_set_config()
            if path == "/api/test-connection":
                return self._h_test_connection()
            if path == "/api/sessions":
                return self._h_create_session()
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/chat$", path)
            if m:
                return self._h_chat(m.group(1))
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/compact$", path)
            if m:
                return self._h_compact(m.group(1))
            return self._json({"error": "not found"}, 404)

        if method == "DELETE":
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)$", path)
            if m:
                sid = m.group(1)
                ok = store.delete(sid)
                ws = os.path.join(WS_ROOT, re.sub(r"[^a-zA-Z0-9_-]", "", sid))
                if os.path.isdir(ws):
                    shutil.rmtree(ws, ignore_errors=True)
                return self._json({"ok": ok})
            return self._json({"error": "not found"}, 404)

        if method == "PATCH":
            m = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)$", path)
            if m:
                s = store.get(m.group(1))
                if not s:
                    return self._json({"error": "not found"}, 404)
                body = self._body_json()
                if body.get("title"):
                    s["title"] = body["title"][:120]
                store.save(s)
                return self._json({"ok": True, "title": s["title"]})
            return self._json({"error": "not found"}, 404)

        return self._json({"error": "not found"}, 404)

    def do_GET(self):
        try:
            self._dispatch("GET")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._json({"error": "internal error"}, 500)
            except Exception:
                pass

    def do_POST(self):
        try:
            self._dispatch("POST")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._json({"error": "internal error"}, 500)
            except Exception:
                pass

    def do_DELETE(self):
        try:
            self._dispatch("DELETE")
        except Exception:
            traceback.print_exc()

    def do_PATCH(self):
        try:
            self._dispatch("PATCH")
        except Exception:
            traceback.print_exc()

    # ---------- static ----------
    def _serve_static(self, rel):
        p = os.path.abspath(os.path.join(STATIC, rel))
        if not p.startswith(STATIC + os.sep) and p != STATIC:
            return self._json({"error": "not found"}, 404)
        if not os.path.isfile(p):
            return self._json({"error": "not found"}, 404)
        ctype = "application/vnd.android.package-archive" if p.lower().endswith(".apk") else (mimetypes.guess_type(p)[0] or "application/octet-stream")
        with open(p, "rb") as f:
            data = f.read()
        self._headers(200, ctype, length=len(data))
        self.wfile.write(data)

    # ---------- config ----------
    def _h_get_config(self):
        cfg = cfgmod.load()
        masked = dict(cfg)
        if masked.get("api_key"):
            k = masked["api_key"]
            masked["api_key"] = (k[:8] + "…" + k[-4:]) if len(k) > 14 else "•••"
            masked["api_key_set"] = True
        self._json(masked)

    def _h_set_config(self):
        body = self._body_json()
        if body.get("api_key") in (None, "", "•••") or "…" in str(body.get("api_key", "")):
            body.pop("api_key", None)
        cfg = cfgmod.save(body)
        self._json({"ok": True, "config": {k: v for k, v in cfg.items() if k != "api_key"}})

    def _h_test_connection(self):
        body = self._body_json()
        cfg = cfgmod.load()
        for k in ("base_url", "api_key", "model"):
            if body.get(k):
                cfg[k] = body[k]
        client = make_llm(cfg)
        result = client.test_connection(body.get("base_url"), body.get("api_key"),
                                        body.get("model"))
        self._json(result)

    def _h_models(self, qs):
        cfg = cfgmod.load()
        if (qs.get("url") or [""])[0]:
            cfg["base_url"] = (qs.get("url") or [""])[0]
        if (qs.get("key") or [""])[0]:
            cfg["api_key"] = (qs.get("key") or [""])[0]
        try:
            models = make_llm(cfg).list_models()
            self._json({"ok": True, "models": models})
        except Exception as e:
            self._json({"ok": False, "error": str(e)})

    # ---------- sessions ----------
    def _h_create_session(self):
        body = self._body_json()
        s = store.new_session(body.get("title") or "New chat")
        self._json(s)

    def _h_get_session(self, sid):
        s = store.get(sid)
        if not s:
            return self._json({"error": "not found"}, 404)
        self._json(s)

    def _h_compact(self, sid):
        s = store.get(sid)
        if not s:
            return self._json({"error": "not found"}, 404)
        cfg = cfgmod.load()
        engine = AgentEngine(s, make_llm(cfg), ToolExecutor(ws_for(sid), cfg),
                             cfg, lambda e: None)
        result = engine.compact()
        store.save(s)
        self._json({"ok": True, **result, "summary": s.get("summary", "")[:2000]})

    def _h_zip(self, sid):
        ws = ws_for(sid)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for dp, _, fns in os.walk(ws):
                for fn in fns:
                    p = os.path.join(dp, fn)
                    z.write(p, os.path.relpath(p, ws))
        data = buf.getvalue()
        self._headers(200, "application/zip",
                      extra={"Content-Disposition":
                             f'attachment; filename="videoagent-{sid}.zip"'},
                      length=len(data))
        self.wfile.write(data)

    # ---------- chat (SSE) ----------
    def _h_chat(self, sid):
        s = store.get(sid)
        if not s:
            return self._json({"error": "not found"}, 404)
        body = self._body_json()
        message = body.get("message", "")
        images_b64 = body.get("images", [])  # [{name, data_b64}]

        if s.get("title") in ("New chat", "New session", "Untitled", "") and message.strip():
            s["title"] = re.sub(r"\s+", " ", message.strip())[:52]

        cfg = cfgmod.load()
        ws = ws_for(sid)
        rel_images = []
        for i, im in enumerate(images_b64[:6]):
            try:
                name = re.sub(r"[^a-zA-Z0-9._-]", "", im.get("name") or f"upload{i}.png")
                p = os.path.join(ws, "uploads", name)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(base64.b64decode(im["data_b64"]))
                rel_images.append(os.path.relpath(p, ws))
            except Exception:
                continue

        tq: queue.Queue = queue.Queue(maxsize=2000)

        def on_event(ev):
            try:
                tq.put(ev)
            except Exception:
                pass

        tools = ToolExecutor(ws, cfg, max_depth=3)
        engine = AgentEngine(s, make_llm(cfg), tools, cfg, on_event)

        def runner():
            async def _run():
                try:
                    await engine.run_turn(message, images=rel_images)
                except Exception as e:
                    on_event({"type": "error", "message": f"{type(e).__name__}: {e}"})
                finally:
                    try:
                        store.save(s)
                    except Exception:
                        pass
                    on_event({"type": "saved"})
            try:
                asyncio.run(_run())
            except Exception as e:
                on_event({"type": "error", "message": f"{type(e).__name__}: {e}"})
                on_event({"type": "saved"})

        threading.Thread(target=runner, daemon=True).start()

        # SSE stream (chunked transfer — proxy friendly)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        def chunk(data: bytes):
            self.wfile.write(f"{len(data):X}\r\n".encode())
            self.wfile.write(data)
            self.wfile.write(b"\r\n")
            self.wfile.flush()

        idle = 0
        try:
            while True:
                try:
                    ev = tq.get(timeout=480)
                    idle = 0
                    chunk(f"data: {json.dumps(ev)}\n\n".encode())
                    if ev.get("type") == "saved":
                        break
                except queue.Empty:
                    idle += 1
                    if idle > 1:
                        break
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except Exception:
                pass
            self.close_connection = True

    # ---------- workspace files (with Range for video seeking) ----------
    def _h_files(self, sid, rel, download):
        ws = ws_for(sid)
        p = os.path.abspath(os.path.join(ws, rel))
        if not p.startswith(ws + os.sep) or not os.path.isfile(p):
            return self._json({"error": "not found"}, 404)

        size = os.path.getsize(p)
        ctype = "application/vnd.android.package-archive" if p.lower().endswith(".apk") else (mimetypes.guess_type(p)[0] or "application/octet-stream")
        extra = {}
        if str(download) in ("1", "true", "yes"):
            extra["Content-Disposition"] = f'attachment; filename="{os.path.basename(p)}"'

        rng = self.headers.get("Range")
        start, end = 0, size - 1
        status = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start > end or start >= size:
                    self._headers(416, extra={"Content-Range": f"bytes */{size}"}, length=0)
                    return
                status = 206
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
                extra["Accept-Ranges"] = "bytes"
        else:
            extra["Accept-Ranges"] = "bytes"

        length = end - start + 1
        self._headers(status, ctype, extra=extra, length=length)
        with open(p, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                data = f.read(min(65536, remaining))
                if not data:
                    break
                self.wfile.write(data)
                remaining -= len(data)

    # ---------- media gallery ----------
    def _h_media(self):
        items = []
        if os.path.isdir(WS_ROOT):
            for sid in os.listdir(WS_ROOT):
                ws = os.path.join(WS_ROOT, sid)
                if not os.path.isdir(ws):
                    continue
                for dp, _, fns in os.walk(ws):
                    for fn in fns:
                        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".mp4",
                                                ".mp3", ".wav", ".zip", ".srt", ".apk")):
                            p = os.path.join(dp, fn)
                            items.append({
                                "session": sid,
                                "path": os.path.relpath(p, ws).replace("\\", "/"),
                                "bytes": os.path.getsize(p),
                                "mtime": os.path.getmtime(p),
                            })
        items.sort(key=lambda x: x["mtime"], reverse=True)
        self._json({"items": items[:200]})


# ============================ main ============================

class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "0.0.0.0")
    httpd = Server((host, port), Handler)
    print(f"🎬 VideoAgent Studio (pure-stdlib) → http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye 👋")


if __name__ == "__main__":
    main()
