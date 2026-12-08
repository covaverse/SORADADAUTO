"""ffmpeg / ffprobe: find the binaries, run them at below-normal priority (the app stays responsive while a render
runs), and probe files."""
import json, os, shutil, subprocess

from .. import APP_DIR

EXE = ".exe" if os.name == "nt" else ""


def _find(name):
    for d in (os.path.join(os.path.dirname(APP_DIR), "ffmpeg", "bin"), os.path.join(APP_DIR, "ffmpeg", "bin")):
        c = os.path.join(d, name + EXE)
        if os.path.exists(c):
            return c
    return shutil.which(name) or name


FFMPEG, FFPROBE = _find("ffmpeg"), _find("ffprobe")
FLAGS = (subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0


class FFError(RuntimeError):
    pass


def run(args, cwd=None, timeout=3600):
    """ffmpeg -y with the given arguments; raises FFError with the tail of stderr."""
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-v", "error", *map(str, args)]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, creationflags=FLAGS)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip()
        raise FFError(f"ffmpeg ({r.returncode}): {err[-1800:]}")
    return r.stderr.decode("utf-8", "replace")


def run_stats(args, cwd=None, timeout=3600):
    """ffmpeg whose useful output is on stderr at info level (ssim, ebur128, silencedetect...)."""
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-v", "info", *map(str, args)]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, creationflags=FLAGS)
    if r.returncode != 0:
        raise FFError(f"ffmpeg ({r.returncode}): {r.stderr.decode('utf-8', 'replace')[-1800:]}")
    return r.stderr.decode("utf-8", "replace")


def probe(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, timeout=60, creationflags=FLAGS)
    try:
        return json.loads(r.stdout or b"{}")
    except ValueError:
        return {}


def _rate(s):
    try:
        a, b = s.split("/")
        return float(a) / float(b) if float(b) else 0.0
    except (ValueError, AttributeError):
        return 0.0


def info(path):
    """{duration, width, height, fps, has_audio, size, vcodec, sample_rate}"""
    p = probe(path)
    v = next((s for s in p.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in p.get("streams", []) if s.get("codec_type") == "audio"), None)
    dur = float(p.get("format", {}).get("duration") or v.get("duration") or 0)
    return {"duration": dur, "width": int(v.get("width") or 0), "height": int(v.get("height") or 0),
            "fps": _rate(v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"), "has_audio": a is not None,
            "size": os.path.getsize(path) if os.path.exists(path) else 0, "vcodec": v.get("codec_name"),
            "sample_rate": int((a or {}).get("sample_rate") or 0)}


def duration(path):
    return info(path)["duration"]


def nvenc_ok():
    """True when h264_nvenc can encode here (NVIDIA GPU + driver). Checked once."""
    if nvenc_ok.v is None:
        try:
            run(["-f", "lavfi", "-i", "color=s=256x256:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"], timeout=60)
            nvenc_ok.v = True
        except Exception:
            nvenc_ok.v = False
    return nvenc_ok.v


nvenc_ok.v = None
