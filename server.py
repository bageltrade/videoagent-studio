"""VideoAgent Studio — FastAPI server: chat SSE, sessions, config, media, downloads."""
import asyncio, io, json, os, re, time, base64, zipfile

from fastapi import FastAPI, Request
from fastapi.responses import (StreamingResponse, JSONResponse, FileResponse,
                               Response)
from fastapi.staticfiles import StaticFiles

from engine import config as cfgmod
from engine import store
from engine.llm import LLMClient
from engine.tools import ToolExecutor
from engine.agent import AgentEngine

ROOT = os.path.dirname(os.path.abspath(__file__))
app = FastAPI(title="VideoAgent Studio")

WS_ROOT = os.path.join(ROOT, "data", "workspaces")


def ws_for(sid: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", sid)
    p = os.path.join(WS_ROOT, safe)
    os.makedirs(p, exist_ok=True)
    return p


def make_llm(cfg: dict) -> LLMClient:
    return LLMClient(cfg)


# ---------------- static ----------------
@app.get("/")
def index():
    return FileResponse(os.path.join(ROOT, "static", "index.html"))


app.mount("/static", StaticFiles(directory=os.path.join(ROOT, "static")), name="static")


@app.get("/api/health")
def health():
    return {"ok": True, "time": time.time()}


# ---------------- config ----------------
@app.get("/api/config")
def get_config():
    cfg = cfgmod.load()
    masked = dict(cfg)
    if masked.get("api_key"):
        k = masked["api_key"]
        masked["api_key"] = k[:8] + "…" + k[-4:] if len(k) > 14 else "•••"
        masked["api_key_set"] = True
    return masked


@app.post("/api/config")
async def set_config(request: Request):
    body = await request.json()
    if body.get("api_key") in (None, "", "•••") or "…" in str(body.get("api_key", "")):
        body.pop("api_key", None)
    cfg = cfgmod.save(body)
    return {"ok": True, "config": {k: v for k, v in cfg.items() if k != "api_key"}}


@app.post("/api/test-connection")
async def test_connection(request: Request):
    body = await request.json()
    cfg = cfgmod.load()
    for k in ("base_url", "api_key", "model"):
        if body.get(k):
            cfg[k] = body[k]
    client = make_llm(cfg)
    result = await asyncio.to_thread(client.test_connection,
                                     body.get("base_url"), body.get("api_key"),
                                     body.get("model"))
    return result


@app.get("/api/models")
async def list_models(base_url: str = "", api_key: str = ""):
    cfg = cfgmod.load()
    if base_url:
        cfg["base_url"] = base_url
    if api_key:
        cfg["api_key"] = api_key
    try:
        client = make_llm(cfg)
        models = await asyncio.to_thread(client.list_models)
        return {"ok": True, "models": models}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------------- sessions ----------------
@app.get("/api/sessions")
def sessions():
    return {"sessions": store.list_sessions()}


@app.post("/api/sessions")
async def create_session(request: Request):
    body = await request.json() if await request.body() else {}
    s = store.new_session(body.get("title") or "New chat")
    return s


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    s = store.get(sid)
    if not s:
        return JSONResponse({"error": "not found"}, 404)
    return s


@app.delete("/api/sessions/{sid}")
def delete_session(sid: str):
    import shutil
    ok = store.delete(sid)
    ws = os.path.join(WS_ROOT, re.sub(r"[^a-zA-Z0-9_-]", "", sid))
    if os.path.isdir(ws):
        shutil.rmtree(ws, ignore_errors=True)
    return {"ok": ok}


@app.patch("/api/sessions/{sid}")
async def rename_session(sid: str, request: Request):
    s = store.get(sid)
    if not s:
        return JSONResponse({"error": "not found"}, 404)
    body = await request.json()
    if body.get("title"):
        s["title"] = body["title"][:120]
    store.save(s)
    return {"ok": True, "title": s["title"]}


@app.post("/api/sessions/{sid}/compact")
async def compact_session(sid: str):
    s = store.get(sid)
    if not s:
        return JSONResponse({"error": "not found"}, 404)
    cfg = cfgmod.load()
    engine = AgentEngine(s, make_llm(cfg), ToolExecutor(ws_for(sid), cfg),
                         cfg, lambda e: None)
    result = await asyncio.to_thread(engine.compact)
    store.save(s)
    return {"ok": True, **result, "summary": s.get("summary", "")[:2000]}


@app.get("/api/sessions/{sid}/zip")
def download_zip(sid: str):
    ws = ws_for(sid)
    buf = io.BytesIO()
    n = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for dp, _, fns in os.walk(ws):
            for fn in fns:
                p = os.path.join(dp, fn)
                z.write(p, os.path.relpath(p, ws))
                n += 1
    buf.seek(0)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition":
                             f'attachment; filename="videoagent-{sid}.zip"'})


# ---------------- chat (SSE) ----------------
@app.post("/api/sessions/{sid}/chat")
async def chat(sid: str, request: Request):
    s = store.get(sid)
    if not s:
        return JSONResponse({"error": "not found"}, 404)
    body = await request.json()
    message = body.get("message", "")
    images_b64 = body.get("images", [])  # [{name, data_b64}]

    # auto-title from first message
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

    loop = asyncio.get_event_loop()
    q: asyncio.Queue = asyncio.Queue(maxsize=2000)

    def on_event(ev):
        loop.call_soon_threadsafe(q.put_nowait, ev)

    tools = ToolExecutor(ws, cfg, max_depth=3)
    engine = AgentEngine(s, make_llm(cfg), tools, cfg, on_event)

    async def runner():
        try:
            await engine.run_turn(message, images=rel_images)
        except Exception as e:
            on_event({"type": "error", "message": f"{type(e).__name__}: {e}"})
        finally:
            store.save(s)
            on_event({"type": "saved"})

    task = asyncio.create_task(runner())

    async def gen():
        idle = 0
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=480)
                idle = 0
                yield f"data: {json.dumps(ev)}\n\n"
                if ev.get("type") == "saved":
                    break
            except asyncio.TimeoutError:
                idle += 1
                if idle > 1:
                    break
        if not task.done():
            task.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


# ---------------- workspace files ----------------
@app.get("/files/{sid}/{path:path}")
def files(sid: str, path: str, download: int = 0):
    ws = ws_for(sid)
    p = os.path.abspath(os.path.join(ws, path))
    if not (p == ws or p.startswith(ws + os.sep)) or not os.path.isfile(p):
        return JSONResponse({"error": "not found"}, 404)
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{os.path.basename(p)}"'
    return FileResponse(p, headers=headers)


@app.get("/api/media")
def media_gallery():
    items = []
    if os.path.isdir(WS_ROOT):
        for sid in os.listdir(WS_ROOT):
            ws = os.path.join(WS_ROOT, sid)
            if not os.path.isdir(ws):
                continue
            for dp, _, fns in os.walk(ws):
                for fn in fns:
                    if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".mp4",
                                            ".mp3", ".wav", ".zip")):
                        p = os.path.join(dp, fn)
                        items.append({
                            "session": sid,
                            "path": os.path.relpath(p, ws).replace("\\", "/"),
                            "bytes": os.path.getsize(p),
                            "mtime": os.path.getmtime(p),
                        })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return {"items": items[:200]}
