"""HTTP routes of the studio (all under /api/studio/, plus the UI at /studio and the old page at /classic)."""
import os

from flask import Blueprint, abort, jsonify, request, send_from_directory

from . import APP_DIR, CTX, HERE, lane, quota, settings

bp = Blueprint("studio", __name__)
UI = os.path.join(HERE, "ui")


def studio_page():
    if os.path.exists(os.path.join(UI, "index.html")):
        r = send_from_directory(UI, "index.html")
        r.headers["Cache-Control"] = "no-cache"
        return r
    return send_from_directory(APP_DIR, "index.html")


@bp.get("/studio")
def studio_index():
    return studio_page()


@bp.get("/studio/<path:name>")
def studio_static(name):
    if ".." in name.replace("\\", "/").split("/"):
        abort(400)
    r = send_from_directory(UI, name)
    r.headers["Cache-Control"] = "no-cache"
    return r


@bp.get("/classic")
def classic():
    return send_from_directory(APP_DIR, "index.html")


@bp.get("/api/studio/status")
def status():
    from . import wraps
    running = [{k: t.get(k) for k in ("id", "kind", "status", "error")} | {"log": list(t.get("log") or [])[-3:]}
               for t in list(lane.tasks().values()) if t.get("lane") == "studio" and t["status"] in ("queued", "running")]
    return jsonify({"on": CTX["on"], "problems": CTX["problems"], "wrappers": wraps.INSTALLED,
                    "settings": settings.load(), "quota": quota.today(), "lane": running})


@bp.get("/api/studio/settings")
def settings_get():
    return jsonify(settings.load())


@bp.post("/api/studio/settings")
def settings_set():
    return jsonify(settings.save(request.get_json(force=True) or {}))


@bp.get("/api/studio/quota")
def quota_get():
    ok, why = quota.drama_allowed()
    return jsonify({**quota.today(), "drama_ok": ok, "drama_why": why})


@bp.get("/api/studio/task/<tid>")
def task_get(tid):
    t = lane.tasks().get(tid)
    if not t:
        abort(404)
    return jsonify({k: (list(v) if k == "log" else v) for k, v in t.items() if k != "args"} | {"args": t["args"]})


@bp.post("/api/studio/task/<tid>/cancel")
def task_cancel(tid):
    return {"ok": lane.cancel(tid)}


def register(app):
    import importlib
    # modules that add their own routes to bp (each optional: a missing or broken one only loses its pages)
    for m in ("studio.library.api", "studio.looks_api", "studio.series_api", "studio.pages_api"):
        try:
            importlib.import_module(m)
        except ModuleNotFoundError as e:
            if e.name != m and not m.startswith(e.name or "~"):
                print(f"studio: {m} not loaded: {e}")
        except Exception as e:
            print(f"studio: {m} not loaded: {e}")
    app.register_blueprint(bp)
