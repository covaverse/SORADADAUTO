"""Story engine v2: the shot parser, the meta.ai prompts, the script doctor, the genres, and a whole series made
offline with the fake meta.ai (pitch -> bible -> faces -> the places' plates -> episode 1 with a QA retake -> the
edit), plus the resume, quota pause and API guards. The edit itself is stubbed (test_editkit covers it); faces and stills run for real.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import itertools, json, os, random, shutil, sys, tempfile, unittest, warnings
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
from studio import looks  # noqa: E402
from studio.story import doctor, engine, fake_meta, genres, parse, prompting, prompts, writers  # noqa: E402

GN = genres.get("cn_rebirth")
PITCH = {"title": "เกิดใหม่ทวงแค้น", "logline": "ลูกสาวที่ถูกใส่ร้ายจนตายได้กลับมาอีกครั้ง",
         "hook": "นางเอกลืมตาขึ้นในคืนวันแต่ง"}


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def made_series(shots=12):
    """A series as the bible stage leaves it, from the fake meta.ai's answers (no files)."""
    bible = fake_meta.bible_answer(prompts.bible(GN, PITCH, 8, 110, 4))
    cast = parse.cast(bible)
    for c in cast:
        c["look_short"] = prompting.look_short(c["look"])
    sr = {"id": "t", "title": PITCH["title"], "genre": GN["id"], "pitch": PITCH, "cast": cast,
          "locs": parse.locations(bible), "targets": {"episodes": 8, "seconds": 110, "shots": shots}, "episodes": [],
          "bible": {"logline": parse.block(bible, "LOGLINE"), "world": parse.lines_list(bible, "WORLD"),
                    "secrets": parse.secrets(bible)}}
    sr["outline"] = parse.outline(fake_meta.outline_answer(prompts.outline(GN, sr, 8)))
    return sr


def fake_episode(sr, long_hook=True):
    txt = fake_meta.episode_answer(prompts.episode(GN, sr, 1), long_hook=long_hook)
    return parse.episode(txt, sr["cast"], sr["locs"])


# ---------- parsing ----------
class Parse(unittest.TestCase):
    def setUp(self):
        self.sr = made_series()
        self.codes = {c["code"] for c in self.sr["cast"]}

    def test_set_up_answers(self):
        ps = parse.pitches(fake_meta.pitch_answer(prompts.pitch(GN)))
        self.assertEqual(len(ps), 3)
        self.assertTrue(all(p["title"] and p["logline"] and p["hook"] for p in ps))
        self.assertEqual([c["code"] for c in self.sr["cast"]], ["A", "B", "C", "D"])
        self.assertEqual([c["gender"] for c in self.sr["cast"]], ["f", "f", "m", "f"])
        self.assertTrue(all(c["look"].isascii() and c["voice"] for c in self.sr["cast"]))
        self.assertEqual(sorted(self.sr["locs"]), ["L1", "L2", "L3"])
        self.assertEqual([o["n"] for o in self.sr["outline"]], list(range(1, 9)))
        self.assertEqual([s["ep"] for s in self.sr["bible"]["secrets"]], [4, 6])

    def test_untidy_episode_reads_whole(self):
        e = fake_episode(self.sr)
        sh = e["shots"]
        self.assertEqual(len(sh), 12)
        self.assertEqual(e["report"]["usable"], 12)
        self.assertEqual([s["id"] for s in sh], [f"s{k:02d}" for k in range(1, 13)])
        self.assertEqual([s["n"] for s in sh], list(range(1, 13)))
        self.assertTrue(all(s["who"] in self.codes for s in sh))
        self.assertTrue(all(s["cam"] in parse.CAMS and s["beat"] in parse.BEATS for s in sh))
        self.assertEqual((sh[0]["beat"], sh[-1]["beat"]), ("HOOK", "CLIFF"))
        self.assertTrue(all(parse.THAI.search(s["line"]) and "|" not in s["line"] for s in sh))
        self.assertTrue(all(not s["kw"] or s["kw"] in s["line"] for s in sh))
        self.assertTrue(e["title"].startswith("ชาพิษถ้วยแรก") and e["caption"] and e["cliff"] and e["summary"])

    def test_untidy_rows(self):
        sh = fake_episode(self.sr)["shots"]
        codes = [c["code"] for c in self.sr["cast"]]
        self.assertEqual(sh[2]["who"], codes[2])                      # "3. C || ..." numbered row
        self.assertEqual((sh[3]["emo"], sh[3]["kw"]), ("โกรธ", "เจ้าดื่มเองก่อนสิ"))  # emotion and key word swapped
        self.assertEqual(sh[5]["who"], codes[5 % 4])                  # a markdown "| a | b |" row
        self.assertEqual(sh[1]["cam"], "CU")                          # โคลสอัพ
        self.assertEqual((sh[4]["beat"], sh[5]["beat"]), ("CONFLICT", "TWIST"))  # ขัดแย้ง, จุดพลิก

    def test_any_order_of_the_shape_fields(self):
        cast = self.sr["cast"]
        f = {"loc": "L2", "cam": "OTS", "beat": "TWIST", "sfx": "boom",
             "act": "English: she smiles coldly at her sister across the table"}
        for perm in itertools.permutations(f):
            row = " || ".join(["A", "เจ้าคิดว่าข้าจะยอมตายซ้ำสองหรือ", "A, B"] + [f[k] for k in perm[:2]]
                              + ["ยิ้มเยาะ", "ตายซ้ำสอง"] + [f[k] for k in perm[2:]])
            sh, _ = parse.shots2(f"SHOTS_START\n{row}\nSHOTS_END", cast, self.sr["locs"])
            s = sh[0]
            self.assertEqual((s["who"], s["in"], s["loc"], s["cam"], s["beat"], s["sfx"], s["emo"], s["kw"]),
                             ("A", ["A", "B"], "L2", "OTS", "TWIST", "boom", "ยิ้มเยาะ", "ตายซ้ำสอง"), perm)
            self.assertIn("smiles coldly", s["action"])

    def test_camera_words_inside_a_line_stay_in_the_line(self):
        row = "A || อย่าเข้ามาใกล้ข้า เปิดประตูแล้วพลิกดูเสีย || A || L1 || MCU || SETUP || โกรธ || เปิดประตู || - || English: she points"
        s = parse.shots2(f"SHOTS_START\n{row}\nSHOTS_END", self.sr["cast"], self.sr["locs"])[0][0]
        self.assertEqual((s["cam"], s["beat"], s["sfx"]), ("MCU", "SETUP", ""))
        self.assertEqual(s["line"], "อย่าเข้ามาใกล้ข้า เปิดประตูแล้วพลิกดูเสีย")

    def test_noise_rows_are_not_shots(self):
        rows = ["ผู้พูด || ประโยค || ในเฟรม || ฉาก || กล้อง || จังหวะ || อารมณ์ || คำเด็ด || เสียง || English",
                "---|---|---|---", "", "หมายเหตุ: ทุกช็อตยาวประมาณ 8 วินาที",
                "A || เจ้าคิดว่าข้าจะยอมตายซ้ำสองหรือ || A || L1 || CU || HOOK || เย็นชา || ตายซ้ำสอง || impact || English: a cold stare"]
        sh, rep = parse.shots2("SHOTS_START\n" + "\n".join(rows) + "\nSHOTS_END", self.sr["cast"], self.sr["locs"])
        self.assertEqual(len(sh), 1)
        self.assertEqual(sh[0]["line"], "เจ้าคิดว่าข้าจะยอมตายซ้ำสองหรือ")


# ---------- prompts ----------
class Prompts(unittest.TestCase):
    def setUp(self):
        self.sr = made_series()
        self.shots = fake_episode(self.sr)["shots"]

    def test_bible_leaves_room_for_everyone_the_plot_names(self):
        # the rebirth pilot's plot named a fiancé the 4-role genre template has no slot for, and the bible dropped him
        g = genres.get("cn_rebirth")
        p = {"title": "t", "logline": "ถูกน้องสาวและคู่หมั้นวางยา", "hook": "h"}
        txt = prompts.bible(g, p, n_cast=4)
        self.assertIn("ตัวละครที่พูดได้ 4-5 ตัว ต้องมีทุกคนที่ logline และฮุกข้างบนพูดถึง", txt)
        self.assertIn("ตัวละครที่พูดได้ 5 ตัว", prompts.bible(g, p, n_cast=5))

    def _check(self, pr, sh):
        full = prompting.PREFIX + pr["text"]
        self.assertTrue(pr["fits"])
        self.assertLessEqual(pr["len"], prompting.LIMIT)
        self.assertEqual(pr["len"], len(full))
        self.assertIn(prompting.MUST, pr["text"])
        self.assertIn(f'says exactly: "{" ".join(sh["line"].split())}"', pr["text"])
        self.assertNotIn("  ", pr["text"])
        self.assertEqual(pr["photos"][0], sh["who"])

    def test_every_shot_fits_and_speaks_its_line(self):
        for sh in self.shots:
            for safe, photo in itertools.product((False, True), (False, True)):
                pr = prompting.shot_prompt(sh, self.sr["cast"], GN["style"], self.sr["locs"], loc_photo=photo,
                                           era=GN.get("era"), safe=safe)
                self._check(pr, sh)
                if safe:
                    self.assertNotIn("candlelight flickering", pr["text"])
                if photo and sh.get("loc"):
                    self.assertTrue(pr["loc_photo"])
                    self.assertIn(f"Photo {len(pr['photos']) + 1} = this place", pr["text"])

    def test_the_voice_rides_with_the_line(self):
        sh = self.shots[0]
        c = next(c for c in self.sr["cast"] if c["code"] == sh["who"])
        pr = prompting.shot_prompt(sh, self.sr["cast"], GN["style"], self.sr["locs"], era=GN.get("era"))
        self.assertIn(f'{c["name"]} ({c["voice"]}) speaks Thai only', pr["text"])

    def test_huge_inputs_still_fit_whole_words(self):
        rnd = random.Random(7)
        words = "the cold moon light falls on carved jade screens while silk banners move in the night wind".split()
        long_ = lambda n: " ".join(rnd.choice(words) for _ in range(n))  # noqa: E731
        cast = [dict(c, look=long_(90), voice=long_(30)) for c in self.sr["cast"]]
        locs = {k: dict(v, desc=long_(80)) for k, v in self.sr["locs"].items()}
        style = {"short": "cinematic Chinese palace drama", "long": long_(120)}
        for sh in self.shots:
            sh = dict(sh, action=long_(120), line=sh["line"] * 2)
            pr = prompting.shot_prompt(sh, cast, style, locs, loc_photo=True, era="ancient")
            self._check(pr, sh)

    def test_words_upto_never_cuts_a_word(self):
        rnd = random.Random(3)
        for _ in range(300):
            text = " ".join(rnd.choice(["red", "lantern,", "carved", "screen", "moonlit", "courtyard;", "a", "jade"])
                            for _ in range(rnd.randint(1, 60)))
            n = rnd.randint(5, 200)
            out = prompting.words_upto(text, n)
            self.assertLessEqual(len(out), n)
            self.assertTrue(text.startswith(out))
            rest = text[len(out):]
            self.assertTrue(out == "" or rest == "" or rest[0] in " ,;", (text, n, out))  # "" when no word fits

    def test_look_short_keeps_what_shows_in_a_close_up(self):
        s = prompting.look_short("Chinese woman, 19, delicate oval face, slim build, long black hair in an updo with a "
                                 "white jade hairpin, silver earrings, pale blue hanfu with cloud embroidery")
        self.assertTrue(s.startswith("Chinese woman, 19"))
        self.assertIn("updo", s)
        self.assertIn("hanfu", s)
        self.assertNotIn("earrings", s)

    def test_a_shot_names_the_plate_it_attaches(self):
        sh = next(x for x in self.shots if x.get("loc"))
        n = len(prompting.shot_prompt(sh, self.sr["cast"], GN["style"], self.sr["locs"])["photos"]) + 1
        for cam, plate, words in (("CU", "a", "the empty place behind the speaker, as the camera sees it"),
                                  ("OTS", "b", "the empty place behind the speaker, as the camera sees it"),
                                  ("WIDE", "wide", "this empty place as the camera sees it"),
                                  ("CU", "wide", "this empty place: same room and light"),   # wide standing in
                                  ("CU", None, "this place: same setting and light, not its people")):
            pr = prompting.shot_prompt(dict(sh, cam=cam), self.sr["cast"], GN["style"], self.sr["locs"], loc_photo=True,
                                       era=GN.get("era"), plate=plate)
            self._check(pr, dict(sh, cam=cam))
            self.assertIn(f"Photo {n} = {words}", pr["text"])

    def test_a_character_can_go_by_a_stand_in_in_the_prompt(self):
        # meta.ai kept refusing ร่มคันเดียวของประธาน's ซอเยจิน, whose name is close to real actresses' (9 Dec 2026)
        names = {c["code"]: c["name"] for c in self.sr["cast"]}
        sh = next(x for x in self.shots if x.get("line") and names[x["who"]] not in x["line"])
        real = names[sh["who"]]
        cast = [dict(c, prompt_name="the fiancée") if c["code"] == sh["who"] else c for c in self.sr["cast"]]
        for safe in (False, True):
            pr = prompting.shot_prompt(sh, cast, GN["style"], self.sr["locs"], safe=safe)
            self._check(pr, sh)
            self.assertNotIn(real, pr["text"])
            self.assertIn("photo 1 = the fiancée", pr["text"])
            self.assertRegex(pr["text"], r"the fiancée(?: \([^)]*\))? speaks Thai only")
        plain = prompting.shot_prompt(sh, self.sr["cast"], GN["style"], self.sr["locs"])
        self.assertIn(f"photo 1 = {real}", plain["text"])  # without a stand-in, the name as written
        blank = [dict(c, prompt_name="  ") for c in self.sr["cast"]]
        self.assertEqual(prompting.shot_prompt(sh, blank, GN["style"], self.sr["locs"])["text"], plain["text"])

    def test_the_place_clip_keeps_people_out(self):
        loc = {"desc": "open courtyard in front of the ancestral hall, stone steps, incense burner, crowd standing in "
                       "rows for judgment, morning light"}
        style = {"short": "Chinese historical costume drama, candlelit manor, rich silk hanfu"}
        for strong in (False, True):
            t = prompting.place_prompt(loc, style, "ancient", strong=strong)
            self.assertLessEqual(len(prompting.PREFIX + t), prompting.LIMIT)
            self.assertIn(prompting.MUST, t)
            self.assertIn("empty place with no people, for a Chinese historical costume drama.", t)
            self.assertIn("stone steps, incense burner", t)
            for w in ("crowd", "hanfu", "candlelit"):     # people, their clothes, and a light that is not this place's
                self.assertNotIn(w, t)
            self.assertIn("no modern objects", t)
            self.assertEqual("Completely empty" in t, strong)
        huge = {"desc": ", ".join(["carved jade screen"] * 200)}
        t = prompting.place_prompt(huge, style, "ancient", strong=True)
        self.assertLessEqual(len(prompting.PREFIX + t), prompting.LIMIT)
        self.assertTrue(t.endswith("no modern objects."))

    def test_face_prompt(self):
        c = self.sr["cast"][0]
        t = prompting.face_prompt(c, GN["style"], "ancient")
        self.assertIn(prompting.MUST, t)
        self.assertIn("no modern objects", t)
        self.assertLessEqual(len(prompting.PREFIX + t), prompting.LIMIT)

    def test_prompts_carry_the_story_so_far(self):
        sr = dict(self.sr, episodes=[{"n": 1, "title": "ชาพิษ", "summary": "นางเอกพลิกเกม", "cliff": "เงาที่หน้าต่าง"}])
        p = prompts.episode(GN, sr, 2)
        self.assertIn("นางเอกพลิกเกม", p)
        self.assertIn("เงาที่หน้าต่าง", p)
        self.assertIn("ทั้งหมด 12 ช็อต", p)
        self.assertIn("ตอนนี้ต้องเฉลย", prompts.episode(GN, self.sr, 4))  # the bible's secret for episode 4


# ---------- characters added after the bible ----------
class AddedCast(unittest.TestCase):
    def setUp(self):
        self.sr = made_series()
        self.new = [{"code": "E", "name": "เว่ยฉางหมิง", "role": "คู่หมั้นของนางเอก", "gender": "m",
                     "secret": "ร่วมมือกับแม่เลี้ยง", "look": "", "look_pending": True, "look_hint": "ชุดสีขาวครีม"},
                    {"code": "F", "name": "แม่นมหลี่", "role": "แม่นมของจวน", "gender": "f", "look": "",
                     "look_pending": True, "voice_hint": "เสียงแหบต่ำ"}]
        self.prompt = prompts.cast_more(GN, dict(self.sr, cast=self.sr["cast"] + self.new), self.new)

    def test_the_prompt_shows_the_filmed_cast_and_the_hints(self):
        for c in self.sr["cast"]:
            self.assertIn(c["look"], self.prompt)              # so the newcomer looks different from everyone
        self.assertIn("- E: เว่ยฉางหมิง — คู่หมั้นของนางเอก — ผู้ชาย — เป้าหมาย/ความลับ: ร่วมมือกับแม่เลี้ยง", self.prompt)
        self.assertIn("คำใบ้หน้าตา: ชุดสีขาวครีม", self.prompt)
        self.assertIn("คำใบ้น้ำเสียง: เสียงแหบต่ำ", self.prompt)
        self.assertIn("English look: Chinese man, <age>", self.prompt)  # the example follows the cast's nationality
        self.assertEqual(self.prompt.count("LOOKS_END"), 1)

    def test_looks_are_read_by_code_or_by_name(self):
        got = parse.looks(fake_meta.looks_answer(self.prompt), [("E", "เว่ยฉางหมิง"), ("F", "แม่นมหลี่")])
        self.assertEqual(sorted(got), ["E", "F"])
        self.assertTrue(got["E"]["look"].startswith("Chinese man, 24"))   # the voice came first in that row
        self.assertEqual(got["E"]["voice"], "soft polite man's voice that turns cold")
        self.assertTrue(got["F"]["look"].startswith("Chinese woman, 30"))  # no code in that row: found by name

    def test_untidy_looks(self):
        txt = ("LOOKS_START\n| E | เว่ยฉางหมิง | Chinese man, 24, narrow face, long black hair, cream robe | soft polite tone |\n"
               "F || แม่นมหลี่ || ผมสีเทา ชุดเขียว || ไม่รู้\n"
               "G || คนอื่น || Chinese man, 50, round face, grey beard, brown robe || deep voice\nLOOKS_END")
        got = parse.looks(txt, [("E", "เว่ยฉางหมิง"), ("F", "แม่นมหลี่")])
        self.assertEqual(sorted(got), ["E"])                      # F has no English look; G was not asked for
        self.assertEqual(got["E"]["voice"], "soft polite tone")  # the other English field, without the word voice


# ---------- which plate a shot attaches ----------
class PlateSides(unittest.TestCase):
    def test_shot_and_reverse_shot(self):
        sh = [{"who": "A", "loc": "L1", "cam": "CU"}, {"who": "B", "loc": "L1", "cam": "OTS"},
              {"who": "A", "loc": "L1", "cam": "MCU"}, {"who": "C", "loc": "L1", "cam": "CU"},
              {"who": "B", "loc": "L1", "cam": "WIDE"}, {"who": "B", "loc": "L2", "cam": "CU"},
              {"who": "A", "loc": "L2", "cam": "TWO"}, {"who": "A", "loc": "", "cam": "CU"}]
        # A then B at L1: a, b; A keeps a; C, the third, a again; WIDE the wide view; at L2 B spoke first
        self.assertEqual(engine.plate_sides(sh), ["a", "b", "a", "a", "wide", "a", "b", None])


# ---------- the script doctor ----------
class PlaceJumps(unittest.TestCase):
    def shots(self, places):
        return [{"who": w, "in": [w], "loc": loc, "beat": "TWIST", "line": "x" * 30} for w, loc in places]

    def test_a_scene_split_across_two_places_is_flagged(self):
        # the rebirth pilot: A in the bridal chamber, then answering the prince "in his study", then back
        sh = self.shots([("A", "L1"), ("B", "L1"), ("C", "L4"), ("A", "L4"), ("B", "L1"), ("A", "L1")])
        probs = doctor._place_jumps(sh)
        self.assertEqual(len(probs), 1)
        self.assertIn("ช็อต 4 พาตัวละคร A ไปอยู่ L4 ระหว่างช็อต 1 กับ 6", probs[0])

    def test_a_real_change_of_scene_is_fine(self):
        sh = self.shots([("A", "L1"), ("A", "L1"), ("A", "L2"), ("B", "L2"), ("A", "L2"), ("A", "L2")])
        self.assertEqual(doctor._place_jumps(sh), [])
        # coming back much later is a new scene, not a split one
        far = self.shots([("A", "L1"), ("A", "L2"), ("B", "L2"), ("B", "L2"), ("B", "L2"), ("A", "L1")])
        self.assertEqual(doctor._place_jumps(far), [])


class Doctor(unittest.TestCase):
    def setUp(self):
        self.sr = made_series()
        self.codes = {c["code"] for c in self.sr["cast"]}

    def test_a_long_hook_is_caught_and_the_fix_kept(self):
        bad = fake_episode(self.sr, long_hook=True)["shots"]
        good = fake_episode(self.sr, long_hook=False)["shots"]
        self.assertTrue(any("ช็อต 1" in p for p in doctor.lint(bad, self.codes, 12)))
        self.assertEqual(doctor.lint(good, self.codes, 12), [])
        self.assertTrue(doctor.better(bad, good, self.codes, 12))
        self.assertFalse(doctor.better(good, bad, self.codes, 12))
        self.assertFalse(doctor.better(bad, good[:4], self.codes, 12))  # a "fix" that lost most shots

    def test_rules(self):
        good = fake_episode(self.sr, long_hook=False)["shots"]
        no_cliff = [dict(s) for s in good]
        no_cliff[-1]["beat"] = "SETUP"
        self.assertTrue(any("CLIFF" in p for p in doctor.lint(no_cliff, self.codes)))
        stray = [dict(s) for s in good]
        stray[4]["who"] = "Z"
        self.assertTrue(any("Z" in p for p in doctor.lint(stray, self.codes)))
        flat = [dict(s, beat="SETUP") for s in good]
        flat[0]["beat"], flat[-1]["beat"] = "HOOK", "CLIFF"
        self.assertTrue(any("จุดพลิก" in p for p in doctor.lint(flat, self.codes)))


# ---------- genres ----------
class Genres(unittest.TestCase):
    def test_all_genres_are_complete(self):
        gs = genres.all_genres()
        self.assertEqual(len(gs), 14)
        drama_looks = {lk["id"] for lk in looks.all_looks("drama")}
        for g in gs:
            self.assertIn(g["group"], genres.GROUPS)
            self.assertIn(g["look"], drama_looks, g["id"])
            self.assertIn(g["era"], ("ancient", "modern"), g["id"])
            self.assertTrue(g["style"]["short"] and g["style"]["long"].isascii(), g["id"])
            self.assertGreaterEqual(len(g.get("ladder") or []), 6, g["id"])
            self.assertTrue(g.get("seeds"), g["id"])

    def test_old_genres_and_voices(self):
        self.assertEqual(genres.get("wuxia")["id"], "cn_xianxia")
        self.assertEqual(genres.get("thai_horror")["id"], "th_horror")
        with self.assertRaises(KeyError):
            genres.get("nope")
        self.assertTrue(genres.voice_for(GN, "นางเอก", "f"))
        self.assertNotEqual(genres.voice_for(GN, "นางเอก", "f"), genres.voice_for(GN, "พระเอก", "m"))


# ---------- new cast never takes a model id a clip format points at ----------
class ModelIds(unittest.TestCase):
    def setUp(self):
        import catalog
        warnings.simplefilter("ignore", ResourceWarning)
        self.tmp = tempfile.mkdtemp(prefix="story-ids-")
        p = mock.patch.object(catalog, "DB", os.path.join(self.tmp, "catalog.db"))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _new(self, name):
        import library
        engine.skip_reserved_model_ids()
        return library.save("model", {"name": name, "look": "a face", "face": 1, "kind": "drama"})

    def test_formats_point_at_their_models(self):
        ids = engine.preset_model_ids()
        self.assertTrue({2, 6, 11, 13} <= ids, ids)   # hands_male, presenter_me, bow, reno_character

    def test_cast_skips_reserved_ids(self):
        import library
        with mock.patch.object(engine, "preset_model_ids", lambda: {5, 11, 13}):
            library.models()                                       # the app seeds models 1-3
            for i in range(4):
                library.save("model", {"name": f"m{i}", "look": "x", "face": 0})   # 4..7, made by the app itself
            got = [self._new(f"c{i}") for i in range(5)]
        self.assertEqual(got, [8, 9, 10, 12, 14])
        self.assertNotIn(11, {m["id"] for m in library.models()})

    def test_an_existing_reserved_model_is_left_alone(self):
        import library
        with mock.patch.object(engine, "preset_model_ids", lambda: {4}):
            library.models()
            mid = library.save("model", {"name": "presenter", "look": "x", "face": 1})   # the format's own model
            self.assertEqual(mid, 4)
            self.assertEqual(self._new("cast"), 5)


# ---------- a whole series offline ----------
def _clip(path, seconds=6):
    from studio.editkit import ff
    ff.run(["-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=24", "-f", "lavfi", "-i",
            "sine=frequency=220:sample_rate=44100", "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path])
    return path


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not on PATH")
class Offline(unittest.TestCase):
    """The engine with its files in a temp folder: series/, jobs/, models/, catalog.db and running.json."""

    @classmethod
    def setUpClass(cls):
        cls.stock_dir = tempfile.mkdtemp(prefix="story-stock-")
        cls.stock = [_clip(os.path.join(cls.stock_dir, f"s{i}.mp4")) for i in range(2)]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.stock_dir, ignore_errors=True)

    def setUp(self):
        import catalog, drama, library
        warnings.simplefilter("ignore", ResourceWarning)  # library.py's sqlite handles are closed by the GC
        self.tmp = tempfile.mkdtemp(prefix="story-")
        self.jobs = os.path.join(self.tmp, "jobs")
        os.makedirs(self.jobs)
        self.queued = []
        self.tasks = {}
        glob_ = {"_drama_queue": lambda sid, job, n: self.queued.append((sid, job, n)) or f"t{len(self.queued)}",
                 "tasks": self.tasks, "JOBS": self.jobs}
        self.allowed = (True, "")
        self.logs = []
        conf = {"quota": {"max_retakes": 1}}
        ps = [mock.patch.object(drama, "SERIES_DIR", os.path.join(self.tmp, "series")),
              mock.patch.object(library, "PHOTOS", os.path.join(self.tmp, "models")),
              mock.patch.object(catalog, "DB", os.path.join(self.tmp, "catalog.db")),
              mock.patch.object(engine, "RUNNING", os.path.join(self.tmp, "running.json")),
              mock.patch.dict(studio.CTX, {"g": glob_}),
              mock.patch.object(engine.quota, "drama_allowed", lambda need=1: self.allowed),
              mock.patch.object(engine.settings, "get", lambda k, d=None: conf.get(k, d)),
              mock.patch.object(fake_meta, "_stock", lambda: list(self.stock)),
              mock.patch.object(engine, "render_episode", self._render),
              mock.patch("studio.editkit.analyze.analyze_episode", self._analyze),
              mock.patch.object(studio, "note", lambda *a, **k: None),
              mock.patch.object(engine, "note", lambda *a, **k: None),
              mock.patch("studio.previews.offer", lambda *a, **k: False)]  # never the real look previews
        self.made = []        # every meta.ai video: its prompt and the photos attached
        real_video = fake_meta.video

        def video(prompt, out_dir, photos=None, log=print):
            self.made.append({"prompt": prompt, "photos": list(photos or [])})
            return real_video(prompt, out_dir, photos, log)
        ps.append(mock.patch.object(fake_meta, "video", video))
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bad_clip = None   # the clip the fake QA fails once

    # stubs: the edit and the QA (both covered by test_editkit)
    def _render(self, job_dir, look, log):
        out = os.path.join(job_dir, "edit", "out", f"{look}.mp4")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copyfile(self.stock[0], out)
        return {"path": out, "look": look, "dur": 6.0, "size_mb": 0.1, "lufs": -14.0, "fits": True}

    def _analyze(self, job_dir, ep, log=print):
        out = []
        for k, s in enumerate(ep["shots"]):
            if k == 1 and self.bad_clip in (None, s.get("clip")):
                self.bad_clip = s.get("clip")
                out.append({"score": 40.0, "flags": ["line_off"]})
            else:
                out.append({"score": 92.0, "flags": []})
        return out

    def run_job(self, sid, job, n, limit=60):
        a = {"job": job, "series": sid, "n": n}
        jd = os.path.join(self.jobs, job)
        os.makedirs(jd, exist_ok=True)
        steps = []
        for _ in range(limit):
            res = engine.step(jd, a, self.logs.append)
            steps.append(res)
            if not (isinstance(res, dict) and res.get("_next")):
                return res, steps
        self.fail(f"{job} did not finish in {limit} steps")

    def test_series_to_finished_episode(self):
        import library
        sr = engine.new_series("cn_rebirth", "", episodes=8, seconds=110, auto=True)
        sid = sr["id"]
        self.assertEqual(sr["targets"]["shots"], 12)
        res, steps = self.run_job(sid, engine.setup_job(sid), 0)
        self.assertEqual(res, {"stage": "ready"})
        self.assertEqual(len(steps), 10)  # pitch, bible, 4 faces, 3 places' plates, ready
        sr = engine.load(sid)
        self.assertEqual(sr["stage"], "ready")
        self.assertTrue(sr["locs_pass"])
        for code, x in sr["locs"].items():  # one clip of the empty place each, nobody in it, three plates from it
            self.assertEqual(sorted(x["plates"]), ["a", "b", "wide"], code)
            self.assertFalse(x.get("people_in_plate"))
            self.assertEqual(x["plate_tries"], 1)
            self.assertTrue(all(engine.series_file(sid, p["file"]) for p in x["plates"].values()))
            self.assertTrue(engine.series_file(sid, x["plate_clip"]))
        places = [m for m in self.made if "establishing shot of an empty place" in m["prompt"]]
        self.assertEqual((len(places), [m["photos"] for m in places]), (3, [[], [], []]))
        self.assertEqual(sr["title"], "ชื่อเรื่องทดสอบ 1")
        for c in sr["cast"]:
            self.assertTrue(engine.has_face(c), c["code"])
            self.assertTrue(os.path.exists(os.path.join(engine.sdir(sid), c["face"])))
            self.assertEqual(library.get("model", c["model_id"])["kind"], "drama")
        # auto: episode 1 was added and handed to the app's queue
        self.assertEqual(self.queued, [(sid, f"drama-{sid}-ep01", 1)])
        self.assertEqual(engine._running(), {})

        res, steps = self.run_job(sid, f"drama-{sid}-ep01", 1)
        self.assertEqual(res["episode"]["look"], "drama_palace")
        jd = os.path.join(self.jobs, f"drama-{sid}-ep01")
        self.assertTrue(os.path.exists(os.path.join(jd, "final.mp4")))
        self.assertTrue(os.path.exists(os.path.join(jd, "cover.jpg")))
        ep = _json(os.path.join(jd, "episode.json"))
        self.assertEqual(len(ep["shots"]), 12)
        self.assertEqual(ep["lint"], [])            # the doctor's fix of the long hook was kept
        self.assertTrue(ep["doctor"])
        for s in ep["shots"]:
            self.assertTrue(os.path.exists(os.path.join(jd, "clips", s["clip"])))
            self.assertLessEqual(s["prompt"]["len"], prompting.LIMIT)
        self.assertEqual(ep["retakes_used"], 1)     # shot 2 failed the QA once and was made again
        self.assertEqual(len(ep["shots"][1]["takes"]), 2)
        self.assertEqual(ep["shots"][1]["qa"]["score"], 92.0)
        sr = engine.load(sid)
        e1 = sr["episodes"][0]
        self.assertEqual((e1["status"], e1["look"], e1["video"]), (engine.DONE, "drama_palace", "final.mp4"))
        self.assertFalse(any(v.get("still") for v in sr["locs"].values()))  # plates: no frame of a shot is kept
        # every shot attached the plate its camera sees, and the QA compares its head with that plate
        from studio.editkit import analyze
        sides = engine.plate_sides(ep["shots"])
        self.assertIn("wide", sides)
        self.assertTrue({"a", "b"} <= set(sides))
        shots = [m for m in self.made if "establishing shot" not in m["prompt"] and "portrait video" not in m["prompt"]]
        for s, side in zip(ep["shots"], sides):
            self.assertEqual((s["plate"], s["loc_ref"]), (side, f"{s['loc']}-{side}.jpg"))
            self.assertIn(os.path.join(jd, "locs", s["loc_ref"]), analyze.shot_refs(jd, ep, s))
        for m in shots:
            self.assertRegex(m["photos"][-1].replace(os.sep, "/"), r"/locs/L\d/(wide|a|b)\.jpg$")
            self.assertIn("= the empty place behind the speaker" if not m["photos"][-1].endswith("wide.jpg")
                          else "= this empty place", m["prompt"])
        self.assertTrue(os.listdir(os.path.join(jd, "locs")))
        self.assertTrue(os.listdir(os.path.join(jd, "raw")))                # meta.ai's answers are kept
        self.assertEqual(engine._running(), {})

    def test_a_stopped_set_up_is_queued_again(self):
        sr = engine.new_series("cn_ceo", auto=True)
        sid, job = sr["id"], engine.setup_job(sr["id"])
        res = engine.step(None, {"job": job, "series": sid, "n": 0}, self.logs.append)  # pitch, then "restart"
        self.assertTrue(res.get("_next"))
        self.assertIn(job, engine._running())
        self.tasks["x"] = {"kind": "drama", "args": {"job": job}, "status": "queued"}
        self.assertEqual(engine.resume_interrupted(), [])                # still queued: left alone
        self.tasks.clear()
        self.assertEqual(engine.resume_interrupted(), [job])
        self.assertEqual(self.queued, [(sid, job, 0)])

    def test_quota_pauses_and_the_ticker_resumes(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid, job = sr["id"], engine.setup_job(sr["id"])
        self.allowed = (False, "ละครใช้ครบ 20 ช็อตของวันนี้แล้ว")
        res, _ = self.run_job(sid, job, 0)
        self.assertEqual(res["paused"], "ละครใช้ครบ 20 ช็อตของวันนี้แล้ว")
        sr = engine.load(sid)
        self.assertEqual((sr["stage"], sr["paused"]), ("faces", "ละครใช้ครบ 20 ช็อตของวันนี้แล้ว"))
        self.assertEqual(engine.resume_paused(), [])                     # still not allowed
        self.allowed = (True, "")
        self.assertEqual(engine.resume_paused(), [job])
        self.assertIsNone(engine.load(sid)["paused"])
        self.assertEqual(self.queued, [(sid, job, 0)])

    def test_a_daily_limit_mid_episode_pauses_it(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid = sr["id"]
        self.run_job(sid, engine.setup_job(sid), 0)
        with mock.patch.dict(os.environ, {"AC_FAKE_LIMIT_AT": str(fake_meta.STATE["videos"] + 3)}):
            res, _ = self.run_job(sid, f"drama-{sid}-ep01", 1)
        self.assertEqual(res["paused"], "โควตา meta.ai ของวันนี้เต็ม")
        e1 = engine.load(sid)["episodes"][0]
        self.assertTrue(e1["status"].startswith("พัก"))
        jd = os.path.join(self.jobs, f"drama-{sid}-ep01")
        ep = _json(os.path.join(jd, "episode.json"))
        self.assertEqual(sum(1 for s in ep["shots"] if s.get("clip")), 2)  # the two shots made before the limit stay

    def test_an_error_is_kept_on_the_series(self):
        sr = engine.new_series("mystery")
        sid, job = sr["id"], engine.setup_job(sr["id"])
        with mock.patch.object(writers, "chat", side_effect=RuntimeError("meta.ai ไม่ตอบ")):
            with self.assertRaises(RuntimeError):
                engine.step(None, {"job": job, "series": sid, "n": 0}, self.logs.append)
        self.assertEqual(engine.load(sid)["error"], "meta.ai ไม่ตอบ")
        self.assertEqual(engine._running(), {})

    def test_a_character_added_later_gets_his_look_before_any_face(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid = sr["id"]
        self.run_job(sid, engine.setup_job(sid), 0)               # pitch, bible, four faces: ready
        videos = fake_meta.STATE["videos"]
        c = engine.add_cast(sid, "เว่ยฉางหมิง", "คู่หมั้นของนางเอก ภายนอกสุภาพ", "m", look="ชุดขาวครีม ยิ้มอ่อนโยน")
        self.assertEqual((c["code"], c["look"], c["look_hint"]), ("E", "", "ชุดขาวครีม ยิ้มอ่อนโยน"))
        self.assertTrue(c["look_pending"] and c["voice_auto"] and c["voice"])  # the genre's voice until meta.ai's
        with self.assertRaises(ValueError):
            engine.add_cast(sid, "เว่ยฉางหมิง")                    # the same name twice
        with self.assertRaises(RuntimeError):
            engine.make_face(sid, "E")                            # never a face from an empty look
        res, steps = self.run_job(sid, engine.setup_job(sid), 0)
        self.assertEqual((res, len(steps)), ({"stage": "ready"}, 1))
        e = engine.load(sid)["cast"][-1]
        self.assertTrue(e["look"].startswith("Chinese man") and e["look_short"])
        self.assertEqual(e["voice"], "soft polite man's voice that turns cold")
        self.assertFalse({"look_pending", "look_hint", "voice_auto"} & set(e))
        self.assertFalse(engine.has_face(e))
        self.assertEqual(fake_meta.STATE["videos"], videos)       # no meta.ai video: his face comes later
        self.assertTrue(any("looks" in fn for fn in os.listdir(os.path.join(engine.sdir(sid), "raw"))))
        # one added while an episode waits is written before its script, and keeps the voice she was given
        f = engine.add_cast(sid, "แม่นมหลี่", "แม่นมของจวน", "f", voice="low husky voice")
        job, n = engine.add_episode(sid)
        jd = os.path.join(self.jobs, job)
        os.makedirs(jd, exist_ok=True)
        res = engine.step(jd, {"job": job, "series": sid, "n": n}, self.logs.append)
        self.assertEqual(res, {"_next": True, "stage": "looks"})
        f = engine.load(sid)["cast"][-1]
        self.assertTrue(f["look"].startswith("Chinese woman"))
        self.assertEqual(f["voice"], "low husky voice")
        self.assertFalse(os.path.exists(os.path.join(jd, "episode.json")))
        engine.add_cast(sid, "คนที่เจ็ด", look="Chinese man, 40, square face, short beard, grey robe")
        engine.add_cast(sid, "คนที่แปด", look="Chinese woman, 60, thin face, white hair bun, brown robe")
        self.assertEqual([x["gender"] for x in engine.load(sid)["cast"][-2:]], ["m", "f"])
        with self.assertRaises(ValueError):
            engine.add_cast(sid, "คนที่เก้า")                       # eight is the most

    def test_the_ticker_writes_a_look_the_set_up_missed(self):
        sr = engine.new_series("cn_rebirth")
        sid, job = sr["id"], engine.setup_job(sr["id"])
        engine.update(sid, lambda s: s.update(stage="ready", cast=made_series()["cast"][:2]))
        engine.add_cast(sid, "เว่ยฉางหมิง", "คู่หมั้น", "m")
        self.tasks["x"] = {"kind": "drama", "args": {"job": job}, "status": "running"}
        self.assertEqual(engine.resume_looks(), [])               # the set-up is busy and sees it itself
        self.tasks.clear()
        engine.mark(sid, 0, error="meta.ai ไม่ตอบ")
        self.assertEqual(engine.resume_looks(), [])               # after an error the owner presses retry
        engine.mark(sid, 0, error=None)
        self.assertEqual(engine.resume_looks(), [job])
        self.assertEqual(self.queued, [(sid, job, 0)])

    def test_plates_with_people_are_made_once_more_and_never_attached(self):
        sr = engine.new_series("cn_rebirth")
        sid, job = sr["id"], engine.setup_job(sr["id"])
        engine.update(sid, lambda s: s.update(stage="ready", cast=made_series()["cast"][:2], locs={
            "L1": {"name": "ห้องหอ", "desc": "bridal chamber, red silk curtains, guests crowding at the door"}}))
        real = engine.faces.plates
        areas = iter([{"wide": 0.0, "a": 0.05, "b": 0.0}, {"wide": 0.0, "a": 0.02, "b": 0.0},   # two tries
                      {"wide": 0.0, "a": 0.0, "b": 0.3}, {"wide": 0.0, "a": 0.0, "b": 0.0}])  # a retake, two tries

        def plates(video, out_dir):
            got, ar = real(video, out_dir), next(areas)
            return {k: dict(v, face_area=ar[k]) for k, v in got.items()}
        c = self.client()
        with mock.patch.object(engine.faces, "plates", plates):
            self.assertEqual(c.post(f"/api/studio/series/{sid}/locs", json={}).status_code, 200)
            self.assertEqual((engine.load(sid)["stage"], self.queued[-1]), ("locs", (sid, job, 0)))
            res, steps = self.run_job(sid, job, 0)
            self.assertEqual((res, len(steps)), ({"stage": "ready"}, 3))   # two clips, then ready
            ps = [m["prompt"] for m in self.made]
            self.assertNotIn("guests", ps[0])
            self.assertEqual(["Completely empty" in p for p in ps], [False, True])  # the second one spells it out
            x = engine.load(sid)["locs"]["L1"]
            self.assertEqual((x["plate_tries"], x["people_in_plate"], x["plates"]["a"]["faces"]), (2, True, 0.02))
            self.assertFalse(engine.needs_plates(x))                          # two tries: no more
            self.assertEqual(engine.loc_photo(sid, "L1", "a")[1], "b")        # side a shows a face: never attached
            self.assertEqual(engine.loc_photo(sid, "L1", "wide")[1], "wide")
            r = c.get(f"/api/studio/series/{sid}").get_json()["locs"][0]
            self.assertEqual(([p["name"] for p in r["plates"]], [p["people"] for p in r["plates"]], r["people"]),
                             (["wide", "a", "b"], [False, True, False], True))
            for url in (r["plates"][0]["url"], r["clip_url"]):
                self.assertEqual(c.get(url).status_code, 200, url)
            for bad in ("L1/c.jpg", "L1/wide.png", "L9/wide.jpg", "X1/wide.jpg", "L1/..%2Fx.jpg"):
                self.assertEqual(c.get(f"/api/studio/series/{sid}/loc/{bad}").status_code, 404, bad)
            self.assertEqual(c.post(f"/api/studio/series/{sid}/locs", json={}).status_code, 409)  # nothing to make
            # the owner asks for new ones: the next clip replaces them even though side b shows someone
            self.assertEqual(c.post(f"/api/studio/series/{sid}/loc/L1/retake", json={}).status_code, 200)
            self.assertTrue(engine.load(sid)["locs"]["L1"]["plate_redo"])
            res, steps = self.run_job(sid, job, 0)
            self.assertEqual((res, len(steps)), ({"stage": "ready"}, 3))
        x = engine.load(sid)["locs"]["L1"]
        self.assertEqual((x["plate_tries"], x.get("people_in_plate"), x["plates"]["b"]["faces"]), (2, None, 0.0))
        self.assertNotIn("plate_redo", x)
        self.assertEqual(len([f for f in os.listdir(os.path.join(engine.sdir(sid), "locs", "L1")) if f.endswith(".mp4")]), 1)

    def test_a_place_meta_ai_cannot_make_is_skipped_until_asked_again(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid, job = sr["id"], engine.setup_job(sr["id"])
        real = fake_meta.video

        def video(prompt, out_dir, photos=None, log=print):
            if "courtyard" in prompt and "establishing shot" in prompt:
                raise RuntimeError("meta.ai ขัดข้อง: Something went wrong")
            return real(prompt, out_dir, photos, log)
        with mock.patch.object(fake_meta, "video", video):
            res, steps = self.run_job(sid, job, 0)
        self.assertEqual((res, len(steps)), ({"stage": "ready"}, 10))   # L2 failed, the rest went on
        x = engine.load(sid)["locs"]["L2"]
        self.assertIn("Something went wrong", x["plate_error"])
        self.assertFalse(engine.needs_plates(x))
        self.assertEqual(engine.loc_photo(sid, "L2", "a"), (None, None))
        c = self.client()
        r = c.get(f"/api/studio/series/{sid}").get_json()["locs"][1]
        self.assertEqual((r["code"], r["plates"], bool(r["error"])), ("L2", [], True))
        self.assertEqual(c.post(f"/api/studio/series/{sid}/locs", json={"codes": ["L2"]}).status_code, 200)
        x = engine.load(sid)["locs"]["L2"]
        self.assertTrue("plate_error" not in x and engine.needs_plates(x))
        res, steps = self.run_job(sid, job, 0)
        self.assertEqual((res, len(steps)), ({"stage": "ready"}, 2))
        self.assertEqual(sorted(engine.load(sid)["locs"]["L2"]["plates"]), ["a", "b", "wide"])

    def test_the_daily_limit_pauses_the_plates_and_the_ticker_resumes(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid, job = sr["id"], engine.setup_job(sr["id"])
        with mock.patch.dict(os.environ, {"AC_FAKE_LIMIT_AT": str(fake_meta.STATE["videos"] + 6)}):
            res, _ = self.run_job(sid, job, 0)                          # four faces and L1's plates, then the limit
        self.assertEqual(res["paused"], "โควตา meta.ai ของวันนี้เต็ม")
        sr = engine.load(sid)
        self.assertEqual((sr["stage"], bool(sr["paused"]), bool(sr["locs"]["L1"].get("plates"))), ("locs", True, True))
        self.assertFalse(sr["locs"]["L2"].get("plate_error"))           # the limit is no failure of the place
        self.assertEqual(engine.resume_paused(), [job])
        self.assertEqual(self.queued[-1], (sid, job, 0))

    def test_an_episode_makes_the_plates_its_places_lack_first(self):
        sr = engine.new_series("cn_rebirth", auto=True)
        sid = sr["id"]
        self.run_job(sid, engine.setup_job(sid), 0)
        for k in ("plates", "plate_tries", "plate_clip"):               # as if the script had added L2
            engine.update(sid, lambda s: s["locs"]["L2"].pop(k, None))
        res, steps = self.run_job(sid, f"drama-{sid}-ep01", 1)
        stages = [x.get("stage") for x in steps]
        self.assertEqual(stages[:3], ["script", "loc L2", "shot 1/12"])  # before any shot
        self.assertEqual(sorted(engine.load(sid)["locs"]["L2"]["plates"]), ["a", "b", "wide"])

    def test_an_old_still_is_attached_only_without_a_face(self):
        sr = engine.new_series("cn_rebirth")
        sid = sr["id"]
        d = os.path.join(engine.sdir(sid), "locs")
        os.makedirs(d)
        _clip(os.path.join(self.tmp, "x.mp4"), 2)
        from studio.editkit import ff
        ff.run(["-ss", "1", "-i", os.path.join(self.tmp, "x.mp4"), "-frames:v", "1", os.path.join(d, "L1.jpg")])
        engine.update(sid, lambda s: s.update(locs={"L1": {"name": "ห้อง", "desc": "room", "still": "locs/L1.jpg"}}))
        self.assertEqual(engine.loc_photo(sid, "L1", "a"), (os.path.join(d, "L1.jpg"), None))  # no face in it
        self.assertEqual(engine.load(sid)["locs"]["L1"]["still_faces"], 0.0)                 # looked once, kept
        engine.update(sid, lambda s: s["locs"]["L1"].update(still_faces=0.2))                 # a woman's close-up
        self.assertEqual(engine.loc_photo(sid, "L1", "a"), (None, None))

    # ---------- the API's guards ----------
    def client(self):
        from flask import Flask
        from studio import routes
        import studio.series_api  # noqa: F401  (adds its routes to the blueprint)
        app = Flask("story-test")
        app.register_blueprint(routes.bp)
        return app.test_client()

    def test_api_guards(self):
        import library
        sr = engine.new_series("cn_rebirth")
        sid = sr["id"]
        cast = made_series()["cast"][:2]
        mid = library.save("model", {"name": "หลินเยว่", "look": cast[0]["look"], "face": 1, "kind": "drama"})
        os.makedirs(library.PHOTOS, exist_ok=True)
        shutil.copyfile(self.stock[0], os.path.join(library.PHOTOS, f"{mid}.jpg"))  # any file stands for a photo
        library.save("model", {**library.get("model", mid), "photo": f"{mid}.jpg"})
        cast[0]["model_id"] = mid
        engine.update(sid, lambda s: s.update(stage="ready", cast=cast))
        c = self.client()
        r = c.post(f"/api/studio/series/{sid}/episode", json={})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.queued[-1], (sid, f"drama-{sid}-ep01", 1))
        r = c.post(f"/api/studio/series/{sid}/episode", json={})          # episode 1 is not finished
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["n"], 1)
        r = c.get(f"/api/studio/series/{sid}/ep/1")                       # no script yet
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["pending"])
        r = c.post(f"/api/studio/series/{sid}/cast/A", json={"look": "someone else entirely"})
        self.assertEqual(r.status_code, 409)                               # A already has a face
        r = c.post(f"/api/studio/series/{sid}/cast/B", json={"voice": "soft and slow"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(engine.load(sid)["cast"][1]["voice"], "soft and slow")
        for bad in (f"/api/studio/series/{sid}/face/AB.jpg", f"/api/studio/series/{sid}/loc/X1.jpg",
                    f"/api/studio/series/{sid}/loc/L1/wide.jpg", f"/api/studio/series/{sid}/loc/L1/clip.mp4",
                    "/api/studio/series/a.b", f"/api/studio/series/{sid}/ep/9"):
            self.assertEqual(c.get(bad).status_code, 404, bad)
        engine.mark(sid, 1, status=engine.DONE)
        r = c.post(f"/api/studio/series/{sid}/episode", json={"idea": "อ๋องมาที่จวน"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["n"], 2)

    def test_api_a_recut_in_the_episode_look_can_become_its_file(self):
        sr = engine.new_series("cn_rebirth")
        sid, job = sr["id"], f"drama-{sr['id']}-ep01"
        engine.update(sid, lambda s: s.update(stage="ready", cast=made_series()["cast"][:2],
                                              episodes=[{"n": 1, "job": job, "status": engine.DONE}]))
        d = os.path.join(self.jobs, job)
        os.makedirs(os.path.join(d, "edit", "out"))
        with open(os.path.join(d, "episode.json"), "w", encoding="utf-8") as f:
            json.dump({"n": 1, "title": "ตอนแรก", "shots": [], "out": "drama_palace"}, f)
        out, final = os.path.join(d, "edit", "out", "drama_palace.mp4"), os.path.join(d, "final.mp4")
        for p in (out, final):                                      # the engine's own edit, copied to final.mp4
            with open(p, "wb") as f:
                f.write(b"first cut")
        c, url = self.client(), f"/api/studio/series/{sid}/ep/1"
        r = c.get(url).get_json()
        self.assertEqual((r["look"], r["outs"], r["newer"]), ("drama_palace", ["drama_palace"], []))
        with open(out, "wb") as f:                                  # cut again in the same look, same size
            f.write(b"first cuT")
        st = os.stat(final)
        os.utime(out, (st.st_atime + 5, st.st_mtime + 5))
        self.assertEqual(c.get(url).get_json()["newer"], ["drama_palace"])
        with open(out, "wb") as f:                                  # and with new sound effects
            f.write(b"cut again with the recorded sounds")
        self.assertEqual(c.get(url).get_json()["newer"], ["drama_palace"])
        with mock.patch("studio.library.index._posts", lambda: {}):
            self.assertEqual(c.post(url + "/use", json={"look": "drama_palace"}).status_code, 200)
        self.assertEqual(c.get(url).get_json()["newer"], [])
        with open(final, "rb") as f:
            self.assertEqual(f.read(), b"cut again with the recorded sounds")

    def test_api_add_a_character(self):
        sr = engine.new_series("cn_rebirth")
        sid, setup = sr["id"], (sr["id"], engine.setup_job(sr["id"]), 0)
        c = self.client()
        add = f"/api/studio/series/{sid}/cast"
        self.assertEqual(c.post(add, json={"name": "เว่ยฉางหมิง"}).status_code, 409)   # no bible yet
        engine.update(sid, lambda s: s.update(stage="ready", cast=made_series()["cast"][:2]))
        self.assertEqual(c.post(add, json={"role": "คู่หมั้น"}).status_code, 400)       # no name
        r = c.post(add, json={"name": "  เว่ยฉางหมิง ", "role": "คู่หมั้นของนางเอก", "gender": "m",
                              "secret": "ร่วมมือกับแม่เลี้ยง"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        new = d["cast"][-1]
        self.assertEqual((d["added"], new["name"], new["gender"], new["look"], new["look_pending"]),
                         ("C", "เว่ยฉางหมิง", "m", "", True))
        self.assertEqual(self.queued[-1], setup)                                         # meta.ai writes his look
        self.assertEqual(c.post(add, json={"name": "เว่ยฉางหมิง"}).status_code, 409)     # the same name again
        n = len(self.queued)
        r = c.post(add, json={"name": "แม่นมหลี่", "gender": "f", "voice": "warm old woman's voice",
                              "look": "Chinese woman, 55, kind round face, grey hair bun, plain brown robe"})
        self.assertFalse(r.get_json()["cast"][-1]["look_pending"])
        self.assertEqual(len(self.queued), n)                                            # nothing to write
        r = c.post(f"/api/studio/series/{sid}/cast/D", json={"look": "ผมขาว ใจดี"})       # Thai on the card: a hint
        self.assertTrue(r.get_json()["cast"][-1]["look_pending"])
        self.assertEqual(engine.load(sid)["cast"][-1]["look_hint"], "ผมขาว ใจดี")
        r = c.post(f"/api/studio/series/{sid}/cast/C",
                   json={"look": "Chinese man, 24, gentle narrow face, long black hair, cream robe"})
        self.assertFalse(r.get_json()["cast"][2]["look_pending"])                       # his own look ends the wait
        self.queued.clear()
        self.assertEqual(c.post(f"/api/studio/series/{sid}/retry", json={}).status_code, 200)
        self.assertEqual(self.queued, [setup])                                           # D still waits


if __name__ == "__main__":
    unittest.main()
