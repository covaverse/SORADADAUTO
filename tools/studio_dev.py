"""Run this checkout as a dev server on port 5178 against its fixture data (tools/studio_fixture.py first).

No tickers, no resume of the installed app's jobs, small Whisper. It never opens the meta.ai / Facebook Chrome
(port 9333): nothing here queues browser work, and studio work only uses its own headless browser.
The embedded Python's ._pth puts the installed app first on sys.path, so this checkout is put in front of it."""
import os, runpy, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("AC_PORT", "5178")
os.environ.setdefault("AC_NO_TICKERS", "1")
os.environ.setdefault("AC_NORESUME", "1")
os.environ.setdefault("AC_WHISPER", "small")
ff = os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "ffmpeg", "bin")
if os.path.isdir(ff):
    os.environ["PATH"] = ff + os.pathsep + os.environ.get("PATH", "")
sys.path.insert(0, HERE)
os.chdir(HERE)
# story engine v2 talks to a fake meta.ai here (studio/story/fake_meta.py), and anything that would still reach for
# the real Chrome (meta.ai, Facebook) fails at once instead of attaching to the installed app's browser
os.environ.setdefault("AC_FAKE_META", "1")
import meta  # noqa: E402  (this checkout's copy, before app.py imports it)


def _no_chrome(*a, **k):
    raise RuntimeError("dev server: the meta.ai / Facebook Chrome (port 9333) is off here")


for _name in ("_context", "page", "_start_chrome", "login", "open_browser"):
    if hasattr(meta, _name):
        setattr(meta, _name, _no_chrome)
sys.argv = [os.path.join(HERE, "app.py")]
runpy.run_path(os.path.join(HERE, "app.py"), run_name="__main__")
