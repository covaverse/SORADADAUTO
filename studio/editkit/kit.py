"""Music beds played on real instruments.

The samples live in app/music_kit/<instrument>/ with an index app/music_kit/kit.json ({inst: [{f, midi, vel, kind}]}),
installed from VCSL (CC0) by the sound kit tool; nothing here is in git. Each mood below is a short arrangement
(key, tempo, patterns); every note is a recording of the instrument, moved to the wanted pitch from the nearest
sample. bed(mood, dur, seed) returns None when the kit or an instrument a mood needs is missing, and the caller
(sound.music) then plays its made bed instead.
"""
import json
import os
import random

import numpy as np

from .. import APP_DIR
from . import sound

SR = sound.SR
KIT_DIR = os.path.join(APP_DIR, "music_kit")
_index = {"key": None, "data": {}}
_audio = {}
_pitched = {}


def index():
    p = os.path.join(KIT_DIR, "kit.json")
    try:
        st = os.stat(p)
    except OSError:
        return {}
    key = (p, st.st_mtime, st.st_size)
    if _index["key"] != key:
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        _index.update(key=key, data=data)
        _audio.clear()
        _pitched.clear()
    return _index["data"]


def version():
    """Part of the music cache key: a new or changed kit makes new beds."""
    p = os.path.join(KIT_DIR, "kit.json")
    try:
        st = os.stat(p)
        return "kit%d" % int(st.st_mtime)
    except OSError:
        return "made"


def has(*insts):
    ix = index()
    return all(ix.get(i) for i in insts)


def _load(rel):
    if rel not in _audio:
        a = sound.read_audio(os.path.join(KIT_DIR, rel), channels=1)
        _audio[rel] = a[:, 0].astype(np.float32) if len(a) else np.zeros(1, np.float32)
    return _audio[rel]


def _shape(x, length=None, release=0.12):
    if length is not None and len(x) > int(length * SR):
        x = x[:int(length * SR)].copy()
        r = min(len(x) // 2, int(release * SR))
        if r:
            x[-r:] *= np.linspace(1, 0, r, dtype=np.float32)
    return x


def note(inst, midi, vel=4, length=None, kinds=("note",), rng=None):
    """One note of a pitched instrument at midi, from the nearest recorded pitch (re-pitched by resampling)."""
    rows = [r for r in index().get(inst, []) if r.get("midi") is not None and r.get("kind") in kinds]
    if not rows:
        return None
    jitter = (lambda: rng.random()) if rng else (lambda: 0.0)
    best = min(rows, key=lambda r: (abs(r["midi"] - midi), abs(r["vel"] - vel), jitter()))
    key = (best["f"], int(midi))
    if key not in _pitched:
        x = _load(best["f"])
        ratio = 2 ** ((midi - best["midi"]) / 12.0)
        if abs(ratio - 1) > 1e-4:
            n = max(1, int(len(x) / ratio))
            x = np.interp(np.arange(n) * ratio, np.arange(len(x)), x).astype(np.float32)
        _pitched[key] = x
    x = _pitched[key] * sound.db((vel - best["vel"]) * 1.5)
    return _shape(x, length)


def hit(inst, kind="hit", vel=None, k=0, length=None):
    """An unpitched sound (a drum hit, a gong, a glissando...): kind picks the articulation, k the take."""
    rows = [r for r in index().get(inst, []) if r.get("kind") == kind] or \
           ([r for r in index().get(inst, []) if r.get("kind") in ("hit", "note")] if kind == "hit" else [])
    if not rows:
        return None
    if vel is not None:
        d = min(abs(r["vel"] - vel) for r in rows)
        rows = [r for r in rows if abs(r["vel"] - vel) == d]
    rows = sorted(rows, key=lambda r: r["f"])
    return _shape(_load(rows[k % len(rows)]["f"]), length)


def _fades(x, a, b):
    x = x.copy()
    na, nb = min(len(x) // 2, int(a * SR)), min(len(x) // 2, int(b * SR))
    if na:
        x[:na] *= np.linspace(0, 1, na, dtype=np.float32)
    if nb:
        x[-nb:] *= np.linspace(1, 0, nb, dtype=np.float32)
    return x


class Mix:
    def __init__(self, dur):
        self.n = int(dur * SR)
        self.x = np.zeros((self.n, 2), np.float32)

    def add(self, s, at, gain=1.0, pan=0.0):
        if s is None or gain <= 0:
            return
        i = int(round(at * SR))
        if i < 0:
            s, i = s[-i:], 0
        if i >= self.n or not len(s):
            return
        s = s[: self.n - i]
        l, r = np.cos((pan + 1) * np.pi / 4) * 1.414, np.sin((pan + 1) * np.pi / 4) * 1.414
        self.x[i:i + len(s), 0] += s * (gain * l)
        self.x[i:i + len(s), 1] += s * (gain * r)


def _pad(m, inst, midis, dur, every, length, gain, kinds=("bow",), spread=0.35):
    """A sustained bed from long bowed notes, overlapped so it never drops out."""
    t = 0.0
    while t < dur:
        for j, mi in enumerate(midis):
            x = note(inst, mi, 3, length, kinds)
            if x is not None:
                m.add(_fades(x, min(1.2, length / 3), min(1.6, length / 3)), t, gain, spread * (1 if j % 2 else -1))
        t += every


# ---------- the moods ----------
def _palace(m, dur, rng):
    """D major pentatonic on the zither (guzheng family) over a bowed drone; deep drum every two bars,
    a frame drum answer, woodblock pickups into each eighth bar, a soft gong every sixteen."""
    beat = 60 / 70
    bar = 4 * beat
    scale = [50, 52, 54, 57, 59, 62, 64, 66, 69, 71]  # D3..B4: the zither's own range, never re-pitched far
    _pad(m, "psaltery", [50, 57], dur, 5.0, 7.0, 0.2)
    phrases = [[5, 7, 8, 9], [9, 8, 7, 5], [6, 7, 8, 7], [8, 7, 6, 5], [5, 6, 5, 3], [3, 4, 5, 7], [7, 6, 4, 3]]
    t, k = beat * 2, 0
    while t < dur - 2:
        if k % 4 == 0:
            m.add(hit("zither", "gliss_up" if k % 8 == 0 else "gliss_dwn", k=k // 4), max(0.0, t - 0.5), 0.3, -0.2)
        for idx in rng.choice(phrases):
            mi = scale[idx]
            m.add(note("zither", mi, rng.choice([4, 5]), rng=rng), t, 0.55, -0.15)
            if rng.random() < 0.22:  # tremolo: the same string picked fast
                for j in range(1, 6):
                    m.add(note("zither", mi, 3, 0.4), t + j * 0.07, 0.3 * (0.85 ** j), -0.15)
            t += beat / 2 if rng.random() < 0.55 else beat
        t += beat * rng.choice([1, 1.5, 2])
        k += 1
    for i, b in enumerate(np.arange(0, dur - 1, bar)):
        if i % 2 == 0:
            m.add(note("zither", 38 if i % 4 == 0 else 45, 4), b, 0.3, 0.0)
            m.add(hit("bassdrum", vel=5 if i % 8 == 0 else 3, k=i), b, 0.6, 0.0)
        else:
            m.add(hit("framedrum", k=i), b + 2.5 * beat, 0.3, 0.25)
    for b in np.arange(bar * 7, dur - 1, bar * 8):
        for j, off in enumerate((0.0, 0.5, 0.75)):
            m.add(hit("woodblock", k=j), b + 3 * beat + off * beat, 0.22, 0.35)
    for b in np.arange(0, dur - 2, bar * 16):
        m.add(hit("gong", vel=2), b, 0.24, 0.0)


def _power(m, dur, rng):
    """D minor drums: a driving deep-drum and timpani ostinato, plucked bass, cymbal swells into each eighth bar."""
    beat = 60 / 96
    bar = 4 * beat
    _pad(m, "psaltery", [50, 53], dur, 5.0, 7.0, 0.13)
    for i, b in enumerate(np.arange(0, dur - 0.5, bar)):
        for step in range(8):
            at = b + step * beat / 2
            if step in (0, 3, 6):
                m.add(hit("bassdrum", vel=5 if step == 0 else 3, k=i + step), at, 0.55 if step == 0 else 0.4, 0.0)
            if step == 4:
                m.add(hit("timpani", k=i), at, 0.4, 0.15)
            if i % 4 >= 2 and step % 2 == 1:
                m.add(hit("framedrum", k=i + step), at, 0.12, -0.3)
            if step in (0, 3):
                m.add(note("zither", 38 if i % 4 != 3 else 41, 5, 0.9), at, 0.3, 0.0)
        if i % 8 == 7:
            s = hit("cymbal_swell", "cresc", k=i // 8)
            if s is not None:
                m.add(s, b + bar - len(s) / SR, 0.22, 0.0)
        if i and i % 16 == 0:
            m.add(hit("gong", vel=5, k=i // 16), b, 0.3, 0.0)


CHORDS_POP = [[60, 64, 67], [55, 59, 62], [57, 60, 64], [53, 57, 60]]  # C G Am F
CHORDS_MINOR = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G


def _romance(m, dur, rng):
    """K-drama piano: broken chords C-G-Am-F, a few melody notes, bowed vibraphone, harp runs, glockenspiel."""
    beat = 60 / 72
    bar = 4 * beat
    mel = [72, 74, 76, 79, 81, 84]
    for i, b in enumerate(np.arange(0, dur - 0.5, bar)):
        ch = CHORDS_POP[i % 4]
        m.add(note("piano", ch[0] - 12, 3), b, 0.38, -0.1)
        arp = [ch[0], ch[2], ch[1] + 12, ch[2], ch[0] + 12, ch[2], ch[1] + 12, ch[2]]
        for s, mi in enumerate(arp):
            m.add(note("piano", mi, 2), b + s * beat / 2, 0.26, 0.1)
        if i % 2 == 1:
            for j in range(rng.choice([2, 3])):
                m.add(note("piano", rng.choice(mel), 4), b + j * beat * 1.5, 0.34, 0.0)
        m.add(note("vibes", ch[0] + 12, 3, 4.0, ("bow",)), b, 0.1, -0.4)
        if i % 4 == 3:
            m.add(note("glock", rng.choice([79, 84]), 3), b + 2 * beat, 0.14, 0.4)
        if i % 8 == 0:
            run = [n + o for o in (0, 12) for n in ch]
            for j, mi in enumerate(run):
                m.add(note("harp", mi, 4), b + j * 0.09, 0.2, 0.3)


def _lakorn(m, dur, rng):
    """Thai drama: slow piano chords in A minor, a simple melody, a bowed pad and harp rolls."""
    beat = 60 / 62
    bar = 4 * beat
    mel = [69, 72, 74, 76, 79, 81]
    for i, b in enumerate(np.arange(0, dur - 0.5, bar)):
        ch = CHORDS_MINOR[i % 4]
        m.add(note("piano", ch[0] - 12, 3), b, 0.36, -0.1)
        for half in (0, 2):
            for mi in ch:
                m.add(note("piano", mi, 2), b + half * beat, 0.2, 0.05)
        for j in (1, 3):
            if rng.random() < 0.8:
                m.add(note("piano", rng.choice(mel), 3), b + j * beat, 0.3, 0.0)
        if i % 4 == 3:
            for j, mi in enumerate(ch + [ch[0] + 12]):
                m.add(note("harp", mi + 12, 4), b + 3 * beat + j * 0.11, 0.18, 0.3)
    _pad(m, "psaltery", [57, 64], dur, 5.5, 7.5, 0.1)


def _comedy(m, dur, rng):
    """Bouncy: marimba bass, xylophone tune, woodblock off-beats, slapstick and vibraslap now and then."""
    beat = 0.5
    bar = 4 * beat
    bass = [48, 43, 45, 41]
    tune = [72, 74, 76, 79, 81, 84]
    tune_inst = "xylo" if any(r.get("midi") for r in index().get("xylo", [])) else "marimba"
    for i, b in enumerate(np.arange(0, dur - 0.5, bar)):
        r = bass[i % 4]
        m.add(note("marimba", r, 4), b, 0.5, -0.1)
        m.add(note("marimba", r + 7, 3), b + 2 * beat, 0.4, -0.1)
        for s in range(8):
            if rng.random() < 0.6:
                m.add(note(tune_inst, rng.choice(tune) - (12 if tune_inst == "marimba" else 0), 4, 0.45), b + s * beat / 2,
                      0.3, 0.2)
        for s in (1, 3):
            m.add(hit("woodblock", vel=2, k=i + s), b + s * beat + beat / 2, 0.14, 0.35)
        if i % 4 == 3:
            m.add(hit("slapstick", k=i), b + 3.5 * beat, 0.24, -0.3)
        if i % 8 == 7:
            m.add(hit("vibraslap", k=i), b + 3 * beat, 0.18, 0.3)


def _horror(m, dur, rng):
    """No tune: rubbed wine-glass clusters, a low bowed semitone drone, a bowed cymbal, soft double drum beats."""
    _pad(m, "psaltery", [51, 52], dur, 6.0, 8.0, 0.11, spread=0.6)
    t = 1.0
    while t < dur - 3:
        a = rng.choice([63, 66, 70, 74])
        for j, mi in enumerate((a, a + rng.choice([1, 6]))):
            x = note("glass", mi, 3, 7.0)
            if x is not None:
                m.add(_fades(x, 1.5, 2.0), t + j * 0.6, 0.16, -0.5 if j == 0 else 0.5)
        t += rng.uniform(6.0, 8.5)
    for at in np.arange(2.0, dur - 1, 6.5):
        m.add(hit("bassdrum", vel=2, k=int(at)), at, 0.42, 0.0)
        m.add(hit("bassdrum", vel=1, k=int(at) + 1), at + 0.28, 0.28, 0.0)
    for at in np.arange(5.0, dur - 4, 12.0):
        s = hit("cymbal_swell", "bow", k=int(at))
        if s is not None:
            m.add(_fades(s, 0.8, 1.2), at, 0.12, 0.3)
    for at in np.arange(14.0, dur - 4, 22.0):
        m.add(hit("flexatone", k=int(at)), at, 0.07, -0.4)


def _mystery(m, dur, rng):
    """A minor: soft marimba ostinato, a bowed vibraphone bed, a woodblock clock, a low drum every eight bars."""
    beat = 60 / 84
    bar = 4 * beat
    ost = [57, 60, 64, 59]
    for i, b in enumerate(np.arange(0, dur - 0.5, bar)):
        for s in range(8):
            m.add(note("marimba", ost[s % 4], 2), b + s * beat / 2, 0.26, -0.2)
        for s in range(4):
            m.add(hit("woodblock", vel=1, k=s), b + s * beat, 0.07, 0.4)
        if i % 2 == 0:
            m.add(note("vibes", 45 if i % 4 == 0 else 52, 3, 5.0, ("bow",)), b, 0.12, 0.3)
        if i % 8 == 0:
            m.add(hit("bassdrum", vel=3, k=i), b, 0.35, 0.0)


MOODS = {"palace": (_palace, ("zither", "bassdrum"), 2.2, 0.24),
         "power": (_power, ("bassdrum", "timpani"), 1.6, 0.18),
         "romance": (_romance, ("piano",), 2.4, 0.28),
         "lakorn": (_lakorn, ("piano",), 2.6, 0.3),
         "comedy": (_comedy, ("marimba", "woodblock"), 0.9, 0.12),
         "horror": (_horror, ("glass", "psaltery"), 3.0, 0.35),
         "mystery": (_mystery, ("marimba",), 1.8, 0.2),
         "tension": (_mystery, ("marimba",), 1.8, 0.2)}


def bed(mood, dur, seed=1):
    """[n,2] float32 of dur seconds for a mood, played on the kit; None without the kit or its instruments."""
    if mood not in MOODS:
        return None
    fn, need, rev_s, wet = MOODS[mood]
    if not has(*need):
        return None
    m = Mix(dur)
    fn(m, dur, random.Random(seed))
    x = sound.reverb(sound._norm(m.x, 0.7), rev_s, wet, seed=seed)[: m.n]
    x = sound._norm(sound.highpass(x, 40.0), 0.8)  # the drums' sub only costs headroom on a phone
    f = int(0.8 * SR)
    x[:f] *= np.linspace(0, 1, f, dtype=np.float32)[:, None]
    x[-f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None]
    return x
