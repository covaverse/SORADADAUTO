"""One shot's meta.ai video prompt. meta.ai answers "Something went wrong" to prompts of about 1000 characters or
more, so the prompt is grown, not cut: every part has whole-sentence versions from short to long, the prompt starts
from the shortest of each, and parts are lengthened in order of importance while the whole (with the "Animate: "
prefix) stays within LIMIT. Nothing is ever cut mid-word, and "realistic live-action" is always in it.

The speech clause carries the character's voice, so the same character sounds the same in every shot:
    {name} ({voice}) speaks Thai only, no subtitles, and says exactly: "..."

place_prompt is a place's plates clip: the empty place (the people a description or a style names are left out),
the camera moving from the entrance to one side and across to the other."""
import re

LIMIT = 900
PREFIX = "Animate: "
MUST = "realistic live-action"

CAMS = {
    "CU": "close-up on the speaker's face",
    "ECU": "extreme close-up, eyes and mouth, slow push-in",
    "MCU": "medium close-up, chest up",
    "OTS": "over the listener's shoulder onto the speaker's face",
    "TWO": "two-shot, speaker facing camera",
    "WIDE": "wide shot of the place, speaker mid-ground facing camera",
}
FACE_SHORT = "Speaker's face clear, facing the camera, lips moving with the words."
FACE_LONG = "Speaker's face clear, lit, turned to camera, lips moving with the words, film look."
SAME = "Same faces and hair as the character photos, not their backgrounds."
_HAIR = re.compile(r"hair|bun|braid|ponytail|bald|crown|updo|fringe|bangs|topknot|hairpin", re.I)
_OUTFIT = re.compile(r"hanfu|robe|dress|suit|shirt|blouse|uniform|coat|jacket|gown|armou?r|tee\b|t-shirt|sweater|"
                     r"skirt|outfit|kimono|hoodie|apron|cheongsam|qipao|vest|cardigan|pajamas|scrubs", re.I)


def words_upto(text, n):
    """At most n characters, ending at a word or comma boundary (never mid-word)."""
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    cut = text[:n + 1]  # one more character: a boundary right after the n-th still counts
    k = max(cut.rfind(","), cut.rfind(" "), cut.rfind(";"))
    return text[:k].rstrip(" ,;") if k > 0 else ""  # no boundary in reach: nothing rather than half a word


def look_short(look):
    """'Chinese woman, 19, delicate oval face, long black hair in an updo with a jade hairpin, pale blue hanfu'
    -> who + age + hair + outfit, the parts that make a face recognisable in a close-up."""
    chunks = [c.strip() for c in (look or "").split(",") if c.strip()]
    if len(chunks) <= 3:
        return ", ".join(chunks)
    keep = chunks[:2]
    hair = next((c for c in chunks[2:] if _HAIR.search(c)), None)
    outfit = next((c for c in reversed(chunks[2:]) if _OUTFIT.search(c)), None)
    for c in (hair, outfit):
        if c and c not in keep:
            keep.append(words_upto(c, 60))
    return ", ".join(keep)


def cap(x):
    return x[:1].upper() + x[1:] if x else x


def sentence(x):
    x = (x or "").strip().rstrip(".") if x else ""
    return f"{x}." if x else ""


def _place_tail(photo_n, plate):
    """How the attached place photo is meant: a plate is the empty place as this shot's camera sees it (the wide
    view, or the side of the room behind the speaker); an older still may have had people in it."""
    if not photo_n:
        return ""
    if plate == "wide":
        return f" Photo {photo_n} = this empty place as the camera sees it: same room and light."
    if plate in ("a", "b"):
        return f" Photo {photo_n} = the empty place behind the speaker, as the camera sees it: same room and light."
    if plate == "plate":  # the wide plate standing in for a side: the same place, not this camera's view
        return f" Photo {photo_n} = this empty place: same room and light."
    return f" Photo {photo_n} = this place: same setting and light, not its people."


def _place_variants(loc, photo_n, plate=None):
    if not loc:
        return [""]
    name_en = loc.get("short") or words_upto(loc.get("desc", ""), 70)
    tail = _place_tail(photo_n, plate)
    return [f"Place: {sentence(name_en)}{tail}",
            f"Place: {sentence(words_upto(loc.get('desc', ''), 150))}{tail}",
            f"Place: {sentence(words_upto(loc.get('desc', ''), 240))}{tail}"]


def _who_variants(inframe, by):
    out = []
    for level in range(3):
        parts = []
        for k, code in enumerate(inframe):
            c = by[code]
            if level == 0:
                parts.append(f"photo {k + 1} = {c['name_en']}")
            elif level == 1:
                parts.append(f"photo {k + 1} = {c['name_en']}, {c.get('look_short') or look_short(c.get('look', ''))}")
            else:
                parts.append(f"photo {k + 1} = {c['name_en']}, {words_upto(c.get('look', ''), 150 if len(inframe) == 1 else 100)}")
        out.append(sentence("; ".join(parts)))
    return out


def romanize(name):
    """Thai names are kept as written in the photo mapping; meta.ai reads them fine and the line matches them."""
    return name


def prompt_name(c):
    """What a shot prompt calls a character: its name as written, or the series' stand-in for it (`prompt_name` on
    the cast entry). meta.ai refused 7 of 8 tries at shots of ร่มคันเดียวของประธาน's ซอเยจิน (9 Dec 2026), whose name
    is close to real actresses' (meta.ai will not make videos of real people), while every other character's shots
    went through. The stand-in only changes the prompt, not the name cards or the story."""
    return (c.get("prompt_name") or "").strip() or romanize(c.get("name", c["code"]))


def shot_prompt(sh, cast, style, locs=None, loc_photo=False, voice_for=None, era="", safe=False, limit=LIMIT,
                plate=None):
    """sh: a SHOTS2 shot; cast: [{code, name, look, look_short, voice, gender, role}]; style: {short, long} (English);
    locs: {L1: {name, desc}}; loc_photo: a photo of the place is attached after the faces, plate: which one
    (wide / a / b, or None for an older still).
    -> {text, len, bytes, photos: [codes in photo order], levels}."""
    by = {c["code"]: dict(c, name_en=prompt_name(c)) for c in cast}
    who = sh["who"]
    inframe = [who] + [x for x in (sh.get("in") or []) if x != who and x in by]
    loc = (locs or {}).get(sh.get("loc") or "")
    photo_n = len(inframe) + 1 if (loc and loc_photo) else 0
    sp = by[who]
    voice = sp.get("voice") or (voice_for(sp) if voice_for else "") or ""
    name = sp["name_en"]
    line = " ".join((sh.get("line") or "").split())
    emo = sh.get("emo_en") or ""
    act = "" if safe else (sh.get("action") or "")
    mood = f" Mood: {emo}." if emo else ""
    acts = [""]
    if emo and not safe:
        acts.append(mood.strip())
    if act:
        acts.append(sentence(cap(words_upto(act, 110))) + mood)
        acts.append(sentence(cap(words_upto(act, 220))) + mood)
    st_short = (style or {}).get("short") or "cinematic drama"
    st_long = (style or {}).get("long") or st_short
    parts = {
        "open": [f"Vertical 9:16 {MUST} {st_short}.", f"Vertical 9:16 {MUST} {words_upto(st_long, 260)}."],
        "place": _place_variants(loc, photo_n, plate if plate != "wide" or (sh.get("cam") or "").upper() == "WIDE"
                                 else "plate"),
        "cam": [f"Camera: {CAMS.get(sh.get('cam') or '', CAMS['MCU'])}."],
        "act": acts,
        "only": ["", "Only this one person in frame."] if len(inframe) == 1 else [""],
        "who": _who_variants(inframe, by),
        "face": [FACE_SHORT, FACE_LONG],
        "same": ["", SAME],
        "era": ["", "No modern objects or clothing."] if era == "ancient" else [""],
        "speak": [f'{name} speaks Thai only, no subtitles, and says exactly: "{line}"']
                 + ([f'{name} ({words_upto(voice, 90)}) speaks Thai only, no subtitles, and says exactly: "{line}"']
                    if voice else []),
    }
    order = ["open", "place", "cam", "act", "only", "who", "face", "same", "era", "speak"]
    lv = {k: 0 for k in parts}

    def text():
        return " ".join(parts[k][lv[k]] for k in order if parts[k][lv[k]])

    # most important first: the voice, one person only, what they do, who they are, where, then the finer detail
    grow = ["speak", "only", "act", "who", "place", "same", "act", "era", "open", "face", "who", "act", "place", "place"]
    for k in grow:
        if lv[k] + 1 < len(parts[k]):
            lv[k] += 1
            if len(PREFIX) + len(text()) > limit:
                lv[k] -= 1
    t = text()
    for k in ("same", "era", "only", "act", "place"):  # the shortest prompt is still too long: drop the extras
        if len(PREFIX) + len(t) <= limit:
            break
        parts[k] = [""]
        lv[k] = 0
        t = text()
    full = PREFIX + t
    return {"text": t, "len": len(full), "bytes": len(full.encode("utf-8")), "photos": inframe,
            "loc_photo": bool(photo_n), "levels": dict(lv), "fits": len(full) <= limit}


def face_prompt(c, style, era=""):
    """A character's reference portrait: a short clip facing the camera on a plain background (its sharpest
    clear frame becomes the face photo attached to every shot)."""
    look = words_upto(c.get("look", ""), 260)
    st = (style or {}).get("short") or "cinematic drama"
    t = (f"Vertical 9:16 {MUST} portrait video for a {st}: {look}. Standing still, facing the camera, head and "
         "shoulders, calm expression, soft even light, plain light grey background, sharp focus on the face, no text")
    if era == "ancient":
        t += ", no modern objects"
    return t


# the people a bible puts in a place ("crowd standing in rows for judgment") and the clothes a style names
# ("rich silk hanfu"): either would put someone in the empty place's clip
_PEOPLE = re.compile(r"\b(crowds?|crowded|people|persons?|figures?|guards?|servants?|maids?|soldiers?|courtiers?|"
                     r"officials?|ministers?|eunuchs?|attendants?|guests?|villagers?|monks?|nuns?|men|women|man|woman|"
                     r"girls?|boys?|child|children|kids?|babies|baby|audience|onlookers?|spectators?|someone|anyone|"
                     r"lovers?|customers?|workers?|students?|patients?|passers-by|pedestrians?)\b", re.I)


def empty_desc(text, clothes=False):
    """A description without its comma (or semicolon) parts that put people in it; clothes=True also drops the
    parts naming clothing (a style's "rich silk hanfu")."""
    keep = [c.strip() for c in re.split(r"[,;]", text or "") if c.strip()
            and not _PEOPLE.search(c) and not (clothes and _OUTFIT.search(c))]
    return ", ".join(keep)


PLACE_CAM = ("Camera: one slow steady move that reveals the whole place: it starts wide from the entrance, glides in, "
             "turns to one side, then pans across to the opposite side.")


def place_prompt(loc, style, era="", strong=False, limit=LIMIT):
    """A place's plates clip: the empty place, no one in it, the camera moving through it so that its first third
    shows the whole place and its middle and last thirds the two sides (faces.plates takes a frame from each).
    strong: the first clip still showed people, so the no-people wording is spelled out."""
    # the style's first part names the genre; the rest ("candlelit manor") would fight the place's own light
    st = (empty_desc((style or {}).get("short") or "", clothes=True).split(",")[0].strip()) or "cinematic drama"
    head = f"Vertical 9:16 {MUST} establishing shot of an empty place with no people, for a {st}."
    empty = ("Completely empty the whole time: no person, no face, no hands, no silhouette, no shadow or reflection "
             "of anyone." if strong else "Nobody in the frame at any moment.")
    tail = "Sharp focus, no text" + (", no modern objects." if era == "ancient" else ".")
    desc = empty_desc((loc or {}).get("desc", "")) or (loc or {}).get("short") or ""
    fixed = len(PREFIX) + len(" ".join([head, "Place: .", PLACE_CAM, empty, tail])) + 1
    place = sentence(words_upto(desc, max(0, min(320, limit - fixed))))
    return " ".join(x for x in (head, f"Place: {place}" if place else "", PLACE_CAM, empty, tail) if x)
