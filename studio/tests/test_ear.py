"""Sound the ear can live with. On 9 Dec 2026 the owner found the opening of ร่มคันเดียวของประธาน "แสบหู", the
transitions too loud, and asked for the vocal song softly under the whole episode. Here: the BS.1770 meter, effects
kept under ceilings against the clip's own speech (sound.tame, only for a look with audio.fx_ear), and the song bed
(plan.plan_song_bed, render.song_bed_track), only in the Korean look for now (the owner's choice)."""
import json, os, shutil, tempfile, unittest
from unittest import mock

import numpy as np

from studio import looks as L
from studio.editkit import plan, render, songs, sound

SR = sound.SR


def sine(freq, dur, amp=0.5):
    t = np.arange(int(dur * SR)) / SR
    x = np.sin(2 * np.pi * freq * t) * amp
    return np.stack([x, x], 1).astype(np.float32)


def noise_band(dur, lo, hi, amp, seed=0):
    x = np.random.default_rng(seed).standard_normal(int(dur * SR))
    x = sound._spectral(x, lambda f: ((f >= lo) & (f <= hi)).astype(np.float64))
    x = x / max(1e-9, float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))) * amp
    return np.stack([x, x], 1).astype(np.float32)


def speech(dur, on, amp=0.1, seed=1):
    """Noise in the voice's band (200-3000 Hz) where someone 'speaks' ([(a, b), ...]), silence elsewhere."""
    x = np.zeros((int(dur * SR), 2), np.float32)
    for k, (a, b) in enumerate(on):
        i = int(a * SR)
        seg = noise_band(b - a, 200, 3000, amp, seed + k)
        x[i:i + len(seg)] = seg
    return x


def level(x, a, b):
    """Median momentary loudness of x between a and b seconds."""
    m = sound.momentary(x)
    t = np.arange(len(m)) * 0.1 + 0.2
    return float(np.median(m[(t >= a) & (t <= b)]))


class Meter(unittest.TestCase):
    def test_a_sine_reads_its_known_loudness(self):
        x = sine(997, 2.0, 0.5)  # -6.02 dBFS in both channels: -6.02 LUFS by BS.1770
        self.assertAlmostEqual(float(np.median(sound.momentary(x))), -6.02, delta=0.3)
        self.assertAlmostEqual(sound._gated(sound.momentary(x)), -6.02, delta=0.3)
        x[:, 1] = 0.0            # one channel: 3 dB less
        self.assertAlmostEqual(float(np.median(sound.momentary(x))), -9.03, delta=0.3)

    def test_the_ear_hears_treble_more_than_bass(self):
        lo, hi = sound.momentary(sine(100, 1.0)).max(), sound.momentary(sine(4000, 1.0)).max()
        self.assertGreater(hi - lo, 3.0)
        self.assertLess(sound.bright(sine(500, 1.0)).max(), -40.0)          # nothing in the 2-8 kHz band
        self.assertAlmostEqual(float(sound.bright(sine(4000, 1.0)).max()), -6.7, delta=0.5)

    def test_speech_ref_is_the_speech_not_the_pauses(self):
        x = speech(12.0, [(1.0, 4.0), (6.0, 10.0)])
        D, Db = sound.speech_ref(x)
        self.assertAlmostEqual(D, level(x, 2.0, 3.5), delta=1.0)
        self.assertLess(Db, D)                                             # speech is not mostly treble
        self.assertEqual(sound.speech_ref(np.zeros((SR * 3, 2), np.float32)), (-18.0, -30.0))  # nobody speaks
        self.assertEqual(sound.speech_ref(None), (-18.0, -30.0))


class Tame(unittest.TestCase):
    ref = (-20.0, -32.0)

    def test_a_sparkle_loses_its_sting_and_stays_under_its_ceilings(self):
        clip = noise_band(0.6, 3000, 9000, 0.3)  # a bright chime-like burst, far too loud
        x, info = sound.tame(clip, "sparkle", -6.0, self.ref)
        lu, br = sound.FX_CEIL["sparkle"]
        self.assertLess(info["shelf"], -0.05)
        self.assertLessEqual(float(sound.momentary(x).max()), self.ref[0] + lu + 0.3)
        self.assertLessEqual(float(sound.bright(x).max()), self.ref[1] + br + 0.3)
        self.assertLessEqual(info["cut"], 0.0)

    def test_a_low_hit_keeps_its_shape_and_only_comes_down(self):
        clip = sine(60, 0.4, 0.8)
        x, info = sound.tame(clip, "impact", 0.0, self.ref)
        self.assertEqual(info["shelf"], 0.0)                               # no treble to take away
        self.assertLess(info["cut"], -10.0)                                # far over D - 4: lowered as a whole
        self.assertAlmostEqual(float(sound.momentary(x).max()), self.ref[0] + sound.FX_CEIL["impact"][0], delta=0.3)
        r = float((x * clip).sum() / (clip * clip).sum())                 # one gain for the whole of it
        self.assertTrue(np.allclose(x, clip * r, atol=1e-6))
        self.assertAlmostEqual(20 * np.log10(r), info["cut"], delta=0.01)

    def test_a_quiet_effect_is_left_as_the_look_set_it(self):
        clip = noise_band(0.5, 300, 4000, 0.3)
        x, info = sound.tame(clip, "whoosh", -45.0, self.ref)
        self.assertEqual((info["cut"], info["shelf"]), (0.0, 0.0))
        self.assertTrue(np.allclose(x, clip * sound.db(-45.0), atol=1e-7))

    def test_never_louder_than_the_look_set_it(self):
        for k, name in enumerate(["sparkle", "riser", "whoosh", "ting", "stinger", "door", "unknown"]):
            clip = noise_band(0.5, 100 + 200 * k, 9000, 0.05 + 0.1 * k, seed=k)
            for g in (-30.0, -10.0, 0.0):
                x, _ = sound.tame(clip, name, g, self.ref)
                self.assertLessEqual(float(sound.momentary(x).max()),
                                     float(sound.momentary(clip * sound.db(g)).max()) + 0.05, (name, g))
        self.assertEqual(sound.tame(np.zeros((0, 2), np.float32), "pop", -10, self.ref)[1]["cut"], 0.0)


class Mixer(unittest.TestCase):
    """The ear only for a look that asks for it: without audio.fx_ear the mix is the one it always was."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ear_test_")
        self.voice = speech(6.0, [(0.5, 2.5), (3.5, 5.5)], amp=0.1)
        sound.write_wav(os.path.join(self.tmp, "v.wav"), self.voice)
        self.p = [mock.patch.object(sound, "SFX_USER", os.path.join(self.tmp, "sfx")),
                  mock.patch.object(sound, "SFX_DIR", os.path.join(self.tmp, "made")),
                  mock.patch.object(sound, "loudnorm", lambda src, dst, *a, **k: shutil.copyfile(src, dst))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mix(self, ear):
        cl = {"fps": 24, "frames": 6 * 24, "voice": {"src": "v.wav"}, "music": None,
              "sfx": [{"name": "sparkle", "at": 1.0, "gain": -6.0}, {"name": "whoosh", "at": 3.0, "gain": -6.0}],
              "audio": {"target_lufs": -14.0, **({"fx_ear": True} if ear else {})}}
        cache = os.path.join(self.tmp, "cache_on" if ear else "cache_off")
        _, _, stats = render.mix(self.tmp, cl, cache, lambda *a: None)
        return sound.read_audio(os.path.join(cache, "mix_raw.wav")), stats, cl

    def test_without_the_ear_the_mix_is_unchanged(self):
        got, stats, cl = self._mix(False)
        want = render._fade_edges(sound.read_audio(os.path.join(self.tmp, "v.wav")), 96)
        want = np.pad(want, ((0, max(0, len(got) - len(want))), (0, 0)))[:len(got)]
        for e in cl["sfx"]:
            clip, at = sound.sfx_event(e)
            sound.place(want, clip, at, e["gain"])
        fo = int(min(0.45, len(want) / SR / 6) * SR)
        want[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)[:, None]
        pk = float(np.abs(want).max())
        if pk > 0.97:
            want *= 0.97 / pk
        p = os.path.join(self.tmp, "want.wav")
        sound.write_wav(p, want)
        self.assertTrue(np.array_equal(sound.read_audio(p), got))
        self.assertNotIn("fx_tamed", stats)

    def test_with_the_ear_the_sparkle_comes_down(self):
        off, _, _ = self._mix(False)
        on, stats, _ = self._mix(True)
        v = sound.read_audio(os.path.join(self.tmp, "v.wav"))[:len(on)]
        sp = slice(int(0.9 * SR), int(1.6 * SR))
        e_off = float(np.mean((off[sp] - v[sp]) ** 2))
        e_on = float(np.mean((on[sp] - v[sp]) ** 2))
        self.assertLess(10 * np.log10(e_on / e_off), -6.0)
        self.assertGreaterEqual(stats["fx_tamed"], 1)
        self.assertLessEqual(stats["fx_max_lu"], -6.0 + 0.3)  # the loosest ceiling of these two (whoosh -14)


class SongBedFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bed_test_")
        self.dir = os.path.join(self.tmp, "songs")
        os.makedirs(os.path.join(self.dir, "ko"))
        # a 'song' with a quiet verse and a chorus 6 dB louder from 12 s: the bed must not climb with it
        x = noise_band(40.0, 120, 8000, 0.08, seed=7)
        x[int(12 * SR):] *= sound.db(6.0)
        sound.write_wav(os.path.join(self.dir, "ko", "bed.wav"), x)
        self.entries = [{"id": "ko-bed", "file": "ko/bed.wav", "title": "Bed", "lang": "ko", "mood": ["rain"],
                         "credit": "음악: Bed, CC BY 4.0", "vocal": True, "dur": 40.0}]
        with open(os.path.join(self.dir, "songs.json"), "w", encoding="utf-8") as f:
            json.dump({"songs": self.entries}, f, ensure_ascii=False)
        self.p = [mock.patch.object(songs, "SONGS_DIR", self.dir),
                  mock.patch.object(songs, "MANIFEST", os.path.join(self.dir, "songs.json")),
                  mock.patch.object(plan, "CACHE", os.path.join(self.tmp, "cache")),
                  mock.patch.object(songs, "scan_vocals", lambda *a, **k: [])]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class SongBedPlan(SongBedFixture):
    BC = {"from": 0.0, "fade_in": 2.0, "pause_lu": -10, "under_lu": -20, "carve_db": -6}

    def test_the_bed_runs_from_the_start_into_the_cliffhanger_hit(self):
        song = {"id": "ko-bed", "start": 20.0, "at": 30.25, "dur": 9.75}
        bed = plan.plan_song_bed(self.BC, song, 30.0)
        self.assertEqual(bed, {"id": "ko-bed", "start": 0.0, "at": 0.0, "dur": 30.5, "fade_in": 2.0,
                               "pause_lu": -10.0, "under_lu": -20.0, "carve_db": -6.0})
        self.assertEqual(plan.plan_song_bed(dict(self.BC, **{"from": 12.0}), song, 30.0)["dur"], 27.5)  # song ends
        self.assertEqual(plan.plan_song_bed(dict(self.BC, speech_below=8), song, 30.0)["speech_below"], 8.0)

    def test_no_bed_without_a_bed_a_song_a_cliffhanger_or_room(self):
        song = {"id": "ko-bed"}
        self.assertIsNone(plan.plan_song_bed(None, song, 30.0))
        self.assertIsNone(plan.plan_song_bed(self.BC, None, 30.0))
        self.assertIsNone(plan.plan_song_bed(self.BC, song, None))
        self.assertIsNone(plan.plan_song_bed(self.BC, song, 3.0))                         # too short to be a bed
        self.assertIsNone(plan.plan_song_bed(dict(self.BC, **{"from": 36.0}), song, 30.0))  # nothing left of it

    def test_the_ending_starts_on_a_line_the_bed_has_not_played(self):
        e = np.full(1000, 1.0, np.float32)
        e[600:700] = 9.0
        lines = [[20.0, 29.0], [30.0, 39.0], [60.0, 66.0], [66.5, 72.0], [80.0, 82.0]]
        self.assertAlmostEqual(songs.sung_start(lines, e, 9.0, 100.0), 59.2, places=1)
        self.assertAlmostEqual(songs.sung_start(lines, e, 9.0, 100.0, after=62.0), 65.7, places=1)
        self.assertAlmostEqual(songs.sung_start(lines, e, 9.0, 100.0, after=95.0), 59.2, places=1)  # none left
        s = dict(songs.by_id("ko-bed"), vocals=[[4.0, 10.0], [21.0, 24.0]])
        cache = os.path.join(self.tmp, "cache")
        self.assertTrue(3.2 <= songs.hook_at(s, 5.0, cache) <= 4.0)
        self.assertTrue(20.2 <= songs.hook_at(s, 5.0, cache, after=15.0) <= 21.0)  # its own cache entry


class Leveller(unittest.TestCase):
    def test_a_master_at_any_level_lands_on_the_target_and_a_chorus_does_not_climb(self):
        for amp in (0.02, 0.3):  # a quiet file and a loud modern master
            x = noise_band(20.0, 120, 8000, amp, seed=3)
            x[int(10 * SR):] *= sound.db(6.0)                              # the chorus, 6 dB up
            y = sound.level_to(x, -30.0)
            self.assertAlmostEqual(level(y, 2.0, 8.0), -30.0, delta=1.5, msg=amp)
            self.assertAlmostEqual(level(y, 13.0, 19.0), -30.0, delta=1.5, msg=amp)
        self.assertTrue(np.array_equal(sound.level_to(np.zeros((SR, 2), np.float32), -30.0), np.zeros((SR, 2))))


class SongBedMix(SongBedFixture):
    def _bed(self, dlg, **kw):
        sb = dict({"id": "ko-bed", "start": 0.0, "at": 0.0, "dur": 30.0, "fade_in": 0.5, "pause_lu": -10.0,
                   "under_lu": -20.0, "carve_db": -6.0}, **kw)
        n = len(dlg)
        ref = sound.speech_ref(dlg)
        return render.song_bed_track(dlg, ref, sb, n, np.ones(n, np.float32), os.path.join(self.tmp, "c")), ref

    def test_thin_under_the_words_and_up_in_the_pauses(self):
        dlg = speech(30.0, [(3.0, 8.0), (14.0, 20.0)], amp=0.1)
        bed, (D, _) = self._bed(dlg)
        self.assertLessEqual(level(bed, 4.0, 7.5), D - 18.0)       # under the first line (the verse)
        self.assertLessEqual(level(bed, 15.0, 19.5), D - 18.0)     # under the second (the louder chorus)
        self.assertAlmostEqual(level(bed, 9.5, 12.5), D - 10.0, delta=2.0)   # a pause
        self.assertAlmostEqual(level(bed, 22.0, 28.0), D - 10.0, delta=2.0)  # the chorus in a pause: no climb
        st = render.bed_stats(dlg, bed, (D, 0.0))
        self.assertGreaterEqual(st["bed_under_lu"], 18.0)
        self.assertAlmostEqual(st["bed_pause_lu"], -10.0, delta=2.0)

    def test_room_tone_is_not_speech_and_a_subtitled_whisper_is(self):
        # a generated shot's room tone runs ~15 LU under its voices all through; a whisper is about as quiet
        dlg = speech(30.0, [(3.0, 8.0), (14.0, 20.0)], amp=0.1)
        dlg += noise_band(30.0, 100, 6000, 0.1 * sound.db(-15.0), seed=9)
        dlg += speech(30.0, [(22.0, 25.0)], amp=0.1 * sound.db(-16.0), seed=11)
        D = sound.speech_ref(dlg)[0]
        bed, _ = self._bed(dlg)
        self.assertAlmostEqual(level(bed, 9.5, 12.5), D - 10.0, delta=2.0)        # room tone: the song comes up
        self.assertGreater(level(bed, 22.5, 24.5), D - 15.0)                       # a whisper nobody marked...
        sb = {"id": "ko-bed", "start": 0.0, "at": 0.0, "dur": 30.0, "fade_in": 0.5, "pause_lu": -10.0,
              "under_lu": -20.0, "carve_db": -6.0}
        n = len(dlg)
        said = render.song_bed_track(dlg, sound.speech_ref(dlg), sb, n, np.ones(n, np.float32), self.tmp,
                                     lines=[{"s": 3.0, "e": 8.0}, {"s": 14.0, "e": 20.0}, {"s": 22.0, "e": 25.0}])
        self.assertLessEqual(level(said, 22.5, 24.5), D - 18.0)                    # ...the subtitle keeps it down

    def test_the_words_band_is_lowered_under_speech(self):
        dlg = speech(30.0, [(3.0, 8.0), (14.0, 20.0)], amp=0.1)
        bed, _ = self._bed(dlg)
        plain, _ = self._bed(dlg, carve_db=0.0)

        def tilt(x, a, b):  # 1.5-3 kHz against 200-600 Hz, in dB
            seg = x[int(a * SR):int(b * SR)]
            m = 10 * np.log10(np.mean(sound.band(seg, 1500, 3000) ** 2) + 1e-20)
            return m - 10 * np.log10(np.mean(sound.band(seg, 200, 600) ** 2) + 1e-20)

        self.assertLess(tilt(bed, 4.0, 7.5) - tilt(plain, 4.0, 7.5), -3.0)        # carved under the line
        self.assertAlmostEqual(tilt(bed, 10.0, 12.5), tilt(plain, 10.0, 12.5), delta=0.5)  # whole in the pause

    def test_a_song_gone_from_the_folder_gives_no_bed(self):
        dlg = speech(10.0, [(1.0, 3.0)])
        said = []
        sb = {"id": "ko-gone", "start": 0.0, "at": 0.0, "dur": 9.0}
        self.assertIsNone(render.song_bed_track(dlg, (-20.0, -30.0), sb, len(dlg), np.ones(len(dlg), np.float32),
                                                self.tmp, said.append))
        self.assertTrue(said)


class Duck(unittest.TestCase):
    def test_speech_frames_against_a_floor(self):
        x = speech(4.0, [(1.0, 2.0)], amp=0.1)
        on = sound.speech_frames(x, -30.0)
        self.assertEqual(len(on), 200)
        self.assertGreater(on[55:95].mean(), 0.95)
        self.assertEqual(on[:40].sum() + on[110:].sum(), 0.0)

    def test_hold_and_lead_are_off_by_default(self):
        dlg = speech(6.0, [(1.0, 2.0), (2.15, 3.0), (4.0, 5.0)])
        old = sound.duck_curve(dlg, -10.0)
        self.assertTrue(np.array_equal(old, sound.duck_curve(dlg, -10.0, hold=0.0, lead=0.0)))
        held = sound.duck_curve(dlg, -10.0, hold=0.35, lead=0.12)
        gap = slice(int(2.02 * SR), int(2.13 * SR))
        self.assertGreater(float(old[gap].max()), float(held[gap].max()) + 0.05)  # no swell between words
        pre = int(3.97 * SR)
        self.assertLess(float(held[pre]), float(old[pre]) - 0.05)                 # down before the line

    def test_music_auto_is_the_old_automation(self):
        n = 20 * SR
        mu = {"dips": [5.0, 9.0], "stop": 15.0, "resume": 16.0}
        auto = np.ones(n, np.float32)
        sr = SR

        def ramp(a, b, v0, v1):
            a, b = max(0, int(a * sr)), min(n, int(b * sr))
            if b > a:
                auto[a:b] *= np.linspace(v0, v1, b - a, dtype=np.float32)

        for t in mu["dips"]:  # the mixer's automation as it was before 9 Dec, inline
            ramp(t - 0.12, t - 0.02, 1.0, 0.25)
            auto[int(max(0, t - 0.02) * sr):int(min(n / sr, t + 0.45) * sr)] *= 0.25
            ramp(t + 0.45, t + 1.1, 0.25, 1.0)
        s = mu["stop"]
        ramp(s - 0.05, s + 0.2, 1.0, 0.0)
        auto[int(min(n, (s + 0.2) * sr)):] = 0.0
        a, b = int(mu["resume"] * sr), min(n, int((mu["resume"] + 0.9) * sr))
        auto[a:b] = np.linspace(0, 0.7, b - a, dtype=np.float32)
        auto[b:] = 0.7
        fo = int(min(1.2, n / sr / 4) * sr)
        auto[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)
        self.assertTrue(np.array_equal(render.music_auto(mu, n), auto))
        self.assertAlmostEqual(float(render.music_auto(mu, n, dip=0.5)[int(5.2 * SR)]), 0.5, places=5)


class Looks(unittest.TestCase):
    def test_only_the_korean_look_has_the_ear_and_the_bed(self):
        for lk in L.all_looks():
            au = L.load(lk["id"]).get("audio") or {}
            if lk["id"] == "drama_kdrama":
                continue
            self.assertFalse(au.get("fx_ear"), lk["id"])
            self.assertNotIn("bed", au.get("song") or {}, lk["id"])
        k = L.load("drama_kdrama")
        self.assertTrue(k["audio"]["fx_ear"])
        self.assertLessEqual(k["audio"]["song"]["bed"]["under_lu"], -18)
        # the sparkle no longer carries the -8 dB its parent set for an impact, the risers not the boom's -7
        self.assertEqual((k["beats"]["HOOK"]["sfx"], k["beats"]["HOOK"]["sfx_gain"]), ("sparkle", -18))
        self.assertEqual((k["beats"]["TWIST"]["sfx"], k["beats"]["TWIST"]["sfx_gain"]), ("riser", -16))
        self.assertEqual(k["beats"]["CONFLICT"]["sfx_gain"], -18)
        self.assertEqual(k["cards"]["title"]["sfx_gain"], -18)
        self.assertEqual(k["cards"]["name"]["sfx_gain"], -16)
        self.assertEqual(k["cuts"]["sfx_gain"], -20)


if __name__ == "__main__":
    unittest.main()
