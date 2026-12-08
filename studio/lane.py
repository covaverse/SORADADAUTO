"""The studio's own work lane: renders, restyles and thumbnails run here one at a time, so they never hold up the
meta.ai (clip), Facebook or Shopee lanes. Tasks are kept in app.tasks, so /api/task/<id> and /api/activity show
them like any other job. Without the app (tools, tests) a local dict stands in."""
import itertools, queue, threading, time, traceback, uuid

from . import g, note

HANDLERS = {}           # kind -> fn(args, log) -> result
_Q = queue.PriorityQueue()
_seq = itertools.count()
_local_tasks = {}
_started = threading.Event()


def handler(kind):
    def deco(fn):
        HANDLERS[kind] = fn
        return fn
    return deco


def tasks():
    t = g("tasks")
    return _local_tasks if t is None else t


def busy(kind=None, key=None):
    """The queued/running studio task with this kind (and key), if any."""
    for t in list(tasks().values()):
        if t.get("lane") == "studio" and t["status"] in ("queued", "running") and \
                (kind is None or t["kind"] == kind) and (key is None or t["args"].get("key") == key):
            return t
    return None


def submit(kind, args, priority=5, key=None):
    """Queue a studio task; returns its id. A task with the same kind+key already waiting is reused."""
    if key:
        old = busy(kind, key)
        if old:
            return old["id"]
    tid = uuid.uuid4().hex[:8]
    t = {"id": tid, "kind": kind, "args": {**args, "job": kind, "key": key}, "status": "queued", "log": [],
         "result": None, "error": None, "lane": "studio", "queued_at": time.time()}
    tasks()[tid] = t
    _Q.put((priority, next(_seq), tid))
    return tid


def cancel(tid):
    t = tasks().get(tid)
    if t and t.get("lane") == "studio" and t["status"] == "queued":
        t["status"] = "cancelled"
        return True
    return False


def run_now(kind, args, log=print):
    """Run a handler in this thread (tools and tests)."""
    return HANDLERS[kind](args, log)


def _worker():
    while True:
        _, _, tid = _Q.get()
        t = tasks().get(tid)
        if not t or t["status"] != "queued":
            continue
        t["status"], t["started"] = "running", time.time()
        feed = g("_Feed")
        if feed and not isinstance(t["log"], feed):
            t["log"] = feed(t, t["log"])
        note("เริ่ม", tid, t["kind"])
        try:
            fn = HANDLERS.get(t["kind"])
            if not fn:
                raise ValueError(f"ไม่รู้จักงาน {t['kind']}")
            t["result"] = fn(t["args"], t["log"].append)
            t["status"] = "done"
            note("เสร็จ ✓", tid, t["kind"])
        except Exception as e:
            traceback.print_exc()
            t["error"], t["status"] = str(e), "error"
            note(f"ผิดพลาด: {e}", tid, t["kind"])
        finally:
            t["ended"] = time.time()


def start():
    if _started.is_set():
        return
    _started.set()
    threading.Thread(target=_worker, daemon=True, name="lane-studio").start()
