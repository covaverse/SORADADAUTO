"""One shot's meta.ai video prompt. meta.ai answers "Something went wrong" to prompts of about 1000 characters or
more, so the prompt is grown, not cut: every part has whole-sentence versions from short to long, the prompt starts
from the shortest of each, and parts are lengthened in order of importance while the whole (with the "Animate: "
prefix) stays within LIMIT. Nothing is ever cut mid-word, and "realistic live-action" is always in it.

The speech clause carries the character's voice, so the same character sounds the same in every shot:
    {name} ({voice}) speaks Thai only, no subtitles, and says exactly: "..."."""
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


def _place_variants(loc, photo_n):
    if not loc:
        return [""]
    name_en = loc.get("short") or words_upto(loc.get("desc", ""), 70)
    tail = f" Photo {photo_n} = this place: same setting and light, not its people." if photo_n else ""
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


def shot_prompt(sh, cast, style, locs=None, loc_photo=False, voice_for=None, era="", safe=False, limit=LIMIT):
    """sh: a SHOTS2 shot; cast: [{code, name, look, look_short, voice, gender, role}]; style: {short, long} (English);
    locs: {L1: {name, desc}}; loc_photo: a still of the place is attached after the faces.
    -> {text, len, bytes, photos: [codes in photo order], levels}."""
    by = {c["code"]: dict(c, name_en=romanize(c.get("name", c["code"]))) for c in cast}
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
        "place": _place_variants(loc, photo_n),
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
