"""Library routes: the paged index with chip counts, small covers, the media file and one item's details.
Items are addressed by id only (b.<batch>.<idx>, d.<job>, m.<model>, ...); paths never come from the browser."""
import os, re

from flask import abort, jsonify, request, send_file

from ..routes import bp
from . import index, thumbs

ID_RE = re.compile(r"^[bhdmcs]\.[A-Za-z0-9._-]{1,120}$")


def _int(v, d, lo, hi):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return d


@bp.get("/api/studio/library")
def library_list():
    a = request.args
    tab = a.get("tab") if a.get("tab") in ("works", "characters", "scenes", "hooks") else "works"
    f = a.get("f") if a.get("f") in ("all", "video", "image", "wait", "posted") else "all"
    sort = a.get("sort") if a.get("sort") in ("new", "old", "title") else "new"
    return jsonify(index.query(tab, f, (a.get("q") or "")[:80], sort, _int(a.get("offset"), 0, 0, 100000),
                               _int(a.get("limit"), 240, 0, 480)))


def _files_or_404(item_id):
    if not ID_RE.match(item_id or ""):
        abort(404)
    fs = index.files(item_id)
    if not fs:
        abort(404)
    return fs


@bp.get("/api/studio/library/thumb/<item_id>.jpg")
def library_thumb(item_id):
    fs = _files_or_404(item_id)
    p = thumbs.thumb(fs.get("cover")) or thumbs.thumb(fs.get("video"))
    if not p:
        abort(404)
    return send_file(p, mimetype="image/jpeg", conditional=True, max_age=3600)


@bp.get("/api/studio/library/media/<item_id>")
def library_media(item_id):
    fs = _files_or_404(item_id)
    v = fs.get("video")
    if not v or not os.path.isfile(v):
        abort(404)
    dl = request.args.get("download") == "1"
    return send_file(v, mimetype="video/mp4", conditional=True, as_attachment=dl,
                     download_name=os.path.basename(v) if dl else None)


@bp.get("/api/studio/library/cover/<item_id>.jpg")
def library_cover(item_id):
    fs = _files_or_404(item_id)
    c = fs.get("cover")
    if not c or not os.path.isfile(c):
        abort(404)
    return send_file(c, conditional=True)


@bp.get("/api/studio/library/item/<item_id>")
def library_item(item_id):
    _files_or_404(item_id)
    items, _ = index.snapshot()
    it = next((x for x in items if x["id"] == item_id), None)
    if not it:
        abort(404)
    out = {"item": dict(it, thumb=f"/api/studio/library/thumb/{item_id}.jpg",
                        media=f"/api/studio/library/media/{item_id}" if it["kind"] == "video" else None)}
    if it["src"] == "batch" and it["tab"] == "works":
        try:
            from ..product import restyle
            rec = restyle.record(it["bid"], it["idx"])
            ok, why = restyle.can_swap(it["bid"], it["idx"])
            out["variants"] = {"active": rec.get("active", "classic"), "made": sorted((rec.get("variants") or {}).keys()),
                               "can_swap": ok, "why": why}
        except Exception:
            out["variants"] = None
        try:
            import posts
            c = posts.db()
            out["posts"] = [{k: r[k] for k in ("id", "status", "when_at", "page", "page_id", "fb_url", "error")}
                            for r in c.execute("SELECT * FROM posts WHERE batch=? AND idx=? ORDER BY id", (it["bid"], it["idx"]))]
            c.close()
        except Exception:
            out["posts"] = []
    return jsonify(out)
