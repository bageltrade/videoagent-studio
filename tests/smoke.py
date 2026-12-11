"""Smoke test: health, config, test-connection, streamed chat with tools.
Set VIDEOAGENT_API_KEY first. Does not contain any secrets."""
import json, os, httpx, time

S = os.environ.get("VIDEOAGENT_URL", "http://127.0.0.1:8000")
KEY = os.environ.get("VIDEOAGENT_API_KEY", "YOUR_KEY_HERE")
BASE_URL = os.environ.get("VIDEOAGENT_BASE_URL", "https://integrate.api.nvidia.com/v1")
MODEL = os.environ.get("VIDEOAGENT_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
c = httpx.Client(timeout=600)

print("=== 1. HEALTH ===")
print(c.get(f"{S}/api/health").json())

print("=== 2. SAVE CONFIG ===")
r = c.post(f"{S}/api/config", json={"base_url": BASE_URL, "api_key": KEY, "model": MODEL})
print(r.json())

print("=== 3. TEST CONNECTION ===")
r = c.post(f"{S}/api/test-connection", json={"base_url": BASE_URL, "api_key": KEY, "model": MODEL})
d = r.json()
print({k: (v[:60] if isinstance(v, str) else v) for k, v in d.items() if k != "models"})
print("models available:", len(d.get("models", [])))

print("=== 4. STREAMED CHAT WITH TOOLS ===")
sid = c.post(f"{S}/api/sessions", json={"title": "Smoke test"}).json()["id"]
print("session:", sid)
t0 = time.time()
with c.stream("POST", f"{S}/api/sessions/{sid}/chat", json={
    "message": "Use generate_image to create ONE image of a tiny cartoon astronaut "
               "floating in space, then reply with one sentence."}) as r:
    for line in r.iter_lines():
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:])
        except Exception:
            continue
        tag = ev.get("type")
        extra = ""
        if tag in ("thinking", "content"):
            extra = ev.get("delta", "")[:50]
        elif tag == "tool_start":
            extra = f"{ev.get('name')}"
        elif tag == "tool_end":
            extra = f"{ev.get('name')} -> ok={ev.get('result', {}).get('ok')}"
        elif tag == "done":
            extra = ev.get("content", "")[:120]
        elif tag == "error":
            extra = ev.get("message", "")[:120]
        if extra:
            print(f"  [{tag}] {extra}")
print(f"turn took {time.time()-t0:.1f}s")
