"""Product-reel planning pieces that need neither ffmpeg nor the card browser.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import json, os, sys, tempfile, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))
if APP not in sys.path:
    sys.path.insert(0, APP)

from studio import looks  # noqa: E402
from studio.product import adapter, safety  # noqa: E402

SHOP = {"rating": 4.9, "reviews": 3787, "sold": None}


class Headline(unittest.TestCase):
    def test_three_parts(self):
        h = adapter.split_hook("อยากฟิตที่บ้าน | ใครกลัว [ยกมือ] ขึ้นมา | นี่แหละคำตอบ")
        self.assertEqual(h, {"kicker": "อยากฟิตที่บ้าน", "main": "ใครกลัว [ยกมือ] ขึ้นมา", "answer": "นี่แหละคำตอบ"})

    def test_two_parts_and_plain(self):
        self.assertEqual(adapter.split_hook("หลัก [คำ] | ตอบ"), {"kicker": "", "main": "หลัก [คำ]", "answer": "ตอบ"})
        self.assertEqual(adapter.split_hook("แค่บรรทัดเดียว"), {"kicker": "", "main": "แค่บรรทัดเดียว", "answer": ""})

    def test_only_the_first_keyword_stays_marked(self):
        self.assertEqual(adapter.split_hook("[ก] และ [ข]")["main"], "[ก] และ ข")
        self.assertEqual(adapter.hook_keywords("x | [ยกมือ] y | z"), ["ยกมือ"])


class DrawnText(unittest.TestCase):
    def test_banned_words(self):
        self.assertTrue(safety.problems("ราคาถูกมาก"))
        self.assertTrue(safety.problems("กดตะกร้าเหลืองเลย"))
        self.assertFalse(safety.problems("ฐานนุ่ม ทนกระแทก"))

    def test_numbers_with_thai_multipliers(self):
        self.assertEqual(safety.numbers("★ 4.9 ขาย 10พัน+"), [4.9, 10000.0])
        self.assertEqual(safety.numbers("ขายแล้ว 1.2k"), [1200.0])
        self.assertEqual(safety.numbers("๒-๘ กก."), [2.0, 8.0])

    def test_social_claims_need_the_numbers(self):
        self.assertTrue(safety.social_ok("★ 4.9", SHOP))
        self.assertTrue(safety.social_ok("รีวิว 3,000+", SHOP))
        self.assertFalse(safety.social_ok("★ 4.9 ขาย 10,000+", SHOP))   # sold is unknown
        self.assertFalse(safety.social_ok("★ 5.0", SHOP))
        self.assertTrue(safety.social_ok("ขาย 10,000+", {"sold": 12000}))
        self.assertTrue(safety.social_ok("2-8 กก.", SHOP))               # not a claim

    def test_check(self):
        self.assertEqual(safety.check("สีน่ารัก เช็ดง่าย", SHOP), (True, []))
        ok, why = safety.check("ลดราคา ★ 5.0", SHOP)
        self.assertFalse(ok)
        self.assertEqual(len(why), 2)


class Layout(unittest.TestCase):
    def test_sticker_slot_avoids_the_face(self):
        self.assertEqual(adapter.slot(None, 200), adapter.SLOT_LOW)
        self.assertEqual(adapter.slot((200, 1000), 200), adapter.SLOT_LOW)     # big close-up: under the chin
        self.assertEqual(adapter.slot((900, 1500), 200), adapter.SLOT_TOP)     # face low in the frame: above it

    def test_short_name_cuts_between_words(self):
        n = adapter.short_name("Kades เคตเทิลเบลลล์แบบนุ่ม Kettlebell 2kg-8kgวัสดุพีวีซีนุ่ม [ส่งไว] #fit")
        self.assertEqual(n, "Kades เคตเทิลเบลลล์แบบนุ่ม")

    def test_classic_length_rule_without_final(self):
        d = tempfile.mkdtemp()
        tl = {"cues": [{"start": 0.0, "end": 5.0, "text": "a"}, {"start": 25.8, "end": 27.8, "text": "b"}],
              "voice": 28.15, "duration": 28.15}
        # pipeline.compose: end card from max(voice - 1.4, last cue start), 2.6 s long
        self.assertEqual(adapter.classic_frames(d, tl), round((26.75 + 2.6) * 30))
        os.rmdir(d)


class Looks(unittest.TestCase):
    def test_every_product_look_is_complete(self):
        ids = [lk["id"] for lk in looks.all_looks("product")]
        self.assertEqual(len(ids), 8)
        for lid in ids:
            lk = looks.load(lid)
            self.assertEqual(lk["fps"], 30, lid)
            for k in ("hook", "label", "cta"):
                self.assertIn(k, lk["cards"], lid)
            for k in ("font", "file", "ass_font", "size", "y", "max_px"):
                self.assertIn(k, lk["subs"], lid)
            self.assertTrue(os.path.exists(os.path.join(APP, "fonts", lk["subs"]["file"])), lid)
            self.assertFalse(safety.problems(json.dumps(lk.get("copy", {}), ensure_ascii=False)), lid)


class Watcher(unittest.TestCase):
    """Only batches made with a look get restyled; everything else is left exactly as it is."""

    def run_watch(self, batches):
        import auto
        from studio import lane
        from studio.product import restyle
        before = set(lane.tasks())
        with mock.patch.object(auto, "list_batches", lambda: [{"id": k} for k in batches]),                 mock.patch.object(auto, "load", lambda bid: batches[bid]),                 mock.patch.object(restyle, "load", lambda: {}):
            restyle.watch_once()
            restyle.watch_once()  # a second pass must not queue the same clip again
        new = [lane.tasks().pop(t) for t in set(lane.tasks()) - before]
        return new

    def batch(self, n, settings, statuses):
        bid = time.strftime("%Y%m%d") + "-%06d" % n
        return bid, {"id": bid, "settings": settings,
                     "items": [{"status": s, "video": f"{i:03d}.mp4", "job": f"{bid}-{i:03d}"} for i, s in enumerate(statuses)]}

    def test_no_look_no_work(self):
        bs = dict([self.batch(1, {}, ["เสร็จ", "เสร็จ"]), self.batch(2, {"look": "classic"}, ["เสร็จ"]),
                   self.batch(3, {"look": "product_nope"}, ["เสร็จ"])])
        self.assertEqual(self.run_watch(bs), [])

    def test_look_batch_restyles_each_finished_clip_once(self):
        bs = dict([self.batch(4, {"look": "product_news"}, ["เสร็จ", "กำลังทำ", "เสร็จ", "ไม่สำเร็จ"])])
        new = self.run_watch(bs)
        self.assertEqual(sorted(t["args"]["idx"] for t in new), [0, 2])
        self.assertTrue(all(t["kind"] == "restyle" and t["args"]["swap"] and t["args"]["look"] == "product_news"
                            for t in new))


if __name__ == "__main__":
    unittest.main()
