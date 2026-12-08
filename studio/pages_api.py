"""Routes behind the studio's remaining menus: Voice, Clone (choosing a source clip), Library (music, sound
effects, fonts) and Creator Hub (what did well, by format, story angle, look and hook). Everything here reads; the
only writes are the owner's own music files (upload, and "remove" moves a file aside, it never deletes).
Files are addressed by ids and indexes, never by a path from the browser."""
import json, os, re, time

from flask import abort, jsonify, request, send_file

from . import APP_DIR, CACHE, FONTS, g
from .routes import bp

MOOD_TH = {"palace": "วังจีนโบราณ", "power": "ทรงพลัง เอาคืน", "romance": "โรแมนติก", "comedy": "ตลก น่ารัก",
           "horror": "สยองขวัญ", "mystery": "ลึกลับ สืบสวน", "lakorn": "ละครไทย", "tension": "ตึงเครียด",
           "product_fun": "สินค้า สนุก", "product_chill": "สินค้า ชิล", "product_hype": "สินค้า เร้าใจ",
           "product_luxe": "สินค้า หรู"}
SFX_TH = {"impact": "กระแทก", "boom": "บูมหนัก", "whoosh": "วูชขึ้น", "whoosh_down": "วูชลง", "swoosh": "สวูชสั้น",
          "shutter": "ชัตเตอร์", "riser": "เร่งขึ้น", "stinger": "ปิดฉากค้าง", "heartbeat": "หัวใจเต้น", "gong": "ฆ้อง",
          "ting": "ติ๊ง", "pop": "ป๊อป", "boing": "ดึ๋ง", "scratch": "แผ่นครูด", "taiko": "กลองไทโกะ", "glitch": "กลิตช์",
          "sparkle": "ประกาย", "tick": "ติ๊กนาฬิกา", "flash": "แฟลช",
          "sword": "ดาบ", "kungfu": "หมัด เตะ", "door": "ประตู", "paper": "กระดาษ", "cloth": "ผ้าเสียดสี",
          "cup": "ถ้วยชา", "thunder": "ฟ้าร้อง", "comedy": "การ์ตูนตลก"}
SFX_USE = {"impact": "ฮุกเปิดคลิป ซูมกระแทก", "boom": "จุดพลิก", "whoosh": "เปลี่ยนฉาก", "whoosh_down": "ภาพหล่นลง",
           "swoosh": "ป้ายเลื่อนเข้า", "shutter": "การ์ดชื่อตัวละคร", "riser": "ก่อนจุดพลิก", "stinger": "ปมค้างท้ายตอน",
           "heartbeat": "ฉากลุ้น", "gong": "ฉากวังจีน", "ting": "ป้ายจุดเด่น", "pop": "สติกเกอร์เด้ง", "boing": "มุกตลก",
           "scratch": "หยุดมุก", "taiko": "ฉากต่อสู้ เปิดตัว", "glitch": "ลุคเทค", "sparkle": "ของสวย ของหรู",
           "tick": "นับถอยหลัง", "flash": "แฟลชขาว",
           "sword": "ชักดาบ ฟันดาบ", "kungfu": "ต่อย เตะ ปะทะ", "door": "เปิด ปิด ถีบประตู", "paper": "คลี่ม้วนหนังสือ จดหมาย",
           "cloth": "ขยับตัว สะบัดแขนเสื้อ", "cup": "วางถ้วยชา", "thunder": "ฟ้าร้อง พายุ", "comedy": "มุกตลกแบบการ์ตูน"}
# fonts: file stem -> (family as shown, group, what it is used for)
FONT_INFO = {
    "Prompt": ("Prompt", "อ่านง่าย", "ซับและพาดหัวคลิปสินค้า"),
    "Kanit": ("Kanit", "หนา ชัด", "พาดหัวตัวใหญ่ ซับละคร"),
    "Mitr": ("Mitr", "หนา ชัด", "พาดหัวลุคข่าว"),
    "Itim": ("Itim", "น่ารัก", "สติกเกอร์ ลุคพาสเทล"),
    "Mali": ("Mali", "น่ารัก", "ซับลุคตลก ลุคพาสเทล"),
    "Sriracha": ("Sriracha", "ลายมือ", "คำโปรย"),
    "Pattaya": ("Pattaya", "ลายมือ", "โลโก้ ตัวเขียน"),
    "Trirong": ("Trirong", "หรู มีหัว", "ชื่อเรื่องซีรีส์ การ์ดชื่อตัวละคร"),
    "Taviraj": ("Taviraj", "หรู มีหัว", "ลุคแบล็กโกลด์"),
    "Charmonman": ("Charmonman", "พู่กันไทย", "ชื่อเรื่องละครไทย"),
    "Srisakdi": ("Srisakdi", "พู่กันไทย", "ละครย้อนยุคไทย"),
    "ChakraPetch": ("Chakra Petch", "เทค", "ลุคนีออน เทค"),
    "BaiJamjuree": ("Bai Jamjuree", "เทค", "ลุคมินิมอล"),
    "MaShanZheng": ("Ma Shan Zheng", "พู่กันจีน", "ตราประทับ ชื่อเรื่องวังจีน"),
    "ZhiMangXing": ("Zhi Mang Xing", "พู่กันจีน", "ตัวอักษรจีนลายพู่กัน"),
}
WEIGHT = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700, "ExtraBold": 800, "Black": 900}
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
AUDIO_MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".flac": "audio/flac"}
MAX_UPLOAD = 40 * 1024 * 1024


def _sound():
    from .editkit import sound
    return sound


def _mood_or_404(mood):
    if mood not in _sound().MOODS:
        abort(404)
    return mood


# ---------- Library: music ----------
def _looks_by_mood():
    from . import looks
    out = {}
    for lk in looks.all_looks():
        try:
            mood = ((looks.load(lk["id"]).get("audio") or {}).get("music") or {}).get("mood")
        except Exception:
            mood = None
        if mood:
            out.setdefault(mood, []).append(lk["label"])
    return out


@bp.get("/api/studio/assets/music")
def assets_music():
    snd = _sound()
    used = _looks_by_mood()
    moods = []
    for m in snd.MOODS:
        files = []
        for i, p in enumerate(snd.own_music(m)):
            try:
                size = round(os.path.getsize(p) / 1048576, 1)
            except OSError:
                size = None
            files.append({"i": i, "name": os.path.basename(p), "size_mb": size, "url": f"/api/studio/assets/music/{m}/file/{i}"})
        moods.append({"id": m, "label": MOOD_TH.get(m, m), "looks": used.get(m, []), "files": files,
                      "sample": f"/api/studio/assets/music/{m}/sample.wav"})
    return jsonify({"moods": moods, "folder": os.path.join(snd.MUSIC_DIR, "<mood>")})


@bp.get("/api/studio/assets/music/<mood>/sample.wav")
def assets_music_sample(mood):
    """20 seconds of the bed the studio makes for this mood (what plays when there is no file of the owner's)."""
    snd = _sound()
    _mood_or_404(mood)
    path = os.path.join(snd.MUSIC_CACHE, f"sample_{mood}_v2.wav")
    if not os.path.exists(path):
        os.makedirs(snd.MUSIC_CACHE, exist_ok=True)
        snd.write_wav(path, snd._bed(mood, 20, seed=1))
    return send_file(path, mimetype="audio/wav", conditional=True, max_age=3600)


def _own_file(mood, i):
    files = _sound().own_music(_mood_or_404(mood))
    if not 0 <= i < len(files):
        abort(404)
    return files[i]


@bp.get("/api/studio/assets/music/<mood>/file/<int:i>")
def assets_music_file(mood, i):
    p = _own_file(mood, i)
    return send_file(p, mimetype=AUDIO_MIME.get(os.path.splitext(p)[1].lower(), "application/octet-stream"), conditional=True)


def safe_name(name):
    """A file name that is safe to keep in the music folder: its own base name, plain characters, an audio type."""
    base = os.path.basename((name or "").replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    ext = ext.lower()
    if ext not in AUDIO_EXT:
        return None
    stem = re.sub(r"[^0-9A-Za-z฀-๿ _.()-]+", "", stem).strip(" .")[:60] or "music"
    return stem + ext


@bp.post("/api/studio/assets/music/<mood>")
def assets_music_upload(mood):
    snd = _sound()
    _mood_or_404(mood)
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "เลือกไฟล์เพลงก่อน"}), 400
    name = safe_name(f.filename)
    if not name:
        return jsonify({"error": "รับเฉพาะไฟล์ mp3, wav, m4a, ogg, flac"}), 400
    if request.content_length and request.content_length > MAX_UPLOAD + 65536:
        return jsonify({"error": "ไฟล์ใหญ่เกิน 40 MB"}), 413
    d = os.path.join(snd.MUSIC_DIR, mood)
    os.makedirs(d, exist_ok=True)
    stem, ext = os.path.splitext(name)
    dst, k = os.path.join(d, name), 2
    while os.path.exists(dst):
        dst, k = os.path.join(d, f"{stem} ({k}){ext}"), k + 1
    tmp = dst + ".part"
    n = 0
    with open(tmp, "wb") as out:
        while True:
            chunk = f.stream.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > MAX_UPLOAD:
                out.close()
                os.remove(tmp)
                return jsonify({"error": "ไฟล์ใหญ่เกิน 40 MB"}), 413
            out.write(chunk)
    os.replace(tmp, dst)
    return jsonify({"ok": True, "name": os.path.basename(dst)})


@bp.post("/api/studio/assets/music/<mood>/remove")
def assets_music_remove(mood):
    """Move one of the owner's files out of use (into music/_removed/<mood>/); nothing is deleted."""
    snd = _sound()
    a = request.get_json(force=True, silent=True) or {}
    try:
        i = int(a.get("i"))
    except (TypeError, ValueError):
        abort(400)
    p = _own_file(mood, i)
    if a.get("name") and a["name"] != os.path.basename(p):
        return jsonify({"error": "รายการเพลงเปลี่ยนไปแล้ว ลองรีเฟรชหน้า"}), 409
    d = os.path.join(snd.MUSIC_DIR, "_removed", mood)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, time.strftime("%Y%m%d-%H%M%S_") + os.path.basename(p))
    os.replace(p, dst)
    return jsonify({"ok": True, "moved_to": os.path.relpath(dst, APP_DIR)})


# ---------- Library: sound effects and fonts ----------
def _pro_src(folder):
    """Where a folder's pro_* files come from, as the LICENSES.txt the sound kit wrote there says."""
    try:
        with open(os.path.join(folder, "LICENSES.txt"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "Sonniss"
    return " / ".join(s for s, key in (("Sonniss", "Sonniss"), ("VCSL (CC0)", "VCSL")) if key in text) or "Sonniss"


def _sfx_src(path, pro=None):
    b = os.path.basename(path).lower()
    if b.startswith("pro_"):
        return pro or _pro_src(os.path.dirname(path))
    return "Kenney (CC0)" if b.startswith("kenney-") else "Mixkit" if b.startswith("mixkit-") else "ของคุณ"


@bp.get("/api/studio/assets/sfx")
def assets_sfx():
    snd = _sound()
    out = []
    for k in list(snd.SFX) + [a for a in snd.ALIAS if a not in snd.SFX]:  # the made effects, then the foley names
        files = snd.sfx_files(k)
        pro = _pro_src(os.path.dirname(files[0])) if files else None
        out.append({"id": k, "label": SFX_TH.get(k, k), "use": SFX_USE.get(k, ""), "url": f"/api/studio/assets/sfx/{k}.wav",
                    "files": [{"i": i, "name": os.path.basename(f), "src": _sfx_src(f, pro),
                               "url": f"/api/studio/assets/sfx/{k}/{i}.wav"} for i, f in enumerate(files)]})
    return jsonify({"sfx": out, "folder": os.path.relpath(snd.SFX_USER, os.path.dirname(APP_DIR))})


@bp.get("/api/studio/assets/sfx/<name>.wav")
def assets_sfx_file(name):
    """The effect made by the studio itself (what plays when a name has no recorded file)."""
    snd = _sound()
    if name not in snd.NAMES:
        abort(404)
    p = os.path.join(snd.SFX_DIR, f"{name}.wav")
    if name in snd.SFX:
        snd.made_sfx(name)  # makes and caches it the first time
    elif not os.path.exists(p):  # a foley name: the made effect it borrows, at its own level
        snd.write_wav(p, snd.standin(name))
    return send_file(p, mimetype="audio/wav", conditional=True, max_age=86400)


@bp.get("/api/studio/assets/sfx/<name>/<int:i>.wav")
def assets_sfx_recorded(name, i):
    """One recorded effect, prepared the way the editor uses it (trimmed, matched in loudness)."""
    snd = _sound()
    if name not in snd.NAMES or not 0 <= i < len(snd.sfx_files(name)):
        abort(404)
    try:
        p = snd.user_sfx_path(name, i)
    except Exception:
        abort(404)
    return send_file(p, mimetype="audio/wav", conditional=True, max_age=3600)


@bp.get("/api/studio/assets/fonts")
def assets_fonts():
    out = []
    try:
        names = sorted(os.listdir(FONTS))
    except OSError:
        names = []
    for fn in names:
        m = re.fullmatch(r"([A-Za-z]+)-([A-Za-z]+)\.ttf", fn)
        if not m:
            continue
        fam, group, use = FONT_INFO.get(m.group(1), (m.group(1), "อื่นๆ", ""))
        out.append({"file": fn, "family": fam, "weight": WEIGHT.get(m.group(2), 400), "style": m.group(2),
                    "group": group, "use": use, "url": f"/studio/fonts/{fn}"})
    lic = os.path.isdir(os.path.join(FONTS, "licenses"))
    return jsonify({"fonts": out, "license": "SIL Open Font License (OFL)" if lic else ""})


# ---------- Voice ----------
def _analysis(job_dir):
    try:
        with open(os.path.join(job_dir, "edit", "analysis.json"), encoding="utf-8") as f:
            return (json.load(f) or {}).get("shots") or {}
    except (OSError, ValueError):
        return {}


@bp.get("/api/studio/voices")
def voices():
    """Each series' cast voices (the description meta.ai is given) and, per finished episode, every line's pitch
    against that character's usual pitch; plus how each product clip format gets its voice."""
    from .series_api import SID_RE, _face_url, _job_dir
    from .story import engine
    series = []
    root = engine.series_root()
    for fn in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
        if not (fn.endswith(".json") and SID_RE.match(fn[:-5])):
            continue
        try:
            sr = engine.load(fn[:-5])
        except (OSError, ValueError):
            continue
        if sr.get("engine") != 2:
            continue
        sid = sr["id"]
        cast = [{"code": c.get("code"), "name": c.get("name"), "role": c.get("role"), "gender": c.get("gender"),
                 "voice": c.get("voice") or "", "face_url": _face_url(sid, c)} for c in sr.get("cast") or [] if c.get("code")]
        names = {c["code"]: c["name"] for c in cast}
        eps = []
        for e in sr.get("episodes") or []:
            d = _job_dir(e["job"])
            try:
                with open(os.path.join(d, "episode.json"), encoding="utf-8") as f:
                    ep = json.load(f)
            except (OSError, ValueError):
                continue
            an = _analysis(d)
            lines = []
            for k, s in enumerate(ep.get("shots") or []):
                r = an.get(s.get("clip") or "") or {}
                fl = (s.get("qa") or {}).get("flags") or r.get("flags") or []
                has = bool(s.get("clip")) and os.path.exists(os.path.join(d, "clips", s["clip"]))
                lines.append({"k": k, "n": s.get("n") or k + 1, "who": s.get("who"), "name": names.get(s.get("who"), s.get("who") or ""),
                              "line": s.get("line") or "", "f0": r.get("f0"), "dev": r.get("voice_dev"), "flags": fl,
                              "score": (s.get("qa") or {}).get("score"),
                              "thumb": f"/api/studio/series/{sid}/ep/{e['n']}/shot/{k}.jpg" if has else None})
            eps.append({"n": e["n"], "title": e.get("title") or ep.get("title"), "status": e.get("status"),
                        "analysed": bool(an), "lines": lines})
        series.append({"id": sid, "title": sr.get("title"), "cast": cast, "episodes": eps})
    return jsonify({"series": series, "formats": _formats()})


def _formats():
    try:
        import stock, library
        presets, styles = stock.PRESETS, stock.STYLES
        models = {int(m["id"]): m for m in library.models()}
    except Exception:
        return []
    out = []
    for s in styles:
        p = presets.get(s["key"]) or {}
        v = str(p.get("voice") or "")
        mid = p.get("model_id")
        m = models.get(int(mid)) if str(mid or "").isdigit() else None
        out.append({"key": s["key"], "label": s["label"], "source": "meta" if v == "meta" else "tts" if v else "meta",
                    "tts": v.split(":", 1)[1] if v.startswith("google:") else None, "voice_style": p.get("voice_style") or "",
                    "model": (m or {}).get("name"), "model_kind": (m or {}).get("kind"),
                    "model_missing": bool(mid) and not m, "model_id": mid})
    return out


# ---------- Clone: the clips worth copying ----------
def _stats_by_clip():
    """(batch, idx) -> summed numbers of its posts: views, interactions, orders, clicks."""
    out = {}
    try:
        import stats
        c = stats.db()
        for r in c.execute("""SELECT p.batch, p.idx, s.views, s.interactions, s.orders, s.clicks, s.commission
                              FROM posts p JOIN post_stats s ON s.post_id = p.id"""):
            k = (r["batch"], int(r["idx"] or 0))
            x = out.setdefault(k, {"views": None, "interactions": 0, "orders": 0, "clicks": 0, "commission": 0.0})
            if r["views"] is not None:
                x["views"] = (x["views"] or 0) + r["views"]
            for f in ("interactions", "orders", "clicks"):
                x[f] += r[f] or 0
            x["commission"] += r["commission"] or 0.0
        c.close()
    except Exception:
        pass
    return out


def _format_of(settings):
    """The clip format (stock.STYLES key) a batch was made with: its own record, else the preset it matches."""
    key = (settings or {}).get("style")
    try:
        import stock
        if key in stock.PRESETS:
            return key
        for k, p in stock.PRESETS.items():
            if all(str((settings or {}).get(f) or "") == str(p.get(f) or "") for f in ("model_id", "voice", "voice_style")):
                return k
    except Exception:
        pass
    return None


def _labels():
    try:
        import stock
        styles = {s["key"]: s["label"] for s in stock.STYLES}
    except Exception:
        styles = {}
    try:
        import meta   # the story angles live with the prompts (importing it does not open Chrome)
        angles = {t["key"]: t["label"] for t in meta.STORY_TYPES}
    except Exception:
        angles = {}
    return styles, angles


@bp.get("/api/studio/clone/sources")
def clone_sources():
    """Finished product clips, the ones that did best first (views, then orders), then the newest."""
    from .library import index
    items, _ = index.snapshot()
    st = _stats_by_clip()
    styles, angles = _labels()
    batches = {}
    out = []
    for it in items:
        if it["src"] != "batch" or it["tab"] != "works":
            continue
        b = batches.get(it["bid"])
        if b is None:
            try:
                with open(os.path.join(index._dirs()[0], it["bid"], "batch.json"), encoding="utf-8") as f:
                    b = json.load(f)
            except (OSError, ValueError):
                b = {}
            batches[it["bid"]] = b
        bi = (b.get("items") or [])[it["idx"]] if it["idx"] < len(b.get("items") or []) else {}
        fmt = _format_of(b.get("settings"))
        x = st.get((it["bid"], it["idx"])) or {}
        out.append({"id": it["id"], "bid": it["bid"], "idx": it["idx"], "title": it["title"], "creator": it["creator"],
                    "thumb": f"/api/studio/library/thumb/{it['id']}.jpg", "dur": it.get("dur"), "status": it["status"],
                    "status_th": it["status_th"], "look": it.get("look"), "format": fmt, "format_label": styles.get(fmt, ""),
                    "angle": bi.get("angle"), "angle_label": angles.get(bi.get("angle"), bi.get("angle") or ""),
                    "views": x.get("views"), "orders": x.get("orders") or 0, "interactions": x.get("interactions") or 0,
                    "t": it["t"]})
    out.sort(key=lambda r: (-(r["views"] or -1), -r["orders"], -r["t"]))
    lim = max(1, min(240, int(request.args.get("limit") or 120)))
    return jsonify({"items": out[:lim], "total": len(out), "with_stats": sum(1 for r in out if r["views"] is not None)})


# ---------- Creator Hub: what did well ----------
@bp.get("/api/studio/hub/performance")
def hub_performance():
    """Posted clips grouped by format, story angle and look, with their views and orders; and the best hooks."""
    from .library import index
    st = _stats_by_clip()
    styles, angles = _labels()
    items, _ = index.snapshot()
    by = {"format": {}, "angle": {}, "look": {}}
    hooks = []
    batches = {}
    counted = 0
    for it in items:
        if it["src"] != "batch" or it["tab"] != "works" or it["status"] != "posted":
            continue
        x = st.get((it["bid"], it["idx"])) or {}
        if x.get("views") is None:
            continue
        counted += 1
        b = batches.get(it["bid"])
        if b is None:
            try:
                with open(os.path.join(index._dirs()[0], it["bid"], "batch.json"), encoding="utf-8") as f:
                    b = json.load(f)
            except (OSError, ValueError):
                b = {}
            batches[it["bid"]] = b
        bi = (b.get("items") or [])[it["idx"]] if it["idx"] < len(b.get("items") or []) else {}
        keys = {"format": _format_of(b.get("settings")) or "other", "angle": bi.get("angle") or "other",
                "look": it.get("look") or "classic"}
        for dim, key in keys.items():
            gx = by[dim].setdefault(key, {"key": key, "clips": 0, "views": 0, "orders": 0, "interactions": 0, "best": None})
            gx["clips"] += 1
            gx["views"] += x["views"]
            gx["orders"] += x.get("orders") or 0
            gx["interactions"] += x.get("interactions") or 0
            if not gx["best"] or x["views"] > gx["best"]["views"]:
                gx["best"] = {"id": it["id"], "title": it["title"], "views": x["views"]}
        if it.get("hook"):
            hooks.append({"id": it["id"], "hook": index.hook_text(it["hook"]), "title": it["title"], "views": x["views"],
                          "orders": x.get("orders") or 0, "thumb": f"/api/studio/library/thumb/{it['id']}.jpg"})
    from . import looks
    look_label = {lk["id"]: lk["label"] for lk in looks.all_looks()}
    label = {"format": lambda k: styles.get(k) or ("อื่นๆ" if k == "other" else k),
             "angle": lambda k: angles.get(k) or ("ไม่ระบุ" if k == "other" else k),
             "look": lambda k: "แบบเดิม" if k == "classic" else look_label.get(k, k)}
    groups = {}
    for dim, d in by.items():
        rows = []
        for gx in d.values():
            gx["label"] = label[dim](gx["key"])
            gx["avg"] = round(gx["views"] / gx["clips"]) if gx["clips"] else 0
            rows.append(gx)
        groups[dim] = sorted(rows, key=lambda r: -r["avg"])
    hooks.sort(key=lambda h: -h["views"])
    try:
        import stats
        c = stats.db()
        upd = c.execute("SELECT MAX(fb_updated) FROM post_stats").fetchone()[0]
        c.close()
    except Exception:
        upd = None
    return jsonify({"counted": counted, "groups": groups, "hooks": hooks[:12], "updated": upd})
