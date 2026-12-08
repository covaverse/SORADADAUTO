"""meta.ai turning a shot down in words meta.gen_video does not watch for: the story writer reads the reply after
the wait runs out and reports a refusal, which is what makes the engine retry the shot with its plainer wording."""
import os, sys, types, unittest
from unittest import mock

from studio.story import engine, writers


class _Page:
    def __init__(self, text=None, broken=False):
        self.text, self.broken = text, broken

    def evaluate(self, js):
        if self.broken:
            raise RuntimeError("browser gone")
        return self.text


def _meta(page):
    m = types.ModuleType("meta")
    m.page = lambda: page

    def gen_video(*a, **k):
        raise TimeoutError("ยังไม่เห็นวิดีโอใน meta.ai")
    m.gen_video = gen_video
    return m


PROMPT = 'Animate: Vertical 9:16 realistic live-action Korean romance drama ... says exactly: "ขอโทษนะคะ"'


class Declined(unittest.TestCase):
    def run_video(self, page):
        with mock.patch.dict(sys.modules, {"meta": _meta(page)}), \
                mock.patch.dict(os.environ, {"AC_FAKE_META": "0"}), \
                mock.patch.object(writers.os, "makedirs"):
            return writers.video("x", "out")

    def test_a_thai_refusal_becomes_a_refusal_the_engine_retries(self):
        page = _Page(PROMPT + "\nShow thinking\nทำวิดีโอนี้ให้ไม่ได้ในตอนนี้ค่ะ\nอยากให้ช่วยทำอย่างอื่นแทนไหมคะ")
        with self.assertRaises(RuntimeError) as cm:
            self.run_video(page)
        self.assertRegex(str(cm.exception), engine.REFUSED_RE)
        self.assertIn("ทำวิดีโอนี้ให้ไม่ได้", str(cm.exception))

    def test_an_english_refusal_too(self):
        with self.assertRaises(RuntimeError) as cm:
            self.run_video(_Page(PROMPT + "\nSorry, I can't create this video right now."))
        self.assertRegex(str(cm.exception), engine.REFUSED_RE)

    def test_a_slow_video_stays_a_timeout(self):
        with self.assertRaises(TimeoutError):
            self.run_video(_Page(PROMPT + "\nกำลังสร้างวิดีโอ…"))

    def test_a_page_that_cannot_be_read_stays_a_timeout(self):
        with self.assertRaises(TimeoutError):
            self.run_video(_Page(broken=True))

    def test_replies_that_are_not_refusals(self):
        for s in ("ทำวิดีโอให้แล้วค่ะ", "นี่คือวิดีโอที่ทำให้ค่ะ", "Here is your video"):
            self.assertIsNone(writers.DECLINED_RE.search(s), s)


if __name__ == "__main__":
    unittest.main()
