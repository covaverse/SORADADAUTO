"""Editor pieces that need neither ffmpeg nor the card browser.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
if APP not in sys.path:
    sys.path.insert(0, APP)

import numpy as np  # noqa: E402

from studio.editkit import analyze, encode, motion, plan, textkit  # noqa: E402


def segs_of(line):
    """Stand-in for Intl.Segmenter: Thai words given with '/' between them, spaces kept as their own segments."""
    out = []
    for part in line.split(" "):
        if out:
            out.append((" ", False))
        for w in part.split("/"):
            if w:
                out.append((w, True))
    return out


def width(text):
    return 40.0 * len(text)


class Phrases(unittest.TestCase):
    def test_punctuation_sticks_to_the_word_before(self):
        toks = textkit.tokens("ฮึบ!ไป", [("ฮึบ", True), ("!", False), ("ไป", True)])
        self.assertEqual([t[0] for t in toks], ["ฮึบ!", "ไป"])

    def test_short_clause_joins_the_next(self):
        line = "ฮึบ! ใบ/ที่/หนึ่ง"
        segs = segs_of(line)
        cl = textkit.clauses(textkit.tokens(line.replace("/", ""), segs))
        self.assertEqual(len(cl), 1)

    def test_never_cuts_inside_a_word_and_fits(self):
        words = ["กระโดด", "ได้", "สูง", "สุด", "ก็", "แค่", "ถึง", "ขอบ", "ชาม", "ข้าว"]
        line = "".join(words)
        segs = [(w, True) for w in words]
        ev = textkit.phrases(line, None, segs, width, max_px=400, max_lines=2, speech=(0.0, 4.0))
        for e in ev:
            for ln in e["lines"]:
                self.assertLessEqual(width(ln), 400)
        joined = "".join("".join(e["lines"]) for e in ev)
        self.assertEqual(joined, line)
        pieces = [ln for e in ev for ln in e["lines"]]
        bounds, pos = set(), 0
        for w in words:
            pos += len(w)
            bounds.add(pos)
        pos = 0
        for p in pieces[:-1]:
            pos += len(p)
            self.assertIn(pos, bounds)

    def test_times_follow_the_letters(self):
        line = "ก ข"
        letter_t = [1.0, 1.5, 2.0]
        ev = textkit.phrases(line, letter_t, [("ก", True), (" ", False), ("ข", True)], width, max_px=1000)
        self.assertEqual(len(ev), 1)
        self.assertAlmostEqual(ev[0]["s"], 0.92, places=2)
        self.assertGreaterEqual(ev[0]["e"] - ev[0]["s"], 0.55)

    def test_ass_keyword_colour_and_reset(self):
        st = {"font": "Kanit", "ass_font": "Kanit", "size": 64, "color": "#FFFFFF", "outline": "#101010",
              "outline_px": 6, "kw_color": "#FFD400", "y": 1330, "weight": 700}
        with tempfile.TemporaryDirectory() as d:
            p = textkit.build_ass([{"s": 1, "e": 2, "lines": ["ส้มโอแมว"], "kw": ["ส้มโอ", "ส้มโอแมว"]}], st,
                                  os.path.join(d, "x.ass"))
            with open(p, encoding="utf-8-sig") as f:
                txt = f.read()
        row = [l for l in txt.splitlines() if l.startswith("Dialogue")][0]
        self.assertEqual(row.count("&H0000D4FF"), 1)      # only the longer key word is coloured
        self.assertIn("\\c&H00FFFFFF", row)               # and the colour goes back to the style's
        self.assertIn("MarginV".lower(), txt.lower())

    def test_ass_colour(self):
        self.assertEqual(textkit.ass_color("#FF8000"), "&H000080FF")
        self.assertEqual(textkit.ass_color("#000000@120"), "&H78000000")


class PlanHelpers(unittest.TestCase):
    def test_cn_numbers(self):
        self.assertEqual([plan.cn_num(n) for n in (1, 9, 10, 12, 20, 31)], ["一", "九", "十", "十二", "二十", "三十一"])

    def test_short_role_cuts_at_a_space(self):
        r = plan.short_role("แมวส้มอ้วน ใจสู้ ซื่อๆ กระโดดขึ้นกำแพงไม่เคยถึง", 20)
        self.assertEqual(r, "แมวส้มอ้วน ใจสู้")

    def test_hook_words(self):
        self.assertEqual(plan.hook_words("a | b [ครั้งที่ร้อย] | [x] c"), ["ครั้งที่ร้อย", "x"])

    def test_episode_name_never_repeats_the_series(self):
        sr = {"title": "ตื่นมาก่อนตาย", "outline": [{"n": "1", "title": "คืนวิวาห์ที่ไม่ได้ตาย"}, {"n": "2", "title": ""}]}
        ep = {"n": 1, "title": "ตื่นมาก่อนตาย ตอนที่ 1"}
        self.assertEqual(plan.episode_name(ep, "ตื่นมาก่อนตาย", sr), "คืนวิวาห์ที่ไม่ได้ตาย")
        self.assertEqual(plan.episode_name(dict(ep, n=2), "ตื่นมาก่อนตาย", sr), "")
        self.assertEqual(plan.episode_name(dict(ep, title="ตอนที่ 1: ยาพิษในถ้วยทอง"), "ตื่นมาก่อนตาย", sr),
                         "ยาพิษในถ้วยทอง")
        self.assertEqual(plan.episode_name({"n": 1, "title": "ยาพิษ"}, "", {}), "ยาพิษ")

    def test_from_clips_map_back_with_manual_trims(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "clips"))
            open(os.path.join(d, "clips", "meta_1.mp4"), "wb").close()
            ep = {"shots": [{"n": 3, "clip": "meta_1_from0.10.mp4"}, {"n": 4, "clip": "meta_2.mp4"}],
                  "cut": {"end": {"4": 6.5}}}
            s = plan.source_shots(d, ep)
        self.assertEqual(s[0]["clip"], "meta_1.mp4")
        self.assertAlmostEqual(s[0]["head_manual"], 0.10)
        self.assertEqual(s[1]["clip"], "meta_2.mp4")
        self.assertAlmostEqual(s[1]["end_manual"], 6.5)


class Budget(unittest.TestCase):
    def test_budget_keeps_the_file_under_the_limit(self):
        for dur in (30, 60, 110, 180):
            kbps = encode.budget_kbps(dur, 44)
            mb = (kbps + 128) * 1000 / 8 * dur / encode.MIB
            self.assertLess(mb, 44, dur)

    def test_floor_and_cap(self):
        self.assertEqual(encode.budget_kbps(5, 44), 14000)
        self.assertEqual(encode.budget_kbps(100000, 44), 700)


class CardTemplating(unittest.TestCase):
    """Card text comes from meta.ai scripts and product titles: it must never become markup or script."""
    BAD = "x</script><script>alert(1)</script> & <!-- " + chr(0x2028) + chr(0x2029)

    def test_script_values_cannot_close_the_script(self):
        out = motion._subst("var raw = {{{v}}};", {"v": json.dumps(self.BAD, ensure_ascii=False)})
        for s in ("</script>", "<script>", "<!--", chr(0x2028), chr(0x2029)):
            self.assertNotIn(s, out)
        self.assertEqual(json.loads(out[len("var raw = "):-1]), self.BAD)

    def test_plain_text_and_objects_in_scripts_are_json_encoded(self):
        out = motion._subst("{{{a}}}|{{{b}}}", {"a": "a</script>", "b": {"k": "<x>"}})
        a, b = out.split("|")
        self.assertEqual(json.loads(a), "a</script>")
        self.assertEqual(json.loads(b), {"k": "<x>"})
        self.assertNotIn("<", out)

    def test_html_values_are_escaped(self):
        self.assertEqual(motion._subst("<p>{{t}}</p>", {"t": "<b>&"}), "<p>&lt;b&gt;&amp;</p>")

    def test_theme_values_cannot_break_out_of_the_style(self):
        page = motion.card_html("hook_drama", {"hook_json": '"x"'},
                                {"acc": "#e9c46a", "bad": "red}</style><script>alert(1)</script>"}, 100, 100, (0.6, 1.2, 0.4))
        self.assertIn("--acc:#e9c46a", page)
        self.assertNotIn("--bad", page)

    def test_title_separator_only_with_a_name(self):
        page = motion.card_html("title_power", {"ep": "EP1", "name": ""}, {}, 100, 100, (0.6, 1.2, 0.4))
        self.assertNotIn(" · ", page)
        page = motion.card_html("title_power", {"ep": "EP1", "name": "นิล"}, {}, 100, 100, (0.6, 1.2, 0.4))
        self.assertIn("EP1 · นิล", page)


class CardFrames(unittest.TestCase):
    """A card's hold must never freeze a reveal halfway: the intro runs on until the last entrance lands."""

    def plan(self, *a, **k):
        from studio.editkit.motion_worker import frame_plan
        return frame_plan(*a, **k)

    def shown(self, fr):
        return sum(d for _, d, _ in fr)

    def test_plain_card(self):
        fr = self.plan(0.45, 2.4, 0.3, 30)
        self.assertEqual(sum(1 for f in fr if f[2]), 1)                # one held frame
        self.assertEqual(sum(1 for f in fr if not f[2] and f[0] < 0.45), 14)
        self.assertAlmostEqual(self.shown(fr), 0.45 + 2.4 + 0.3 + 1 / 30, places=6)

    def test_late_reveal_extends_the_intro(self):
        fr = self.plan(0.45, 2.4, 0.3, 30, settle=1.05)
        moving = [t for t, _, held in fr if not held and t < 0.45 + 2.4]
        self.assertGreaterEqual(max(moving), 1.0)                      # frames keep moving until 1.05 s
        held = [f for f in fr if f[2]]
        self.assertEqual(len(held), 1)
        self.assertGreaterEqual(held[0][0], 1.05 - 1 / 30)
        self.assertAlmostEqual(self.shown(fr), 0.45 + 2.4 + 0.3 + 1 / 30, places=6)

    def test_reveal_never_eats_the_whole_hold(self):
        fr = self.plan(0.3, 0.6, 0.2, 30, settle=5)
        held = [f for f in fr if f[2]]
        self.assertEqual(len(held), 1)
        self.assertGreaterEqual(held[0][1], 0.25 - 1e-6)                # at least a quarter second held
        self.assertAlmostEqual(self.shown(fr), 0.3 + 0.6 + 0.2 + 1 / 30, places=6)

    def test_hold_fps(self):
        fr = self.plan(0.55, 2.0, 0.3, 30, hold_fps=10, settle=0.8)
        held = [f for f in fr if f[2]]
        self.assertTrue(17 <= len(held) <= 18)                          # 1.75 s of hold at 10 fps
        self.assertAlmostEqual(self.shown(fr), 0.55 + 2.0 + 0.3 + 1 / 30, places=6)


def W(w, s, e):
    return {"w": w, "s": s, "e": e, "p": 0.9}


LINE = "ท่านพี่ตื่นแล้วหรือเจ้าคะ ยานี้จะช่วยให้หลับสบาย"
# the line as Whisper hears it: the first two words come while the clip still shows the reference photo
HEARD = [W("ท่านพี่", 0.6, 1.1), W("ตื่นแล้วหรือเจ้าคะ", 1.2, 2.3), W("ยานี้", 2.6, 3.0), W("จะช่วยให้", 3.1, 3.6),
         W("หลับสบาย", 3.7, 4.3)]


class CutIn(unittest.TestCase):
    def test_line_begun_over_the_photo_is_led_in(self):
        head, lead, kept, moved = analyze.cut_in(HEARD, 2.29, LINE)
        self.assertEqual(head, 2.29)                       # the picture still starts at the cut
        self.assertAlmostEqual(lead, 2.29 - 0.52, places=3)  # the sound starts just before the first word
        self.assertEqual(len(kept), 5)
        self.assertFalse(moved)

    def test_first_shot_moves_the_cut_past_a_split_word(self):
        head, lead, kept, moved = analyze.cut_in(HEARD, 2.0, LINE, lead_max=0.0)
        self.assertEqual(lead, 0.0)
        self.assertTrue(moved)
        self.assertAlmostEqual(head, 2.32, places=3)
        self.assertEqual([w["w"] for w in kept], ["ยานี้", "จะช่วยให้", "หลับสบาย"])

    def test_words_that_are_not_the_line_stay_out(self):
        junk = [W("ขอบคุณ", 0.4, 0.9), W("ที่รับชม", 0.9, 1.6)] + [dict(w, s=w["s"] + 2.4, e=w["e"] + 2.4) for w in HEARD]
        head, lead, kept, moved = analyze.cut_in(junk, 2.0, LINE)
        self.assertEqual(lead, 0.0)
        self.assertEqual(len(kept), 5)
        self.assertFalse(moved)

    def test_lead_never_longer_than_the_limit(self):
        head, lead, kept, _ = analyze.cut_in(HEARD, 2.29, LINE, lead_max=1.5)
        self.assertLessEqual(lead, 1.5)
        self.assertEqual(kept[0]["w"], "ตื่นแล้วหรือเจ้าคะ")  # the word said too early is left out

    def test_nothing_before_the_cut(self):
        late = [dict(w, s=w["s"] + 2.0, e=w["e"] + 2.0) for w in HEARD]
        self.assertEqual(analyze.cut_in(late, 1.2, LINE), (1.2, 0.0, late, False))
        self.assertEqual(analyze.cut_in(HEARD, 0.0, LINE)[:2], (0.0, 0.0))


LINE6 = "หยุดเดี๋ยวนี้ กลางคืนวิวาห์ยังไม่สงบ"
# Whisper dates the first word from the start of the clip; the voice starts at 2.6 s, just before the cut at 2.74
HEARD6 = [W("ห", 0.0, 0.0), W("ยุด", 0.0, 2.72), W("เดี๋ยวนี้", 2.74, 3.34), W("กลางคืนวิวาห์", 3.62, 4.4),
          W("ยังไม่สงบ", 4.5, 5.2)]
VOICE6 = [[0.3, 0.36], [2.6, 3.38], [3.6, 5.3]]


class Onset(unittest.TestCase):
    def test_whisper_dating_from_the_clip_start_is_corrected(self):
        self.assertAlmostEqual(analyze.onset(0.0, VOICE6, 2.74), 2.55)   # the 0.06 s blip at 0.3 is no voice

    def test_whisper_slightly_early_stands(self):
        self.assertEqual(analyze.onset(0.92, [[1.06, 2.52]], 2.29), 0.92)

    def test_no_voice_before_the_limit(self):
        self.assertEqual(analyze.onset(0.0, [[3.0, 4.0]], 2.74), 0.0)
        self.assertEqual(analyze.onset(1.0, None, 2.0), 1.0)

    def test_lead_starts_with_the_voice(self):
        head, lead, kept, moved = analyze.cut_in(HEARD6, 2.74, LINE6, voice=VOICE6)
        self.assertEqual(head, 2.74)
        self.assertAlmostEqual(lead, 2.74 - (2.55 - analyze.LEAD_PAD), places=3)
        self.assertEqual(kept[1]["w"], "ยุด")
        self.assertFalse(moved)

    def test_words_dated_before_the_cut_but_heard_after_it(self):
        # the melt ends at 1.87; Whisper puts "หยุด" from 0.0, but the voice only starts at 2.6: no lead, no move
        head, lead, kept, moved = analyze.cut_in(HEARD6, 1.87, LINE6, voice=VOICE6)
        self.assertEqual((head, lead, moved), (1.87, 0.0, False))
        self.assertEqual(kept[1]["w"], "ยุด")
        head, lead, kept, moved = analyze.cut_in(HEARD6, 1.87, LINE6, lead_max=0.0, voice=VOICE6)
        self.assertEqual((head, lead, moved), (1.87, 0.0, False))
        self.assertEqual(kept[0]["w"], "ยุด")

    def test_a_word_really_split_by_the_cut_still_moves_it(self):
        head, lead, kept, moved = analyze.cut_in(HEARD, 2.0, LINE, lead_max=0.0, voice=[[0.6, 4.3]])
        self.assertTrue(moved)
        self.assertAlmostEqual(head, 2.32, places=3)

    def test_voiced_stretches(self):
        sr = analyze.SR16
        t = np.arange(int(4 * sr)) / sr
        room = np.random.default_rng(5).normal(0, 0.003, len(t))
        a = (np.where((t > 1.0) & (t < 2.0), 0.3 * np.sin(2 * np.pi * 220 * t), 0.0) + room).astype(np.float32)
        a[int(1.45 * sr):int(1.53 * sr)] = room[:int(1.53 * sr) - int(1.45 * sr)]  # a short gap inside is bridged
        v = analyze.voiced(a)
        self.assertEqual(len(v), 1, v)
        self.assertAlmostEqual(v[0][0], 1.0, delta=0.03)
        self.assertAlmostEqual(v[0][1], 2.0, delta=0.03)
        self.assertEqual(analyze.voiced(np.zeros(sr, np.float32)), [])
        self.assertEqual(analyze.voiced(room.astype(np.float32)), [])  # room tone alone is no voice


class Tighten(unittest.TestCase):
    """plan.tighten: a shot standing silent before its line starts a beat before it."""
    LATE = [W("ยาหลับสบายหรือ", 3.9, 5.0), W("ยาที่ทำให้ข้า", 5.1, 6.2)]

    def test_long_silence_is_cut_to_a_beat(self):
        self.assertAlmostEqual(plan.tighten(1.21, self.LATE, [[3.95, 6.3]], "CONFLICT", {}), 3.9 - plan.DEAD_KEEP)
        self.assertAlmostEqual(plan.tighten(1.21, self.LATE, None, "TWIST", {}), 3.9 - plan.DEAD_KEEP_TWIST)

    def test_short_silence_stays(self):
        self.assertEqual(plan.tighten(3.0, self.LATE, None, "CONFLICT", {}), 3.0)

    def test_the_look_sets_the_pace(self):
        self.assertEqual(plan.tighten(1.21, self.LATE, None, "CONFLICT", {"dead_max": 0}), 1.21)
        self.assertAlmostEqual(plan.tighten(1.21, self.LATE, None, "CONFLICT", {"dead_max": 2.2, "keep": 1.4}), 2.5)
        self.assertEqual(plan.tighten(1.21, self.LATE, None, "CONFLICT", {"dead_max": 3.0}), 1.21)

    def test_bogus_early_word_uses_the_voice(self):
        self.assertAlmostEqual(plan.tighten(0.0, HEARD6, VOICE6, "CONFLICT", {}), 2.55 - plan.DEAD_KEEP)

    def test_no_words(self):
        self.assertEqual(plan.tighten(1.0, [], None, "CONFLICT", {}), 1.0)


class SubsClearOfCards(unittest.TestCase):
    CARD = [{"kind": "name", "at": 30.04, "timing": [0.45, 0.55, 0.3]}, {"kind": "title", "at": 4.0, "timing": [1, 1, 1]}]

    def test_phrase_said_under_the_card_waits_for_it(self):
        ev = plan.clear_of_cards([{"s": 30.6, "e": 31.9, "lines": ["ข้าได้ยินเสียงระฆัง"]}], self.CARD)
        self.assertEqual(ev[0]["s"], round(30.04 + 1.3 + 0.02, 3))
        self.assertEqual(ev[0]["e"], round(ev[0]["s"] + 0.6, 3))      # still on screen long enough to read

    def test_short_phrase_under_the_card_still_shows(self):
        ev = plan.clear_of_cards([{"s": 30.5, "e": 31.0, "lines": ["หยุด"]}], self.CARD)
        self.assertAlmostEqual(ev[0]["e"] - ev[0]["s"], 0.6)

    def test_phrase_before_the_card_ends_as_it_comes(self):
        ev = plan.clear_of_cards([{"s": 28.0, "e": 30.4, "lines": ["ก"]}], self.CARD)
        self.assertEqual(ev[0]["e"], 30.02)

    def test_other_cards_and_clear_phrases_are_left(self):
        evs = [{"s": 4.5, "e": 6.0, "lines": ["ก"]}, {"s": 31.5, "e": 33.0, "lines": ["ข"]}]
        self.assertEqual(plan.clear_of_cards([dict(e) for e in evs], self.CARD), evs)


class MeltEnd(unittest.TestCase):
    FPS = 24

    def clip(self, melt_s, n_s=8.0, seed=3):
        rng = np.random.default_rng(seed)
        photo = rng.integers(0, 255, (128, 72)).astype(np.float32)
        scene = rng.integers(0, 255, (128, 72)).astype(np.float32)
        fr = []
        for i in range(int(n_s * self.FPS)):
            t = i / self.FPS
            a = min(1.0, t / melt_s) if melt_s else 1.0
            fr.append(np.clip((1 - a) * photo + a * scene + rng.normal(0, 3, photo.shape), 0, 255))
        return np.array(fr, np.uint8), photo.astype(np.uint8)

    def test_cut_where_the_scene_has_taken_over(self):
        fr, photo = self.clip(2.0)
        m = analyze.melt_end(fr, self.FPS, [photo])
        self.assertIsNotNone(m)
        self.assertTrue(1.6 <= m <= 2.4, m)
        head, kind, morph = analyze.head_cut(fr, self.FPS, [photo])
        self.assertEqual(kind, "melt")
        self.assertAlmostEqual(head, m)
        self.assertTrue(morph)

    def test_too_slow_a_melt_is_left_whole(self):
        fr, photo = self.clip(6.0, n_s=10.0)
        self.assertIsNone(analyze.melt_end(fr, self.FPS, [photo]))

    def test_a_shot_that_does_not_open_on_the_photo(self):
        fr, photo = self.clip(2.0)
        other = np.random.default_rng(9).integers(0, 255, photo.shape).astype(np.uint8)
        self.assertIsNone(analyze.melt_end(fr, self.FPS, [other]))

    def test_a_photo_that_just_comes_alive(self):
        rng = np.random.default_rng(4)
        photo = rng.integers(0, 255, (128, 72)).astype(np.float32)
        fr = np.array([np.clip(photo + rng.normal(0, 12, photo.shape), 0, 255) for _ in range(200)], np.uint8)
        self.assertIsNone(analyze.melt_end(fr, self.FPS, [photo.astype(np.uint8)]))


class JCuts(unittest.TestCase):
    """plan.jcuts: room for a line heard before its picture."""

    def shots(self, prev_end_manual=False, prev_dur=10.0, lead=1.5, nh=0):
        pv = {"in": 1.0, "n_src": 120, "nt": 0, "nh": 0, "lead": 0.0, "speech": [1.2, 5.5], "line": "ก",
              "_end_manual": prev_end_manual}
        sh = {"in": 2.29, "n_src": 96, "nt": 0, "nh": nh, "lead": lead, "speech": [0.52, 4.3], "line": LINE,
              "_end_manual": False}
        an = [{"dur": prev_dur, "words": [], "head": 1.0}, {"dur": 10.0, "words": HEARD, "head": 2.29}]
        return [pv, sh], [{}, {}], an

    def test_previous_picture_is_held_for_the_lead(self):
        out, src, an = self.shots()
        plan.jcuts(out, src, an)
        pv, sh = out
        self.assertEqual(pv["a_n"], 120)                  # its own sound still stops where it did
        room = (6.0 - 5.5 - plan.BREATH) + (pv["n_src"] - 120) / plan.FPS
        self.assertGreaterEqual(room + 0.01, sh["lead"])
        self.assertEqual(sh["lead"], 1.5)
        self.assertNotIn("_end_manual", pv)

    def test_name_card_freeze_is_room_enough(self):
        out, src, an = self.shots(lead=1.2, nh=32)        # 1.33 s freeze on this shot's first frame
        plan.jcuts(out, src, an)
        self.assertNotIn("a_n", out[0])
        self.assertEqual(out[1]["lead"], 1.2)

    def test_hand_set_end_is_kept_and_the_lead_shrinks(self):
        out, src, an = self.shots(prev_end_manual=True, lead=analyze.cut_in(HEARD, 2.29, LINE)[1])
        plan.jcuts(out, src, an)
        pv, sh = out
        self.assertNotIn("a_n", pv)
        self.assertEqual(pv["n_src"], 120)
        self.assertLessEqual(sh["lead"], 0.26)            # only the quiet after the last word
        self.assertTrue(sh["in"] >= 2.29)                 # a word split by the cut is skipped, never half-heard

    def test_clip_without_frames_left(self):
        out, src, an = self.shots(prev_dur=6.1)
        plan.jcuts(out, src, an)
        self.assertLessEqual(out[0]["n_src"] - 120, 2)
        self.assertLess(out[1]["lead"], 1.5)


class FirstShotQA(unittest.TestCase):
    """analyze_episode judges the first shot without a J-cut (nothing comes before it)."""

    def test_solo_values_for_the_first_shot(self):
        def fake(path, line, refs, action):
            r = {"v": analyze.VERSION, "head": 2.29, "lead": 1.77, "f0": None, "base_score": 90.0, "score": 90.0,
                 "flags": ["jcut"], "base_flags": ["jcut"],
                 "solo": {"head": 2.32, "cer": 0.4, "base_score": 58.0, "base_flags": ["line_off", "head_word"]}}
            return r
        keep = analyze.analyze_shot, analyze.shot_refs
        analyze.analyze_shot, analyze.shot_refs = fake, (lambda *a: [])
        try:
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, "clips"))
                for c in ("a.mp4", "b.mp4"):
                    with open(os.path.join(d, "clips", c), "wb") as f:
                        f.write(b"x")
                ep = {"shots": [{"clip": "a.mp4", "line": LINE}, {"clip": "b.mp4", "line": LINE}]}
                out = analyze.analyze_episode(d, ep, log=lambda *a: None)
                again = analyze.analyze_episode(d, ep, log=lambda *a: None)   # from the cache: same answer
        finally:
            analyze.analyze_shot, analyze.shot_refs = keep
        for o in (out, again):
            self.assertEqual(o[0]["score"], 58.0)
            self.assertIn("line_off", o[0]["flags"])
            self.assertEqual(o[1]["score"], 90.0)
            self.assertEqual(o[1]["flags"], ["jcut"])



def _headless_shell():
    try:
        from studio.editkit import motion_worker
        return bool(motion_worker._exe())
    except Exception:
        return False


@unittest.skipUnless(_headless_shell(), "needs Playwright's headless shell")
class BrowserLookup(unittest.TestCase):
    """motion_worker finds the card browser in the install's own folder first (the server may see no other)."""

    def test_install_folder_first_then_newest_build(self):
        import tempfile
        from studio.editkit import motion_worker as mw
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for base, build in ((a, "1248"), (b, "1255"), (a, "1200")):
                d = os.path.join(base, f"chromium_headless_shell-{build}", "chrome-headless-shell-win64")
                os.makedirs(d)
                open(os.path.join(d, "chrome-headless-shell.exe"), "w").close()
            self.assertIn("chromium_headless_shell-1248", mw._exe([a, b]))
            self.assertIn("chromium_headless_shell-1255", mw._exe([os.path.join(a, "missing"), b]))
            self.assertIsNone(mw._exe([os.path.join(a, "missing")]))

    def test_install_folder_is_next_to_app(self):
        from studio.editkit import motion_worker as mw
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(mw.__file__)))))
        self.assertIn(os.path.join(root, "browsers"), mw.browser_dirs())


class MotionWorkerThai(unittest.TestCase):
    """The worker's pipe is UTF-8 whatever the code page: on 8 Dec 2026 the live app (python -X utf8, which a child
    does not inherit) lost every card because the worker read Thai in cp1252 and died on the first 'ก'."""

    def test_thai_round_trip_without_utf8_in_the_environment(self):
        from unittest import mock
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        lines = ["กลางคืนวิวาห์ยังไม่สงบ", "เจ้ามิเคยแตะต้อง แล้วเหตุใดปลายนิ้วเจ้าจึงมีกลิ่นยาพิษเล่า"]
        w = motion.Worker()
        try:
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(motion, "W", w):
                segs = motion.segment(lines)
        finally:
            w.stop()
        self.assertEqual(["".join(t for t, _ in s) for s in segs], lines)
        self.assertIn(("กลิ่น", True), segs[1])


if __name__ == "__main__":
    unittest.main()


class RecordedSfx(unittest.TestCase):
    """Recorded effects in app/sfx/<name>/ replace the made ones: lead silence trimmed, not much longer, as loud,
    peaking where the made one peaks, and a broken file never stops a render."""

    def setUp(self):
        import shutil
        from studio.editkit import sound
        self.s, self.rm = sound, shutil.rmtree
        self.tmp = tempfile.mkdtemp()
        self.old = (sound.SFX_USER, sound.SFX_USER_CACHE)
        sound.SFX_USER = os.path.join(self.tmp, "sfx")
        sound.SFX_USER_CACHE = os.path.join(self.tmp, "cache")

    def tearDown(self):
        self.s.SFX_USER, self.s.SFX_USER_CACHE = self.old
        self.rm(self.tmp, ignore_errors=True)

    def put(self, name, fn, x):
        d = os.path.join(self.s.SFX_USER, name)
        os.makedirs(d, exist_ok=True)
        self.s.write_wav(os.path.join(d, fn), x)
        return os.path.join(d, fn)

    def tone(self, dur, f=440.0, lead=0.0, amp=0.5, shape="decay", peak_at=None):
        sr = self.s.SR
        t = np.arange(int(dur * sr)) / sr
        if shape == "rise":
            env = t / dur
        elif shape == "swell":
            env = np.exp(-((t - peak_at) ** 2) / (2 * 0.12 ** 2))
        else:
            env = np.exp(-t * 3)
        x = np.concatenate([np.zeros(int(lead * sr)), np.sin(2 * np.pi * f * t) * env * amp])
        return np.stack([x, x], 1).astype(np.float32)

    def test_without_files_the_made_effect_plays(self):
        self.assertEqual(len(self.s.sfx("pop", 3)), len(self.s.made_sfx("pop")))
        self.assertEqual(self.s.sfx_files("pop"), [])

    def test_files_replace_it_and_take_turns(self):
        self.put("pop", "a.wav", self.tone(0.3, 800))
        self.put("pop", "b.wav", self.tone(0.6, 1200))
        a, b, a2 = self.s.sfx("pop", 0), self.s.sfx("pop", 1), self.s.sfx("pop", 2)
        self.assertNotEqual(len(a), len(b))
        self.assertEqual(len(a), len(a2))
        self.assertNotEqual(len(a), len(self.s.made_sfx("pop")))

    def test_lead_silence_goes_and_it_hits_as_hard_as_the_made_one(self):
        self.put("impact", "x.wav", self.tone(1.0, 300, lead=0.4, amp=0.1))
        x = self.s.sfx("impact", 0)
        first = np.flatnonzero(np.abs(x).max(axis=1) > 0.003)[0]
        self.assertLess(first, int(0.01 * self.s.SR))
        made = self.s.made_sfx("impact")
        ratio = self.s._heard(x) / self.s._target("impact", made)  # as loud where a phone hears it
        self.assertAlmostEqual(20 * np.log10(ratio), 0.0, delta=1.0)
        self.assertGreaterEqual(self.s._heard(x), self.s._heard(made) * 0.89)

    def test_a_long_file_is_cut_to_fit(self):
        self.put("stinger", "long.wav", self.tone(20.0, 220))
        made = len(self.s.made_sfx("stinger"))
        self.assertLessEqual(len(self.s.sfx("stinger", 0)), int(max(1.6 * made, 2.0 * self.s.SR)) + 1)

    def test_a_long_riser_keeps_its_climax(self):
        self.put("riser", "r.wav", self.tone(10.0, 500, shape="rise"))
        x = self.s.sfx("riser", 0)
        k = len(x) // 10
        self.assertLess(len(x), 10 * self.s.SR)
        self.assertGreater(float(np.abs(x[-k:]).mean()), 1.4 * float(np.abs(x[:k]).mean()))
        self.assertGreater(self.s._peak_t(x), 0.8 * len(x) / self.s.SR)  # loudest at the end, as it was

    def test_a_broken_file_falls_back_to_the_made_effect(self):
        d = os.path.join(self.s.SFX_USER, "pop")
        os.makedirs(d)
        with open(os.path.join(d, "bad.wav"), "wb") as f:
            f.write(b"not audio at all")
        self.assertEqual(len(self.s.sfx("pop", 0)), len(self.s.made_sfx("pop")))

    def test_only_plain_names_are_folders(self):
        os.makedirs(os.path.join(self.tmp, "x"))
        self.put("pop", "a.wav", self.tone(0.3))
        for bad in ("../x", "..", "POP", "pop/..", "", "a b"):
            self.assertEqual(self.s.sfx_files(bad), [], bad)

    def test_a_swelling_whoosh_peaks_on_the_cut_like_the_made_one(self):
        self.put("whoosh", "w.wav", self.tone(1.5, 700, shape="swell", peak_at=0.7))
        clip, start = self.s.sfx_event({"name": "whoosh", "at": 5.0})
        made_peak = self.s._peak_t(self.s.made_sfx("whoosh"))
        self.assertLess(start, 5.0)
        self.assertGreaterEqual(start, 5.0 - self.s.MAX_LEAD)
        self.assertAlmostEqual(start + self.s._peak_t(clip), 5.0 + made_peak, delta=0.05)

    def test_the_file_chosen_follows_the_effect_time(self):
        self.put("ting", "a.wav", self.tone(0.4, 1500))
        self.put("ting", "b.wav", self.tone(0.9, 1500))
        a = self.s.sfx_event({"name": "ting", "at": 2.0})[0]
        self.assertEqual(len(a), len(self.s.sfx_event({"name": "ting", "at": 2.0})[0]))
        self.assertNotEqual(len(a), len(self.s.sfx_event({"name": "ting", "at": 2.001})[0]))

    def test_a_thin_hit_is_saturated_up_but_a_bell_is_not(self):
        sr = self.s.SR
        tt = np.arange(int(0.4 * sr)) / sr
        click = np.sin(2 * np.pi * 900 * tt) * np.exp(-tt * 60) * 0.9
        x = np.stack([click, click], 1).astype(np.float32)
        self.put("pop", "thin.wav", x)
        self.put("ting", "thin.wav", x)
        pop, ting = self.s.sfx("pop", 0), self.s.sfx("ting", 0)
        self.assertLessEqual(float(np.abs(pop).max()), 0.981)
        plain = x / float(np.abs(x).max()) * 0.98  # what a peak limit alone would give
        self.assertGreater(self.s._heard(pop), self.s._heard(plain) * 1.4)
        self.assertLessEqual(self.s._heard(ting), self.s._heard(plain) * 1.03)  # only the 35 Hz high-pass differs
