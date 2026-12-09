"""Builds the Korean look's effects from the VCSL instrument samples (CC0), the sounds a K-drama's own score uses
instead of trailer whooshes: a mark tree for the opening, a harp glissando on the title, a soft vibraphone note on a
name card, a low piano note on a conflict, a suspended-cymbal swell into a twist, a short harp glide down on a change
of place and a deep piano note with a soft timpani under it on the cliffhanger.

    python -X utf8 tools/build_kdrama_sfx.py <sound_raw\\vcsl> <app\\sfx>

Writes app\\sfx\\<name>\\kd_*.wav (the editor takes turns between a folder's files) and replaces only the kd_ files,
so files the owner added stay. The harp glides are played here from single harp notes, each tuned to its step by
resampling the nearest recorded string (never more than two semitones away)."""
import glob
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from studio.editkit import sound  # noqa: E402

SR = sound.SR
NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PENTA = {"C": ["C", "D", "E", "G", "A"], "G": ["G", "A", "B", "D", "E"], "F": ["F", "G", "A", "C", "D"]}


def midi(name):
    """'C4' -> 60, 'A#3' -> 58."""
    k = NOTE[name[0]] + (1 if "#" in name else 0)
    return 12 * (int(name.lstrip("ABCDEFG#")) + 1) + k


def load(path):
    """A sample at SR, stereo, from its first sound on."""
    x = sound.read_audio(path)
    on = np.flatnonzero(np.abs(x).max(axis=1) > 0.002)
    if not len(on):
        raise ValueError(f"silent: {path}")
    return x[max(0, on[0] - int(0.003 * SR)):].astype(np.float32)


def tune(x, semis):
    """x played `semis` semitones higher (shorter) or lower (longer), by resampling."""
    if abs(semis) < 1e-6:
        return x
    r = 2.0 ** (semis / 12.0)
    n = int(len(x) / r)
    t = np.arange(n) * r
    return np.stack([np.interp(t, np.arange(len(x)), x[:, c]) for c in range(2)], axis=1).astype(np.float32)


def cap(x, keep, fade):
    """At most `keep` seconds, the last `fade` of them faded out."""
    n = min(len(x), int(keep * SR))
    y = x[:n].copy()
    f = min(n, int(fade * SR))
    y[n - f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None] ** 1.5
    return y


def mix(parts, length=None):
    """Sum of (clip, start seconds, gain)."""
    n = max(int(at * SR) + len(c) for c, at, _ in parts)
    out = np.zeros((max(n, int((length or 0) * SR)), 2), np.float32)
    for c, at, g in parts:
        i = int(at * SR)
        out[i:i + len(c)] += c * g
    return out


class Harp:
    def __init__(self, folder):
        self.notes = {}
        for p in glob.glob(os.path.join(folder, "KSHarp_*_mf*.wav")):
            self.notes[midi(os.path.basename(p).split("_")[1])] = p
        self.cache = {}

    def note(self, name):
        m = midi(name)
        src = min(self.notes, key=lambda k: (abs(k - m), k))
        if src not in self.cache:
            self.cache[src] = load(self.notes[src])
        return tune(self.cache[src], m - src)


def scale(key, lo, hi):
    """The pentatonic steps of `key` from note lo to note hi (names like 'C4'), lowest first."""
    out = []
    for octave in range(1, 8):
        for s in PENTA[key]:
            nm = f"{s}{octave}"
            if midi(lo) <= midi(nm) <= midi(hi):
                out.append(nm)
    return sorted(out, key=midi)


def glide(harp, notes, span, v0, v1, keep, curve=0.85):
    """A harp glissando over `notes` in `span` seconds, loudness from v0 to v1, each string left ringing."""
    k = len(notes)
    parts = []
    for i, nm in enumerate(notes):
        f = i / max(1, k - 1)
        parts.append((cap(harp.note(nm), keep, 0.6), span * f ** curve, v0 + (v1 - v0) * f))
    return mix(parts)


def finish(x, keep, fade, verb=(1.8, 0.28)):
    x = sound.reverb(x, verb[0], verb[1]) if verb else x
    return sound._norm(cap(x, keep, fade))


def build(vcsl, out_dir):
    v = lambda *p: os.path.join(vcsl, *p)  # noqa: E731
    harp = Harp(v("harp"))
    made = {}

    # opening: a mark tree run upwards (two takes), its top end rolled off: a soft shimmer, not a sharp one (the
    # owner's "ระยิบเบาๆ ไม่แหลม"); most of a mark tree is above 5 kHz
    def tree(name, keep, fade):
        return finish(sound.soften(load(v("marktree", name)), -4.0, 9000), keep, fade, (1.4, 0.2))
    made["marktree"] = {
        "kd_marktree_slow_chime": tree("windchimes_slowAsc1.wav", 3.2, 1.2),
        "kd_marktree_run_chime": tree("windchimes_asc1.wav", 3.0, 1.1),
    }

    # title card: a harp glissando up two octaves with a glockenspiel note on top
    def title(key, lo, hi, top):
        ns = scale(key, lo, hi)
        g = glide(harp, ns, 0.62, 0.45, 0.95, 2.6)
        gl = cap(load(v("glock", top)), 2.4, 1.2)
        return finish(mix([(g, 0.0, 1.0), (gl, 0.62, 0.32)]), 3.4, 1.4)
    made["harp_up"] = {
        "kd_harp_up_c_glock": title("C", "C4", "C6", "glock_medium_C6_01.wav"),
        "kd_harp_up_g_glock": title("G", "G3", "G5", "glock_medium_G5_01.wav"),
    }

    # change of place: a short soft glide down
    def down(key, hi, lo):
        ns = scale(key, lo, hi)[::-1][:8]
        return finish(glide(harp, ns, 0.34, 0.75, 0.45, 1.6, curve=1.0), 2.0, 0.9, (1.6, 0.34))
    made["harp_down"] = {
        "kd_harp_down_c_soft": down("C", "A5", "C4"),
        "kd_harp_down_g_soft": down("G", "E5", "G3"),
    }

    # name card: one soft vibraphone note (three takes, the editor takes turns)
    made["vibe"] = {f"kd_vibe_{nm.lower()}_soft": finish(load(v("vibes", f"Vibes_soft_{nm}_v2_rr1_Main.wav")),
                                                         2.6, 1.0, (1.2, 0.18))
                    for nm in ("C5", "E5", "A4")}

    # conflict: a low piano octave, soft
    def low(a, b):
        pa, pb = load(v("piano", f"Upright1_Sus_{a}_vl2_rr1.wav")), load(v("piano", f"Upright1_Sus_{b}_vl2_rr1.wav"))
        return finish(mix([(pa, 0.0, 1.0), (pb, 0.0, 0.7)]), 3.6, 1.6, (1.8, 0.2))
    made["piano_low"] = {"kd_piano_low_c": low("C2", "C3"), "kd_piano_low_g": low("G1", "G2")}

    # cliffhanger: a deep piano note (octave and fifth) with a soft timpani under it
    def dong(notes, timp):
        parts = [(load(v("piano", f"Upright1_Sus_{nm}_vl2_rr1.wav")), 0.0, g) for nm, g in notes]
        parts.append((load(v("timpani", timp)), 0.0, 0.45))
        return finish(mix(parts), 4.8, 2.2, (2.2, 0.24))
    made["piano_dong"] = {
        "kd_piano_dong_c": dong([("C1", 0.8), ("C2", 1.0), ("G2", 0.55)], "Timpani1_Hit_v3_rr3_Sum.wav"),
        "kd_piano_dong_g": dong([("G0", 0.8), ("G1", 1.0), ("C3", 0.45)], "Timpani2_Hit_v3_rr1_Sum.wav"),
    }

    # build into a twist: a suspended cymbal swelling for ~1.5 s, let go just after its peak
    def swell(name, rise):
        x = load(v("cymbal_swell", name))
        e = np.convolve(np.abs(x).mean(axis=1), np.ones(int(0.05 * SR)) / int(0.05 * SR), "same")
        pk = int(np.argmax(e))
        a = max(0, pk - int(rise * SR))
        y = x[a:pk + int(0.4 * SR)].copy()
        f = int(0.12 * SR)
        y[:f] *= np.linspace(0, 1, f, dtype=np.float32)[:, None]
        r = int(0.4 * SR)
        y[-r:] *= np.linspace(1, 0, r, dtype=np.float32)[:, None] ** 2
        return sound._norm(y)
    made["cym_swell"] = {
        "kd_cymbal_swell_a_soft": swell("susCymb1_cresc_1.5s.wav", 1.5),
        "kd_cymbal_swell_b_soft": swell("susCymb1_cresc_2s.wav", 1.5),
    }

    for name, files in made.items():
        d = os.path.join(out_dir, name)
        os.makedirs(d, exist_ok=True)
        for f in glob.glob(os.path.join(d, "kd_*.wav")):
            os.remove(f)
        for stem, x in files.items():
            sound.write_wav(os.path.join(d, stem + ".wav"), x)
            print(f"{name}\\{stem}.wav  {len(x) / SR:.2f} s")
    return made


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
