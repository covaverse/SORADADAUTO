"""Licensed vocal songs (app/songs/): the owner's Korean and Chinese songs, their licences, and where an edit may use
one.

An episode's song rolls in loud only where nobody speaks: the cliffhanger freeze and the end card, from a sung line,
like the OST at the end of a drama episode. A look with audio.song.bed also plays the same song under the whole
episode (the owner's choice, 9 Dec 2026), as a K-drama plays its OST under a scene: heard under the words but at
least 10 LU below them, with its 1-4 kHz band lowered under speech, and up near the words' level in the pauses
(render.song_bed_track). The first try sat 21.5 LU under the words and the owner did not hear it in the story at all.
The ending then starts on a line the bed has not played (hook_at's `after`). CC BY songs must be credited where the video is posted, so an edit that uses a song lists
the song's credit line (cutlist and report "credits"), and the episode's caption carries it (with_credits).

app/songs/songs.json (git-ignored with the files, like app/sfx):
  {"songs": [{"id", "file" (relative to app/songs), "title", "artist", "lang" (ko, zh), "mood": [...],
              "vocal": true, "ai": false, "licence", "url", "credit", "dur", "checked",
              "vocals": [[start, end], ...] (the sung lines; found with Whisper and cached when missing)}]}"""
import hashlib, json, os, re, subprocess, zlib

import numpy as np

from .. import APP_DIR
from . import ff, sound

SONGS_DIR = os.path.join(APP_DIR, "songs")
MANIFEST = os.path.join(SONGS_DIR, "songs.json")
ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
LANGS = ("ko", "zh", "th", "en", "ja")
CREDIT_HEAD = "เครดิตเพลง:"  # the caption block the credit lines go under
AN_SR = 8000                  # the hook is found on an 8 kHz mono copy
HOP = 0.1                     # seconds per loudness step


def path_of(s):
    """The song's file, only ever inside app/songs."""
    rel = str((s or {}).get("file") or "")
    if not rel or os.path.isabs(rel):
        return None
    root = os.path.normpath(SONGS_DIR)
    p = os.path.normpath(os.path.join(root, rel))
    return p if p.startswith(root + os.sep) else None


def all_songs():
    """The installed songs: manifest entries whose file is there."""
    try:
        with open(MANIFEST, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for s in (m.get("songs") if isinstance(m, dict) else None) or []:
        if not isinstance(s, dict) or not ID_RE.fullmatch(str(s.get("id") or "")):
            continue
        p = path_of(s)
        if p and os.path.isfile(p) and s.get("lang") in LANGS:
            out.append(s)
    return out


def by_id(song_id):
    return next((s for s in all_songs() if s["id"] == song_id), None)


# the words in a story that call for a song's mood (English from the places, Thai from the script), and how much a
# match says: rain or a palace sets a story apart, love is in nearly every one. A mood not listed here (warm, light:
# words the places use for their lighting) is never matched.
MOOD_WORDS = {
    "rain": (r"\brain\w*|\bstorm\w*|umbrella|ฝน|ร่ม", 2),
    "farewell": (r"farewell|goodbye|ลาก่อน|จากลา|บอกลา|จากไป", 2),
    "confession": (r"confess\w*|สารภาพ|บอกรัก", 2),
    "ancient": (r"\bancient|\bpalace|\bdynasty|\bemperor|ในวัง|วังหลวง|พระราชวัง|โบราณ|ฮ่องเต้|องค์ชาย", 2),
    "guofeng": (r"\bhanfu|\bjianghu|\bsect\b|ยุทธภพ|สำนัก|ชุดฮั่น", 2),
    "sad": (r"\bsad\w*|\btears?\b|\bgrief|เศร้า|น้ำตา", 1),
    "comfort": (r"comfort\w*|\bheal\w*|ปลอบ|เยียวยา", 1),
    "love": (r"\blove\w*|\blover|รัก|แฟน", 1),
    "romance": (r"\broman\w*|โรแมนติก|เดท", 1),
    "modern": (r"\bceo\b|\bcompany|\boffice|ประธาน|บริษัท", 1),
}


def theme_score(s, theme):
    """How strongly the story's own words call for the song: for each of its moods, the times its words come up
    (counted to 3) times how much that mood sets a story apart."""
    t = theme or ""
    score = 0
    for m in s.get("mood") or []:
        if m in MOOD_WORDS:
            rx, w = MOOD_WORDS[m]
            score += min(3, len(re.findall(rx, t, re.I))) * w
    return score


def pick(lang, key, mood=None, want=None, theme=""):
    """The song for an edit, or None: `want` (an id the owner chose) when it is installed in that language; else the
    language's vocal song that best fits: the most of its moods called for by the story's words (`theme`: the series
    and episode titles, the places), then the most shared with the look's `mood`, ties settled by `key` (the series
    title, so every episode of a series ends on the same song, its theme)."""
    cands = [s for s in all_songs() if s.get("lang") == lang and s.get("vocal", True)]
    if want:
        hit = next((s for s in cands if s["id"] == want), None)
        if hit:
            return hit
    if not cands:
        return None
    score = {s["id"]: (theme_score(s, theme), len(set(s.get("mood") or []) & set(mood or []))) for s in cands}
    best = max(score.values())
    cands = sorted((s for s in cands if score[s["id"]] == best), key=lambda s: s["id"])
    return cands[zlib.crc32((key or "").encode("utf-8")) % len(cands)]


def _read(path, sr, channels, start=None, dur=None):
    a = [ff.FFMPEG, "-v", "error"]
    if start:
        a += ["-ss", f"{start:.3f}"]
    a += ["-i", path]
    if dur:
        a += ["-t", f"{dur:.3f}"]
    a += ["-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"]
    r = subprocess.run(a, capture_output=True, creationflags=ff.FLAGS, timeout=300)
    x = np.frombuffer(r.stdout, np.float32)
    return x[: len(x) // channels * channels].reshape(-1, channels).copy()


def vocal_power(x, sr=AN_SR, hop=HOP):
    """Power per `hop` seconds in the voice's band (200-3500 Hz) of a mono signal."""
    n = int(sr * hop)
    m = len(x) // n
    if m < 1:
        return np.zeros(0, np.float32)
    fr = x[: m * n].reshape(m, n) * np.hanning(n)
    spec = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    return spec[:, (f >= 200) & (f <= 3500)].sum(axis=1).astype(np.float32)


def find_hook(e, length, hop=HOP):
    """Index (in hops) where the loudest `length` seconds of voice-band power start, looked for between 15% and 90%
    of the song (the chorus, where the singer and the band are fullest), then moved back to the quietest hop of the
    1.2 s before it: the breath before the phrase, so the song comes in on a phrase and not in the middle of a word."""
    m = len(e)
    w = max(1, int(round(length / hop)))
    if m <= w + 2:
        return 0
    c = np.concatenate([[0.0], np.cumsum(e, dtype=np.float64)])
    mean = (c[w:] - c[:-w]) / w                 # window starting at each hop
    lo = int(m * 0.15)
    hi = min(len(mean), max(lo + 1, int(m * 0.90) - w))
    if hi <= lo:
        lo, hi = 0, len(mean)
    i = lo + int(np.argmax(mean[lo:hi]))
    j0 = max(0, i - int(round(1.2 / hop)))
    return j0 + int(np.argmin(e[j0:i + 1]))


# ---- where the singing is: the loudest stretch of a song can be an instrumental break (the first ending of
# ร่มคันเดียวของประธาน played 4.75 s of a guitar solo from "비 내리는 길 위에서"), so the excerpt starts on a sung line ----
LINE_MIN_LP = -1.0   # a Whisper segment less sure than this (average log-probability) is noise, not a sung line
WORD_MIN_P = 0.15    # ... and so is a word less likely than this


def _g(o, k, d=None):
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def sung_lines(segments):
    """[[start, end], ...] of the sung lines in Whisper segments (with word times): from a line's first word to its
    last, for the segments Whisper is fairly sure of. Nothing is sung in an instrumental break, so nothing is there."""
    out = []
    for sg in segments:
        if float(_g(sg, "avg_logprob", 0.0)) < LINE_MIN_LP:
            continue
        ws = [w for w in (_g(sg, "words") or []) if float(_g(w, "probability", 1.0)) >= WORD_MIN_P
              and float(_g(w, "end", 0.0)) > float(_g(w, "start", 0.0))]
        if ws:
            out.append([round(float(_g(ws[0], "start")), 2), round(float(_g(ws[-1], "end")), 2)])
    return sorted(out)


def scan_vocals(path, lang, model=None):
    """The sung lines of a song file, heard by Whisper (the app's own model unless one is given)."""
    if model is None:
        from . import analyze
        model = analyze.whisper()
    a = _read(path, 16000, 1)[:, 0]
    segs, _ = model.transcribe(a, language=lang if lang in LANGS else None, word_timestamps=True, vad_filter=False,
                               condition_on_previous_text=False, beam_size=1)
    return sung_lines(list(segs))


def vocals_of(s, cache_dir, model=None):
    """The song's sung lines: the manifest's "vocals" ([[start, end], ...]) when it has them, else found once with
    Whisper and kept in the cache per file."""
    v = s.get("vocals")
    if isinstance(v, list) and v:
        try:
            return [[float(a), float(b)] for a, b in v]
        except (TypeError, ValueError):
            pass
    p = path_of(s)
    st = os.stat(p)
    key = hashlib.sha1(f"{s['id']}:{st.st_size}:{int(st.st_mtime)}:vocals:v1".encode()).hexdigest()[:12]
    cp = os.path.join(cache_dir, f"vocals_{key}.json")
    try:
        with open(cp, encoding="utf-8") as f:
            return json.load(f)["vocals"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    lines = scan_vocals(p, s.get("lang"), model)
    os.makedirs(cache_dir, exist_ok=True)
    with open(cp, "w", encoding="utf-8") as f:
        json.dump({"id": s["id"], "vocals": lines}, f)
    return lines


def sung_start(lines, e, length, dur, hop=HOP, after=0.0):
    """Seconds where a `length`-second excerpt with the most singing starts, or None: on a sung line's start (past the
    song's first 8% and early enough to end before its last half second), an excerpt sung nearly all through (85%,
    the breaths between lines aside) over one sung for most of it (60%; less is not taken), then the one with the
    most voice-band power `e` (a chorus over a verse), moved back to the quietest hop of the 0.8 s before it: the
    breath before the line. `after`: on a line from there on when one will do (what a song bed has not played yet),
    else on any line."""
    if not lines or not len(e):
        return None
    m = len(e)
    sung = np.zeros(m, bool)
    for a, b in lines:
        sung[max(0, int(a / hop)):max(0, min(m, int(np.ceil(b / hop))))] = True
    w = max(1, int(round(length / hop)))

    def best_from(lo):
        best = None
        for a, _ in lines:
            if a < max(dur * 0.08, lo) or a + length > dur - 0.5:
                continue
            i = int(round(a / hop))
            if i + w > m:
                continue
            cover = float(sung[i:i + w].mean())
            score = (2 if cover >= 0.85 else 1 if cover >= 0.6 else 0, float(e[i:i + w].mean()), -a)
            if best is None or score > best[0]:
                best = (score, i)
        return best if best is not None and best[0][0] >= 1 else None

    best = (best_from(after) if after > 0 else None) or best_from(0.0)
    if best is None:
        return None
    i = best[1]
    j0 = max(0, i - int(round(0.8 / hop)))
    return round((j0 + int(np.argmin(e[j0:i + 1]))) * hop, 2)


def hook_at(s, length, cache_dir, model=None, after=0.0):
    """Seconds into the song where a `length`-second excerpt starts (cached per file): on its most sung, fullest line
    (sung_start; from `after` on when it can), or where the song is loudest when no sung line is known (find_hook)."""
    p = path_of(s)
    st = os.stat(p)
    vk = json.dumps(s.get("vocals") or [])  # sung lines written into the manifest later make a new start
    ak = f":after{float(after):.1f}" if after else ""
    key = hashlib.sha1(f"{s['id']}:{st.st_size}:{int(st.st_mtime)}:{length:.1f}:{vk}{ak}:v2".encode()).hexdigest()[:12]
    cp = os.path.join(cache_dir, f"hook_{key}.json")
    try:
        with open(cp, encoding="utf-8") as f:
            return float(json.load(f)["at"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    x = _read(p, AN_SR, 1)[:, 0]
    e = vocal_power(x)
    try:
        lines = vocals_of(s, cache_dir, model)
    except Exception:  # no Whisper: the loudness hook still gives a start
        lines = []
    at = sung_start(lines, e, length, len(x) / AN_SR, after=float(after or 0.0))
    sung = at is not None
    if not sung:
        at = round(find_hook(e, length) * HOP, 2)
    os.makedirs(cache_dir, exist_ok=True)
    with open(cp, "w", encoding="utf-8") as f:
        json.dump({"id": s["id"], "length": length, "at": at, "sung": sung}, f)
    return at


def clip(s, start, dur, fade_in=0.3, fade_out=1.6):
    """[n,2] at sound.SR: dur seconds of the song from start, faded in and out (no click at either end)."""
    n = int(round(dur * sound.SR))
    x = _read(path_of(s), sound.SR, 2, start, dur + 0.1)[:n]
    if len(x) < n:
        x = np.pad(x, ((0, n - len(x)), (0, 0)))
    fi = min(int(fade_in * sound.SR), n // 2)
    fo = min(int(fade_out * sound.SR), n // 2)
    if fi:
        x[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)[:, None]
    if fo:
        x[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
    return x


def credit_of(s):
    return " ".join(str(s.get("credit") or "").split())


def with_credits(caption, credits):
    """The caption with its song credits block replaced by these credit lines (none: the block taken out)."""
    text = caption or ""
    i = text.find(CREDIT_HEAD)
    if i >= 0:
        text = text[:i].rstrip()
    lines = [c for c in dict.fromkeys(" ".join(str(c).split()) for c in credits or []) if c]
    if not lines:
        return text
    return (text + "\n\n" if text else "") + CREDIT_HEAD + "\n" + "\n".join(lines)
