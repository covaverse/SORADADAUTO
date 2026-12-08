"""Thai subtitles as ASS (libass + HarfBuzz draws Thai vowels and tone marks correctly).

A spoken line becomes short phrases: cut at the spaces Thai writers use between clauses, then by whole words
(Intl.Segmenter, never inside a word or a name) so no line is wider than max_px in the real font. Each phrase
shows while it is being said (letter times from the shot analysis). Key words get the look's colour and a pop."""
import os, re, struct

from .. import FONTS
from . import motion

PUNCT_END = "…!?.,ๆ\"'”’)]"


def font_metrics(path):
    """(unitsPerEm, winAscent, winDescent) read straight from the font file."""
    with open(path, "rb") as f:
        data = f.read()
    n = struct.unpack(">H", data[4:6])[0]
    tables = {}
    for i in range(n):
        tag, _, off, ln = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
        tables[tag.decode("latin1")] = off
    upem = struct.unpack(">H", data[tables["head"] + 18: tables["head"] + 20])[0]
    o = tables["OS/2"]
    asc, desc = struct.unpack(">HH", data[o + 74: o + 78])
    return upem, asc, desc


def css_px(ass_size, font_file):
    """The CSS pixel size that matches libass's rendering of `ass_size` (libass scales by winAscent+winDescent)."""
    upem, asc, desc = font_metrics(os.path.join(FONTS, font_file))
    return ass_size * upem / float(asc + desc)


def ass_color(hexstr, alpha=0):
    """'#RRGGBB' (optionally '@AA' alpha 0-255, 0 = opaque) -> &HAABBGGRR"""
    a = alpha
    if "@" in hexstr:
        hexstr, al = hexstr.split("@")
        a = int(al)
    h = hexstr.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def ts(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


# ---------- phrase building ----------
def tokens(line, segs):
    """[(text, start, end, kind)] with kind 'space' / 'word' / 'punct' covering the whole line."""
    out, pos = [], 0
    for s, isw in segs:
        k = "space" if s.isspace() else ("word" if isw or re.search(r"[ก-๛A-Za-z0-9]", s) else "punct")
        out.append([s, pos, pos + len(s), k])
        pos += len(s)
    # glue punctuation to the word before it
    glued = []
    for t in out:
        if t[3] == "punct" and glued and glued[-1][3] == "word":
            glued[-1][0] += t[0]
            glued[-1][2] = t[2]
        else:
            glued.append(t)
    return glued


def clauses(toks, min_chars=5):
    """Split at spaces; very short clauses ("ฮึบ!") join the next one."""
    cl, cur = [], []
    for t in toks:
        if t[3] == "space":
            if cur:
                cl.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        cl.append(cur)
    merged = []
    for c in cl:
        text = "".join(t[0] for t in c)
        if merged and len("".join(t[0] for t in merged[-1])) < min_chars:
            merged[-1] = merged[-1] + [[" ", c[0][1], c[0][1], "space"]] + c
        else:
            merged.append(c)
    return merged


def wrap(clause, width_of, max_px):
    """Lines (lists of tokens) for one clause, each <= max_px, balanced."""
    words = [t for t in clause]
    text = lambda ws: "".join(w[0] for w in ws)
    if width_of(text(words)) <= max_px:
        return [words]
    total = width_of(text(words))
    n = int(total // max_px) + 1
    lines, cur = [], []
    target = total / n
    for w in words:
        cand = cur + [w]
        if cur and (width_of(text(cand)) > max_px or (width_of(text(cur)) >= target * 0.92 and len(lines) < n - 1)):
            lines.append(cur)
            cur = [w]
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def phrases(line, letter_t, segs, width_of, max_px=880, max_lines=2, speech=None):
    """[{s, e, lines: [str]}] for one spoken line. letter_t: time per character of `line` (or None)."""
    toks = tokens(line, segs)
    events = []
    for c in clauses(toks):
        ls = wrap([t for t in c if t[3] != "space" or True], width_of, max_px)
        for i in range(0, len(ls), max_lines):
            group = ls[i:i + max_lines]
            a, b = group[0][0][1], group[-1][-1][2]
            events.append({"a": a, "b": b, "lines": ["".join(t[0] for t in ln).strip() for ln in group]})
    if not events:
        return []
    n = len(line)
    if letter_t and len(letter_t) == n:
        for ev in events:
            ev["s"] = letter_t[ev["a"]] - 0.08
            ev["e"] = letter_t[max(ev["a"], ev["b"] - 1)] + 0.22
    else:  # no alignment: spread over the speech span by length
        s0, s1 = speech if speech and speech[0] is not None else (0.3, 0.3 + n * 0.09)
        for ev in events:
            ev["s"] = s0 + (s1 - s0) * ev["a"] / max(1, n) - 0.05
            ev["e"] = s0 + (s1 - s0) * ev["b"] / max(1, n) + 0.15
    for i, ev in enumerate(events):
        if i + 1 < len(events):
            ev["e"] = min(ev["e"], events[i + 1]["s"] - 0.02)
        if ev["e"] - ev["s"] < 0.55:
            ev["e"] = ev["s"] + 0.55
            if i + 1 < len(events) and events[i + 1]["s"] < ev["e"] + 0.02:
                events[i + 1]["s"] = ev["e"] + 0.02
    return [{"s": round(ev["s"], 3), "e": round(ev["e"], 3), "lines": ev["lines"]} for ev in events]


class Measurer:
    """Text widths in the subtitle font, measured once per string in the real renderer."""
    def __init__(self, style):
        self.font = f"{style.get('weight', 600)} {css_px(style['size'], style['file']):.2f}px '{style['font']}'"
        self.cache = {}

    def prime(self, texts):
        need = sorted({t for t in texts if t not in self.cache})
        if need:
            ws = motion.measure([{"text": t, "font": self.font} for t in need])
            self.cache.update(zip(need, ws))

    def __call__(self, text):
        if text not in self.cache:
            self.prime([text])
        return self.cache[text]


def all_substrings_to_prime(line, segs):
    """Every run of consecutive tokens (what wrap() may ask to measure) — measured in one batch."""
    toks = [t[0] for t in tokens(line, segs)]
    out = set()
    for i in range(len(toks)):
        s = ""
        for j in range(i, len(toks)):
            s += toks[j]
            out.add(s.strip())
            out.add(s)
    return out


# ---------- ASS file ----------
def build_ass(events, style, path, w=1080, h=1920):
    """events: [{s, e, lines, kw: [words]}] on the output timeline."""
    st = style
    # "Kanit SemiBold" names its own weight; "Mitr"/"Bai Jamjuree" at 700 need the bold flag (ass_bold overrides)
    bold = -1 if st.get("ass_bold", int(st.get("weight", 600)) >= 700 and " " not in st.get("ass_font", "")) else 0
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 2\nScaledBorderAndShadow: yes\n"
            "YCbCr Matrix: TV.709\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
            "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n" % (w, h))
    shadow = st.get("shadow", "#000000@120")
    # box: an opaque plate behind each line (BorderStyle 3: the outline colour fills the box, outline = padding)
    bs, edge, pad, shp = ((3, st["box"], st.get("box_pad", 14), 0) if st.get("box")
                          else (1, st["outline"], st["outline_px"], st.get("shadow_px", 2)))
    head += (f"Style: Sub,{st.get('ass_font', st['font'])},{st['size']},{ass_color(st['color'])},&H000000FF,"
             f"{ass_color(edge)},{ass_color(shadow)},{bold},0,0,0,100,100,0.5,0,{bs},{pad},"
             f"{shp},2,60,60,{h - int(st['y'])},1\n\n")
    head += "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    kwc = ass_color(st.get("kw_color", "#FFD400"))
    base = ass_color(st["color"])
    pop = st.get("kw_pop", True)
    rows = []
    for ev in events:
        txt = "\\N".join(_esc(l) for l in ev["lines"])
        done = []
        for k in sorted(set(ev.get("kw") or []), key=len, reverse=True):
            k2 = _esc(k)
            # skip a key word inside one already coloured ("แมว" inside "ส้มโอแมว")
            if not k2 or k2 not in txt or any(k2 in d for d in done):
                continue
            done.append(k2)
            tag = "{\\c" + kwc + ("\\fscx116\\fscy116\\t(0,180,\\fscx100\\fscy100)" if pop else "") + "}"
            txt = txt.replace(k2, tag + k2 + "{\\c" + base + "\\fscx100\\fscy100}", 1)
        intro = "{\\fad(70,50)}"
        rows.append(f"Dialogue: 0,{ts(ev['s'])},{ts(ev['e'])},Sub,,0,0,0,,{intro}{txt}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(head + "\n".join(rows) + "\n")
    return path


def _esc(s):
    return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
