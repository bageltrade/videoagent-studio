import json, httpx, time, re

S = "http://127.0.0.1:8000"
c = httpx.Client(timeout=1800)

sid = c.post(f"{S}/api/sessions", json={"title": "E2E: black hole short"}).json()["id"]
print("session:", sid)

TASK = ("Create a complete 20-second vertical YouTube Short about what would actually "
        "happen if you fell into a black hole. 3 scenes. Full workflow: save script.md, "
        "generate 3 scene images (3D animated movie render style, consistent look), "
        "generate the narration voiceover, then render_video with captions and music. "
        "Report the final video path when done.")

t0 = time.time()
events = []
think_buf, content_buf = "", ""
tool_rows = []

def flush(kind, buf):
    if buf.strip():
        print(f"\n----- {kind} -----\n{buf.strip()[:1500]}\n")

with c.stream("POST", f"{S}/api/sessions/{sid}/chat", json={"message": TASK}) as r:
    for line in r.iter_lines():
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:])
        except Exception:
            continue
        events.append(ev)
        t = ev.get("type")
        if t == "thinking":
            think_buf += ev.get("delta", "")
        elif t == "content":
            content_buf += ev.get("delta", "")
        elif t == "tool_start":
            print(f"[{time.time()-t0:6.1f}s] TOOL ▶ {ev['name']}  {json.dumps(ev.get('args'))[:110]}")
            tool_rows.append((ev["name"], "▶", json.dumps(ev.get('args'))[:110]))
        elif t == "tool_end":
            ok = ev.get("result", {}).get("ok")
            files = ev.get("files", [])
            print(f"[{time.time()-t0:6.1f}s] TOOL {'✓' if ok else '✗'} {ev['name']}  files={files}  {str(ev.get('result'))[:120]}")
            tool_rows.append((ev["name"], "✓" if ok else "✗", str(ev.get("result"))[:150]))
        elif t == "usage":
            u = ev.get("last", {})
            print(f"[{time.time()-t0:6.1f}s] tokens +{u.get('total_tokens', 0)}")
        elif t == "error":
            print(f"[{time.time()-t0:6.1f}s] ERROR {ev.get('message')}")
        elif t == "done":
            print(f"[{time.time()-t0:6.1f}s] DONE in {ev.get('elapsed')}s")

flush("THINKING (final excerpt)", think_buf[-2000:])
flush("FINAL ANSWER", content_buf)
print("total wall time:", round(time.time()-t0, 1), "s")

with open("video-agent/tests/e2e_transcript.json", "w") as f:
    json.dump({"session": sid, "events": events}, f, indent=1)
print("transcript saved -> video-agent/tests/e2e_transcript.json")

# verify artifacts
import os
ws = f"video-agent/data/workspaces/{sid}"
for dp, _, fns in os.walk(ws):
    for fn in sorted(fns):
        p = os.path.join(dp, fn)
        print(f"  artifact: {os.path.relpath(p, ws)}  ({os.path.getsize(p)//1024} KB)")
