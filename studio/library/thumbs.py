"""Small covers for the library grid (270x480 jpg, ~20 KB instead of a 300 KB full cover), cached by source file
and its modification time. Made on first request: an image is resized in a few ms; a video without a cover gets
one frame taken by ffmpeg."""
import hashlib, os, threading

from .. import CACHE

DIR = os.path.join(CACHE, "thumbs")
W, H = 270, 480
_lock = threading.Lock()


def _key(src):
    st = os.stat(src)
    return hashlib.sha1(f"{os.path.abspath(src)}|{st.st_mtime_ns}|{st.st_size}|{W}x{H}".encode("utf-8")).hexdigest()[:20]


def thumb(src, at=1.0):
    """Path of the cached small cover of an image or video file (made now if missing); None when it can't be made."""
    if not src or not os.path.isfile(src):
        return None
    out = os.path.join(DIR, _key(src) + ".jpg")
    if os.path.exists(out):
        return out
    with _lock:
        if os.path.exists(out):
            return out
        os.makedirs(DIR, exist_ok=True)
        tmp = out + ".tmp.jpg"
        try:
            if os.path.splitext(src)[1].lower() in (".mp4", ".mov", ".m4v", ".webm"):
                from ..editkit import ff
                ff.run(["-ss", f"{at:.2f}", "-i", src, "-frames:v", "1",
                        "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}",
                        "-q:v", "4", tmp], timeout=60)
            else:
                from PIL import Image
                im = Image.open(src)
                im.draft("RGB", (W * 2, H * 2))   # jpeg: decode at a reduced size, much faster
                im = im.convert("RGB")
                s = max(W / im.width, H / im.height)
                im = im.resize((max(W, round(im.width * s)), max(H, round(im.height * s))), Image.LANCZOS)
                x, y = (im.width - W) // 2, (im.height - H) // 2
                im.crop((x, y, x + W, y + H)).save(tmp, quality=82, optimize=True)
            os.replace(tmp, out)
            return out
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            return None
