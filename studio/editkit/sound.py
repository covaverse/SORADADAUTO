"""Sound for the studio editor: synthesized sound effects, music beds, and the final mix.

Speech is never made here: dialogue is always meta.ai's own voice from the clips (owner's rule). What this adds:
  sfx(name, pick)      impact, boom, whoosh, shutter, riser, stinger, heartbeat, gong, ting, pop, boing,
                       scratch, taiko, glitch, sparkle, swoosh, tick, flash: a recorded effect from
                       app/sfx/<name>/ when there is one (pick chooses which), else made here (numpy, 48 kHz)
  music(mood, dur)     the owner's own file from app/music/<mood>/ when there is one, else a bed made here
                       (guzheng pentatonic plucks, string pads, piano arpeggios, taiko, drones...)
  mix(...)             dialogue + music ducked under speech + effects, then two-pass loudnorm to -14 LUFS"""
import glob, hashlib, json, os, random, re, wave

import numpy as np

from .. import APP_DIR, CACHE
from . import ff

SR = 48000
SFX_DIR = os.path.join(CACHE, "sfx")
MUSIC_CACHE = os.path.join(CACHE, "music")
MUSIC_DIR = os.path.join(APP_DIR, "music")
SFX_USER = os.path.join(APP_DIR, "sfx")  # recorded effects: app/sfx/<name>/*.wav|ogg|mp3 (downloaded or the owner's)
SFX_USER_CACHE = os.path.join(CACHE, "sfx_user")
AUDIO_EXT = (".wav", ".ogg", ".mp3", ".flac", ".m4a")
MOODS = ("palace", "power", "romance", "comedy", "horror", "mystery", "lakorn", "tension", "product_fun",
         "product_chill", "product_hype", "product_luxe")


# ---------- small DSP helpers ----------
def _t(dur):
    return np.arange(int(dur * SR)) / SR


def _env(n, a=0.005, d=None, curve=4.0):
    """Attack then exponential-ish decay over n samples."""
    e = np.ones(n, np.float32)
    na = max(1, int(a * SR))
    e[:na] = np.linspace(0, 1, na)
    if d is None:
        d = n / SR - a
    k = np.arange(n - na) / max(1, int(d * SR))
    e[na:] = np.exp(-curve * k)
    return e


def _lp(x, fc):
    """One-pole low-pass (fc in Hz), applied twice for a gentler slope."""
    a = np.exp(-2 * np.pi * fc / SR)
    for _ in range(2):
        y = np.empty_like(x)
        acc = 0.0
        # vectorised via lfilter-like recursion in chunks would need scipy; numpy loop is fine for short sfx
        for i in range(len(x)):
            acc = (1 - a) * x[i] + a * acc
            y[i] = acc
        x = y
    return x


def _lp_fast(x, fc):
    """Low-pass through the FFT (for long signals)."""
    n = len(x)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X *= 1 / np.sqrt(1 + (f / fc) ** 4)
    return np.fft.irfft(X, n).astype(np.float32)


def _hp_fast(x, fc):
    n = len(x)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X *= 1 / np.sqrt(1 + (fc / np.maximum(f, 1e-3)) ** 4)
    return np.fft.irfft(X, n).astype(np.float32)


def _bp_sweep(noise, f0, f1, q=2.0):
    """Noise through a band-pass whose centre glides f0 -> f1 (short-time FFT, 2048/512)."""
    n = len(noise)
    win, hop = 2048, 512
    out = np.zeros(n + win, np.float32)
    w = np.hanning(win).astype(np.float32)
    frames = max(1, (n - win) // hop + 1)
    f = np.fft.rfftfreq(win, 1 / SR)
    for i in range(frames):
        c = f0 * (f1 / f0) ** (i / max(1, frames - 1))
        seg = noise[i * hop:i * hop + win]
        if len(seg) < win:
            seg = np.pad(seg, (0, win - len(seg)))
        X = np.fft.rfft(seg * w)
        bw = c / q
        X *= np.exp(-0.5 * ((f - c) / bw) ** 2)
        out[i * hop:i * hop + win] += np.fft.irfft(X, win).astype(np.float32) * w
    return out[:n] / 1.5


def reverb(x, seconds=1.6, wet=0.25, damp=5000, seed=1):
    """Convolution with a decaying-noise impulse response (stereo out)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    irs = []
    for ch in range(2):
        ir = rng.standard_normal(n).astype(np.float32) * np.exp(-6.9 * t / seconds)
        ir = _lp_fast(ir, damp)
        ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))
        irs.append(ir / (np.sqrt((ir ** 2).sum()) + 1e-9))
    mono = x if x.ndim == 1 else x.mean(axis=1)
    m = len(mono) + n - 1
    L = 1 << int(np.ceil(np.log2(m)))
    Xf = np.fft.rfft(mono, L)
    wetc = [np.fft.irfft(Xf * np.fft.rfft(ir, L), L)[:m].astype(np.float32) for ir in irs]
    dry = np.stack([mono, mono], axis=1) if x.ndim == 1 else x
    out = np.zeros((m, 2), np.float32)
    out[:len(dry)] += dry * (1 - wet * 0.5)
    out[:, 0] += wetc[0] * wet
    out[:, 1] += wetc[1] * wet
    return out


def _norm(x, peak=0.89):
    m = float(np.abs(x).max()) or 1.0
    return (x / m * peak).astype(np.float32)


def _stereo(x, pan=0.0):
    if x.ndim == 2:
        return x
    l, r = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    return np.stack([x * l * 1.414, x * r * 1.414], axis=1).astype(np.float32)


def write_wav(path, x, sr=SR):
    x = np.clip(x, -1, 1)
    if x.ndim == 1:
        x = x[:, None]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    os.replace(tmp, path)
    return path


def read_audio(path, sr=SR, channels=2):
    """Any audio/video file -> float32 [n, channels] at sr (ffmpeg)."""
    import subprocess
    r = subprocess.run([ff.FFMPEG, "-v", "error", "-i", path, "-vn", "-ac", str(channels), "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True, creationflags=ff.FLAGS, timeout=600)
    a = np.frombuffer(r.stdout, np.float32)
    return a[: len(a) // channels * channels].reshape(-1, channels).copy()


# ---------- sound effects ----------
def _ks(freq, dur, decay=0.996, bright=0.5, seed=0):
    """Karplus-Strong plucked string."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    p = max(2, int(SR / freq))
    buf = (rng.random(p) * 2 - 1).astype(np.float32)
    buf = buf * bright + np.roll(buf, 1) * (1 - bright)
    out = np.empty(n, np.float32)
    idx = 0
    for i in range(n):
        out[i] = buf[idx]
        nxt = (idx + 1) % p
        buf[idx] = decay * 0.5 * (buf[idx] + buf[nxt])
        idx = nxt
    return out


def _ks_fast(freq, dur, decay=0.996, seed=0):
    """Karplus-Strong, vectorised per period (fast enough for whole music beds)."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    p = max(2, int(round(SR / freq)))
    reps = n // p + 2
    out = np.empty(reps * p, np.float32)
    buf = (rng.random(p) * 2 - 1).astype(np.float32)
    buf -= buf.mean()
    for r in range(reps):
        out[r * p:(r + 1) * p] = buf
        buf = decay * 0.5 * (buf + np.roll(buf, -1))
    return out[:n]


def _impact():
    t = _t(0.9)
    f = 110 * np.exp(-t * 6) + 42
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), 0.002, 0.5, 5)
    rng = np.random.default_rng(3)
    noise = _lp_fast(rng.standard_normal(len(t)).astype(np.float32), 2500) * _env(len(t), 0.001, 0.08, 6)
    click = np.zeros(len(t), np.float32)
    click[:60] = np.hanning(120)[60:] * 0.8
    return reverb(_norm(body * 0.9 + noise * 0.5 + click), 1.0, 0.18)


def _boom():
    t = _t(2.2)
    f = 70 * np.exp(-t * 2.5) + 28
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), 0.004, 1.6, 3.5)
    rng = np.random.default_rng(5)
    rumble = _lp_fast(rng.standard_normal(len(t)).astype(np.float32), 180) * _env(len(t), 0.01, 1.8, 3)
    return reverb(_norm(sub + rumble * 0.6), 2.2, 0.3)


def _whoosh(dur=0.55, up=True):
    rng = np.random.default_rng(7 if up else 8)
    n = rng.standard_normal(int(dur * SR)).astype(np.float32)
    x = _bp_sweep(n, 350, 4200, 1.6) if up else _bp_sweep(n, 4200, 300, 1.6)
    t = np.linspace(0, 1, len(x))
    env = np.sin(np.pi * t ** 0.8) ** 2
    st = np.stack([x * env * (1 - t * 0.6), x * env * (0.4 + t * 0.6)], axis=1)
    return _norm(st, 0.8)


def _shutter():
    rng = np.random.default_rng(11)
    out = np.zeros(int(0.35 * SR), np.float32)
    for at, g in ((0.0, 1.0), (0.075, 0.7)):
        i = int(at * SR)
        b = _hp_fast(rng.standard_normal(int(0.012 * SR)).astype(np.float32), 2500) * np.exp(-np.arange(int(0.012 * SR)) / 90)
        out[i:i + len(b)] += b * g
        t = _t(0.06)
        out[i:i + len(t)] += np.sin(2 * np.pi * 2200 * t) * np.exp(-t * 90) * 0.35 * g
    return reverb(_norm(out, 0.85), 0.5, 0.12)


def _riser(dur=1.6):
    t = _t(dur)
    f = 180 * (12 ** (t / dur))
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.35 + np.sin(2 * np.pi * np.cumsum(f * 1.5) / SR) * 0.2
    rng = np.random.default_rng(13)
    nz = _bp_sweep(rng.standard_normal(len(t)).astype(np.float32), 300, 6000, 1.2)
    env = (t / dur) ** 2.2
    return reverb(_norm((tone + nz) * env), 1.2, 0.2)


def _stinger():
    t = _t(2.6)
    out = np.zeros(len(t), np.float32)
    for f, g in ((65.4, 1.0), (69.3, 0.7), (92.5, 0.6), (130.8, 0.5), (185.0, 0.45), (277.2, 0.3)):
        ph = 2 * np.pi * f * t
        saw = sum(np.sin(ph * k) / k for k in range(1, 9))
        out += saw * g
    out = _lp_fast(out, 2400) * _env(len(t), 0.003, 2.0, 3.2)
    return reverb(_norm(out), 2.4, 0.35)


def _heartbeat():
    out = np.zeros(int(1.0 * SR), np.float32)
    for at, g in ((0.0, 1.0), (0.24, 0.75)):
        t = _t(0.18)
        b = np.sin(2 * np.pi * (58 - 20 * t) * t) * np.exp(-t * 28) * g
        out[int(at * SR):int(at * SR) + len(t)] += b
    return reverb(_norm(_lp_fast(out, 300)), 0.8, 0.15)


def _gong():
    t = _t(5.0)
    out = np.zeros(len(t), np.float32)
    f = 98.0
    for r, g, d in ((1.0, 1.0, 2.4), (1.483, 0.6, 2.0), (1.932, 0.5, 1.6), (2.546, 0.4, 1.2), (3.12, 0.3, 0.9),
                    (4.07, 0.2, 0.7)):
        out += np.sin(2 * np.pi * f * r * t + 0.3 * np.sin(2 * np.pi * 0.7 * t)) * g * np.exp(-t / d)
    rng = np.random.default_rng(17)
    strike = _lp_fast(rng.standard_normal(len(t)).astype(np.float32), 1800) * np.exp(-t * 40) * 0.4
    att = np.minimum(1, t / 0.02)
    return reverb(_norm((out + strike) * att), 3.0, 0.3)


def _ting():
    t = _t(1.6)
    out = sum(np.sin(2 * np.pi * 1568 * r * t) * g * np.exp(-t * k) for r, g, k in
              ((1, 1, 3.5), (2.76, 0.35, 6), (5.4, 0.15, 9)))
    return reverb(_norm(out * np.minimum(1, t / 0.002)), 1.4, 0.25)


def _pop():
    t = _t(0.09)
    f = 520 + 900 * t / 0.09
    return _stereo(_norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.sin(np.pi * t / 0.09) ** 0.5, 0.7))


def _boing():
    t = _t(0.7)
    f = 220 + 160 * np.sin(2 * np.pi * 7 * t) * np.exp(-t * 4) + 120 * t
    return _stereo(_norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), 0.003, 0.65, 3.5), 0.75))


def _scratch():
    rng = np.random.default_rng(19)
    t = _t(0.55)
    rate = 1 + 0.9 * np.sin(2 * np.pi * 5.5 * t) ** 3
    nz = rng.standard_normal(len(t)).astype(np.float32)
    x = _bp_sweep(nz, 900, 2500, 3) * rate
    return _stereo(_norm(x * np.minimum(1, (0.55 - t) / 0.05), 0.7))


def _taiko():
    t = _t(1.4)
    f = 95 * np.exp(-t * 7) + 55
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(len(t), 0.002, 1.1, 4.5)
    rng = np.random.default_rng(23)
    skin = _lp_fast(rng.standard_normal(len(t)).astype(np.float32), 900) * _env(len(t), 0.001, 0.12, 8) * 0.6
    return reverb(_norm(body + skin), 1.6, 0.28)


def _glitch():
    rng = np.random.default_rng(29)
    out = np.zeros(int(0.5 * SR), np.float32)
    pos = 0
    while pos < len(out) - 2000:
        L = int(rng.integers(600, 3500))
        b = np.round(rng.standard_normal(L) * 3) / 3
        out[pos:pos + L] = b * rng.uniform(0.3, 1.0)
        pos += L + int(rng.integers(200, 2500))
    return _stereo(_norm(_hp_fast(out, 400), 0.6))


def _sparkle():
    out = np.zeros(int(1.8 * SR), np.float32)
    notes = [2093, 2637, 3136, 3951, 4186]
    for k, f in enumerate(notes):
        t = _t(1.2)
        b = np.sin(2 * np.pi * f * t) * np.exp(-t * 5) * 0.6
        i = int(k * 0.07 * SR)
        out[i:i + len(t)] += b
    return reverb(_norm(out), 1.6, 0.35)


def _tick():
    t = _t(0.05)
    return _stereo(_norm(np.sin(2 * np.pi * 3200 * t) * np.exp(-t * 160), 0.6))


def _flash():
    """Bright camera-flash zap for white flashes."""
    rng = np.random.default_rng(31)
    t = _t(0.6)
    x = _hp_fast(rng.standard_normal(len(t)).astype(np.float32), 3000) * np.exp(-t * 9)
    tone = np.sin(2 * np.pi * (3000 - 1800 * t) * t) * np.exp(-t * 12) * 0.4
    return reverb(_norm(x * 0.6 + tone), 1.0, 0.2)


SFX = {"impact": _impact, "boom": _boom, "whoosh": _whoosh, "whoosh_down": lambda: _whoosh(0.5, False),
       "swoosh": lambda: _whoosh(0.32), "shutter": _shutter, "riser": _riser, "stinger": _stinger,
       "heartbeat": _heartbeat, "gong": _gong, "ting": _ting, "pop": _pop, "boing": _boing, "scratch": _scratch,
       "taiko": _taiko, "glitch": _glitch, "sparkle": _sparkle, "tick": _tick, "flash": _flash}
# effects that exist only as recordings (app/sfx/<name>/, foley and action); without one the nearest made effect plays
ALIAS = {"sword": "whoosh", "kungfu": "impact", "door": "impact", "paper": "swoosh", "cloth": "swoosh", "cup": "ting",
         "thunder": "boom", "comedy": "boing",
         # the Korean look's score sounds (tools/build_kdrama_sfx.py, from the VCSL samples): what a K-drama's own
         # score plays where a trailer would whoosh (the owner, 9 Dec 2026: "แบบซีรีย์เขาใช้กัน")
         "marktree": "sparkle", "harp_up": "sparkle", "harp_down": "swoosh", "vibe": "ting",
         "piano_low": "heartbeat", "piano_dong": "stinger", "cym_swell": "riser"}
NAMES = set(SFX) | set(ALIAS)
# how loud a recording with no made twin is shaped (RMS of its loudest 300 ms, dBFS): foley sits under the hits
LOUD = {"paper": -25.0, "cloth": -27.0, "cup": -23.0, "door": -19.0, "sword": -16.0, "kungfu": -15.0,
        "thunder": -15.0, "comedy": -16.0,
        "marktree": -14.0, "harp_up": -14.0, "harp_down": -16.0, "vibe": -16.0, "piano_low": -16.0,
        "piano_dong": -16.0, "cym_swell": -16.0}


def made_sfx(name):
    """[n,2] float32 of an effect made here (made once, cached as wav)."""
    path = os.path.join(SFX_DIR, f"{name}.wav")
    if not os.path.exists(path):
        if name not in SFX:
            raise KeyError(name)
        write_wav(path, _stereo(SFX[name]()))
    return read_audio(path)


# ---------- recorded effects (app/sfx/<name>/) ----------
USER_SFX_VERSION = 4
TAIL = {"riser"}  # a long build-up keeps its end (the climax); everything else keeps its start
DRIVE = {"pop", "tick", "impact", "boom", "shutter"}  # short hits: gentle saturation rather than a quiet effect
MAX_STRETCH, MIN_LEN, MAX_LEAD = 1.6, 2.0, 0.6  # a recorded whoosh needs more room than a made one


def sfx_files(name):
    """The recorded files for an effect, in a fixed order; [] for none or a name that is not a plain word."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", name or ""):
        return []
    d = os.path.join(SFX_USER, name)
    if not os.path.isdir(d):
        return []
    return sorted(os.path.join(d, f) for f in os.listdir(d)
                  if f.lower().endswith(AUDIO_EXT) and not f.startswith(".") and os.path.isfile(os.path.join(d, f)))


def _env20(x):
    """RMS envelope of the mono mix in 20 ms hops."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    hop = int(0.02 * SR)
    k = len(m) // hop
    if k == 0:
        return np.array([float(np.sqrt((m.astype(np.float64) ** 2).mean())) if len(m) else 0.0])
    return np.sqrt((m[:k * hop].astype(np.float64).reshape(k, hop) ** 2).mean(axis=1))


def _loud(x):
    """How hard an effect hits: the RMS of its loudest 300 ms, so a long quiet tail does not count."""
    e = _env20(x) ** 2
    w = 15
    if len(e) <= w:  # shorter than the window: the silence after it counts, as the ear hears a short pop
        return float(np.sqrt(e.sum() / w))
    c = np.concatenate([[0.0], np.cumsum(e)])
    return float(np.sqrt(((c[w:] - c[:-w]) / w).max()))


def highpass(x, fc):
    """The low end below fc rolled off (12 dB/octave, zero phase), for mono or [n,2] audio of any length; padded so
    nothing wraps round from the end to the start."""
    if len(x) < 2:
        return x
    pad = int(0.2 * SR)
    y = np.pad(x, ((pad, pad), (0, 0)) if x.ndim == 2 else (pad, pad))
    X = np.fft.rfft(y, axis=0)
    h = 1 / np.sqrt(1 + (fc / np.maximum(np.fft.rfftfreq(len(y), 1 / SR), 1e-3)) ** 4)
    X *= h[:, None] if y.ndim == 2 else h
    return np.fft.irfft(X, len(y), axis=0)[pad:pad + len(x)].astype(np.float32)


PHONE_HZ = 150.0  # Reels are mostly heard on phone speakers, which play little below this
VOICE_HZ = 200.0  # below this a clip's sound is rumble (traffic, wind, room hum), not someone talking: meta.ai's
#                   opening shot of ร่มคันเดียวของประธาน ep 1 is 79% below 150 Hz and as loud as its lines


def _heard(x):
    """How hard an effect hits where it is heard: _loud of what is left above PHONE_HZ, so a sub-bass rumble that a
    phone cannot play does not count as loud."""
    return _loud(highpass(x, PHONE_HZ))


PHONE_FLOOR = 0.4  # a recorded effect is never quieter on a phone than this share of its made twin's full level


def _target(name, ref):
    """How loud (by _heard) a recorded effect is made: as loud as its made twin where a phone hears it, but never
    below PHONE_FLOOR of the twin's full level, since a made low hit is near silent on a phone (the made taiko keeps
    4% of its energy above 150 Hz); with no made twin, the slot's natural level (LOUD)."""
    if ref is None:
        return db(LOUD.get(name, -16.0))
    return max(_heard(ref), PHONE_FLOOR * _loud(ref))


def _peak_t(x):
    """When an effect is at its loudest (seconds from its start)."""
    return float(np.argmax(_env20(x))) * 0.02


def _fit(name, x, ref):
    """A recorded effect shaped like the made one it replaces: no lead silence, not much longer, as loud where it is
    heard (above the phone's bass limit), and nothing below 35 Hz, which no speaker plays but every peak pays for."""
    on = np.flatnonzero(np.abs(x).max(axis=1) > 0.003)
    if len(on) == 0:
        raise ValueError("silent file")
    x = highpass(x[max(0, on[0] - int(0.005 * SR)):], 35.0)
    cap = int(max(MAX_STRETCH * len(ref), MIN_LEN * SR)) if ref is not None else int(8 * SR)
    if len(x) > cap:
        if name in TAIL:
            x = x[-cap:].copy()
            f = int(0.08 * SR)
            x[:f] *= np.linspace(0, 1, f, dtype=np.float32)[:, None]
        else:
            x = x[:cap].copy()
            f = min(int(0.25 * SR), cap // 3)
            x[-f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None]
    target = _target(name, ref)
    g = target / max(_heard(x), 1e-6)
    pk = float(np.abs(x).max()) * g
    if pk > 0.98 and name in DRIVE:
        # a recorded hit is mostly transient: at the same peak it carries far less energy than a made one,
        # so round its peaks off (tanh) until it is about as loud, at most drive 3. The harmonics this adds
        # are also what lets a phone hear a deep hit at all.
        u = x / float(np.abs(x).max())
        for k in (1.5, 2.0, 2.5, 3.0):
            y = np.tanh(k * u) / np.tanh(k) * 0.98
            if _heard(y) >= target:
                break
        return (y * min(1.0, target / max(_heard(y), 1e-6))).astype(np.float32)
    if pk > 0.98:
        g *= 0.98 / pk
    return (x * g).astype(np.float32)


# ---- a look's sound tone, from what a recorded file's name says it is (the Sonniss/Kenney names are descriptive).
# On 9 Dec the romance series ร่มคันเดียวของประธาน got thunder under its café scene, power whooshes on its scene
# changes and a horror sting on its cliffhanger: the owner heard "a scary sound". ----
_HORROR = ("horror", "horrific", "scary", "creep", "terror", "scream", "ghost", "haunt", "eerie", "demon")
_HEAVY_IN = ("thunder", "lightning", "explo", "impact", "rumble", "distort", "crash", "smash",
             "creak")  # every door in app/sfx creaks: a soft look gets the made thump instead
_HEAVY_WORD = ("hit", "hard", "power", "boom", "slam", "bang", "punch")  # word starts: "white" is not a hit
_GENTLE = ("soft", "airy", "smooth", "breath", "gentle", "light", "tiny", "chime", "bell", "piano", "glock",
           "triangle", "string")


def sound_kind(path):
    """'horror', 'heavy', 'gentle' or '' for a recorded file, from its name."""
    n = os.path.splitext(os.path.basename(path))[0].lower()
    words = [w for w in re.split(r"[^a-z]+", n) if w]
    if any(k in n for k in _HORROR):
        return "horror"
    if any(k in n for k in _HEAVY_IN) or any(w.startswith(k) for w in words for k in _HEAVY_WORD):
        return "heavy"
    if any(k in n for k in _GENTLE):
        return "gentle"
    return ""


def tone_files(files, tone=None, gentle_first=True):
    """The files a look's tone may play. None (no tone: product clips, old cut lists) and "horror": all of them;
    "drama" (the drama default): all but the horror ones; "soft" (romance): neither horror nor heavy ones
    (thunder, hard hits, power whooshes), and of an effect only its gentle files when it has some (airy whooshes,
    reverse piano and bells, chimes, strings). [] means the made effect plays instead."""
    if not tone or tone == "horror":
        return list(files)
    keep = [f for f in files if sound_kind(f) != "horror"]
    if tone == "soft":
        keep = [f for f in keep if sound_kind(f) != "heavy"]
        if gentle_first:
            keep = [f for f in keep if sound_kind(f) == "gentle"] or keep
    return keep


def user_sfx_path(name, pick=0, tone=None):
    """The prepared wav (48 kHz stereo, shaped by _fit) of one recorded effect the tone allows, or None."""
    files = tone_files(sfx_files(name), tone)
    if not files:
        return None
    src = files[int(pick or 0) % len(files)]
    st = os.stat(src)
    key = hashlib.sha1(f"{os.path.abspath(src)}|{st.st_size}|{int(st.st_mtime)}|{USER_SFX_VERSION}".encode()).hexdigest()[:16]
    out = os.path.join(SFX_USER_CACHE, f"{name}-{key}.wav")
    if not os.path.exists(out):
        x = read_audio(src)
        if len(x) < int(0.02 * SR):
            raise ValueError(f"unreadable sound: {os.path.basename(src)}")
        write_wav(out, _fit(name, x, made_sfx(name) if name in SFX else None))
    return out


def sfx(name, pick=0, tone=None):
    """[n,2] float32 of a named effect: a recorded one from app/sfx/<name>/ that the look's tone allows (pick
    chooses which, so the same effect does not repeat note for note), else the one made here."""
    try:
        p = user_sfx_path(name, pick, tone)
        if p:
            return read_audio(p)
    except Exception:
        pass  # a broken file must never stop a render: fall back to the made effect
    return standin(name)


def standin(name):
    """The effect made here that plays for a name with no recorded file: its own, or for a foley name (cloth,
    paper...) the made one it borrows, as quiet as the real sound would be."""
    if name in ALIAS and name not in SFX:
        x = made_sfx(ALIAS[name])
        return (x * min(1.0, db(LOUD.get(name, -16.0)) / max(_heard(x), 1e-6))).astype(np.float32)
    return made_sfx(name)


def sfx_lead(name, clip):
    """How much earlier to start a recorded effect so its loudest moment lands where the made one's does
    (a whoosh that swells for a second must still peak on the cut)."""
    if name not in SFX or not sfx_files(name):
        return 0.0
    return round(min(MAX_LEAD, max(0.0, _peak_t(clip) - _peak_t(made_sfx(name)))), 3)


def sfx_event(e):
    """(clip, start) for one cutlist effect {name, at}: the pick follows the effect's time, so a re-render
    chooses the same file and the QA copy of the mix matches the real one."""
    pick = int(round(float(e["at"]) * 1000))
    clip = sfx(e["name"], pick, e.get("tone"))
    return clip, float(e["at"]) - sfx_lead(e["name"], clip)


# ---------- music beds ----------
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}


def hz(name):
    m = re.match(r"([A-G]#?)(-?\d)", name)
    return 440.0 * 2 ** ((NOTE[m.group(1)] + 12 * (int(m.group(2)) + 1) - 69) / 12)


def _pad(freqs, dur, bright=0.3, seed=0):
    """Soft string/synth pad: detuned saws through a low-pass, slow swell."""
    t = _t(dur)
    rng = np.random.default_rng(seed)
    out = np.zeros(len(t), np.float32)
    for f in freqs:
        for det in (-0.12, 0.0, 0.11):
            fr = f * 2 ** (det / 12)
            ph = 2 * np.pi * fr * t + rng.random() * 6.28
            out += sum(np.sin(ph * k) / k for k in range(1, 6)) * 0.25
    out = _lp_fast(out, 600 + 2400 * bright)
    sw = np.minimum(1, t / (dur * 0.35)) * np.minimum(1, (dur - t) / (dur * 0.3))
    return out * sw


def _piano(f, dur=2.5):
    t = _t(dur)
    x = sum(np.sin(2 * np.pi * f * k * t) * (0.6 ** (k - 1)) * np.exp(-t * (1.2 + k * 0.8)) for k in range(1, 7))
    return x * np.minimum(1, t / 0.004)


def _place(out, x, at):
    i = int(at * SR)
    if i >= len(out):
        return
    x = x[: len(out) - i]
    out[i:i + len(x)] += x


def _bed(mood, dur, seed=1):
    """A mono-ish bed (returned stereo) of length dur for a mood."""
    rng = random.Random(seed)
    n = int(dur * SR)
    out = np.zeros(n, np.float32)
    if mood in ("palace",):  # guzheng over a drone, taiko every few bars, D major pentatonic
        scale = ["D4", "E4", "F#4", "A4", "B4", "D5", "E5", "F#5", "A5"]
        bpm = 72
        beat = 60 / bpm
        _place(out, _pad([hz("D2"), hz("A2"), hz("D3")], dur, 0.15, seed) * 0.5, 0)
        t = 0.5
        while t < dur - 1:
            phrase = rng.choice([[0, 2, 3, 4], [5, 4, 3, 2], [3, 4, 5, 7], [7, 6, 5, 3], [2, 3, 2, 0]])
            for k, idx in enumerate(phrase):
                f = hz(scale[idx])
                pl = _ks_fast(f, 2.2, 0.9965, seed=int(t * 100) + k) * np.exp(-_t(2.2) * 1.3)
                _place(out, pl * 0.55, t)
                if rng.random() < 0.35:  # tremolo-like repeat
                    _place(out, pl * 0.3, t + beat / 4)
                t += beat / 2 if rng.random() < 0.6 else beat
            t += beat * rng.choice([1, 1.5, 2])
        for bar in np.arange(0, dur - 1, beat * 8):
            _place(out, _taiko()[:, 0] * 0.35, bar + beat * 0.0)
    elif mood in ("power",):
        bpm = 96
        beat = 60 / bpm
        root = hz("D2")
        for b in np.arange(0, dur, beat / 2):
            k = int(b / (beat / 2)) % 8
            f = root * (1.0 if k < 6 else 1.189)
            tt = _t(beat / 2)
            saw = sum(np.sin(2 * np.pi * f * j * tt) / j for j in range(1, 10))
            _place(out, _lp_fast(saw.astype(np.float32), 900) * np.exp(-tt * 6) * 0.5, b)
        for bar in np.arange(0, dur, beat * 4):
            _place(out, _taiko()[:, 0] * 0.6, bar)
            _place(out, _taiko()[:, 0] * 0.35, bar + beat * 2.5)
        _place(out, _pad([hz("D3"), hz("A3"), hz("F3")], dur, 0.25, seed) * 0.35, 0)
    elif mood in ("romance", "product_chill"):
        prog = [["C4", "E4", "G4"], ["G3", "B3", "D4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"]]
        bpm = 70
        beat = 60 / bpm
        t, i = 0.2, 0
        while t < dur:
            ch = prog[i % 4]
            _place(out, _pad([hz(n) for n in ch], beat * 4.2, 0.2, i) * 0.25, t)
            for k, nn in enumerate(ch + [ch[1]]):
                f = hz(nn) * 2
                _place(out, _piano(f, 2.5) * 0.28, t + k * beat)
            t += beat * 4
            i += 1
    elif mood in ("comedy", "product_fun"):
        bpm = 118
        beat = 60 / bpm
        scale = ["C5", "D5", "E5", "G5", "A5", "C6"]
        bass = ["C3", "G2", "A2", "F2"]
        t, i = 0.0, 0
        while t < dur:
            bf = hz(bass[(i // 8) % 4])
            if i % 2 == 0:
                _place(out, _ks_fast(bf, 0.4, 0.99, seed=i) * np.exp(-_t(0.4) * 9) * 0.7, t)
            if rng.random() < 0.7:
                f = hz(rng.choice(scale))
                _place(out, _ks_fast(f, 0.3, 0.985, seed=1000 + i) * np.exp(-_t(0.3) * 14) * 0.45, t)
            if i % 4 == 2:
                _place(out, _tick()[:, 0] * 0.25, t)
            t += beat / 2
            i += 1
    elif mood in ("horror",):
        t = _t(dur)
        drone = np.sin(2 * np.pi * 41.2 * t) * 0.5 + np.sin(2 * np.pi * 43.1 * t) * 0.4
        rng2 = np.random.default_rng(seed)
        air = _lp_fast(rng2.standard_normal(n).astype(np.float32), 400) * 0.25
        out += (drone + air) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.05 * t))
        for at in np.arange(4, dur - 3, 9):
            _place(out, _pad([hz("F#5"), hz("G5"), hz("C6")], 4.0, 0.6, int(at)) * 0.18, at)
        for at in np.arange(2, dur - 1, 6.5):
            _place(out, _heartbeat()[:, 0] * 0.5, at)
    elif mood in ("mystery", "tension"):
        bpm = 84
        beat = 60 / bpm
        arp = ["A3", "C4", "E4", "B3"]
        t, i = 0.0, 0
        while t < dur:
            f = hz(arp[i % 4])
            tt = _t(beat / 2)
            x = np.sign(np.sin(2 * np.pi * f * tt)) * np.exp(-tt * 10) * 0.12
            _place(out, _lp_fast(x.astype(np.float32), 1500), t)
            if i % 2 == 0:
                _place(out, _tick()[:, 0] * 0.2, t)
            t += beat / 2
            i += 1
        _place(out, _pad([hz("A2"), hz("E3")], dur, 0.1, seed) * 0.4, 0)
    elif mood in ("lakorn",):
        prog = [["A3", "C4", "E4"], ["F3", "A3", "C4"], ["C3", "E3", "G3"], ["G3", "B3", "D4"]]
        beat = 60 / 64
        t, i = 0.0, 0
        while t < dur:
            _place(out, _pad([hz(n) for n in prog[i % 4]] + [hz(prog[i % 4][0]) / 2], beat * 4.4, 0.35, i) * 0.4, t)
            t += beat * 4
            i += 1
    elif mood in ("product_hype",):
        bpm = 124
        beat = 60 / bpm
        for b in np.arange(0, dur, beat):
            _place(out, _impact()[:, 0][: int(0.3 * SR)] * 0.5, b)
            _place(out, _tick()[:, 0] * 0.35, b + beat / 2)
        _place(out, _pad([hz("E3"), hz("B3"), hz("G#3")], dur, 0.5, seed) * 0.3, 0)
    else:  # product_luxe and anything unknown: slow warm pad + sparse piano
        _place(out, _pad([hz("D3"), hz("F#3"), hz("A3"), hz("C#4")], dur, 0.25, seed) * 0.4, 0)
        for at in np.arange(0.5, dur - 2, 3.0):
            _place(out, _piano(hz(random.Random(int(at)).choice(["F#5", "A5", "C#6", "E5"])), 3) * 0.2, at)
    x = reverb(_norm(out, 0.7), 2.0, 0.22, seed=seed)[:n]
    fade = int(0.8 * SR)
    x[:fade] *= np.linspace(0, 1, fade)[:, None]
    x[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return x


def own_music(mood):
    """The owner's music files for a mood (app/music/<mood>/*), if any."""
    d = os.path.join(MUSIC_DIR, mood)
    return sorted(p for p in glob.glob(os.path.join(d, "*")) if p.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac")))


def music(mood, dur, seed=1):
    """[n,2] music for dur seconds: the owner's file for that mood (looped/trimmed, faded) or a made bed."""
    files = own_music(mood)
    n = int(dur * SR)
    if files:
        src = files[seed % len(files)]
        a = read_audio(src)
        if len(a) < n:
            reps = n // max(1, len(a)) + 1
            a = np.concatenate([a] * reps)
        a = a[:n].copy()
        fade = int(1.2 * SR)
        a[-fade:] *= np.linspace(1, 0, fade)[:, None]
        a[: int(0.3 * SR)] *= np.linspace(0, 1, int(0.3 * SR))[:, None]
        return a, os.path.basename(src)
    from . import kit  # real instruments (app/music_kit/), when installed
    kv = kit.version()
    key = hashlib.sha1(f"{mood}:{seed}:{int(dur)}:v2{'' if kv == 'made' else ':' + kv + ':b2'}".encode()).hexdigest()[:12]
    path = os.path.join(MUSIC_CACHE, f"{mood}_{key}.wav")
    if not os.path.exists(path):
        x = kit.bed(mood, int(dur) + 1, seed) if kv != "made" else None
        write_wav(path, x if x is not None else _bed(mood, int(dur) + 1, seed))
    return read_audio(path)[:n], None


# ---------- ambience: a recorded bed for the place (app/ambience/<bed>/) ----------
AMB_DIR = os.path.join(APP_DIR, "ambience")
# beds are installed at -23 LUFS; this is where each one sits in the mix before the look's own gain (dB)
AMB_LEVEL = {"room": -21.0, "palace_day": -13.0, "windbell": -15.0, "night": -14.0, "night_rain": -13.0,
             "rain": -11.0, "wind": -14.0, "fire": -14.0, "stream": -14.0, "bamboo_wind": -13.0,
             "temple_th": -15.0, "jungle_th": -14.0, "eerie": -11.0, "mystic": -14.0, "tension": -14.0}


def ambience_files(bed):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", bed or ""):
        return []
    d = os.path.join(AMB_DIR, bed)
    if not os.path.isdir(d):
        return []
    return sorted(os.path.join(d, f) for f in os.listdir(d)
                  if f.lower().endswith(AUDIO_EXT) and not f.startswith(".") and os.path.isfile(os.path.join(d, f)))


def ambience(bed, dur, seed=0, tone=None):
    """[n,2] of a place's bed for dur seconds (the file is loop-ready: its end runs into its start), starting at a
    point chosen by seed so two scenes in the same place do not open on the same bird; None without a file. A soft
    look never gets a bed with thunder in it (tone_files)."""
    files = tone_files(ambience_files(bed), tone, gentle_first=False)
    if not files:
        return None
    a = read_audio(files[seed % len(files)])
    if len(a) < SR:
        return None
    n = int(dur * SR)
    off = (seed * 7919 * SR // 10) % len(a)
    reps = (off + n) // len(a) + 1
    return np.concatenate([a] * reps)[off:off + n].copy()


def muffle(x, fc=2500.0):
    """A bed heard from indoors (through lattice windows, a door, a wall): the highs rolled off above fc
    (12 dB/octave)."""
    X = np.fft.rfft(x, axis=0)
    h = 1 / np.sqrt(1 + (np.fft.rfftfreq(len(x), 1 / SR) / fc) ** 4)
    X *= h[:, None] if x.ndim == 2 else h
    return np.fft.irfft(X, len(x), axis=0).astype(np.float32)


# ---------- mix ----------
def db(x):
    return 10 ** (x / 20.0)


def duck_curve(dialog, depth_db=-9.0, attack=0.08, release=0.45, thr=0.02, hold=0.0, lead=0.0):
    """Per-sample gain for the music: depth_db while someone speaks, 0 dB otherwise (smoothed). hold: gaps in the
    speech shorter than this many seconds count as speech (no swell between words); lead: the dip starts this long
    before a line (the whole track is known, so the first syllable is never under the music)."""
    mono = np.abs(dialog).mean(axis=1) if dialog.ndim == 2 else np.abs(dialog)
    hop = int(0.02 * SR)
    m = len(mono) // hop
    env = mono[: m * hop].reshape(m, hop).max(axis=1)
    speak = (env > thr * max(1e-4, float(np.percentile(env, 99)))).astype(np.float32)
    return duck_gain(speak, len(mono), depth_db, attack, release, hold, lead)


def duck_gain(speak, n, depth_db, attack=0.08, release=0.45, hold=0.0, lead=0.0):
    """Per-sample gain (n samples) from a speech mask of 20 ms frames: depth_db where someone speaks, smoothed with
    these attack and release times (s); gaps under `hold` s filled and each line dipped for `lead` s early."""
    hop = int(0.02 * SR)
    m = len(speak)
    if hold > 0 or lead > 0:
        speak = _held(speak, int(round(hold / 0.02)), int(round(lead / 0.02)))
    g = np.ones(m, np.float32)
    target = np.where(speak > 0, db(depth_db), 1.0)
    a_c, r_c = np.exp(-0.02 / attack), np.exp(-0.02 / release)
    cur = 1.0
    for i in range(m):
        c = a_c if target[i] < cur else r_c
        cur = c * cur + (1 - c) * target[i]
        g[i] = cur
    return np.repeat(g, hop)[:n] if m else np.ones(n, np.float32)


def speech_frames(dialog, floor, win=0.05, min_run=0.1):
    """1 for each 20 ms frame where the dialogue is louder than `floor` LUFS (K-weighted, over `win` s around the
    frame) for at least `min_run` s on end, else 0. Against the clip's own speech level, the room tone of a generated
    shot (about 15 LU under its voices, with short spikes) is not taken for speech, as a peak threshold takes it."""
    hop, w = int(0.02 * SR), max(1, int(win * SR))
    p = kweight(dialog).astype(np.float64) ** 2
    p = p.sum(axis=1) if p.ndim == 2 else p
    m = len(p) // hop
    c = np.concatenate([[0.0], np.cumsum(p)])
    a = np.clip(np.arange(m) * hop + hop // 2 - w // 2, 0, len(p))
    b = np.clip(a + w, 0, len(p))
    lv = -0.691 + 10 * np.log10((c[b] - c[a]) / np.maximum(b - a, 1) + 1e-12)
    on = lv > floor
    k = int(round(min_run / 0.02))
    if k > 1 and on.any():
        edge = np.diff(np.concatenate([[0], on.astype(np.int8), [0]]))
        for a0, b0 in zip(np.flatnonzero(edge == 1), np.flatnonzero(edge == -1)):
            if b0 - a0 < k:
                on[a0:b0] = False
    return on.astype(np.float32)


def _held(on, gap, lead):
    """A 0/1 frame mask with its off-runs shorter than `gap` frames between two on-runs filled, then every on-run
    started `lead` frames early."""
    on = on.astype(bool).copy()
    idx = np.flatnonzero(on)
    if len(idx) and gap > 0:
        holes = np.flatnonzero(np.diff(idx) > 1)
        for k in holes:
            a, b = idx[k] + 1, idx[k + 1]
            if b - a < gap:
                on[a:b] = True
    if lead > 0 and on.any():
        starts = np.flatnonzero(on[1:] & ~on[:-1]) + 1
        for a in starts:
            on[max(0, a - lead):a] = True
    return on.astype(np.float32)


def place(track, clip, at, gain_db=0.0):
    i = int(round(at * SR))
    if i < 0:
        clip = clip[-i:]
        i = 0
    if i >= len(track):
        return
    clip = clip[: len(track) - i]
    track[i:i + len(clip)] += clip * db(gain_db)


# ---------- loud and bright as the ear hears it (ITU-R BS.1770: K-weighting, momentary 400 ms loudness) ----------
# On 9 Dec the owner found the opening of ร่มคันเดียวของประธาน "แสบหู": a chime at the hook carried the -8 dB its look
# had set for an impact, and its 2-8 kHz band (where the ear is most sensitive) stood 10-15 dB over the words'. An
# effect's level by RMS (_heard) does not see that, so a look with audio.fx_ear measures every effect against the
# clip's own speech and keeps it under the ceilings below (tame).
_K1 = ((1.53512485958697, -2.69169618940638, 1.19839281085285), (1.0, -1.69065929318241, 0.73248077421585))
_K2 = ((1.0, -2.0, 1.0), (1.0, -1.99004745483398, 0.99007225036621))


def _biquad_mag(ba, f):
    (b0, b1, b2), (a0, a1, a2) = ba
    z = np.exp(-2j * np.pi * f / SR)
    return np.abs((b0 + b1 * z + b2 * z * z) / (a0 + a1 * z + a2 * z * z))


def _spectral(x, shape):
    """x ([n] or [n,2]) through a zero-phase filter whose gain at each frequency is shape(f); padded so nothing
    wraps round from the end to the start."""
    if len(x) < 2:
        return np.asarray(x, np.float32)
    pad = int(0.1 * SR)
    y = np.pad(x, ((pad, pad), (0, 0)) if x.ndim == 2 else (pad, pad))
    X = np.fft.rfft(y, axis=0)
    h = shape(np.fft.rfftfreq(len(y), 1 / SR))
    X *= h[:, None] if y.ndim == 2 else h
    return np.fft.irfft(X, len(y), axis=0)[pad:pad + len(x)].astype(np.float32)


def kweight(x):
    """x as BS.1770 weighs it: low end rolled off, +4 dB above ~1.5 kHz."""
    return _spectral(x, lambda f: _biquad_mag(_K1, f) * _biquad_mag(_K2, f))


def band(x, lo, hi):
    """What x has between lo and hi Hz (a measuring band; sharp edges)."""
    return _spectral(x, lambda f: ((f >= lo) & (f <= hi)).astype(np.float64))


def momentary(x, kw=True):
    """Loudness every 100 ms over 400 ms windows (LUFS-M) of [n,2] or mono audio, K-weighted first unless kw is
    False. A sound shorter than a window counts over the whole window, as the ear hears a click."""
    y = kweight(x) if kw else x
    p = y.astype(np.float64) ** 2
    p = p.sum(axis=1) if p.ndim == 2 else p
    w, h = int(0.4 * SR), int(0.1 * SR)
    if len(p) < w:
        p = np.pad(p, (0, w - len(p)))
    c = np.concatenate([[0.0], np.cumsum(p)])
    i = np.arange(0, len(p) - w + 1, h)
    return -0.691 + 10 * np.log10(np.maximum((c[i + w] - c[i]) / w, 1e-12))


def _gated(m):
    """BS.1770 integrated loudness of momentary values (absolute gate -70, relative gate -10 LU)."""
    m = m[m > -70]
    if not len(m):
        return -70.0
    g = 10 * np.log10(np.mean(10 ** (m / 10))) - 10
    m = m[m > g]
    return float(10 * np.log10(np.mean(10 ** (m / 10))))


BRIGHT_BAND = (2000.0, 8000.0)  # where a chime or a click stings


def bright(x):
    """Momentary level of x's 2-8 kHz band, every 100 ms."""
    return momentary(band(x, *BRIGHT_BAND), kw=False)


def speech_ref(dlg):
    """(D, Db) of the dialogue track: the median momentary loudness where someone speaks (the windows within 10 LU of
    its integrated loudness) and the median of its 2-8 kHz band there. (-18, -30) when nobody speaks."""
    if dlg is None or len(dlg) < int(0.4 * SR):
        return -18.0, -30.0
    m = momentary(dlg)
    on = m > max(-60.0, _gated(m) - 10)
    if on.sum() < 5:
        return -18.0, -30.0
    return round(float(np.median(m[on])), 2), round(float(np.median(bright(dlg)[on])), 2)


# how loud an effect may be against the speech (LU under its median D) and how bright (dB under its 2-8 kHz band
# Db): hits may come close to the words, transitions and sparkles stay well under them
FX_CEIL = {"impact": (-4, -3), "boom": (-4, -3), "stinger": (-6, -3), "gong": (-6, -3), "taiko": (-6, -3),
           "kungfu": (-8, -3), "thunder": (-8, -3), "heartbeat": (-8, -3), "boing": (-10, -3), "comedy": (-10, -3),
           "sword": (-10, -4), "scratch": (-12, -4), "riser": (-12, -4), "whoosh": (-14, -4), "swoosh": (-14, -4),
           "whoosh_down": (-14, -4), "ting": (-14, -6), "shutter": (-14, -6), "pop": (-14, -6), "flash": (-14, -6),
           "glitch": (-14, -6), "sparkle": (-16, -6), "tick": (-16, -6), "door": (-12, -3), "cup": (-16, -6),
           "paper": (-18, -6), "cloth": (-20, -6),
           "marktree": (-16, -8), "harp_up": (-14, -6), "harp_down": (-18, -6), "vibe": (-14, -6),
           "piano_low": (-13, -3), "piano_dong": (-6, -3), "cym_swell": (-14, -8)}
FX_CEIL_DEFAULT = (-10, -3)
SHARP = {"sparkle", "tick", "ting", "shutter", "pop", "flash", "glitch", "cup",
         "marktree", "cym_swell"}  # also lose what is above 10 kHz
SHELF_HZ, SHELF_MAX = 2500.0, 12.0


def soften(x, gain_db, lowpass=None):
    """x with everything above ~SHELF_HZ lowered by gain_db (a gentle high shelf), and above `lowpass` Hz rolled off."""
    g = db(gain_db)

    def shape(f):
        s = (f / SHELF_HZ) ** 2
        h = 1.0 + (g - 1.0) * s / (1.0 + s)
        if lowpass:
            h = h / np.sqrt(1.0 + (f / lowpass) ** 8)
        return h

    return _spectral(x, shape)


def tame(clip, name, gain_db, ref):
    """An effect at its look's gain, kept within its FX_CEIL against the speech ref (D, Db): its 2-8 kHz band lowered
    with a high shelf (at most SHELF_MAX dB; the sharp ones also lose what is above 10 kHz), then the whole effect
    lowered as far as it is still over either ceiling. Never made louder than the look set it.
    Returns (clip, {"m": loudness, "hb": 2-8 kHz level, "cut": dB, "shelf": dB})."""
    x = (np.asarray(clip, np.float32) * db(gain_db)).astype(np.float32)
    if not len(x) or not np.any(x):
        return x, {"m": -70.0, "hb": -70.0, "cut": 0.0, "shelf": 0.0}
    D, Db = ref
    lu, br = FX_CEIL.get(name, FX_CEIL_DEFAULT)
    hb = float(bright(x).max())
    shelf = -min(SHELF_MAX, max(0.0, hb - (Db + br)))
    if shelf < -0.05 or name in SHARP:
        x = soften(x, shelf, 10000.0 if name in SHARP else None)
        hb = float(bright(x).max())
    m = float(momentary(x).max())
    cut = min(0.0, (D + lu) - m, (Db + br) - hb)
    if cut < 0:
        x = (x * db(cut)).astype(np.float32)
    return x, {"m": round(m + cut, 2), "hb": round(hb + cut, 2), "cut": round(cut, 2), "shelf": round(shelf, 2)}


WORDS_BAND = (1000.0, 4000.0)  # where sung words and spoken words meet


def words_band(x, lo=WORDS_BAND[0], hi=WORDS_BAND[1]):
    """(mid, rest) of x: its lo-hi Hz part through a smooth zero-phase band-pass (2nd-order slopes), and the rest,
    so mid + rest == x. Lowering mid makes room for the words without thinning the rest of a song."""
    x = np.asarray(x, np.float32)

    def shape(f):
        return (f / lo) ** 2 / np.sqrt(1 + (f / lo) ** 4) / np.sqrt(1 + (f / hi) ** 4)

    mid = _spectral(x, shape)
    return mid, (x - mid).astype(np.float32)


def level_to(x, target, win=3.0, lo=-12.0, hi=6.0):
    """x brought to `target` LUFS (integrated) and then ridden like a fader around it: its short-term loudness (win s)
    followed by a slow gain, at most `hi` dB up (a quiet verse) and `lo` dB down (a loud chorus), so a bed never
    rises over the lines. A silent stretch keeps the gain it had."""
    x = np.asarray(x, np.float32)
    if len(x) < int(0.4 * SR):
        return x
    m = momentary(x)
    whole = _gated(m)
    if whole <= -70:
        return x
    p = 10 ** (m / 10)
    k = max(1, int(round(win / 0.1)))
    c = np.concatenate([[0.0], np.cumsum(np.pad(p, (k // 2, k - 1 - k // 2), mode="edge"))])
    st = 10 * np.log10(np.maximum((c[k:] - c[:-k]) / k, 1e-12))
    g = (target - whole) + np.clip(whole - st, lo, hi)
    quiet = st < whole - 30
    for i in range(len(g)):  # silence holds the gain of what came before (or of the first sound)
        if quiet[i]:
            g[i] = g[i - 1] if i else g[np.argmax(~quiet)]
    a = np.exp(-0.1 / 1.0)  # a ~1 s glide, run forward and back so it neither lags nor leads the song
    for i in range(1, len(g)):
        g[i] = a * g[i - 1] + (1 - a) * g[i]
    for i in range(len(g) - 2, -1, -1):
        g[i] = a * g[i + 1] + (1 - a) * g[i]
    t = np.arange(len(g)) * 0.1 + 0.2  # each 400 ms window's centre
    gs = np.interp(np.arange(len(x)) / SR, t, g).astype(np.float32)
    return (x * db(gs)[:, None] if x.ndim == 2 else x * db(gs)).astype(np.float32)


def _ln_json(err):
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", err, re.S)
    return json.loads(m.group(0)) if m else None


def loudnorm(src, dst, target=-14.0, tp=-1.5, lra=11.0):
    """Two-pass EBU R128 normalisation to an AAC-ready wav with ONE gain for the whole clip. ffmpeg's loudnorm
    drops to its dynamic mode (the voice pumps up and down) whenever that gain would push the true peak over tp,
    so the peaks are taken down by a limiter first; then the linear pass holds."""
    j = _ln_json(ff.run_stats(["-i", src, "-af", f"loudnorm=I={target}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"]))
    if not j:
        ff.run(["-i", src, "-af", f"loudnorm=I={target}:TP={tp}:LRA={lra}", "-ar", str(SR), dst])
        return None
    gain = target - float(j["input_i"])
    if float(j["input_tp"]) + gain > tp - 0.3:
        lim = os.path.splitext(dst)[0] + "_lim.wav"
        ceiling = 10 ** ((tp - 1.0) / 20)  # sample-peak ceiling, 1 dB under the true-peak target
        pre = gain
        for _ in range(6):  # limiting eats loudness, so push in a little more until the limited mix is at target
            ff.run(["-i", src, "-af", f"volume={pre:.2f}dB,alimiter=limit={ceiling:.4f}:attack=3:release=80:level=0:latency=1",
                    "-c:a", "pcm_f32le", lim])
            jl = _ln_json(ff.run_stats(["-i", lim, "-af", f"loudnorm=I={target}:TP={tp}:LRA={lra}:print_format=json",
                                        "-f", "null", "-"]))
            if not jl:
                break
            j, short = jl, target - float(jl["input_i"])
            if short < 0.25:
                break
            pre += short * 1.35
        src = lim
    af = (f"loudnorm=I={target}:TP={tp}:LRA={lra}:measured_I={j['input_i']}:measured_TP={j['input_tp']}:"
          f"measured_LRA={j['input_lra']}:measured_thresh={j['input_thresh']}:offset={j['target_offset']}:"
          f"linear=true:print_format=json")
    out = _ln_json(ff.run_stats(["-i", src, "-af", af, "-ar", str(SR), "-c:a", "pcm_s16le", dst])) or {}
    j["normalization_type"] = out.get("normalization_type")
    return j
