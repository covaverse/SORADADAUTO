"""Edit plan: episode.json + shot analysis + a look -> edit/cutlist.json, the list render.py draws.

The cutlist is plain JSON so it can be read and changed by hand. A cutlist saved with "locked": true is drawn as it
is and never planned again. Times in a shot are seconds in its source clip; "t0" is where the shot starts on the
output timeline. Every length is a whole number of frames (24 fps) so sound and picture cannot drift."""
import json, os, re, statistics, zlib

from .. import CACHE, looks as L
from . import analyze, grade, motion, songs, sound, textkit

VERSION = 1
FPS = 24
FROM = re.compile(r"^(.+?)_from(\d+(?:\.\d+)?)\.mp4$")

# natural size of each template (w, h)
SIZES = {"hook_drama": (1080, 520), "name_modern": (1080, 480), "name_palace": (1080, 520),
         "name_comedy": (1080, 520), "end_card": (1080, 1920), "trans_ink": (1080, 1920),
         "trans_leak": (1080, 1920), "ep_badge": (420, 200), "outro_fx": (1080, 1920)}
KICKER = {"power": "ซีรีส์จีน", "kdrama": "K-DRAMA", "lakorn": "ละครไทย", "mystery": "คดีปริศนา",
          "horror": "เรื่องหลอน", "classic": "ซีรีส์"}
CN_DIGIT = "零一二三四五六七八九"


# ---- ambience: which recorded bed (app/ambience/<bed>/) a place sounds like, from its name and description ----
# first match wins. Weather and water come before the time of day, a haunted place before everything.
AMB_RULES = [
    ("night_rain", re.compile(r"(\brain|\bstorm|ฝน|พายุ).*(\bnight|\bmoon|คืน|ค่ำ|ดึก)|(\bnight|\bmoon|คืน|ค่ำ|ดึก).*(\brain|\bstorm|ฝน|พายุ)")),
    ("rain", re.compile(r"\b(rain\w*|storm\w*|downpour|drizzl\w*)\b|ฝน|พายุ")),
    ("eerie", re.compile(r"\b(haunted|ghost\w*|abandoned|cursed|graveyard|cemetery|tomb|crypt|morgue|ruins?)\b"
                         r"|ผี|ป่าช้า|สุสาน|ร้าง|อาถรรพ์|หลุมศพ")),
    ("fire", re.compile(r"\b(bonfire|campfire|fireplace|hearth|blaze|forge|burning)\b|กองไฟ|เตาผิง|ไฟไหม้")),
    ("stream", re.compile(r"\b(stream|river|brook|waterfall|creek|lake|pond|fountain|riverbank)\b|ลำธาร|แม่น้ำ|น้ำตก|บึง|ริมน้ำ")),
    ("temple_th", re.compile(r"\b(wat|thai temple)\b|วัด|โบสถ์|เจดีย์")),  # a Thai temple; any other one is mystic
    ("mystic", re.compile(r"\b(cave|immortal|celestial|heaven\w*|spirit realm|cultivation|temple|monastery|pagoda"
                          r"|shrine)\b|ถ้ำ|สวรรค์|เซียน|ศาลเจ้า")),
    ("jungle_th", re.compile(r"\b(jungle|rainforest)\b|ป่าดิบ|ป่าทึบ")),
    ("bamboo_wind", re.compile(r"\bbamboo\b|ไผ่")),
    ("night", re.compile(r"\b(night\w*|moonlight|moonlit|midnight)\b|กลางคืน|ยามค่ำ|เที่ยงคืน|ยามดึก")),
    ("wind", re.compile(r"\b(cliff|mountain\w*|peak|rooftop|desert|battlefield|windy)\b|หน้าผา|ภูเขา|ยอดเขา|สนามรบ|ทะเลทราย")),
    ("windbell", re.compile(r"\b(wind ?chimes?|wind ?bells?)\b|กระดิ่งลม")),
    ("palace_day", re.compile(r"\b(garden|courtyard|pavilion|palace|blossom\w*|terrace|veranda|orchard)\b|สวน|ลาน|ศาลา|วัง")),
    ("room", re.compile(r"\b(room|chamber|hall|study|office|bedroom|house|mansion|inn|tavern|shop|kitchen|library|prison"
                        r"|cell|apartment|condo|restaurant|cafe|hospital|classroom)\b|ห้อง|เรือน|บ้าน|จวน|โรงเตี๊ยม|ร้าน|ตำหนัก")),
]
# the place itself is indoors (its name, or the first clause of its description, before any comma)
INDOOR = re.compile(r"\b(room|chamber|hall|study|office|bedroom|inside|interior|indoors?|cell|prison|kitchen|library"
                    r"|corridor|hallway|inn|tavern|shop|restaurant|cafe|apartment|condo|hospital|classroom|car|carriage)\b"
                    r"|ห้อง|ภายใน|โถง|ในเรือน|ในตำหนัก|ในวัง|ในบ้าน|ในรถ")
OUTDOOR = re.compile(r"\b(garden|courtyard|street|market|forest|field|mountain|river|outside|exterior|outdoors?|rooftop"
                     r"|square|road|bridge|yard|lake|beach|cliff)\b|สวน|ลาน|ถนน|ตลาด|ป่า|ทุ่ง|ริม|นอก|สะพาน")
# beds that are the world outside: heard through the walls (quieter, muffled) from a room
OUTSIDE = {"night", "night_rain", "rain", "wind", "stream", "palace_day", "bamboo_wind", "jungle_th", "windbell",
           "temple_th"}


def amb_for(loc, default=None, era=None):
    """{bed, gain_db, muffle} for a place {name, desc}, or None for no bed. A room in a period drama hears the
    birds outside its lattice windows rather than a modern room tone."""
    loc = loc or {}
    name, desc = (loc.get("name") or ""), (loc.get("desc") or "")
    text = f"{name} | {desc}".lower()
    head = f"{name} | {desc.split(',')[0]}".lower()
    indoor = bool(INDOOR.search(head)) and not OUTDOOR.search(head)
    bed = next((b for b, rx in AMB_RULES if rx.search(text)), None) or default
    if not bed:
        return None
    if bed == "room" and era == "ancient":
        bed, indoor = "palace_day", True
    if indoor and bed in OUTSIDE:
        return {"bed": bed, "gain_db": -4.0, "muffle": True}
    return {"bed": bed, "gain_db": 0.0, "muffle": False}


# ---- foley: what a shot's action (English, from the script) sounds like. One per shot, first match wins ----
_V = r"[^,.;]{0,30}"
FOLEY = [
    ("thunder", re.compile(r"\b(thunder\w*|lightning)\b")),
    ("sword", re.compile(r"\b(draws?|drew|drawn|unsheath\w*|sheath\w*|swings?|swung|slash\w*|thrusts?|parr(?:y|ies|ied)"
                         r"|stabs?|stabbed|strikes?|struck|cuts?|clash\w*|points?|pointed|raises?|raised|lifts?|lifted"
                         r"|presses?|pressed)\b" + _V +
                         r"\b(swords?|blades?|daggers?|knife|knives|sabres?|sabers?|hairpin)\b"
                         r"|\b(swords?|blades?|daggers?)\b (clash|ring|swing|slash|flash)\w*")),
    ("door", re.compile(r"\b(opens|opened|opening|slams?|slammed|shuts?|closes|closed|bursts?|pushes|pushed|kicks|kicked"
                        r"|swings|swung|flings?|flung)\b" + _V + r"\b(doors?|gates?)\b"
                        r"|\b(doors?|gates?)\b (opens|slams?|bursts?|swings?|creaks?|closes|flies)\b")),
    ("kungfu", re.compile(r"\b(punch\w*|kicks?|kicked|kicking|strikes?|struck|slaps?|slapped|fights?|fighting|throws? "
                          r"(him|her|them)|flips? (him|her)|palm strike|backhand\w*|shoves?|shoved)\b")),
    ("cup", re.compile(r"\b(slides?|slid|sets?|puts?|places?|placed|pours?|poured|lifts?|lifted|raises?|raised|drinks?"
                       r"|drank|sips?|sipped|offers?|offered|hands?|handed|knocks?|knocked|drops?|dropped|smash\w*"
                       r"|shatter\w*|slams?|toasts?|pushes|pushed|picks? up|holds? up|clinks?)\b" + _V +
                       r"\b(cups?|teacups?|bowls?|goblets?|glass|wine|tea|jug|vial|bottle)\b")),
    ("paper", re.compile(r"\b(unroll\w*|unfold\w*|opens|reads?|reading|tears?|tore|rips?|ripped|hands?|handed|flips?"
                         r"|throws?|threw|crumpl\w*|signs?|signing|writes?|writing|slams?|holds? up|shows?)\b" + _V +
                         r"\b(letters?|scrolls?|papers?|books?|pages?|documents?|contracts?|notes?|envelopes?|decrees?"
                         r"|edicts?|maps?|files?)\b")),
    ("cloth", re.compile(r"\b(steps? (back|forward|in|out|closer|aside)|stepped|kneel\w*|knelt|bows|bowed|bowing|turns? "
                         r"(away|around|back)|spins?|grabs?|grabbed|grips?|gripped|clutch\w*|pulls?|pulled|tugs?|tugged"
                         r"|hugs?|hugged|embrac\w*|wrist|sleeves?|robes?|curtains?|stands? up|sits? down|whirls?)\b")),
]


# every slot is already levelled to its own natural loudness (sound.LOUD), so one gain fits all of them
FOLEY_AT, FOLEY_GAIN = 0.35, -10.0


def foley_for(action):
    """The foley slot for a shot's action text, or None."""
    a = (action or "").lower()
    return next((slot for slot, rx in FOLEY if rx.search(a)), None)


def frames(sec):
    return int(round(float(sec) * FPS))


def cn_num(n):
    n = int(n)
    if n < 10:
        return CN_DIGIT[n]
    t, u = divmod(n, 10)
    return ("" if t == 1 else CN_DIGIT[t]) + "十" + (CN_DIGIT[u] if u else "")


def _series(ep):
    try:
        import drama
        return drama.load_series(ep.get("series")) or {}
    except Exception:
        return {}


def series_title(ep, sr=None):
    t = (_series(ep) if sr is None else sr).get("title")
    if t:
        return t
    m = re.search(r'ซีรีส์\s*"([^"]+)"', ep.get("premise") or "")
    return m.group(1) if m else (ep.get("title") or "")


EP_NO = re.compile(r"(ตอนที่|ตอน|EP\.?)\s*\d+", re.I)


def episode_name(ep, stitle, sr=None):
    """The episode's own name for the title card. meta.ai's script often names an episode after the series
    ("<series> ตอนที่ 1"), which the card already shows: then the season outline's title for it, or nothing."""
    def own(t):
        t = (t or "").replace(stitle, " ") if stitle else (t or "")
        return re.sub(r"\s+", " ", EP_NO.sub(" ", t)).strip(" ·:|,-–—")
    name = own(ep.get("title"))
    if name:
        return name
    n = str(ep.get("n") or 1)
    for o in (_series(ep) if sr is None else sr).get("outline") or []:
        if str(o.get("n")) == n and own(o.get("title")):
            return own(o["title"])
    return ""


def short_role(role, n=34):
    """The first clauses of a role line, cut at a space, at most ~n characters."""
    role = (role or "").strip()
    if len(role) <= n:
        return role
    cut = role.rfind(" ", 0, n + 1)
    return role[:cut if cut > 8 else n].strip()


def hook_words(hook):
    return [w.strip() for w in re.findall(r"\[([^\]]+)\]", hook or "") if w.strip()]


def source_shots(job_dir, ep):
    """Shots with the untrimmed clip (a 'name_from1.87.mp4' copy maps back to 'name.mp4' + head 1.87) and the manual
    trims from ep['cut'] (head_trim / end by shot number), which win over the analysis."""
    cut = ep.get("cut") or {}
    out = []
    for s in ep["shots"]:
        s = dict(s)
        m = FROM.match(s.get("clip") or "")
        if m and os.path.exists(os.path.join(job_dir, "clips", m.group(1) + ".mp4")):
            s["clip"] = m.group(1) + ".mp4"
            s["head_manual"] = float(m.group(2))
        n = str(s.get("n"))
        if n in (cut.get("head_trim") or {}):
            s["head_manual"] = float(cut["head_trim"][n])
        if n in (cut.get("end") or {}):
            s["end_manual"] = float(cut["end"][n])
        out.append(s)
    return out


def _card(lk, kind):
    c = (lk.get("cards") or {}).get(kind)
    return dict(c) if c else None


BREATH = 0.25  # silence kept between the last word of a shot and a line led in under it
DEAD_MAX = 1.2  # a shot silent longer than this before its line starts closer to it (look "pace" may change these)
DEAD_KEEP = 0.75  # ... this long before the line
DEAD_KEEP_TWIST = 1.0  # ... or this long on a twist, whose punch-in and reaction need a beat


def tighten(head, kept, voice, beat, pace):
    """Where a shot starts that meta.ai lets stand silent for seconds before its line: a beat before the line (a
    look's "pace" sets how long a silence may run and the beat kept; dead_max 0 keeps every silence)."""
    dead_max = float(pace.get("dead_max", DEAD_MAX))
    if dead_max <= 0 or not kept:
        return head
    s0 = analyze.onset(kept[0]["s"], voice, kept[-1]["e"])
    if s0 - head <= dead_max:
        return head
    keep = pace.get("keep_twist", DEAD_KEEP_TWIST) if beat == "TWIST" else pace.get("keep", DEAD_KEEP)
    return round(s0 - float(keep), 3)


def jcuts(out, shots, an):
    """Make room for each lead (a line heard before its picture): it may use this shot's name-card freeze, the
    previous shot's end freeze and the quiet after its last word; past that the previous picture is held longer
    (its sound still stops where it did: 'a_n'), if its clip has frames left and its end was not set by hand.
    A lead that still does not fit keeps only the words that do."""
    manual = [sh.pop("_end_manual", False) for sh in out]
    for k in range(1, len(out)):
        sh, pv = out[k], out[k - 1]
        if sh["lead"] <= 0:
            continue
        room = (sh["nh"] + pv["nt"]) / FPS
        p_end = pv["in"] + pv["n_src"] / FPS
        p_s1 = (pv.get("speech") or [None, None])[1]
        room += max(0.0, p_end - p_s1 - BREATH) if p_s1 is not None else pv["n_src"] / FPS
        need = sh["lead"] - room
        if need > 0 and not manual[k - 1]:
            left = an[k - 1]["dur"] - p_end - 0.05
            ext = frames(min(need + 0.02, max(0.0, left)))
            if ext > 0:
                pv.setdefault("a_n", pv["n_src"])
                pv["n_src"] += ext
                room += ext / FPS
        if sh["lead"] > room + 0.01:
            s, a = shots[k], an[k]
            end = sh["in"] + sh["n_src"] / FPS
            head, lead, kept, _ = analyze.cut_in(a.get("words") or [], s.get("head_manual", a.get("head") or 0.0),
                                                 sh["line"], room, a.get("voiced"))
            sh["in"] = round(frames(head) / FPS, 4)
            sh["n_src"] = max(FPS, frames(end - sh["in"]))
            sh["lead"] = lead
            sh["line_t"] = analyze.letter_times(sh["line"], kept) if sh["line"] and kept else None
            sh["speech"] = [kept[0]["s"], kept[-1]["e"]] if kept else [None, None]


def plan(job_dir, look_id, log=print, force_analysis=False, save=True):
    ep = json.load(open(os.path.join(job_dir, "episode.json"), encoding="utf-8"))
    lk = L.load(look_id)
    shots = source_shots(job_dir, ep)
    an = analyze.analyze_episode(job_dir, dict(ep, shots=shots), log=log, force=force_analysis)
    n_ep = int(ep.get("n") or 1)
    sr = _series(ep)
    stitle = series_title(ep, sr)
    # the story's own words (titles, summary, places): they choose the song and the ending's effect.
    # (not "theme": that name is the look's card theme, which goes into the cut list)
    story_words = " ".join([stitle or "", ep.get("title") or "", ep.get("summary") or "", ep.get("premise") or ""]
                           + [str(v) for v in (ep.get("locations") or {}).values()])
    variant = lk.get("variant", "classic")
    theme = dict(lk.get("theme") or {})
    beats = lk.get("beats") or {}
    gr = lk.get("grade") or {}
    push = (lk.get("camera") or {}).get("push") or {}
    au = lk.get("audio") or {}
    lumas = [a["luma"] for a in an if a.get("luma")]
    ref_luma = statistics.median(lumas) if lumas else None
    last = len(shots) - 1
    pace = lk.get("pace") or {}

    # ---- shots: trims, camera, sound level ----
    out = []
    for k, (s, a) in enumerate(zip(shots, an)):
        beat = (s.get("beat") or "").upper()
        if k == 0 and beat != "HOOK":
            beat = beat or "HOOK"
        line = s.get("line", "")
        # the picture starts at the head; a line begun over the reference photo is led in under the shot before
        # (a J-cut, checked for room below). The first shot has nothing before it.
        head, lead, kept, _ = analyze.cut_in(a.get("words") or [], s.get("head_manual", a.get("head") or 0.0), line,
                                             analyze.LEAD_MAX if k else 0.0, a.get("voiced"))
        if k and not lead and "head_manual" not in s and not a.get("action"):
            # the first shot keeps its quiet opening for the hook card; an action shot keeps its action
            head = tighten(head, kept, a.get("voiced"), beat, pace)
        tail = s.get("end_manual", a.get("tail") or a["dur"])
        src_in = frames(head) / FPS
        n_src = max(FPS, min(frames(a["dur"]) - frames(head), frames(tail - src_in)))
        b = dict(beats.get(beat) or {})
        if k == last and "CLIFF" in beats and beat != "CLIFF":
            b = dict(beats["CLIFF"])  # the last shot always ends on the cliffhanger freeze
            beat = beat or "CLIFF"
        face = a.get("face") or {}
        cam = (s.get("cam") or "").upper()
        sh = {"i": k, "n": s.get("n"), "clip": s["clip"], "who": s.get("who"), "beat": beat, "cam": cam,
              "loc": s.get("loc"), "line": line, "in": round(src_in, 4), "n_src": n_src, "lead": lead,
              "nh": 0, "nt": 0, "push": float(push.get(cam, push.get("default", 0.05))),
              "pull": cam == "WIDE" and k % 2 == 1,
              "focus": [face.get("cx", 0.5), min(0.6, max(0.3, face.get("cy", 0.42 if cam != "WIDE" else 0.5)))],
              "punch": float(b.get("punch") or 0), "shake": float(b.get("shake") or 0), "flash": bool(b.get("flash")),
              "stops": round(grade.match_stops(a.get("luma"), ref_luma, float(gr.get("match", 0.5))), 3),
              "gain_db": round(max(-12.0, min(12.0, float(au.get("dialog_lufs", -18)) - a["lufs"])), 2)
              if a.get("lufs") is not None else 0.0,
              "line_t": analyze.letter_times(line, kept) if line and kept else None,
              "speech": [kept[0]["s"], kept[-1]["e"]] if kept else [None, None], "trans_in": "cut", "tint": None,
              "cliff": None, "score": a.get("score"), "flags": a.get("flags") or [],
              # story engine v2 scripts name a key word and a sound for each shot
              "kw": (s.get("kw") or "").strip(), "sfx_line": (s.get("sfx") or "").strip(),
              "foley": foley_for(s.get("action")) if au.get("foley") else None}
        if b.get("freeze"):
            sh["cliff"] = {"freeze": float(b["freeze"]), "zoom": float(b.get("zoom", 1.08)),
                           "desat": float(b.get("desat", 0.5))}
        sh["_b"] = b
        sh["_end_manual"] = "end_manual" in s
        out.append(sh)

    # ---- the hook card and the title window ----
    cards, sfx = [], []
    hook = ep.get("hook") or ""
    hc = _card(lk, "hook")
    hook_end = 0.0
    if hc and hook.strip():
        t = [float(x) for x in hc.get("timing", (0.45, 2.6, 0.35))]
        at = 0.25
        cards.append({"kind": "hook", "tpl": hc["tpl"], "data": {"hook_json": json.dumps(hook, ensure_ascii=False),
                      "variant": variant}, "at": at, "y": int(hc.get("y", 260)), "x": 0,
                      "size": list(SIZES.get(hc["tpl"], (1080, 520))), "timing": t, "hold_fps": int(hc.get("hold_fps", 0))})
        hook_end = at + sum(t)
    tc = _card(lk, "title")
    title_win = None
    shot0_end = out[0]["n_src"] / FPS if out else 0
    if tc:
        t = [float(x) for x in tc.get("timing", (0.8, 1.5, 0.45))]
        dur = sum(t)
        at = max(hook_end + 0.2, shot0_end - dur)
        title_win = (at, at + dur)
        data = {"series": stitle, "ep": f"ตอนที่ {n_ep}", "name": episode_name(ep, stitle, sr), "variant": variant,
                "kicker": tc.get("kicker") or KICKER.get(variant, ""), "cn": f"第{cn_num(n_ep)}集",
                "seal": tc.get("seal", "令"), "gold": ""}
        cards.append({"kind": "title", "tpl": tc["tpl"], "data": data, "at": round(at, 3), "y": int(tc.get("y", 330)),
                      "x": 0, "size": list(SIZES.get(tc["tpl"], (1080, 900))), "timing": t,
                      "hold_fps": int(tc.get("hold_fps", 12))})
        if tc.get("sfx"):
            sfx.append({"name": tc["sfx"], "at": round(at + 0.05, 3), "gain": float(tc.get("sfx_gain", -12))})

    # ---- name cards: a freeze on each character's first speaking shot (never the hook, a twist or under the title)
    nc = _card(lk, "name")
    named = set()
    by = {c["code"]: c for c in ep.get("cast") or []}
    if nc:
        t0 = 0.0
        for sh in out:
            who = sh["who"]
            ok = (who in by and who not in named and sh["line"] and sh["i"] > 0 and sh["beat"] not in ("HOOK", "TWIST")
                  and not (title_win and title_win[0] - 0.2 <= t0 < title_win[1] - 0.05))
            if ok:
                named.add(who)
                sh["nh"] = frames(nc.get("freeze", 1.35))
                sh["tint"] = nc.get("tint")
                sh["name"] = {"name": by[who].get("name", ""), "role": short_role(by[who].get("role", ""))}
            t0 += (sh["nh"] + sh["n_src"]) / FPS

    # ---- the cliffhanger freeze and the end card ----
    ec = _card(lk, "end")
    for sh in out:
        if sh["cliff"]:
            extra = float(ec.get("dur", 3.2)) if (ec and sh["i"] == last) else 0.0
            sh["nt"] = frames(sh["cliff"]["freeze"] + extra)

    # ---- J-cuts: room for a line that is heard before its picture ----
    jcuts(out, shots, an)

    # ---- cuts between places ----
    tr = (lk.get("cuts") or {}).get("location_change") or "cut"
    for k in range(1, len(out)):
        if out[k]["loc"] and out[k - 1]["loc"] and out[k]["loc"] != out[k - 1]["loc"]:
            out[k]["trans_in"] = tr

    # ---- output timeline ----
    t = 0
    for sh in out:
        sh["f0"] = t
        sh["frames"] = sh["nh"] + sh["n_src"] + sh["nt"]
        sh["t0"] = round(t / FPS, 4)
        sh["dur"] = round(sh["frames"] / FPS, 4)
        t += sh["frames"]
    total = t / FPS

    # ---- ending on a song: the last picture is held longer so the song is heard, as a series' theme is ----
    so = au.get("song") or {}
    song_on = bool(so.get("lang") and ec and out and out[last]["cliff"]
                   and songs.pick(so["lang"], stitle, so.get("mood"), ep.get("song") or (sr or {}).get("song"),
                                  story_words))
    if song_on and so.get("outro"):
        sh = out[last]
        tail, fz = outro_tail(sh["nt"] / FPS, total, float(so["outro"]), float(so.get("freeze", 3.0)),
                              float(so.get("max_total", 90.0)), sh["cliff"]["freeze"])
        if frames(tail) > sh["nt"]:
            sh["cliff"]["freeze"] = fz
            sh["nt"] = frames(tail)
            sh["frames"] = sh["nh"] + sh["n_src"] + sh["nt"]
            sh["dur"] = round(sh["frames"] / FPS, 4)
            t = sh["f0"] + sh["frames"]
            total = t / FPS

    for sh in out:
        b = sh.pop("_b")
        t0, live = sh["t0"], sh["t0"] + sh["nh"] / FPS
        if b.get("sfx") and not sh["cliff"]:
            sfx.append({"name": b["sfx"], "at": round(live, 3), "gain": float(b.get("sfx_gain", -10))})
            if b.get("sfx2"):  # a second layer under the hit (a gong over a sub boom)
                sfx.append({"name": b["sfx2"], "at": round(live, 3), "gain": float(b.get("sfx2_gain", -14))})
        elif sh.get("sfx_line") in sound.NAMES and not sh["cliff"]:  # the script's sound, where the beat has none
            sfx.append({"name": sh["sfx_line"], "at": round(live, 3), "gain": -12.0})
        if sh.get("foley") and sh["foley"] != sh.get("sfx_line"):
            # the action's own sound, just after the cut (meta.ai clips act from their first second)
            sfx.append({"name": sh["foley"], "at": round(live + FOLEY_AT, 3), "gain": FOLEY_GAIN})
        if sh.get("name"):
            d = {"name": sh["name"]["name"], "role": sh["name"]["role"], "variant": variant, "seal": ""}
            nt = [float(x) for x in nc.get("timing", (0.45, 0.55, 0.3))]
            cards.append({"kind": "name", "tpl": nc["tpl"], "data": d, "at": round(t0 + 0.04, 3), "x": 0,
                          "y": int(nc.get("y", 1010)), "size": list(SIZES.get(nc["tpl"], (1080, 480))), "timing": nt,
                          "hold_fps": 0})
            if nc.get("sfx"):
                sfx.append({"name": nc["sfx"], "at": round(t0 + 0.02, 3), "gain": float(nc.get("sfx_gain", -9))})
        if sh["cliff"]:
            tf = round(t0 + (sh["nh"] + sh["n_src"]) / FPS, 4)
            sh["cliff"]["at"] = tf
            if b.get("sfx"):
                sfx.append({"name": b["sfx"], "at": tf, "gain": float(b.get("sfx_gain", -8))})
            cr = au.get("cliff_riser")
            if cr:  # a build that peaks on the freeze (the made riser peaks ~1.5 s in; recorded ones are led to match)
                ar = round(tf - float(cr.get("lead", 1.5)), 3)
                scripted = sh.get("sfx_line") == "riser" and live > tf - 4.0  # the script already builds here
                if ar > live + 0.2 and not scripted:
                    sfx.append({"name": cr.get("sfx", "riser"), "at": ar, "gain": float(cr.get("gain", -14))})
            oc = _card(lk, "outro")
            if oc and sh["i"] == last and total - tf > 2.0:
                # a moving effect over the held ending, the series' own (rain for a rain story, petals in a palace)
                od = round(total - tf, 3)
                d = {"fx": outro_fx(oc, story_words), "seed": zlib.crc32((stitle or "").encode("utf-8")) % 9973,
                     "variant": variant}
                cards.append({"kind": "outro", "tpl": oc["tpl"], "data": d, "at": tf, "x": 0, "y": 0,
                              "size": [1080, 1920], "timing": [0.9, round(max(0.2, od - 0.9 - 0.5), 3), 0.5],
                              "hold_fps": int(oc.get("hold_fps", FPS))})
            if ec and sh["i"] == last:
                et = [float(x) for x in ec.get("timing", (0.9, 1.9, 0.4))]
                at = tf + sh["cliff"]["freeze"]
                hold = max(0.5, total - at - et[0] - et[2])
                d = {"next": "ติดตามตอนต่อไป", "series": stitle, "ep_next": f"ตอนที่ {n_ep + 1}", "follow": "กดติดตามเพจ",
                     "cn": "未完待续" if variant in ("palace", "power") else "", "variant": variant}
                cards.append({"kind": "end", "tpl": ec["tpl"], "data": d, "at": round(at, 3), "x": 0, "y": 0,
                              "size": [1080, 1920], "timing": [et[0], round(hold, 3), et[2]],
                              "hold_fps": int(ec.get("hold_fps", 12))})
                if ec.get("sfx"):
                    sfx.append({"name": ec["sfx"], "at": round(at + 0.3, 3), "gain": float(ec.get("sfx_gain", -10))})
        if sh["trans_in"] in ("ink", "leak"):
            tpl = "trans_ink" if sh["trans_in"] == "ink" else "trans_leak"
            ti = [0.38, 0.04, 0.5]
            cards.append({"kind": "trans", "tpl": tpl, "data": {"variant": variant}, "at": round(t0 - ti[0], 3), "x": 0,
                          "y": 0, "size": [1080, 1920], "timing": ti, "hold_fps": 0})
        if sh["trans_in"] != "cut":
            cu = lk.get("cuts") or {}
            sfx.append({"name": cu.get("sfx", "whoosh"), "at": round(t0 - 0.28, 3),
                        "gain": float(cu.get("sfx_gain", -13.0))})

    # ---- music ----
    mu = (au.get("music") or {})
    music = None
    if mu and mu.get("mood"):
        music = {"mood": mu["mood"], "gain_db": float(mu.get("gain_db", -22)), "seed": n_ep,
                 "duck_db": float(au.get("duck_db", -9)), "dips": [], "stop": None, "resume": None}
        for sh in out:
            if (sh["beat"] == "TWIST" and (beats.get("TWIST") or {}).get("music") == "hit"):
                music["dips"].append(sh["t0"])
            if sh["cliff"]:
                music["stop"] = sh["cliff"]["at"]
                if sh["nt"] / FPS > sh["cliff"]["freeze"] + 0.5:
                    music["resume"] = round(sh["cliff"]["at"] + sh["cliff"]["freeze"], 3)

    # ---- a song with words (app/songs): loud only where nobody speaks, the cliffhanger freeze and the end card; a
    # look with audio.song.bed also plays it thin under the whole episode (plan_song_bed), and the ending then starts
    # on a line the bed has not played ----
    so = au.get("song") or {}
    bed_cfg = so.get("bed") if isinstance(so.get("bed"), dict) else None
    hit = next((sh["cliff"]["at"] for sh in out if sh.get("cliff") and sh["cliff"].get("at") is not None), None)
    after = round(float(bed_cfg.get("from", 0.0)) + hit, 1) if (bed_cfg and hit) else 0.0
    song = plan_song(out, au.get("song"), ec, last, total, stitle, ep.get("song") or (sr or {}).get("song"), log,
                     story_words, after=after)
    if song and music:
        music["resume"] = None  # the bed does not come back under the song
    song_bed = plan_song_bed(bed_cfg, song, hit)

    # ---- ambience: the place's own sound under each run of shots there ----
    ambience = plan_ambience(out, au.get("ambience"), sr, ep, n_ep)

    # ---- the look's sound tone: a soft look (romance) never plays a horror sting, thunder or a heavy hit
    # (sound.tone_files); it goes with every effect and the beds ----
    tone = au.get("tone") or "drama"
    for e in sfx:
        e["tone"] = tone
    if ambience:
        ambience["tone"] = tone

    # ---- subtitles ----
    st = dict(lk.get("subs") or {})
    subs = build_subs(out, st, ep, by, cards)

    cl = {"v": VERSION, "look": look_id, "variant": variant, "theme": theme, "fps": FPS, "w": int(lk.get("w", 1080)),
          "h": int(lk.get("h", 1920)), "job": os.path.basename(os.path.normpath(job_dir)), "series": stitle,
          "ep": n_ep, "title": ep.get("title") or "", "dur": round(total, 4), "frames": t,
          "grade": {"preset": gr.get("preset", "classic"), "strength": float(gr.get("strength", 1.0)),
                    "vignette": float(gr.get("vignette", 0)), "grain": float(gr.get("grain", 0)),
                    "sharpen": float(gr.get("sharpen", 0.3))},
          "shots": out, "cards": sorted(cards, key=lambda c: c["at"]), "sfx": sorted(sfx, key=lambda x: x["at"]),
          "music": music, "song": song, "credits": [song["credit"]] if song and song.get("credit") else [],
          **({"song_bed": song_bed} if song_bed else {}),
          "ambience": ambience, "subs_style": st, "subs": subs,
          "audio": {"target_lufs": float(au.get("target_lufs", -14)), "tone": tone},
          "encode": {"max_mb": float((lk.get("encode") or {}).get("max_mb", 44))}, "locked": False}
    if au.get("fx_ear"):  # every effect kept under its ceiling against the speech, as the ear hears it (sound.tame)
        cl["audio"]["fx_ear"] = True
    if save:
        save_cutlist(job_dir, cl)
    return cl


def outro_tail(tail, total, outro, freeze, max_total=90.0, freeze_now=1.8):
    """(tail, freeze) seconds after the last line when the episode ends on a song: `outro` long (the song heard for a
    while, like a drama's theme over its last picture), the picture alone for `freeze` of it before the end card,
    never past `max_total` for the whole clip (a Reel's limit) and never shorter than the ending it had."""
    room = max_total - (total - tail)
    new = max(tail, min(outro, room))
    if new <= tail + 0.01:
        return tail, freeze_now
    return round(new, 3), round(max(freeze_now, min(freeze, new - 2.5)), 3)


# the ending's moving effect from the story's words (the first that matches), else the look's own
OUTRO_FX_WORDS = [("rain", r"\brain\w*|\bstorm\w*|umbrella|ฝน|ร่ม"), ("snow", r"\bsnow\w*|\bwinter|หิมะ|ฤดูหนาว"),
                  ("petals", r"\bblossom\w*|\bpetal\w*|\bpalace|ดอกท้อ|ดอกเหมย|กลีบ|ในวัง|วังหลวง|พระราชวัง")]


def outro_fx(oc, story=""):
    """Which moving effect the ending gets: the look's (`fx`), unless the story calls for one of OUTRO_FX_WORDS and
    the look allows story effects (`from_story`, on by default)."""
    if oc.get("from_story", True):
        for fx, rx in OUTRO_FX_WORDS:
            if re.search(rx, story or "", re.I):
                return fx
    return oc.get("fx", "bokeh")


def plan_song(out, so, ec, last, total, key, want=None, log=print, story="", after=0.0):
    """The look's song (audio.song: {lang, mood, gain_db, after_hit, min}) over the last shot's cliffhanger freeze and
    the end card, from the song's hook, or None: no song installed in that language, no end card, or too short a
    stretch. Nobody speaks there (the last line ends where the freeze starts), so the words never meet the dialogue.
    story: the story's words, for the song that fits it best (songs.pick); after: the song's seconds a bed has
    already played (the hook is a sung line from there on when there is one)."""
    so = so or {}
    cliff = out[last]["cliff"] if out and 0 <= last < len(out) else None
    if not (so.get("lang") and cliff and ec and cliff.get("at") is not None):
        return None
    at = round(cliff["at"] + float(so.get("after_hit", 0.25)), 3)
    dur = round(total - at, 3)
    if dur < float(so.get("min", 2.5)):
        return None
    s = songs.pick(so["lang"], key, so.get("mood"), want, story)
    if not s:
        return None
    try:
        start = songs.hook_at(s, dur, os.path.join(CACHE, "songs"), after=after)
    except Exception as e:
        log(f"หาท่อนฮุกของเพลง {s['id']} ไม่ได้ ({e}) ไม่ใส่เพลง")
        return None
    return {"id": s["id"], "title": s.get("title", ""), "start": start, "at": at, "dur": dur,
            "gain_db": float(so.get("gain_db", -6)), "credit": songs.credit_of(s)}


def plan_song_bed(bc, song, hit):
    """The look's audio.song.bed ({from, fade_in, pause_lu, under_lu, carve_db, speech_below, hold, dip}): the
    episode's song (the ending's) played from the clip's start into the cliffhanger hit, where the music's automation
    stops it, in place of the piano; or None without a bed, a song or a cliffhanger. Its words come up where nobody
    speaks and sit under the lines (render.song_bed_track): the owner's choice for the Korean look, 9 Dec 2026, made
    louder the same morning when they could not hear it in the story at all (21.5 LU under the lines was too far)."""
    if not (bc and song and hit):
        return None
    start = max(0.0, float(bc.get("from", 0.0)))
    dur = float(hit) + 0.5  # past the hit: the automation, not the clip's end, stops it there
    s = songs.by_id(song["id"])
    sd = float((s or {}).get("dur") or 0.0)
    if sd:
        dur = min(dur, sd - start - 0.5)
    if dur < 5.0:
        return None
    bed = {"id": song["id"], "start": round(start, 3), "at": 0.0, "dur": round(dur, 3),
           "fade_in": float(bc.get("fade_in", 2.0)), "pause_lu": float(bc.get("pause_lu", -10.0)),
           "under_lu": float(bc.get("under_lu", -20.0)), "carve_db": float(bc.get("carve_db", -6.0))}
    for k in ("speech_below", "hold", "dip"):
        if bc.get(k) is not None:
            bed[k] = float(bc[k])
    return bed


def plan_ambience(out, ac, sr, ep, n_ep):
    """{segments: [{bed, gain_db, muffle, t0, t1, seed}], gain_db, duck_db, stop} for the timed shots, or None
    when the look has no ambience. Places come from the series (locs) or the episode (locations); a shot with no
    known place gets the look's default bed. Back-to-back shots in one bed make one segment, and the bed stops on
    the cliffhanger freeze, where the silence is part of the sting."""
    if not ac:
        return None
    locs = {k: v for k, v in (sr.get("locs") or {}).items() if isinstance(v, dict)}
    if isinstance(ep.get("locations"), dict):  # the episode's own copy: code -> description (or a dict)
        for k, v in ep["locations"].items():
            if k not in locs and isinstance(v, (str, dict)):
                locs[k] = v if isinstance(v, dict) else {"name": "", "desc": v}
    default, era = ac.get("default"), sr.get("era") or ep.get("era")
    segs = []
    for sh in out:
        loc = locs.get(sh["loc"]) if sh.get("loc") else None
        spec = amb_for(loc, default, era) if loc else (
            {"bed": default, "gain_db": 0.0, "muffle": False} if default else None)
        if not spec:
            continue
        t0, t1 = sh["t0"], round(sh["t0"] + sh["dur"], 4)
        last = segs[-1] if segs else None
        if last and (last["bed"], last["muffle"], last["gain_db"]) == (spec["bed"], spec["muffle"], spec["gain_db"]) \
                and abs(last["t1"] - t0) < 1e-3:
            last["t1"] = t1
        else:
            segs.append(dict(spec, t0=t0, t1=t1, seed=n_ep * 17 + len(segs)))
    stop = next((sh["cliff"]["at"] for sh in out if sh.get("cliff") and sh["cliff"].get("at") is not None), None)
    return {"segments": segs, "gain_db": float(ac.get("gain_db", 0.0)), "duck_db": float(ac.get("duck_db", -4.0)),
            "stop": stop}


def clear_of_cards(events, cards, kinds=("name",)):
    """Name cards and subtitles share the lower third, so no subtitle shows while one is up: a phrase said under
    the card (a line led in over its freeze) appears as the card goes; a phrase running into it ends as it comes."""
    wins = [(c["at"], c["at"] + sum(c["timing"])) for c in cards or [] if c.get("kind") in kinds]
    for ev in events:
        for w0, w1 in wins:
            if ev["s"] < w1 and ev["e"] > w0:
                if ev["s"] >= w0 - 0.3:
                    ev["s"] = round(w1 + 0.02, 3)
                    ev["e"] = round(max(ev["e"], ev["s"] + 0.6), 3)
                else:
                    ev["e"] = round(w0 - 0.02, 3)
    return [ev for ev in events if ev["e"] - ev["s"] >= 0.3]


def build_subs(out, st, ep, by, cards=None):
    """Phrases of every spoken line on the output timeline (cut at clauses, wrapped by real width)."""
    if not st:
        return []
    kw_all = hook_words(ep.get("hook")) + [c.get("name", "") for c in by.values() if c.get("name")]
    lines = [sh["line"] for sh in out if sh["line"]]
    if not lines:
        return []
    segs = dict(zip(lines, motion.segment(lines)))
    meas = textkit.Measurer(st)
    need = set()
    for ln in lines:
        need |= textkit.all_substrings_to_prime(ln, segs[ln])
    meas.prime(need)
    events = []
    for sh in out:
        if not sh["line"]:
            continue
        ph = textkit.phrases(sh["line"], sh.get("line_t"), segs[sh["line"]], meas, int(st.get("max_px", 880)),
                             int(st.get("lines", 2)), sh.get("speech"))
        live0 = sh["t0"] + sh["nh"] / FPS
        live1 = live0 + sh["n_src"] / FPS
        for p in ph:
            s = live0 + (p["s"] - sh["in"])
            e = live0 + (p["e"] - sh["in"])
            s, e = max(s, live0 - (sh.get("lead") or 0.0)), min(e, live1 + 0.25)
            if e - s < 0.3:
                continue
            kws = [k for k in kw_all + ([sh["kw"]] if sh.get("kw") else []) if k and any(k in ln for ln in p["lines"])]
            events.append({"s": round(s, 3), "e": round(e, 3), "lines": p["lines"], "kw": kws, "shot": sh["i"]})
    events = clear_of_cards(events, cards)
    events.sort(key=lambda e: e["s"])
    for a, b in zip(events, events[1:]):
        if a["e"] > b["s"] - 0.02:
            a["e"] = round(max(a["s"] + 0.3, b["s"] - 0.02), 3)
    return events


def cutlist_path(job_dir, look_id):
    return os.path.join(job_dir, "edit", f"cutlist_{look_id}.json")


def save_cutlist(job_dir, cl):
    p = cutlist_path(job_dir, cl["look"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cl, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return p


def load_or_plan(job_dir, look_id, log=print, replan=False):
    p = cutlist_path(job_dir, look_id)
    if os.path.exists(p) and not replan:
        try:
            cl = json.load(open(p, encoding="utf-8"))
            if cl.get("locked") and cl.get("v") == VERSION:
                return cl
        except ValueError:
            pass
    return plan(job_dir, look_id, log=log)
