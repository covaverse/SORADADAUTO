"""SORADADAUTO Studio: edit styles ("looks"), the new editor, story engine v2, the library and the new UI.

app.py calls setup(app, globals()) from one guarded line. The old code never imports this package, so if it is
missing or setup() fails the app runs exactly as before. AC_STUDIO=0 turns it off.

Data the studio keeps lives in studio/data (settings, variants, quota ledger) and studio/cache (rendered cards,
sound effects, music beds, thumbnails, per-shot renders). Neither is in git; the cache is safe to delete."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data")
CACHE = os.path.join(HERE, "cache")
FONTS = os.path.join(APP_DIR, "fonts")
CTX = {"g": None, "app": None, "problems": [], "on": False}


def g(name, default=None):
    """A name from app.py's globals (tasks, q, _note, job_dir, ...); default when studio runs without the app."""
    return (CTX["g"] or {}).get(name, default)


def note(msg, tid=None, kind="studio"):
    """A line in the web activity feed (and logs/activity-*.log), or stdout when running outside the app."""
    fn = g("_note")
    if fn:
        fn(kind, msg, tid)
    else:
        print(f"[{kind}] {msg}")


def setup(app, globs):
    if os.environ.get("AC_STUDIO") == "0":
        print("studio: off (AC_STUDIO=0)")
        return
    for d in (DATA, CACHE):
        os.makedirs(d, exist_ok=True)
    CTX.update(g=globs, app=app)
    from . import contract
    CTX["problems"] = contract.check(globs, app)
    for p in CTX["problems"]:
        print("studio contract:", p)
    kinds = globs.get("KIND_TH")
    if isinstance(kinds, dict):
        kinds.update({"studio": "สตูดิโอ", "restyle": "เปลี่ยนลุคคลิป", "recut": "ตัดต่อใหม่",
                      "thumbs": "ทำรูปย่อ", "lookprev": "ตัวอย่างลุค"})
    from . import lane, routes, wraps
    lane.start()
    routes.register(app)
    try:  # batches made with a look get their clips restyled as they finish
        from .product import restyle
        restyle.start_watcher()
    except Exception as e:
        print("studio: restyle watcher not started:", e)
    wraps.install()
    try:  # story engine v2: resume drama episodes cut off by a restart, and paused ones once quota allows
        from .story import engine
        engine.start_ticker()
    except Exception as e:
        print("studio: story ticker not started:", e)
    CTX["on"] = True
    print("studio: on" + (f" ({len(CTX['problems'])} contract warnings)" if CTX["problems"] else ""), flush=True)
