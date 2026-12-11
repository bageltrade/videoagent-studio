"""Config store: OpenAI-compatible connection + engine settings."""
import json, os, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CONFIG_PATH = os.path.join(DATA, "config.json")
LOCK = threading.Lock()

DEFAULTS = {
    "base_url": "https://integrate.api.nvidia.com/v1",
    "api_key": "",
    "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "temperature": 0.7,
    "max_tokens": 4096,
    "streaming": True,
    "thinking_display": True,
    "context_window": 128000,
    "auto_compact_pct": 70,
    "auto_compact": True,
    "image_provider": "auto",          # auto | pollinations | openai
    "image_model": "flux",
    "tts_voice": "en-US-GuyNeural",
    "tts_rate": "+0%",
    "video_width": 1080,
    "video_height": 1920,
    "display_name": "Vicky",
    "theme": "light",
    "max_steps": 100,
}


def _ensure():
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(os.path.join(DATA, "sessions"), exist_ok=True)
    os.makedirs(os.path.join(DATA, "workspaces"), exist_ok=True)


def load() -> dict:
    _ensure()
    with LOCK:
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH) as f:
                    saved = json.load(f)
            except Exception:
                saved = {}
        else:
            saved = {}
    cfg = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    env_key = os.environ.get("VIDEOAGENT_API_KEY")
    if env_key and not cfg.get("api_key"):
        cfg["api_key"] = env_key
    return cfg


def save(patch: dict) -> dict:
    _ensure()
    cfg = load()
    for k, v in patch.items():
        if k in DEFAULTS and v is not None:
            cfg[k] = v
    with LOCK:
        with open(CONFIG_PATH, "w") as f:
            json.dump(cfg, f, indent=2)
    return cfg
