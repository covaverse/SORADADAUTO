# Thai voice (ElevenLabs, one call per line, cached) + burned subtitles + 9:16 render with ffmpeg.
import hashlib, json, os, re, subprocess, urllib.error, urllib.request, wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "tts-cache")
SR = 44100
LEAD, GAP, TAIL = 0.3, 0.25, 0.8
DEFAULT_VOICE = "deCz1h6mjB7HnY2xQz08"  # Decha


def _api(path, body=None):
    req = urllib.request.Request(
        "https://api.elevenlabs.io" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:300]
        if e.code == 401 and "payment" in msg:
            raise RuntimeError("ElevenLabs ใช้ไม่ได้: บิลค่าสมาชิกจ่ายไม่สำเร็จ — เข้า elevenlabs.io → Subscription แล้วชำระใบแจ้งหนี้ล่าสุด") from None
        if e.code == 401 and "quota" in msg:
            raise RuntimeError("เครดิต ElevenLabs หมด — เติมเครดิต หรือใช้เสียง Google") from None
        raise RuntimeError(f"ElevenLabs error {e.code}: {msg}") from None


def voices():
    out = []
    try:
        data = json.loads(_api("/v1/voices"))
        out = [{"id": v["voice_id"], "name": "ElevenLabs · " + v["name"],
                "gender": (v.get("labels") or {}).get("gender", "")} for v in data.get("voices", [])]
        out.sort(key=lambda v: (v["id"] != DEFAULT_VOICE, v["name"].lower()))
    except Exception as e:
        print("ElevenLabs voices:", e, flush=True)
    try:
        has_key = bool(_gkey())
    except RuntimeError:
        has_key = False
    g = [{"id": "google:" + n, "name": "Google · " + n + ("" if has_key else " (ยังไม่มีคีย์)"),
          "gender": "male" if n in GOOGLE_MALE else "female"} for n in GOOGLE_VOICES]
    g.sort(key=lambda v: v["gender"] != "male")
    # meta.ai speaks inside the shots (presenter talks to camera); batch/catalog mode only
    return [{"id": "meta", "name": "meta.ai · นายแบบพูดเองในคลิป (ค่าเริ่มต้น · ชุดงาน/คลัง)", "gender": ""}] + g + out


def credits():
    s = json.loads(_api("/v1/user/subscription"))
    return {"used": s.get("character_count"), "limit": s.get("character_limit")}


def tts_line(text, voice, model="eleven_v3"):
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.sha1(f"{voice}|{model}|{text}".encode()).hexdigest()[:16]
    mp3 = os.path.join(CACHE, key + ".mp3")
    if not os.path.exists(mp3):
        body = {"text": text, "model_id": model, "language_code": "th",
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}
        data = _api(f"/v1/text-to-speech/{voice}?output_format=mp3_44100_128", body)
        with open(mp3 + ".part", "wb") as f:
            f.write(data)
        os.replace(mp3 + ".part", mp3)
    return mp3


# ---- Google (Gemini TTS, same engine as AI Studio "Generate speech"); voice ids look like "google:Kore".
GOOGLE_VOICES = ["Kore", "Puck", "Zephyr", "Charon", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
                 "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
                 "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird",
                 "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"]
GOOGLE_MALE = {"Puck", "Charon", "Fenrir", "Orus", "Enceladus", "Iapetus", "Umbriel", "Algieba", "Algenib",
               "Rasalgethi", "Alnilam", "Schedar", "Achird", "Zubenelgenubi", "Sadachbia", "Sadaltager"}
_gmodel = None


def _user_env(name):
    """Read a Windows user env var live from the registry, so a key set after the server started still works."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, name)[0]
    except Exception:
        return None


def _gkey():
    k = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
         or _user_env("GEMINI_API_KEY") or _user_env("GOOGLE_API_KEY"))
    if not k:
        raise RuntimeError("ยังไม่มีคีย์ Gemini — สร้างที่ aistudio.google.com/apikey แล้วตั้งค่า GEMINI_API_KEY (ดู README)")
    return k


def _gapi(path, body=None):
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/" + path,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"x-goog-api-key": _gkey(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:400]
        if e.code == 429:
            raise RuntimeError("โควตา Gemini TTS ฟรีเต็มแล้ว — รอสักพัก/พรุ่งนี้ หรือสลับไปใช้เสียง ElevenLabs") from None
        raise RuntimeError(f"Gemini TTS error {e.code}: {msg}") from None


def _google_model():
    """Newest TTS model the key can use (names change between previews)."""
    global _gmodel
    if not _gmodel:
        names = [m["name"].split("/")[-1] for m in _gapi("models?pageSize=200").get("models", [])
                 if "tts" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", [])]
        if not names:
            raise RuntimeError("คีย์นี้ไม่มีโมเดล Gemini TTS ให้ใช้")
        names.sort(key=lambda n: ("flash" not in n, [-int(x) if x.isdigit() else 0 for x in n.replace("-", ".").split(".")]))
        _gmodel = names[0]
    return _gmodel


def _directive_leaked(path):
    """Gemini TTS now and then reads the English directive ("Read only the Thai script…") aloud before the
    script. Listen to the first seconds and report whether English instruction words came out."""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "quiet", "-t", "9", "-i", path, "-ac", "1", "-ar", "16000",
                              "-f", "f32le", "-"], capture_output=True).stdout
        a = np.frombuffer(raw, np.float32)  # whisper takes an array (a path fails here, see HANDOFF)
        segs, _ = _whisper_model().transcribe(a, vad_filter=True)
        said = " ".join(s.text for s in segs).lower()
    except Exception as e:
        print("directive check failed:", repr(e), flush=True)
        return False
    leaked = bool(re.search(r"\b(read|script|markers?|instructions?|pause briefly|aloud|speaking|style|tiktok)\b", said))
    print("directive check:", "LEAKED" if leaked else "ok", said[:80], flush=True)
    return leaked


def google_tts(text, voice, style="", _tries=3):
    """Whole script in one request (free-tier quotas count requests). Returns a cached 24 kHz wav path.
    A take where the directive leaked into the audio is thrown away and asked for again (up to _tries)."""
    out = _google_tts_once(text, voice, style)
    for k in range(_tries - 1):
        if not _directive_leaked(out):
            break
        os.remove(out)
        # last try: the script alone, no directive or style line at all, so there is nothing to read out
        plain = k == _tries - 2
        print("Gemini TTS read the instructions aloud: asking again" + (" (script only)" if plain else ""), flush=True)
        try:
            import meta
            meta._progress("เสียงพากย์หลุดอ่านคำสั่งภาษาอังกฤษ — พากย์ใหม่" + (" (ส่งแค่บท)" if plain else ""))
        except Exception:
            pass
        out = _google_tts_once(text, voice, style, plain=plain)
    return out


def _google_tts_once(text, voice, style="", plain=False):
    os.makedirs(CACHE, exist_ok=True)
    try:
        _gkey()
    except RuntimeError:
        # No API key on this machine: speak it on the AI Studio web page (user's Google login), as on quota errors.
        out = os.path.join(CACHE, hashlib.sha1(f"web|{voice}|{text}".encode()).hexdigest()[:16] + ".wav")
        if not os.path.exists(out):
            import aistudio
            print("No Gemini API key: using AI Studio web", flush=True)
            aistudio.tts(text, voice, out + ".part.wav", "")
            os.replace(out + ".part.wav", out)
        return out
    model = _google_model()
    key = hashlib.sha1(f"g2|{voice}|{model}|{style}|{text}".encode()).hexdigest()[:16] + ("p" if plain else "")  # bump g2 when the prompt changes
    out = os.path.join(CACHE, key + ".wav")
    if not os.path.exists(out):
        # English directive + explicit "do not read" — a bare Thai style line got read aloud as narration.
        prompt = text if plain else ("Read ONLY the Thai script between the ### markers aloud, in Thai. "
                  "Never say these instructions or the markers. Pause briefly after each line."
                  + (f" Speaking style: {style.strip()}" if style.strip() else "")
                  + "\n###\n" + text + "\n###")
        try:
            res = _gapi(f"models/{model}:generateContent", {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
        except RuntimeError as e:
            if "โควตา" not in str(e):
                raise
            # API free quota used up: speak it on the AI Studio web page instead (separate quota, user's Google login).
            # The page reads the box aloud as-is, so send only the script lines, no directive.
            import aistudio
            print("Gemini API quota full: using AI Studio web", flush=True)
            aistudio.tts(text, voice, out + ".part.wav", "")  # a Thai style line would be read out too
            os.replace(out + ".part.wav", out)
            return out
        try:
            b64 = res["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
        except (KeyError, IndexError):
            raise RuntimeError("Gemini ไม่ส่งเสียงกลับมา: " + json.dumps(res, ensure_ascii=False)[:300])
        import base64
        with wave.open(out + ".part", "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(base64.b64decode(b64))
        os.replace(out + ".part", out)
    return out


def _clean_tail(a):
    """Gemini TTS sometimes appends a short click/breath burst after the last word, and the file ends inside
    it, which sounds like a mic being cut. Drop a final burst under 0.4 s that follows a pause, then fade
    the last 60 ms so the narration never ends on a hard edge."""
    # (the burst check below uses frames of 10 ms)
    hop = int(0.01 * SR)
    env = np.array([np.abs(a[i:i + hop]).max() if len(a[i:i + hop]) else 0 for i in range(0, len(a), hop)])
    if not len(env):
        return a
    raw_loud = env > max(0.02, env.max() * 0.06)
    # bridge dips shorter than 50 ms so one crackly burst counts as one run
    loud = np.convolve(raw_loud.astype(int), np.ones(5, int), mode="same") > 0
    idx = np.flatnonzero(raw_loud)
    if len(idx):
        last = idx[-1]
        k = last
        while k > 0 and loud[k - 1]:
            k -= 1  # start of the final loud run
        g = k - 1
        while g > 0 and not loud[g]:
            g -= 1  # end of the speech before the gap
        if (last - k) < 25 and (k - g) >= 15 and g > 0:  # <0.25 s blip after a >=0.15 s pause: not a word
            a = a[: (g + 1) * hop + int(0.12 * SR)]
        else:
            a = a[: (last + 1) * hop + int(0.12 * SR)]  # trim trailing silence/noise after the last sound
    n = min(len(a), int(0.06 * SR))
    if n:
        a = a.copy()
        a[-n:] *= np.linspace(1, 0, n, dtype=a.dtype)
    return a


def _split_at_pauses(a, n, weights=None):
    """Cut one narration into n spoken segments at pauses. With `weights` (chars per line), each cut is the
    pause nearest where that line should end at an even speaking rate; otherwise the n-1 longest pauses.
    Returns [(start_s, end_s)]."""
    hop = int(0.01 * SR)
    env = np.array([np.abs(a[i:i + hop]).max() if len(a[i:i + hop]) else 0 for i in range(0, len(a), hop)])
    loud = env > max(0.02, env.max() * 0.06)
    idx = np.flatnonzero(loud)
    if not len(idx):
        return [(0, len(a) / SR)] * n
    first, last = idx[0], idx[-1]
    gaps, run = [], None
    for i in range(first, last + 1):
        if not loud[i]:
            run = i if run is None else run
        elif run is not None:
            gaps.append((i - run, run, i)); run = None
    if weights and len(weights) == n and n > 1:
        cand = [g for g in gaps if g[0] >= 12]  # pauses of 120 ms or more
        total = sum(weights)
        cuts, prev = [], first
        for k in range(1, n):
            want = first + (last - first) * sum(weights[:k]) / total
            room = [g for g in cand if g[1] > prev and g not in cuts]
            if room:
                g = min(room, key=lambda g: abs((g[1] + g[2]) / 2 - want))
                if abs((g[1] + g[2]) / 2 - want) < (last - first) * 0.6 / n:
                    cuts.append(g); prev = g[2]; continue
            w = int(want); cuts.append((0, w, w)); prev = w  # no pause nearby: cut at the expected time
    else:
        cuts = sorted(sorted(gaps, reverse=True)[:n - 1], key=lambda g: g[1])
    bounds, s = [], first
    for _, g0, g1 in cuts:
        bounds.append((s * 0.01, g0 * 0.01)); s = g1
    bounds.append((s * 0.01, (last + 1) * 0.01))
    while len(bounds) < n:  # fewer pauses than lines: split the longest segment evenly
        i = max(range(len(bounds)), key=lambda k: bounds[k][1] - bounds[k][0])
        b0, b1 = bounds[i]; mid = (b0 + b1) / 2
        bounds[i:i + 1] = [(b0, mid), (mid, b1)]
    return bounds


_whisper = None


# ---------- machine-adaptive speed: Whisper on the GPU when there is one, a smaller Whisper on low RAM,
# a hardware video encoder on weak CPUs. Overrides: AC_WHISPER=<model>, AC_WHISPER_DEVICE=cpu|cuda,
# AC_ENCODER=libx264|h264_nvenc|h264_qsv|h264_amf.
_ENC = None
HW_ARGS = {
    "h264_nvenc": lambda q: ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", str(q + 4),
                             "-b:v", "0", "-pix_fmt", "yuv420p"],
    "h264_qsv": lambda q: ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", str(q + 3), "-pix_fmt", "nv12"],
    "h264_amf": lambda q: ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", str(q + 3),
                           "-qp_p", str(q + 5), "-pix_fmt", "yuv420p"],
}


def _ram_gb():
    try:
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                        ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
        m = M(); m.l = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.total / 2 ** 30
    except Exception:
        return 16


def _encoder():
    """libx264 on a strong CPU (as fast as hardware and the best quality per size); on 8 or fewer threads the
    first hardware encoder that really encodes a test clip."""
    global _ENC
    if _ENC:
        return _ENC
    want = os.environ.get("AC_ENCODER", "").strip()
    cands = [want] if want else ([] if (os.cpu_count() or 4) > 8 else list(HW_ARGS))
    _ENC = "libx264"
    for e in cands:
        if e == "libx264" or e not in HW_ARGS:
            break
        out = os.path.join(os.environ.get("TEMP", "."), f"ac_enc_test_{e}.mp4")
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=1",
                            *HW_ARGS[e](18), out], capture_output=True)
        ok = r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000
        try:
            os.remove(out)
        except OSError:
            pass
        if ok:
            _ENC = e
            break
    print(f"[speed] video encoder: {_ENC}", flush=True)
    return _ENC


def venc(q=18, final=False):
    """ffmpeg video-codec arguments for quality q (x264 CRF scale)."""
    e = _encoder()
    # The finished reel is uploaded through Playwright, which refuses files over 50 MB: cap the bitrate so even a
    # 55 s clip stays under it (7 Mbit/s is still above what Facebook keeps for Reels).
    cap = ["-maxrate", "7M", "-bufsize", "14M"] if final else []
    if e in HW_ARGS:
        return HW_ARGS[e](q) + cap
    return ["-c:v", "libx264", "-preset", "medium" if final else "veryfast", "-crf", str(q)] + cap


def _cuda_dlls():
    """pip's nvidia-cublas/cudnn wheels keep their DLLs in site-packages/nvidia/*/bin: put them on the path."""
    import glob, site
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def load_whisper():
    """large-v3 when RAM allows (best Thai), else medium/small; on an NVIDIA GPU float16 (about 6x faster here),
    falling back to the CPU if the GPU libraries are missing."""
    from faster_whisper import WhisperModel
    ram = _ram_gb()
    size = os.environ.get("AC_WHISPER") or ("large-v3" if ram >= 12 else "medium" if ram >= 7 else "small")
    dev = os.environ.get("AC_WHISPER_DEVICE", "")
    if dev != "cpu":
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                _cuda_dlls()
                m = WhisperModel(size, device="cuda", compute_type="float16")
                m.transcribe(np.zeros(16000, np.float32), language="th")  # loads cuBLAS/cuDNN now, not mid-clip
                print(f"[speed] Whisper {size} on GPU", flush=True)
                return m
        except Exception as e:
            print(f"[speed] GPU Whisper unavailable ({str(e)[:120]}), using CPU", flush=True)
    print(f"[speed] Whisper {size} on CPU", flush=True)
    return WhisperModel(size, device="cpu", compute_type="int8")


def _align_whisper(a, lines):
    """Line timings for one continuous narration: Whisper word times, matched to the script by Thai letters
    (digits/English are spelled differently in the script, so they only fall between anchors), then each
    cut snapped to the nearest pause. Returns [(start_s, end_s)] per line."""
    global _whisper
    import difflib, re as _re
    from faster_whisper import WhisperModel
    if _whisper is None:
        _whisper = load_whisper()
    a16 = np.interp(np.arange(0, len(a), SR / 16000), np.arange(len(a)), a).astype(np.float32)  # 44.1k -> 16k
    # condition_on_previous_text=False: otherwise Whisper sometimes skips whole stretches of clean speech.
    segs, _ = _whisper.transcribe(a16, language="th", word_timestamps=True, condition_on_previous_text=False)
    keep = lambda s: _re.sub(r"[^ก-ฮะ-ฺเ-๎]", "", s)
    heard, times = "", []
    for s in segs:
        for w in s.words:
            k = keep(w.word)
            for i in range(len(k)):
                times.append(w.start + (w.end - w.start) * (i + 0.5) / max(1, len(k)))
            heard += k
    script = [keep(l) for l in lines]
    joined = "".join(script)
    if len(heard) < len(joined) * 0.5:
        raise RuntimeError("transcript too short")
    sm = difflib.SequenceMatcher(None, joined, heard, autojunk=False)
    m = {}
    for b in sm.get_matching_blocks():
        for k in range(b.size):
            m[b.a + k] = b.b + k
    known = sorted(m)

    def t_at(i):  # time where script letter i is spoken (nearest matched letter)
        j = min(known, key=lambda k: abs(k - i))
        return times[m[j]]
    # Rough cut = between the last letter of line k and the first of line k+1, then snap to a pause.
    base = _split_at_pauses(a, len(lines))  # just to reuse its pause finder below
    hop = int(0.01 * SR)
    env = np.array([np.abs(a[i:i + hop]).max() if len(a[i:i + hop]) else 0 for i in range(0, len(a), hop)])
    quiet = env <= max(0.02, env.max() * 0.06)
    cuts, pos = [], 0
    for k in range(len(lines) - 1):
        pos += len(script[k])
        want = (t_at(pos - 1) + t_at(pos)) / 2 if script[k] and pos < len(joined) else None
        if want is None:
            cuts.append(base[k][1]); continue
        lo, hi = int((want - 0.45) * 100), int((want + 0.45) * 100)
        qs = [i for i in range(max(0, lo), min(len(quiet), hi)) if quiet[i]]
        cuts.append((min(qs, key=lambda i: abs(i / 100 - want)) / 100) if qs else want)
    speech = np.flatnonzero(~quiet)
    first, last = (speech[0] / 100, (speech[-1] + 1) / 100) if len(speech) else (0, len(a) / SR)
    edges = [first] + cuts + [last]
    return [(edges[i], edges[i + 1]) for i in range(len(lines))]


def _pcm(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def has_audio(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    return bool(out.strip())


def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", path]).strip())


def build_voice(lines, voice, job, log=print, style=""):
    """TTS the script into voice.wav and return subtitle cues (one per line)."""
    parts, cues, t = [np.zeros(int(LEAD * SR), np.float32)], [], LEAD
    if voice.startswith("google:"):
        log("พากย์ด้วย Google (Gemini) ทั้งบทในครั้งเดียว")
        a = _clean_tail(_pcm(google_tts("\n".join(lines), voice.split(":", 1)[1], style)))
        try:
            log("จับจังหวะซับด้วย Whisper")
            bounds = _align_whisper(a, lines)
        except Exception as e:  # Whisper missing/failed: fall back to pause + character-share cutting
            print("whisper align failed:", e, flush=True)
            bounds = _split_at_pauses(a, len(lines), [len(l) for l in lines])
        for (s, e), line in zip(bounds, lines):
            cues.append({"start": t + s, "end": t + e, "text": line})
        parts.append(a)
        t += len(a) / SR
    for i, line in enumerate(lines if not voice.startswith("google:") else []):
        log(f"พากย์บรรทัด {i + 1}/{len(lines)}")
        a = _pcm(tts_line(line, voice))
        cues.append({"start": t, "end": t + len(a) / SR, "text": line})
        parts += [a, np.zeros(int(GAP * SR), np.float32)]
        t += len(a) / SR + GAP
    audio = np.concatenate(parts)
    pcm16 = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(os.path.join(job, "voice.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm16.tobytes())
    return cues, len(audio) / SR


def _ts(s):
    h, m = int(s // 3600), int(s % 3600 // 60)
    return f"{h}:{m:02d}:{s % 60:05.2f}"


_MARKS = set("ัิีึืฺุู็่้๊๋์ํ๎")      # sit on the previous letter: never start a line
_FOLLOW = set("ะาำๅๆ") | _MARKS            # attach to the previous letter
_LEAD = set("เแโใไ")                       # attach to the next letter: never end a line


def _vis(s):
    return sum(1 for c in s if c not in _MARKS)


def _label_fit(lab, n=11, most=15):
    """A label up to `most` letters stays on ONE line with a smaller font: _wrap can only break between letters
    (no Thai word list here), which split words ("ไฟถนนโซ|ล่าเซลล์", "ไม่ต้องเดิ|นสายไฟ", 5 Dec 2026)."""
    v = _vis(lab)
    if n < v <= most:
        return rf"{{\fs{int(158 * n / v)}}}" + lab, 1
    w = _wrap(lab, n)
    return w, 1 + w.count(r"\N")


def _wrap(text, n=20):
    """Balanced line breaks for Thai. Prefer spaces; with none nearby (Thai often has none), break at a
    letter boundary that doesn't split a vowel or tone mark from its consonant. libass can't do this itself."""
    text = text.strip()
    total = _vis(text)
    if total <= n:
        return text
    lines_needed = -(-total // n)
    target = total / lines_needed
    out, rest = [], text
    while _vis(rest) > n and len(out) < lines_needed - 1:
        # index where the visible count reaches the target
        cnt, want = 0, len(rest)
        for i, c in enumerate(rest):
            if c not in _MARKS:
                cnt += 1
            if cnt >= target:
                want = i + 1
                break
        spaces = [i for i, c in enumerate(rest) if c == " " and abs(i - want) <= max(3, target * 0.4)]
        if spaces:
            cut = min(spaces, key=lambda i: abs(i - want))
            out.append(rest[:cut].strip()); rest = rest[cut + 1:].strip()
            continue
        # labels like "ตะขอหน้า+ซับใน" have no spaces: break after + or / rather than inside a word ("ตะขอห|น้า")
        joins = [i for i in range(1, len(rest)) if rest[i - 1] in "+/" and abs(i - want) <= max(3, target * 0.6)]
        if joins:
            cut = min(joins, key=lambda i: abs(i - want))
            out.append(rest[:cut].strip()); rest = rest[cut:].strip()
            continue
        safe =[i for i in range(1, len(rest)) if rest[i] not in _FOLLOW and rest[i - 1] not in _LEAD
                and rest[i] != " " and abs(i - want) <= max(4, target * 0.35)]
        cut = min(safe, key=lambda i: abs(i - want)) if safe else want
        out.append(rest[:cut].strip()); rest = rest[cut:].strip()
    out.append(rest)
    return r"\N".join(l for l in out if l)


FONTS = os.path.join(HERE, "fonts")  # Kanit Black/Bold, Mitr Bold (OFL) for headlines
Y, W, K = "&H0000E5FF", "&H00FFFFFF", "&H00000000"


def split_hook(hook):
    """'kicker | main with [keyword] | answer' -> (kicker, before, keyword, after, answer). Plain text = main only."""
    parts = [p.strip() for p in (hook or "").split("|")]
    kicker, main, answer = (parts + ["", ""])[:3] if len(parts) >= 3 else ("", parts[0], parts[1] if len(parts) > 1 else "")
    m = re.match(r"(.*?)\[(.+?)\](.*)", main)
    before, kw, after = (m.group(1).strip(), m.group(2).strip(), m.group(3).strip()) if m else (main, "", "")
    clean = lambda s: s.replace("[", "").replace("]", "")  # only the first [keyword] is styled; drop stray brackets
    return clean(kicker), clean(before), kw, clean(after), clean(answer)


def hook_events(hook, hl_style="keyword", anim=True, secs=3.0, size=76):
    """ASS styles + events for the opening headline, and when its sound effects should play."""
    if not (hook or "").strip():
        return [], [], []
    kicker, before, kw, after, answer = split_hook(hook)
    end = _ts(secs)
    pop = r"\fscx30\fscy30\t(0,150,\fscx115\fscy115)\t(150,260,\fscx100\fscy100)" if anim else ""

    def shake(base):
        return (rf"\t(260,300,\frz{base + 3})\t(300,340,\frz{base - 3})\t(340,380,\frz{base + 2})"
                rf"\t(380,420,\frz{base})") if anim else ""

    def late(ms):  # span that appears ms after the headline, with its own pop
        return rf"\alpha&HFF&\t({ms},{ms + 1},\alpha&H00&)" if anim else ""
    styles, events, sfx = [], [], [0.0] if anim else []
    if kicker:
        styles.append(f"Style: Kick,Kanit Bold,60,{W},&H000000FF,{K},&H00000000,0,0,0,0,100,100,0,0,1,6,0,8,60,60,225,222")
        events.append(f"Dialogue: 2,{_ts(0)},{end},Kick,,0,0,0,,{{\\fad(120,250)}}{kicker}")
    if hl_style == "qa":
        q = before + kw + after
        styles.append(f"Style: H,Mitr,118,{Y},&H000000FF,&H00301010,&H96000000,-1,0,0,0,100,100,0,0,1,12,6,8,40,40,300,222")
        text = rf"{{\fad(0,250)\frz-4{pop}{shake(-4)}}}{_wrap(q, 16)}"
        if answer:
            text += rf"\N{{\c{W}{late(600)}}}{answer}"
            sfx.append(0.6) if anim else None
        events.append(f"Dialogue: 1,{_ts(0)},{end},H,,0,0,0,,{text}")
    elif hl_style == "keyword":
        styles.append(f"Style: H,Kanit Black,104,{W},&H000000FF,{K},&H96000000,0,0,0,0,100,100,0,0,1,10,7,8,50,50,300,222")
        if kw:
            text = (rf"{{\fad(0,250){pop}{shake(0)}}}{before}\N"
                    rf"{{\c{Y}\fs150{late(380)}}}{kw}{{\c{W}\fs104}}{after}")
            sfx.append(0.38) if anim else None
        else:
            text = rf"{{\fad(0,250){pop}{shake(0)}}}{_wrap(before + after, 14)}"
        if answer and not kw:
            text += rf"\N{{\c{Y}{late(500)}}}{answer}"
        events.append(f"Dialogue: 1,{_ts(0)},{end},H,,0,0,0,,{text}")
    else:  # classic
        styles.append(f"Style: H,Leelawadee UI,{int(size * 1.45)},{Y},&H000000FF,{K},&H64000000,-1,0,0,0,100,100,0,0,1,9,4,8,60,60,330,222")
        line = " ".join(x for x in (before + kw + after, answer) if x)
        events.append(f"Dialogue: 1,{_ts(0)},{end},H,,0,0,0,,{{\\fad(80,250){pop}}}{_wrap(line, 14)}")
    return styles, events, sfx


def cta_events(start, end, text="กดตะกร้าเลย!", sub="ตะกร้าอยู่ใต้คลิป หรือในคอมเมนต์"):
    """End card text (the product picture is overlaid by ffmpeg in compose)."""
    styles = [f"Style: CTA,Kanit Black,96,{K},&H000000FF,{Y},{Y},0,0,0,0,100,100,0,0,3,26,0,8,60,60,1270,222",
              f"Style: CTA2,Kanit Bold,58,{W},&H000000FF,{K},&H00000000,0,0,0,0,100,100,0,0,1,6,0,8,60,60,470,222"]
    pop = r"\fscx40\fscy40\t(0,160,\fscx112\fscy112)\t(160,280,\fscx100\fscy100)\t(600,700,\fscx106\fscy106)\t(700,800,\fscx100\fscy100)"
    events = [f"Dialogue: 3,{_ts(start)},{_ts(end)},CTA2,,0,0,0,,{{\\fad(150,0)}}{sub}",
              f"Dialogue: 3,{_ts(start + 0.15)},{_ts(end)},CTA,,0,0,0,,{{{pop}}}{text}"]
    return styles, events


_NUMWORD = "ศูนย์|หนึ่ง|เอ็ด|สอง|ยี่|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า|สิบ|ร้อย|พัน|หมื่น|แสน|ล้าน"


def label_digits(label):
    """On-screen labels read better as digits: "★ สี่จุดสี่" -> "★ 4.4", "สี่สิบครั้ง" -> "40 ครั้ง"."""
    import auto  # number reader lives there; imported lazily (auto imports this module)

    def conv(m):
        one = dict(zip("ศูนย์ หนึ่ง สอง สาม สี่ ห้า หก เจ็ด แปด เก้า".split(), "0123456789"))
        if re.fullmatch(rf"(?:{'|'.join(one)}){{2,}}\s*", m.group(0)):  # digit by digit: สามศูนย์สี่ = 304, หกแปด = 68
            return " " + "".join(one[x] for x in re.findall("|".join(one), m.group(0))) + " "
        nums = auto._thai_numbers(m.group(0))
        if not nums:
            return m.group(0)
        n = nums[0]
        return " " + (f"{int(n):,}" if n == int(n) else f"{n:g}") + " "
    # Only a number phrase that stands alone or is followed by a unit: "สามารถ", "เก้าอี้", "แสนสวย", "ห้าม"
    # contain number syllables but are ordinary words.
    # "สี(?!่)": the unit สี (colour) must not swallow the number สี่, or "สิบสี่นิ้ว" became "10 สี่นิ้ว"
    units = ("นิ้ว|กว่า|ครั้ง|ชิ้น|สี(?![่้])|ระดับ|ชั้น|ซม|มม|เซน|มิล|กรัม|กิโล|ลิตร|มล|วัน|ชั่วโมง|นาที|วิ|เมตร|ปี|ดาว|รีวิว|คน|"
             "แผ่น|ใบ|องศา|ช่อง|โหมด|แบบ|ขนาด|ขา|หัว|ใบมีด|เท่า|รอบ|ตัว|อัน|ม้วน|คู่|ด้าน|ระบบ")
    # digits with a Thai multiplier (Shopee's "1พัน+", "1.2หมื่น") first, or "1พัน" became "1 1,000"
    for th, en in (("ไอพี", "IP"), ("ยูเอสบี", "USB"), ("แอลอีดี", "LED"), ("ไทป์ซี", "Type-C")):
        label = label.replace(th, en)  # "กันน้ำไอพีหกแปด" must read IP68, not "ไอพี 8"
    mul = {"พัน": 1000, "หมื่น": 10000, "แสน": 100000, "ล้าน": 1000000}
    label = re.sub(r"(\d+(?:\.\d+)?)\s*(พัน|หมื่น|แสน|ล้าน)", lambda m: f"{int(float(m[1]) * mul[m[2]]):,}", label)
    out = re.sub(rf"(?:{_NUMWORD})+(?:จุด(?:{_NUMWORD})+)?(?=\s|$|[★!?/+.,]|{units})\s*",
                 conv, label)
    out = re.sub(r" {2,}", " ", out).strip()
    # keep a number with the word after it ("14 นิ้ว") on one line: no-break space after digits
    out = re.sub(r"(IP|USB|LED) (\d)", r"\1\2", out)  # "IP 68" -> "IP68"
    return re.sub(r"(\d) (?=[^\s\d])", r"\1" + "\u00a0", out)


NAVY, CYAN = "&H00502010", "&H00FFE000"   # BGR: deep navy shadow, cyan highlight
COVER_Y = "&H0000D4FF"  # #ffd400, the cover's keyword yellow


def label_events(cues, labels, anim=True, cta=None, motion=False, label_y=None):
    """Fast-cut style: one big label per scene instead of subtitles. Scene 2 (the "พอเลย!" interrupt)
    is a tilted red sticker. Returns styles, events and [(sound, time)].
    motion (hype style): labels slide in from alternating sides with a motion blur, white with a thick navy
    3D shadow, numbers/★ in cyan; a small caption bar at the top carries the spoken line; whoosh on cuts."""
    if motion == "anime":
        return _anime_labels(cues, labels, anim, cta)
    if motion:
        # same look as the cover: white Kanit Black, thick black outline, soft drop shadow, yellow numbers
        styles = [f"Style: L,Kanit Black,162,{W},&H000000FF,{K},&H8C000000,0,0,0,0,100,100,0,0,1,15,8,8,40,40,330,222",
                  f"Style: Cap,Kanit Bold,54,{W},&H000000FF,&H70000000,&H70000000,0,0,0,0,100,100,0,0,3,14,0,8,90,90,120,222"]
    else:
        styles = [f"Style: L,Kanit Black,158,{W},&H000000FF,{K},&H96000000,0,0,0,0,100,100,0,0,1,13,8,8,40,40,300,222"]
    styles.append(f"Style: LS,Kanit Black,230,{W},&H000000FF,&H003A2BE6,&H003A2BE6,0,0,0,0,100,100,0,0,3,40,0,5,40,40,0,222")
    labels = [label_digits(l) for l in labels]
    pop = r"\fscx45\fscy45\t(0,120,\fscx112\fscy112)\t(120,220,\fscx100\fscy100)" if anim else ""
    hot = COVER_Y if motion else Y
    events, sfx = [], []
    for i, (c, lab) in enumerate(zip(cues, labels)):
        start = 0 if i == 0 else c["start"]
        end = cues[i + 1]["start"] if i + 1 < len(cues) else c["end"] + 0.3
        if cta:
            if start >= cta[0] - 0.3:
                continue
            end = min(end, cta[0])
        lab = lab.strip()
        ly = label_y[i] if label_y and i < len(label_y) else None
        if i == 1 and _vis(lab) <= 10:
            shake = r"\t(250,290,\frz2)\t(290,330,\frz-9)\t(330,370,\frz-3)\t(370,410,\frz-5)" if motion else ""
            at = rf"\an5\pos(540,{ly})" if ly else ""  # for the sticker, ly is its centre y
            events.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},LS,,0,0,0,,{{{at}\\frz-5{pop}{shake}}}{lab}")
        else:
            # numbers and ★ in the highlight colour; the rest white
            fit = _label_fit(lab)[0]
            tag, body = (fit.split("}", 1)[0] + "}", fit.split("}", 1)[1]) if fit.startswith("{") else ("", fit)
            txt = tag + re.sub(r"(★\s*[\d.,+]+|[\d][\d.,+%°]*)", lambda m: rf"{{\c{hot}}}{m.group(0)}{{\c{W}}}", body)
            y = ly or LABEL_TOP
            if motion and anim:
                x0 = -300 if i % 2 == 0 else 1380   # alternate sides
                enter = rf"\an8\move({x0},{y},540,{y},0,170)\blur10\t(0,170,\blur0)\fscx115\fscy115\t(170,280,\fscx100\fscy100)"
                events.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},L,,0,0,0,,{{{enter}}}{txt}")
            else:
                at = rf"\an8\pos(540,{y})" if ly else ""
                events.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},L,,0,0,0,,{{{at}{pop}}}{txt}")
        if motion:
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{_wrap(label_digits(c['text']), 26)}")
        if anim:
            sfx.append(("whoosh" if motion and i > 0 else "pop", max(0.0, start - (0.08 if motion and i > 0 else 0))))
    return styles, events, sfx


def _burst(cx, cy, r1, r2, n=14, seed=0):
    """ASS vector drawing of a manga starburst centred on (cx, cy)."""
    import math, random
    rnd = random.Random(seed)
    pts = []
    for k in range(n * 2):
        a = math.pi * k / n
        r = (r1 if k % 2 == 0 else r2) * rnd.uniform(0.9, 1.1)
        pts.append((cx + r * math.cos(a) * 1.25, cy + r * math.sin(a) * 0.62))
    return "m " + " l ".join(f"{int(x)} {int(y)}" for x, y in pts)


def _anime_labels(cues, labels, anim, cta):
    """Anime/manga edit labels: white Kanit with a thick black outline and a hard red drop shadow, tilted,
    slammed in (overshoot), over a yellow starburst that pops behind it; the "พอเลย!" scene gets a red burst."""
    styles = [f"Style: A,Kanit Black,118,{W},&H000000FF,&H00000000,&H002A1FE0,0,0,0,0,100,100,0,0,1,14,10,5,40,40,0,222",
              "Style: B,Arial,10,&H0000D4FF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,8,0,7,0,0,0,222",
              f"Style: Cap,Kanit Bold,54,{W},&H000000FF,&H70000000,&H70000000,0,0,0,0,100,100,0,0,3,14,0,2,90,90,170,222"]
    labels = [label_digits(l) for l in labels]
    events, sfx = [], []
    stop = next((i for i, l in enumerate(labels) if "พอเลย" in l), -1)
    for i, (c, lab) in enumerate(zip(cues, labels)):
        start = 0 if i == 0 else c["start"]
        end = cues[i + 1]["start"] if i + 1 < len(cues) else c["end"] + 0.3
        if cta:
            if start >= cta[0] - 0.3:
                continue
            end = min(end, cta[0])
        tilt = -6 if i % 2 else 5
        y = 215  # top band: keep the presenter's eyes visible
        slam = (r"\fscx220\fscy220\alpha&HFF&\t(0,90,\alpha&H00&\fscx92\fscy92)\t(90,170,\fscx104\fscy104)"
                r"\t(170,240,\fscx100\fscy100)") if anim else ""
        colour = "&H002A1FE0" if i == stop else "&H0000D4FF"   # red burst on the interrupt, yellow otherwise
        burst = _burst(540, y, 265, 170, seed=i)
        grow = r"\fscx30\fscy30\t(0,120,\fscx108\fscy108)\t(120,200,\fscx100\fscy100)" if anim else ""
        events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},B,,0,0,0,,{{\\an7\\pos(0,0)\\org(540,{y})\\frz{tilt}"
                      f"\\1c{colour}\\bord8\\3c&H000000&{grow}\\p1}}{burst}{{\\p0}}")
        txt = re.sub(r"(★\s*[\d.,+]+|[\d][\d.,+%°]*)", lambda m: rf"{{\c{CYAN}}}{m.group(0)}{{\c{W}}}", lab.strip())
        n = _vis(lab.strip())
        if n > 11:  # Thai has no spaces: shrink long labels onto one line instead of breaking mid-word
            txt = "{\\fs" + str(max(70, int(118 * 11 / n))) + "}" + txt
        events.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},A,,0,0,0,,{{\\pos(540,{y})\\frz{tilt}{slam}}}{txt}")
        events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{_wrap(label_digits(c['text']), 26)}")
        if anim:
            sfx.append(("whoosh" if i > 0 else "pop", max(0.0, start - (0.08 if i > 0 else 0))))
    return styles, events, sfx


LABEL_TOP, LABEL_LOW = 330, 1150  # hype label slots (\an8 top y): under the caption bar / lower chest


def face_spans(video, times, samples=3, span=0.6):
    """Vertical extent (top, bottom) in 1920-high frame coordinates of faces seen around each time, or None.
    OpenCV YuNet (autoclip/face_yunet.onnx) on a few downscaled frames; without the model file every scene
    returns None and labels keep their usual top slot."""
    model = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_yunet.onnx")
    try:
        import cv2
        if not os.path.exists(model):
            raise FileNotFoundError(model)
    except (ImportError, FileNotFoundError):
        return [None] * len(times)  # no detector: labels stay in their usual top slot
    yn = None
    cap = cv2.VideoCapture(video)
    out = []
    for t in times:
        top = bot = None
        # t = (start, end): sample across the whole scene, which can span two shots; a number = a short window
        a, b = (t[0] + 0.15, t[1] - 0.15) if isinstance(t, (tuple, list)) else (t - span / 2, t + span / 2)
        n = max(samples, int((b - a) / 0.8) + 1) if isinstance(t, (tuple, list)) else samples
        for k in range(n):
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, a + (b - a) * k / max(1, n - 1)) * 1000)
            ok, fr = cap.read()
            if not ok:
                continue
            h = fr.shape[0]
            small = cv2.resize(fr, (fr.shape[1] * 480 // h, 480))
            if yn is None:
                import numpy as np  # load from bytes: OpenCV can't open the Thai path (OneDrive\เดสก์ท็อป)
                buf = np.frombuffer(open(model, "rb").read(), np.uint8)
                yn = cv2.FaceDetectorYN.create("onnx", buf, np.zeros(0, np.uint8),
                                               (small.shape[1], small.shape[0]), 0.7)
            _, found = yn.detect(small)
            for (x, y, w, hh) in ([] if found is None else [r[:4] for r in found]):
                y0, y1 = (y - hh * 0.35) * 1920 / 480, (y + hh * 1.15) * 1920 / 480  # forehead/hair to chin
                top, bot = (y0, y1) if top is None else (min(top, y0), max(bot, y1))
        out.append(None if top is None else (top, bot))
    cap.release()
    return out


def label_slots(cues, labels, faces):
    """Pick the label's top y per scene: the usual top slot unless the face sits there, then the lower slot
    (whichever overlaps the face less)."""
    ys = []
    for i, lab in enumerate(labels):
        f = faces[i] if i < len(faces) else None
        sticker = i == 1 and _vis(lab.strip()) <= 10  # the "พอเลย!" sticker is centred, not top-anchored
        if sticker:
            slots, band = (960, 1400), lambda y: (y - 150, y + 150)
        else:
            h = 200 * _label_fit(label_digits(lab.strip()))[1]
            slots, band = (LABEL_TOP, LABEL_LOW), lambda y, h=h: (y, y + h)
        if not f:
            ys.append(slots[0])
            continue
        over = lambda y: max(0.0, min(band(y)[1], f[1]) - max(band(y)[0], f[0]))
        ys.append(min(slots, key=lambda y: (over(y), y != slots[0])))
    return ys


def write_ass(cues, path, font="Leelawadee UI", size=76, position="bottom", color="&H00FFFFFF", box=False,
              hook="", hook_secs=3.0, hl_style="keyword", anim=True, cta=None, labels=None, motion=False,
              label_y=None):
    """Subtitles + headline + optional end card. cta = (start, end) seconds. Returns sound-effect times.
    With labels (fast-cut story) the per-scene labels replace both the headline and the subtitles.
    label_y: per-scene label top y (see label_slots) so labels avoid the presenter's face."""
    if labels:
        h_styles, h_events, sfx = label_events(cues, labels, anim, cta, motion, label_y)
    else:
        h_styles, h_events, sfx = hook_events(hook, hl_style, anim, hook_secs, size)
    c_styles, c_events = cta_events(*cta) if cta else ([], [])
    margin = {"bottom": 420, "middle": 900, "top": 1450}.get(position, 420)
    border = "3" if box else "1"
    outline = "18" if box else "6"
    back = "&H99000000" if box else "&H00000000"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{size},{color},&H000000FF,{back if box else '&H00000000'},&H00000000,-1,0,0,0,100,100,0,0,{border},{outline},0,2,70,70,{margin},222
{chr(10).join(h_styles + c_styles)}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(head)
        for e in h_events + c_events:
            f.write(e + "\n")
        for i, c in enumerate(cues if not labels else []):
            end = c["end"] + 0.05
            if i + 1 < len(cues):  # never let two subtitle lines show at once
                end = min(end, cues[i + 1]["start"] - 0.01)
            if cta:  # the end card takes over the screen: cut any subtitle still showing
                if c["start"] >= cta[0] - 0.3:
                    continue
                end = min(end, cta[0])
            f.write(f"Dialogue: 0,{_ts(c['start'])},{_ts(end)},Sub,,0,0,0,,{_wrap(c['text'])}\n")
    return sfx


def _run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError("ffmpeg ล้มเหลว:\n" + r.stderr[-1500:])


def build_base(clips, job, log=print):
    """Normalise every clip to 1080x1920@30 with a stereo track, then join them."""
    segs = []
    for i, clip in enumerate(clips):
        log(f"ปรับขนาดคลิป {i + 1}/{len(clips)}")
        seg = f"seg{i}.mp4"
        w, h = map(int, subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                                 "stream=width,height", "-of", "csv=p=0", clip], text=True).split(",")[:2])
        if w / h > 0.75:
            # Landscape/square: full-width picture in the middle over a blurred copy (cropping would lose the product).
            vf = ("split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2,"
                  "eq=brightness=-0.06[bg];[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
                  "setsar=1,fps=30,format=yuv420p")
        else:
            vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p"
        # meta.ai downloads can start with a poster frame that has ▶ play icons on it: skip the first 0.1 s
        skip = ["-ss", "0.1"] if os.path.basename(clip).startswith("meta_") else []
        cmd = ["ffmpeg", "-y", "-v", "error", *skip, "-i", os.path.abspath(clip)]
        if has_audio(clip):
            cmd += ["-vf", vf, "-map", "0:v:0", "-map", "0:a:0"]
        else:
            cmd += ["-f", "lavfi", "-i", f"anullsrc=r={SR}:cl=stereo", "-vf", vf,
                    "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        cmd += [*venc(18), "-c:a", "aac", "-ar", str(SR), "-ac", "2", seg]
        _run(cmd, job)
        segs.append(seg)
    with open(os.path.join(job, "segs.txt"), "w", encoding="utf-8") as f:
        f.writelines(f"file '{s}'\n" for s in segs)
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "segs.txt", "-c", "copy", "base.mp4"], job)


def _sfx():
    """Synthesised pop (headline) and ding (end card) — no licensed audio."""
    os.makedirs(CACHE, exist_ok=True)
    paths = {k: os.path.join(CACHE, f"sfx_{k}.wav") for k in ("pop", "ding", "whoosh")}
    if not all(os.path.exists(p) for p in paths.values()):
        t = np.arange(int(0.14 * SR)) / SR
        pop = np.sin(2 * np.pi * (900 - 2600 * t) * t) * np.exp(-t * 28)  # quick downward "bloop"
        t2 = np.arange(int(0.9 * SR)) / SR
        ding = (np.sin(2 * np.pi * 1318.5 * t2) + 0.5 * np.sin(2 * np.pi * 1975.5 * t2)
                + 0.25 * np.sin(2 * np.pi * 2637 * t2)) * np.exp(-t2 * 5.5) / 1.75
        # whoosh: noise through a low-pass whose cutoff sweeps up then down, swelling and fading
        n3 = int(0.32 * SR)
        rng = np.random.default_rng(7)
        noise = rng.standard_normal(n3)
        x = np.linspace(0, 1, n3)
        cutoff = 300 + 5200 * np.sin(np.pi * x) ** 2
        alpha = 1 - np.exp(-2 * np.pi * cutoff / SR)
        whoosh, y = np.zeros(n3), 0.0
        for i in range(n3):
            y += alpha[i] * (noise[i] - y)
            whoosh[i] = y
        whoosh *= np.sin(np.pi * x) ** 1.5
        whoosh /= np.abs(whoosh).max() + 1e-9
        for k, a in (("pop", pop), ("ding", ding), ("whoosh", whoosh * 0.7)):
            with wave.open(paths[k], "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
                w.writeframes((np.clip(a * 0.8, -1, 1) * 32767).astype("<i2").tobytes())
    return paths


def compose(job, out="final.mp4", hook="", hl_style="keyword", anim=True, cta=True, keep_original=0.0, sub=None,
            log=print, cta_text=None):
    """Overlay headline/subtitles/end card and mix audio onto the already-built voice.wav + base.mp4.
    Cheap to call again with another headline (A/B versions)."""
    sub = sub or {}
    tl = json.load(open(os.path.join(job, "timeline.json"), encoding="utf-8"))
    cues, dur = tl["cues"], tl.get("voice", tl["duration"] - TAIL)
    img = os.path.join(job, "product.jpg")
    cta_span = None
    if cta and cta_text:  # story end card (drama): only after the last line, so the cliffhanger stays clear
        cs = dur + 0.2
        total = cs + 2.8
        cta_span = (cs, total) + tuple(cta_text)
    elif cta:
        cs = max(dur - 1.4, cues[-1]["start"] if cues else dur - 1.4)
        total = cs + 2.6
        cta_span = (cs, total) + (tuple(cta_text) if cta_text else ())  # cta_text = (big line, small line)
    else:
        total = dur + TAIL
    label_y = None
    if tl.get("labels"):  # keep the big labels off the presenter's face (checked on the cut footage)
        spans = [(c["start"], c["end"]) for c in cues]
        faces = face_spans(os.path.join(job, "base.mp4"), spans)
        if tl.get("presenter"):  # on-camera presenter but no face found (or no OpenCV): assume the upper half
            faces = [f or (150, 1050) for f in faces]
        label_y = label_slots(cues, tl["labels"], faces)
    sfx_at = write_ass(cues, os.path.join(job, "subs.ass"), hook=hook, hl_style=hl_style, anim=anim, cta=cta_span,
                       labels=tl.get("labels"), motion=tl.get("motion", False), label_y=label_y, **sub)
    fx = _sfx()
    ins = ["-stream_loop", "-1", "-i", "base.mp4", "-i", "voice.wav"]
    n = 2
    v = "[0:v]"
    fc = []
    if cta and cta_text:  # hold the last frame under the end card instead of looping back to the start
        ins[0:4] = ["-i", "base.mp4"]
        fc.append(f"[0:v]tpad=stop_mode=clone:stop_duration={total:.2f}[bv]")
        v = "[bv]"
    if cta_span:
        cs = cta_span[0]
        fc.append(f"{v}drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill:enable='gte(t,{cs:.2f})'[dim]")
        v = "[dim]"
        if os.path.exists(img):
            ins += ["-loop", "1", "-framerate", "30", "-t", f"{total:.2f}", "-i", "product.jpg"]  # cwd = job
            fc.append(f"[{n}:v]scale=600:600:force_original_aspect_ratio=decrease,pad=iw+28:ih+28:14:14:white,"
                      f"format=rgba,fade=in:st={cs:.2f}:d=0.25:alpha=1[card]")
            fc.append(f"{v}[card]overlay=(W-w)/2:560:enable='gte(t,{cs:.2f})'[ov]")
            v = "[ov]"
            n += 1
    fonts = os.path.relpath(FONTS, os.path.abspath(job)).replace("\\", "/")
    fc.append(f"{v}subtitles=subs.ass:fontsdir='{fonts}',fade=t=out:st={total - 0.4:.2f}:d=0.4[v]")
    mix = [f"[1:a]aresample={SR},pan=stereo|c0=c0|c1=c0[n]"]
    labels = ["[n]"]
    if keep_original > 0:
        mix.append(f"[0:a]volume={keep_original}[o]")
        labels.append("[o]")
    sfx_list = [s if isinstance(s, tuple) else ("pop", s) for s in sfx_at]
    for k, (name, at) in enumerate(sfx_list + ([("ding", cta_span[0])] if cta_span else [])):
        ins += ["-i", fx[name]]
        ms = int(at * 1000)
        mix.append(f"[{n}:a]aresample={SR},pan=stereo|c0=c0|c1=c0,adelay={ms}|{ms},volume=0.55[s{k}]")
        labels.append(f"[s{k}]")
        n += 1
    # Fade everything out with the picture so nothing (voice, clip sound, ding) stops mid-sound at the cut.
    mix.append("".join(labels) + f"amix=inputs={len(labels)}:duration=longest:normalize=0,"
               f"afade=t=out:st={total - 0.45:.2f}:d=0.45[a]")
    _run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc + mix), "-map", "[v]", "-map", "[a]",
          "-t", f"{total:.2f}", *venc(20, final=True), "-c:a", "aac", "-b:a", "192k",
          "-movflags", "+faststart", out], job)
    return os.path.join(job, out)


SOCIAL = re.compile(r"★|รีวิว|ขายแล้ว|ขายไป|ยอดขาย|คะแนน")


def _card_scene(job, out, d):
    """Product photo on a warm background with a slow push-in (the "proof"/product beat of a fast-cut reel)."""
    frames = max(2, int(d * 30))
    _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0xFFD873:s=1080x1920:r=30:d={d:.2f}",
          "-loop", "1", "-framerate", "30", "-t", f"{d:.2f}", "-i", "product.jpg",
          "-f", "lavfi", "-t", f"{d:.2f}", "-i", f"anullsrc=r={SR}:cl=stereo",
          "-filter_complex", "[1:v]scale=860:860:force_original_aspect_ratio=decrease,pad=iw+36:ih+36:18:18:white[p];"
          f"[0:v][p]overlay=(W-w)/2:(H-h)/2+140,zoompan=z='min(1+on*0.0025,1.12)':x='iw/2-(iw/zoom/2)':"
          f"y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=30,setsar=1,format=yuv420p[v]",
          "-map", "[v]", "-map", "2:a", "-frames:v", str(frames), *venc(18), "-c:a", "aac", "-ar", str(SR), "-ac", "2", out], job)


TRANSITIONS = ["zoomin", "hblur", "fadewhite", "slideleft", "zoomin", "smoothleft", "hblur", "circleopen"]
XF = 0.25  # transition length (s)
# punch-in: start 16% zoomed and settle to 100% over 0.35 s
PUNCH = "scale=w='trunc(1080*(1+0.16*max(0\\,1-t/0.35))/2)*2':h=-2:eval=frame,crop=1080:1920,setsar=1"
SHAKE = "crop=1000:1778:x='40+18*sin(t*70)':y='71+18*cos(t*55)',scale=1080:1920,setsar=1"


ANIME_TRANSITIONS = ["fadewhite", "radial", "zoomin", "fadewhite", "slideleft", "circleopen", "zoomin", "hblur"]


def _speedlines():
    """Manga radial speed lines (transparent PNG, clear middle) — drawn once, no text, cached."""
    p = os.path.join(CACHE, "speedlines.png")
    if os.path.exists(p):
        return p
    from PIL import Image, ImageDraw
    import math, random
    os.makedirs(CACHE, exist_ok=True)
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rnd = random.Random(3)
    cx, cy = 540, 960
    for k in range(150):
        a = rnd.uniform(0, 2 * math.pi)
        r0 = rnd.uniform(430, 640)
        w = rnd.uniform(0.006, 0.02)  # wedge width (radians)
        far = 2300
        pts = [(cx + r0 * math.cos(a), cy + r0 * 1.45 * math.sin(a)),
               (cx + far * math.cos(a - w), cy + far * math.sin(a - w)),
               (cx + far * math.cos(a + w), cy + far * math.sin(a + w))]
        d.polygon(pts, fill=(255, 255, 255, rnd.randint(150, 235)) if k % 3 else (0, 0, 0, 200))
    img.save(p)
    return p


def _anime_cut(job, src, off, L, out, impact, first):
    """One anime-style scene: punch-in, speed lines for the first 0.45 s, and on impact scenes an inverted
    black-and-white flash (3 frames) → RGB split + shake, like an anime hit frame."""
    lines = _speedlines()
    v = f"[0:v]{PUNCH}"
    if impact:
        v += (",hue=s=0:enable='lt(t,0.1)',negate=enable='lt(t,0.1)',eq=contrast=2.2:enable='lt(t,0.1)'"
              ",rgbashift=rh=14:bh=-14:enable='between(t,0.1,0.4)'"
              ",crop=1000:1778:x='if(lt(t,0.45),40+22*sin(t*80),40)':y='if(lt(t,0.45),71+22*cos(t*65),71)'"
              ",scale=1080:1920,setsar=1")
    v += "[b];[1:v]format=rgba,fade=t=out:st=0.25:d=0.25:alpha=1[s];[b][s]overlay=0:0:shortest=1:enable='lt(t,0.5)'[v]"
    if first:  # no speed lines over the opening headline: keep the first scene clean
        v = f"[0:v]{PUNCH}[v]"
    _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{off:.2f}", "-stream_loop", "-1", "-i", src,
          "-loop", "1", "-framerate", "30", "-t", f"{L:.2f}", "-i", lines,
          "-filter_complex", v, "-map", "[v]", "-map", "0:a", "-t", f"{L:.2f}", "-r", "30",
          *venc(18), "-c:a", "aac", "-ar", str(SR), "-ac", "2", out], job)


def build_cuts(job, cues, labels, nsegs, log=print, motion=True):
    """Fast-cut base: a new shot for every line. Footage lines rotate through the clips (later passes start
    further in, so repeats show different moments); proof lines get a product-photo card.
    motion: punch-in zoom at each scene start, camera shake on the interrupt scene, and varied transitions
    (zoom/blur/white flash/slide) that start exactly on each line so labels stay in sync."""
    lens = [duration(os.path.join(job, f"seg{i}.mp4")) for i in range(nsegs)]
    has_img = os.path.exists(os.path.join(job, "product.jpg"))
    parts, durs, used = [], [], [0, 0]
    n = len(cues)
    # Shot 1 is the "problem" shot (often someone else's old product): use it only up to the "พอเลย!" line.
    # Every line after that shows the real product, so it rotates through shots 2.. only.
    stop = next((i for i, l in enumerate(labels) if "พอเลย" in l), 0)
    # 4+ shots = a makeover story (before -> work -> after, meta.SHOT_BLOCKS): lines must follow the shots in
    # order, or the "after" line showed the messy "before" shot (wallpaper test, 5 Dec 2026)
    story_order = nsegs >= 4
    footage = [i for i in range(n) if not (has_img and SOCIAL.search(labels[i] + " " + cues[i]["text"]))
                and "ตะกร้า" not in labels[i]]  # the cart line sits under the end card
    for i, c in enumerate(cues):
        start = 0 if i == 0 else c["start"]
        end = cues[i + 1]["start"] if i + 1 < n else c["end"] + 3.0
        d = max(0.4, end - start)
        L = d + (XF if motion and i < n - 1 else 0)  # overlap for the transition into the next scene
        out = f"cut{i}.mp4"
        if has_img and SOCIAL.search(labels[i] + " " + c["text"]):
            _card_scene(job, out, L)
        else:
            after = nsegs > 1 and i > stop
            pool = list(range(1, nsegs)) if after else [0]
            u = used[after]
            k = pool[u % len(pool)]
            off = ((u // len(pool)) * 2.3) % max(0.1, lens[k] - L) if lens[k] > L else 0
            if story_order and i in footage:
                pos = footage.index(i)
                k = min(nsegs - 1, pos * nsegs // len(footage))
                same = [j for j in footage if min(nsegs - 1, footage.index(j) * nsegs // len(footage)) == k]
                off = min(max(0.0, lens[k] - L), same.index(i) * 2.0) if lens[k] > L else 0
            if nsegs == 1 and lens[0] > L:  # one continuous shot (timelapse / oneshot): keep time moving forward
                off = min(lens[0] - L, start * lens[0] / max(1.0, cues[-1]["end"]))
            used[after] += 1
            if motion == "anime":
                last = i == n - 1 or "ตะกร้า" in labels[i]
                _anime_cut(job, f"seg{k}.mp4", off, L, out, i in (stop, stop + 1) or last, i == 0)
                parts.append(out)
                durs.append(d)
                continue
            vf = []
            if motion:
                vf.append(PUNCH)
                if i == 1:
                    vf.append(SHAKE)
            _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{off:.2f}", "-stream_loop", "-1", "-i", f"seg{k}.mp4",
                  "-t", f"{L:.2f}", *(["-vf", ",".join(vf)] if vf else []), "-r", "30",
                  *venc(18), "-c:a", "aac",
                  "-ar", str(SR), "-ac", "2", out], job)
        parts.append(out)
        durs.append(d)
    if not motion or n < 2:
        with open(os.path.join(job, "cuts.txt"), "w", encoding="utf-8") as f:
            f.writelines(f"file '{p}'\n" for p in parts)
        _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "cuts.txt", "-c", "copy", "base.mp4"], job)
        return
    log("ใส่ทรานสิชันระหว่างฉาก")
    ins = sum((["-i", p] for p in parts), [])
    fc, v, a, at = [], "[0:v]", "[0:a]", 0.0
    for k in range(1, n):
        at += durs[k - 1]
        tr = (ANIME_TRANSITIONS if motion == "anime" else TRANSITIONS)[(k - 1) % len(TRANSITIONS)]
        fc.append(f"{v}[{k}:v]xfade=transition={tr}:duration={XF}:offset={at:.3f}[v{k}]")
        fc.append(f"{a}[{k}:a]acrossfade=d={XF}[a{k}]")
        v, a = f"[v{k}]", f"[a{k}]"
    _run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc), "-map", v, "-map", a,
          *venc(18), "-c:a", "aac", "-ar", str(SR), "-ac", "2",
          "base.mp4"], job)


def render(job, clips, lines, voice=DEFAULT_VOICE, keep_original=0.0, sub=None, log=print, style="", hook="",
           hl_style="keyword", anim=True, cta=True, story="classic", motion=True):
    """Full pipeline. keep_original: 0 = mute clip audio, 0.1-1 = volume under the voice.
    story="fast": lines are "spoken || on-screen label"; one shot and one big label per line."""
    lines = [l.strip() for l in lines if l.strip()]
    if not clips:
        raise RuntimeError("ยังไม่มีคลิปภาพ — เจนจาก meta.ai หรืออัปโหลดคลิปก่อน")
    if not lines:
        raise RuntimeError("ยังไม่มีบทพากย์")
    speech = [l.split("||")[0].strip() for l in lines]
    labels = [(l.split("||")[1] if "||" in l else l.split("||")[0]).strip() for l in lines]
    cues, dur = build_voice(speech, voice, job, log, style)
    json.dump({"cues": cues, "voice": dur, "duration": dur, "story": story,
               "labels": labels if story == "fast" else None, "motion": motion if motion == "anime" else bool(motion)},
              open(os.path.join(job, "timeline.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    build_base(clips, job, log)
    if story == "fast":
        log("ตัดภาพทีละฉาก")
        build_cuts(job, cues, labels, len(clips), log, motion)
    log("ตัดต่อรวมเสียง + ซับ")
    return compose(job, "final.mp4", hook, hl_style, anim, cta, keep_original, sub, log)


META_VOICE = "meta"  # voice id: the presenter speaks Thai inside the meta.ai shots themselves


def split_for_shots(lines, nshots, max_chars=120):
    """Script lines ("spoken || label") → one group per meta.ai shot (≈10 s each).
    Group 1 = up to and including "พอเลย!" (the problem shot); the rest is shared by character count.
    A group longer than max_chars spoken letters drops middle lines (meta.ai cuts speech off at 10 s).
    Returns (groups, dropped_lines)."""
    lines = [l for l in lines if l.strip()]
    lab = lambda l: (l.split("||")[1] if "||" in l else l).strip()
    spk = lambda l: l.split("||")[0].strip()
    stop = next((i for i, l in enumerate(lines) if "พอเลย" in lab(l)), None)
    # The "problem" angle has a พอเลย! beat that closes shot 1; story/top3 scripts have none, so every line is
    # shared by character count (before 2026-12-02 shot 1 then held only the first line and the others overflowed,
    # dropping "หนึ่ง/สอง" of top-3 clips).
    import itertools
    size = lambda g: sum(len(spk(l)) for l in g)

    def share(rest, k):
        """Split rest into k consecutive groups with the smallest largest group."""
        if k <= 1 or len(rest) <= 1:
            return [rest]
        best = None
        for cuts in itertools.combinations(range(1, len(rest)), min(k - 1, len(rest) - 1)):
            gs = [rest[a:b] for a, b in zip((0,) + cuts, cuts + (len(rest),))]
            if best is None or max(map(size, gs)) < max(map(size, best)):
                best = gs
        return best

    def plan(ls):
        if stop is None:
            return share(ls, nshots)
        at = ls.index(lines[stop])
        return [ls[:at + 1]] + share(ls[at + 1:], nshots - 1)

    if stop is not None and nshots <= 1:
        return [lines], []
    # Over the limit: drop a line from the fullest shot — never the hook, the problem beat, the last line (call to
    # action) or a numbered point ("1. …") of a top-3 list while anything else can go.
    numbered = lambda l: bool(re.match(r"\s*\d+\s*[.)]", lab(l)))
    keep = {0, len(lines) - 1} | ({stop} if stop is not None else set())
    ls, dropped = list(lines), []
    groups = plan(ls)
    while max(map(size, groups)) > max_chars:
        pool = [l for l in ls if lines.index(l) not in keep]
        pool = [l for l in pool if not numbered(l)] or pool
        if not pool:
            break
        # the line whose removal leaves the smallest fullest shot (fewest lines lost overall)
        out = min(pool, key=lambda l: max(map(size, plan([x for x in ls if x is not l]))))
        ls.remove(out)
        dropped.append(out)
        groups = plan(ls)
    return [g for g in groups if g], dropped


def _whisper_model():
    global _whisper
    from faster_whisper import WhisperModel
    if _whisper is None:
        _whisper = load_whisper()
    return _whisper


def render_meta(job, clips, groups, hook="", hl_style="keyword", anim=True, cta=True, sub=None, log=print, presenter=False,
                labels_on=True, cta_text=None):
    """Presenter-speaks mode: each meta.ai shot already contains its own Thai speech (groups[i] = the lines it
    was asked to say). Shots play in order, uncut, each trimmed after its last word; their audio is the voice.
    Returns (final path, notes) — notes flag shots where meta.ai didn't speak Thai."""
    build_base(clips, job, log)
    w = _whisper_model()
    notes, parts, cues, labels, tsegs, t = [], [], [], [], [], 0.0
    for i, g in enumerate(groups):
        seg = os.path.join(job, f"seg{i}.mp4")
        a = _pcm(seg)
        a16 = np.interp(np.arange(0, len(a), SR / 16000), np.arange(len(a)), a).astype(np.float32)
        segs, info = w.transcribe(a16, language=None, condition_on_previous_text=False)
        segs = list(segs)
        heard = "".join(s.text for s in segs).strip()
        log(f"ช็อต {i + 1}: meta.ai พูด ({info.language}) {heard[:60]}")
        if info.language != "th":
            notes.append(f"ช็อต {i + 1}: meta.ai พูดเป็นภาษา {info.language} ไม่ใช่ไทย — \"{heard[:80]}\"")
        end = min(len(a) / SR, (segs[-1].end + 0.35) if segs else len(a) / SR)
        a = a[:int(end * SR)]
        speech = [l.split("||")[0].strip() for l in g]
        try:
            bounds = _align_whisper(a, speech)
        except Exception as e:
            print("meta align failed:", e, flush=True)
            bounds = _split_at_pauses(a, len(speech), [len(x) for x in speech])
        for (s0, e0), line in zip(bounds, g):
            cues.append({"start": t + s0, "end": t + e0, "text": line.split("||")[0].strip()})
            labels.append((line.split("||")[1] if "||" in line else line).strip())
        out = f"tseg{i}.mp4"
        _run(["ffmpeg", "-y", "-v", "error", "-i", f"seg{i}.mp4", "-t", f"{end:.2f}", *venc(18), "-c:a", "aac", "-ar", str(SR), "-ac", "2", out], job)
        tsegs.append(out)
        parts.append(a)
        t += end
    with open(os.path.join(job, "cuts.txt"), "w", encoding="utf-8") as f:
        f.writelines(f"file '{p}'\n" for p in tsegs)
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "cuts.txt", "-c", "copy", "base.mp4"], job)
    audio = np.concatenate(parts)
    with wave.open(os.path.join(job, "voice.wav"), "wb") as wv:
        wv.setnchannels(1); wv.setsampwidth(2); wv.setframerate(SR)
        wv.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    json.dump({"cues": cues, "voice": t, "duration": t, "story": "fast" if labels_on else "drama",
               "labels": labels if labels_on else None, "motion": bool(labels_on),
               "meta_voice": True, "presenter": bool(presenter)}, open(os.path.join(job, "timeline.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log("ตัดต่อรวมเสียง + ซับ")
    return compose(job, "final.mp4", hook, hl_style, anim, cta, 0.0, sub, log, cta_text), notes
