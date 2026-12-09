"""Draw a cutlist into edit/out/<look>.mp4 (final.mp4 is never touched).

Stage A, one ffmpeg per shot (cached, three at a time): trim, grade LUT, 1080x1920, freezes, camera move (push/pull,
punch, shake, whip) with sub-pixel `perspective`, tints, sharpening, flashes.
Sound, in numpy: every shot's dialogue levelled, music bed ducked under speech, effects placed, then two-pass loudnorm.
Stage C, one ffmpeg: the shots joined, motion cards laid over, Thai subtitles (libass + HarfBuzz), x264 inside the
size budget. A card that fails to render is left out; the rest of the episode still renders."""
import concurrent.futures as cf, hashlib, json, os, time

import numpy as np

from .. import FONTS
from . import encode, ff, grade, motion, sound, textkit
from .plan import FPS as DRAMA_FPS, load_or_plan

VERSION = 2
W, H = 1080, 1920
SHAKE_PX = 16


def _f(x):
    return f"{float(x):.5f}".rstrip("0").rstrip(".") or "0"


def fps_of(cl):
    """Drama edits run at 24 fps (meta.ai's rate); product reels keep their 30 fps."""
    return int(cl.get("fps") or DRAMA_FPS)


def whip_frames(fps):
    return max(3, int(round(5 * fps / 24)))   # frames of whip on each side of a cut


def source_of(job_dir, sh):
    """The file a shot is cut from: sh['src'] (relative to the job, e.g. base.mp4) or clips/<clip>."""
    return os.path.join(job_dir, sh["src"]) if sh.get("src") else os.path.join(job_dir, "clips", sh["clip"])


# ---------- stage A ----------
def camera(sh, whip_out, fps=DRAMA_FPS):
    """perspective corner expressions for the shot's camera move. Time T = output frame / fps inside the shot."""
    T = f"(min(in,{sh['frames'] - 1})/{fps})"   # ffmpeg may filter a frame past the end; keep time inside the shot
    D = sh["frames"] / fps
    p = sh["push"]
    z = f"1+{_f(p)}*(1-{T}/{_f(D)})" if sh.get("pull") else f"1+{_f(p)}*{T}/{_f(D)}"
    dx, dy = "0", "0"
    fh = sh.get("nh", 0) / fps
    L = f"({T}-{_f(fh)})" if fh else T      # time since the picture started moving (after a name-card freeze)
    on = f"gte({T},{_f(fh)})*" if fh else ""
    if sh.get("punch", 0) > 1:
        z += f"+{on}{_f(sh['punch'] - 1)}*pow(max(0,1-{L}/0.45),3)"
    if sh.get("shake", 0) > 0:
        sd = _f(sh["shake"])
        z += f"+{on}0.035*max(0,1-{L}/{sd})"
        dx = f"{on}{SHAKE_PX}*max(0,1-{L}/{sd})*sin(2*PI*17*{L})"
        dy = f"{on}{SHAKE_PX}*max(0,1-{L}/{sd})*sin(2*PI*13*{L}+1)"
    wf = whip_frames(fps)
    w = _f(wf / fps)
    if sh.get("trans_in") == "whip":
        u = f"pow(max(0,1-{T}/{w}),2)"
        z += f"+0.16*{u}"
        dx = f"({dx})+{_f(W * 0.12)}*{u}"
    if whip_out:
        u = f"pow(max(0,({T}-{_f(D - wf / fps)})/{w}),2)"
        z += f"+0.16*{u}"
        dx = f"({dx})-{_f(W * 0.12)}*{u}"
    if sh.get("cliff"):
        tf = (sh["nh"] + sh["n_src"]) / fps
        fz = max(0.5, sh["nt"] / fps)
        z = f"({z})*(1+{_f(sh['cliff']['zoom'] - 1)}*min(1,max(0,{T}-{_f(tf)})/{_f(fz)}))"
    cx, cy = sh["focus"]
    Z = f"max(1,{z})"
    x0 = f"clip({_f(cx)}*W*(1-1/{Z})+({dx}),0,W-W/{Z})"
    y0 = f"clip({_f(cy)}*H*(1-1/{Z})+({dy}),0,H-H/{Z})"
    x1, y1 = f"{x0}+W/{Z}", y0
    x2, y2 = x0, f"{y0}+H/{Z}"
    x3, y3 = f"{x0}+W/{Z}", f"{y0}+H/{Z}"
    pts = dict(x0=x0, y0=y0, x1=x1, y1=y1, x2=x2, y2=y2, x3=x3, y3=y3)
    return "perspective=" + ":".join(f"{k}='{v}'" for k, v in pts.items()) + \
        ":interpolation=cubic:sense=source:eval=frame"


def shot_graph(sh, cl, lut_rel, whip_out, grain):
    gr = cl["grade"]
    fps = fps_of(cl)
    D = sh["frames"] / fps
    fh = sh["nh"] / fps
    ch = ["setpts=PTS-STARTPTS", "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
          f"fps={fps}", "scale=iw:ih:in_color_matrix=bt709:in_range=tv", "format=gbrp",
          f"lut3d=file='{lut_rel}':interp=tetrahedral",
          "scale=1080:1920:flags=lanczos:out_color_matrix=bt709:out_range=tv", "format=yuv420p",
          f"tpad=start={sh['nh']}:stop=-1:start_mode=clone:stop_mode=clone",
          camera(sh, whip_out == "whip", fps)]
    sat = []
    if sh.get("tint") and sh["nh"]:
        sat.append(f"if(lt(t,{_f(fh)}),{_f(sh['tint'].get('sat', 0.6))},1)")
    if sh.get("cliff"):
        tf = (sh["nh"] + sh["n_src"]) / fps
        keep = 1 - float(sh["cliff"].get("desat", 0.5))
        sat.append(f"if(gte(t,{_f(tf)}),max({_f(keep)},1-(t-{_f(tf)})/0.35*{_f(1 - keep)}),1)")
    if sat:
        ch.append("hue=s='" + "*".join(sat) + "'")
    if sh.get("tint") and sh["nh"] and sh["tint"].get("bright"):
        ch.append(f"eq=brightness={_f(sh['tint']['bright'])}:enable='lt(t,{_f(fh)})'")
    if gr.get("sharpen"):
        ch.append(f"cas=strength={_f(gr['sharpen'])}")
    if gr.get("vignette"):
        ch.append(f"vignette=angle={_f(min(1.2, gr['vignette'] * 1.3))}")
    if grain:
        ch.append(f"noise=alls={int(grain)}:allf=t")
    if sh.get("flash"):
        ch.append(f"fade=t=in:st={_f(fh)}:d=0.22:color=white")
    if sh.get("trans_in") == "flash":
        ch.append("fade=t=in:st=0:d=0.2:color=white")
    # whip: horizontal blur strongest at the cut, easing off over the whip frames on each side
    for size, a, b in ((34, 0, 2), (18, 2, 4), (8, 4, whip_frames(fps))):
        if sh.get("trans_in") == "whip":
            ch.append(f"avgblur=sizeX={size}:sizeY=1:enable='between(n,{a},{b - 1})'")
        if whip_out == "whip":
            n = sh["frames"]
            ch.append(f"avgblur=sizeX={size}:sizeY=1:enable='between(n,{n - b},{n - a - 1})'")
    if whip_out == "flash":
        ch.append(f"fade=t=out:st={_f(D - 2 / fps)}:d={_f(2 / fps)}:color=white")
    eb = sh.get("end_blur")  # product reels: the picture softens and dims under the end card
    if eb:
        at, f1 = float(eb["at"]), 1 / fps
        for sig, a, b in ((3, at, at + 2 * f1), (8, at + 2 * f1, at + 4 * f1), (eb.get("sigma", 18), at + 4 * f1, D + 1)):
            ch.append(f"gblur=sigma={_f(sig)}:steps=2:enable='between(t,{_f(a)},{_f(b)})'")
        ch.append(f"eq=brightness={_f(eb.get('dim', -0.06))}:saturation={_f(eb.get('sat', 0.85))}:"
                  f"enable='gte(t,{_f(at)})'")
    ch.append("format=yuv420p")
    return "[0:v]" + ",".join(ch) + "[v]"


def _enc_a(fps=DRAMA_FPS):
    g = str(2 * fps)
    if ff.nvenc_ok():
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "constqp", "-qp", "18", "-bf", "0", "-g", g], "nv18"
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-g", g], "x15"


def stage_a(job_dir, cl, cache, log):
    """Render every shot (cached by its settings); returns the file names in order."""
    edit = os.path.join(job_dir, "edit")
    fps = fps_of(cl)
    enc, enc_key = _enc_a(fps)
    gr = cl["grade"]
    kbps = encode.budget_kbps(cl["dur"], cl["encode"]["max_mb"])
    grain = gr.get("grain", 0) if kbps >= 6000 else 0
    shots = cl["shots"]
    jobs = []
    for k, sh in enumerate(shots):
        nxt = shots[k + 1]["trans_in"] if k + 1 < len(shots) else "cut"
        whip_out = nxt if nxt in ("whip", "flash") else None  # what the next cut needs from this shot's end
        lut = f"{gr['preset']}_{gr['strength']:.2f}_{sh['stops']:+.3f}.cube"
        lut_path = os.path.join(cache, "..", "luts", lut)
        if not os.path.exists(lut_path):
            grade.make_lut(lut_path, gr["preset"], gr["strength"], sh["stops"])
        lut_rel = os.path.relpath(lut_path, edit).replace("\\", "/")
        graph = shot_graph(sh, cl, lut_rel, whip_out, grain)
        clip = source_of(job_dir, sh)
        key = hashlib.sha1(json.dumps([VERSION, enc_key, graph, sh["in"], sh["n_src"], sh["frames"], fps,
                                       os.path.basename(clip), os.path.getsize(clip),
                                       int(os.path.getmtime(clip))]).encode()).hexdigest()[:14]
        name = f"a_{k:02d}_{key}.mp4"
        jobs.append((k, sh, clip, graph, name))

    def one(job):
        k, sh, clip, graph, name = job
        out = os.path.join(cache, name)
        if os.path.exists(out):
            return name, 0.0
        t0 = time.time()
        gfile = os.path.join(cache, f"graph_a{k:02d}.txt")
        with open(gfile, "w", encoding="utf-8") as f:
            f.write(graph)
        ss = max(0.0, sh["in"] - 0.5 / fps)
        tmp = out + ".tmp.mp4"
        ff.run(["-ss", _f(ss), "-t", _f(sh["n_src"] / fps), "-i", clip,
                "-/filter_complex", os.path.relpath(gfile, edit).replace("\\", "/"), "-map", "[v]", "-an",
                *enc, "-pix_fmt", "yuv420p", *encode.COLOR, "-frames:v", str(sh["frames"]), "-r", str(fps), tmp],
               cwd=edit)
        os.replace(tmp, out)
        return name, time.time() - t0

    names = [None] * len(jobs)
    with cf.ThreadPoolExecutor(3) as ex:
        futs = {ex.submit(one, j): j[0] for j in jobs}
        for fu in cf.as_completed(futs):
            k = futs[fu]
            name, took = fu.result()
            names[k] = name
            if took:
                log(f"ช็อต {k + 1}/{len(jobs)} เสร็จ ({took:.0f}s)")
    return names


# ---------- sound ----------
def _fade_edges(x, n=384):
    n = min(n, len(x) // 2)
    if n > 0:
        r = np.linspace(0, 1, n, dtype=np.float32)[:, None]
        x[:n] *= r
        x[-n:] *= r[::-1]
    return x


def mix(job_dir, cl, cache, log):
    spf = sound.SR // fps_of(cl)   # audio samples per video frame
    n = cl["frames"] * spf
    dlg = np.zeros((n, 2), np.float32)
    vo = cl.get("voice")
    if vo:  # one voice track for the whole clip (product reels: meta.ai's speech, already cut to the picture)
        a = sound.read_audio(os.path.join(job_dir, vo["src"]))
        seg = _fade_edges(a * sound.db(vo.get("gain_db", 0.0)), 96)
        at = int(round(vo.get("at", 0.0) * sound.SR))
        dlg[at:at + len(seg)] += seg[: max(0, n - at)]
    else:
        audio = {}
        for sh in cl["shots"]:
            p = source_of(job_dir, sh)
            if p not in audio:
                audio[p] = sound.read_audio(p)
            a = audio[p]
            # a J-cut: the line starts `lead` s before the picture (under the shot before); a picture held
            # longer for the next shot's lead keeps its own sound to the original 'a_n' frames
            lead = int(round(min(float(sh.get("lead") or 0.0), sh["in"]) * sound.SR))
            i0 = int(round(sh["in"] * sound.SR))
            seg = a[i0 - lead:i0 + sh.get("a_n", sh["n_src"]) * spf].copy()
            if not len(seg):
                continue
            seg = _fade_edges(seg * sound.db(sh.get("gain_db", 0.0)))
            at = (sh["f0"] + sh["nh"]) * spf - lead
            if at < 0:
                seg, at = seg[-at:], 0
            dlg[at:at + len(seg)] += seg[: n - at]
    track = dlg.copy()
    mu = cl.get("music")
    sb = cl.get("song_bed")
    own = mus = None
    ear = bool((cl.get("audio") or {}).get("fx_ear"))
    ref = sound.speech_ref(dlg) if (ear or sb) else None  # (D, Db): the clip's own speech, what the ear compares with
    stats = {}
    if sb:  # the episode's song, thin under the whole episode; the piano only when its file is gone
        mus = song_bed_track(dlg, ref, sb, n, music_auto(mu, n, dip=float(sb.get("dip", 0.5))), cache, log,
                             cl.get("subs"))
        if mus is not None:
            track += mus
            stats.update(bed_stats(dlg, mus, ref), bed=sb.get("id"))
    if mu and mus is None:
        bed, own = sound.music(mu["mood"], n / sound.SR + 0.5, mu.get("seed", 1))
        bed = np.pad(bed, ((0, max(0, n - len(bed))), (0, 0)))[:n]
        bed = _norm_lufs(bed, -14.0, cache)  # the look's gain_db is relative to a -14 LUFS bed
        g = sound.duck_curve(dlg, mu.get("duck_db", -9.0))[:n]
        g = np.pad(g, (0, n - len(g)), constant_values=1.0)
        mus = bed * (sound.db(mu.get("gain_db", -22)) * g * music_auto(mu, n))[:, None]
        track += mus
    sg, song_used = cl.get("song"), None
    if sg:  # a song with words, where nobody speaks (plan.plan_song): levelled as the bed is, then the look's gain
        from . import songs
        s = songs.by_id(sg.get("id"))
        if s:
            x = songs.clip(s, float(sg.get("start") or 0.0), float(sg["dur"]))
            x = _norm_lufs(x, -14.0, cache)
            sound.place(track, x, float(sg["at"]), float(sg.get("gain_db", -6.0)))
            song_used = s["id"]
        else:
            log(f"ไม่มีเพลง {sg.get('id')} ในเครื่องแล้ว ตัดต่อโดยไม่มีเพลงนี้")
    amb = ambience_track(cl.get("ambience"), dlg, n)
    if amb is not None:
        track += amb
    tamed = []
    for e in cl.get("sfx") or []:
        try:
            clip, at = sound.sfx_event(e)
            if ear:  # measured as the ear hears it, against this clip's speech (sound.tame)
                x, info = sound.tame(clip, e["name"], e.get("gain", -10), ref)
                sound.place(track, x, at, 0.0)
                tamed.append((e, info))
            else:
                sound.place(track, clip, at, e.get("gain", -10))
        except KeyError:
            log(f"ไม่รู้จักเสียง {e['name']}")
    if tamed:
        D, Db = ref
        low = [i for _, i in tamed if i["cut"] < -0.05 or i["shelf"] < -0.05]
        stats.update(fx_tamed=len(low), fx_max_lu=round(max(i["m"] - D for _, i in tamed), 1),
                     fx_bright_db=round(max(i["hb"] - Db for _, i in tamed), 1))
        if low:
            log(f"ลดเสียงเอฟเฟกต์ {len(low)} จุดให้ไม่แสบหู: ดังสุด {stats['fx_max_lu']:+.1f} LU "
                f"และย่านแหลมสุด {stats['fx_bright_db']:+.1f} dB เทียบกับเสียงพูด")
    fo = int(min(0.45, n / sound.SR / 6) * sound.SR)  # nothing (voice, music, ding) may stop mid-sound at the cut
    if fo > 0:
        track[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
    peak = float(np.abs(track).max()) if len(track) else 0
    if peak > 0.97:
        track *= 0.97 / peak
    raw = os.path.join(cache, "mix_raw.wav")
    sound.write_wav(raw, track)
    out = os.path.join(cache, "mix.wav")
    sound.loudnorm(raw, out, cl["audio"].get("target_lufs", -14.0), tp=-2.0)  # headroom for the AAC encode
    if mus is not None or amb is not None:  # how far the music (want >= 12 LU) and the places sit under the speech
        from . import analyze
        qa = {"dialog": dlg, "music": mus, "amb": amb}
        lv = {}
        for k, x in qa.items():
            if x is not None:
                p = os.path.join(cache, f"qa_{k}.wav")
                sound.write_wav(p, x)
                lv[k] = analyze.lufs(p)
                os.remove(p)
        d = lv.get("dialog")
        for k in ("music", "amb"):
            if k in lv:
                stats[f"{k}_lufs"] = lv[k]
                stats[f"{k}_under_lu"] = round(d - lv[k], 1) if d and lv[k] else None
        stats["dialog_lufs"] = d
    stats["song"] = song_used
    return out, own, stats


def music_auto(mu, n, dip=0.25):
    """Per-sample automation of the music: a dip to `dip` at each twist's hit, stopped on the cliffhanger hit (back
    at 0.7 after its freeze when `resume`), and always faded out at the very end."""
    mu = mu or {}
    auto = np.ones(n, np.float32)
    sr = sound.SR

    def ramp(a, b, v0, v1):
        a, b = max(0, int(a * sr)), min(n, int(b * sr))
        if b > a:
            auto[a:b] *= np.linspace(v0, v1, b - a, dtype=np.float32)

    for t in mu.get("dips") or []:
        ramp(t - 0.12, t - 0.02, 1.0, dip)
        auto[int(max(0, t - 0.02) * sr):int(min(n / sr, t + 0.45) * sr)] *= dip
        ramp(t + 0.45, t + 1.1, dip, 1.0)
    if mu.get("stop") is not None:
        s = mu["stop"]
        ramp(s - 0.05, s + 0.2, 1.0, 0.0)
        auto[int(min(n, (s + 0.2) * sr)):] = 0.0
        r = mu.get("resume")
        if r is not None:
            a, b = int(r * sr), min(n, int((r + 0.9) * sr))
            if b > a:
                auto[a:b] = np.linspace(0, 0.7, b - a, dtype=np.float32)
            auto[b:] = 0.7
    fo = int(min(1.2, n / sr / 4) * sr)  # always fade out at the very end
    auto[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
    return auto


def song_bed_track(dlg, ref, sb, n, auto, cache, log=print, lines=None):
    """The episode's song under the whole episode (cl["song_bed"], plan.plan_song_bed), or None when its file is
    gone. Ridden to `pause_lu` under the speech's loudness D (sound.level_to: a loud chorus never climbs), so its
    words are heard where nobody speaks; under the lines it dips by under_lu - pause_lu more and its 1-4 kHz band,
    where the words meet, is lowered by carve_db; then the music's automation (dips to `dip` at the twists, stopped
    on the cliffhanger hit). Speech is where the dialogue's voice band (above sound.VOICE_HZ) is within `speech_below`
    LU of its own speech level (sound.speech_frames) or a subtitle (`lines`, {s, e}) says a line is said, a whisper
    too: held over gaps shorter than `hold` seconds (so the song does not pump between close lines) and dipped just
    before a line."""
    from . import songs
    s = songs.by_id(sb.get("id"))
    if not s:
        log(f"ไม่มีเพลง {sb.get('id')} ในเครื่องแล้ว ใช้ดนตรีบางๆ แทนเพลงคลอ")
        return None
    sr = sound.SR
    at = float(sb.get("at") or 0.0)
    dur = min(float(sb["dur"]), n / sr - at)
    if dur < 1.0:
        return None
    D = ref[0]
    pause, under = float(sb.get("pause_lu", -10.0)), float(sb.get("under_lu", -20.0))
    x = songs.clip(s, float(sb.get("start") or 0.0), dur, fade_in=0.0, fade_out=0.0)
    x = sound.level_to(x, D + pause)
    fi, fo = min(int(float(sb.get("fade_in", 2.0)) * sr), len(x) // 2), min(int(0.4 * sr), len(x) // 2)
    if fi:
        x[:fi] *= np.sin(np.linspace(0, np.pi / 2, fi, dtype=np.float32))[:, None] ** 2
    if fo:
        x[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
    out = np.zeros((n, 2), np.float32)
    sound.place(out, x, at)
    depth = min(0.0, under - pause)
    v = sound.highpass(dlg, sound.VOICE_HZ)  # a clip's low rumble is not someone talking, though it can be as loud
    on = sound.speech_frames(v, sound.speech_ref(v)[0] - float(sb.get("speech_below", 10.0)))
    for ln in lines or []:
        try:
            on[max(0, int(float(ln["s"]) / 0.02)):max(0, int(np.ceil(float(ln["e"]) / 0.02)))] = 1.0
        except (KeyError, TypeError, ValueError):
            continue
    g = sound.duck_gain(on, len(dlg), depth, attack=0.06, release=0.4, hold=float(sb.get("hold", 0.3)), lead=0.12)[:n]
    g = np.pad(g, (0, n - len(g)), constant_values=1.0).astype(np.float32)
    k = np.clip((1.0 - g) / max(1e-6, 1.0 - sound.db(depth)), 0.0, 1.0) if depth < 0 else np.zeros(n, np.float32)
    mid, rest = sound.words_band(out)
    out = rest + mid * (1.0 - k * (1.0 - sound.db(min(0.0, float(sb.get("carve_db", -6.0))))))[:, None]
    return (out * (g * auto)[:, None]).astype(np.float32)


def bed_stats(dlg, bed, ref):
    """How the song bed sits against the lines: bed_under_lu, the median distance under the speech where someone
    speaks (the Korean look wants 10-14), and bed_pause_lu, how far up it comes where nobody does (its 90th
    percentile there against the speech's D: about pause_lu; a short pause or a quiet bar of the song keeps it
    lower). Who speaks is judged in the voice band (above sound.VOICE_HZ), as the mixer does."""
    v = sound.highpass(dlg, sound.VOICE_HZ)
    md, mv, mb = sound.momentary(dlg), sound.momentary(v), sound.momentary(bed)
    on = mv > max(-60.0, sound._gated(mv) - 10)
    off = (mv < sound.speech_ref(v)[0] - 12) & (mb > -60)  # nobody speaks (room tone ~15 LU under, rumble below)
    return {"bed_under_lu": round(float(np.median(md[on] - mb[on])), 1) if on.sum() >= 5 else None,
            "bed_pause_lu": round(float(np.percentile(mb[off], 90)) - ref[0], 1) if off.sum() >= 3 else None}


def ambience_track(am, dlg, n):
    """The places' beds, or None: each segment looped from its own point, levelled per bed, muffled when heard from
    indoors, crossfaded (equal power, 0.5 s) into the next place, dipped a little under speech and stopped on the
    cliffhanger freeze. A bed with no installed file is left out."""
    segs = (am or {}).get("segments") or []
    if not segs:
        return None
    sr, xf = sound.SR, int(0.5 * sound.SR)
    out = np.zeros((n, 2), np.float32)
    got = False
    for k, sg in enumerate(segs):
        a0, a1 = int(round(sg["t0"] * sr)), min(n, int(round(sg["t1"] * sr)))
        s0 = max(0, a0 - xf // 2) if k else 0
        s1 = min(n, a1 + xf // 2)
        if s1 - s0 < sr // 4:
            continue
        x = sound.ambience(sg["bed"], (s1 - s0) / sr + 0.05, int(sg.get("seed", k)), am.get("tone"))
        if x is None:
            continue
        x = x[: s1 - s0].astype(np.float32)
        if sg.get("muffle"):  # darker, not quieter: the segment's gain_db alone sets how far away it sounds
            m = sound.muffle(x)
            r0, r1 = float(np.sqrt((x.astype(np.float64) ** 2).mean())), float(np.sqrt((m.astype(np.float64) ** 2).mean()))
            x = m * min(4.0, r0 / max(r1, 1e-9))
        fi = min(int(1.0 * sr) if s0 == 0 else xf, len(x) // 2)
        fo = min(xf, len(x) // 2)
        x[:fi] *= np.sin(np.linspace(0, np.pi / 2, fi, dtype=np.float32))[:, None]
        x[len(x) - fo:] *= np.cos(np.linspace(0, np.pi / 2, fo, dtype=np.float32))[:, None]
        g = sound.AMB_LEVEL.get(sg["bed"], -16.0) + float(sg.get("gain_db", 0.0)) + float(am.get("gain_db", 0.0))
        out[s0:s0 + len(x)] += x * sound.db(g)
        got = True
    if not got:
        return None
    gd = sound.duck_curve(dlg, float(am.get("duck_db", -4.0)))[:n]
    gd = np.pad(gd, (0, n - len(gd)), constant_values=1.0).astype(np.float32)
    st = am.get("stop")
    if st is not None:
        i0, i1 = int(max(0.0, st - 0.05) * sr), int(min(n / sr, st + 0.35) * sr)
        if i1 > i0:
            gd[i0:i1] *= np.linspace(1, 0, i1 - i0, dtype=np.float32)
        gd[max(i0, i1):] = 0.0
    return out * gd[:, None]


def _norm_lufs(x, target, cache):
    from . import analyze
    p = os.path.join(cache, "qa_bed.wav")
    sound.write_wav(p, x * 0.5)  # headroom so the measurement never sees clipping
    lv = analyze.lufs(p)
    os.remove(p)
    return x if lv is None else x * sound.db(target - (lv + 6.02))


# ---------- stage C ----------
def cards(cl, log):
    out = []
    for c in cl.get("cards") or []:
        try:
            path, dur = motion.render_card(c["tpl"], c["data"], cl.get("theme"), tuple(c["size"]), tuple(c["timing"]),
                                           c.get("hold_fps", 0), log=log, fps=fps_of(cl))
            out.append(dict(c, path=path, dur=dur))
        except Exception as e:  # a broken card is left out; the episode still renders
            log(f"การ์ด {c['tpl']} ใช้ไม่ได้ ข้ามไป: {str(e)[:160]}")
    return out


def stage_c(job_dir, cl, cache, names, wav, cds, ass_rel, out, log):
    edit = os.path.join(job_dir, "edit")
    lst = os.path.join(cache, "list.ffconcat")
    with open(lst, "w", encoding="utf-8") as f:
        f.write("ffconcat version 1.0\n")
        for nm in names:
            f.write(f"file '{nm}'\n")
    args = ["-f", "concat", "-safe", "0", "-i", os.path.relpath(lst, edit).replace("\\", "/"), "-i", wav]
    parts, cur = ["[0:v]setpts=PTS-STARTPTS[b0]"], "b0"
    for i, c in enumerate(cds):
        args += ["-i", c["path"]]
        at = max(0.0, c["at"])
        lab = f"c{i}"
        parts.append(f"[{i + 2}:v]setpts=PTS-STARTPTS+{_f(at)}/TB,scale=iw:ih:out_color_matrix=bt709:out_range=tv,"
                     f"format=yuva420p[{lab}]")
        nxt = f"b{i + 1}"
        parts.append(f"[{cur}][{lab}]overlay=x={int(c.get('x', 0))}:y={int(c.get('y', 0))}:eof_action=pass:"
                     f"enable='between(t,{_f(at)},{_f(at + c['dur'])})'[{nxt}]")
        cur = nxt
    fonts = os.path.relpath(FONTS, edit).replace("\\", "/")
    if ass_rel:
        parts.append(f"[{cur}]ass=filename='{ass_rel}':fontsdir='{fonts}':shaping=complex,format=yuv420p[vout]")
    else:
        parts.append(f"[{cur}]format=yuv420p[vout]")
    gfile = os.path.join(cache, "graph_c.txt")
    with open(gfile, "w", encoding="utf-8") as f:
        f.write(";\n".join(parts))
    kbps = encode.budget_kbps(cl["dur"], cl["encode"]["max_mb"])
    fps = fps_of(cl)
    tmp = out + ".tmp.mp4"
    ff.run([*args, "-/filter_complex", os.path.relpath(gfile, edit).replace("\\", "/"), "-map", "[vout]", "-map", "1:a",
            *encode.video_args(kbps, fps=fps), "-r", str(fps), *encode.audio_args(128), "-t", _f(cl["frames"] / fps),
            "-movflags", "+faststart", tmp], cwd=edit)
    os.replace(tmp, out)
    return kbps


# ---------- QA ----------
def qa(out, cl):
    inf = ff.info(out)
    err = ff.run_stats(["-i", out, "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"])
    import re
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)
    return {"size_mb": round(inf["size"] / encode.MIB, 2), "dur": round(inf["duration"], 3), "fps": round(inf["fps"], 3),
            "want_dur": round(cl["frames"] / fps_of(cl), 3), "lufs": float(m[-1]) if m else None,
            "true_peak": float(tp[-1]) if tp else None, "fits": inf["size"] <= cl["encode"]["max_mb"] * encode.MIB}


def sheet(out, cl, path):
    """A contact sheet of the moments that matter: hook, title, name cards, twist, cliffhanger, end card."""
    from PIL import Image, ImageDraw
    fps = fps_of(cl)
    marks = [("hook", 1.2)]
    for c in cl.get("cards") or []:
        if c["kind"] == "title":
            marks.append(("title", c["at"] + c["timing"][0] + 0.3))
        if c["kind"] == "name":
            marks.append(("name", c["at"] + c["timing"][0] + 0.2))  # the label font has no Thai: the card shows it
        if c["kind"] == "trans":
            marks.append(("trans", c["at"] + c["timing"][0]))
        if c["kind"] in ("end", "cta"):
            marks.append((c["kind"], c["at"] + c["timing"][0] + 0.5))
        if c["kind"] == "label":
            marks.append(("label", c["at"] + c["timing"][0] + 0.15))
    for sh in cl["shots"]:
        if sh.get("beat") == "TWIST":
            marks.append(("twist", sh["t0"] + sh["nh"] / fps + 0.12))
        if sh.get("cliff"):
            marks.append(("cliff", sh["cliff"]["at"] + 0.6))
    for s in (cl.get("subs") or [])[2:3]:
        marks.append(("sub", (s["s"] + s["e"]) / 2))
    marks = sorted(marks, key=lambda m: m[1])[:15]
    tiles = []
    tmpdir = os.path.join(os.path.dirname(path), "_sheet")
    os.makedirs(tmpdir, exist_ok=True)
    for i, (lab, t) in enumerate(marks):
        f = os.path.join(tmpdir, f"{i:02d}.jpg")
        try:
            ff.run(["-ss", _f(max(0, t)), "-i", out, "-frames:v", "1", "-vf", "scale=360:640", "-q:v", "3", f])
            im = Image.open(f).convert("RGB")
        except Exception:
            continue
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 360, 26], fill=(0, 0, 0))
        d.text((6, 6), f"{t:6.2f}s {lab}"[:40].encode("ascii", "replace").decode(), fill=(255, 255, 0))
        tiles.append(im)
    cols = 5
    rows = max(1, (len(tiles) + cols - 1) // cols)
    S = Image.new("RGB", (360 * cols, 640 * rows), "white")
    for i, im in enumerate(tiles):
        S.paste(im, ((i % cols) * 360, (i // cols) * 640))
    S.save(path, quality=85)
    for f in os.listdir(tmpdir):
        os.remove(os.path.join(tmpdir, f))
    os.rmdir(tmpdir)
    return path


# ---------- all of it ----------
def plan_for(job_dir, look_id, log=print, replan=False, **kw):
    """The cutlist for a job and look: product reels and drama episodes have their own planners."""
    if look_id.startswith("product_"):
        from ..product import adapter
        return adapter.load_or_plan(job_dir, look_id, log=log, replan=replan, **kw)
    return load_or_plan(job_dir, look_id, log=log, replan=replan)


def render(job_dir, look_id, log=print, replan=False, cutlist=None, make_sheet=True, **plan_kw):
    t_start = time.time()
    cl = cutlist or plan_for(job_dir, look_id, log=log, replan=replan, **plan_kw)
    name = cl.get("out_name") or look_id           # e.g. product_pastel_sticker_B for headline B
    edit = os.path.join(job_dir, "edit")
    acache = os.path.join(edit, "cache", look_id)  # stage-A shots: shared by every headline of a look
    cache = os.path.join(edit, "cache", name)
    os.makedirs(acache, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    outdir = os.path.join(edit, "out")
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, f"{name}.mp4")
    look_id = name
    log(f"ตัดต่อ {cl['job']} ลุค {look_id}: {len(cl['shots'])} ช็อต ยาว {cl['dur']:.1f} วิ")
    t = time.time()
    with cf.ThreadPoolExecutor(2) as ex:
        fa = ex.submit(stage_a, job_dir, cl, acache, log)
        fm = ex.submit(mix, job_dir, cl, cache, log)
        cds = cards(cl, log)
        names = fa.result()
        wav, own, mstats = fm.result()
    log(f"ภาพทีละช็อต + เสียง + การ์ด {time.time() - t:.0f}s")
    ass_rel = None
    if cl.get("subs"):
        ass = os.path.join(cache, "subs.ass")
        textkit.build_ass(cl["subs"], cl["subs_style"], ass)
        ass_rel = os.path.relpath(ass, edit).replace("\\", "/")
    t = time.time()
    rel = [os.path.relpath(os.path.join(acache, nm), cache).replace("\\", "/") for nm in names]
    kbps = stage_c(job_dir, cl, cache, rel, wav, cds, ass_rel, out, log)
    log(f"ประกอบ + เข้ารหัส {time.time() - t:.0f}s ({kbps} kbps)")
    if not encode.fits(out, cl["encode"]["max_mb"]):
        encode.fit_mb(out, cl["encode"]["max_mb"], log=log)
    rep = qa(out, cl)
    rep.update(mstats)
    rep.update(look=look_id, kbps=kbps, took=round(time.time() - t_start, 1), music_file=own,
               cards=[c["tpl"] for c in cds], skipped_cards=len(cl.get("cards") or []) - len(cds), t=time.time(),
               credits=list(cl.get("credits") or []) if rep.get("song") else [])  # a song's credit, if it played
    if make_sheet:
        try:
            rep["sheet"] = os.path.basename(sheet(out, cl, os.path.join(outdir, f"{look_id}_sheet.jpg")))
        except Exception as e:
            log(f"ทำภาพสรุปไม่ได้: {e}")
    with open(os.path.join(outdir, f"{look_id}.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    keep = set(names)  # stage-A files of older edits of this look are dropped
    for fn in os.listdir(acache):
        if fn.startswith("a_") and fn.endswith(".mp4") and fn not in keep:
            try:
                os.remove(os.path.join(acache, fn))
            except OSError:
                pass
    log(f"เสร็จ {look_id}: {rep['size_mb']} MB, {rep['dur']}s, {rep['lufs']} LUFS ({rep['took']:.0f}s)")
    return dict(rep, path=out)
