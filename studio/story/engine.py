"""Story engine v2. A series is built one unit of work per worker turn: the app's "drama" task returns
{"_next": True} and is queued again, so product clips run between units and a restart loses at most one unit.

Series work (task n=0), by sr["stage"]:
  pitch   meta.ai's chat proposes three ideas for the genre                  -> pick   (the user chooses)
  bible   the chosen idea becomes a bible and a season outline (one chat)     -> cast   (the user reviews)
  faces   each character's reference face, one meta.ai video per turn        -> locs (a new series) or ready
  locs    each place's plates: one meta.ai clip of the empty place per turn   -> ready
Episode n (task n>=1), by what jobs/<job>/episode.json already holds:
  script (+ repair and doctor rounds in the same chat) -> faces of its characters -> plates of its places ->
  shots, one per turn -> retakes of shots that failed the QA (a few per episode) -> the edit in the series' look
  -> final.mp4 + cover

A place's plates (make_loc) are three frames of one clip of the place with nobody in it, its camera moving from
the entrance to one side and across to the other: the wide view and the two sides (a, b). A shot attaches the
plate its camera sees: WIDE the wide one; any other camera the side behind its speaker, the first speaker at a
place getting side a and the next side b (shot / reverse shot). A photo with a face in it is never attached: meta.ai
copies the people it sees.

Every meta.ai video asks quota.drama_allowed first; when it says no the episode is paused, and the ticker here
queues it again once it may go on. Work a restart interrupted is listed in studio/data/running.json and queued again
by the same ticker. auto=True runs the whole series set-up without stopping for the user (the pilot).

A character the owner adds after the bible (add_cast) waits with look_pending until meta.ai's chat writes his
English look and voice; the next set-up or episode turn does that before anything else."""
import json, os, re, shutil, string, threading, time

from .. import APP_DIR, DATA, g, note, quota, settings
from . import doctor, faces, genres, parse, prompting, prompts, writers

DONE = "เสร็จ"
LIMIT_RE = re.compile(r"reached your limit|quota limit|เต็มโควตา", re.I)
REFUSED_RE = re.compile(r"ปฏิเสธ|can.t generate", re.I)
RUNNING = os.path.join(DATA, "running.json")
STAGES = ("pitch", "pick", "bible", "cast", "faces", "locs", "ready")
CAST_STAGES = ("cast", "faces", "locs", "ready")  # the bible is written: characters can be added, faces made
PLATE_TRIES = 2  # a place clip with people in it is made once more with the no-people wording spelled out
PLATE_TH = {"wide": "ภาพกว้าง", "a": "มุม ก", "b": "มุม ข"}
_lock = threading.RLock()


# ---------- series files ----------
def series_root():
    import drama
    return drama.SERIES_DIR


def sdir(sid):
    if not re.fullmatch(r"[\w-]{1,80}", sid or ""):
        raise ValueError("series id")
    return os.path.join(series_root(), sid)


def _path(sid):
    sdir(sid)  # checks the id
    return os.path.join(series_root(), sid + ".json")


def load(sid):
    with open(_path(sid), encoding="utf-8") as f:
        return json.load(f)


def save(sr):
    with _lock:
        os.makedirs(series_root(), exist_ok=True)
        path = _path(sr["id"])
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sr, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


def update(sid, fn):
    """Load, change and save a series under the lock (the API and the worker both write it)."""
    with _lock:
        sr = load(sid)
        fn(sr)
        save(sr)
        return sr


def _ep_entry(sr, n):
    return next((e for e in sr.get("episodes") or [] if int(e.get("n") or 0) == n), None)


def mark(sid, n, **kv):
    def f(sr):
        if n == 0:
            sr.update(kv)
        else:
            e = _ep_entry(sr, n)
            if e is not None:
                e.update(kv)
    return update(sid, f)


SHOT_SECONDS = 9  # meta.ai fills 8-10 s per shot almost whatever the line's length: size episodes by shot count


def new_series(genre_id, idea="", episodes=8, seconds=110, shots=None, auto=False, title=""):
    gn = genres.get(genre_id)
    seconds = max(45, min(240, int(seconds or 110)))
    shots = max(5, min(24, int(shots or round(seconds / SHOT_SECONDS))))
    episodes = max(1, min(40, int(episodes or 8)))
    with _lock:
        base = time.strftime("%Y%m%d-%H%M%S")
        sid, k = base, 1
        while os.path.exists(os.path.join(series_root(), sid + ".json")):
            k += 1
            sid = f"{base}-{k}"
        sr = {"id": sid, "engine": 2, "title": title.strip() or gn["label"], "genre": gn["id"], "era": gn.get("era"),
              "look": gn.get("look"), "stage": "pitch", "auto": bool(auto), "idea": (idea or "").strip(),
              "pitches": [], "pitch": None, "bible": {}, "outline": [], "cast": [], "locs": {},
              "targets": {"episodes": int(episodes), "seconds": int(seconds), "shots": int(shots)},
              # fields the old drama page reads
              "world": (idea or "").strip() or gn.get("blurb", ""), "style": gn["style"]["long"], "style2": gn["style"],
              "speech": gn.get("speech", ""), "shots": int(shots), "seconds": int(seconds), "episodes": [],
              "created": time.time()}
        save(sr)
    return sr


def add_episode(sid, idea=""):
    """Register episode N+1 -> (job, n). The caller queues the drama task."""
    out = {}

    def f(sr):
        n = len(sr.get("episodes") or []) + 1
        job = f"drama-{sid}-ep{n:02d}"
        sr.setdefault("episodes", []).append({"n": n, "job": job, "idea": (idea or "").strip(), "status": "รอคิว"})
        out.update(job=job, n=n)
    update(sid, f)
    return out["job"], out["n"]


def setup_job(sid):
    return f"drama-{sid}-setup"


def look_of(sr):
    lk = settings.get("drama_look") or "auto"
    if lk != "auto":
        return lk
    return sr.get("look") or genres.get(sr["genre"]).get("look") or "drama_classic"


# ---------- running.json: work a restart interrupted ----------
def _running(change=None):
    with _lock:
        try:
            with open(RUNNING, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        if change:
            change(d)
            os.makedirs(DATA, exist_ok=True)
            tmp = RUNNING + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, RUNNING)
        return d


def _run_add(a):
    _running(lambda d: d.__setitem__(a["job"], {"series": a["series"], "n": int(a.get("n") or 0), "t": time.time()}))


def _run_drop(job):
    _running(lambda d: d.pop(job, None))


# ---------- the worker entry ----------
def step(job_dir, a, log=print, sr=None):
    sid, n = a["series"], int(a.get("n") or 0)
    _run_add(a)
    try:
        res = _series_step(sid, log) if n == 0 else _episode_step(job_dir, sid, n, a, log)
    except Exception as e:
        _run_drop(a["job"])
        try:
            mark(sid, n, error=str(e)[:300], **({"status": "ผิดพลาด"} if n else {}))
        except Exception:
            pass
        raise
    if not (isinstance(res, dict) and res.get("_next")):
        _run_drop(a["job"])
    return res


def _gate(sid, n, log):
    """None when a meta.ai video may be made now, else the paused result."""
    ok, why = quota.drama_allowed(1)
    if ok:
        return None
    return pause(sid, n, why, log)


def pause(sid, n, why, log=print):
    log(f"พักไว้: {why}")
    if n:
        mark(sid, n, paused=why, status=f"พัก: {why}")
    else:
        mark(sid, 0, paused=why)
    return {"paused": why, "stage": "paused"}


# ---------- series set-up ----------
def _series_step(sid, log):
    sr = load(sid)
    gn = genres.get(sr["genre"])
    raw = os.path.join(sdir(sid), "raw")
    st = sr.get("stage") or "pitch"
    mark(sid, 0, error=None, paused=None)
    if st in CAST_STAGES and pending_looks(sr):
        write_looks(sid, log)
        return {"_next": True, "stage": st} if st in ("faces", "locs") else {"stage": st}
    if st == "pitch":
        log(f"meta.ai เสนอพล็อตแนว {gn['label']}")
        txt = writers.chat(raw, log).ask(prompts.pitch(gn, sr.get("idea") or ""), "PITCH_END", 240, "pitch")
        ps = parse.pitches(txt)
        if not ps:
            raise RuntimeError("อ่านพล็อตจากคำตอบของ meta.ai ไม่ได้ — กดขอพล็อตใหม่")

        def f(s):
            s["pitches"] = ps
            s["stage"] = "pick"
            if s.get("auto"):
                s["pitch"] = ps[0]
                s["title"] = ps[0]["title"]
                s["stage"] = "bible"
        sr = update(sid, f)
        log(f"ได้พล็อต {len(ps)} แบบ: " + " / ".join(p["title"] for p in ps))
        return {"_next": True, "stage": "bible"} if sr["stage"] == "bible" else {"stage": "pick", "pitches": len(ps)}

    if st == "bible":
        if not sr.get("pitch"):
            raise RuntimeError("ยังไม่ได้เลือกพล็อต")
        tg = sr.get("targets") or {}
        eps = int(tg.get("episodes") or 8)
        chat = writers.chat(raw, log)
        log("meta.ai เขียนไบเบิลของเรื่อง")
        txt = chat.ask(prompts.bible(gn, sr["pitch"], eps, int(tg.get("seconds") or 110),
                                     n_cast=max(3, min(5, len(gn.get("cast") or []) or 4))), "LOCATIONS_END", 300, "bible")
        cast = parse.cast(txt)
        if len(cast) < 2:
            raise RuntimeError("อ่านตัวละครจากไบเบิลไม่ได้ — กดลองใหม่")
        for c in cast:
            c["voice"] = c.get("voice") or genres.voice_for(gn, c.get("role"), c.get("gender"))
            c["look_short"] = prompting.look_short(c["look"])
        locs = parse.locations(txt)
        title = (parse.block(txt, "TITLE").splitlines() or [""])[0].strip(" \"'“”") or sr["pitch"]["title"]
        bible = {"logline": parse.block(txt, "LOGLINE") or sr["pitch"].get("logline", ""),
                 "world": parse.lines_list(txt, "WORLD"), "secrets": parse.secrets(txt)}
        log(f"ไบเบิล: {title} ตัวละคร {len(cast)} ตัว สถานที่ {len(locs)} แห่ง — วางโครงทั้งซีซัน")
        txt2 = chat.ask(prompts.outline(gn, dict(sr, title=title, cast=cast), eps), "OUTLINE_END", 300, "outline")
        outline = parse.outline(txt2)

        def f(s):
            s.update(title=title, bible=bible, cast=cast, locs={k: dict(v) for k, v in locs.items()}, outline=outline,
                     world=bible["logline"] + ("\n" + "\n".join(bible["world"]) if bible["world"] else ""),
                     stage="faces" if s.get("auto") else "cast")
        sr = update(sid, f)
        return {"_next": True, "stage": "faces"} if sr["stage"] == "faces" else {"stage": "cast"}

    if st == "faces":
        for c in sr.get("cast") or []:
            if not has_face(c) or c.get("face_redo"):  # face_redo: the owner asked for a new face
                p = _gate(sid, 0, log)
                if p:
                    return p
                try:
                    make_face(sid, c["code"], log)
                except RuntimeError as e:
                    if LIMIT_RE.search(str(e)):
                        return pause(sid, 0, "โควตา meta.ai ของวันนี้เต็ม", log)
                    raise
                return {"_next": True, "stage": f"face {c['code']}"}
        # a new series goes on to its places' plates; one with episodes already (a face added later) is ready, and
        # its episodes make the plates of the places they use, unless the owner asked for the plates meanwhile
        if (sr.get("episodes") or sr.get("locs_pass")) and not sr.get("locs_wanted"):
            log("นักแสดงครบแล้ว")
            return _ready(sid, log)
        mark(sid, 0, stage="locs")
        log("นักแสดงครบแล้ว ทำภาพฉากต่อ")
        st = "locs"
    if st == "locs":
        sr = load(sid)
        for code in loc_codes(sr):
            if needs_plates(sr["locs"][code]):
                p = _gate(sid, 0, log)
                if p:
                    return p
                return _make_loc_unit(sid, 0, code, log) or {"_next": True, "stage": f"loc {code}"}
        mark(sid, 0, locs_pass=round(time.time()), locs_wanted=None)
        log("ภาพฉากครบแล้ว")
        return _ready(sid, log)
    return {"stage": st}


def _ready(sid, log):
    sr = mark(sid, 0, stage="ready")
    log("พร้อมทำตอนที่ 1" if not sr.get("episodes") else "พร้อมทำตอนต่อไป")
    if sr.get("auto") and not sr.get("episodes"):
        job, n = add_episode(sid)
        q = g("_drama_queue")
        if q:
            q(sid, job, n)
    return {"stage": "ready"}


# ---------- characters added after the bible ----------
MAX_CAST_ALL = 8  # a letter each, and every one costs a face (one meta.ai video)


def pending_looks(sr):
    return [c for c in sr.get("cast") or [] if c.get("look_pending")]


def add_cast(sid, name, role="", gender="", look="", voice="", secret=""):
    """A character the bible left out (the fiancé episode 2 needs, say) -> his cast row, with the next free letter.
    An English look is used as it is; a blank or Thai one (a hint) is written by meta.ai in the next set-up turn
    (look_pending), and so is a blank or Thai voice. His face is made like everyone else's: when an episode first
    uses him, or with the faces button."""
    name = (name or "").strip()
    if not name:
        raise ValueError("ใส่ชื่อตัวละคร")
    gn = genres.get(load(sid)["genre"])
    look, voice = (look or "").strip(), (voice or "").strip()
    look_ok = parse._is_english(look)
    voice_ok = bool(voice) and not parse.THAI.search(voice)
    if not gender and look_ok:
        gender = "f" if re.search(r"\b(woman|girl|lady|female)\b", look, re.I) else (
            "m" if re.search(r"\b(man|boy|male|gentleman)\b", look, re.I) else "")
    out = {}

    def f(sr):
        cast = sr.setdefault("cast", [])
        if len(cast) >= MAX_CAST_ALL:
            raise ValueError(f"เรื่องนี้มีตัวละครครบ {MAX_CAST_ALL} ตัวแล้ว")
        if any((c.get("name") or "").strip() == name for c in cast):
            raise ValueError(f"มีตัวละครชื่อ {name} อยู่แล้ว")
        used = {c.get("code") for c in cast}
        c = {"code": next(x for x in string.ascii_uppercase if x not in used), "name": name, "role": role,
             "secret": secret, "gender": gender, "look": look if look_ok else "",
             "voice": voice if voice_ok else genres.voice_for(gn, role, gender), "added": round(time.time())}
        if look_ok:
            c["look_short"] = prompting.look_short(look)
        elif look:
            c["look_hint"] = look
        if not voice_ok:
            c["voice_auto"] = True
            if voice:
                c["voice_hint"] = voice
        if not look_ok or c.get("voice_hint"):
            c["look_pending"] = True
        cast.append(c)
        out.update(c)
    update(sid, f)
    return out


def write_looks(sid, log=print):
    """meta.ai's chat writes the English look (and voice) of every character waiting for one -> their codes."""
    sr = load(sid)
    pend = pending_looks(sr)
    if not pend:
        return []
    gn = genres.get(sr["genre"])
    log("meta.ai เขียนหน้าตาและน้ำเสียงของ " + ", ".join(c["name"] for c in pend))
    txt = writers.chat(os.path.join(sdir(sid), "raw"), log).ask(prompts.cast_more(gn, sr, pend), "LOOKS_END", 240,
                                                                 "looks")
    got = parse.looks(txt, [(c["code"], c["name"]) for c in pend])
    done = []

    def f(s):
        for x in s.get("cast") or []:
            w = got.get(x["code"])
            if not (x.get("look_pending") and w):
                continue
            if not x.get("look"):
                x["look"] = w["look"]
                x["look_short"] = prompting.look_short(w["look"])
            if x.get("voice_auto") and w.get("voice"):
                x["voice"] = w["voice"]
            for k in ("look_pending", "look_hint", "voice_hint", "voice_auto"):
                x.pop(k, None)
            done.append(x["code"])
    update(sid, f)
    left = [c["name"] for c in pend if c["code"] not in done]
    if left:
        raise RuntimeError("อ่านหน้าตาของ " + ", ".join(left) + " จากคำตอบของ meta.ai ไม่ได้ — กดลองใหม่ "
                           "หรือใส่หน้าตาเป็นภาษาอังกฤษเอง")
    log("ได้หน้าตาและน้ำเสียงของ " + ", ".join(c["name"] for c in pend))
    return done


# ---------- faces ----------
def has_face(c):
    import library
    if not c.get("model_id"):
        return False
    m = library.get("model", int(c["model_id"]))
    return bool(m and library.photo_path(m))


def face_ref(c):
    """The photo attached for a character: the clean reference if there is one, else the model photo."""
    import library
    ref = os.path.join(library.PHOTOS, f"{c['model_id']}_ref.jpg")
    return ref if os.path.exists(ref) else library.photo_path(library.get("model", int(c["model_id"])))


def preset_model_ids():
    """Model ids the clip formats (tools/presets.json) point at. A format whose model does not exist yet must not
    silently start using a drama character's face, so new cast never takes one of these ids."""
    try:
        import stock
        presets = stock.PRESETS
    except Exception:
        try:
            with open(os.path.join(APP_DIR, "tools", "presets.json"), encoding="utf-8") as f:
                presets = json.load(f)
        except (OSError, ValueError):
            return set()
    out = set()
    for p in (presets or {}).values():
        try:
            out.add(int(p.get("model_id")))
        except (AttributeError, TypeError, ValueError):
            pass
    return out


def skip_reserved_model_ids():
    """Move the models table's AUTOINCREMENT counter past ids a format points at but no model has yet, so the
    next new model (a drama character) gets a free id. Nothing else in the table changes."""
    import library
    reserved = preset_model_ids()
    if not reserved:
        return
    c = library.db()
    try:
        have = {r[0] for r in c.execute("SELECT id FROM models")}
        row = c.execute("SELECT seq FROM sqlite_sequence WHERE name='models'").fetchone()
        seq = max([row[0] if row else 0, *have, 0])
        nxt = seq + 1
        while nxt in reserved and nxt not in have:
            nxt += 1
        if nxt - 1 > seq:
            if row:
                c.execute("UPDATE sqlite_sequence SET seq=? WHERE name='models'", (nxt - 1,))
            else:
                c.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('models', ?)", (nxt - 1,))
            c.commit()
    finally:
        c.close()


def make_face(sid, code, log=print):
    """One meta.ai portrait clip -> its clearest face frame -> the character's model photo (and series/<sid>/faces)."""
    import library
    sr = load(sid)
    gn = genres.get(sr["genre"])
    c = next(x for x in sr["cast"] if x["code"] == code)
    if c.get("look_pending") or not c.get("look"):
        raise RuntimeError(f"ยังไม่มีหน้าตาของ {c['name']} (รอ meta.ai เขียน หรือใส่เองเป็นภาษาอังกฤษ)")
    mid = c.get("model_id")
    if not (mid and library.get("model", int(mid))):
        skip_reserved_model_ids()
        mid = library.save("model", {"name": f"{c['name']} ({sr['title'][:20]})", "look": c["look"], "face": 1,
                                     "kind": "drama"})
        update(sid, lambda s: next(x for x in s["cast"] if x["code"] == code).__setitem__("model_id", mid))
    log(f"สร้างหน้าตัวละคร {c['name']}")
    d = os.path.join(sdir(sid), "faces")
    os.makedirs(d, exist_ok=True)
    quota._T.face = True
    try:
        clip = writers.video(prompting.face_prompt(c, sr.get("style2") or gn["style"], gn.get("era")), d, None, log)
    finally:
        quota._T.face = False
    out = os.path.join(d, f"{code}.jpg")
    info = faces.best_face(clip, out)
    if not info:
        from ..editkit import ff
        ff.run(["-ss", "2.0", "-i", clip, "-frames:v", "1", "-q:v", "2", out])
        info = {"t": 2.0, "score": 0, "faces": 0}
    with open(out, "rb") as f:
        library.set_photo(int(mid), f.read(), ".jpg")
    shutil.copyfile(out, os.path.join(library.PHOTOS, f"{mid}_ref.jpg"))

    def f(s):
        x = next(x for x in s["cast"] if x["code"] == code)
        x.update(model_id=mid, face=f"faces/{code}.jpg", face_t=info["t"], face_clip=os.path.basename(clip))
        x.pop("face_redo", None)
    update(sid, f)
    return out


# ---------- one episode ----------
def _load_ep(job_dir):
    with open(os.path.join(job_dir, "episode.json"), encoding="utf-8") as f:
        return json.load(f)


def save_ep(job_dir, ep):
    path = os.path.join(job_dir, "episode.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ep, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def cast_for_ep(sr):
    return [{"code": c["code"], "name": c["name"], "role": c.get("role", ""), "model_id": c.get("model_id"),
             "gender": c.get("gender", ""), "voice": c.get("voice", "")} for c in sr.get("cast") or []]


def _clip_ok(job_dir, s):
    return bool(s.get("clip")) and os.path.exists(os.path.join(job_dir, "clips", s["clip"]))


def _episode_step(job_dir, sid, n, a, log):
    sr = load(sid)
    if sr.get("stage") in ("pitch", "pick", "bible") or not sr.get("cast"):
        raise RuntimeError("ยังสร้างเรื่องไม่เสร็จ (เลือกพล็อตและทำไบเบิลก่อน)")
    mark(sid, n, paused=None, error=None)
    if pending_looks(sr):  # a character added for this episode gets his look before the script and the faces
        mark(sid, n, status="เขียนหน้าตาตัวละครใหม่")
        write_looks(sid, log)
        return {"_next": True, "stage": "looks"}
    if not os.path.exists(os.path.join(job_dir, "episode.json")):
        mark(sid, n, status="เขียนบท")
        e = _ep_entry(sr, n) or {}
        ep = write_script(job_dir, sid, n, a.get("idea") or e.get("idea") or "", log)
        mark(sid, n, title=ep["title"], status="ทำหน้าตัวละคร")
        return {"_next": True, "stage": "script"}
    ep = _load_ep(job_dir)
    by = {c["code"]: c for c in sr["cast"]}
    used = []
    for s in ep["shots"]:
        for code in [s["who"]] + list(s.get("in") or []):
            if code in by and code not in used:
                used.append(code)
    for code in used:
        if not has_face(by[code]):
            p = _gate(sid, n, log)
            if p:
                return p
            mark(sid, n, status=f"ทำหน้า {by[code]['name']}")
            try:
                make_face(sid, code, log)
            except RuntimeError as e:
                if LIMIT_RE.search(str(e)):
                    return pause(sid, n, "โควตา meta.ai ของวันนี้เต็ม", log)
                raise
            return {"_next": True, "stage": "face"}
    # the plates of the places the shots still to make stand in (one the script added has none yet)
    sr = load(sid)
    for code in dict.fromkeys(s.get("loc") for s in ep["shots"] if s.get("loc") and not _clip_ok(job_dir, s)):
        if needs_plates((sr.get("locs") or {}).get(code)):
            p = _gate(sid, n, log)
            if p:
                return p
            return _make_loc_unit(sid, n, code, log) or {"_next": True, "stage": f"loc {code}"}
    ep["cast"] = cast_for_ep(sr)
    total = len(ep["shots"])
    for k, s in enumerate(ep["shots"]):
        if not _clip_ok(job_dir, s):
            p = _gate(sid, n, log)
            if p:
                return p
            mark(sid, n, status=f"ช็อต {k + 1}/{total}")
            try:
                make_shot(job_dir, sid, ep, k, log)
            except RuntimeError as e:
                if LIMIT_RE.search(str(e)):
                    save_ep(job_dir, ep)
                    return pause(sid, n, "โควตา meta.ai ของวันนี้เต็ม", log)
                raise
            save_ep(job_dir, ep)
            return {"_next": True, "stage": f"shot {k + 1}/{total}"}
    r = _retake_next(job_dir, sid, n, ep, log)
    if r:
        return r
    mark(sid, n, status="ตัดต่อ")
    return finish(job_dir, sid, n, ep, log)


def write_script(job_dir, sid, n, idea, log):
    sr = load(sid)
    gn = genres.get(sr["genre"])
    cast = sr["cast"]
    locs = sr.get("locs") or {}
    target = int((sr.get("targets") or {}).get("shots") or sr.get("shots") or 15)
    codes = {c["code"] for c in cast}
    chat = writers.chat(os.path.join(job_dir, "raw"), log)
    log(f"meta.ai เขียนบทตอนที่ {n}")
    txt = chat.ask(prompts.episode(gn, sr, n, idea), "CAPTION_END", 360, "episode")
    e = parse.episode(txt, cast, locs)
    known = set(locs) | set(e["new_locs"])
    rep = e["report"]
    if rep["ratio"] < 0.8 or rep["usable"] < max(5, int(target * 0.7)):
        log(f"อ่านบทได้ {rep['usable']}/{rep['candidates']} บรรทัด ขอให้ meta.ai ส่งบล็อกช็อตใหม่")
        txt2 = chat.ask(prompts.repair(rep["bad"] or ["(บรรทัดไม่ครบ 10 ช่อง)"], target), "SHOTS_END", 300, "repair")
        shots2, rep2 = parse.shots2(txt2, cast, known)
        if rep2["usable"] > rep["usable"]:
            e["shots"], e["report"] = shots2, rep2
    if len(e["shots"]) < 3:
        raise RuntimeError("อ่านบทละครจากคำตอบของ meta.ai ไม่ได้ — กดลองใหม่")
    notes = []
    probs = doctor.lint(e["shots"], codes, target)
    if probs:
        log("ตรวจบทเจอ: " + " / ".join(probs[:3]) + (" …" if len(probs) > 3 else ""))
        txt3 = chat.ask(prompts.doctor(probs), "FIXNOTES_END", 300, "doctor")
        fixed, _ = parse.shots2(txt3, cast, known)
        if doctor.better(e["shots"], fixed, codes, target):
            e["shots"] = fixed
            notes = parse.lines_list(txt3, "FIXNOTES")
            log("ใช้บทที่แก้แล้ว")
    if e["new_locs"]:
        update(sid, lambda s: s.setdefault("locs", {}).update({k: v for k, v in e["new_locs"].items()
                                                               if k not in (s.get("locs") or {})}))
        sr = load(sid)
    all_locs = sr.get("locs") or {}
    title = e["title"]
    plan_t = next((o.get("title") for o in sr.get("outline") or [] if str(o.get("n")) == str(n)), "")
    if plan_t and (not title or (sr.get("title") and sr["title"] in title) or re.fullmatch(r"\s*ตอนที่\s*\d+\s*", title)):
        title = plan_t  # meta.ai often names the episode after the series; the season outline has its own name
    title = title or f"ตอนที่ {n}"
    ep = {"title": title, "hook": e["hook"] or e["shots"][0]["line"], "shots": e["shots"], "summary": e["summary"],
          "cliff": e["cliff"], "caption": e["caption"], "locations": {k: v.get("desc", "") for k, v in all_locs.items()},
          "cast": cast_for_ep(sr), "series": sid, "n": n, "engine": 2, "genre": sr["genre"], "look": look_of(sr),
          "style": (sr.get("style2") or {}).get("long") or sr.get("style", ""),
          "premise": f"ซีรีส์ \"{sr['title']}\" ตอนที่ {n}", "idea": idea, "lint": doctor.lint(e["shots"], codes, target),
          "doctor": notes, "parse": e["report"], "retakes_used": 0, "created": time.time()}
    os.makedirs(job_dir, exist_ok=True)
    save_ep(job_dir, ep)
    log(f"บทตอนที่ {n} \"{title}\": {len(ep['shots'])} ช็อต"
        + (f" (ยังเหลือ {len(ep['lint'])} ข้อที่ไม่ตรงกฎ)" if ep["lint"] else ""))
    return ep


def _loc_still(sid, loc):
    if not loc:
        return None
    p = os.path.join(sdir(sid), "locs", f"{loc}.jpg")
    return p if os.path.exists(p) else None


# ---------- places: plates ----------
def series_file(sid, rel):
    """A file a series refers to (relative to series/<sid>/), or None for a missing one or one outside it."""
    if not rel or not isinstance(rel, str):
        return None
    base = os.path.normpath(sdir(sid))
    p = os.path.normpath(os.path.join(base, rel))
    return p if p.startswith(base + os.sep) and os.path.isfile(p) else None


def loc_codes(sr):
    """The series' places in order: L1, L2, ... L10."""
    return sorted(sr.get("locs") or {}, key=lambda c: (int(re.sub(r"\D", "", c) or 0), c))


def _plates_score(pl):
    """Lower is better: plates missing first, then how much of them is faces."""
    return (len(faces.PLATES) - len(pl or {}), round(sum(float(x.get("faces") or 0) for x in (pl or {}).values()), 4))


def needs_plates(loc):
    """Does this place still want a plates clip? Not after an error (the owner retries), nor after PLATE_TRIES clips;
    yes when it has none, when the owner asked for new ones, or when its plates miss a side or show people."""
    if not loc or loc.get("plate_error"):
        return False
    if loc.get("plate_redo"):
        return True
    if int(loc.get("plate_tries") or 0) >= PLATE_TRIES:
        return False
    pl = loc.get("plates") or {}
    return not pl or _plates_score(pl)[0] > 0 or bool(loc.get("people_in_plate"))


def make_loc(sid, code, log=print):
    """One meta.ai clip of the empty place -> its plates in series/<sid>/locs/<code>/{wide,a,b}.jpg, the clip kept
    beside them. The new plates replace the old ones when the owner asked for new ones or when they are better
    (fewer missing, less face); people_in_plate flags plates that still show a face."""
    sr = load(sid)
    gn = genres.get(sr["genre"])
    loc = (sr.get("locs") or {}).get(code)
    if not loc:
        raise RuntimeError(f"ไม่มีสถานที่ {code} ในเรื่องนี้")
    tries = int(loc.get("plate_tries") or 0)
    strong = bool(loc.get("people_in_plate")) and not loc.get("plate_redo")
    d = os.path.join(sdir(sid), "locs", code)
    tmp = os.path.join(d, "new")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    log(f"ทำภาพฉาก {loc.get('name') or code}" + (" (ย้ำว่าห้ามมีคนในภาพ)" if strong else ""))
    quota._T.face = True  # counted with the faces: set-up work, not a shot of an episode
    try:
        clip = writers.video(prompting.place_prompt(loc, sr.get("style2") or gn["style"], gn.get("era"), strong=strong),
                             d, None, log)
    finally:
        quota._T.face = False
    got = faces.plates(clip, tmp)
    new = {k: {"file": f"locs/{code}/{k}.jpg", "t": v["t"], "faces": v["face_area"]} for k, v in got.items()}
    old = {k: v for k, v in (loc.get("plates") or {}).items() if series_file(sid, v.get("file"))}
    keep = bool(new) and (loc.get("plate_redo") or not old or _plates_score(new) < _plates_score(old))
    if keep:
        for k in faces.PLATES:
            dst = os.path.join(d, f"{k}.jpg")
            if k in got:
                os.replace(os.path.join(tmp, f"{k}.jpg"), dst)
            elif os.path.exists(dst):
                os.remove(dst)
        prev = series_file(sid, loc.get("plate_clip"))
        if prev and os.path.abspath(prev) != os.path.abspath(clip):
            os.remove(prev)
    else:
        os.remove(clip)
    shutil.rmtree(tmp, ignore_errors=True)
    kept = new if keep else old
    people = any(float(x.get("faces") or 0) > faces.EMPTY_AREA for x in kept.values())

    def f(s):
        x = s["locs"][code]
        if keep:
            x.update(plates=kept, plate_clip=f"locs/{code}/{os.path.basename(clip)}", plate_t=round(time.time()))
        x.update(people_in_plate=people or None, plate_tries=tries + 1, plate_error=None)
        x.pop("plate_redo", None)
    update(sid, f)
    if not new:
        log(f"อ่านภาพจากคลิปฉาก {loc.get('name') or code} ไม่ได้")
    elif people:
        log(f"ภาพฉาก {loc.get('name') or code} ยังมีคนติดมา" + (" จะลองอีกครั้ง" if tries + 1 < PLATE_TRIES else ""))
    else:
        log(f"ได้ภาพฉาก {loc.get('name') or code} ครบ {len(kept)} มุม" + ("" if keep else " (ใช้ชุดเดิมที่ดีกว่า)"))
    return kept


def _make_loc_unit(sid, n, code, log):
    """make_loc as one unit of the set-up (n=0) or of episode n: None when it is done, the paused result when the
    daily limit is hit. Any other meta.ai failure is kept on the place (plate_error) and the work goes on: its
    shots are made without a place photo until the owner retries."""
    if n:
        mark(sid, n, status=f"ทำภาพฉาก {code}")
    try:
        make_loc(sid, code, log)
    except (RuntimeError, OSError) as e:
        if LIMIT_RE.search(str(e)):
            return pause(sid, n, "โควตา meta.ai ของวันนี้เต็ม", log)
        log(f"ทำภาพฉาก {code} ไม่สำเร็จ ข้ามไปก่อน: {e}")
        update(sid, lambda s: s["locs"][code].update(plate_error=str(e)[:200]))
    return None


def clear_plate_errors(sid):
    """A retry (of the set-up or an episode) tries the places that failed again."""
    def f(s):
        for x in (s.get("locs") or {}).values():
            x.pop("plate_error", None)
    return update(sid, f)


def plate_sides(shots):
    """The plate each shot of an episode attaches: a WIDE shot the wide one; any other camera the side of the place
    behind its speaker. At each place the first speaker gets side a, the next b, the third a again, and a speaker
    keeps his side for the episode (shot / reverse shot: the camera on A sees one side, on B the other)."""
    seen, out = {}, []
    for s in shots:
        loc, who = s.get("loc") or "", s.get("who")
        if not loc:
            out.append(None)
            continue
        order = seen.setdefault(loc, [])
        if who not in order:
            order.append(who)
        out.append("wide" if (s.get("cam") or "").upper() == "WIDE" else "ab"[order.index(who) % 2])
    return out


def loc_photo(sid, code, side=None):
    """(path, plate) of the place photo a shot attaches, or (None, None). The plates first: the side the camera sees,
    then the other side, then the wide view (a WIDE shot: the wide view first); a plate with a face in it is
    skipped. A place without plates attaches its older still only when no face shows in it."""
    if not code:
        return None, None
    loc = (load(sid).get("locs") or {}).get(code) or {}
    pl = loc.get("plates") or {}
    order = ["wide", "a", "b"] if side in (None, "wide") else [side, "b" if side == "a" else "a", "wide"]
    for name in order:
        x = pl.get(name)
        p = series_file(sid, x.get("file")) if x else None
        if p and float(x.get("faces") or 0) <= faces.EMPTY_AREA:
            return p, name
    still = _loc_still(sid, code)
    if still:
        area = loc.get("still_faces")
        if area is None:
            area = faces.face_area(still)
            update(sid, lambda s: (s.get("locs") or {}).get(code, {}).__setitem__("still_faces", area))
        if area <= faces.EMPTY_AREA:
            return still, None
    return None, None


def make_shot(job_dir, sid, ep, k, log, safe=False):
    sr = load(sid)
    gn = genres.get(sr["genre"])
    s = ep["shots"][k]
    by = {c["code"]: c for c in sr["cast"]}
    loc = s.get("loc") or ""
    photo, plate = loc_photo(sid, loc, plate_sides(ep["shots"])[k])
    pr = prompting.shot_prompt(s, sr["cast"], sr.get("style2") or gn["style"], sr.get("locs") or {},
                               loc_photo=bool(photo), voice_for=lambda c: genres.voice_for(gn, c.get("role"), c.get("gender")),
                               era=gn.get("era"), safe=safe, plate=plate)
    photos = [face_ref(by[x]) for x in pr["photos"]] + ([photo] if pr["loc_photo"] else [])
    log(f"ช็อต {k + 1}/{len(ep['shots'])}: {by[s['who']]['name']} ({s.get('cam')}/{s.get('beat')}"
        + (f", ฉาก {loc} {PLATE_TH.get(plate, 'ภาพเดิม')}" if pr["loc_photo"] else "") + f", prompt {pr['len']} ตัวอักษร)")
    try:
        clip = writers.video(pr["text"], os.path.join(job_dir, "clips"), photos, log)
    except RuntimeError as e:
        if REFUSED_RE.search(str(e)) and not safe:
            log("meta.ai ไม่ยอมสร้างช็อตนี้ ลองใหม่โดยตัดคำบรรยายท่าทางออก")
            return make_shot(job_dir, sid, ep, k, log, safe=True)
        raise
    s["clip"] = os.path.basename(clip)
    s["prompt"] = {"len": pr["len"], "bytes": pr["bytes"], "levels": pr["levels"], "safe": safe}
    s.setdefault("takes", []).append({"clip": s["clip"], "t": round(time.time()), "len": pr["len"]})
    s["plate"] = plate if pr["loc_photo"] else None
    if loc:
        here = (load(sid).get("locs") or {}).get(loc) or {}
        if not here.get("plates") and not _loc_still(sid, loc):
            # a place without plates (they failed) keeps the frame of its first shot with the fewest faces; it is
            # attached later only if no face shows in it
            d = os.path.join(sdir(sid), "locs")
            os.makedirs(d, exist_ok=True)
            info = faces.emptiest(clip, os.path.join(d, f"{loc}.jpg"))
            if info:
                update(sid, lambda x: x.setdefault("locs", {}).setdefault(loc, {"name": loc, "desc": ""})
                       .update(still=f"locs/{loc}.jpg", still_faces=info["face_area"]))
        # the analysis compares shot heads with the photos attached: keep a copy of this shot's beside the clips
        s["loc_ref"] = (f"{loc}-{plate}.jpg" if plate else f"{loc}.jpg") if pr["loc_photo"] else ""
        if s["loc_ref"]:
            os.makedirs(os.path.join(job_dir, "locs"), exist_ok=True)
            shutil.copyfile(photo, os.path.join(job_dir, "locs", s["loc_ref"]))
    return clip


# ---------- QA: retakes ----------
BAD_FLAGS = ("no_speech", "line_off", "voice_off")


def _bad(r):
    fl = r.get("flags") or []
    return any(f in BAD_FLAGS or f.startswith("lang_") for f in fl) or (r.get("score") or 0) < 50


def _retake_next(job_dir, sid, n, ep, log):
    from ..editkit import analyze
    an = analyze.analyze_episode(job_dir, ep, log=log)
    changed = False
    for s, r in zip(ep["shots"], an):
        s["qa"] = {"score": r.get("score"), "flags": r.get("flags") or []}
        for t in s.get("takes") or []:
            if t["clip"] == s["clip"]:
                t["score"] = r.get("score")
        scored = [t for t in s.get("takes") or [] if t.get("score") is not None
                  and os.path.exists(os.path.join(job_dir, "clips", t["clip"]))]
        best = max(scored, key=lambda t: t["score"], default=None)
        if best and best["clip"] != s["clip"] and best["score"] > (r.get("score") or 0) + 5:
            log(f"ช็อต {s.get('id')}: เทคเดิมดีกว่า ({best['score']:.0f} > {r.get('score') or 0:.0f}) ใช้เทคเดิม")
            s["clip"] = best["clip"]
            changed = True
    if changed:
        save_ep(job_dir, ep)
        an = analyze.analyze_episode(job_dir, ep, log=log)
    cap = int((settings.get("quota") or {}).get("max_retakes", 3))
    if int(ep.get("retakes_used") or 0) >= cap:
        save_ep(job_dir, ep)
        return None
    cands = [(r.get("score") or 0, k) for k, (s, r) in enumerate(zip(ep["shots"], an))
             if _bad(r) and len(s.get("takes") or []) < 2]
    if not cands:
        save_ep(job_dir, ep)
        return None
    _, k = min(cands)
    p = _gate(sid, n, log)
    if p:
        return p
    r = an[k]
    log(f"ช็อต {k + 1} ไม่ผ่าน QA (คะแนน {r.get('score') or 0:.0f} {' '.join(r.get('flags') or [])}) ถ่ายใหม่")
    mark(sid, n, status=f"ถ่ายช็อต {k + 1} ใหม่")
    try:
        make_shot(job_dir, sid, ep, k, log)
    except RuntimeError as e:
        if LIMIT_RE.search(str(e)):
            save_ep(job_dir, ep)
            return pause(sid, n, "โควตา meta.ai ของวันนี้เต็ม", log)
        raise
    ep["retakes_used"] = int(ep.get("retakes_used") or 0) + 1
    save_ep(job_dir, ep)
    return {"_next": True, "stage": f"retake {k + 1}"}


# ---------- the edit ----------
def render_episode(job_dir, look, log):
    """edit/out/<look>.mp4 for this episode (studio.editkit), returned as the render report."""
    from ..editkit import motion, render
    try:
        return render.render(job_dir, look, log=log, replan=True)
    finally:
        motion.W.stop()


def set_credits(ep, credits):
    """The posted file's song credits (CC BY songs must be credited where the video is posted): kept on the episode
    and written under the caption the episode is posted with."""
    from ..editkit import songs
    ep["credits"] = list(credits or [])
    ep["caption"] = songs.with_credits(ep.get("caption") or "", ep["credits"])


def finish(job_dir, sid, n, ep, log):
    from ..editkit import ff
    sr = load(sid)
    look = look_of(sr)
    rep = render_episode(job_dir, look, log)
    final = os.path.join(job_dir, "final.mp4")
    shutil.copyfile(rep["path"], final)
    cover = os.path.join(job_dir, "cover.jpg")
    try:  # the hook card at its fullest: the cover carries the look's own typography
        ff.run(["-ss", "1.7", "-i", final, "-frames:v", "1", "-q:v", "2", cover])
    except Exception as e:
        log(f"ทำภาพปกไม่ได้: {e}")
    try:
        from .. import previews
        previews.offer(look, rep["path"], at=2.0, log=log)
    except Exception:
        pass
    ep.update(video="final.mp4", cover="cover.jpg" if os.path.exists(cover) else None, out=look,
              render={k: rep.get(k) for k in ("size_mb", "dur", "lufs", "music_under_lu", "fits")}, done=time.time())
    set_credits(ep, rep.get("credits"))
    save_ep(job_dir, ep)
    mark(sid, n, status=DONE, title=ep["title"], summary=ep.get("summary", ""), cliff=ep.get("cliff", ""),
         video="final.mp4", cover=ep.get("cover"), duration=round(float(rep.get("dur") or 0), 1), look=look,
         paused=None, error=None)
    note(f"ซีรีส์ {sr['title']} ตอนที่ {n} เสร็จ ({rep.get('dur', 0):.0f} วิ ลุค {look})")
    return {"video": final, "episode": {"n": n, "title": ep["title"], "look": look}}


# ---------- ticker: resume paused and interrupted work ----------
def busy(job):
    return any(t["kind"] == "drama" and t["args"].get("job") == job and t["status"] in ("queued", "running")
               for t in list((g("tasks") or {}).values()))


def queue(sid, job, n):
    q = g("_drama_queue")
    if not q:
        return None
    if g("job_dir"):
        g("job_dir")(job)
    return q(sid, job, n)


def resume_interrupted():
    """Work listed in running.json that no task carries any more (the app restarted mid-way): queue it again."""
    out = []
    for job, r in list(_running().items()):
        if busy(job):
            continue
        try:
            load(r["series"])
        except (OSError, ValueError):
            _run_drop(job)
            continue
        queue(r["series"], job, int(r.get("n") or 0))
        note(f"ทำซีรีส์ต่อหลังรีสตาร์ต: {job}")
        out.append(job)
    return out


def resume_paused():
    """Paused episodes (and a paused set-up making faces or plates) go on once the quota policy allows a video."""
    out = []
    ok, _ = quota.drama_allowed(1)
    if not ok:
        return out
    root = series_root()
    if not os.path.isdir(root):
        return out
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".json"):
            continue
        try:
            sr = load(fn[:-5])
        except (OSError, ValueError):
            continue
        if sr.get("engine") != 2:
            continue
        if sr.get("paused") and sr.get("stage") in ("faces", "locs") and not busy(setup_job(sr["id"])):
            mark(sr["id"], 0, paused=None)
            queue(sr["id"], setup_job(sr["id"]), 0)
            out.append(setup_job(sr["id"]))
        for e in sr.get("episodes") or []:
            if e.get("paused") and e.get("status") != DONE and not busy(e["job"]):
                mark(sr["id"], e["n"], paused=None, status="รอคิว")
                queue(sr["id"], e["job"], e["n"])
                out.append(e["job"])
    return out


def resume_looks():
    """A character added while the set-up was busy on its last turn (or before a restart) still gets his look:
    queue the set-up again. Not after an error (the owner presses retry) and only chat, so no quota check."""
    out = []
    root = series_root()
    if not os.path.isdir(root):
        return out
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".json"):
            continue
        try:
            sr = load(fn[:-5])
        except (OSError, ValueError):
            continue
        if sr.get("engine") != 2 or sr.get("error") or sr.get("stage") not in CAST_STAGES:
            continue
        job = setup_job(sr["id"])
        if pending_looks(sr) and not busy(job):
            queue(sr["id"], job, 0)
            out.append(job)
    return out


def _tick():
    time.sleep(45)
    try:
        resume_interrupted()
    except Exception as e:
        print("story ticker (restart):", e, flush=True)
    while True:
        for fn in (resume_paused, resume_looks):
            try:
                fn()
            except Exception as e:
                print("story ticker:", e, flush=True)
        time.sleep(300)


def start_ticker():
    """Not on the dev server (AC_NO_TICKERS) and never with the fake meta.ai: nothing there may start by itself."""
    if os.environ.get("AC_NO_TICKERS") == "1" or writers.fake():
        return False
    threading.Thread(target=_tick, daemon=True, name="story-ticker").start()
    return True
