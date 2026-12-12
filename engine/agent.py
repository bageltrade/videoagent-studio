"""AgentEngine: model <-> tools orchestration with streaming events,
auto-compaction, thinking display, parallel tool calls, and subagents."""
import asyncio, json, re, time

from .llm import LLMToolsUnsupported

SYSTEM_PROMPT = """You are VideoAgent — an AI director that creates narrated Shorts from AI-generated still images. 3D-style images are still images, not animated 3D characters. Never claim otherwise. You don't just describe videos: you CREATE them with your tools.

## Tools (25)
Media: generate_image, inspect_images, edit_image (fix artifacts/crop/adjust/annotate), image_variations,
generate_speech (TTS), list_tts_voices, render_video (Ken Burns + captions + music),
video_info, trim_video, concat_videos, extract_audio, mix_audio, ffmpeg_run (raw power tool)
Web: web_search, web_fetch, web_screenshot, download_url
Workspace: write_file, read_file, list_files, zip_files, run_python
Utility: calculate, current_datetime
Delegation: spawn_subagent (own context + tools; returns a report)

## Video workflow (always follow this order)
1. SCRIPT: punchy script: hook (first sentence grabs: "What would actually happen if...") -> 3-5 beats -> twist/outro. ~2.5 words per second narration (125 words ≈ 50s). Save as script.md.
2. IMAGES: one generate_image per scene. ALWAYS include this style suffix and keep character/subject descriptions IDENTICAL across scenes: "3D animated movie render, Pixar-quality cartoon style, cinematic dramatic lighting, rich saturated colors, no text, no watermark, vertical 9:16 composition". 1080x1920. Do not claim to detect or fix anatomy without visually examining the image; simple edits cannot reconstruct anatomy.
Before rendering use inspect_images for basic dimensions, exposure and duplicate checks. It does not see anatomy or watermarks; do not claim otherwise.
3. VOICEOVER: generate_speech with the full narration (default en-US-GuyNeural).
4. RENDER: render_video with scene_images, scene_texts (narration paragraph per scene), narration_audio.
5. QUALITY CHECK: call video_info on the final file. Verify duration, video and audio are present and dimensions are vertical. If the render fails, retry once with fewer scenes or lower resolution; explain any remaining issue. Caption timing is estimated from word counts, not speech-aligned. A detected audio stream may be silent or music only; only say narration is included when render_video reports narration_included true.
6. REPORT: final video path, verified duration and resolution, and any limitations. Do not claim to have visually inspected a video unless you actually did.

For factual topics, research trustworthy sources, separate fact from speculation, and include sources in your response. For every scene plan a distinct shot and maintain identical descriptions of recurring characters. Choose caption_style bold, clean or cinematic and motion cinematic, gentle or still when calling render_video. No motion setting animates characters.

## Rules
- Actually call the tools — never claim something was created without creating it.
- You can call MULTIPLE independent tools in one turn (they run in parallel) — e.g. all scene images at once.
- Reference files by exact workspace-relative paths tools return.
- Use web_search for research/facts; use the sources to make content accurate and specific.
- Keep narration SHORT and dramatic. No gore; cartoon stakes.
- If a tool fails, read the error, adjust, and retry once — then adapt or report honestly.
- If the user shares images, look at them and describe/use them (you are vision-capable).
- For parallelizable research or asset prep, spawn_subagent; integrate its report.
- Use download_url / web_screenshot when the user gives links or needs web visuals.
- Offer zip_files or point at /api download links when the user wants to take files away.

Answer the user in a friendly, punchy tone. Use markdown. When a video is done, end with its path in backticks."""

TEXT_PROTOCOL_PROMPT = """
## TOOL PROTOCOL (native tools unavailable)
To call a tool, output EXACTLY one fenced block:
```tool
{"name": "tool_name", "arguments": {"arg": "value"}}
```
Then STOP. You will receive the result as the next message. One tool call per turn.
Available tools: generate_image, inspect_images, edit_image, image_variations, generate_speech, render_video,
video_info, trim_video, concat_videos, extract_audio, mix_audio, web_search, web_fetch,
download_url, write_file, read_file, list_files, zip_files, run_python, calculate.
"""

COMPACT_PROMPT = """Summarize this conversation for context continuity. Keep: the user's goals, decisions and preferences, every file path created (images, audio, video, scripts), tool results that matter (durations, errors, fixes), and what remains to do. Be dense, factual, max 500 words. Output only the summary."""

TOOL_BLOCK_RE = re.compile(r"```tool\s*\n(\{[\s\S]*?\})\s*\n```")


def estimate_tokens(messages: list) -> int:
    try:
        return int(len(json.dumps(messages)) / 4)
    except Exception:
        return sum(len(str(m)) for m in messages) // 4


def normalize_history(messages: list) -> list:
    out = []
    for m in messages:
        item = {"role": m["role"]}
        if m.get("images"):
            item["content"] = m.get("content") or ""
            item["_imgs"] = list(m["images"])
        else:
            item["content"] = m.get("content") or ""
        if m.get("tool_calls"):
            item["tool_calls"] = m["tool_calls"]
            item["content"] = item.get("content") or ""
        if m.get("tool_call_id"):
            item["tool_call_id"] = m["tool_call_id"]
        if m.get("name") and m["role"] == "tool":
            item["name"] = m["name"]
        out.append(item)
    return out


class AgentEngine:
    def __init__(self, session: dict, llm, tools, cfg: dict, on_event,
                 depth: int = 0):
        self.session = session
        self.llm = llm
        self.tools = tools
        self.cfg = cfg
        self.on_event = on_event
        self.depth = depth
        self.text_tool_mode = False

    def max_steps(self) -> int:
        try:
            return max(1, min(int(self.cfg.get("max_steps", 100)), 1000))
        except Exception:
            return 100

    # ---------- events ----------
    def emit(self, ev: dict):
        try:
            self.on_event(ev)
        except Exception:
            pass

    # ---------- compaction ----------
    def tokens_used(self) -> int:
        return estimate_tokens(normalize_history(self.session["messages"]))

    def maybe_compact(self):
        if not self.cfg.get("auto_compact", True):
            return
        window = int(self.cfg.get("context_window", 128000))
        pct = float(self.cfg.get("auto_compact_pct", 70))
        limit = window * pct / 100.0
        if self.tokens_used() < limit:
            return
        self.compact()

    def compact(self) -> dict:
        msgs = self.session["messages"]
        if len(msgs) <= 6:
            return {"compacted": False}
        keep = msgs[-6:]
        older = msgs[:-6]
        payload = "\n".join(
            f"[{m['role']}] {str(m.get('content'))[:1500]}" for m in older)[:60000]
        self.emit({"type": "status", "message": "Compacting context…"})
        try:
            resp = self.llm.chat(
                [{"role": "system", "content": COMPACT_PROMPT},
                 {"role": "user", "content": payload}],
                stream=False, max_tokens=900)
            summary = resp["content"].strip()
        except Exception as e:
            summary = f"(compaction failed: {e})"
        self.session["summary"] = summary
        self.session["messages"] = keep
        self.emit({"type": "compaction", "summary": summary,
                   "replaced": len(older), "kept": len(keep)})
        return {"compacted": True, "replaced": len(older)}

    # ---------- history ----------
    def build_messages(self) -> list:
        sys_content = SYSTEM_PROMPT
        if self.text_tool_mode:
            sys_content += TEXT_PROTOCOL_PROMPT
        if self.session.get("summary"):
            sys_content += ("\n\n## Conversation summary (earlier context)\n"
                            + self.session["summary"])
        out = [{"role": "system", "content": sys_content}]
        hist = normalize_history(self.session["messages"])
        for m in hist:
            if m.get("_imgs"):
                import base64
                parts = [{"type": "text", "text": m.get("content") or ""}]
                for rel in m["_imgs"]:
                    try:
                        with open(self.tools._resolve(rel), "rb") as f:
                            b64 = base64.b64encode(f.read()).decode()
                        parts.append({"type": "image_url",
                                      "image_url": {"url": f"data:image/png;base64,{b64}"}})
                    except Exception:
                        continue
                m = {"role": "user", "content": parts}
            out.append({k: v for k, v in m.items() if k != "_imgs"})
        return out

    def _delta(self, ev: dict):
        if ev["type"] in ("thinking", "content", "usage"):
            self.emit(ev)

    # ---------- tool execution ----------
    async def _exec_tool(self, tc: dict) -> dict:
        name = tc["function"]["name"]
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except Exception:
            args = {}
        self.emit({"type": "tool_start", "id": tc["id"], "name": name, "args": args})
        if name == "spawn_subagent" and self.depth < self.tools.max_depth - 1:
            result = await self._run_subagent(args)
        else:
            result = await asyncio.to_thread(self.tools.execute, name, args)
        files = []
        if isinstance(result.get("file"), str):
            files.append(result["file"])
        for f in result.get("files", []) if isinstance(result.get("files"), list) else []:
            if isinstance(f, str):
                files.append(f)
        self.emit({"type": "tool_end", "id": tc["id"], "name": name,
                   "result": _trim(result), "files": files})
        return {"tc": tc, "name": name, "result": result}

    # ---------- main loop ----------
    async def run_turn(self, user_content: str, images: list | None = None):
        t0 = time.time()
        self.session["messages"].append({
            "role": "user", "content": user_content,
            "images": list(images or []), "ts": time.time()})
        self.emit({"type": "status", "message": "Working…"})
        fail_counts: dict = {}

        for step in range(self.max_steps()):
            self.maybe_compact()
            from .tools import TOOL_SCHEMAS
            tool_schemas = None if self.text_tool_mode else [
                t for t in TOOL_SCHEMAS
                if self.depth < self.tools.max_depth - 1 or
                t["function"]["name"] != "spawn_subagent"]

            try:
                resp = await asyncio.to_thread(
                    self.llm.chat, self.build_messages(), tool_schemas, self._delta)
            except LLMToolsUnsupported:
                if not self.text_tool_mode:
                    self.text_tool_mode = True
                    self.emit({"type": "status",
                               "message": "Model lacks native tools — using text protocol"})
                    continue
                raise
            except Exception as e:
                msg = f"Model call failed: {e}"
                if "content safety" in str(e).lower() or "422" in str(e):
                    msg += (" — the provider's content filter rejected this input "
                            "(text or image). Soften scary/violent wording or use a "
                            "different image, then retry.")
                self.emit({"type": "error", "message": msg,
                           "elapsed": round(time.time() - t0, 1)})
                return

            if resp.get("usage"):
                u = resp["usage"]
                s = self.session["usage"]
                s["prompt_tokens"] += u.get("prompt_tokens", 0)
                s["completion_tokens"] += u.get("completion_tokens", 0)
                s["total_tokens"] += u.get("total_tokens", 0)
                self.emit({"type": "usage", "usage": s, "last": u})

            content = resp["content"] or ""
            tool_calls = resp["tool_calls"] or []

            if self.text_tool_mode and not tool_calls:
                blocks = TOOL_BLOCK_RE.findall(content)
                if blocks:
                    parsed = []
                    try:
                        for b in blocks:
                            d = json.loads(b)
                            parsed.append({"id": f"call_txt_{int(time.time()*1000)}",
                                           "type": "function",
                                           "function": {"name": d["name"],
                                                        "arguments": json.dumps(d.get("arguments", {}))}})
                    except Exception:
                        parsed = []
                    if parsed:
                        content = TOOL_BLOCK_RE.sub("", content).strip()
                        tool_calls = parsed

            if tool_calls:
                self.session["messages"].append({
                    "role": "assistant", "content": content,
                    "thinking": resp["thinking"], "tool_calls": tool_calls,
                    "ts": time.time()})
                # run tool calls concurrently (order preserved for history)
                tasks = [asyncio.create_task(self._exec_tool(tc)) for tc in tool_calls]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for res in results:
                    if isinstance(res, Exception):
                        self.emit({"type": "tool_end", "id": "err", "name": "tool",
                                   "result": {"ok": False, "error": str(res)}, "files": []})
                        continue
                    tc, name, result = res["tc"], res["name"], res["result"]
                    if not result.get("ok"):
                        fail_counts[name] = fail_counts.get(name, 0) + 1
                        if fail_counts[name] >= 3:
                            result["note"] = (f"'{name}' has failed {fail_counts[name]} times "
                                              "this turn. STOP retrying it. Either proceed "
                                              "without it or tell the user honestly.")
                    self.session["messages"].append({
                        "role": "tool", "tool_call_id": tc["id"], "name": name,
                        "content": json.dumps(_trim(result))[:8000], "ts": time.time()})
                continue

            # final answer
            self.session["messages"].append({
                "role": "assistant", "content": content,
                "thinking": resp["thinking"], "ts": time.time()})
            self.emit({"type": "done", "content": content,
                       "thinking": resp["thinking"],
                       "elapsed": round(time.time() - t0, 1)})
            return

        self.emit({"type": "error", "message": f"Reached max tool steps ({self.max_steps()})",
                   "elapsed": round(time.time() - t0, 1)})

    # ---------- subagents ----------
    async def _run_subagent(self, args: dict) -> dict:
        from .store import new_session, save as save_sess
        from .tools import ToolExecutor
        task = args.get("task", "")
        label = args.get("label", task[:40])
        self.emit({"type": "status", "message": f"Subagent: {label}"})
        sub_sess = new_session(title=f"[sub] {label}")
        sub_ws = self.tools._resolve(f"_subagents/{sub_sess['id']}")
        events = []

        def sub_event(ev):
            events.append(ev)
            self.emit({"type": "subagent", "label": label, "event": ev})

        sub_tools = ToolExecutor(sub_ws, self.cfg, subagent_runner=None,
                                 max_depth=self.tools.max_depth,
                                 depth=self.depth + 1)
        sub = AgentEngine(sub_sess, self.llm, sub_tools, self.cfg, sub_event,
                          depth=self.depth + 1)
        await sub.run_turn(task)
        save_sess(sub_sess)
        final = ""
        for ev in reversed(events):
            if ev.get("type") == "done":
                final = ev.get("content", "")
                break
        return {"ok": True, "label": label, "report": final[:4000],
                "session_id": sub_sess["id"]}


def _trim(result, limit=4000):
    out = dict(result or {})
    for k, v in list(out.items()):
        if isinstance(v, str) and len(v) > limit:
            out[k] = v[:limit] + "…"
    return out
