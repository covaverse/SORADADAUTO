"""Colour grades as 3D LUTs (.cube, 33^3) made in numpy: one per shot = the look's grade + that shot's exposure
match, so shots made by meta.ai at different brightness sit together. ffmpeg applies them with lut3d."""
import os

import numpy as np

N = 33
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def _lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def _sat(rgb, s):
    l = (rgb * LUMA).sum(-1, keepdims=True)
    return l + (rgb - l) * s


def _contrast(x, c, pivot=0.45):
    """Soft S-curve: c > 0 more contrast, c < 0 less; keeps 0 and 1."""
    if not c:
        return x
    x = np.clip(x, 0, 1)
    g = 1 + c
    lo = pivot * (x / pivot) ** g
    hi = 1 - (1 - pivot) * ((1 - x) / (1 - pivot)) ** g
    return np.where(x < pivot, lo, hi)


def _lift_gain(x, lift=0.0, gain=1.0):
    return lift + (1 - lift) * x * gain


def _split(rgb, shadow=(0, 0, 0), highlight=(0, 0, 0), amount=1.0):
    l = (rgb * LUMA).sum(-1, keepdims=True)
    ws = (1 - l) ** 2
    wh = l ** 2
    return rgb + amount * (ws * np.array(shadow, np.float32) + wh * np.array(highlight, np.float32))


def _wb(rgb, warm=0.0, tint=0.0):
    """warm > 0 warmer (more red, less blue); tint > 0 more magenta, < 0 more green."""
    m = np.array([1 + warm * 0.6, 1 - tint * 0.5, 1 - warm * 0.6], np.float32)
    return rgb * m


def _hue_sat(rgb, target, width, s):
    """Change saturation of colours near a hue (target in degrees)."""
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn + 1e-6
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    dist = np.minimum(np.abs(h - target), 360 - np.abs(h - target))
    w = np.clip(1 - dist / width, 0, 1)[..., None] * (d[..., None] > 0.02)
    l = (rgb * LUMA).sum(-1, keepdims=True)
    return rgb + (l + (rgb - l) * s - rgb) * w


PRESETS = {
    "classic": lambda x: x,
    "warm_pop": lambda x: _contrast(_sat(_wb(x, 0.06, 0.0), 1.16), 0.12),
    "palace_gold": lambda x: _hue_sat(_contrast(_split(_sat(_wb(x, 0.05, 0.02), 1.04), (-0.03, 0.01, 0.05), (0.07, 0.04, -0.03)), 0.2),
                                      120, 50, 0.7),
    "cn_power": lambda x: _hue_sat(_contrast(_split(_sat(x, 1.08), (-0.03, 0.01, 0.04), (0.04, 0.02, -0.02)), 0.28), 0, 25, 1.2),
    "lakorn_glam": lambda x: _lift_gain(_contrast(_sat(_wb(x, 0.07, 0.03), 1.12), 0.08), 0.015, 1.02),
    "kdrama_soft": lambda x: _lift_gain(_contrast(_split(_sat(_wb(x, 0.02, 0.04), 0.9), (0.0, 0.01, 0.03), (0.03, 0.0, 0.02)), -0.12), 0.05),
    "horror_cold": lambda x: _contrast(_split(_sat(_wb(x, -0.12, -0.04), 0.6), (-0.02, 0.02, 0.05), (-0.01, 0.02, 0.03)), 0.3),
    "mystery_teal": lambda x: _contrast(_split(_sat(x, 0.92), (-0.04, 0.02, 0.05), (0.05, 0.02, -0.03)), 0.22),
    # product looks
    "bright_clean": lambda x: _lift_gain(_contrast(_sat(_wb(x, 0.02, 0.0), 1.06), 0.06), 0.0, 1.04),
    "pastel": lambda x: _lift_gain(_contrast(_sat(_wb(x, 0.03, 0.03), 0.95), -0.08), 0.04, 1.03),
    "punchy": lambda x: _contrast(_sat(x, 1.2), 0.2),
    "luxe": lambda x: _contrast(_split(_sat(_wb(x, 0.04, 0.0), 0.92), (-0.01, -0.01, 0.0), (0.05, 0.035, -0.01)), 0.24),
    "neon": lambda x: _contrast(_split(_sat(x, 1.15), (-0.02, 0.0, 0.07), (0.03, -0.02, 0.05)), 0.22),
    "news": lambda x: _contrast(_sat(x, 1.02), 0.08),
}


def make_lut(path, preset="classic", strength=1.0, stops=0.0):
    """Write a .cube LUT: exposure (stops, in linear light), then the preset at `strength`."""
    g = np.linspace(0, 1, N, dtype=np.float32)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")          # .cube order: red changes fastest
    rgb = np.stack([r, gg, b], -1).reshape(-1, 3)
    if stops:
        rgb = _srgb(_lin(rgb) * (2.0 ** stops))
    fn = PRESETS.get(preset, PRESETS["classic"])
    graded = np.clip(fn(rgb.copy()), 0, 1)
    out = np.clip(rgb + (graded - rgb) * float(strength), 0, 1)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(f"TITLE \"{preset}\"\nLUT_3D_SIZE {N}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n")
        f.write("\n".join(f"{x:.5f} {y:.5f} {z:.5f}" for x, y, z in out))
        f.write("\n")
    return path


def match_stops(luma, ref, amount=0.5, cap=0.45):
    """Exposure change (stops) that moves a shot's mean luma (0-255) toward the episode's reference."""
    if not luma or not ref:
        return 0.0
    lin = lambda v: (max(v, 1.0) / 255.0) ** 2.2
    st = np.log2(lin(ref) / lin(luma)) * amount
    return float(np.clip(st, -cap, cap))
