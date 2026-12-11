"""Multi-session persistence: JSON files under data/sessions/."""
import json, os, time, uuid, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESS_DIR = os.path.join(ROOT, "data", "sessions")
LOCK = threading.Lock()


def _path(sid: str) -> str:
    safe = "".join(c for c in sid if c.isalnum() or c in "-_")
    return os.path.join(SESS_DIR, f"{safe}.json")


def _now() -> float:
    return time.time()


def new_session(title: str = "New session") -> dict:
    s = {
        "id": uuid.uuid4().hex[:12],
        "title": title,
        "created_at": _now(),
        "updated_at": _now(),
        "summary": "",
        "messages": [],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
    save(s)
    return s


def save(s: dict) -> None:
    s["updated_at"] = _now()
    os.makedirs(SESS_DIR, exist_ok=True)
    with LOCK:
        with open(_path(s["id"]), "w") as f:
            json.dump(s, f, indent=1)


def get(sid: str) -> dict | None:
    p = _path(sid)
    if not os.path.exists(p):
        return None
    with LOCK:
        with open(p) as f:
            return json.load(f)


def delete(sid: str) -> bool:
    p = _path(sid)
    if os.path.exists(p):
        os.remove(p)
        return True
    return False


def list_sessions() -> list[dict]:
    os.makedirs(SESS_DIR, exist_ok=True)
    out = []
    for fn in os.listdir(SESS_DIR):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(SESS_DIR, fn)) as f:
                s = json.load(f)
            out.append({
                "id": s["id"],
                "title": s.get("title", "Untitled"),
                "created_at": s.get("created_at"),
                "updated_at": s.get("updated_at"),
                "messages": len(s.get("messages", [])),
                "tokens": s.get("usage", {}).get("total_tokens", 0),
            })
        except Exception:
            continue
    out.sort(key=lambda x: x.get("updated_at") or 0, reverse=True)
    return out
