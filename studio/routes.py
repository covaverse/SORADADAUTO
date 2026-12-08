"""HTTP routes of the studio (all under /api/studio/, plus the UI at /studio and the old page at /classic)."""
import os, re

from flask import Blueprint, abort, jsonify, request, send_from_directory

from . import APP_DIR, CTX, FONTS, HERE, lane, quota, settings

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


# Windows' registry can map .js to text/plain, which browsers refuse for modules: name the types ourselves
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".json": "application/json",
        ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".ttf": "font/ttf", ".woff2": "font/woff2"}
FONT_RE = re.compile(r"^[A-Za-z0-9-]{1,60}\.ttf$")


@bp.get("/studio/fonts/<name>")
def studio_font(name):
    if not FONT_RE.match(name) or not os.path.exists(os.path.join(FONTS, name)):
        abort(404)
    return send_from_directory(FONTS, name, mimetype="font/ttf", max_age=86400 * 30)


@bp.get("/studio/<path:name>")
def studio_static(name):
    if ".." in name.replace("\\", "/").split("/"):
        abort(400)
    r = send_from_directory(UI, name, mimetype=MIME.get(os.path.splitext(name)[1].lower()))
    r.headers["Cache-Control"] = "no-cache"
    return r


# the old page inside the studio (iframe): its own top bar, side menu, phone tabs and the guide popup are hidden,
# the studio's menu takes their place; everything else on the page works as before
EMBED_CSS = ("<style id=\"studio-embed\">header.top,nav.side,nav.tabs,#menuSheet,#gd,#gdv{display:none!important}"
             ".shell{grid-template-columns:minmax(0,1fr)!important;background:none!important}:root{--top-h:0px}"
             ":root,[data-theme]{--acc:#e0245e!important;--acc-btn:#c81d52!important}"
             "body{padding-bottom:0!important}</style>")


@bp.get("/classic")
def classic():
    if request.args.get("embed") != "1":
        return send_from_directory(APP_DIR, "index.html")
    with open(os.path.join(APP_DIR, "index.html"), encoding="utf-8") as f:
        page = f.read()
    page = page.replace("<head>", "<head>" + EMBED_CSS, 1)
    return page, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-cache"}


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
    for m in ("studio.library.api", "studio.looks_api", "studio.product_api", "studio.series_api", "studio.pages_api"):
        try:
            importlib.import_module(m)
        except ModuleNotFoundError as e:
            if e.name != m and not m.startswith(e.name or "~"):
                print(f"studio: {m} not loaded: {e}")
        except Exception as e:
            print(f"studio: {m} not loaded: {e}")
    app.register_blueprint(bp)
