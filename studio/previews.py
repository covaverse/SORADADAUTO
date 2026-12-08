"""Look previews for the gallery: a poster (540x960 jpg) and a short muted loop (540x960 mp4, the first seconds,
where the hook card plays) of each look, cut from a real clip made in it. The first clip made in a look becomes its
preview; offer(..., force=True) replaces it."""
import os, threading

from . import CACHE

DIR = os.path.join(CACHE, "previews")
LOOP_S = 4.0
_lock = threading.Lock()


def paths(lid):
    return os.path.join(DIR, lid + ".jpg"), os.path.join(DIR, lid + ".mp4")


def has(lid):
    jpg, mp4 = paths(lid)
    return os.path.exists(jpg) and os.path.exists(mp4)


def offer(lid, video, poster=None, at=1.6, force=False, log=None):
    """Make lid's preview from this clip unless it has one. poster: a full-size image to use as the still (product
    looks pass their cover); otherwise the frame at `at` seconds. Returns True when it made one."""
    from .editkit import ff
    if not video or not os.path.exists(video) or (has(lid) and not force):
        return False
    with _lock:
        os.makedirs(DIR, exist_ok=True)
        jpg, mp4 = paths(lid)
        try:
            if poster and os.path.exists(poster):
                ff.run(["-i", poster, "-vf", "scale=540:960:flags=lanczos", "-q:v", "3", jpg + ".tmp.jpg"])
            else:
                ff.run(["-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=540:960:flags=lanczos",
                        "-q:v", "3", jpg + ".tmp.jpg"])
            ff.run(["-t", f"{LOOP_S:.2f}", "-i", video, "-an", "-vf", "scale=540:960:flags=lanczos,fps=30",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "26", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", mp4 + ".tmp.mp4"])
            os.replace(jpg + ".tmp.jpg", jpg)
            os.replace(mp4 + ".tmp.mp4", mp4)
        except Exception as e:
            for f in (jpg + ".tmp.jpg", mp4 + ".tmp.mp4"):
                if os.path.exists(f):
                    os.remove(f)
            if log:
                log(f"ทำภาพตัวอย่างลุคไม่สำเร็จ: {e}")
            return False
    if log:
        log(f"ภาพตัวอย่างลุค {lid} ✓")
    return True

