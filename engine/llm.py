"""OpenAI-compatible LLM client: streaming, tool-calls, thinking (reasoning_content),
usage accounting, connection testing, and graceful non-stream fallback."""
import json, time
import httpx


class LLMError(Exception):
    pass


class LLMToolsUnsupported(LLMError):
    """Endpoint/model rejected the `tools` parameter -> switch to text protocol."""


class LLMClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = cfg["base_url"].rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        }
        self._http = httpx.Client(timeout=httpx.Timeout(300, connect=20))

    # ---------- helpers ----------
    def _url(self, path: str) -> str:
        return f"{self.base}{path}"

    def _payload(self, messages, tools, temperature, max_tokens, stream):
        body = {
            "model": self.cfg["model"],
            "messages": messages,
            "temperature": self.cfg.get("temperature", 0.7) if temperature is None else temperature,
            "max_tokens": max_tokens or self.cfg.get("max_tokens", 4096),
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        return body

    # ---------- public API ----------
    def chat(self, messages, tools=None, on_delta=None, temperature=None,
             max_tokens=None, stream=None) -> dict:
        stream = self.cfg.get("streaming", True) if stream is None else stream
        out = {"content": "", "thinking": "", "tool_calls": [], "usage": None,
               "finish_reason": None}
        body = self._payload(messages, tools, temperature, max_tokens, stream)
        if stream:
            for attempt in range(2):
                try:
                    self._stream_chat(body, out, on_delta)
                    break
                except LLMToolsUnsupported:
                    raise
                except Exception as e:
                    if "content safety" in str(e).lower() and attempt == 0:
                        time.sleep(2.5)  # safety screening is flaky — retry once
                        continue
                    if attempt == 0:
                        body.pop("stream", None)
                        body.pop("stream_options", None)
                        self._plain_chat(body, out, on_delta)
                        break
                    raise
        else:
            try:
                self._plain_chat(body, out, on_delta)
            except Exception as e:
                if "content safety" in str(e).lower():
                    time.sleep(2.5)
                    self._plain_chat(body, out, on_delta)
                else:
                    raise
        return out

    def test_connection(self, base_url=None, api_key=None, model=None) -> dict:
        saved = (self.base, self.cfg.get("api_key"), self.cfg.get("model"))
        if base_url:
            self.base = base_url.rstrip("/")
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        if model:
            self.cfg["model"] = model
        result = {"ok": False, "latency_ms": 0, "models": [], "model_found": False, "error": ""}
        t0 = time.time()
        try:
            r = self._http.get(self._url("/models"), headers=self.headers)
            if r.status_code == 200:
                result["models"] = [m["id"] for m in r.json().get("data", [])]
                result["model_found"] = self.cfg["model"] in result["models"]
            elif r.status_code in (401, 403):
                result["error"] = f"Auth failed ({r.status_code}): {r.text[:200]}"
                return result
            r2 = self._http.post(
                self._url("/chat/completions"), headers=self.headers,
                json={"model": self.cfg["model"], "max_tokens": 8,
                      "messages": [{"role": "user", "content": "ping"}]})
            if r2.status_code == 200:
                result["ok"] = True
            else:
                result["error"] = f"Chat failed ({r2.status_code}): {r2.text[:300]}"
        except Exception as e:
            result["error"] = f"{type(e).__name__}: {e}"
        finally:
            result["latency_ms"] = int((time.time() - t0) * 1000)
            self.base, self.cfg["api_key"], self.cfg["model"] = saved
            self.headers["Authorization"] = f"Bearer {saved[1]}"
        return result

    def list_models(self) -> list[str]:
        r = self._http.get(self._url("/models"), headers=self.headers)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])]

    # ---------- internals ----------
    def _stream_chat(self, body, out, on_delta):
        slots = {}
        with self._http.stream("POST", self._url("/chat/completions"),
                               headers=self.headers, json=body) as resp:
            if resp.status_code == 400:
                raw = resp.read().decode(errors="replace")
                if "tools" in raw.lower() or "tool" in raw.lower():
                    raise LLMToolsUnsupported(raw[:300])
                raise LLMError(f"400: {raw[:300]}")
            if resp.status_code != 200:
                raw = resp.read().decode(errors="replace")
                raise LLMError(f"{resp.status_code}: {raw[:300]}")
            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except Exception:
                    continue
                if chunk.get("usage"):
                    out["usage"] = chunk["usage"]
                for ch in chunk.get("choices", []):
                    delta = ch.get("delta") or {}
                    if ch.get("finish_reason"):
                        out["finish_reason"] = ch["finish_reason"]
                    think = delta.get("reasoning_content") or delta.get("thinking")
                    if think:
                        out["thinking"] += think
                        if on_delta:
                            on_delta({"type": "thinking", "delta": think})
                    if delta.get("content"):
                        out["content"] += delta["content"]
                        if on_delta:
                            on_delta({"type": "content", "delta": delta["content"]})
                    for tc in delta.get("tool_calls") or []:
                        i = tc.get("index", 0)
                        slot = slots.setdefault(i, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
        out["tool_calls"] = [
            {"id": s["id"] or f"call_{i}", "type": "function",
             "function": {"name": s["name"], "arguments": s["arguments"]}}
            for i, s in enumerate(slots.values()) if s["name"]
        ]

    def _plain_chat(self, body, out, on_delta):
        r = self._http.post(self._url("/chat/completions"), headers=self.headers, json=body)
        if r.status_code != 200:
            raise LLMError(f"{r.status_code}: {r.text[:300]}")
        d = r.json()
        msg = d.get("choices", [{}])[0].get("message", {})
        out["content"] = msg.get("content") or ""
        out["thinking"] = msg.get("reasoning_content") or msg.get("thinking") or ""
        out["finish_reason"] = d.get("choices", [{}])[0].get("finish_reason")
        out["usage"] = d.get("usage")
        out["tool_calls"] = msg.get("tool_calls") or []
        if on_delta:
            if out["thinking"]:
                on_delta({"type": "thinking", "delta": out["thinking"]})
            if out["content"]:
                on_delta({"type": "content", "delta": out["content"]})
