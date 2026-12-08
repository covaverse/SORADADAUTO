"""Editor pieces that need neither ffmpeg nor the card browser.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
if APP not in sys.path:
    sys.path.insert(0, APP)

from studio.editkit import encode, motion, plan, textkit  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
