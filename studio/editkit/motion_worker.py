"""Separate process that drives a private headless Chromium (Playwright's headless shell, never the meta.ai /
Facebook Chrome on port 9333). It answers one JSON request per stdin line with one JSON line on stdout:

  {"op":"ping"}
  {"op":"segment","texts":[...]}                          Thai word segmentation (Intl.Segmenter)
  {"op":"measure","fonts":"file:///.../fonts.css","items":[{"text":..,"font":"600 64px Kanit"}]}   widths in px
  {"op":"render","url":"file:///.../card.html","w":..,"h":..,"times":[s,...],"out":"dir"}
                                                         one transparent PNG per time (f0000.png, ...)
Animations are CSS/Web Animations: every animation is paused and set to the requested time before each shot."""
import glob, json, os, sys, time


def browser_dirs():
    """Where to look for the browser, in order: AC_BROWSERS, the install's own `browsers` folder (next to app),
    PLAYWRIGHT_BROWSERS_PATH, the per-user Playwright folder. The install's copy comes first because the per-user
    folder may not exist for the server at all: a browser fetched from a sandboxed process (the Claude desktop
    app) lands in that sandbox's private AppData, which the server outside it never sees (8 Dec 2026)."""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(os.path.dirname(here)))  # editkit -> studio -> app -> install
    local = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    out = []
    for d in (os.environ.get("AC_BROWSERS"), os.path.join(root, "browsers"), os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
              os.path.join(local, "ms-playwright")):
        if d and d not in out:
            out.append(d)
    return out


def _exe(dirs=None):
    dirs = [d for d in (dirs or browser_dirs()) if os.path.isdir(d)]
    for base in dirs:
        for d in sorted(glob.glob(os.path.join(base, "chromium_headless_shell-*")), reverse=True):
            p = os.path.join(d, "chrome-headless-shell-win64", "chrome-headless-shell.exe")
            if os.path.exists(p):
                return p
    for base in dirs:
        for d in sorted(glob.glob(os.path.join(base, "chromium-*")), reverse=True):
            p = os.path.join(d, "chrome-win", "chrome.exe")
            if os.path.exists(p):
                return p
    return None


SEEK = """t => { for (const a of document.getAnimations()) { try { a.pause(); a.currentTime = t; } catch (e) {} }
  document.documentElement.style.setProperty('--t', (t/1000).toFixed(4)); return true; }"""
# A held frame shows every entrance landed: finite animations that start before the exit are put at their end.
SEEK_HELD = """([t, outAt]) => { for (const a of document.getAnimations()) { try {
    const c = a.effect.getComputedTiming(); a.pause();
    a.currentTime = (isFinite(c.endTime) && c.delay < outAt - 1) ? Math.max(t, c.endTime) : t; } catch (e) {} }
  document.documentElement.style.setProperty('--t', (t/1000).toFixed(4)); return true; }"""
# When the last entrance (finite animation starting before the exit) ends, in ms.
SETTLE = """outAt => { let end = 0; for (const a of document.getAnimations()) { try {
    const c = a.effect.getComputedTiming();
    if (isFinite(c.endTime) && c.delay < outAt - 1) end = Math.max(end, c.endTime); } catch (e) {} }
  return end; }"""


def frame_plan(intro, hold, outro, fps, hold_fps=0, settle=0.0):
    """[(t, shown_for, held)] for a card: frames at fps until every entrance has landed (the intro, or later when
    a reveal runs past it, never into the hold's last quarter second), the hold as one frame (or hold_fps frames)
    with everything landed, then the exit at fps."""
    out_at = intro + hold
    s = intro
    if hold > 0 and settle > intro:
        s = min(settle, out_at - min(0.25, hold / 2))
    n_in = int(round(s * fps))
    plan = [(i / fps, 1 / fps, False) for i in range(n_in)]
    if hold > 0:
        start = n_in / fps
        span = out_at - start
        if hold_fps:
            n = max(1, int(round(span * hold_fps)))
            plan += [(start + i * span / n, span / n, True) for i in range(n)]
        else:
            plan.append((start + min(0.02, span / 2), span, True))
    plan += [(out_at + i / fps, 1 / fps, False) for i in range(int(round(outro * fps)) + 1)]
    return plan


def main():
    from playwright.sync_api import sync_playwright
    for s in (sys.stdin, sys.stdout, sys.stderr):  # the protocol is UTF-8 whatever the code page
        try:
            s.reconfigure(encoding="utf-8", errors="replace" if s is not sys.stdin else "strict")
        except (AttributeError, ValueError):
            pass
    out = sys.stdout
    sys.stdout = sys.stderr  # nothing else may write to the protocol channel
    exe = _exe()
    if not exe:  # never let Playwright go looking for (or ask to download) a browser of its own
        print("no headless browser for the cards (chromium_headless_shell-*) in: " + "; ".join(browser_dirs()),
              file=sys.stderr, flush=True)
        sys.exit(3)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, executable_path=exe,
                              args=["--disable-gpu", "--font-render-hinting=none", "--disable-lcd-text",
                                    "--allow-file-access-from-files"])
        page = b.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        # cards only ever need local files (page, fonts, images): nothing may reach the network
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(("file:", "data:", "about:"))
                   else route.abort())
        measure_url = None
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                op = req.get("op")
                if op == "ping":
                    res = {"ok": True, "browser": b.version}
                elif op == "segment":
                    if page.url == "about:blank" or not page.url.startswith("file:"):
                        page.set_content("<html><body></body></html>")
                    res = {"ok": True, "segments": page.evaluate(
                        """texts => texts.map(t => [...new Intl.Segmenter('th', {granularity: 'word'}).segment(t)]
                             .map(s => [s.segment, s.isWordLike]))""", req["texts"])}
                elif op == "measure":
                    if req.get("fonts") and req["fonts"] != measure_url:
                        page.set_viewport_size({"width": 1080, "height": 400})
                        page.set_content(f'<html><head><link rel="stylesheet" href="{req["fonts"]}"></head>'
                                         '<body><canvas id=c></canvas></body></html>')
                        page.wait_for_load_state("load")
                        measure_url = req["fonts"]
                    res = {"ok": True, "widths": page.evaluate(
                        """async items => { const fonts = [...new Set(items.map(i => i.font))];
                             await Promise.all(fonts.map(f => document.fonts.load(f, 'กขabc')));
                             const c = document.getElementById('c') || document.createElement('canvas');
                             const x = c.getContext('2d');
                             return items.map(i => { x.font = i.font; return x.measureText(i.text).width; }); }""",
                        req["items"])}
                elif op == "render":
                    measure_url = None
                    page.set_viewport_size({"width": int(req["w"]), "height": int(req["h"])})
                    page.goto(req["url"], wait_until="load")
                    page.evaluate("async () => { await document.fonts.ready; if (window.__ready) await window.__ready; }")
                    os.makedirs(req["out"], exist_ok=True)
                    pl = req.get("plan")
                    if pl:  # a whole card: the intro runs until its last reveal has landed
                        out_at = float(pl["intro"]) + float(pl["hold"])
                        settle = float(page.evaluate(SETTLE, out_at * 1000.0) or 0) / 1000.0
                        frames = frame_plan(float(pl["intro"]), float(pl["hold"]), float(pl["outro"]),
                                            float(pl["fps"]), float(pl.get("hold_fps") or 0), settle)
                    else:  # single frames (stills): held means everything landed
                        out_at = float(req.get("out_at") or 1e9)
                        frames = [(float(t), 0, bool(req.get("held"))) for t in req["times"]]
                    files, durs = [], []
                    clip = {"x": 0, "y": 0, "width": int(req["w"]), "height": int(req["h"])}
                    for k, (t, d, held) in enumerate(frames):
                        if held:
                            page.evaluate(SEEK_HELD, [t * 1000.0, out_at * 1000.0])
                        else:
                            page.evaluate(SEEK, t * 1000.0)
                        f = os.path.join(req["out"], f"f{k:04d}.png")
                        page.screenshot(path=f, omit_background=True, clip=clip, animations="allow")
                        files.append(f)
                        durs.append(d)
                    res = {"ok": True, "files": files, "durs": durs}
                elif op == "quit":
                    break
                else:
                    res = {"ok": False, "error": f"unknown op {op}"}
            except Exception as e:
                res = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            out.write(json.dumps(res, ensure_ascii=False) + "\n")
            out.flush()
        b.close()


if __name__ == "__main__":
    main()
