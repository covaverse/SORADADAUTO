"""meta.ai behind the two calls the story engine makes: chat(...).ask(prompt, end) and video(prompt, ...).
With AC_FAKE_META=1 (the dev server, the tests) both come from fake_meta and the real Chrome is never touched.

A chat is one meta.ai conversation: the first ask opens a new chat, later asks continue it (the bible's outline,
a script's repair or doctor round), so meta.ai still has what it wrote. Every answer is kept in raw/ as text,
which is what the parser tests replay."""
import os, re, time

RETRY_RE = re.compile(r"Something went wrong|overloaded|didn.t go through", re.I)
# meta.ai declining a video in words meta.gen_video does not watch for ("ทำวิดีโอนี้ให้ไม่ได้ในตอนนี้ค่ะ"): it then
# waits out its timeout and reports that no video showed up
DECLINED_RE = re.compile(r"(?:ทำ|สร้าง)วิดีโอ(?:นี้|ให้)*ให้?ไม่ได้|ไม่สามารถ(?:ทำ|สร้าง)วิดีโอ|"
                         r"can.?t (?:make|create|generate) (?:this|that|the|a) video", re.I)


def fake():
    return os.environ.get("AC_FAKE_META") == "1"


def chat(raw_dir=None, log=print):
    if fake():
        from . import fake_meta
        return fake_meta.FakeChat(raw_dir, log)
    return MetaChat(raw_dir, log)


class MetaChat:
    def __init__(self, raw_dir=None, log=print):
        self.raw_dir, self.log, self.p, self.before, self.n = raw_dir, log, None, None, 0

    def ask(self, prompt, end, timeout=300, stage="chat"):
        """Send prompt; return the page text once `end` (the answer's last marker) appears and the text stops
        changing. A timeout returns what is there (the caller decides whether it can be read)."""
        import meta
        first = self.p is None
        if first:
            self.p = meta.page()
            meta.new_chat(self.p)
            self.before = meta._chat_links(self.p)
            base = 0
        else:
            try:
                base = self.p.inner_text("body").count(end)
            except Exception:
                base = 0
        meta.send(self.p, prompt)
        need = base + prompt.count(end) + 1
        try:
            txt = meta._wait_stable(self.p, lambda t: t.count(end) >= need, timeout=timeout,
                                    before=self.before if first else None)
        except TimeoutError:
            txt = self.p.inner_text("body")
            self.log("meta.ai ตอบไม่ครบตามรูปแบบในเวลาที่กำหนด ลองอ่านเท่าที่ได้")
        self.n += 1
        keep(self.raw_dir, f"{stage}-{self.n}", txt)
        return txt


def keep(raw_dir, name, txt):
    if not raw_dir:
        return
    try:
        os.makedirs(raw_dir, exist_ok=True)
        with open(os.path.join(raw_dir, f"{time.strftime('%Y%m%d-%H%M%S')}-{name}.txt"), "w", encoding="utf-8") as f:
            f.write(txt[-60000:])
    except OSError:
        pass


def video(prompt, out_dir, photos=None, log=print, tries=3):
    """One meta.ai video for prompt with the photos attached -> the downloaded file. "Something went wrong" and an
    overloaded generator are retried in a fresh chat; a refusal or the daily limit is raised to the caller."""
    if fake():
        from . import fake_meta
        return fake_meta.video(prompt, out_dir, photos, log)
    import meta
    os.makedirs(out_dir, exist_ok=True)
    for attempt in range(tries):
        try:
            got = meta.gen_video(prompt, out_dir, "Animate: ", list(photos or []) or None)
            return got[0]["file"]
        except TimeoutError:
            said = declined(meta)
            if said:  # a refusal the caller can act on (the engine retries with the plainer wording)
                raise RuntimeError(f"meta.ai ปฏิเสธการสร้างวิดีโอนี้ (\"{said}\")") from None
            raise
        except RuntimeError as e:
            if not RETRY_RE.search(str(e)) or attempt == tries - 1:
                raise
            wait = 20 if "Something went wrong" in str(e) else 60
            log(f"meta.ai ขัดข้อง ลองใหม่ใน {wait} วิ ({attempt + 1}/{tries - 1})")
            time.sleep(wait)


def declined(meta):
    """meta.ai's refusal on the page (the words that matched) after a video wait ran out with no video, or None.
    gen_video opens a new chat for every video, so the page holds only this prompt and its answer."""
    try:
        tail = meta.page().evaluate("() => document.body.innerText.slice(-1500)")
    except Exception:
        return None
    m = DECLINED_RE.search(tail or "")
    return m.group(0) if m else None
