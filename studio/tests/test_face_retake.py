"""A new face for one character ("ทำหน้าใหม่" on the Series page), offline with the fake meta.ai: the old photo is
kept, the character keeps its model id, the set-up job makes only that face and the series is ready again; the API
refuses a character with no face, unknown codes, and a series that is busy.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import os, shutil, sys, tempfile, unittest, warnings
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
if APP not in sys.path:
    sys.path.insert(0, APP)
os.environ["AC_FAKE_META"] = "1"  # never the real meta.ai from a test
_FF = os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "ffmpeg", "bin")
if os.path.isdir(_FF) and _FF not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _FF + os.pathsep + os.environ.get("PATH", "")

import studio  # noqa: E402
from studio.story import engine, fake_meta, prompting  # noqa: E402


def _clip(path, seconds=4):
    from studio.editkit import ff
    ff.run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24", "-f", "lavfi", "-i",
            "sine=frequency=220:sample_rate=44100", "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path])
    return path


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not on PATH")
class FaceRetake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock_dir = tempfile.mkdtemp(prefix="face-stock-")
        cls.stock = [_clip(os.path.join(cls.stock_dir, "s0.mp4"))]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.stock_dir, ignore_errors=True)

    def setUp(self):
        import catalog, drama, library
        warnings.simplefilter("ignore", ResourceWarning)  # library.py's sqlite handles are closed by the GC
        self.tmp = tempfile.mkdtemp(prefix="face-")
        self.jobs = os.path.join(self.tmp, "jobs")
        os.makedirs(self.jobs)
        self.queued, self.tasks, self.logs, self.made = [], {}, [], []
        glob_ = {"_drama_queue": lambda sid, job, n: self.queued.append((sid, job, n)) or f"t{len(self.queued)}",
                 "tasks": self.tasks, "JOBS": self.jobs}
        real_video = fake_meta.video

        def video(prompt, out_dir, photos=None, log=print):
            self.made.append(prompt)
            return real_video(prompt, out_dir, photos, log)
        ps = [mock.patch.object(drama, "SERIES_DIR", os.path.join(self.tmp, "series")),
              mock.patch.object(library, "PHOTOS", os.path.join(self.tmp, "models")),
              mock.patch.object(catalog, "DB", os.path.join(self.tmp, "catalog.db")),
              mock.patch.object(engine, "RUNNING", os.path.join(self.tmp, "running.json")),
              mock.patch.dict(studio.CTX, {"g": glob_}),
              mock.patch.object(engine.quota, "drama_allowed", lambda need=1: (True, "")),
              mock.patch.object(engine.settings, "get", lambda k, d=None: {}.get(k, d)),
              mock.patch.object(fake_meta, "_stock", lambda: list(self.stock)),
              mock.patch.object(fake_meta, "video", video),
              mock.patch.object(studio, "note", lambda *a, **k: None),
              mock.patch.object(engine, "note", lambda *a, **k: None)]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sid = self._series()

    def _series(self):
        """A ready series: A (ซอเยจิน) and B have faces, C was added later and has none."""
        import library
        sr = engine.new_series("kr_romance")
        sid = sr["id"]
        cast = [{"code": "A", "name": "ซอเยจิน", "role": "คู่หมั้น", "gender": "f", "voice": "soft polite",
                 "look": "Korean woman, 27, long straight black hair, white blouse and beige trench coat"},
                {"code": "B", "name": "ยุนแฮริน", "role": "นางเอก", "gender": "f", "voice": "bright",
                 "look": "Korean woman, 25, shoulder-length brown hair, cream knit sweater"},
                {"code": "C", "name": "มินซอจุน", "role": "เพื่อน", "gender": "m", "voice": "warm",
                 "look": "Korean man, 27, wavy medium-length brown hair, navy cardigan over white t-shirt"}]
        for c in cast:
            c["look_short"] = prompting.look_short(c["look"])
        faces = os.path.join(engine.sdir(sid), "faces")
        os.makedirs(faces, exist_ok=True)
        os.makedirs(library.PHOTOS, exist_ok=True)
        for c in cast[:2]:
            mid = library.save("model", {"name": c["name"], "look": c["look"], "face": 1, "kind": "drama"})
            for p in (os.path.join(library.PHOTOS, f"{mid}.jpg"), os.path.join(faces, f"{c['code']}.jpg")):
                with open(p, "wb") as f:
                    f.write(f"old face {c['code']}".encode())
            library.save("model", {**library.get("model", mid), "photo": f"{mid}.jpg"})
            c.update(model_id=mid, face=f"faces/{c['code']}.jpg")
        engine.update(sid, lambda s: s.update(stage="ready", cast=cast, episodes=[
            {"n": 1, "job": f"drama-{sid}-ep01", "status": "ผิดพลาด"}]))
        return sid

    def client(self):
        from flask import Flask
        from studio import routes
        import studio.series_api  # noqa: F401  (adds its routes to the blueprint)
        app = Flask("face-test")
        app.register_blueprint(routes.bp)
        return app.test_client()

    def run_setup(self, limit=10):
        job = engine.setup_job(self.sid)
        jd = os.path.join(self.jobs, job)
        os.makedirs(jd, exist_ok=True)
        for _ in range(limit):
            res = engine.step(jd, {"job": job, "series": self.sid, "n": 0}, self.logs.append)
            if not (isinstance(res, dict) and res.get("_next")):
                return res
        self.fail("the set-up job did not finish")

    def test_a_new_face_replaces_the_old_one_and_keeps_it(self):
        import library
        sid, c = self.sid, self.client()
        mid = engine.load(sid)["cast"][0]["model_id"]
        r = c.post(f"/api/studio/series/{sid}/face/A/retake", json={})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.queued[-1], (sid, engine.setup_job(sid), 0))
        sr = engine.load(sid)
        a = sr["cast"][0]
        self.assertEqual(sr["stage"], "faces")
        self.assertTrue(a["face_redo"])
        self.assertEqual(len(a["old_faces"]), 1)
        self.assertEqual(_bytes(engine.series_file(sid, a["old_faces"][0])), b"old face A")  # the old photo kept

        self.assertEqual(self.run_setup(), {"stage": "ready"})    # the series has an episode: no places pass
        sr = engine.load(sid)
        a, b, c3 = sr["cast"]
        self.assertEqual(sr["stage"], "ready")
        self.assertIn("long straight black hair", self.made[0])  # A's new face came first
        self.assertNotIn("face_redo", a)
        self.assertEqual(a["model_id"], mid)                        # shots keep pointing at the same model
        self.assertNotEqual(_bytes(library.photo_path(library.get("model", mid))), b"old face A")
        new = _bytes(os.path.join(engine.sdir(sid), "faces", "A.jpg"))
        self.assertNotEqual(new, b"old face A")
        self.assertEqual(_bytes(engine.face_ref(a)), new)          # what every shot attaches from now on
        self.assertEqual(_bytes(engine.face_ref(b)), b"old face B")  # B, who has a face, was left alone
        # the faces stage also makes the face a later-added character is still missing, as it always has
        self.assertEqual(len(self.made), 2)
        self.assertTrue(engine.has_face(c3))

    def test_guards(self):
        sid, c = self.sid, self.client()
        self.assertEqual(c.post(f"/api/studio/series/{sid}/face/C/retake", json={}).status_code, 409)  # no face
        for bad in ("Z", "AB", "a"):
            self.assertEqual(c.post(f"/api/studio/series/{sid}/face/{bad}/retake", json={}).status_code, 404, bad)
        job = f"drama-{sid}-ep01"
        self.tasks["x"] = {"kind": "drama", "args": {"job": job}, "status": "running"}
        r = c.post(f"/api/studio/series/{sid}/face/A/retake", json={})
        self.assertEqual(r.status_code, 409)                        # an episode is being made
        self.tasks["x"]["status"] = "error"
        self.tasks["y"] = {"kind": "drama", "args": {"job": engine.setup_job(sid)}, "status": "queued"}
        self.assertEqual(c.post(f"/api/studio/series/{sid}/face/A/retake", json={}).status_code, 409)
        self.assertFalse(engine.load(sid)["cast"][0].get("face_redo"))
        self.assertEqual(self.queued, [])


if __name__ == "__main__":
    unittest.main()
