"""Product looks over HTTP: Remix a finished clip in a look, choose which version gets posted, see/serve the
variants, and Clone a clip's recipe onto other stock products. Ids come from the URL and are checked against
the batch; no file path is ever taken from the browser."""
import os, re

from flask import abort, jsonify, request, send_file

from . import lane, looks
from .product import clone as clone_mod, restyle
from .routes import bp

BID_RE = re.compile(r"^\d{8}-\d{6}$")
NAME_RE = re.compile(r"^(product_[a-z_]{2,40})(?:_([BC]))?$")


def _item_or_404(bid, idx):
    if not BID_RE.match(bid or ""):
        abort(404)
    try:
        return restyle.item(bid, int(idx))
    except (ValueError, OSError, KeyError, IndexError):
        abort(404)


def _product_look_or_400(lid):
    try:
        lk = looks.load(lid)
    except (KeyError, ValueError, OSError):
        abort(400)
    if lk.get("kind") != "product":
        abort(400)
    return lid


@bp.get("/api/studio/product/<bid>/<int:idx>/variants")
def product_variants(bid, idx):
    b, it, jd = _item_or_404(bid, idx)
    rec = restyle.record(bid, idx)
    ok, why = restyle.can_swap(bid, idx)
    busy = [{"id": t["id"], "look": t["args"].get("look"), "status": t["status"], "log": list(t.get("log") or [])[-2:]}
            for t in list(lane.tasks().values())
            if t.get("lane") == "studio" and t["kind"] == "restyle" and t["args"].get("bid") == bid
            and int(t["args"].get("idx", -1)) == idx and t["status"] in ("queued", "running")]
    return jsonify({"bid": bid, "idx": idx, "title": it.get("title", ""), "job": it.get("job"),
                    "active": rec.get("active", "classic"), "variants": rec.get("variants") or {},
                    "can_swap": ok, "why": why, "running": busy, "headlines": restyle.headlines_of(it)})


@bp.post("/api/studio/product/<bid>/<int:idx>/restyle")
def product_restyle(bid, idx):
    _item_or_404(bid, idx)
    a = request.get_json(force=True, silent=True) or {}
    lid = _product_look_or_400(a.get("look") or "")
    tid = restyle.queue(bid, idx, lid, swap=bool(a.get("use")))
    return jsonify({"ok": True, "task": tid})


@bp.post("/api/studio/product/<bid>/<int:idx>/use")
def product_use(bid, idx):
    _item_or_404(bid, idx)
    a = request.get_json(force=True, silent=True) or {}
    lid = a.get("look") or ""
    if lid != "classic":
        _product_look_or_400(lid)
    ok, why = restyle.use(bid, idx, lid)
    return (jsonify({"ok": True}), 200) if ok else (jsonify({"ok": False, "error": why}), 409)


def _variant_file(bid, idx, name, kind):
    b, it, jd = _item_or_404(bid, idx)
    m = NAME_RE.match(name or "")
    if not m:
        abort(404)
    lid, h = m.group(1), m.group(2) or "A"
    var = ((restyle.record(bid, idx).get("variants") or {}).get(lid) or {}).get("files", {}).get(h)
    if not var or not var.get(kind):
        abort(404)
    p = os.path.normpath(os.path.join(jd, var[kind]))
    if not p.startswith(os.path.normpath(jd) + os.sep) or not os.path.isfile(p):
        abort(404)
    return p


@bp.get("/api/studio/product/<bid>/<int:idx>/classic.mp4")
def product_classic_mp4(bid, idx):
    """The clip as the batch made it (kept as <name>__classic.mp4 once a look has been swapped in)."""
    b, it, jd = _item_or_404(bid, idx)
    v = os.path.join(restyle.batches_dir(), bid, it["video"])
    stem, ext = os.path.splitext(v)
    p = stem + "__classic" + ext if os.path.isfile(stem + "__classic" + ext) else v
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, mimetype="video/mp4", conditional=True)


@bp.get("/api/studio/product/<bid>/<int:idx>/out/<name>.mp4")
def product_variant_mp4(bid, idx, name):
    return send_file(_variant_file(bid, idx, name, "file"), mimetype="video/mp4", conditional=True)


@bp.get("/api/studio/product/<bid>/<int:idx>/cover/<name>.jpg")
def product_variant_cover(bid, idx, name):
    return send_file(_variant_file(bid, idx, name, "cover"), mimetype="image/jpeg", conditional=True)


@bp.get("/api/studio/product/<bid>/<int:idx>/sheet/<name>.jpg")
def product_variant_sheet(bid, idx, name):
    p = _variant_file(bid, idx, name, "file")
    s = os.path.splitext(p)[0] + "_sheet.jpg"
    if not os.path.isfile(s):
        abort(404)
    return send_file(s, mimetype="image/jpeg", conditional=True)


@bp.post("/api/studio/product/batch-look")
def product_batch_look():
    """The look a just-created batch should get: its clips are restyled and swapped in as they finish."""
    a = request.get_json(force=True, silent=True) or {}
    bid, lid = str(a.get("batch") or ""), a.get("look") or ""
    if not BID_RE.match(bid) or not os.path.isfile(os.path.join(restyle.batches_dir(), bid, "batch.json")):
        abort(404)
    if lid != "classic":
        _product_look_or_400(lid)
    restyle.set_batch_look(bid, lid)
    return jsonify({"ok": True})


@bp.get("/api/studio/clone/<bid>/<int:idx>")
def clone_preview(bid, idx):
    b, it, jd = _item_or_404(bid, idx)
    try:
        settings, st, angle = clone_mod.plan(bid, idx)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    keep = ("seconds", "story", "hook", "hl_style", "tone", "voice", "voice_style", "model_id", "page_id", "look", "style")
    out = {"settings": {k: settings.get(k) for k in keep if k in settings}, "st": st, "angle": angle,
           "title": it.get("title") or "", "active_look": restyle.record(bid, idx).get("active") or "classic"}
    # readable names for the recipe card
    from .pages_api import _format_of, _labels
    styles, angles = _labels()
    fmt = _format_of(settings)
    out.update(format=fmt, format_label=styles.get(fmt, ""), angle_label=angles.get(angle, angle or ""))
    try:
        import library
        m = library.get("model", int(settings.get("model_id"))) if str(settings.get("model_id") or "").isdigit() else None
        out["model_name"] = (m or {}).get("name")
        p = library.get("page", int(settings.get("page_id"))) if str(settings.get("page_id") or "").isdigit() else None
        out["page_name"] = (p or {}).get("name")
    except Exception:
        out["model_name"] = out["page_name"] = None
    return jsonify(out)


@bp.post("/api/studio/clone/<bid>/<int:idx>")
def clone_start(bid, idx):
    _item_or_404(bid, idx)
    a = request.get_json(force=True, silent=True) or {}
    look = a.get("look") or None
    if look and look != "classic":
        _product_look_or_400(look)
    try:
        nb, tid = clone_mod.clone(bid, idx, a.get("ids") or [], look=look, start=a.get("start", True) is not False)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "batch": nb, "task": tid})
