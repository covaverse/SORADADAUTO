"""Picking frames from meta.ai clips.

best_face  a character's reference photo: among frames 1-4 s into the portrait clip, the one with a single clear
           face, scored by detector confidence x face size x sharpness (variance of the Laplacian on the face)
emptiest   a place's still for later shots: the frame with the least face area (ideally none), sharpest first;
           attaching a place photo with people in it makes meta.ai copy those people"""
import os

import numpy as np


def _model():
    import pipeline
    p = os.path.join(os.path.dirname(os.path.abspath(pipeline.__file__)), "face_yunet.onnx")
    return np.frombuffer(open(p, "rb").read(), np.uint8) if os.path.exists(p) else None


def _frames(video, t0, t1, step):
    import cv2
    cap = cv2.VideoCapture(video)
    dur = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / (cap.get(cv2.CAP_PROP_FPS) or 24)
    t1 = min(t1, dur - 0.05) if dur else t1
    t = t0
    while t <= t1 + 1e-6:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if ok:
            yield t, fr
        t += step
    cap.release()


class _Detector:
    def __init__(self):
        self.buf = _model()
        self.yn = None
        self.size = None

    def faces(self, fr):
        """[(x, y, w, h, score)] in the frame's own pixels."""
        import cv2
        if self.buf is None:
            return []
        h, w = fr.shape[:2]
        scale = 480 / h
        small = cv2.resize(fr, (int(w * scale), 480))
        size = (small.shape[1], small.shape[0])
        if self.yn is None or self.size != size:
            self.yn = cv2.FaceDetectorYN.create("onnx", self.buf, np.zeros(0, np.uint8), size, 0.6)
            self.size = size
        _, f = self.yn.detect(small)
        if f is None:
            return []
        return [(r[0] / scale, r[1] / scale, r[2] / scale, r[3] / scale, float(r[-1])) for r in f]


def sharpness(gray):
    import cv2
    return float(cv2.Laplacian(gray, cv2.CV_64F).var()) if gray.size else 0.0


def best_face(video, out, t0=1.0, t1=4.0, step=0.2):
    """Write the best single-face frame to out. -> {t, score, faces} or None when no frame shows one face."""
    import cv2
    det = _Detector()
    best = None
    for t, fr in _frames(video, t0, t1, step):
        fs = det.faces(fr)
        if not fs:
            continue
        fs.sort(key=lambda r: -r[2] * r[3])
        x, y, w, h, conf = fs[0]
        if len(fs) > 1 and fs[1][2] * fs[1][3] > 0.25 * w * h:  # a second real face: not a portrait
            continue
        H, W = fr.shape[:2]
        x0, y0 = max(0, int(x)), max(0, int(y))
        crop = cv2.cvtColor(fr[y0:int(y + h), x0:int(x + w)], cv2.COLOR_BGR2GRAY)
        sh = sharpness(crop)
        # a face 25-45 % of the frame height is the sweet spot; centred is better
        size = min(1.0, (h / H) / 0.3)
        centre = 1.0 - min(0.5, abs((x + w / 2) / W - 0.5))
        score = conf * size * centre * np.log1p(sh)
        if best is None or score > best[0]:
            best = (score, t, fr, len(fs))
    if best is None:
        return None
    cv2.imwrite(out, best[2], [cv2.IMWRITE_JPEG_QUALITY, 93])
    return {"t": round(best[1], 2), "score": round(float(best[0]), 3), "faces": best[3]}


def emptiest(video, out, t0=0.3, t1=None, step=0.4):
    """Write the frame with the least face area to out. -> {t, face_area} (area as a share of the frame)."""
    import cv2
    det = _Detector()
    best = None
    for t, fr in _frames(video, t0, t1 if t1 is not None else 9.0, step):
        H, W = fr.shape[:2]
        area = sum(w * h for _, _, w, h, _ in det.faces(fr)) / float(W * H)
        sh = sharpness(cv2.cvtColor(cv2.resize(fr, (W // 4, H // 4)), cv2.COLOR_BGR2GRAY))
        key = (round(area, 3), -sh)
        if best is None or key < best[0]:
            best = (key, t, fr)
    if best is None:
        return None
    cv2.imwrite(out, best[2], [cv2.IMWRITE_JPEG_QUALITY, 92])
    return {"t": round(best[1], 2), "face_area": best[0][0]}
