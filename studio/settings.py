"""Studio settings (studio/data/settings.json). Defaults keep today's behaviour: classic look, old UI at /."""
import json, os, threading

from . import DATA

PATH = os.path.join(DATA, "settings.json")
_lock = threading.Lock()

DEFAULTS = {
    "ui": "classic",               # what / serves: "studio" (new UI) or "classic" (index.html)
    "theme": "light",
    "product_look": "classic",     # look applied after a batch clip is made ("classic" = nothing extra)
    "drama_look": "auto",          # auto = the look named by the series' genre
    "quota": {
        "drama_daily_shots": 20,   # meta.ai video shots a day the drama may use
        "product_reserve": 12,     # shots a day kept for product clips
        "drama_only_when_idle": True,   # drama shots wait while a product batch is queued or running
        "max_retakes": 3,          # retakes of bad shots per episode
    },
    "music": {"enabled": True, "gain_db": -20},
    "max_mb": 44,                  # every studio render (and drama episode) fits under this for posting
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return _merge(DEFAULTS, json.load(f))
    except (OSError, ValueError):
        return _merge(DEFAULTS, {})


def get(key, default=None):
    cur = load()
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def save(changes):
    """Merge changes into the saved settings (only keys that exist in DEFAULTS)."""
    def clean(base, over):
        return {k: (clean(base[k], v) if isinstance(base[k], dict) and isinstance(v, dict) else v)
                for k, v in (over or {}).items() if k in base}
    with _lock:
        try:
            with open(PATH, encoding="utf-8") as f:
                cur = json.load(f)
        except (OSError, ValueError):
            cur = {}
        new = _merge(_merge(DEFAULTS, cur), clean(DEFAULTS, changes))
        os.makedirs(DATA, exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)
        return new
