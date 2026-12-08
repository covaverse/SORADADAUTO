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


def _num(lo, hi, integer=True):
    def f(v):
        if isinstance(v, bool):
            raise ValueError
        x = int(v) if integer else float(v)
        if not lo <= x <= hi:
            raise ValueError
        return x
    return f


def _choice(*ok):
    def f(v):
        if v not in ok:
            raise ValueError
        return v
    return f


def _bool(v):
    if not isinstance(v, bool):
        raise ValueError
    return v


def _look(kind, *extra):
    def f(v):
        if v in extra:
            return v
        from . import looks
        if looks.load(v).get("kind") != kind:
            raise ValueError
        return v
    return f


# what each setting may hold; a change that does not fit is left out (the old value stays)
CHECK = {
    "ui": _choice("studio", "classic"),
    "theme": _choice("light", "dark"),
    "product_look": _look("product", "classic"),
    "drama_look": _look("drama", "auto"),
    "quota": {"drama_daily_shots": _num(0, 200), "product_reserve": _num(0, 200),
              "drama_only_when_idle": _bool, "max_retakes": _num(0, 10)},
    "music": {"enabled": _bool, "gain_db": _num(-40, -6, integer=False)},
    "max_mb": _num(10, 49),
}


def checked(changes, check=CHECK):
    """Only the changes that are known settings with allowed values."""
    out = {}
    for k, v in (changes or {}).items():
        rule = check.get(k)
        if rule is None:
            continue
        if isinstance(rule, dict):
            if isinstance(v, dict):
                sub = checked(v, rule)
                if sub:
                    out[k] = sub
            continue
        try:
            out[k] = rule(v)
        except (TypeError, ValueError, KeyError, OSError):
            continue
    return out


def save(changes):
    """Merge changes into the saved settings (only known keys with allowed values)."""
    changes = checked(changes)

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
