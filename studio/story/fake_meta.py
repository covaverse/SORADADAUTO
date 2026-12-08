"""A stand-in for meta.ai so the story engine runs offline (the dev server sets AC_FAKE_META=1; the tests too).

FakeChat answers each kind of prompt with text shaped like meta.ai's: the prompt itself first (the chat page shows
it), then the answer blocks, written a little untidily on purpose (numbered rows, Thai camera words, a markdown
row, columns swapped) so the parser is exercised. The first script breaks the hook rule, so the doctor round runs.
video() copies a stock clip: AC_FAKE_CLIPS (a folder of .mp4), else the cat episode's clips in this checkout,
else a generated test clip. AC_FAKE_LIMIT_AT=n answers "You reached your limit" from the n-th video on."""
import glob, os, re, shutil, time

from . import writers

STATE = {"videos": 0, "chats": 0}
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _num(pattern, text, default):
    m = re.search(pattern, text)
    return int(m.group(1)) if m else default


def _roster(prompt):
    out = re.findall(r"^- ([A-Z]): ([^—\n]+?) —", prompt, re.M)
    return out or [("A", "หลินเยว่"), ("B", "ซูหลาน")]


def _places(prompt):
    return re.findall(r"^- (L\d+): ", prompt, re.M) or ["L1"]


ANCIENT_CAST = [("A", "หลินเยว่", "นางเอก ลูกสาวคนโตที่ถูกใส่ร้าย", "ญ", "อยากล้างมลทินให้แม่",
                 "Chinese woman, 19, delicate oval face, long black hair in an updo with a white jade hairpin, pale blue hanfu",
                 "clear young woman's voice, calm and cold"),
                ("B", "หลินซู่", "น้องสาวต่างมารดา ตัวร้ายหน้าซื่อ", "ญ", "แอบวางยาพี่สาวในชาติก่อน",
                 "Chinese woman, 18, sweet round face, black hair in twin buns with pink silk flowers, pink hanfu",
                 "sweet high voice that turns sharp"),
                ("C", "เซียวหาน", "อ๋องผู้ทรงอำนาจ เย็นชา", "ช", "ตามหาคนที่ช่วยเขาเมื่อสิบปีก่อน",
                 "Chinese man, 26, sharp jaw, long black hair half-tied with a silver crown, black robe with gold embroidery",
                 "deep low man's voice, quiet and commanding"),
                ("D", "ฮูหยินหลิว", "แม่เลี้ยงเจ้าเล่ห์", "ญ", "ต้องการยึดทรัพย์ของจวน",
                 "Chinese woman, 42, sharp eyebrows, high bun with gold hairpins, dark purple brocade robe",
                 "older woman's stern measured voice")]
MODERN_CAST = [("A", "แพรวา", "นางเอก พนักงานธรรมดาที่ไม่ยอมใคร", "ญ", "อยากรู้ความจริงเรื่องพ่อ",
                "Thai woman, 25, oval face, shoulder-length black hair, white blouse and navy skirt",
                "bright clear young woman's voice"),
               ("B", "ธาม", "ประธานบริษัทเย็นชา", "ช", "ซ่อนตัวตนจริงไว้",
                "Thai man, 30, sharp jaw, short neat black hair, charcoal suit and white shirt",
                "low calm man's voice"),
               ("C", "มุก", "เพื่อนร่วมงานจอมอิจฉา", "ญ", "แอบขโมยผลงานนางเอก",
                "Thai woman, 26, round face, long wavy brown hair, red blazer",
                "sweet voice that turns sharp")]


def _cast_rows(prompt):
    return ANCIENT_CAST if "ย้อนยุค" in prompt else MODERN_CAST


def pitch_answer(prompt):
    k = _num(r"เสนอพล็อตซีรีส์ (\d+) แบบ", prompt, 3)
    rows = [f"P{i + 1} || ชื่อเรื่องทดสอบ {i + 1} || ตัวเอกถูกหักหลังแล้วกลับมาทวงคืนทุกอย่าง แบบที่ {i + 1} || "
            f"ฉากเปิด {i + 1}: ตัวเอกลืมตาขึ้นในคืนที่ทุกอย่างพัง" for i in range(k)]
    return "PITCH_START\n" + "\n".join(rows) + "\nPITCH_END"


def bible_answer(prompt):
    rows = [" || ".join(r) for r in _cast_rows(prompt)]
    m = re.search(r"ชื่อเรื่อง: (.+)", prompt)
    title = m.group(1).strip() if m else "ชื่อเรื่องทดสอบ"
    ancient = "ย้อนยุค" in prompt
    locs = (["L1 || ตำหนักหลินในจวน || noble manor bedroom, carved wooden screens, red lanterns, candlelight at night",
             "L2 || ลานหน้าจวน || stone courtyard of a Chinese manor, plum blossom tree, grey morning mist",
             "L3 || ห้องโถงใหญ่ || grand hall with red pillars, ancestral tablets, warm candle glow"] if ancient else
            ["L1 || ห้องประชุมบริษัท || glass-walled meeting room on a high floor, city skyline, cool daylight",
             "L2 || ร้านกาแฟ || small cafe with wooden tables, warm afternoon light, plants by the window",
             "L3 || คอนโดของพระเอก || modern condo living room, grey sofa, night city lights"])
    return ("TITLE_START\n" + title + "\nTITLE_END\nLOGLINE_START\nลูกสาวที่ถูกใส่ร้ายจนตายได้กลับมาอีกครั้ง "
            "และต้องเปิดโปงคนในบ้านก่อนวันแต่งงาน\nLOGLINE_END\nWORLD_START\n1. ทุกคนในจวนต้องฟังคำฮูหยิน\n"
            "2. ความลับทุกอย่างถูกเก็บในหีบของแม่\n3. ใครแตะหยกขาวของตระกูลจะถูกลงโทษ\nWORLD_END\nCAST_START\n"
            + "\n".join(rows) + "\nCAST_END\nSECRETS_START\nแม่ของนางเอกถูกวางยา || 4\n"
            "อ๋องคือเด็กชายที่นางเอกเคยช่วย || 6\nSECRETS_END\nLOCATIONS_START\n" + "\n".join(locs)
            + "\nLOCATIONS_END")


def outline_answer(prompt):
    n = _num(r"วางโครงทั้งซีซัน (\d+) ตอน", prompt, 8)
    rows = [f"{i + 1} || ตอนที่ {i + 1} ทวงคืน || ตัวเอกต้องผ่านเรื่องที่ {i + 1} || ความจริงข้อที่ {i + 1} ถูกเปิด || "
            f"ศัตรูวางแผนใหม่ในคืนที่ {i + 1}" for i in range(n)]
    return "OUTLINE_START\n" + "\n".join(rows) + "\nOUTLINE_END"


LINES = ["เจ้าคิดว่าข้าจะยอมตายซ้ำสองหรือ", "น้องหญิงมาแต่เช้า มีธุระอันใดกับข้า", "ท่านพี่ชาไม่ถูกปากหรือเจ้าคะ",
         "ชาถ้วยนี้ เจ้าดื่มเองก่อนสิ", "ข้าเห็นกับตาว่าเจ้าแอบใส่บางอย่างลงไป", "ท่านแม่ พี่ใหญ่ใส่ร้ายข้าอีกแล้ว",
         "หลักฐานอยู่ในแขนเสื้อของเจ้านั่นเอง", "ผู้ใดกล้าก่อเรื่องในจวนของข้า", "หม่อมฉันเพียงทวงความยุติธรรมเพคะ",
         "เจ้ากล้าดีอย่างไรมาพูดต่อหน้าอ๋อง", "ตั้งแต่วันนี้ ข้าจะไม่ก้มหัวให้ใครอีก", "หยกขาวชิ้นนี้ เหตุใดอยู่กับเจ้า",
         "สิบปีก่อน คนที่ช่วยข้าคือเจ้าหรือ", "พรุ่งนี้ทุกคนจะรู้ว่าใครวางยา", "แต่คนที่ส่งยาให้แม่ข้า ยังไม่ปรากฏตัว"]
CAMS_TH = ["CU", "โคลสอัพ", "MCU", "OTS", "ครึ่งตัว", "ECU", "TWO", "WIDE"]
BEATS = ["SETUP", "CONFLICT", "TWIST", "SETUP", "ขัดแย้ง", "จุดพลิก"]
EMOS = ["เย็นชา", "ยิ้มเยาะ", "ตกใจ", "โกรธ", "สงสัย", "มั่นใจ"]


def _shot_rows(prompt, n, long_hook):
    codes = [c for c, _ in _roster(prompt)]
    places = _places(prompt)
    rows = []
    for k in range(n):
        who = codes[k % len(codes)]
        line = LINES[k % len(LINES)]
        if k == 0 and long_hook:
            line = line + " ครั้งนี้ข้าจะให้ทุกคนในจวนได้เห็นว่าใครคือคนที่ควรตายจริงๆ"
        beat = "HOOK" if k == 0 else ("CLIFF" if k == n - 1 else BEATS[k % len(BEATS)])
        cam = "CU" if beat in ("HOOK", "CLIFF") else CAMS_TH[k % len(CAMS_TH)]
        inf = who if k % 5 else (f"{who}, {codes[(k + 1) % len(codes)]}" if len(codes) > 1 else who)
        kw = line.split(" ")[-1] if " " in line else ""
        sfx = ["impact", "-", "whoosh", "-", "boom", "heartbeat"][k % 6]
        act = ("English: she stares straight into the camera, candlelight flickering on her face, standing by the "
               "carved window") if k % 2 == 0 else "English: he leans forward across the table, jaw tight, eyes narrowed"
        fields = [who, line, inf, places[k % len(places)], cam, beat, EMOS[k % len(EMOS)], kw, sfx, act]
        if k == 3:  # columns swapped: emotion and key word
            fields[6], fields[7] = fields[7], fields[6]
        row = " || ".join(fields)
        if k == 2:
            row = f"{k + 1}. {row}"
        if k == 5:
            row = "| " + row.replace(" || ", " | ") + " |"
        rows.append(row)
    return rows


def episode_answer(prompt, long_hook=True):
    n = _num(r"ทั้งหมด (\d+) ช็อต", prompt, 8)
    ep = _num(r"ตอนที่ (\d+) จาก", prompt, 1)
    rows = _shot_rows(prompt, n, long_hook)
    return (f"TITLE_START\nชาพิษถ้วยแรก {ep}\nTITLE_END\nHOOK_START\nตายไปแล้วหนึ่งครั้ง | คราวนี้ข้าจะ[ไม่ยอม] | "
            "ดูให้ดีว่าใครจะตาย\nHOOK_END\nLOCATIONS_START\n-\nLOCATIONS_END\nSHOTS_START\n" + "\n".join(rows)
            + "\nSHOTS_END\nSUMMARY_START\nนางเอกฟื้นขึ้นมาในวันที่น้องสาวยกชาพิษมาให้ และพลิกเกมให้น้องดื่มเอง "
            "แต่คนที่ส่งยาให้แม่ยังไม่ปรากฏตัว\nSUMMARY_END\nCLIFF_START\nเงาปริศนาที่หน้าต่างถือหยกขาวของแม่\n"
            "CLIFF_END\nCAPTION_START\nถ้าคุณย้อนเวลาได้ จะทำอะไรเป็นอย่างแรก? #ซีรีส์จีน #เกิดใหม่ล้างแค้น\nCAPTION_END")


def looks_answer(prompt):
    """Looks for the characters under "ตัวละครใหม่": the first row numbered, with its code and the voice before the
    look; later rows without a code (matched by name), as meta.ai sometimes writes them."""
    part = prompt.split("ตัวละครใหม่ที่ต้องเพิ่มเข้าเรื่อง:", 1)[-1]
    ancient = "ย้อนยุค" in prompt
    rows = []
    for k, (code, name) in enumerate(re.findall(r"^- ([A-Z]): ([^—\n]+?) —", part, re.M)):
        line = next((l for l in part.splitlines() if l.startswith(f"- {code}:")), "")
        if "ผู้ชาย" in line:
            look = ("Chinese man, 24, gentle narrow face, long black hair tied with a jade hairpin, cream white "
                    "scholar's robe with silver embroidery") if ancient else (
                    "Thai man, 28, narrow face, neat short black hair, cream linen suit")
            voice = "soft polite man's voice that turns cold"
        else:
            look = ("Chinese woman, 30, sharp oval face, hair in a low bun with a red ribbon, dark green robe"
                    if ancient else "Thai woman, 30, sharp oval face, low bun, dark green dress")
            voice = "low husky woman's voice, slow and careful"
        rows.append(f"{k + 1}. {code} || {name.strip()} || English voice: {voice} || English look: {look}" if k == 0
                    else f"{name.strip()} || {look} || {voice}")
    return "LOOKS_START\n" + "\n".join(rows) + "\nLOOKS_END"


class FakeChat:
    def __init__(self, raw_dir=None, log=print):
        self.raw_dir, self.log, self.page, self.n = raw_dir, log, "", 0
        self.last_episode = ""

    def ask(self, prompt, end, timeout=300, stage="chat"):
        STATE["chats"] += 1
        if end == "PITCH_END":
            ans = pitch_answer(prompt)
        elif end == "LOCATIONS_END":
            ans = bible_answer(prompt)
        elif end == "OUTLINE_END":
            ans = outline_answer(prompt)
        elif end == "CAPTION_END":
            ans = episode_answer(prompt, long_hook=os.environ.get("AC_FAKE_CLEAN") != "1")
            self.last_episode = prompt
        elif end == "FIXNOTES_END":
            n = _num(r"ทั้งหมด (\d+) ช็อต", self.last_episode, 8)
            ans = ("SHOTS_START\n" + "\n".join(_shot_rows(self.last_episode, n, False)) + "\nSHOTS_END\n"
                   "FIXNOTES_START\nตัดประโยคช็อต 1 ให้สั้นลง\nFIXNOTES_END")
        elif end == "SHOTS_END":
            n = _num(r"\((\d+) ช็อต\)", prompt, 8)
            ans = "SHOTS_START\n" + "\n".join(_shot_rows(self.last_episode or prompt, n, False)) + "\nSHOTS_END"
        elif end == "LOOKS_END":
            ans = looks_answer(prompt)
        else:
            ans = ""
        self.page += "\n" + prompt + "\n" + ans  # the chat shows every prompt and answer, oldest first
        self.n += 1
        writers.keep(self.raw_dir, f"{stage}-{self.n}", self.page)
        return self.page


def _stock():
    d = os.environ.get("AC_FAKE_CLIPS")
    if d and os.path.isdir(d):
        clips = sorted(glob.glob(os.path.join(d, "*.mp4")))
        if clips:
            return clips
    clips = sorted(glob.glob(os.path.join(HERE, "jobs", "drama-20261206-225950-ep01", "clips", "*.mp4")))
    return clips


def _testclip(out):
    from ..editkit import ff
    ff.run(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24", "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100",
            "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", out])
    return out


def video(prompt, out_dir, photos=None, log=print):
    STATE["videos"] += 1
    lim = os.environ.get("AC_FAKE_LIMIT_AT")
    if lim and STATE["videos"] >= int(lim):
        raise RuntimeError("meta.ai เต็มโควตาสร้างวิดีโอของวันนี้ (You reached your limit) — รอโควตารีเซ็ต")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"fake_{int(time.time() * 1000)}_{STATE['videos']}.mp4")
    clips = _stock()
    if clips:
        shutil.copyfile(clips[(STATE["videos"] - 1) % len(clips)], out)
    else:
        _testclip(out)
    log(f"(meta.ai จำลอง) วิดีโอ {os.path.basename(out)}")
    return out
