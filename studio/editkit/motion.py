"""Motion-graphics cards (titles, name cards, stickers, end cards, transitions) drawn with HTML/CSS in a private
headless browser (motion_worker.py) and turned into short transparent .mov clips for the final overlay.

Only the moving parts are rendered: the intro frames, one frame for the hold (or a slow hold animation), and the
outro frames. Every card is cached by its template, data, theme, size and timing, so re-renders are instant.
The same worker also cuts Thai text into words (Intl.Segmenter) and measures text in the real fonts."""
import hashlib, html, json, os, queue, re, shutil, subprocess, sys, threading, time

from .. import APP_DIR, CACHE, FONTS
from . import ff

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")
CARD_CACHE = os.path.join(CACHE, "cards")
FPS = 24

# CSS family name -> [(file, weight)]
FONT_FILES = {
    "Kanit": [("Kanit-Medium.ttf", 500), ("Kanit-SemiBold.ttf", 600), ("Kanit-Bold.ttf", 700),
              ("Kanit-ExtraBold.ttf", 800), ("Kanit-Black.ttf", 900)],
    "Prompt": [("Prompt-Medium.ttf", 500), ("Prompt-Bold.ttf", 700), ("Prompt-Black.ttf", 900)],
    "Mitr": [("Mitr-Bold.ttf", 700)],
    "Itim": [("Itim-Regular.ttf", 400)],
    "Mali": [("Mali-Bold.ttf", 700)],
    "Sriracha": [("Sriracha-Regular.ttf", 400)],
    "Pattaya": [("Pattaya-Regular.ttf", 400)],
    "Trirong": [("Trirong-Bold.ttf", 700), ("Trirong-Black.ttf", 900)],
    "Taviraj": [("Taviraj-Bold.ttf", 700)],
    "Charmonman": [("Charmonman-Bold.ttf", 700)],
    "Srisakdi": [("Srisakdi-Bold.ttf", 700)],
    "Chakra Petch": [("ChakraPetch-Bold.ttf", 700)],
    "Bai Jamjuree": [("BaiJamjuree-Bold.ttf", 700)],
    "Ma Shan Zheng": [("MaShanZheng-Regular.ttf", 400)],
    "Zhi Mang Xing": [("ZhiMangXing-Regular.ttf", 400)],
}


def _text(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def file_url(p):
    return "file:///" + os.path.abspath(p).replace("\\", "/")


def fonts_css():
    """cache/fonts.css with an @font-face for every font in fonts/ (absolute file URLs)."""
    path = os.path.join(CACHE, "fonts.css")
    rules = []
    for fam, files in FONT_FILES.items():
        for f, w in files:
            p = os.path.join(FONTS, f)
            if os.path.exists(p):
                rules.append(f"@font-face{{font-family:'{fam}';font-weight:{w};font-style:normal;"
                             f"src:url('{file_url(p)}') format('truetype');font-display:block}}")
    css = "\n".join(rules)
    os.makedirs(CACHE, exist_ok=True)
    if not os.path.exists(path) or _text(path) != css:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(css)
    return path


# ---------- worker process ----------
class Worker:
    def __init__(self):
        self.p = None
        self.lock = threading.Lock()
        self.q = None

    def _start(self):
        py = sys.executable
        code = (f"import sys; sys.path.insert(0, {APP_DIR!r}); "
                "from studio.editkit import motion_worker as m; m.main()")
        # the protocol is UTF-8 both ways whatever the Windows code page: the app's own "-X utf8" is not
        # inherited, and a child reading Thai in cp1252 dies on the first "ก" (the live app on 8 Dec 2026)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        os.makedirs(CACHE, exist_ok=True)
        try:
            err = open(os.path.join(CACHE, "motion_worker.log"), "w", encoding="utf-8")
        except OSError:
            err = subprocess.DEVNULL
        self.p = subprocess.Popen([py, "-X", "utf8", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=err, creationflags=ff.FLAGS, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1, env=env)
        if err is not subprocess.DEVNULL:
            err.close()  # the child has its own handle
        self.q = queue.Queue()
        threading.Thread(target=self._read, args=(self.p, self.q), daemon=True).start()

    @staticmethod
    def _read(p, q):
        try:
            for line in p.stdout:
                q.put(line)
        except (OSError, ValueError):
            pass
        finally:
            q.put(None)

    def call(self, req, timeout=40):
        with self.lock:
            for attempt in range(2):
                if not self.p or self.p.poll() is not None:
                    self._start()
                try:
                    self.p.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                    self.p.stdin.flush()
                    line = self.q.get(timeout=timeout)
                    if line is None:
                        raise RuntimeError("motion worker exited" + self._why())
                    res = json.loads(line)
                    if not res.get("ok"):
                        raise RuntimeError(res.get("error") or "motion worker error")
                    return res
                except (queue.Empty, OSError, RuntimeError, ValueError) as e:
                    self.stop()
                    if attempt == 1:
                        raise RuntimeError(f"motion worker: {e}")

    @staticmethod
    def _why():
        """The worker's last error line (its stderr goes to motion_worker.log), for the episode's error."""
        try:
            with open(os.path.join(CACHE, "motion_worker.log"), encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f if ln.strip() and not ln.startswith((" ", "\t"))]
        except OSError:
            return ""
        exc = [ln for ln in lines if re.match(r"[\w.]+(Error|Exception)\b|no headless browser", ln)]
        lines = exc or [ln for ln in lines if ln[0] not in "~^║╔╚═"]
        return f": {lines[-1][:240]}" if lines else ""

    def stop(self):
        if self.p:
            try:
                self.p.kill()
            except Exception:
                pass
        self.p = None


W = Worker()


def segment(texts):
    """[[(word, is_word), ...] per text] cut by Intl.Segmenter('th')."""
    return [[(s, bool(w)) for s, w in segs] for segs in W.call({"op": "segment", "texts": list(texts)})["segments"]]


def measure(items):
    """Widths (px) of [{'text','font'}] in the real fonts."""
    return W.call({"op": "measure", "fonts": file_url(fonts_css()), "items": items})["widths"]


# ---------- cards ----------
def js_safe(s):
    """A JSON value made safe to sit inside <script>: no '</script>', no HTML comments, no JS line separators."""
    return s.translate(_JS_SAFE)


# '<' '>' '&' U+2028 U+2029 -> 6-character JS escapes (valid inside JSON strings, inert to the HTML parser)
_JS_SAFE = {ord(c): chr(92) + "u%04x" % ord(c) for c in ("<", ">", "&", chr(0x2028), chr(0x2029))}


def _subst(body, data):
    """{{key}} -> HTML-escaped text; {{{key}}} -> a JSON value for a script (a str is taken as text and encoded)."""
    def rep(m):
        raw, key = m.group(1) == "{", m.group(2).strip()
        v = data.get(key, "")
        if raw:
            if isinstance(v, str):
                try:
                    json.loads(v)  # already JSON (e.g. hook_json)
                except ValueError:
                    v = json.dumps(v, ensure_ascii=False)
            else:
                v = json.dumps(v, ensure_ascii=False)
            return js_safe(v)
        if isinstance(v, (list, dict)):
            v = json.dumps(v, ensure_ascii=False)
        return html.escape(str(v))
    return re.sub(r"\{\{(\{?)\s*([\w.]+)\s*\}?\}\}", rep, body)


def card_html(tpl, data, theme, w, h, timing):
    data = dict(data, name_tail=(" · " + str(data["name"])) if data.get("name") else "")
    body = _text(os.path.join(TEMPLATES, tpl + ".html"))
    vars_ = ";".join(f"--{k}:{v}" for k, v in (theme or {}).items()
                     if re.fullmatch(r"[\w-]{1,40}", str(k)) and re.fullmatch(r"[#\w .,%()-]{1,120}", str(v)))
    intro, hold, outro = timing
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            f'<link rel="stylesheet" href="{file_url(fonts_css())}">'
            f'<link rel="stylesheet" href="{file_url(os.path.join(TEMPLATES, "_base.css"))}">'
            f'<script src="{file_url(os.path.join(TEMPLATES, "_base.js"))}"></script>'
            f'<style>:root{{--in:{intro}s;--hold:{hold}s;--out:{outro}s;--W:{w}px;--H:{h}px;{vars_}}}'
            f'html,body{{width:{w}px;height:{h}px}}</style></head>'
            f'<body class="{html.escape(str(data.get("variant", "")))}"><div id="stage">{_subst(body, data)}</div>'
            f'</body></html>')


def card_key(tpl, data, theme, w, h, timing, hold_fps, fps=FPS):
    parts = [_text(os.path.join(TEMPLATES, tpl + ".html")),
             _text(os.path.join(TEMPLATES, "_base.css")),
             _text(os.path.join(TEMPLATES, "_base.js")),
             json.dumps([data, theme, w, h, timing, hold_fps] + ([fps] if fps != FPS else []), ensure_ascii=False,
                        sort_keys=True), "v4"]
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:16]


def render_card(tpl, data=None, theme=None, size=(1080, 1920), timing=(0.6, 1.2, 0.4), hold_fps=0, log=None, fps=FPS):
    """A transparent .mov (qtrle, at fps) of a template: intro, hold, outro. Returns (path, duration)."""
    data, theme = dict(data or {}), dict(theme or {})
    w, h = int(size[0]), int(size[1])
    intro, hold, outro = (float(x) for x in timing)
    key = card_key(tpl, data, theme, w, h, (intro, hold, outro), hold_fps, fps)
    out = os.path.join(CARD_CACHE, f"{tpl}_{key}.mov")
    dur = intro + hold + outro
    if os.path.exists(out):
        return out, dur
    work = os.path.join(CARD_CACHE, f"_{key}")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    page = os.path.join(work, "card.html")
    with open(page, "w", encoding="utf-8") as fh:
        fh.write(card_html(tpl, data, theme, w, h, (intro, hold, outro)))
    t0 = time.time()
    n_frames = (int(round((intro + outro) * fps)) + 1 + int(hold > 0) * max(1, int(round(hold * (hold_fps or 0))))
                + int(round(hold * fps)))  # the intro may run into the hold when a reveal lands late
    r = W.call({"op": "render", "url": file_url(page), "w": w, "h": h, "out": work,
                "plan": {"intro": intro, "hold": hold, "outro": outro, "fps": fps, "hold_fps": hold_fps}},
               timeout=60 + 2 * n_frames)
    files, durs = r["files"], r["durs"]
    lst = os.path.join(work, "list.ffconcat")
    with open(lst, "w", encoding="utf-8") as fh:
        fh.write("ffconcat version 1.0\n")
        for f, d in zip(files, durs):
            fh.write(f"file '{os.path.basename(f)}'\nduration {d:.6f}\n")
        fh.write(f"file '{os.path.basename(files[-1])}'\n")
    tmp = out + ".tmp.mov"
    ff.run(["-f", "concat", "-safe", "0", "-i", lst, "-vf", f"fps={fps}", "-frames:v", str(int(round(dur * fps))),
            "-c:v", "qtrle", "-pix_fmt", "argb", tmp], cwd=work)
    os.replace(tmp, out)
    shutil.rmtree(work, ignore_errors=True)
    if log:
        log(f"การ์ด {tpl} {time.time() - t0:.1f}s")
    return out, dur


def still(tpl, data=None, theme=None, size=(1080, 1920), t=1.0, out=None, timing=(0.6, 1.2, 0.4)):
    """One PNG of a template at time t (previews and covers)."""
    data, theme = dict(data or {}), dict(theme or {})
    w, h = int(size[0]), int(size[1])
    key = card_key(tpl, data, theme, w, h, tuple(timing), f"still{t}")
    work = os.path.join(CARD_CACHE, f"_s{key}")
    os.makedirs(work, exist_ok=True)
    page = os.path.join(work, "card.html")
    with open(page, "w", encoding="utf-8") as fh:
        fh.write(card_html(tpl, data, theme, w, h, timing))
    # inside the hold every entrance has landed, even ones still running at t in the moving card
    held = timing[0] <= t < timing[0] + timing[1]
    f = W.call({"op": "render", "url": file_url(page), "w": w, "h": h, "times": [t], "out": work, "held": held,
                "out_at": timing[0] + timing[1]})["files"][0]
    if out:
        shutil.copyfile(f, out)
        shutil.rmtree(work, ignore_errors=True)
        return out
    return f
