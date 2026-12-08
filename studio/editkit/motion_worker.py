"""Separate process that drives a private headless Chromium (Playwright's headless shell, never the meta.ai /
Facebook Chrome on port 9333). It answers one JSON request per stdin line with one JSON line on stdout:

  {"op":"ping"}
  {"op":"segment","texts":[...]}                          Thai word segmentation (Intl.Segmenter)
  {"op":"measure","fonts":"file:///.../fonts.css","items":[{"text":..,"font":"600 64px Kanit"}]}   widths in px
  {"op":"render","url":"file:///.../card.html","w":..,"h":..,"times":[s,...],"out":"dir"}
                                                         one transparent PNG per time (f0000.png, ...)
Animations are CSS/Web Animations: every animation is paused and set to the requested time before each shot."""
import glob, json, os, sys, time


def _exe():
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright")
    for d in sorted(glob.glob(os.path.join(base, "chromium_headless_shell-*")), reverse=True):
        p = os.path.join(d, "chrome-headless-shell-win64", "chrome-headless-shell.exe")
        if os.path.exists(p):
            return p
    for d in sorted(glob.glob(os.path.join(base, "chromium-*")), reverse=True):
        p = os.path.join(d, "chrome-win", "chrome.exe")
        if os.path.exists(p):
            return p
    return None


SEEK = """t => { for (const a of document.getAnimations()) { try { a.pause(); a.currentTime = t; } catch (e) {} }
  document.documentElement.style.setProperty('--t', (t/1000).toFixed(4)); return true; }"""


def main():
    from playwright.sync_api import sync_playwright
    out = sys.stdout
    sys.stdout = sys.stderr  # nothing else may write to the protocol channel
    with sync_playwright() as p:
        exe = _exe()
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
                    files = []
                    clip = {"x": 0, "y": 0, "width": int(req["w"]), "height": int(req["h"])}
                    for k, t in enumerate(req["times"]):
                        page.evaluate(SEEK, float(t) * 1000.0)
                        f = os.path.join(req["out"], f"f{k:04d}.png")
                        page.screenshot(path=f, omit_background=True, clip=clip, animations="allow")
                        files.append(f)
                    res = {"ok": True, "files": files}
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
