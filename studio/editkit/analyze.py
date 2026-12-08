"""What each shot really contains, so the edit can be planned without watching every clip.

Per shot (cached in <job>/edit/analysis.json by the clip's fingerprint):
  head     seconds to cut off the start: meta.ai often opens on the attached reference photo (a still portrait,
           then a hard cut into the scene, or a slow melt into it), on a 2-3 frame poster frame, or holds a frozen
           first frame
  lead     seconds of the line said before the head (over the photo): the edit starts that sound early, under
           the shot before (a J-cut), so the picture can be cut without losing words; "solo" holds the values
           for a shot with nothing before it, where a cut inside a word moves past that word instead
  morph    the shot melts out of the reference photo (cut where the melt ends when that is in the first 4 s)
  words    Whisper words with times; line_t maps the script line's letters to times (for subtitles)
  cer      how far what was said is from the script line (0 = exact), lang = language heard
  speech   first word start / last word end;  tail = where the shot should end
  f0       median voice pitch (Hz) of the line, to spot a character whose voice changed between shots
  lufs     loudness of the dialogue;  luma = mean brightness (for exposure matching)
  face     centre/size of the main face (YuNet) for camera moves, or None
  score    0-100 quality score with the reasons in flags"""
import hashlib, json, math, os, re, subprocess, time

import numpy as np

from . import ff

VERSION = 6
SR16 = 16000
THAI = re.compile(r"[^ก-ฮะ-ฺเ-๎]")
ACTION = re.compile(r"\b(leap|leaps|jump|jumps|sprint|sprints|run|runs|fall|falls|fight|fights|slap|slaps|crash|"
                    r"dash|flies|fly|kick|kicks|spin|spins|throw|throws|chase|chases|lunge|lunges|strike|strikes|"
                    r"slow motion|battle|duel)\b", re.I)
_whisper = None


def fingerprint(path):
    st = os.stat(path)
    h = hashlib.sha1(f"{st.st_size}:{int(st.st_mtime)}".encode())
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
    return h.hexdigest()[:16]


# ---------- decoding ----------
def gray_frames(path, w=72, h=128):
    """All frames as small grayscale arrays [N,h,w] uint8, plus fps."""
    inf = ff.info(path)
    r = subprocess.run([ff.FFMPEG, "-v", "error", "-i", path, "-vf", f"scale={w}:{h}:flags=area,format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, creationflags=ff.FLAGS, timeout=300)
    a = np.frombuffer(r.stdout, np.uint8)
    n = len(a) // (w * h)
    return a[:n * w * h].reshape(n, h, w), inf["fps"] or 24.0


def audio16(path):
    r = subprocess.run([ff.FFMPEG, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR16), "-f", "f32le", "-"],
                       capture_output=True, creationflags=ff.FLAGS, timeout=300)
    return np.frombuffer(r.stdout, np.float32).copy()


def image_gray(path, w=72, h=128):
    """A reference image cropped to 9:16 ('cover') and shrunk like the frames."""
    from PIL import Image
    im = Image.open(path).convert("L")
    iw, ih = im.size
    if iw / ih > w / h:
        nw = int(ih * w / h)
        im = im.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
    else:
        nh = int(iw * h / w)
        im = im.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
    return np.asarray(im.resize((w, h), Image.BILINEAR), np.uint8)


def ncc(a, b):
    a = a.astype(np.float32).ravel()
    b = b.astype(np.float32).ravel()
    a -= a.mean()
    b -= b.mean()
    d = math.sqrt(float((a * a).sum() * (b * b).sum())) or 1.0
    return float((a * b).sum() / d)


# ---------- speech ----------
def whisper():
    """The app's own Whisper model (pipeline keeps one): a second large-v3 copy would cost ~3 GB more GPU memory."""
    global _whisper
    if _whisper is None:
        import pipeline
        get = getattr(pipeline, "_whisper_model", None)
        _whisper = get() if get else pipeline.load_whisper()
    return _whisper


def transcribe(a16):
    segs, info = whisper().transcribe(a16, language=None, word_timestamps=True, condition_on_previous_text=False,
                                      vad_filter=False, beam_size=5)
    words = []
    for s in segs:
        for w in (s.words or []):
            words.append({"w": w.word, "s": round(float(w.start), 3), "e": round(float(w.end), 3),
                          "p": round(float(w.probability), 3)})
    return words, getattr(info, "language", None), float(getattr(info, "language_probability", 0) or 0)


def levenshtein(a, b):
    if not a:
        return len(b)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(expected, heard):
    e, h = THAI.sub("", expected or ""), THAI.sub("", heard or "")
    return round(levenshtein(e, h) / max(1, len(e)), 3) if e else None


LEAD_MAX = 3.0   # seconds of a line that may be heard before its picture starts (a J-cut under the shot before)
LEAD_PAD = 0.08  # breath kept before the first word of a lead


def _said(words):
    return "".join(w["w"] for w in words)


def voiced(a16, frame=0.02, gap=0.15, rel=0.3):
    """[[s, e], ...]: stretches at speech level (frame loudness above `rel` x that of the loudest tenth of the
    clip, and well above its quiet floor), short gaps bridged; [] when nothing stands out of the floor. Whisper
    sometimes dates a line's first word from the start of the clip; this says when it began."""
    n = int(SR16 * frame)
    m = len(a16) // n if n else 0
    if m < 3:
        return []
    rms = np.sqrt((a16[:m * n].reshape(m, n) ** 2).mean(axis=1))
    loud, floor = float(np.percentile(rms, 90)), float(np.percentile(rms, 10))
    if loud <= 1e-4 or loud < 6 * floor:
        return []
    thr = max(rel * loud, 3 * floor)
    out = []
    on = rms > thr
    i = 0
    while i < m:
        if not on[i]:
            i += 1
            continue
        j = i
        while j < m and on[j]:
            j += 1
        if out and i * frame - out[-1][1] <= gap:
            out[-1][1] = round(j * frame, 2)
        else:
            out.append([round(i * frame, 2), round(j * frame, 2)])
        i = j
    return [v for v in out if v[1] - v[0] >= 0.06]


def onset(w0, voice, until):
    """When the sound of a word Whisper dates from w0 starts. Whisper sometimes dates a line's first word from well
    before anything is heard (even from the start of the clip); the first stretch of voice before `until` then
    says when it began. Otherwise Whisper's time stands (it errs early, which keeps a soft first consonant)."""
    for vs, ve in voice or []:
        if ve <= w0 or ve - vs < 0.12:
            continue
        if vs >= until:
            break
        return round(vs - 0.05, 3) if vs - w0 > 0.25 else w0
    return w0


def heard_in(voice, t0, t1):
    """Whether a stretch of voice (0.12 s or more) falls between t0 and t1; None without voice data."""
    if voice is None:
        return None
    return any(ve - vs >= 0.12 and vs < t1 and ve > t0 for vs, ve in voice)


def cut_in(words, head, line, lead_max=LEAD_MAX, voice=None):
    """Where a shot's picture and its sound start: (head, lead, kept words, moved).

    meta.ai often starts the line while the clip still shows the reference photo. The picture is cut there all
    the same; the words said before it are kept by starting the sound `lead` seconds earlier, under the end of
    the shot before (a J-cut), when keeping them matches the script line better. The lead starts where the
    sound of the first of those words starts (`voice`: voiced stretches), not where Whisper dates it. Without
    room for that (lead_max 0, e.g. the episode's first shot) a picture cut inside a word moves past that word."""
    after = [w for w in words if w["s"] >= head - 0.02]
    if line and lead_max > LEAD_PAD and head > 0:
        pre = [w for w in words if head - lead_max + LEAD_PAD <= w["s"] < head - 0.02]
        if pre and heard_in(voice, pre[0]["s"], head - 0.05) is False:
            # Whisper dates them before the cut, but nothing is heard until after it: they belong to the shot
            return head, 0.0, pre + after, False
        if pre:
            c_with, c_without = cer(line, _said(pre + after)), cer(line, _said(after))
            if c_with is not None and (c_without is None or c_with < c_without - 0.01):
                start = onset(pre[0]["s"], voice, head)
                return head, round(head - max(0.0, start - LEAD_PAD), 3), pre + after, False
    for w in words:
        if w["s"] < head < w["e"] - 0.04:
            if heard_in(voice, head - 0.06, head + 0.06) is False:
                # Whisper stretched the word over the cut, but the voice is silent there: it is said after
                return head, 0.0, [x for x in words if x["e"] > head + 0.04 or x["s"] >= head - 0.02], False
            h = round(w["e"] + 0.02, 3)
            return h, 0.0, [x for x in words if x["s"] >= h - 0.02], True
    return head, 0.0, after, False


def letter_times(line, words):
    """Time of every character of the script line (by Thai letters matched to the heard words; characters in
    between get the time of the nearest matched letter). Returns a list the length of `line`, or None."""
    import difflib
    heard, times = "", []
    for w in words:
        k = THAI.sub("", w["w"])
        for i in range(len(k)):
            times.append(w["s"] + (w["e"] - w["s"]) * (i + 0.5) / max(1, len(k)))
        heard += k
    idx = [i for i, ch in enumerate(line) if THAI.sub("", ch)]
    script = "".join(line[i] for i in idx)
    if not script or len(heard) < len(script) * 0.4:
        return None
    sm = difflib.SequenceMatcher(None, script, heard, autojunk=False)
    m = {}
    for b in sm.get_matching_blocks():
        for k in range(b.size):
            m[b.a + k] = times[b.b + k]
    if not m:
        return None
    known = sorted(m)
    out = []
    for ci in range(len(line)):
        # position of this character among the Thai letters
        pos = next((p for p, i in enumerate(idx) if i >= ci), len(idx) - 1)
        lo = max((k for k in known if k <= pos), default=None)
        hi = min((k for k in known if k >= pos), default=None)
        if lo is None:
            out.append(m[hi])
        elif hi is None or hi == lo:
            out.append(m[lo])
        else:  # between two matched letters: interpolate
            out.append(m[lo] + (m[hi] - m[lo]) * (pos - lo) / (hi - lo))
    return [round(t, 3) for t in out]


def f0_median(a16, s=None, e=None):
    """Median voice pitch in Hz over voiced 40 ms frames (normalised autocorrelation), or None."""
    seg = a16[int((s or 0) * SR16): int((e or len(a16) / SR16) * SR16)]
    if len(seg) < SR16 * 0.3:
        return None
    win, hop = 640, 320
    lo, hi = SR16 // 500, SR16 // 70
    rms_all = float(np.sqrt(np.mean(seg ** 2)) or 1e-9)
    f0s = []
    for i in range(0, len(seg) - win - hi, hop):
        fr = seg[i:i + win + hi]
        x = fr[:win] - fr[:win].mean()
        if np.sqrt(np.mean(x ** 2)) < rms_all * 0.6:
            continue
        best, lag = 0.0, 0
        e0 = float(np.dot(x, x)) or 1e-9
        for L in range(lo, hi):
            y = fr[L:L + win] - fr[L:L + win].mean()
            c = float(np.dot(x, y)) / math.sqrt(e0 * (float(np.dot(y, y)) or 1e-9))
            if c > best:
                best, lag = c, L
        if best > 0.6 and lag:
            f0s.append(SR16 / lag)
    return round(float(np.median(f0s)), 1) if len(f0s) >= 5 else None


def lufs(path, start=0.0, end=None):
    args = ["-ss", f"{start:.3f}"] + (["-to", f"{end:.3f}"] if end else []) + ["-i", path, "-vn", "-af",
                                                                                 "ebur128=framelog=quiet", "-f", "null", "-"]
    try:
        err = ff.run_stats(args)
        m = re.findall(r"I:\s+(-?[0-9.]+) LUFS", err)
        v = float(m[-1]) if m else None
        return v if v is not None and v > -70 else None
    except Exception:
        return None


# ---------- picture ----------
MELT_MAX = 4.0   # a shot still turning out of the photo after this many seconds is left whole (flagged morph)


def melt_end(frames, fps, refs):
    """Where a shot that melts out of a reference photo (no hard cut) has become its scene, in seconds, or None.

    The likeness to the photo falls from ~1 to the level the scene keeps (the same face stays a little alike);
    the cut goes just after it gets within 0.08 of that level."""
    n = len(frames)
    if n < int(4.5 * fps):
        return None
    step = max(1, int(round(fps / 8)))
    for r in refs:
        s0 = ncc(frames[0], r)
        if s0 < 0.8:                   # this shot does not open on this photo
            continue
        rest = [ncc(frames[i], r) for i in range(int(4.0 * fps), min(n, int(6.0 * fps)), max(1, int(fps / 4)))]
        floor = float(np.median(rest)) if rest else s0
        if s0 - floor < 0.3:           # it never really leaves the photo
            return None
        for i in range(int(0.5 * fps), int(MELT_MAX * fps), step):
            if ncc(frames[i], r) <= floor + 0.08:
                return round(min(MELT_MAX, i / fps + 0.12), 3)
        return None
    return None


def head_cut(frames, fps, refs):
    """(head_seconds, kind, morph) — kind: ref / poster / static / melt / None; morph: it opens by melting out of
    the reference photo (cut where the melt ends when that is early enough, else left whole)."""
    n = len(frames)
    if n < 6:
        return 0.0, None, False
    f = frames.astype(np.float32)
    d = np.abs(np.diff(f, axis=0)).mean(axis=(1, 2))      # d[i] = change from frame i to i+1
    lim = min(n - 1, int(3.2 * fps))
    refs_g = [r for r in refs if r is not None]
    sim0 = max((ncc(frames[0], r) for r in refs_g), default=0.0)
    for i in range(lim):
        around = np.concatenate([d[max(0, i - 6):i], d[i + 1:i + 8]])
        base = float(np.median(around)) if len(around) else 0.0
        if d[i] > max(14.0, 4.5 * base + 3.0):
            before = frames[:i + 1]
            sim = max((ncc(before[k], r) for k in (0, len(before) // 2, len(before) - 1) for r in refs_g),
                      default=0.0)
            still = float(d[:i].mean()) < 2.0 if i > 0 else True
            if sim > 0.55 or (still and i + 1 <= 0.25 * fps) or (still and i + 1 >= 0.5 * fps):
                kind = "ref" if sim > 0.55 else "poster" if i + 1 <= 0.25 * fps else "static"
                return round((i + 1) / fps, 3), kind, False
            break
    # melting out of the reference photo: cut where the scene has taken over
    m = melt_end(frames, fps, refs_g)
    if m:
        return m, "melt", True
    # frozen first frames (no cut): skip them
    k = 0
    while k < min(n - 1, int(1.5 * fps)) and d[k] < 0.6:
        k += 1
    if k >= int(0.3 * fps):
        return round(k / fps, 3), "static", False
    morph = sim0 > 0.7 and any(ncc(frames[min(n - 1, int(t * fps))], r) > 0.6 for r in refs_g for t in (1.5, 2.5))
    return 0.0, None, morph


def face_box(path, times):
    """Largest face (YuNet) at the given times: {cx, cy, h} in 0..1 of the frame, or None."""
    import cv2
    import pipeline
    model = os.path.join(os.path.dirname(os.path.abspath(pipeline.__file__)), "face_yunet.onnx")
    if not os.path.exists(model):
        return None
    buf = np.frombuffer(open(model, "rb").read(), np.uint8)
    cap = cv2.VideoCapture(path)
    yn, best = None, []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        h, w = fr.shape[:2]
        small = cv2.resize(fr, (w * 480 // h, 480))
        if yn is None:
            yn = cv2.FaceDetectorYN.create("onnx", buf, np.zeros(0, np.uint8), (small.shape[1], small.shape[0]), 0.6)
        _, faces = yn.detect(small)
        if faces is not None and len(faces):
            x, y, fw, fh = max(faces, key=lambda r: r[2] * r[3])[:4]
            best.append(((x + fw / 2) / small.shape[1], (y + fh / 2) / small.shape[0], fh / small.shape[0]))
    cap.release()
    if not best:
        return None
    a = np.array(best)
    return {"cx": round(float(np.median(a[:, 0])), 3), "cy": round(float(np.median(a[:, 1])), 3),
            "h": round(float(np.median(a[:, 2])), 3)}


# ---------- one shot ----------
def analyze_shot(path, line="", refs=(), action=""):
    inf = ff.info(path)
    frames, fps = gray_frames(path)
    dur = len(frames) / fps if len(frames) else inf["duration"]
    ref_g = []
    for r in refs:
        try:
            ref_g.append(image_gray(r))
        except Exception:
            pass
    head, head_kind, morph = head_cut(frames, fps, ref_g)
    a = audio16(path)
    words, lang, lang_p = transcribe(a) if len(a) > SR16 * 0.3 else ([], None, 0.0)
    heard = "".join(w["w"] for w in words)
    # the picture starts at the head cut; a line begun over the photo is led in under the shot before (J-cut).
    # The episode's first shot has no shot before it: its "solo" variant moves the cut past a split word instead.
    voice = voiced(a)
    pic, lead, spoken, moved = cut_in(words, head, line, voice=voice)
    pic_solo, _, spoken_solo, moved_solo = cut_in(words, head, line, lead_max=0.0, voice=voice)
    s0 = spoken[0]["s"] if spoken else None
    s1 = spoken[-1]["e"] if spoken else None
    is_action = bool(ACTION.search(action or ""))
    if s1 is None:
        tail = dur
    elif is_action:  # the action often comes after the last word (a leap, a slap): keep it
        tail = min(dur - 0.08, max(s1 + 0.6, s1 + 4.0))
    else:
        tail = min(dur - 0.04, s1 + 0.45)
    lt = letter_times(line, spoken) if line else None
    c = cer(line, _said(spoken)) if line else None
    c_solo = cer(line, _said(spoken_solo)) if line else None
    f0 = f0_median(a, s0, s1) if s0 is not None else None
    mid = frames[int(len(frames) * 0.3):int(len(frames) * 0.8)] if len(frames) > 4 else frames
    luma = round(float(mid.mean()), 1) if len(mid) else None
    v0 = max(s0 or pic, pic)  # the face is looked for where the picture is the scene, not the photo
    times = [t for t in (v0 + 0.3, (v0 + (s1 or dur)) / 2, (s1 or dur) - 0.3) if 0 < t < dur]
    try:
        face = face_box(path, times)
    except Exception:
        face = None
    lo = lufs(path, s0 or 0, s1) if s0 is not None else None

    def grade(c, moved, lead):
        score, flags = 100.0, []
        if not words:
            score -= 35
            flags.append("no_speech")
        if lang and lang != "th":
            score -= 25
            flags.append(f"lang_{lang}")
        if c is not None:
            score -= min(40.0, c * 80)
            if c > 0.25:
                flags.append("line_off")
        if morph and head_kind != "melt":  # still melting out of the photo when the shot starts
            score -= 10
            flags.append("morph")
        elif head_kind == "melt":
            flags.append("melt")
        if moved:
            flags.append("head_word")
        if lead:
            flags.append("jcut")
        if head > 1.5:
            score -= 4
        return round(max(0.0, score), 1), flags

    score, flags = grade(c, moved, lead)
    score_solo, flags_solo = grade(c_solo, moved_solo, 0.0)
    return {"v": VERSION, "dur": round(dur, 3), "fps": round(fps, 3), "w": inf["width"], "h": inf["height"],
            "head": round(pic, 3), "lead": lead, "voiced": voice, "head_kind": head_kind, "morph": morph, "words": words,
            "heard": heard, "lang": lang, "lang_p": round(lang_p, 2), "cer": c, "line_t": lt, "speech": [s0, s1],
            "tail": round(tail, 3), "action": is_action, "f0": f0, "lufs": lo, "luma": luma, "face": face,
            "base_score": score, "score": score, "flags": flags, "base_flags": list(flags),
            # as the episode's first shot (no J-cut possible)
            "solo": {"head": round(pic_solo, 3), "cer": c_solo, "base_score": score_solo, "base_flags": flags_solo}}


# ---------- whole episode ----------
def shot_refs(job_dir, ep, shot):
    """The photos attached to this shot when it was made: characters in frame (speaker first) and the place."""
    import library
    by = {c["code"]: c for c in ep.get("cast") or []}
    who = [shot.get("who")] + [x for x in (shot.get("in") or []) if x != shot.get("who")]
    out = []
    for code in who:
        c = by.get(code)
        if not c:
            continue
        for p in (os.path.join(library.PHOTOS, f"{c['model_id']}_ref.jpg"),
                  library.photo_path(library.get("model", c["model_id"]) or {}) or ""):
            if p and os.path.exists(p):
                out.append(p)
                break
    # the place photo this shot attached (loc_ref: its plate, "" for none); older shots used locs/<loc>.jpg
    loc = shot.get("loc")
    ref = shot["loc_ref"] if "loc_ref" in shot else (f"{loc}.jpg" if loc else "")
    if ref and os.path.basename(ref) == ref and os.path.exists(os.path.join(job_dir, "locs", ref)):
        out.append(os.path.join(job_dir, "locs", ref))
    return out


def analyze_episode(job_dir, ep=None, log=print, force=False):
    """analysis.json for every shot of the episode (cached by clip fingerprint); adds voice-consistency flags."""
    ep = ep or json.load(open(os.path.join(job_dir, "episode.json"), encoding="utf-8"))
    edit = os.path.join(job_dir, "edit")
    os.makedirs(edit, exist_ok=True)
    path = os.path.join(edit, "analysis.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    shots = cache.get("shots", {})
    out = []
    for k, s in enumerate(ep["shots"]):
        clip = os.path.join(job_dir, "clips", s["clip"])
        fp = fingerprint(clip)
        old = shots.get(s["clip"])
        if old and old.get("fp") == fp and old.get("v") == VERSION and old.get("line") == s.get("line") and not force:
            out.append(old)
            continue
        t0 = time.time()
        r = analyze_shot(clip, s.get("line", ""), shot_refs(job_dir, ep, s), s.get("action", ""))
        r.update(fp=fp, clip=s["clip"], line=s.get("line", ""), who=s.get("who"))
        shots[s["clip"]] = r
        out.append(r)
        log(f"วิเคราะห์ช็อต {k + 1}/{len(ep['shots'])}: คะแนน {r['score']:.0f}"
            + (f" ตัดหัว {r['head']:.2f}s" if r["head"] else "") + f" ({time.time() - t0:.1f}s)")
    # voice consistency: a character's pitch should stay close to their median across shots
    by = {}
    for r in out:
        if r.get("f0") and r.get("who"):
            by.setdefault(r["who"], []).append(r["f0"])
    for k, r in enumerate(out):
        # the first shot has no shot before it to lead its line in under: it is judged as edited without a J-cut
        v = r["solo"] if k == 0 and r.get("solo") else r
        r["flags"] = [f for f in v.get("base_flags", r["flags"]) if not f.startswith("voice_")]
        r["voice_dev"] = None
        r["score"] = v.get("base_score", r["score"])
        vals = by.get(r.get("who")) or []
        if r.get("f0") and len(vals) >= 3:
            dev = 12 * math.log2(r["f0"] / float(np.median(vals)))
            r["voice_dev"] = round(dev, 2)
            if abs(dev) > 4.5:  # emotion moves pitch 2-4 semitones; a different voice is 5+
                r["flags"].append("voice_off")
                r["score"] = round(max(0.0, r["score"] - min(25.0, (abs(dev) - 4.5) * 5 + 10)), 1)
    cache = {"v": VERSION, "shots": shots, "order": [s["clip"] for s in ep["shots"]], "t": time.time()}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return out
