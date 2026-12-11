"""API capability probe: basic chat, streaming, tool-calls.
Set VIDEOAGENT_API_KEY first. Does not contain any secrets."""
import json, os, httpx, time

KEY = os.environ.get("VIDEOAGENT_API_KEY", "YOUR_KEY_HERE")
BASE = os.environ.get("VIDEOAGENT_BASE_URL", "https://integrate.api.nvidia.com/v1")
MODEL = os.environ.get("VIDEOAGENT_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
H = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}

print("=== 1. BASIC CHAT ===")
t0 = time.time()
r = httpx.post(f"{BASE}/chat/completions", headers=H, timeout=120, json={
    "model": MODEL, "max_tokens": 2000,
    "messages": [{"role": "user", "content": "Reply with exactly: HELLO AGENT"}]})
d = r.json()
msg = d.get("choices", [{}])[0].get("message", {})
print(f"latency {time.time()-t0:.1f}s status {r.status_code}")
print("content:", repr(msg.get("content"))[:200])
rc = msg.get("reasoning_content") or msg.get("thinking")
print("thinking:", repr(rc)[:150] if rc else "NONE")
print("usage:", d.get("usage"))
print("msg keys:", sorted(msg.keys()))

print("=== 2. STREAMING ===")
t0 = time.time()
chunks, thinking_chunks, kinds = 0, 0, set()
with httpx.stream("POST", f"{BASE}/chat/completions", headers=H, timeout=120, json={
    "model": MODEL, "max_tokens": 2000, "stream": True,
    "messages": [{"role": "user", "content": "Count 1 to 5, one per line."}]}) as resp:
    for line in resp.iter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            try:
                delta = json.loads(line[6:]).get("choices", [{}])[0].get("delta", {})
            except Exception:
                continue
            for k in delta:
                kinds.add(k)
            if delta.get("content"):
                chunks += 1
            if delta.get("reasoning_content") or delta.get("thinking"):
                thinking_chunks += 1
print(f"latency {time.time()-t0:.1f}s content_chunks={chunks} thinking_chunks={thinking_chunks} delta_keys={sorted(kinds)}")

print("=== 3. TOOL CALLS ===")
tools = [{"type": "function", "function": {
    "name": "generate_image", "description": "Generate an image from a text prompt",
    "parameters": {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}}}]
t0 = time.time()
r = httpx.post(f"{BASE}/chat/completions", headers=H, timeout=120, json={
    "model": MODEL, "max_tokens": 2000, "tools": tools,
    "messages": [{"role": "user", "content": "Generate an image of a cartoon hippo"}]})
d = r.json()
msg = d.get("choices", [{}])[0].get("message", {})
print(f"latency {time.time()-t0:.1f}s status {r.status_code}")
print("tool_calls:", json.dumps(msg.get("tool_calls"))[:300] if msg.get("tool_calls") else "NONE")
if r.status_code != 200:
    print("error body:", r.text[:300])
