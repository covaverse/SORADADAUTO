"""meta.ai usage ledger (studio/data/quota.json): video generations per day split into product / drama / face,
plus every prompt's length in characters and bytes. The drama policy (settings quota.*) reads it so drama shots
never eat the product clips' share; the Account page shows it.

meta.ai does not say how many videos a day it allows. When it answers "You reached your limit", the total used
that day is kept as the learned limit, and drama keeps `product_reserve` shots of that limit free for products."""
import datetime as dt, json, os, threading, time

from . import DATA, g, settings

PATH = os.path.join(DATA, "quota.json")
BLOCK_HOURS = 8           # after a limit message, no drama shots for this long
_lock = threading.Lock()
_T = threading.local()    # .face: inside drama.ensure_face; .batch: inside gen_videos


def _today():
    return dt.date.today().isoformat()


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"days": {}, "limit_est": None, "blocked_at": None}


def _save(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def _day(d, day=None):
    return d["days"].setdefault(day or _today(), {"product": 0, "drama": 0, "face": 0, "other": 0, "retry": 0,
                                                   "prompts": []})


def kind_now():
    """What the current meta.ai call is for, from the task running in the clip lane."""
    if getattr(_T, "face", False):
        return "face"
    run = (g("RUNNING") or {}).get("clip")
    k = run[0]["kind"] if run else None
    return "drama" if k == "drama" else "product" if k in ("batch", "video") else "other"


def record(n=1, prompt=None, kind=None, retry=False):
    kind = kind or kind_now()
    with _lock:
        d = _load()
        day = _day(d)
        day[kind] = day.get(kind, 0) + n
        if retry:
            day["retry"] += n
        if prompt is not None:
            day["prompts"].append({"t": round(time.time()), "kind": kind, "len": len(prompt),
                                   "bytes": len(prompt.encode("utf-8")), "head": prompt[:90]})
            day["prompts"] = day["prompts"][-300:]
        for old in sorted(d["days"])[:-45]:
            d["days"].pop(old, None)
        _save(d)


def hit_limit():
    """meta.ai said the daily video limit is reached: remember when, and learn the day's total as the limit."""
    with _lock:
        d = _load()
        day = _day(d)
        used = day["product"] + day["drama"] + day["face"] + day["other"]
        d["limit_est"] = max(d.get("limit_est") or 0, used) or None
        d["blocked_at"] = time.time()
        _save(d)


def today():
    d = _load()
    day = dict(_day(d))
    day.pop("prompts", None)
    day["used"] = day["product"] + day["drama"] + day["face"] + day["other"]
    day["limit_est"] = d.get("limit_est")
    b = d.get("blocked_at")
    day["blocked_until"] = (b + BLOCK_HOURS * 3600) if b and time.time() - b < BLOCK_HOURS * 3600 else None
    return day


def drama_allowed(need=1):
    """(ok, reason) for spending `need` more meta.ai shots on drama right now."""
    q = settings.get("quota") or {}
    t = today()
    if t["blocked_until"]:
        return False, "meta.ai แจ้งว่าโควตาวันนี้เต็ม รอรีเซ็ตก่อน"
    if t["drama"] + need > int(q.get("drama_daily_shots", 20)):
        return False, f"ละครใช้ครบ {q.get('drama_daily_shots', 20)} ช็อตของวันนี้แล้ว"
    if t["limit_est"]:
        reserve_left = max(0, int(q.get("product_reserve", 12)) - t["product"])
        if t["used"] + need + reserve_left > t["limit_est"]:
            return False, "เหลือโควตาไว้ให้คลิปสินค้า"
    if q.get("drama_only_when_idle", True):
        for x in list((g("tasks") or {}).values()):
            if x["kind"] == "batch" and x["status"] in ("queued", "running"):
                return False, "รอคลิปสินค้าทำเสร็จก่อน"
    return True, ""
