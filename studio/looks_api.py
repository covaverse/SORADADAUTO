"""Looks and the drama recut ("Drama Remix"): list the looks, re-edit an episode in a look on the studio lane, and
serve what came out. Nothing here uses meta.ai quota or touches an episode's final.mp4."""
import json, os, re

from flask import abort, jsonify, request, send_file

from . import APP_DIR, g, lane, looks
from .routes import bp

JOB_RE = re.compile(r"^[A-Za-z0-9-]{1,80}$")


def job_dir(job):
    """The folder of a drama episode job, or None (only plain job ids; the folder must hold an episode.json)."""
    if not job or not JOB_RE.match(job):
        return None
    p = os.path.join(g("JOBS") or os.path.join(APP_DIR, "jobs"), job)
    return p if os.path.isfile(os.path.join(p, "episode.json")) else None


def _job_or_404(job):
    p = job_dir(job)
    if not p:
        abort(404)
    return p


def _look_or_400(lid, kind="drama"):
    try:
        lk = looks.load(lid)
    except (KeyError, ValueError, OSError):
        abort(400)
    if kind and lk.get("kind") != kind:
        abort(400)
    return lid


@lane.handler("recut")
def _recut(args, log):
    from .editkit import motion, render
    p = job_dir(args.get("jobid"))
    if not p:
        raise ValueError("ไม่พบตอนนี้")
    looks.load(args["look"])
    try:
        rep = render.render(p, args["look"], log=log, replan=bool(args.get("replan")))
    finally:
        motion.W.stop()  # the card browser is started again on the next render
    from . import previews
    previews.offer(args["look"], rep.get("path"), at=2.0, log=log)
    return {k: rep.get(k) for k in ("look", "size_mb", "dur", "lufs", "music_under_lu", "took", "fits")}


@bp.get("/api/studio/looks")
def looks_list():
    kind = request.args.get("kind") or None
    return jsonify({"looks": looks.all_looks(kind)})


@bp.get("/api/studio/looks/<lid>/preview.<ext>")
def look_preview(lid, ext):
    from . import previews
    if ext not in ("jpg", "mp4"):
        abort(404)
    _look_or_400(lid, kind=None)
    f = previews.paths(lid)[0 if ext == "jpg" else 1]
    if not os.path.exists(f):
        abort(404)
    return send_file(f, mimetype="image/jpeg" if ext == "jpg" else "video/mp4", conditional=True, max_age=300)


@bp.get("/api/studio/drama/<job>/edits")
def drama_edits(job):
    p = _job_or_404(job)
    out = os.path.join(p, "edit", "out")
    done = []
    for lk in looks.all_looks("drama"):
        rep = os.path.join(out, lk["id"] + ".json")
        if os.path.exists(rep) and os.path.exists(os.path.join(out, lk["id"] + ".mp4")):
            try:
                done.append(json.load(open(rep, encoding="utf-8")))
            except ValueError:
                pass
    shots = []
    try:
        an = json.load(open(os.path.join(p, "edit", "analysis.json"), encoding="utf-8"))
        ep = json.load(open(os.path.join(p, "episode.json"), encoding="utf-8"))
        for s in ep.get("shots") or []:
            a = an.get("shots", {}).get(re.sub(r"_from[\d.]+\.mp4$", ".mp4", s.get("clip") or "")) or {}
            shots.append({"n": s.get("n"), "who": s.get("who"), "beat": s.get("beat"), "line": s.get("line"),
                          "score": a.get("score"), "flags": a.get("flags"), "head": a.get("head"), "tail": a.get("tail")})
    except (OSError, ValueError):
        pass
    running = [{"id": t["id"], "look": t["args"].get("look"), "status": t["status"], "log": list(t.get("log") or [])[-2:]}
               for t in list(lane.tasks().values()) if t.get("lane") == "studio" and t["kind"] == "recut"
               and t["args"].get("jobid") == job and t["status"] in ("queued", "running")]
    return jsonify({"job": job, "looks": looks.all_looks("drama"), "done": done, "running": running, "shots": shots})


@bp.post("/api/studio/drama/<job>/recut")
def drama_recut(job):
    _job_or_404(job)
    body = request.get_json(force=True, silent=True) or {}
    lid = _look_or_400(body.get("look") or "")
    tid = lane.submit("recut", {"jobid": job, "look": lid, "replan": bool(body.get("replan"))}, priority=6,
                      key=f"{job}:{lid}")
    return jsonify({"id": tid})


@bp.get("/api/studio/drama/<job>/out/<lid>.mp4")
def drama_out(job, lid):
    p = _job_or_404(job)
    _look_or_400(lid)
    f = os.path.join(p, "edit", "out", lid + ".mp4")
    if not os.path.exists(f):
        abort(404)
    return send_file(f, mimetype="video/mp4", conditional=True)


@bp.get("/api/studio/drama/<job>/sheet/<lid>.jpg")
def drama_sheet(job, lid):
    p = _job_or_404(job)
    _look_or_400(lid)
    f = os.path.join(p, "edit", "out", lid + "_sheet.jpg")
    if not os.path.exists(f):
        abort(404)
    return send_file(f, mimetype="image/jpeg", conditional=True)
