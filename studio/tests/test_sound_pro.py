"""Production sound for the drama looks: foley slots and their made stand-ins, ambience beds per place, beds played on
a real-instrument kit, and the planner's rules that choose them. No ffmpeg needed except where a test writes a wav.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
if APP not in sys.path:
    sys.path.insert(0, APP)

import numpy as np  # noqa: E402

from studio import looks as L  # noqa: E402
from studio.editkit import kit, plan, render, sound  # noqa: E402
# imported while the tests load, before any test registers the blueprint (Flask then refuses new routes on it)
from studio import pages_api  # noqa: E402

SR = sound.SR


def noise(dur, amp=0.3, seed=0):
    x = np.random.default_rng(seed).standard_normal((int(dur * SR), 2)) * amp
    return x.astype(np.float32)


def db_of(x):
    return 20 * np.log10(max(sound._heard(x), 1e-9))


def sine(freq, dur, amp=0.5):
    t = np.arange(int(dur * SR)) / SR
    x = np.sin(2 * np.pi * freq * t) * amp
    return np.stack([x, x], 1).astype(np.float32)


class PhoneLevels(unittest.TestCase):
    def test_highpass_drops_rumble_keeps_the_rest_and_never_wraps(self):
        lo, mid = sine(20, 1.0), sine(1000, 1.0)
        self.assertLess(float(np.abs(sound.highpass(lo, 35.0)).max()), 0.2)
        self.assertGreater(float(np.abs(sound.highpass(mid, 35.0)).max()), 0.49)
        hit = np.zeros((SR, 2), np.float32)
        hit[:200] = 0.9  # a hit at the very start must not ring at the very end
        self.assertLess(float(np.abs(sound.highpass(hit, 35.0)[-2000:]).max()), 1e-3)
        self.assertEqual(sound.highpass(mid[:, 0], 35.0).shape, mid[:, 0].shape)

    def test_sub_bass_does_not_count_as_loud(self):
        sub, mid = sine(45, 0.5), sine(800, 0.5)
        self.assertAlmostEqual(sound._loud(sub), sound._loud(mid), delta=0.01)
        self.assertLess(sound._heard(sub), sound._heard(mid) / 8)  # 18 dB and more

    def test_a_low_made_twin_does_not_set_a_silent_target(self):
        sub, mid = sine(45, 0.5), sine(800, 0.5)
        self.assertAlmostEqual(sound._target("taiko", sub), sound.PHONE_FLOOR * sound._loud(sub), places=6)
        self.assertAlmostEqual(sound._target("impact", mid), sound._heard(mid), places=6)
        self.assertAlmostEqual(sound._target("cloth", None), sound.db(sound.LOUD["cloth"]), places=6)


class Tmp(unittest.TestCase):
    """Points the sound folders (app/sfx, app/ambience, app/music_kit and the caches) at an empty temp dir."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (sound.SFX_USER, sound.SFX_USER_CACHE, sound.AMB_DIR, kit.KIT_DIR)
        sound.SFX_USER = os.path.join(self.tmp, "sfx")
        sound.SFX_USER_CACHE = os.path.join(self.tmp, "cache")
        sound.AMB_DIR = os.path.join(self.tmp, "ambience")
        kit.KIT_DIR = os.path.join(self.tmp, "music_kit")
        kit._index.update(key=None, data={})

    def tearDown(self):
        sound.SFX_USER, sound.SFX_USER_CACHE, sound.AMB_DIR, kit.KIT_DIR = self.old
        kit._index.update(key=None, data={})
        kit._audio.clear()
        kit._pitched.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, folder, name, fn, x):
        d = os.path.join(self.tmp, folder, name)
        os.makedirs(d, exist_ok=True)
        sound.write_wav(os.path.join(d, fn), x)
        return os.path.join(d, fn)


class FoleySlots(Tmp):
    def test_every_foley_slot_is_a_known_name(self):
        for slot, _ in plan.FOLEY:
            self.assertIn(slot, sound.NAMES)

    def test_a_slot_with_no_file_plays_a_quiet_stand_in(self):
        x = sound.sfx("cloth", 0)
        self.assertTrue(len(x))
        self.assertAlmostEqual(db_of(x), sound.LOUD["cloth"], delta=1.0)  # a rustle, not a full swoosh
        self.assertLess(db_of(x), db_of(sound.made_sfx("swoosh")) - 6)

    def test_a_recorded_file_is_levelled_to_its_slot(self):
        self.put("sfx", "door", "slam.wav", noise(0.8, 0.6))
        x = sound.sfx("door", 0)
        self.assertAlmostEqual(db_of(x), sound.LOUD["door"], delta=1.0)
        self.assertEqual(sound.sfx_lead("door", x), 0.0)  # no made twin to line up with

    def test_an_unknown_name_is_refused(self):
        with self.assertRaises(KeyError):
            sound.sfx_event({"name": "nope", "at": 1.0})


def peak_hz(x):
    m = np.abs(np.fft.rfft(x[:, 0]))
    return float(np.argmax(m)) * SR / len(x)


class Tone(Tmp):
    """A look's tone keeps scary and heavy recordings out of a soft series (the romance series' first cut had
    thunder under a café scene, power whooshes on its scene changes and a horror sting on its cliffhanger)."""

    def test_what_a_file_name_says(self):
        k = sound.sound_kind
        self.assertEqual(k("sfx/stinger/pro_horrific_horror_moment_4.wav"), "horror")
        self.assertEqual(k("Rain_Thunder_Distant.wav"), "heavy")
        self.assertEqual(k("whoosh_power_02.wav"), "heavy")
        self.assertEqual(k("hard-hit.wav"), "heavy")
        self.assertEqual(k("Lightning strike.wav"), "heavy")     # not "light": gentle
        self.assertEqual(k("pro_pm_hd_source_39_door_close_long_creak_creaking.flac"), "heavy")
        self.assertEqual(k("white_noise_sweep.wav"), "")         # "white" is not a hit
        self.assertEqual(k("airy_whoosh.wav"), "gentle")
        self.assertEqual(k("Reverse Piano Rise.wav"), "gentle")
        self.assertEqual(k("whoosh_03.wav"), "")

    def test_which_files_a_tone_plays(self):
        fs = ["horror_sting.wav", "thunder.wav", "power_whoosh.wav", "airy_whoosh.wav", "whoosh_03.wav"]
        self.assertEqual(sound.tone_files(fs), fs)                              # product clips, old cut lists
        self.assertEqual(sound.tone_files(fs, "horror"), fs)
        self.assertEqual(sound.tone_files(fs, "drama"), fs[1:])
        self.assertEqual(sound.tone_files(fs, "soft"), ["airy_whoosh.wav"])     # the gentle one first
        self.assertEqual(sound.tone_files(fs, "soft", gentle_first=False), ["airy_whoosh.wav", "whoosh_03.wav"])
        self.assertEqual(sound.tone_files(fs[:3] + fs[4:], "soft"), ["whoosh_03.wav"])
        self.assertEqual(sound.tone_files(fs[:3], "soft"), [])                  # then the made effect plays

    def test_a_soft_look_never_picks_the_heavy_file(self):
        self.put("sfx", "whoosh", "whoosh_power_hit.wav", sine(300, 0.6))
        self.put("sfx", "whoosh", "whoosh_airy.wav", sine(1200, 0.6))
        got = {round(peak_hz(sound.sfx("whoosh", p))) for p in range(4)}
        self.assertEqual(len(got), 2)                                            # no tone: both take turns
        for p in range(4):
            self.assertAlmostEqual(peak_hz(sound.sfx("whoosh", p, "soft")), 1200, delta=20)
            self.assertAlmostEqual(peak_hz(sound.sfx_event({"name": "whoosh", "at": p + 0.25,
                                                            "tone": "soft"})[0]), 1200, delta=20)

    def test_a_soft_look_gets_a_made_door_not_a_creak(self):
        self.put("sfx", "door", "door_close_long_creak.wav", sine(500, 0.8))
        self.assertAlmostEqual(peak_hz(sound.sfx("door", 0)), 500, delta=20)
        self.assertTrue(np.allclose(sound.sfx("door", 0, "soft"), sound.standin("door")))

    def test_a_soft_look_gets_the_rain_without_thunder(self):
        self.put("ambience", "rain", "rain_thunder_close.wav", sine(200, 3.0, 0.2))
        self.put("ambience", "rain", "rain_on_window.wav", sine(900, 3.0, 0.2))
        self.assertEqual(len({round(peak_hz(sound.ambience("rain", 2.0, s))) for s in range(4)}), 2)
        for s in range(4):
            self.assertAlmostEqual(peak_hz(sound.ambience("rain", 2.0, s, "soft")), 900, delta=20)

    def test_the_looks_tones(self):
        self.assertEqual(L.load("drama_kdrama")["audio"]["tone"], "soft")
        self.assertEqual(L.load("drama_horror")["audio"]["tone"], "horror")
        self.assertIsNone(L.load("drama_palace")["audio"].get("tone"))          # the drama default
        self.assertEqual(L.load("drama_kdrama")["cuts"]["sfx_gain"], -20)  # 9 Dec: the owner's quieter transitions


class LibraryPage(Tmp):
    """The Library's sound effects: the foley names are listed and play, and every recorded file says where it came
    from (the sound kit writes a LICENSES.txt into each folder it fills)."""

    def setUp(self):
        super().setUp()
        self.old_made = sound.SFX_DIR
        sound.SFX_DIR = os.path.join(self.tmp, "made")
        from flask import Flask
        self.app = Flask("sound-test")

    def tearDown(self):
        sound.SFX_DIR = self.old_made
        super().tearDown()

    def licence(self, name, text):
        with open(os.path.join(self.tmp, "sfx", name, "LICENSES.txt"), "w", encoding="utf-8") as f:
            f.write(text)

    def call(self, view, *a):
        from werkzeug.exceptions import NotFound
        with self.app.test_request_context():
            try:
                r = view(*a)
            except NotFound:
                return 404, None
            code, body = r.status_code, (r.get_json() if r.is_json else None)
            r.close()
            return code, body

    def test_foley_names_and_sources(self):
        self.put("sfx", "cup", "mixkit-1.wav", noise(0.4, 0.5))
        self.put("sfx", "cup", "pro_clink.wav", noise(0.4, 0.5, 1))
        self.licence("cup", "The pro_*.flac files in this folder:\n- Sonniss GDC Game Audio Bundle licence\n")
        self.put("sfx", "gong", "pro_gong_f.wav", noise(0.4, 0.5, 2))
        self.licence("gong", "- VCSL (Versilian Community Sample Library): CC0 1.0\n")
        self.put("sfx", "door", "pro_slam.wav", noise(0.4, 0.5, 3))  # no LICENSES.txt: the kit's main source
        code, d = self.call(pages_api.assets_sfx)
        by = {s["id"]: s for s in d["sfx"]}
        self.assertTrue({slot for slot, _ in plan.FOLEY} <= set(by))
        self.assertEqual([f["src"] for f in by["cup"]["files"]], ["Mixkit", "Sonniss"])
        self.assertEqual(by["gong"]["files"][0]["src"], "VCSL (CC0)")
        self.assertEqual(by["door"]["files"][0]["src"], "Sonniss")
        self.assertEqual(by["sword"]["label"], "ดาบ")
        self.assertEqual(self.call(pages_api.assets_sfx_file, "cup")[0], 200)  # the quiet made stand-in
        self.assertTrue(os.path.exists(os.path.join(sound.SFX_DIR, "cup.wav")))
        self.assertEqual(self.call(pages_api.assets_sfx_recorded, "cup", 1)[0], 200)
        self.assertEqual(self.call(pages_api.assets_sfx_file, "nope")[0], 404)
        self.assertEqual(self.call(pages_api.assets_sfx_recorded, "cup", 5)[0], 404)


class Ambience(Tmp):
    def test_no_file_no_bed(self):
        self.assertIsNone(sound.ambience("palace_day", 5.0, 0))
        self.assertEqual(sound.ambience_files("../sfx"), [])

    def test_a_bed_loops_to_any_length_and_seeds_move_its_start(self):
        sr = SR
        ramp = np.linspace(-0.5, 0.5, 3 * sr, dtype=np.float32)
        self.put("ambience", "night", "a.wav", np.stack([ramp, ramp], 1))
        a = sound.ambience("night", 10.0, 0)
        self.assertEqual(a.shape, (10 * sr, 2))
        self.assertAlmostEqual(float(a[3 * sr, 0]), float(a[0, 0]), places=3)  # wrapped round
        b = sound.ambience("night", 10.0, 1)
        self.assertNotAlmostEqual(float(a[0, 0]), float(b[0, 0]), places=2)

    def test_muffle_keeps_the_lows_and_drops_the_highs(self):
        t = np.arange(2 * SR) / SR
        lo, hi = np.sin(2 * np.pi * 150 * t), np.sin(2 * np.pi * 8000 * t)
        y = sound.muffle(np.stack([lo + hi, lo + hi], 1).astype(np.float32))
        spec = np.abs(np.fft.rfft(y[:, 0]))
        f = np.fft.rfftfreq(len(y), 1 / SR)
        lo_a, hi_a = spec[np.argmin(abs(f - 150))], spec[np.argmin(abs(f - 8000))]
        self.assertGreater(lo_a / hi_a, 8)  # 8 kHz down by 18 dB and more

    def test_the_mix_track_crossfades_places_ducks_and_stops_on_the_freeze(self):
        self.put("ambience", "night", "n.wav", noise(4.0, 0.2, 1))
        self.put("ambience", "room", "r.wav", noise(4.0, 0.2, 2))
        n = 12 * SR
        am = {"segments": [{"bed": "night", "gain_db": 0.0, "muffle": False, "t0": 0.0, "t1": 5.0, "seed": 0},
                           {"bed": "room", "gain_db": -9.0, "muffle": True, "t0": 5.0, "t1": 12.0, "seed": 1},
                           {"bed": "rain", "gain_db": 0.0, "muffle": False, "t0": 12.0, "t1": 12.0, "seed": 2}],
              "gain_db": 0.0, "duck_db": -4.0, "stop": 10.0}
        x = render.ambience_track(am, np.zeros((n, 2), np.float32), n)
        self.assertEqual(x.shape, (n, 2))
        self.assertGreater(float(np.abs(x[2 * SR:3 * SR]).mean()), 0)
        self.assertEqual(float(np.abs(x[int(10.4 * SR):]).max()), 0.0)  # silent from the cliffhanger freeze on
        self.assertLess(float(np.abs(x[:100]).max()), float(np.abs(x[2 * SR:2 * SR + 100]).max()) + 1e-6)  # fades in
        # nothing installed for any segment: no track at all
        self.assertIsNone(render.ambience_track({"segments": [{"bed": "rain", "t0": 0, "t1": 3}]},
                                                np.zeros((n, 2), np.float32), n))


class Kit(Tmp):
    def make_kit(self):
        rows = []
        for m in (48, 60, 72):
            t = np.arange(int(1.5 * SR)) / SR
            x = np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t) * np.exp(-t * 2) * 0.5
            self.put("music_kit", "piano", f"p{m}.wav", np.stack([x, x], 1).astype(np.float32))
            rows.append({"f": f"piano/p{m}.wav", "midi": m, "vel": 4, "kind": "note"})
        with open(os.path.join(self.tmp, "music_kit", "kit.json"), "w", encoding="utf-8") as f:
            json.dump({"piano": rows}, f)

    def test_without_a_kit_the_made_bed_plays(self):
        self.assertEqual(kit.version(), "made")
        self.assertIsNone(kit.bed("romance", 6, 1))

    def test_a_mood_needing_a_missing_instrument_gives_none(self):
        self.make_kit()
        self.assertIsNone(kit.bed("palace", 6, 1))  # needs the zither and the bass drum

    def test_a_bed_from_the_kit(self):
        self.make_kit()
        self.assertTrue(kit.version().startswith("kit"))
        x = kit.bed("romance", 8, 1)
        self.assertEqual(x.shape, (8 * SR, 2))
        self.assertTrue(np.isfinite(x).all())
        self.assertLessEqual(float(np.abs(x).max()), 0.81)
        self.assertGreater(float(np.abs(x[2 * SR:6 * SR]).mean()), 1e-3)
        n = kit.note("piano", 62)
        self.assertLess(len(n), len(kit.note("piano", 60)))  # pitched up from 60: shorter


class PlaceRules(unittest.TestCase):
    def test_places(self):
        cases = [
            ({"name": "ห้องวิวาห์จวนแม่ทัพ", "desc": "bridal chamber in a general's mansion, red candles, night time"},
             "ancient", ("night", True)),
            ({"name": "เรือนใหญ่", "desc": "main hall of a general's mansion, daytime"}, "ancient", ("palace_day", True)),
            ({"name": "สวนดอกเหมย", "desc": "plum blossom garden, small pavilion, daytime"}, "ancient", ("palace_day", False)),
            ({"name": "ร้านกาแฟ", "desc": "cozy cafe, afternoon"}, "modern", ("room", False)),
            ({"name": "", "desc": "abandoned graveyard at night"}, "modern", ("eerie", False)),
            ({"name": "ห้องทำงาน", "desc": "modern office, rain on the window, night"}, "modern", ("night_rain", True)),
            ({"name": "ลานวัด", "desc": "temple courtyard, morning"}, "modern", ("temple_th", False)),
            ({"name": "", "desc": "mountain temple courtyard, morning mist"}, "ancient", ("mystic", False)),
            ({"name": "", "desc": "candlelit study at dusk"}, "modern", ("room", False)),  # a candle is not a fire
        ]
        for loc, era, (bed, muffled) in cases:
            got = plan.amb_for(loc, "room", era)
            self.assertEqual((got["bed"], got["muffle"]), (bed, muffled), loc["desc"])
            if muffled:
                self.assertLess(got["gain_db"], -2)  # further away than the same bed outdoors

    def test_unknown_place_takes_the_default_or_nothing(self):
        self.assertEqual(plan.amb_for({"name": "", "desc": "a blank studio"}, "tension")["bed"], "tension")
        self.assertIsNone(plan.amb_for({"name": "", "desc": "a blank studio"}, None))


class ActionRules(unittest.TestCase):
    def test_actions(self):
        cases = {
            "he draws his sword and points it at her": "sword",
            "she slams the door shut": "door",
            "the door bursts open": "door",
            "kicks the door open": "door",
            "he slaps her across the face": "kungfu",
            "elder sister slides the cup toward her sister, calm face": "cup",
            "she unrolls the imperial decree": "paper",
            "lightning flashes outside the window": "thunder",
            "younger sister steps back with trembling hands": "cloth",
            "standing at the open door, crowd waiting outside": None,  # an open door does not move
            "poison cup in front of her on the tray": None,             # nobody touches the cup
            "cold stare into the camera": None,
            "": None,
        }
        for text, slot in cases.items():
            self.assertEqual(plan.foley_for(text), slot, text)


class PlanAmbience(unittest.TestCase):
    def shots(self, locs, dur=3.0):
        out, t = [], 0.0
        for i, loc in enumerate(locs):
            out.append({"i": i, "loc": loc, "t0": t, "dur": dur, "cliff": None})
            t += dur
        out[-1]["cliff"] = {"at": t - 1.0, "freeze": 1.0}
        return out

    def test_runs_merge_and_the_bed_stops_on_the_freeze(self):
        sr = {"era": "ancient", "locs": {"L1": {"name": "สวน", "desc": "garden, daytime"},
                                         "L2": {"name": "ห้องนอน", "desc": "bedroom, night time"}}}
        am = plan.plan_ambience(self.shots(["L1", "L1", "L2", "L1"]), {"default": "room"}, sr, {}, 1)
        segs = am["segments"]
        self.assertEqual([s["bed"] for s in segs], ["palace_day", "night", "palace_day"])
        self.assertEqual((segs[0]["t0"], segs[0]["t1"]), (0.0, 6.0))
        self.assertTrue(segs[1]["muffle"])
        self.assertEqual(am["stop"], 11.0)
        self.assertEqual(len({s["seed"] for s in segs}), 3)

    def test_episode_locations_and_the_look_default(self):
        ep = {"locations": {"L1": "dark forest at night"}}
        am = plan.plan_ambience(self.shots(["L1", None]), {"default": "eerie"}, {}, ep, 2)
        self.assertEqual([s["bed"] for s in am["segments"]], ["night", "eerie"])

    def test_no_ambience_in_the_look(self):
        self.assertIsNone(plan.plan_ambience(self.shots(["L1"]), None, {}, {}, 1))


class LookAudio(unittest.TestCase):
    def test_drama_looks_have_sound_design_and_classic_stays_plain(self):
        base = L.load("drama_palace")["audio"]
        self.assertEqual(base["ambience"]["default"], "palace_day")
        self.assertEqual(base["ambience"]["duck_db"], -4)  # inherited from the base look
        self.assertTrue(base["foley"])
        self.assertEqual(L.load("drama_palace")["beats"]["TWIST"]["sfx2"], "boom")
        cl = L.load("drama_classic")["audio"]
        self.assertIsNone(cl["ambience"])
        self.assertFalse(cl["foley"])
        self.assertIsNone(cl["cliff_riser"])
        self.assertIsNone(L.load("drama_comedy")["audio"]["cliff_riser"])
        for lid in ("drama_base", "drama_palace", "drama_horror", "drama_mystery", "drama_cn_power"):
            for b in (L.load(lid).get("beats") or {}).values():
                for k in ("sfx", "sfx2"):
                    if (b or {}).get(k):
                        self.assertIn(b[k], sound.NAMES, (lid, k))


if __name__ == "__main__":
    unittest.main()
