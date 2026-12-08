"""Series Studio API (story engine v2): genres, the series wizard (pitch -> pick -> bible -> faces), episodes, shot
retakes, trims, recuts in other looks and choosing which edit is the episode. meta.ai work runs as the app's drama
task (one unit per turn, low priority); edits run on the studio lane. Files are found by ids only."""
import json, os, re, shutil, time

from flask import abort, jsonify, request, send_file

from . import g, lane, looks
from .routes import bp
from .story import engine, genres, parse

SID_RE = re.compile(r"^[\w-]{1,80}$")
CODE_RE = re.compile(r"^[A-Z]$")
LOC_RE = re.compile(r"^L\d{1,2}$")
STAGE_TH = {"pitch": "กำลังคิดพล็อต", "pick": "เลือกพล็อต", "bible": "กำลังเขียนไบเบิล", "cast": "ตรวจตัวละคร",
            "faces": "กำลังทำหน้านักแสดง", "locs": "กำลังทำภาพฉาก", "ready": "พร้อมทำตอน"}
PLATE_RE = re.compile(r"^(wide|a|b)$")


def _sr(sid):
    if not SID_RE.match(sid or ""):
        abort(404)
    try:
        return engine.load(sid)
    except (OSError, ValueError):
        abort(404)


def _v2(sid):
    sr = _sr(sid)
    if sr.get("engine") != 2:
        abort(400)
    return sr


def _look_ok(lid):
    try:
        return looks.load(lid).get("kind") == "drama"
    except (KeyError, ValueError, OSError, TypeError):
        return False


def _same_as_final(d, out):
    """Is this edit/out file the episode's final.mp4? "use" copies it there, so the copy is never older or a
    different size; a recut writes a new out file that is newer than final.mp4 (and almost always another size)."""
    try:
        a, b = os.stat(out), os.stat(os.path.join(d, "final.mp4"))
    except OSError:
        return False
    return a.st_size == b.st_size and a.st_mtime <= b.st_mtime + 1


def _tasks():
    return list((g("tasks") or {}).values())


def _task_of(job):
    """The latest drama task of a job: {busy, status, log, error}."""
    ts = [t for t in _tasks() if t["kind"] == "drama" and t["args"].get("job") == job]
    if not ts:
        return {"busy": False, "log": [], "error": None}
    t = ts[-1]
    busy = any(x["status"] in ("queued", "running") for x in ts)
    return {"busy": busy, "status": t["status"], "log": list(t.get("log") or [])[-3:],
            "error": None if busy else t.get("error")}


def _queue(sid, job, n):
    if engine.busy(job):
        return None
    tid = engine.queue(sid, job, n)
    if tid is None:
        abort(503)
    return tid


def _job_dir(job):
    return os.path.join(g("JOBS") or os.path.join(os.path.dirname(engine.series_root()), "jobs"), job)


def _face_url(sid, c):
    return f"/api/studio/series/{sid}/face/{c['code']}.jpg" if c.get("model_id") and engine.has_face(c) else None


def _loc_public(sid, k, v):
    """A place for the Series page: its plates (wide, a, b) or the older still, and where its plates stand."""
    ver = int(v.get("plate_t") or 0)
    plates = [{"name": p, "url": f"/api/studio/series/{sid}/loc/{k}/{p}.jpg?v={ver}",
               "people": float(x.get("faces") or 0) > engine.faces.EMPTY_AREA}
              for p in engine.faces.PLATES for x in [(v.get("plates") or {}).get(p)]
              if x and engine.series_file(sid, x.get("file"))]
    return {"code": k, "name": v.get("name"), "desc": v.get("desc"), "plates": plates,
            "still_url": plates[0]["url"] if plates else (f"/api/studio/series/{sid}/loc/{k}.jpg" if v.get("still") else None),
            "people": bool(v.get("people_in_plate")), "error": v.get("plate_error"), "redo": bool(v.get("plate_redo")),
            "tries": int(v.get("plate_tries") or 0), "needs": engine.needs_plates(v),
            "clip_url": f"/api/studio/series/{sid}/loc/{k}/clip.mp4?v={ver}" if engine.series_file(sid, v.get("plate_clip")) else None}


def _public(sr, full=True):
    sid = sr["id"]
    v2 = sr.get("engine") == 2
    gn = None
    if v2:
        try:
            gn = genres.get(sr["genre"])
        except KeyError:
            gn = None
    eps = []
    for e in sr.get("episodes") or []:
        t = _task_of(e["job"])
        d = _job_dir(e["job"])
        x = {k: e.get(k) for k in ("n", "job", "title", "status", "idea", "summary", "cliff", "duration", "look",
                                   "paused", "error", "cover")}
        x.update(busy=t["busy"], log=t["log"], error=e.get("error") or t.get("error"),
                 done=e.get("status") == engine.DONE,
                 cover_url=f"/api/studio/series/{sid}/ep/{e['n']}/cover.jpg" if os.path.exists(os.path.join(d, "cover.jpg")) else None,
                 media_url=f"/api/studio/series/{sid}/ep/{e['n']}/final.mp4" if os.path.exists(os.path.join(d, "final.mp4")) else None)
        eps.append(x)
    out = {"id": sid, "title": sr.get("title"), "engine": sr.get("engine") or 1, "genre": sr.get("genre"),
           "genre_label": (gn or {}).get("label") or sr.get("genre"), "group": (gn or {}).get("group"),
           "era": sr.get("era"), "look": engine.look_of(sr) if v2 and gn else sr.get("look"),
           "stage": sr.get("stage") if v2 else "ready", "stage_th": STAGE_TH.get(sr.get("stage"), "") if v2 else "",
           "auto": sr.get("auto"), "paused": sr.get("paused"), "error": sr.get("error"), "episodes": eps,
           "created": sr.get("created"), "targets": sr.get("targets") or {"seconds": sr.get("seconds"),
                                                                           "shots": sr.get("shots")}}
    try:
        out["look_label"] = looks.load(out["look"]).get("label") if out["look"] else None
    except (KeyError, ValueError, OSError, TypeError):
        out["look_label"] = None
    setup = _task_of(engine.setup_job(sid)) if v2 else {"busy": False, "log": [], "error": None}
    out["setup"] = setup
    out["busy"] = setup["busy"] or any(e["busy"] for e in eps)
    if full:
        out.update(idea=sr.get("idea"), pitches=sr.get("pitches") or [], pitch=sr.get("pitch"),
                   bible=sr.get("bible") or {}, outline=sr.get("outline") or [], world=sr.get("world"))
        out["cast"] = [dict({k: c.get(k) for k in ("code", "name", "role", "gender", "secret", "look", "voice")},
                            face_url=_face_url(sid, c), look_pending=bool(c.get("look_pending")))
                       for c in sr.get("cast") or []]
        locs = {k: v for k, v in (sr.get("locs") or {}).items() if isinstance(v, dict)}
        out["locs"] = [_loc_public(sid, k, locs[k]) for k in engine.loc_codes({"locs": locs})]
    return out


# ---------- genres ----------
@bp.get("/api/studio/genres")
def story_genres():
    out = []
    for x in genres.all_genres():
        out.append({k: x.get(k) for k in ("id", "label", "group", "era", "look", "blurb")}
                   | {"tropes": (x.get("tropes") or [])[:5], "seeds": x.get("seeds") or [],
                      "roles": [c["role"] for c in x.get("cast") or []]})
    return jsonify({"genres": out, "groups": list(genres.GROUPS)})


# ---------- series ----------
@bp.get("/api/studio/series")
def series_list():
    root = engine.series_root()
    out = []
    if os.path.isdir(root):
        for fn in sorted(os.listdir(root), reverse=True):
            if fn.endswith(".json") and SID_RE.match(fn[:-5]):
                try:
                    out.append(_public(engine.load(fn[:-5]), full=False))
                except (OSError, ValueError, KeyError):
                    continue
    return jsonify({"series": out})


@bp.get("/api/studio/series/<sid>")
def series_get(sid):
    return jsonify(_public(_sr(sid)))


@bp.post("/api/studio/series")
def series_create():
    a = request.get_json(force=True, silent=True) or {}
    try:
        genres.get(a.get("genre") or "")
    except KeyError:
        return {"error": "เลือกแนวเรื่องก่อน"}, 400
    sr = engine.new_series(a["genre"], (a.get("idea") or "")[:600], a.get("episodes") or 8, a.get("seconds") or 110,
                           a.get("shots"), bool(a.get("auto")), (a.get("title") or "")[:80])
    _queue(sr["id"], engine.setup_job(sr["id"]), 0)
    return jsonify(_public(engine.load(sr["id"])))


@bp.post("/api/studio/series/<sid>/pitch")
def series_pitch(sid):
    sr = _v2(sid)
    if engine.busy(engine.setup_job(sid)):
        return {"error": "กำลังทำงานอยู่"}, 409
    if sr.get("stage") not in ("pitch", "pick"):
        return {"error": "เรื่องนี้ทำไบเบิลไปแล้ว"}, 409
    a = request.get_json(force=True, silent=True) or {}
    engine.update(sid, lambda s: s.update(stage="pitch", error=None,
                                          **({"idea": a["idea"][:600]} if isinstance(a.get("idea"), str) else {})))
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/pick")
def series_pick(sid):
    sr = _v2(sid)
    a = request.get_json(force=True, silent=True) or {}
    ps = sr.get("pitches") or []
    try:
        i = int(a.get("i"))
        p = dict(ps[i])
    except (TypeError, ValueError, IndexError):
        return {"error": "เลือกพล็อตจากรายการ"}, 400
    if sr.get("stage") not in ("pick", "cast"):
        return {"error": "ตอนนี้เลือกพล็อตไม่ได้"}, 409
    if sr.get("episodes"):
        return {"error": "เรื่องนี้เริ่มทำตอนแล้ว เปลี่ยนพล็อตไม่ได้"}, 409
    for k in ("title", "logline", "hook"):
        if isinstance(a.get(k), str) and a[k].strip():
            p[k] = a[k].strip()[:400]
    engine.update(sid, lambda s: s.update(pitch=p, title=p["title"], stage="bible", error=None))
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/retry")
def series_retry(sid):
    """Run the series setup again from the stage it stopped at (after an error or a pause)."""
    sr = _v2(sid)
    if engine.busy(engine.setup_job(sid)):
        return {"error": "กำลังทำงานอยู่"}, 409
    engine.clear_plate_errors(sid)
    if sr.get("stage") in ("pick", "ready", "cast") and not engine.pending_looks(sr):
        engine.update(sid, lambda s: s.update(error=None, paused=None))
        return jsonify(_public(engine.load(sid)))
    engine.update(sid, lambda s: s.update(error=None, paused=None))
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/cast/<code>")
def series_cast_edit(sid, code):
    sr = _v2(sid)
    if not CODE_RE.match(code):
        abort(404)
    c = next((x for x in sr.get("cast") or [] if x["code"] == code), None)
    if not c:
        abort(404)
    a = request.get_json(force=True, silent=True) or {}
    ch = {k: a[k].strip()[:400] for k in ("name", "role", "look", "voice") if isinstance(a.get(k), str) and a[k].strip()}
    if "look" in ch and engine.has_face(c) and ch["look"] != c.get("look"):
        return {"error": "ตัวละครนี้มีหน้าแล้ว กด 'ทำหน้าใหม่' ก่อนแก้หน้าตา"}, 409
    # a look written in Thai is a hint: meta.ai writes the English one (a video prompt needs English)
    hint = ch.pop("look") if "look" in ch and ch["look"] != c.get("look") and not parse._is_english(ch["look"]) else None

    def f(s):
        x = next(x for x in s["cast"] if x["code"] == code)
        x.update(ch)
        if "look" in ch:
            from .story import prompting
            x["look_short"] = prompting.look_short(ch["look"])
            x.pop("look_hint", None)
        if "voice" in ch:
            x.pop("voice_auto", None)
            x.pop("voice_hint", None)
        if hint:
            x.update(look="", look_hint=hint, look_pending=True)
            x.pop("look_short", None)
        elif x.get("look") and not x.get("voice_hint"):
            x.pop("look_pending", None)
    engine.update(sid, f)
    if hint:
        _queue(sid, engine.setup_job(sid), 0)
    if c.get("model_id") and ("look" in ch or "name" in ch):
        try:
            import library
            m = library.get("model", int(c["model_id"]))
            if m:
                library.save("model", {**m, **({"look": ch["look"]} if "look" in ch else {})})
        except Exception:
            pass
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/cast")
def series_cast_add(sid):
    """Add a character the bible left out (name, role, gender f/m, and optional look, voice, secret). A blank or
    Thai look or voice is written by meta.ai's chat in the set-up job queued here (no video quota). No face is
    made now: an episode that uses him makes it, or the faces button."""
    sr = _v2(sid)
    if sr.get("stage") not in engine.CAST_STAGES:
        return {"error": "ทำไบเบิลให้เสร็จก่อน แล้วค่อยเพิ่มตัวละคร"}, 409
    a = request.get_json(force=True, silent=True) or {}

    def txt(k, n):
        v = a.get(k)
        return re.sub(r"\s+", " ", v).strip()[:n] if isinstance(v, str) else ""
    name = txt("name", 40)
    if not name:
        return {"error": "ใส่ชื่อตัวละคร"}, 400
    try:
        c = engine.add_cast(sid, name, txt("role", 200), a.get("gender") if a.get("gender") in ("f", "m") else "",
                            txt("look", 400), txt("voice", 200), txt("secret", 300))
    except ValueError as e:
        return {"error": str(e)}, 409
    if c.get("look_pending"):
        _queue(sid, engine.setup_job(sid), 0)
    return jsonify(dict(_public(engine.load(sid)), added=c["code"]))


@bp.post("/api/studio/series/<sid>/faces")
def series_faces(sid):
    sr = _v2(sid)
    if sr.get("stage") not in engine.CAST_STAGES:
        return {"error": "ทำไบเบิลให้เสร็จก่อน"}, 409
    engine.update(sid, lambda s: s.update(stage="faces", paused=None, error=None))
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/face/<code>/retake")
def series_face_retake(sid, code):
    """A new face for a character (one meta.ai video), e.g. when meta.ai will not animate the old one. The old photo
    stays as faces/<code>-old-<time>.jpg; the character keeps its model id, so every shot made from now on (and
    every retake) uses the new face. Not while the set-up or an episode of the series is running."""
    sr = _v2(sid)
    if not CODE_RE.match(code):
        abort(404)
    c = next((x for x in sr.get("cast") or [] if x["code"] == code), None)
    if not c:
        abort(404)
    if sr.get("stage") not in engine.CAST_STAGES:
        return {"error": "ทำไบเบิลให้เสร็จก่อน"}, 409
    if not engine.has_face(c):
        return {"error": f"{c['name']} ยังไม่มีหน้า ใช้ปุ่มสร้างหน้านักแสดงแทน"}, 409
    jobs = [engine.setup_job(sid)] + [e["job"] for e in sr.get("episodes") or [] if e.get("job")]
    if any(engine.busy(j) for j in jobs):
        return {"error": "ซีรีส์นี้กำลังทำงานอยู่ รอให้เสร็จก่อนแล้วกดอีกครั้ง"}, 409
    d = os.path.join(engine.sdir(sid), "faces")
    kept = None
    if os.path.exists(os.path.join(d, f"{code}.jpg")):
        kept = f"{code}-old-{int(time.time())}.jpg"
        shutil.copyfile(os.path.join(d, f"{code}.jpg"), os.path.join(d, kept))

    def f(s):
        x = next(x for x in s["cast"] if x["code"] == code)
        x["face_redo"] = True
        if kept:
            x.setdefault("old_faces", []).append(f"faces/{kept}")
        s.update(stage="faces", paused=None, error=None)
    engine.update(sid, f)
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


def _start_locs(sid, sr, codes):
    """Queue the set-up job's locs stage for these places (a place that failed is tried again)."""
    if sr.get("stage") not in engine.CAST_STAGES:
        return {"error": "ทำไบเบิลให้เสร็จก่อน"}, 409
    if engine.busy(engine.setup_job(sid)) and sr.get("stage") not in ("faces", "locs"):
        return {"error": "กำลังทำงานอยู่ รอสักครู่แล้วกดอีกครั้ง"}, 409

    def f(s):
        for c in codes:
            x = (s.get("locs") or {}).get(c)
            if x:
                x.pop("plate_error", None)
                if not x.get("plates"):
                    x.pop("plate_tries", None)  # nothing came out of the earlier tries: start again
    sr = engine.update(sid, f)
    if not any(engine.needs_plates((sr.get("locs") or {}).get(c)) for c in codes):
        return {"error": "ทุกสถานที่มีภาพฉากแล้ว"}, 409

    def go(s):
        s.update(paused=None, error=None, locs_wanted=True)
        if s.get("stage") != "faces":  # the faces go on to the plates by themselves (locs_wanted)
            s["stage"] = "locs"
    engine.update(sid, go)
    _queue(sid, engine.setup_job(sid), 0)
    return jsonify(_public(engine.load(sid)))


@bp.post("/api/studio/series/<sid>/locs")
def series_locs(sid):
    """Make the plates the places still need ({codes: [...]} limits it to those): one meta.ai video per place, two
    when the first still shows someone."""
    sr = _v2(sid)
    a = request.get_json(force=True, silent=True) or {}
    codes = [c for c in a.get("codes") or [] if isinstance(c, str) and c in (sr.get("locs") or {})]
    return _start_locs(sid, sr, codes or engine.loc_codes(sr))


@bp.post("/api/studio/series/<sid>/loc/<loc>/retake")
def series_loc_retake(sid, loc):
    """New plates for one place: its next clip replaces the old plates even if they looked fine."""
    sr = _v2(sid)
    if not LOC_RE.match(loc) or loc not in (sr.get("locs") or {}):
        abort(404)
    if any(_task_of(e["job"])["busy"] for e in sr.get("episodes") or []):
        return {"error": "รอให้ตอนที่กำลังทำเสร็จก่อน"}, 409
    if sr.get("stage") not in engine.CAST_STAGES:
        return {"error": "ทำไบเบิลให้เสร็จก่อน"}, 409
    engine.update(sid, lambda s: s["locs"][loc].update(plate_redo=True, plate_tries=0, plate_error=None))
    return _start_locs(sid, engine.load(sid), [loc])


# ---------- episodes ----------
@bp.post("/api/studio/series/<sid>/episode")
def series_episode(sid):
    sr = _v2(sid)
    if sr.get("stage") in ("pitch", "pick", "bible") or not sr.get("cast"):
        return {"error": "สร้างเรื่องให้เสร็จก่อน (เลือกพล็อตและทำไบเบิล)"}, 409
    eps = sr.get("episodes") or []
    if eps and eps[-1].get("status") != engine.DONE:
        return {"error": f"ตอนที่ {eps[-1]['n']} ยังไม่เสร็จ ทำตอนนั้นให้จบก่อนเริ่มตอนใหม่", "n": eps[-1]["n"]}, 409
    a = request.get_json(force=True, silent=True) or {}
    job, n = engine.add_episode(sid, (a.get("idea") or "")[:600])
    tid = _queue(sid, job, n)
    return jsonify({"job": job, "n": n, "task": tid, "series": _public(engine.load(sid))})


def _ep(sr, n):
    e = next((x for x in sr.get("episodes") or [] if int(x.get("n") or 0) == n), None)
    if not e:
        abort(404)
    return e


@bp.post("/api/studio/series/<sid>/ep/<int:n>/resume")
def series_resume(sid, n):
    sr = _v2(sid)
    e = _ep(sr, n)
    if e.get("status") == engine.DONE:
        return {"error": "ตอนนี้เสร็จแล้ว"}, 409
    engine.clear_plate_errors(sid)
    engine.mark(sid, n, paused=None, error=None, status="รอคิว")
    tid = _queue(sid, e["job"], n)
    return jsonify({"task": tid, "series": _public(engine.load(sid))})


def _episode_json(e):
    p = os.path.join(_job_dir(e["job"]), "episode.json")
    if not os.path.exists(p):
        abort(404)
    with open(p, encoding="utf-8") as f:
        return json.load(f), p


@bp.get("/api/studio/series/<sid>/ep/<int:n>")
def series_episode_get(sid, n):
    sr = _sr(sid)
    e = _ep(sr, n)
    t = _task_of(e["job"])
    d = _job_dir(e["job"])
    names = {c["code"]: c.get("name") or c["code"] for c in sr.get("cast") or [] if c.get("code")}
    if not os.path.exists(os.path.join(d, "episode.json")):  # the script is still being written
        return jsonify({"sid": sid, "n": n, "job": e["job"], "pending": True, "title": e.get("title"), "cast": names,
                        "status": e.get("status"), "paused": e.get("paused"), "busy": t["busy"], "log": t["log"],
                        "error": e.get("error") or t.get("error"), "shots": [], "outs": [], "lint": [], "doctor": [],
                        "retakes_used": 0, "look": None, "media_url": None, "cover_url": None})
    ep, _ = _episode_json(e)
    shots = []
    for k, s in enumerate(ep.get("shots") or []):
        has = bool(s.get("clip")) and os.path.exists(os.path.join(d, "clips", s["clip"]))
        shots.append({"k": k, "n": s.get("n") or k + 1, "who": s.get("who"), "line": s.get("line"), "cam": s.get("cam"),
                      "beat": s.get("beat"), "loc": s.get("loc"), "plate": s.get("plate"), "emo": s.get("emo"), "kw": s.get("kw"),
                      "sfx": s.get("sfx"), "action": s.get("action"), "qa": s.get("qa"),
                      "takes": len(s.get("takes") or []), "prompt": s.get("prompt"), "has_clip": has,
                      "thumb": f"/api/studio/series/{sid}/ep/{n}/shot/{k}.jpg" if has else None,
                      "media": f"/api/studio/series/{sid}/ep/{n}/shot/{k}.mp4" if has else None,
                      "head": ((ep.get("cut") or {}).get("head_trim") or {}).get(str(s.get("n") or k + 1)),
                      "end": ((ep.get("cut") or {}).get("end") or {}).get(str(s.get("n") or k + 1))})
    outs, newer = [], []
    od = os.path.join(d, "edit", "out")
    if os.path.isdir(od):
        for fn in sorted(os.listdir(od)):
            if fn.endswith(".mp4") and _look_ok(fn[:-4]):
                outs.append(fn[:-4])
                if not _same_as_final(d, os.path.join(od, fn)):
                    newer.append(fn[:-4])  # cut again since it became the episode's file (or never was)
    return jsonify({"sid": sid, "n": n, "job": e["job"], "title": ep.get("title"), "hook": ep.get("hook"),
                    "cast": names, "paused": e.get("paused"),
                    "summary": ep.get("summary"), "cliff": ep.get("cliff"), "caption": ep.get("caption"),
                    "lint": ep.get("lint") or [], "doctor": ep.get("doctor") or [], "parse": ep.get("parse"),
                    "retakes_used": ep.get("retakes_used") or 0, "look": ep.get("out") or ep.get("look"),
                    "outs": outs, "newer": newer, "status": e.get("status"), "busy": t["busy"], "log": t["log"],
                    "error": e.get("error") or t.get("error"), "shots": shots,
                    "media_url": f"/api/studio/series/{sid}/ep/{n}/final.mp4" if os.path.exists(os.path.join(d, "final.mp4")) else None,
                    "cover_url": f"/api/studio/series/{sid}/ep/{n}/cover.jpg" if os.path.exists(os.path.join(d, "cover.jpg")) else None})


def _idle_ep(sid, n):
    sr = _v2(sid)
    e = _ep(sr, n)
    if _task_of(e["job"])["busy"]:
        abort(409)
    return sr, e


@bp.post("/api/studio/series/<sid>/ep/<int:n>/shot/<int:k>/retake")
def series_shot_retake(sid, n, k):
    sr, e = _idle_ep(sid, n)
    ep, p = _episode_json(e)
    if not 0 <= k < len(ep.get("shots") or []):
        abort(404)
    s = ep["shots"][k]
    if s.get("clip"):
        s.setdefault("takes", [])
        if not any(t.get("clip") == s["clip"] for t in s["takes"]):
            s["takes"].append({"clip": s["clip"], "t": round(time.time())})
    s["clip"] = None
    s["user_retake"] = True
    engine.save_ep(os.path.dirname(p), ep)
    engine.mark(sid, n, status="รอคิว", paused=None, error=None)
    tid = _queue(sid, e["job"], n)
    return jsonify({"task": tid})


@bp.post("/api/studio/series/<sid>/ep/<int:n>/trim")
def series_trim(sid, n):
    """{k, head, end}: seconds into the shot's clip where the edit starts and stops (null clears)."""
    sr, e = _idle_ep(sid, n)
    ep, p = _episode_json(e)
    a = request.get_json(force=True, silent=True) or {}
    try:
        k = int(a.get("k"))
        s = ep["shots"][k]
    except (TypeError, ValueError, IndexError, KeyError):
        abort(400)
    key = str(s.get("n") or k + 1)
    cut = ep.setdefault("cut", {})
    for name, field in (("head", "head_trim"), ("end", "end")):
        if name in a:
            v = a[name]
            if v is None:
                (cut.get(field) or {}).pop(key, None)
            else:
                try:
                    v = round(max(0.0, min(30.0, float(v))), 2)
                except (TypeError, ValueError):
                    abort(400)
                cut.setdefault(field, {})[key] = v
    engine.save_ep(os.path.dirname(p), ep)
    return jsonify({"ok": True, "cut": cut})


@bp.post("/api/studio/series/<sid>/ep/<int:n>/recut")
def series_recut(sid, n):
    """Edit the episode again in a look (studio lane, no meta.ai): edit/out/<look>.mp4; final.mp4 is untouched."""
    sr, e = _idle_ep(sid, n)
    a = request.get_json(force=True, silent=True) or {}
    lid = a.get("look") or engine.look_of(sr)
    try:
        lk = looks.load(lid)
    except (KeyError, ValueError, OSError):
        abort(400)
    if lk.get("kind") != "drama":
        abort(400)
    if lane.busy("recut", e["job"] + ":" + lid):
        return {"ok": True, "already": True}
    tid = lane.submit("recut", {"jobid": e["job"], "look": lid, "replan": True}, priority=4, key=e["job"] + ":" + lid)
    return jsonify({"task": tid})


@bp.post("/api/studio/series/<sid>/ep/<int:n>/use")
def series_use(sid, n):
    """Make edit/out/<look>.mp4 the episode's final.mp4 (the posted file); not once it is scheduled or posted."""
    sr, e = _idle_ep(sid, n)
    a = request.get_json(force=True, silent=True) or {}
    lid = a.get("look") or ""
    if not _look_ok(lid):
        abort(400)
    d = _job_dir(e["job"])
    src = os.path.join(d, "edit", "out", f"{lid}.mp4")
    if not os.path.exists(src):
        return {"error": "ยังไม่ได้ตัดต่อลุคนี้"}, 409
    try:
        from .library import index
        st = (index._posts().get((e["job"], 0)) or ("none",))[0]
    except Exception:
        st = "none"
    if st != "none":
        return {"error": "ตอนนี้ตั้งเวลาหรือโพสต์ไปแล้ว เปลี่ยนไฟล์ไม่ได้"}, 409
    shutil.copyfile(src, os.path.join(d, "final.mp4"))
    try:
        from .editkit import ff
        ff.run(["-ss", "1.7", "-i", src, "-frames:v", "1", "-q:v", "2", os.path.join(d, "cover.jpg")])
    except Exception:
        pass
    ep, p = _episode_json(e)
    ep["out"] = lid
    try:  # the song credits of the file that is now the posted one
        with open(os.path.join(d, "edit", "out", f"{lid}.json"), encoding="utf-8") as f:
            credits = json.load(f).get("credits") or []
    except (OSError, ValueError, AttributeError):
        credits = []
    engine.set_credits(ep, credits)
    engine.save_ep(d, ep)
    engine.mark(sid, n, look=lid)
    return jsonify({"ok": True, "look": lid})


# ---------- files ----------
def _send(path, mime):
    if not path or not os.path.isfile(path):
        abort(404)
    r = send_file(path, mimetype=mime, conditional=True, max_age=0)
    r.headers["Cache-Control"] = "no-cache"
    return r


@bp.get("/api/studio/series/<sid>/face/<code>.jpg")
def series_face(sid, code):
    sr = _sr(sid)
    if not CODE_RE.match(code):
        abort(404)
    c = next((x for x in sr.get("cast") or [] if x["code"] == code), None)
    if not c or not c.get("model_id"):
        abort(404)
    import library
    return _send(library.photo_path(library.get("model", int(c["model_id"]))), "image/jpeg")


@bp.get("/api/studio/series/<sid>/loc/<loc>.jpg")
def series_loc(sid, loc):
    _sr(sid)
    if not LOC_RE.match(loc):
        abort(404)
    return _send(os.path.join(engine.sdir(sid), "locs", f"{loc}.jpg"), "image/jpeg")


def _loc_of(sid, loc):
    sr = _sr(sid)
    if not LOC_RE.match(loc):
        abort(404)
    return (sr.get("locs") or {}).get(loc) or abort(404)


@bp.get("/api/studio/series/<sid>/loc/<loc>/<plate>.jpg")
def series_loc_plate(sid, loc, plate):
    x = _loc_of(sid, loc)
    if not PLATE_RE.match(plate):
        abort(404)
    return _send(engine.series_file(sid, ((x.get("plates") or {}).get(plate) or {}).get("file")), "image/jpeg")


@bp.get("/api/studio/series/<sid>/loc/<loc>/clip.mp4")
def series_loc_clip(sid, loc):
    return _send(engine.series_file(sid, _loc_of(sid, loc).get("plate_clip")), "video/mp4")


@bp.get("/api/studio/series/<sid>/ep/<int:n>/cover.jpg")
def series_ep_cover(sid, n):
    e = _ep(_sr(sid), n)
    return _send(os.path.join(_job_dir(e["job"]), "cover.jpg"), "image/jpeg")


@bp.get("/api/studio/series/<sid>/ep/<int:n>/final.mp4")
def series_ep_final(sid, n):
    e = _ep(_sr(sid), n)
    return _send(os.path.join(_job_dir(e["job"]), "final.mp4"), "video/mp4")


@bp.get("/api/studio/series/<sid>/ep/<int:n>/out/<lid>.mp4")
def series_ep_out(sid, n, lid):
    e = _ep(_sr(sid), n)
    if not _look_ok(lid):
        abort(404)
    return _send(os.path.join(_job_dir(e["job"]), "edit", "out", f"{lid}.mp4"), "video/mp4")


def _shot_clip(sid, n, k):
    sr = _sr(sid)
    e = _ep(sr, n)
    ep, _ = _episode_json(e)
    if not 0 <= k < len(ep.get("shots") or []):
        abort(404)
    s = ep["shots"][k]
    d = _job_dir(e["job"])
    if not s.get("clip") or os.path.basename(s["clip"]) != s["clip"]:
        abort(404)
    return d, s


@bp.get("/api/studio/series/<sid>/ep/<int:n>/shot/<int:k>.mp4")
def series_shot_media(sid, n, k):
    d, s = _shot_clip(sid, n, k)
    return _send(os.path.join(d, "clips", s["clip"]), "video/mp4")


@bp.get("/api/studio/series/<sid>/ep/<int:n>/shot/<int:k>.jpg")
def series_shot_thumb(sid, n, k):
    d, s = _shot_clip(sid, n, k)
    clip = os.path.join(d, "clips", s["clip"])
    tdir = os.path.join(d, "edit", "thumbs")
    os.makedirs(tdir, exist_ok=True)
    out = os.path.join(tdir, os.path.splitext(s["clip"])[0] + ".jpg")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(clip):
        from .editkit import ff
        try:
            ff.run(["-ss", "1.2", "-i", clip, "-frames:v", "1", "-vf", "scale=270:480", "-q:v", "4", out])
        except Exception:
            abort(404)
    return _send(out, "image/jpeg")
