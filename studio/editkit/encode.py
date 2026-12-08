"""Final encodes that always fit the upload path. Facebook posting goes through Playwright, which refuses files over
50 MB, so every studio render (and every drama episode, via the drama.render wrapper) is held under max_mb with a
bitrate cap worked out from the length: x264 CRF for quality, capped by maxrate so the size cannot run over."""
import os, re

from . import ff

MIB = 1024 * 1024
COLOR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def budget_kbps(dur, max_mb=44, audio_kbps=128, safety=0.95, floor=700, cap=14000):
    """Video kbit/s that keeps a dur-second file with audio_kbps audio under max_mb MiB."""
    total = max_mb * MIB * 8 / 1000.0 * safety / max(float(dur), 0.5)
    return int(max(floor, min(cap, total - audio_kbps - 10)))


def video_args(kbps, crf=19, preset="slow", fps=None, gop_s=2.0):
    """x264 at CRF quality, never above kbps on average (VBV maxrate), 709 tags, yuv420p, faststart."""
    a = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-maxrate", f"{int(kbps)}k",
         "-bufsize", f"{int(kbps * 1.5)}k", "-pix_fmt", "yuv420p", "-profile:v", "high", *COLOR]
    if fps:
        a += ["-g", str(int(round(fps * gop_s))), "-keyint_min", str(int(round(fps / 2)))]
    return a


def audio_args(kbps=128, rate=48000):
    return ["-c:a", "aac", "-b:a", f"{kbps}k", "-ar", str(rate), "-ac", "2"]


def fits(path, max_mb=44):
    return os.path.exists(path) and os.path.getsize(path) <= max_mb * MIB


def fit_mb(path, max_mb=44, keep=None, log=print, preset="slow"):
    """Re-encode path in place so it fits max_mb MiB (the original renamed to keep, e.g. 'final_hq.mp4', in the
    same folder). Returns {before, after, kbps} or None when the file already fits."""
    if fits(path, max_mb):
        return None
    inf = ff.info(path)
    before = inf["size"]
    kbps = budget_kbps(inf["duration"], max_mb)
    tmp = path + ".fit.mp4"
    log(f"ย่อไฟล์ {before / MIB:.0f} MB ให้ไม่เกิน {max_mb} MB ({kbps} kbps)")
    for _ in range(3):
        ff.run(["-i", path, "-map", "0:v:0", "-map", "0:a:0?", *video_args(kbps, preset=preset, fps=inf["fps"]),
                *audio_args(128, inf["sample_rate"] or 48000), "-movflags", "+faststart", tmp])
        if fits(tmp, max_mb):
            break
        kbps = int(kbps * 0.88)
    else:
        os.remove(tmp)
        raise RuntimeError(f"ย่อไฟล์ไม่ลงที่ {max_mb} MB")
    if keep:
        os.replace(path, os.path.join(os.path.dirname(path), keep))
    os.replace(tmp, path)
    return {"before": before, "after": os.path.getsize(path), "kbps": kbps}


def ssim(a, b, scale=None):
    """Mean SSIM of video a against reference b (same frame count expected). scale='540:960' to speed it up."""
    sc = f"scale={scale}:flags=bicubic," if scale else ""
    err = ff.run_stats(["-i", a, "-i", b, "-lavfi", f"[0:v]{sc}setpts=PTS-STARTPTS[x];[1:v]{sc}setpts=PTS-STARTPTS[y];"
                                                   "[x][y]ssim", "-f", "null", "-"])
    m = re.findall(r"All:([0-9.]+)", err)
    return float(m[-1]) if m else None
