"""Licensed vocal songs: the manifest, the pick, the hook, the clip, where an episode plays one, and the credits."""
import json, os, shutil, tempfile, unittest
from unittest import mock

import numpy as np

from studio.editkit import plan, songs, sound
from studio.story import engine


def _wav(path, sec=30.0, loud=(12.0, 20.0), gap=(11.6, 11.9), seed=3):
    """Quiet noise with a loud stretch (the 'chorus') and a near-silent breath just before it."""
    rng = np.random.default_rng(seed)
    n = int(sec * sound.SR)
    x = rng.normal(0, 0.01, (n, 2)).astype(np.float32)
    a, b = int(loud[0] * sound.SR), int(loud[1] * sound.SR)
    x[a:b] = rng.normal(0, 0.25, (b - a, 2))
    x[int(gap[0] * sound.SR):int(gap[1] * sound.SR)] = 0.0
    sound.write_wav(path, x)


class SongsFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="songs_test_")
        self.dir = os.path.join(self.tmp, "songs")
        os.makedirs(os.path.join(self.dir, "ko"))
        os.makedirs(os.path.join(self.dir, "zh"))
        _wav(os.path.join(self.dir, "ko", "one.wav"))
        _wav(os.path.join(self.dir, "ko", "two.wav"), seed=4)
        _wav(os.path.join(self.dir, "zh", "three.wav"), seed=5)
        with open(os.path.join(self.tmp, "outside.wav"), "wb") as f:
            f.write(b"RIFF")
        self.entries = [
            {"id": "ko-one", "file": "ko/one.wav", "title": "One", "lang": "ko", "mood": ["sad", "rain"],
             "credit": "음악: One, A, 공유마당, CC BY 4.0", "vocal": True},
            {"id": "ko-two", "file": "ko/two.wav", "title": "Two", "lang": "ko", "mood": ["love"],
             "credit": "음악: Two, B, 공유마당, CC BY 4.0"},
            {"id": "zh-three", "file": "zh/three.wav", "title": "Three", "lang": "zh", "credit": ""},
            {"id": "ko-gone", "file": "ko/missing.wav", "lang": "ko"},
            {"id": "ko-out", "file": "../outside.wav", "lang": "ko"},
            {"id": "ko-abs", "file": os.path.join(self.tmp, "outside.wav"), "lang": "ko"},
            {"id": "Bad Id!", "file": "ko/one.wav", "lang": "ko"},
            {"id": "ko-instr", "file": "ko/one.wav", "lang": "ko", "vocal": False},
        ]
        with open(os.path.join(self.dir, "songs.json"), "w", encoding="utf-8") as f:
            json.dump({"songs": self.entries}, f, ensure_ascii=False)
        self.p = [mock.patch.object(songs, "SONGS_DIR", self.dir),
                  mock.patch.object(songs, "MANIFEST", os.path.join(self.dir, "songs.json")),
                  mock.patch.object(plan, "CACHE", os.path.join(self.tmp, "cache")),
                  # never the real Whisper in a test: these songs have no sung lines it could find
                  mock.patch.object(songs, "scan_vocals", lambda *a, **k: [])]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class ManifestAndPick(SongsFixture):
    def test_only_installed_songs_inside_the_folder(self):
        ids = [s["id"] for s in songs.all_songs()]
        self.assertEqual(ids, ["ko-one", "ko-two", "zh-three", "ko-instr"])
        self.assertIsNone(songs.path_of({"file": "../outside.wav"}))
        self.assertIsNone(songs.path_of({"file": os.path.join(self.tmp, "outside.wav")}))
        self.assertIsNone(songs.path_of({}))

    def test_no_manifest_no_songs(self):
        os.remove(os.path.join(self.dir, "songs.json"))
        self.assertEqual(songs.all_songs(), [])
        self.assertIsNone(songs.pick("ko", "x"))

    def test_pick_is_stable_per_series_and_honours_the_owner(self):
        a = songs.pick("ko", "ร่มคันเดียวของประธาน")
        self.assertIn(a["id"], ("ko-one", "ko-two"))  # never the instrumental, never another language
        self.assertEqual(songs.pick("ko", "ร่มคันเดียวของประธาน")["id"], a["id"])
        self.assertEqual(songs.pick("ko", "anything", want="ko-two")["id"], "ko-two")
        self.assertEqual(songs.pick("ko", "anything", want="zh-three")["id"] in ("ko-one", "ko-two"), True)
        self.assertEqual(songs.pick("ko", "anything", mood=["rain"])["id"], "ko-one")
        self.assertEqual(songs.pick("zh", "anything")["id"], "zh-three")
        self.assertIsNone(songs.pick("th", "anything"))

    def test_the_storys_own_words_choose_the_song(self):
        # a rainy café story gets the rain song; a confession story gets the love song, whatever the look's moods
        self.assertEqual(songs.pick("ko", "k", mood=["love"], theme="ร่มคันเดียว cafe, glass window with rain drops")["id"],
                         "ko-one")
        self.assertEqual(songs.pick("ko", "k", mood=["rain"], theme="แฟนปลอมหนึ่งชั่วโมง บอกรัก")["id"], "ko-two")
        self.assertEqual(songs.theme_score({"mood": ["rain", "sad"]}, "Rainy night, ฝนตก, tears"), 2 * 2 + 1)
        self.assertEqual(songs.theme_score({"mood": ["rain"]}, "rain " * 9), 3 * 2)  # counted to 3
        # moods the places use for their light never match
        self.assertEqual(songs.theme_score({"mood": ["warm", "light"]}, "warm pendant lights, warm amber"), 0)


class Hook(SongsFixture):
    def test_find_hook_lands_on_the_breath_before_the_loud_part(self):
        e = np.full(300, 1.0, np.float32)
        e[120:200] = 50.0
        e[116:119] = 0.01
        self.assertEqual(songs.find_hook(e, 5.0), 116)
        self.assertEqual(songs.find_hook(np.ones(20, np.float32), 5.0), 0)  # shorter than the window

    def test_hook_at_and_clip(self):
        s = songs.by_id("ko-one")
        cache = os.path.join(self.tmp, "cache")
        at = songs.hook_at(s, 5.0, cache)
        self.assertTrue(11.4 <= at <= 12.0, at)
        self.assertEqual(songs.hook_at(s, 5.0, cache), at)  # cached
        x = songs.clip(s, at, 4.0)
        self.assertEqual(x.shape, (int(4.0 * sound.SR), 2))
        self.assertLess(float(np.abs(x[:10]).max()), 0.02)    # faded in
        self.assertLess(float(np.abs(x[-10:]).max()), 0.02)   # faded out
        self.assertGreater(float(np.abs(x[sound.SR:2 * sound.SR]).max()), 0.3)  # the loud part is in it

    def test_the_excerpt_starts_on_a_sung_line_not_the_loudest_stretch(self):
        # the first ending of ร่มคันเดียวของประธาน: the loudest stretch of the song was a guitar solo. With the sung
        # lines known, the excerpt starts on one (here a quiet one: 3-9 s) and not on the loud block (12-20 s)
        s = dict(songs.by_id("ko-one"), vocals=[[3.0, 9.0], [21.0, 22.0]])
        at = songs.hook_at(s, 5.0, os.path.join(self.tmp, "cache"))
        self.assertTrue(2.2 <= at <= 3.0, at)

    def test_sung_lines_and_start(self):
        W = lambda a, b, p=0.9: {"start": a, "end": b, "probability": p}
        segs = [{"avg_logprob": -0.4, "words": [W(20.1, 20.6), W(20.7, 24.9)]},
                {"avg_logprob": -1.6, "words": [W(40.0, 44.0)]},                    # not sure: noise
                {"avg_logprob": -0.5, "words": [W(50.0, 50.4, 0.05), W(50.5, 58.0)]},  # a junk word left out
                {"avg_logprob": -0.3, "words": []}]
        self.assertEqual(songs.sung_lines(segs), [[20.1, 24.9], [50.5, 58.0]])
        e = np.full(1000, 1.0, np.float32)
        e[600:700] = 9.0                                     # the chorus is louder
        lines = [[20.0, 29.0], [30.0, 39.0], [60.0, 66.0], [66.5, 72.0], [80.0, 82.0]]
        self.assertAlmostEqual(songs.sung_start(lines, e, 9.0, 100.0), 59.2, places=1)  # chorus, at its breath
        self.assertAlmostEqual(songs.sung_start(lines[:2], e, 9.0, 100.0), 19.2, places=1)  # all sung, then power
        self.assertIsNone(songs.sung_start([[80.0, 82.0]], e, 9.0, 100.0))  # 2 s of a 9 s excerpt: not enough
        self.assertIsNone(songs.sung_start([[1.0, 9.0]], e, 9.0, 100.0))    # in the intro (first 8%)
        self.assertIsNone(songs.sung_start([], e, 9.0, 100.0))


class Placement(SongsFixture):
    def _out(self, n=4, cliff_at=60.0):
        out = [{"i": k, "cliff": None} for k in range(n)]
        out[-1]["cliff"] = {"freeze": 1.8, "zoom": 1.08, "desat": 0.5, "at": cliff_at}
        return out

    def test_the_song_plays_after_the_last_line_through_the_end_card(self):
        out = self._out()
        so = {"lang": "ko", "mood": ["love"], "gain_db": -6}
        sg = plan.plan_song(out, so, {"dur": 3.2}, 3, 65.0, "series")
        self.assertEqual(sg["id"], "ko-two")
        self.assertEqual(sg["at"], 60.25)        # after the cliff's hit, where the last line has ended
        self.assertEqual(sg["dur"], 4.75)        # to the very end
        self.assertEqual(sg["gain_db"], -6.0)
        self.assertTrue(sg["credit"].startswith("음악: Two"))
        self.assertGreaterEqual(sg["start"], 0.0)

    def test_no_song_without_an_end_card_a_language_a_song_or_room(self):
        out = self._out()
        self.assertIsNone(plan.plan_song(out, {"lang": "ko"}, None, 3, 65.0, "s"))          # no end card
        self.assertIsNone(plan.plan_song(out, {}, {"dur": 3.2}, 3, 65.0, "s"))              # the look has no song
        self.assertIsNone(plan.plan_song(out, {"lang": "th"}, {"dur": 3.2}, 3, 65.0, "s"))  # none installed
        self.assertIsNone(plan.plan_song(out, {"lang": "ko"}, {"dur": 3.2}, 3, 61.5, "s"))  # 1.25 s is too short
        out[-1]["cliff"] = None
        self.assertIsNone(plan.plan_song(out, {"lang": "ko"}, {"dur": 3.2}, 3, 65.0, "s"))  # no cliffhanger

    def test_an_ending_on_a_song_is_held_longer_within_a_reel(self):
        # 77.25 s of story + the 5 s ending: held to 10 s, the picture alone for 3.5 s of it
        self.assertEqual(plan.outro_tail(5.0, 82.25, 10.0, 3.5), (10.0, 3.5))
        self.assertEqual(plan.outro_tail(5.0, 88.0, 10.0, 3.5), (7.0, 3.5))     # only to 90 s in all
        self.assertEqual(plan.outro_tail(5.0, 92.0, 10.0, 3.5), (5.0, 1.8))     # no room: the ending it had
        self.assertEqual(plan.outro_tail(5.0, 70.0, 6.0, 3.5), (6.0, 3.5))
        self.assertEqual(plan.outro_tail(5.0, 70.0, 5.5, 3.5), (5.5, 3.0))      # the end card keeps 2.5 s

    def test_the_endings_effect_comes_from_the_story(self):
        oc = {"tpl": "outro_fx", "fx": "bokeh"}
        self.assertEqual(plan.outro_fx(oc, "ร่มคันเดียวของประธาน café, glass window with rain drops"), "rain")
        self.assertEqual(plan.outro_fx(oc, "เกิดใหม่ในวัง palace garden"), "petals")
        self.assertEqual(plan.outro_fx(oc, "ความหวังของเธอ"), "bokeh")         # หวัง is not วัง
        self.assertEqual(plan.outro_fx(dict(oc, from_story=False), "rain"), "bokeh")
        self.assertEqual(plan.outro_fx({}, ""), "bokeh")

    def test_the_story_words_leave_the_card_theme_alone(self):
        # The story words for the pick were once kept in plan()'s `theme`, the look's card theme, so the cut list
        # carried a string as its theme and every card of the episode was skipped
        # ("dictionary update sequence element #0 has length 1"). `theme` is bound once, from the look.
        import ast, inspect, textwrap
        tree = ast.parse(textwrap.dedent(inspect.getsource(plan.plan)))
        bound = [n.lineno for n in ast.walk(tree)
                 if isinstance(n, ast.Name) and n.id == "theme" and isinstance(n.ctx, ast.Store)]
        self.assertEqual(len(bound), 1, f"theme is bound on lines {bound} of plan()")


class Credits(unittest.TestCase):
    def test_caption_block(self):
        c = songs.with_credits("ถ้าเขาขอเป็นแฟน #ซีรีส์เกาหลี", ["음악: A", "음악: A", " 음악:  B "])
        self.assertEqual(c, "ถ้าเขาขอเป็นแฟน #ซีรีส์เกาหลี\n\nเครดิตเพลง:\n음악: A\n음악: B")
        self.assertEqual(songs.with_credits(c, ["음악: C"]), "ถ้าเขาขอเป็นแฟน #ซีรีส์เกาหลี\n\nเครดิตเพลง:\n음악: C")
        self.assertEqual(songs.with_credits(c, []), "ถ้าเขาขอเป็นแฟน #ซีรีส์เกาหลี")
        self.assertEqual(songs.with_credits("", ["음악: A"]), "เครดิตเพลง:\n음악: A")
        self.assertEqual(songs.with_credits(None, None), "")

    def test_episode_keeps_the_posted_files_credits(self):
        ep = {"caption": "แคปชัน"}
        engine.set_credits(ep, ["음악: A"])
        self.assertEqual(ep["credits"], ["음악: A"])
        self.assertEqual(ep["caption"], "แคปชัน\n\nเครดิตเพลง:\n음악: A")
        engine.set_credits(ep, [])
        self.assertEqual((ep["credits"], ep["caption"]), ([], "แคปชัน"))


if __name__ == "__main__":
    unittest.main()
