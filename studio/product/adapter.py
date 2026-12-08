"""Product reels in a look. Turns a finished classic job (jobs/<batch>-NNN) into a cutlist that editkit.render draws:
the same footage and the same meta.ai voice, with a new edit on top (grade, camera moves, a real headline, scene
stickers, word-timed Thai subtitles, an end card with the product photo, music and sound effects).

Reads, never writes: base.mp4 (the cut footage, 30 fps), voice.wav (meta.ai's speech for the whole clip), cuts.txt
(where one shot ends and the next starts), timeline.json (spoken lines and their short labels), script.json
(headlines A/B/C), shopee.json (title, rating), product.jpg, final.mp4 (only its length: every look is exactly as
long as the classic clip). Writes edit/cutlist_<look>[_B|_C].json, edit/faces.json and edit/voice_words.json."""
import hashlib, json, os, re

from .. import looks
from ..editkit import ff, motion, textkit
from . import safety

VERSION = 1
FPS = 30
W, H = 1080, 1920
SLOT_TOP, SLOT_LOW = 250, 1030   # top y of a sticker: above the face, or under the chin
HOOK_H, LABEL_H = 600, 300       # card sizes (the drawn part starts at the top of the card)
HOOK_MAX, SAFE_BOTTOM = 480, 1520  # tallest drawn headline stack; lowest y anything may reach (Reels UI below)
TAIL = 0.8                       # pipeline.TAIL: voice end -> clip end when there is no end card
HEADLINES = "ABC"


def frames(sec):
    return int(round(sec * FPS))


def _json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _sig(path):
    st = os.stat(path)
    return f"{st.st_size}-{int(st.st_mtime)}"


# ---------- text ----------
def split_hook(hook):
    """'kicker | main with [keyword] | answer' (the classic headline format) -> {kicker, main, answer}.
    Two parts = main | answer; plain text = main only. Only the first [keyword] stays marked."""
    parts = [p.strip() for p in (hook or "").split("|") if p.strip()]
    if len(parts) >= 3:
        k, m, a = parts[:3]
    elif len(parts) == 2:
        k, m, a = "", parts[0], parts[1]
    else:
        k, m, a = "", (parts[0] if parts else ""), ""
    clean = lambda s: s.replace("[", "").replace("]", "")
    first = re.search(r"\[[^\]]+\]", m)
    m = (clean(m[:first.start()]) + first.group(0) + clean(m[first.end():])) if first else clean(m)
    return {"kicker": clean(k), "main": m.strip(), "answer": clean(a)}


def hook_keywords(hook):
    return [w.strip() for w in re.findall(r"\[([^\]]+)\]", hook or "") if w.strip()]


def short_name(title, n=34):
    """A product title cut down to a readable caption: brackets, emoji and hashtags out, cut between words."""
    t = re.sub(r"[\[\(【].*?[\]\)】]", " ", title or "")
    t = re.sub(r"#\S+", " ", t)
    t = re.sub(r"[^\w\s.+&%/฀-๿-]", " ", t)  # keep Thai vowel and tone marks
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= n:
        return t
    cut = t[:n]
    sp = cut.rfind(" ")
    if sp >= n * 0.5:
        return cut[:sp].strip()
    try:  # no space to cut at: cut between Thai words
        out = ""
        for w, _ in motion.segment([t])[0]:
            if len(out + w) > n:
                break
            out += w
        return out.strip() or cut
    except Exception:
        return cut


def _visible(s):
    return len(re.sub(r"[ัิ-ฺ็-๎\s!?.]", "", s or ""))


# ---------- footage ----------
def shot_lengths(job_dir):
    """Seconds of each shot in base.mp4 (the tseg files cuts.txt joins), and base.mp4's length. One shot when the
    pieces are missing or do not add up."""
    base = os.path.join(job_dir, "base.mp4")
    total = ff.duration(base)
    lens = []
    p = os.path.join(job_dir, "cuts.txt")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*file\s+'([^']+)'", line)
                if not m:
                    continue
                seg = os.path.join(job_dir, m.group(1))
                if not os.path.exists(seg):
                    lens = []
                    break
                lens.append(ff.duration(seg))
    if not lens or abs(sum(lens) - total) > 0.3:
        return [total], total
    return lens, total


def classic_frames(job_dir, tl):
    """Length of the classic clip in frames: final.mp4 when it exists, else pipeline.compose's own rule."""
    for f in ("final__classic.mp4", "final.mp4"):
        p = os.path.join(job_dir, f)
        if os.path.exists(p):
            d = ff.duration(p)
            if d > 1:
                return frames(d)
    cues = tl.get("cues") or []
    dur = tl.get("voice", tl.get("duration", 0) - TAIL)
    cs = max(dur - 1.4, cues[-1]["start"] if cues else dur - 1.4)
    return frames(cs + 2.6)


def faces(job_dir, spans, log=print):
    """Face (top, bottom) in frame pixels, forehead to chin, for each (start, end) span of base.mp4; None where no
    face is seen. Cached in edit/faces.json for this footage."""
    base = os.path.join(job_dir, "base.mp4")
    path = os.path.join(job_dir, "edit", "faces.json")
    key = hashlib.sha1(json.dumps([_sig(base), [[round(a, 2), round(b, 2)] for a, b in spans]]).encode()).hexdigest()[:16]
    cache = _json(path, {}) or {}
    if key in cache:
        return [tuple(f) if f else None for f in cache[key]]
    try:
        import pipeline
        raw = pipeline.face_spans(base, [tuple(s) for s in spans])
    except Exception as e:
        log(f"หาใบหน้าไม่ได้ ({e}) ใช้ตำแหน่งปกติ")
        raw = [None] * len(spans)
    out = []
    for f in raw:
        if not f:
            out.append(None)
            continue
        h = (f[1] - f[0]) / 1.5  # face_spans pads 0.35 h above the face (hair) and 0.15 h below the chin
        out.append((int(round(f[0] + 0.35 * h)), int(round(f[0] + 1.35 * h))))
    cache = {k: v for k, v in list(cache.items())[-6:]}
    cache[key] = out
    _save_json(path, cache)
    return out


def slot(face, height, prefer=SLOT_LOW):
    """Top y for a sticker `height` px tall: the preferred slot unless the face is there, then the other one."""
    if not face:
        return prefer
    over = lambda y: max(0, min(y + height, face[1]) - max(y, face[0]))
    return min((SLOT_LOW, SLOT_TOP), key=lambda y: (over(y), y != prefer))


def voice_words(job_dir, log=print):
    """Whisper's words (with times) in voice.wav, cached in edit/voice_words.json; [] if Whisper is unavailable."""
    voice = os.path.join(job_dir, "voice.wav")
    path = os.path.join(job_dir, "edit", "voice_words.json")
    c = _json(path)
    if c and c.get("sig") == _sig(voice):
        return c.get("words") or []
    from ..editkit import analyze
    try:
        words, lang, _ = analyze.transcribe(analyze.audio16(voice))
    except Exception as e:
        log(f"จับเวลาคำพูดไม่ได้ ({str(e)[:120]}) ใช้การแบ่งตามความยาวแทน")
        return []
    _save_json(path, {"sig": _sig(voice), "lang": lang, "words": words})
    return words


STOP = {"เลย", "ได้", "แล้ว", "ด้วย", "ขาย", "รีวิว", "กด", "ใช่", "ไหม", "มาก", "จริง", "แบบ", "ที่", "และ", "ก็"}


def cue_keywords(cues, labels, hook_kw):
    """Words to colour in each line's subtitles: the headline's keyword, then the label's words that are said
    (whole label words first, then its longer Thai words; never a piece of a word already chosen)."""
    labs = [(labels[i] if i < len(labels) else "") for i in range(len(cues))]
    segs = motion.segment(labs) if any(labs) else [[] for _ in labs]
    out = []
    for c, lab, sg in zip(cues, labs, segs):
        t = c.get("text", "")
        cand = [k for k in hook_kw if k and k in t]
        cand += [w for w in lab.split() if _visible(w) >= 3 and w in t]
        cand += [w.strip() for w, word in sg if word and _visible(w) >= 3 and w.strip() in t]
        ks = []
        for k in sorted(dict.fromkeys(cand), key=len, reverse=True):
            if k in STOP or re.fullmatch(r"[\d.,]+", k) or any(k in done for done in ks):
                continue
            ks.append(k)
        out.append(ks[:2])
    return out


def build_subs(cues, st, words, kws, start_at, end_at):
    """Phrases of every spoken line, timed by Whisper's words (or spread over the line), on the clip timeline."""
    from ..editkit import analyze
    lines = list(dict.fromkeys(c["text"].strip() for c in cues if c.get("text", "").strip()))
    if not lines:
        return []
    segs = dict(zip(lines, motion.segment(lines)))
    meas = textkit.Measurer(st)
    need = set()
    for ln in lines:
        need |= textkit.all_substrings_to_prime(ln, segs[ln])
    meas.prime(need)
    events = []
    for i, c in enumerate(cues):
        ln = c.get("text", "").strip()
        if not ln:
            continue
        ws = [w for w in words if c["start"] - 0.35 <= w["s"] <= c["end"] + 0.35]
        lt = analyze.letter_times(ln, ws) if ws else None
        for p in textkit.phrases(ln, lt, segs[ln], meas, int(st.get("max_px", 860)), int(st.get("lines", 2)),
                                 (c["start"], c["end"])):
            s = max(p["s"], c["start"] - 0.1, start_at)
            e = min(p["e"], c["end"] + 0.35, end_at)
            if e - s < 0.3:
                continue
            kw = [k for k in kws[i] if any(k in l for l in p["lines"])]
            events.append({"s": round(s, 3), "e": round(e, 3), "lines": p["lines"], "kw": kw, "cue": i})
    events.sort(key=lambda e: e["s"])
    for a, b in zip(events, events[1:]):
        if a["e"] > b["s"] - 0.02:
            a["e"] = round(max(a["s"] + 0.3, b["s"] - 0.02), 3)
    return events


def _turn(cues, labels):
    """The line where the problem turns into the product ("พอเลย!"): a short exclamation, usually line 2."""
    for i in range(1, min(4, len(cues))):
        lab = labels[i] if i < len(labels) else ""
        if (lab and _visible(lab) <= 10 and lab.strip().endswith("!")) or _visible(cues[i].get("text", "")) <= 10:
            return i
    return 1


def _label_digits(s):
    try:
        import pipeline
        return pipeline.label_digits(s)
    except Exception:
        return s


# ---------- the plan ----------
def plan(job_dir, look_id, log=print, headline=0, save=True):
    lk = looks.load(look_id)
    if lk.get("kind") != "product":
        raise ValueError(f"{look_id} ไม่ใช่ลุคคลิปสินค้า")
    tl = _json(os.path.join(job_dir, "timeline.json"))
    for f in ("base.mp4", "voice.wav"):
        if not os.path.exists(os.path.join(job_dir, f)):
            raise FileNotFoundError(f"งานนี้ยังไม่มี {f}")
    if not tl or not tl.get("cues"):
        raise FileNotFoundError("งานนี้ยังไม่มี timeline.json")
    sc = _json(os.path.join(job_dir, "script.json"), {}) or {}
    shop = _json(os.path.join(job_dir, "shopee.json"), {}) or {}
    variant = lk.get("variant", "minimal")
    cards_cfg, cam, ov, au = lk.get("cards", {}), lk.get("camera", {}), lk.get("overlays", {}), lk.get("audio", {})
    notes = []

    cues = [c for c in tl["cues"] if c.get("text", "").strip()]
    labels = list(tl.get("labels") or [])
    voice_end = tl.get("voice", tl.get("duration", 0) - TAIL)
    total_f = classic_frames(job_dir, tl)
    total = total_f / FPS
    cs = max(voice_end - 1.4, cues[-1]["start"] if cues else voice_end - 1.4)  # pipeline.compose's end-card start
    cs = round(min(cs, total - 1.2), 3) if cards_cfg.get("cta") else total

    # ---- shots: base.mp4 in its original pieces; the last one holds its last frame to the classic length ----
    lens, base_dur = shot_lengths(job_dir)
    src_f = [frames(x) for x in lens]
    src_f[-1] += frames(base_dur) - sum(src_f)
    while sum(src_f) > total_f and src_f:
        over = sum(src_f) - total_f
        if src_f[-1] - over >= FPS // 2:
            src_f[-1] -= over
        else:
            src_f.pop()
    shot_spans = []
    acc = 0
    for n in src_f:
        shot_spans.append((acc / FPS, (acc + n) / FPS))
        acc += n
    cue_spans = [(c["start"], c["end"]) for c in cues]
    hook_span = (0.0, min(3.4, total))
    fc = faces(job_dir, shot_spans + cue_spans + [hook_span], log)
    shot_face, cue_face, hook_face = fc[:len(shot_spans)], fc[len(shot_spans):-1], fc[-1]

    cut = lk.get("cuts", {}).get("default", "cut")
    shots, f0 = [], 0
    for k, n in enumerate(src_f):
        last = k == len(src_f) - 1
        nt = max(0, total_f - f0 - n) if last else 0
        fr = n + nt
        face = shot_face[k]
        cy = 0.42 if not face else min(0.6, max(0.3, (face[0] + face[1]) / 2 / H))
        sh = {"i": k, "src": "base.mp4", "clip": "base.mp4", "in": round(sum(src_f[:k]) / FPS, 4), "n_src": n,
              "nh": 0, "nt": nt, "frames": fr, "f0": f0, "t0": round(f0 / FPS, 4), "dur": round(fr / FPS, 4),
              "push": float(cam.get("push", 0.035)), "pull": k % 2 == 1, "focus": [0.5, round(cy, 3)],
              "punch": 1.0, "shake": 0, "flash": False, "trans_in": "cut", "stops": 0.0,
              "beat": "HOOK" if k == 0 else "BODY", "gain_db": 0.0}
        if k == 0 and cam.get("hook_punch", 1.0) > 1:
            sh["punch"] = float(cam["hook_punch"])
        if k > 0:
            if cut == "zoom":
                sh["punch"] = float(cam.get("cut_punch", 1.05))
            elif cut in ("whip", "flash"):
                sh["trans_in"] = cut
        if cs < total and f0 / FPS + fr / FPS > cs:  # the picture softens under the end card
            sh["end_blur"] = {"at": round(max(0.0, cs - f0 / FPS), 3), "sigma": 16, "dim": -0.05, "sat": 0.9}
        shots.append(sh)
        f0 += fr

    cards, sfx = [], []

    def add_sfx(name, at, gain):
        if name and 0 <= at < total - 0.1:
            sfx.append({"name": name, "at": round(at, 3), "gain": gain})

    # ---- transitions ----
    for sh in shots[1:]:
        t = sh["t0"]
        if t >= cs - 0.2:
            continue
        if sh["trans_in"] == "whip":
            add_sfx("swoosh", t - 0.14, -16)
        elif sh["trans_in"] == "flash":
            add_sfx("flash", t - 0.06, -15)
        elif cut == "zoom":
            add_sfx("swoosh", t - 0.1, -19)

    # ---- headline ----
    hooks = [h for h in (sc.get("hooks") or ([sc["hook"]] if sc.get("hook") else [])) if h and h.strip()]
    headline = int(headline or 0)
    hk_text = hooks[headline] if headline < len(hooks) else (hooks[0] if hooks else "")
    ok, why = safety.check(hk_text.replace("|", " "), shop)
    if not ok:
        notes.append(f"พาดหัวไม่ใส่ ({', '.join(why)}): {hk_text}")
        hk_text = ""
    hook_end = 0.0
    hc = cards_cfg.get("hook")
    if hk_text and hc:
        hk = split_hook(hk_text)
        intro, hold, outro = (float(x) for x in hc.get("timing", (0.45, 2.4, 0.3)))
        at = 0.1
        hold = max(1.2, min(hold, cs - at - intro - outro - 0.3))
        y = slot(hook_face, 440)
        room = min(HOOK_MAX, SAFE_BOTTOM - y)  # the drawn stack stays inside the reels safe zone
        cards.append({"kind": "hook", "tpl": hc.get("tpl", "p_hook"), "data": {"variant": variant, "h": hk, "maxh": room},
                      "size": [hc.get("w", W), hc.get("h", HOOK_H)], "timing": [intro, hold, outro], "at": at,
                      "x": 0, "y": y, "hold_fps": hc.get("hold_fps", 0)})
        add_sfx(hc.get("sfx"), at + 0.02, hc.get("sfx_gain", -14))
        hook_end = at + intro + hold + outro

    # ---- scene stickers ----
    lc = cards_cfg.get("label")
    if lc and ov.get("labels", True) and labels:
        turn = _turn(cues, labels)
        free = hook_end + 0.05
        intro, hold0, outro = (float(x) for x in lc.get("timing", (0.32, 1.7, 0.25)))
        for i, c in enumerate(cues):
            if i == 0 and hook_end:
                continue  # the headline speaks for the first line
            lab = _label_digits((labels[i] if i < len(labels) else "").strip())
            if not lab:
                continue
            ok, why = safety.check(lab, shop)
            if not ok:
                notes.append(f"ป้าย \"{lab}\" ไม่ใส่: {', '.join(why)}")
                continue
            at = max(c["start"] + 0.05, free)
            hold = min(hold0, max(0.6, c["end"] - at - intro - outro + 0.25), cs - at - intro - outro - 0.05)
            if hold < 0.45:
                continue
            d = {"text": lab, "i": i}
            if variant == "ba" and i != turn:
                d.update(chip="ก่อน" if i < turn else "หลัง", before=i < turn)
            y = slot(cue_face[i] if i < len(cue_face) else None, 200)
            cards.append({"kind": "label", "tpl": lc.get("tpl", "p_label"), "data": {"variant": variant, "d": d},
                          "size": [lc.get("w", W), lc.get("h", LABEL_H)], "timing": [intro, hold, outro], "at": round(at, 3),
                          "x": 0, "y": y, "hold_fps": lc.get("hold_fps", 0)})
            add_sfx(lc.get("sfx"), at + 0.03, lc.get("sfx_gain", -13))
            free = at + intro + hold + outro + 0.08

    # ---- end card ----
    cc = cards_cfg.get("cta")
    if cc and cs < total:
        copy = lk.get("copy", {})
        name = short_name(shop.get("title", ""))
        if name and not safety.check(name, shop)[0]:
            notes.append(f"ชื่อสินค้าไม่ใส่ในการ์ดท้าย: {name}")
            name = ""
        img = os.path.join(job_dir, "product.jpg")
        has_img = os.path.exists(img)
        intro = float(cc.get("intro", 0.55))
        d = {"big": copy.get("cta", "กดตะกร้าเลย!"), "sub": copy.get("cta_sub", ""), "name": name,
             "img": motion.file_url(img) if has_img else ""}
        cards.append({"kind": "cta", "tpl": cc.get("tpl", "p_cta"),
                      "data": {"variant": variant, "d": d, "img_sig": _sig(img) if has_img else ""},
                      "size": [W, H], "timing": [intro, round(max(0.3, total - cs - intro), 3), 0.0], "at": cs,
                      "x": 0, "y": 0, "hold_fps": cc.get("hold_fps", 10)})
        add_sfx(cc.get("sfx"), cs + 0.3, cc.get("sfx_gain", -11))

    # ---- sound ----
    from ..editkit import analyze
    voice = os.path.join(job_dir, "voice.wav")
    lv = analyze.lufs(voice)
    gain = max(-12.0, min(12.0, au.get("voice_lufs", -16) - lv)) if lv is not None else 0.0
    mu = au.get("music") or {}
    music = None
    if mu:
        seed = int(hashlib.sha1(os.path.basename(job_dir).encode()).hexdigest()[:6], 16) % 997
        music = {"mood": mu.get("mood", "product_fun"), "gain_db": mu.get("gain_db", -21), "seed": seed,
                 "duck_db": au.get("duck_db", -10), "dips": [], "stop": None, "resume": None}

    # ---- subtitles ----
    st = dict(lk.get("subs") or {})
    subs = []
    if st and ov.get("subs", True):
        words = voice_words(job_dir, log)
        kws = cue_keywords(cues, labels, hook_keywords(hk_text))
        start_at = hook_end - 0.1 if (hook_end and ov.get("hide_subs_in_hook", True)) else 0.0
        subs = build_subs(cues, st, words, kws, start_at, cs + 0.05)
        bad = [e for e in subs if not safety.check(" ".join(e["lines"]), shop)[0]]
        if bad:  # the classic pipeline drops such lines from the script, so this is rare: show it, don't hide it
            notes.append(f"ซับ {len(bad)} ท่อนมีคำต้องระวัง: {' / '.join(' '.join(e['lines']) for e in bad[:3])}")

    out_name = look_id + ("" if headline == 0 else "_" + HEADLINES[min(headline, 2)])
    gr = lk.get("grade", {})
    cl = {"v": VERSION, "kind": "product", "look": look_id, "out_name": out_name, "headline": headline,
          "variant": variant, "theme": lk.get("theme", {}), "fps": FPS, "w": W, "h": H,
          "job": os.path.basename(os.path.normpath(job_dir)), "title": short_name(shop.get("title", ""), 60),
          "dur": round(total, 3), "frames": total_f, "cta_at": cs,
          "grade": {"preset": gr.get("preset", "classic"), "strength": float(gr.get("strength", 1.0)),
                    "vignette": gr.get("vignette", 0), "grain": gr.get("grain", 0), "sharpen": gr.get("sharpen", 0)},
          "shots": shots, "cards": cards, "sfx": sorted(sfx, key=lambda e: e["at"]), "music": music,
          "subs_style": st, "subs": subs, "voice": {"src": "voice.wav", "at": 0.0, "gain_db": round(gain, 2)},
          "audio": {"target_lufs": au.get("target_lufs", -14)}, "encode": {"max_mb": lk.get("encode", {}).get("max_mb", 44)},
          "notes": notes, "locked": False}
    for n in notes:
        log(n)
    if save:
        _save_json(cutlist_path(job_dir, out_name), cl)
    return cl


def cutlist_path(job_dir, name):
    return os.path.join(job_dir, "edit", f"cutlist_{name}.json")


def load_or_plan(job_dir, look_id, log=print, replan=False, headline=0):
    name = look_id + ("" if not headline else "_" + HEADLINES[min(int(headline), 2)])
    p = cutlist_path(job_dir, name)
    if os.path.exists(p) and not replan:
        cl = _json(p)
        if cl and cl.get("locked") and cl.get("v") == VERSION:
            return cl
    return plan(job_dir, look_id, log=log, headline=headline)
