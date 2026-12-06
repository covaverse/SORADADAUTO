# Drives meta.ai in a real Chrome window with its own profile, logged in by the user.
# Playwright's sync API is bound to the thread that started it, so each app.py lane (clip / Facebook / Shopee)
# gets its own Playwright + CDP connection to the same Chrome (thread-local below) and works in its own tabs.
import base64, os, re, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
# Outside OneDrive: syncing a live Chrome profile locks and corrupts files.
PROFILE = os.path.join(os.environ.get("LOCALAPPDATA", HERE), "autoclip", "meta-profile")
URL = "https://www.meta.ai/"

CHROME = next((p for p in (os.path.join(os.environ.get(v) or "?", "Google", "Chrome", "Application", "chrome.exe")
                           for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")) if os.path.exists(p)),
              r"C:\Program Files\Google\Chrome\Application\chrome.exe")  # per-user Chrome installs too
PORT = 9333
# Detach Chrome from the server process so restarting the server doesn't kill the window.
DETACH = 0x00000008 | 0x00000200 | 0x01000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB


def _spawn(args):
    import subprocess
    try:
        subprocess.Popen(args, creationflags=DETACH)
    except OSError:  # job object refuses breakaway
        subprocess.Popen(args, creationflags=DETACH & ~0x01000000)

_T = threading.local()      # per thread: .pw (Playwright), .browser (CDP connection)
_START = threading.Lock()   # only one thread may (re)start Chrome


def _cdp_up():
    import urllib.request
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1).read()
        return True
    except Exception:
        return False


def _profile_chrome_pids():
    import subprocess
    ps = ("Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | Where-Object { $_.CommandLine -like '*"
          + PROFILE.replace("'", "''") + "*' } | ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout
    return [int(x) for x in out.split() if x.isdigit()]


def _close_chrome():
    """Close our Chrome like clicking X (cookies get saved); force only if it hangs."""
    import subprocess
    for force in (False, True):
        for pid in _profile_chrome_pids():
            subprocess.run(["taskkill", *(["/F", "/T"] if force else []), "/PID", str(pid)], capture_output=True)
        for _ in range(20):
            time.sleep(0.5)
            if not _profile_chrome_pids():
                time.sleep(1)
                return


def login(urls=None):
    """Close our Chrome, then open it bare: no debug port, no Playwright attached.
    Facebook's login/2FA pages stay blank while automation is attached."""
    b = getattr(_T, "browser", None)
    if b is not None:
        try:
            b.close()
        except Exception:
            pass
        _T.browser = None
    _close_chrome()  # the other lanes' connections drop with it; they reconnect on their next call
    os.makedirs(PROFILE, exist_ok=True)
    _spawn([CHROME, f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
            "--start-maximized", *(urls or [URL])])
    return {"message": "ล็อกอินในหน้าต่าง Chrome ให้เสร็จ แล้วปิดหน้าต่างนั้น จากนั้นกลับมาใช้งานต่อได้เลย"}


def _context():
    """Plain Chrome started by us (no automation flags), then Playwright attaches over
    the DevTools port. Closing the window is fine; it reopens."""
    b = getattr(_T, "browser", None)
    if b is not None and b.is_connected() and _cdp_up():
        return b.contexts[0]
    with _START:
        _start_chrome()
    from playwright.sync_api import sync_playwright
    if getattr(_T, "pw", None) is None:
        _T.pw = sync_playwright().start()
    _T.browser = _T.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
    ctx = _T.browser.contexts[0]
    try:
        n = restore_cookies(ctx)
        if n:
            print(f"cookies: restored {n} from backup", flush=True)
    except Exception as e:
        print("cookies: restore failed:", e, flush=True)
    return ctx


# A lane whose tab isn't in front must keep full speed (meta.ai polling, uploads), so Chrome is started with
# background throttling off. Takes effect the next time AutoClip starts Chrome.
NO_THROTTLE = ["--disable-background-timer-throttling", "--disable-renderer-backgrounding",
               "--disable-backgrounding-occluded-windows"]


def _start_chrome():
    import subprocess
    if not _cdp_up():
        pids = _profile_chrome_pids()
        if pids:
            # The bare login window is still open. Ask it to close like clicking X (no /F),
            # so Chrome flushes the login cookies, then reopen it with the DevTools port.
            for pid in pids:
                subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
            for _ in range(30):
                time.sleep(0.5)
                if not _profile_chrome_pids():
                    break
            else:
                raise RuntimeError("ปิดหน้าต่าง Chrome สำหรับล็อกอินไม่ได้ — ปิดเองแล้วลองใหม่")
            time.sleep(1)
        os.makedirs(PROFILE, exist_ok=True)
        _spawn([CHROME, f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
                "--no-first-run", "--no-default-browser-check", "--start-maximized", *NO_THROTTLE, URL])
        for _ in range(60):
            if _cdp_up():
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("เปิด Chrome ไม่ขึ้น")


# Login backup. Chrome sometimes starts without its cookie file (e.g. the old Chrome still held the lock after a
# restart) and then keeps cookies in memory only: every site looks logged out and new logins vanish on close.
# A copy of the live cookies is saved every 30 min (app.py "cookies" task) outside OneDrive and the repo, and any
# still-valid cookie missing from a freshly attached Chrome is put back.
COOKIE_BACKUP = os.path.join(os.path.dirname(PROFILE), "cookies-backup.json")
COOKIE_SITES = ("shopee", "facebook", "google", "meta.ai", "instagram")


def save_cookies(ctx=None):
    import json
    ctx = ctx or _context()
    keep = [c for c in ctx.cookies() if any(s in c.get("domain", "") for s in COOKIE_SITES)]
    if len(keep) < 5:  # an empty (logged-out) browser must not overwrite a good backup
        return {"saved": 0, "skipped": "too few cookies"}
    tmp = COOKIE_BACKUP + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"t": time.time(), "cookies": keep}, f)
    os.replace(tmp, COOKIE_BACKUP)
    return {"saved": len(keep)}


def restore_cookies(ctx):
    import json
    if not os.path.exists(COOKIE_BACKUP):
        return 0
    saved = json.load(open(COOKIE_BACKUP, encoding="utf-8"))["cookies"]
    have = {(c["name"], c["domain"], c["path"]) for c in ctx.cookies()}
    now = time.time()
    add = [c for c in saved if (c["name"], c["domain"], c["path"]) not in have
           and (c.get("expires", -1) == -1 or c["expires"] > now + 60)]
    if add:
        ctx.add_cookies(add)
    return len(add)


def cookie_file_age():
    """Seconds since Chrome last wrote its cookie DB (a live Chrome writes it within minutes)."""
    p = os.path.join(PROFILE, "Default", "Network", "Cookies")
    return time.time() - os.path.getmtime(p) if os.path.exists(p) else None


def page():
    """Return the meta.ai tab. Never navigates away from a Facebook/Meta login page the user is on."""
    ctx = _context()
    pages = [p for p in ctx.pages if not p.is_closed() and p.url.startswith("http")]
    for p in pages:
        if "meta.ai" in p.url:
            return p
    for p in pages:
        # (an ordinary Facebook tab belongs to the Facebook lane; only a login page means "wait for the user")
        if re.search(r"accounts\.meta|auth\.meta|facebook\.com/login|/login", p.url):
            raise RuntimeError("กำลังล็อกอินอยู่ในหน้าต่าง Chrome — ล็อกอินให้เสร็จจนกลับมาหน้า meta.ai ก่อน")
    p = ctx.new_page()  # never take over a tab: the Facebook / Shopee lanes may be working in it right now
    p.goto(URL, wait_until="domcontentloaded")
    return p


def open_browser():
    p = page()
    return {"url": p.url, "logged_in": logged_in(p)}


def logged_in(p):
    """Guests can chat too, so the composer proves nothing; a visible Log in button means logged out."""
    _composer(p, 15000)  # wait for the app to render
    btn = p.get_by_role("button", name=re.compile(r"^(Log in|เข้าสู่ระบบ)$")).or_(
        p.get_by_role("link", name=re.compile(r"^(Log in|เข้าสู่ระบบ)$")))
    try:
        return not any(btn.nth(i).is_visible() for i in range(btn.count()))
    except Exception:
        return False


def _composer(p, timeout=15000):
    sels = ['div[contenteditable="true"][role="textbox"]', 'textarea', 'div[contenteditable="true"]',
            'input[type="text"][placeholder*="Meta AI"]', 'input[type="text"]']
    end = time.time() + timeout / 1000
    while time.time() < end:
        for s in sels:
            loc = p.locator(s)
            for i in range(loc.count() - 1, -1, -1):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    pass
        time.sleep(0.4)
    return None


def new_chat(p):
    """Open a fresh chat. meta.ai sometimes serves a bare network-error page; reload a few times."""
    for attempt in range(3):
        try:
            p.goto(URL, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            print("meta.ai load failed:", e, flush=True)
        if _composer(p, 15000):
            time.sleep(1)
            return
        time.sleep(3 + attempt * 4)
    raise RuntimeError("meta.ai โหลดไม่ขึ้น (เครือข่าย/เซิร์ฟเวอร์ meta) — ลองใหม่อีกครั้ง หรือเช็กว่ายังล็อกอินอยู่")


def send(p, text, image=None):
    box = _composer(p)
    if box is None:
        raise RuntimeError("หาช่องพิมพ์ใน meta.ai ไม่เจอ — ล็อกอินในหน้าต่าง Chrome แล้วลองใหม่")
    if image:
        # image may be a list (model face photo + product photo): attach one after another
        for f in (image if isinstance(image, (list, tuple)) else [image]):
            inp = p.locator('input[type="file"]')
            if inp.count():
                inp.first.set_input_files(f)
                time.sleep(4)
    box.click()
    # Paste-like insert keeps Thai text intact; Shift+Enter makes newlines in multi-line boxes.
    # A single-line <input> can't hold newlines, so the prompt goes as one line there.
    single = box.evaluate("e => e.tagName") == "INPUT"
    lines = [" ".join(l.strip() for l in text.split("\n") if l.strip())] if single else text.split("\n")
    for i, line in enumerate(lines):
        if line:
            p.keyboard.insert_text(line)
        if i < len(lines) - 1:
            p.keyboard.press("Shift+Enter")
    time.sleep(0.5)
    p.keyboard.press("Enter")
    # Enter is sometimes ignored (e.g. while an attached image is still uploading) and the prompt just
    # sits in the box. If text is still there, click the send button, then try Enter again.
    for attempt in range(8):
        time.sleep(2)
        try:
            left = box.evaluate("e => (e.value !== undefined ? e.value : e.innerText) || ''").strip()
        except Exception:
            return  # composer replaced = page moved on to the chat
        if not left:
            return
        sent = p.evaluate("""() => {
            const b = [...document.querySelectorAll('button,[role=button]')].find(x =>
                /send|ส่ง/i.test(x.getAttribute('aria-label') || '') && !x.disabled && x.offsetParent);
            if (b) { b.click(); return true; } return false; }""")
        if not sent:
            box.click()
            p.keyboard.press("End")
            p.keyboard.press("Enter")
    raise RuntimeError("พิมพ์พรอมต์ลง meta.ai แล้วแต่ส่งไม่ออก — ลองกดใหม่")


def _chat_links(p):
    try:
        return set(p.evaluate("() => [...document.querySelectorAll('a[href^=\"/prompt/\"]')].map(a => a.getAttribute('href'))"))
    except Exception:
        return set()


def _chat_links_settled(p, tries=6):
    """_chat_links once the sidebar has stopped loading (it fills in a few seconds after a page load)."""
    last = _chat_links(p)
    for _ in range(tries):
        time.sleep(1.5)
        now = _chat_links(p)
        if now == last and now:
            break
        last = now
    return last


def _follow_new_chat(p, before):
    """meta.ai sometimes files the new conversation under /prompt/<id> but leaves the page on the home
    screen. If we're not in a chat and a new chat link appeared, open it so its answer can be read."""
    if "/prompt/" in p.url:
        return False
    new = [h for h in _chat_links(p) if h not in before]
    if new:
        p.goto("https://www.meta.ai" + new[0], wait_until="domcontentloaded")
        time.sleep(2)
        return True
    return False


PROGRESS = None  # set by auto.make_clip: callable(msg) that writes to the task log / web activity panel


def _progress(msg):
    if PROGRESS:
        try:
            PROGRESS(msg)
        except Exception:
            pass


def _mmss(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d} นาที" if s >= 60 else f"{s} วิ"


def _wait_stable(p, need, timeout=180, before=None):
    """Wait until body text contains `need` after the last prompt and stops changing."""
    start = time.time()
    end = start + timeout
    last, same, told = "", 0, start
    while time.time() < end:
        if time.time() - told >= 20:
            told = time.time()
            _progress(("กำลังพิมพ์คำตอบ" if last and need(last) else "รอ meta.ai ตอบ") + f" {_mmss(told - start)}")
        if before is not None and not need(last):
            _follow_new_chat(p, before)
        txt = p.inner_text("body")
        if need(txt) and txt == last:
            same += 1
            if same >= 3:
                return txt
        else:
            same = 0
        last = txt
        time.sleep(1.5)
    raise TimeoutError("meta.ai ตอบไม่เสร็จในเวลาที่กำหนด")


def _block(txt, name):
    m = re.findall(rf"{name}_START\s*(.*?)\s*{name}_END", txt, re.S)
    return m[-1].strip() if m else ""


SCRIPT_PROMPT = """เขียนบทพากย์คลิปขายของสั้นแนวตั้ง (Facebook Reels / TikTok) ภาษาไทย ให้มีโอกาสไวรัล สำหรับสินค้านี้
สินค้า: {product}
รายละเอียด/จุดขาย: {details}
ความยาวพากย์ประมาณ {seconds} วินาที ({lines} บรรทัด บรรทัดละสั้นๆ อ่านจบใน 2-4 วินาที)
น้ำเสียง: {tone}
- บรรทัดแรกต้องเป็น hook ที่ทำให้คนหยุดเลื่อนภายใน 2 วินาที แบบ {hook}
{humor}- ปิดด้วยชวนกดตะกร้าล่างคลิป หรือในคอมเมนต์ แบบไม่ยัดเยียด (ห้ามพูดว่าตะกร้าเหลือง)
- ห้ามบอกราคาหรือโปรโมชัน (ราคาเปลี่ยนบ่อย) ห้ามอ้างสรรพคุณเกินจริงหรือที่ไม่มีในรายละเอียด
- เขียนตัวเลขและคำอังกฤษเป็นคำอ่านภาษาไทย
- บทพากย์ต้องเป็นคำพูดธรรมชาติ ห้ามมีคำว่า POV / พีโอวี / แฮชแท็ก หรือคำกำกับฉาก (คำพวกนี้ใช้ได้แค่ในข้อความบนจอ)
ตอบตามรูปแบบนี้เท่านั้น ไม่ต้องมีคำอธิบายอื่น:
HOOK_START
(พาดหัวตัวใหญ่บนจอช่วง 3 วินาทีแรก 3 แบบ ต่างสูตรกัน บรรทัดละแบบ รูปแบบ: เกริ่นสั้น | ประโยคหลัก | ประโยคตอบ
 - เกริ่นสั้น ไม่เกิน 14 ตัวอักษร เช่น สายครัวต้องดู
 - ประโยคหลัก ไม่เกิน 20 ตัวอักษร ครอบคำเด็ดที่สุด 1 คำด้วย [ ] เช่น สับกระเทียมทีไร [มือเหม็น]ทุกที
 - ประโยคตอบ ไม่เกิน 18 ตัวอักษร เช่น ให้เครื่องสับแทน!
 แบบที่ 1 คำถามโดนใจ แบบที่ 2 ปัญหาที่เจอ แบบที่ 3 เซอร์ไพรส์/ตัวเลขจากข้อมูลสินค้า)
HOOK_END
SCRIPT_START
(บทพากย์ บรรทัดละประโยค)
SCRIPT_END
PROMPT_START
(3 English prompts, one per line, for 3 different short vertical 9:16 video shots of this exact product, in the order the script talks about them. Each shot is a different angle or use, and shows the SAME person's hands holding or using the product naturally (picking it up, opening, using it, carrying it), like one real person's review clip. No text, no faces.)
PROMPT_END
{look}CAPTION_START
(แคปชันโพสต์ภาษาไทย บรรทัดแรกเป็น hook ชวนคอมเมนต์หรือแท็กเพื่อน แล้ว 1-2 บรรทัดเนื้อหา พร้อมแฮชแท็ก 3-5 อัน)
CAPTION_END"""

HOOKS = {
    "question": "คำถามที่โดนใจคนดู (เช่น เคยเป็นแบบนี้ไหม...)",
    "pov": "เล่าสถานการณ์ที่คนดูเจอบ่อยในชีวิตจริง เหมือนคนดูอยู่ในเหตุการณ์ (ข้อความบนจอขึ้นต้นด้วย POV: ได้ แต่ในบทพากย์ห้ามพูดคำว่า POV)",
    "shock": "ประโยคเซอร์ไพรส์ หรือพลิกความคาดหวัง",
    "stop": "สั่งให้หยุดดู (เช่น อย่าเพิ่งเลื่อน...) ตามด้วยเหตุผลที่ต้องดู",
    "problem": "เปิดด้วยปัญหาที่คนดูเจอ แล้วบอกว่ามีทางแก้",
}


FAST_PROMPT = """เขียนบทคลิปขายของสั้นแนวตั้ง (Reels / TikTok) ภาษาไทย แบบ "ตัดไว" สำหรับสินค้านี้
สินค้า: {product}
ข้อมูลสินค้าจากร้าน: {details}
{plan}
{humor}- ห้ามบอกราคา ส่วนลด โปรโมชัน ห้ามอ้างสิ่งที่ไม่มีในข้อมูลร้าน
- ห้ามพูดหรือใส่ป้ายตัวเลขที่เกินจริงชัดเจนจากชื่อสินค้า เช่น ไฟโซล่าหลายแสนหรือหลายล้านวัตต์ (ร้านมักเขียนเว่อร์) ให้ข้ามตัวเลขนั้น
- คำพูด (ก่อน ||) เขียนตัวเลขและคำอังกฤษเป็นคำอ่านภาษาไทย ห้ามมีคำว่า POV
- ป้ายบนจอ (หลัง ||) = คำสั้นที่สุดของฉากนั้น ไม่เกิน 14 ตัวอักษร ตัวเลขในป้ายต้องเป็นเลขอารบิก เช่น 40+ ครั้ง / ★ 4.9 / 6 สี
ตอบตามรูปแบบนี้เท่านั้น ไม่ต้องมีคำอธิบายอื่น:
HOOK_START
(พาดหัว 3 แบบ บรรทัดละแบบ รูปแบบ: เกริ่นสั้น | ประโยคหลัก ครอบคำเด็ดด้วย [ ] | ประโยคตอบ)
HOOK_END
SCRIPT_START
(ฉากละบรรทัด รูปแบบ: คำพูด || ป้ายบนจอ)
SCRIPT_END
PROMPT_START
(3 English prompts, one per line, for 3 different short vertical 9:16 video shots of this exact product: follow the three shots listed after "ภาพ:" above when given, otherwise the problem moment, the product in use, the result/cleanup. Each shows the SAME person's hands, realistic, no text, no faces.)
PROMPT_END
{look}CAPTION_START
(แคปชันโพสต์ภาษาไทย บรรทัดแรกเป็น hook ชวนคอมเมนต์หรือแท็กเพื่อน แล้ว 1-2 บรรทัดเนื้อหา พร้อมแฮชแท็ก 3-5 อัน)
CAPTION_END"""


# Story plans for the fast-cut script. "problem" is the original one; the others let one product get several
# different clips (stock.make(..., angles=3)) instead of three "เคยเป็นแบบนี้ไหม… พอเลย!" in a row.
_CLOSE = "ปิดด้วย กดตะกร้าล่างคลิป หรือในคอมเมนต์เลย! (ป้าย: ตะกร้าใต้คลิป) ห้ามพูดว่าตะกร้าเหลือง"
FAST_PLANS = {
    "problem": """โครงเรื่อง (ยาวรวมประมาณ 15-20 วินาที 8-9 ฉาก ฉากละ 1-2 วินาที):
1. ปัญหาที่คนดูเจอ เป็นคำถามสั้นๆ แบบ {hook}
2. คำขัดจังหวะสั้นๆ 1-2 คำ เช่น พอเลย! / หยุดก่อน! / จบปัญหา!
3. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
4-7. จุดขายทีละ 1 ข้อต่อฉาก สั้นที่สุด เอาจากข้อมูลร้านเท่านั้น
8. ความน่าเชื่อถือ ใช้คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้าไม่มีให้ข้าม
9. """ + _CLOSE,
    "story": """โครงเรื่อง แบบเล่าเป็นเรื่องสั้นในชีวิตประจำวัน (ยาวรวมประมาณ 15-20 วินาที 7-9 ฉาก ฉากละ 1-3 วินาที):
1. เปิดด้วยฉากชีวิตจริงที่คนดูเจอบ่อย เล่าเหมือนกำลังเกิดขึ้นตอนนี้ (เช่น เช้าวันจันทร์ ตื่นสาย / แขกมาบ้านกะทันหัน) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. จุดเปลี่ยน: หยิบสินค้ามาใช้แบบธรรมชาติ บอกชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3-6. เรื่องดำเนินต่อ แต่ละฉากโชว์จุดขาย 1 ข้อผ่านสิ่งที่เกิดขึ้นในเรื่อง เอาจากข้อมูลร้านเท่านั้น
7. ตอนจบที่ดีขึ้นของเรื่อง + คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้ามี
8. """ + _CLOSE,
    "top3": """โครงเรื่อง แบบ "3 เหตุผล" (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที):
1. พาดหัวแบบ 3 เหตุผลที่ (คนกลุ่มไหน) ควรมี (ประเภทสินค้า) เช่น 3 เหตุผลที่สายกาแฟต้องมีสิ่งนี้ ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. เหตุผลที่หนึ่ง (ป้ายขึ้นต้นด้วย 1.) จุดขายที่เด่นที่สุดจากข้อมูลร้าน
4. เหตุผลที่สอง (ป้ายขึ้นต้นด้วย 2.)
5. เหตุผลที่สาม (ป้ายขึ้นต้นด้วย 3.) ข้อที่คนคาดไม่ถึง
6. ความน่าเชื่อถือ ใช้คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้าไม่มีให้ข้าม
7. """ + _CLOSE,
    "news": """โครงเรื่อง แบบล้อรายการข่าวด่วน (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดแบบผู้ประกาศข่าว เช่น ข่าวด่วนวันนี้ครับ แล้วบอกเหตุการณ์ขำๆ ที่เกี่ยวกับสินค้า
2. พาดหัวข่าว: ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. รายละเอียดข่าว 3 ฉาก ฉากละ 1 จุดขายจากข้อมูลร้าน พูดน้ำเสียงข่าวจริงจังแบบขำๆ
4. ตัวเลขจากข้อมูลร้าน (คะแนนรีวิว/ยอดขาย) เป็นรายงานสถิติ ถ้าไม่มีให้ข้าม
5. """ + _CLOSE + """
ภาพ: นั่งหลังโต๊ะผู้ประกาศข่าว สินค้าวางบนโต๊ะ / ยืนรายงานข่าวในบ้าน ถือสินค้า / กลับมาที่โต๊ะข่าว ชี้สินค้าแล้วยิ้ม""",
    "quiz": """โครงเรื่อง แบบเกมทายคำถาม (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. ตั้งคำถามให้คนดูทายเรื่องสินค้า ที่คำตอบอยู่ในข้อมูลร้าน เช่น ทายซิ ห่อนี้มีกี่แผ่น
2. ใบ้ขำๆ 1 ครั้ง
3. เฉลยเสียงดัง พร้อมชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
4. คำถามข้อสองสั้นๆ แล้วเฉลยทันที
5. จุดขายอีก 1 ข้อจากข้อมูลร้าน แล้วคะแนนรีวิว/ยอดขายถ้ามี
6. """ + _CLOSE + """
ภาพ: ชูสินค้าแล้วทำท่าสงสัยให้ทาย / กางมือนับเลขข้างสินค้าบนโต๊ะ / เฉลยแล้วชูสินค้าดีใจ""",
    "trailer": """โครงเรื่อง แบบล้อตัวอย่างหนังฟอร์มยักษ์ (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดแบบเสียงตัวอย่างหนัง เช่น ในวันที่ลมแรงกว่าทุกวัน
2. ตัวเอกปรากฏตัว: ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. ฉากแอ็กชัน 3 ฉาก ฉากละ 1 จุดขายจากข้อมูลร้าน พูดยิ่งใหญ่เกินจริงแบบขำๆ แต่ข้อมูลต้องตรง
4. เสียงวิจารณ์: ใช้คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้าไม่มีให้ข้าม
5. """ + _CLOSE + """
ภาพ: เดินช้าๆ แบบพระเอกหนังพร้อมสินค้า แสงเย็นดราม่า / โชว์รายละเอียดสินค้าใกล้ๆ / ยืนท่าพระเอกโปสเตอร์หนังกับสินค้า""",
    "who": """โครงเรื่อง แบบเหมาะกับใคร ไม่เหมาะกับใคร (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดตรงๆ เช่น ใครไม่ควรซื้อตัวนี้ ฟังก่อน
2. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. ไม่เหมาะกับใคร 1 ข้อ จริงใจและเป็นเหตุเป็นผลจากข้อมูลร้าน
4. เหมาะกับใคร 3 ฉาก ฉากละ 1 กลุ่มคน พร้อมจุดขายจากข้อมูลร้าน
5. คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้ามี
6. """ + _CLOSE + """
ภาพ: ยกมือห้ามแบบขำๆ สินค้าอยู่ข้างตัว / ชี้รายละเอียดสินค้า / ยกนิ้วโป้งข้างสินค้า""",
    "talking": """โครงเรื่อง แบบสินค้ามีชีวิต พูดแทนตัวเอง (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดด้วยสินค้าพูดเองเป็นคำว่า ผม เช่น สวัสดีครับ ผมคือทิชชู่ที่บ้านนี้ขาดไม่ได้
2. แนะนำตัว: ประเภท + แบรนด์
3. เล่าหน้าที่ประจำวันของตัวเองแบบตลก 3 ฉาก ฉากละ 1 จุดขายจากข้อมูลร้าน
4. อวดคะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้ามี
5. """ + _CLOSE + """
ภาพ: ผู้ชายถือสินค้าระดับอกเหมือนพากย์เสียงให้มัน / วางสินค้าบนโต๊ะกินข้าวแล้วขยับให้เหมือนมันพูด / โอบสินค้าเหมือนเพื่อนสนิท""",
    "qa": """โครงเรื่อง แบบตอบคำถามก่อนซื้อ (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดเช่น คำถามที่ควรรู้ก่อนกดซื้อ พร้อมชื่อสินค้า
2. ถามสั้น แล้วตอบสั้น 3 คู่ (ป้ายคำถามขึ้นต้นด้วย Q: ) คำตอบเอาจากข้อมูลร้านเท่านั้น ห้ามอ้างว่ามีลูกค้าถามมา
3. คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้ามี
4. """ + _CLOSE + """
ภาพ: นั่งคุยสบายๆ ที่โซฟา สินค้าอยู่บนโต๊ะ / หยิบสินค้าขึ้นมาชี้ตอบคำถาม / พยักหน้ายิ้มพร้อมสินค้า""",
    "tour": """โครงเรื่อง แบบพาทัวร์สินค้าเหมือนไกด์นำเที่ยว (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดแบบไกด์ เช่น ยินดีต้อนรับสู่ทัวร์กางเกงครับ
2. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. จุดแวะชม 4 ฉาก ฉากละ 1 ส่วนของสินค้า เรียงจากบนลงล่าง เอาจากข้อมูลร้านหรือภาพที่เห็นเท่านั้น
4. จบทัวร์ด้วยมุกสั้นๆ
5. """ + _CLOSE + """
ภาพ: ผายมือเชิญชมสินค้าที่แขวนอยู่ / ชี้ส่วนบนและกระเป๋าของสินค้าใกล้ๆ / ชี้ปลายสินค้าแล้วโบกมือลาแบบไกด์""",
    "ideas": """โครงเรื่อง แบบไอเดียใช้กับชีวิตประจำวัน (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที) ห้ามขึ้นต้นด้วย "เคยเป็นไหม" ห้ามใช้คำว่า พอเลย และห้ามนับเป็น 3 เหตุผล:
1. เปิดด้วยสถานการณ์ เช่น เปิดตู้เย็นเจอแค่ไข่กับข้าวสวย
2. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
3. ไอเดียใช้คู่กับของง่ายๆ ในบ้าน 3 ฉาก พูดเป็นไอเดีย ห้ามอ้างว่าร้านแนะนำหรือเคยทำแล้ว
4. จุดขายจากข้อมูลร้าน 1 ข้อ แล้วคะแนนรีวิว/ยอดขายถ้ามี
5. """ + _CLOSE + """
ภาพ: ยืนในครัว ชูสินค้า / วางสินค้าข้างจานอาหารง่ายๆ บนโต๊ะ / ผายมือโชว์โต๊ะอาหารพร้อมสินค้า""",
}
# Makeover reels (docs/reel-styles-makeover.md, from 3 "before → after" reels, 5 Dec 2026): the pictures tell the
# story, so fewer words; each plan comes with its own shot list (SHOT_BLOCKS) instead of the 3 hands-only shots.
FAST_PLANS["makeover"] = """โครงเรื่อง แบบ "แปลงร่างพื้นที่" ก่อน-หลัง (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที):
1. เปิดด้วยพื้นที่ที่สภาพแย่ที่สุด พูดสั้นๆ ว่าจะเปลี่ยนมุมนี้ เช่น มุมนี้รกมาสามปี วันนี้จัดการ ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. ขั้นเคลียร์พื้นที่ สั้นๆ
3. หยิบสินค้ามา บอกชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
4-5. ติดตั้งหรือใช้สินค้า ฉากละ 1 จุดขาย เอาจากข้อมูลร้านเท่านั้น (เช่น ติดตั้งเองได้ ทนแดดทนฝน)
6. เผยผลลัพธ์ ตื่นเต้นแบบเบาๆ เช่น จากมุมรก เป็นมุมนี้!
7. ความน่าเชื่อถือ ใช้คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้าไม่มีให้ข้าม
8. """ + _CLOSE
FAST_PLANS["character"] = """โครงเรื่อง แบบ "ตัวละครสะดุดตา + แปลงร่างพื้นที่" (ยาวรวมประมาณ 15-20 วินาที 7-8 ฉาก ฉากละ 1-3 วินาที):
1. ประโยคเปิดขำๆ ที่ตรงกับภาพแปลกตา เช่น สวนนี้รกจนผียังอยู่ไม่ไหว ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. ตัวละครลงมือเคลียร์ พูดสั้นๆ แบบมีมุก
3. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์)
4-5. จุดขายทีละข้อระหว่างติดตั้ง เอาจากข้อมูลร้านเท่านั้น
6. ผลลัพธ์ + มุกปิด เช่น ผีย้ายบ้านไปแล้ว
7. ความน่าเชื่อถือ ใช้คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้าไม่มีให้ข้าม
8. """ + _CLOSE
FAST_PLANS["timelapse"] = """โครงเรื่อง แบบ "ไทม์แลปส์จากว่างเปล่า" ภาพเดียวต่อเนื่อง ไม่มีคนในภาพ (รวมประมาณ 10-12 วินาที 4-5 ฉาก):
1. เปิดด้วยพื้นที่ว่างเปล่า พูดสั้นๆ เช่น มุมโล่งๆ แบบนี้ ดูว่าจะกลายเป็นอะไร ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. ชื่อสินค้าสั้นๆ (ประเภท + แบรนด์) ตอนที่สินค้าปรากฏ
3. จุดขาย 1-2 ข้อ เอาจากข้อมูลร้านเท่านั้น
4. ผลลัพธ์ตอนค่ำ/ตอนเปิดไฟ + คะแนนรีวิว/ยอดขายจากข้อมูลร้าน ถ้ามี
5. """ + _CLOSE + _CLOSE
SHOT_BLOCKS = {
    "makeover": """(5 English prompts, one per line, for a vertical 9:16 before-after makeover of ONE outdoor or indoor spot where this exact product belongs. Shot 1, 3 and 5 use the SAME fixed wide camera angle of the same spot: shot 1 = messy and neglected, shot 3 = cleared and half done, shot 5 = finished, spotless and clearly transformed with the product installed, so the before-after difference is obvious. Shot 2 = close-up of gloved hands clearing the mess. Shot 4 = close-up of gloved hands installing or placing this exact product. Same Thai worker in the same plain work clothes in every shot, realistic daylight, timelapse feel, no text.)""",
    "character": """(5 English prompts, one per line, vertical 9:16, featuring the SAME memorable Thai character: the presenter described below, exactly as in the attached presenter photo, in every shot (if no presenter is described: an elderly Thai grandmother in a mustard-yellow head wrap, bead necklaces, red patterned blouse and striped tube skirt), wearing white cotton gloves while working making over one neglected spot where this exact product belongs. Shot 1 = funny eye-catching opening in the messy spot: harmless cartoonish shapes made of dry leaves and twigs crumble away as she sweeps, she looks calmly at the camera. Shot 2 = close-up of her gloved hands clearing weeds and trash. Shot 3 = same wide angle as shot 1, half done. Shot 4 = close-up of her gloved hands installing or placing this exact product. Shot 5 = same wide angle, now spotless, tidy and clearly transformed (swept clean ground, neat plants, the product in place), she smiles proudly at the camera. Realistic, warm daylight, no text.)""",
    "timelapse": """(1 English prompt for ONE continuous 10-second vertical 9:16 timelapse video from ONE locked-off camera that never moves, of one empty room or outdoor corner where this exact product belongs, no people. In this single continuous shot the same place changes over time: it starts completely empty and plain in daylight, then this exact product appears and is installed in its spot, then the sky darkens to dusk and the product's lights (or the space's warm lights) switch on, ending on the finished space at night with the product clearly visible as the hero. Same location, same framing from the first frame to the last. Photorealistic, smooth timelapse, no text.)""",
}
FAST_PLANS["oneshot"] = """โครงเรื่อง แบบ "ช็อตเดียว 10 วินาที" พากย์แบบให้ข้อมูล ไม่ตะโกนขาย (2-3 ฉาก รวมประมาณ 10 วินาที):
1. ชื่อสินค้าแบบบอกว่าคืออะไร ใช้ทำอะไร เช่น จัดกระบะไผ่เทียมเรียงแนวในสวน ห้ามขึ้นต้นด้วย "เคยเป็นไหม" และห้ามใช้คำว่า พอเลย
2. ข้อมูลที่ช่วยตัดสินใจ 1 ข้อจากข้อมูลร้านเท่านั้น เช่น ขนาดให้เลือก / วัสดุ / วิธีติดตั้ง
3. ปิดสั้นๆ แบบแนะนำ เช่น เช็คขนาดก่อนสั่ง กดตะกร้าใต้คลิปได้เลย (ป้าย: ตะกร้าใต้คลิป) ห้ามพูดว่าตะกร้าเหลือง"""
SHOT_BLOCKS["oneshot"] = """(1 English prompt for ONE continuous 10-second vertical 9:16 handheld smartphone shot: a real Thai person (or two installers) carrying, placing or installing this exact product in a real Thai home or garden, then stepping back so the whole product is visible at its real size next to the person, ending on the product working or fully in place. Natural daylight, authentic UGC look, no text.)"""
SHOT_COUNT = {"makeover": 5, "character": 5, "timelapse": 1, "oneshot": 1}  # timelapse: one shot keeps one place
ANGLE_SECONDS = {"oneshot": 10, "timelapse": 12}  # the script length these story types need, whatever the clip style says
# Story types any clip style can use (home page picker). Classic styles keep their own script for the first three.
STORY_TYPES = [
    {"key": "problem", "label": "ปัญหา → ทางแก้"},
    {"key": "story", "label": "เล่าเป็นเรื่อง"},
    {"key": "top3", "label": "3 เหตุผล"},
    {"key": "news", "label": "ข่าวด่วน"},
    {"key": "quiz", "label": "ทายคำถาม"},
    {"key": "trailer", "label": "ล้อตัวอย่างหนัง"},
    {"key": "who", "label": "เหมาะกับใคร"},
    {"key": "talking", "label": "สินค้าพูดเอง"},
    {"key": "qa", "label": "ถาม-ตอบ"},
    {"key": "tour", "label": "พาทัวร์สินค้า"},
    {"key": "ideas", "label": "ไอเดียใช้"},
    {"key": "makeover", "label": "แปลงร่างพื้นที่ ก่อน-หลัง (5 ช็อต)"},
    {"key": "character", "label": "ตัวละครยาย + แปลงร่าง (5 ช็อต)"},
    {"key": "timelapse", "label": "ไทม์แลปส์จากที่ว่าง (ช็อตเดียว)"},
    {"key": "oneshot", "label": "ช็อตเดียว 10 วิ จัดวาง/ติดตั้ง"},
]
ANGLES = ["problem", "story", "top3"]  # angle k of a product → FAST_PLANS key; classic scripts use ANGLE_HOOKS
ANGLE_HOOKS = {"problem": "question", "story": "pov", "top3": "shock",
               "news": "shock", "quiz": "question", "trailer": "shock", "who": "stop", "talking": "shock",
               "qa": "question", "tour": "shock", "ideas": "pov",
               "makeover": "shock", "character": "shock", "timelapse": "shock", "oneshot": "problem"}


# Product lock: a plain description of the product as the attached photo shows it, added to every shot prompt so
# meta.ai keeps the same color, shape and logo instead of inventing a variant.
LOOK_BLOCK = """LOOK_START
(One English sentence describing exactly how the product itself in the attached photo looks: product type, main colors, shape, material, parts, and any logo printed on the product body. Describe ONLY the product: ignore the background, table, food, props, people, and any shop logo, watermark, badge, banner or text overlay added to the listing photo. No marketing words.)
LOOK_END
"""


def write_script(product, details, seconds=30, tone="สนุก เป็นกันเอง", image=None, hook="question", humor=True,
                 story="classic", face=False, angle="problem"):
    """story="fast": short scenes, each line "spoken words || on-screen label" (fast-cut reel style).
    angle: FAST_PLANS key (fast scripts); classic scripts get the angle through `hook`.
    face=True: the chosen model shows their face, so the shot prompts ask for a presenter on camera, not hands only."""
    p = page()
    new_chat(p)
    lines = max(4, round(seconds / 3))
    fun = ("- แทรกมุกตลกสั้นๆ 1-2 มุกระหว่างขาย ให้คนจำสินค้าได้ (เล่นคำ เปรียบเทียบเกินจริงแบบขำๆ หรือมุกชีวิตประจำวัน)"
           " มุกต้องเกี่ยวกับสินค้า ไม่หยาบ ไม่ล้อเลียนใคร และไม่ทำให้เข้าใจผิดเรื่องสรรพคุณ\n") if humor else ""
    if story == "fast":
        fun = "- ใส่มุกสั้นๆ ได้ 1 มุกในคำพูด ถ้าไม่ทำให้ช้า\n" if humor else ""
    chats = _chat_links(p)
    tpl = FAST_PROMPT if story == "fast" else SCRIPT_PROMPT
    if face:
        tpl = (tpl.replace("shows the SAME person's hands holding or using the product naturally",
                           "shows the SAME presenter on camera, face visible, holding or using the product naturally")
                  .replace("Each shows the SAME person's hands, realistic, no text, no faces.",
                           "Each shows the SAME presenter on camera with face visible, using the product, realistic, no text.")
                  .replace("No text, no faces.", "No text."))
    if story == "fast" and angle in SHOT_BLOCKS:  # makeover reels: their own shot list, people/faces allowed
        tpl = re.sub(r"PROMPT_START\n.*?\nPROMPT_END", lambda m: "PROMPT_START\n" + SHOT_BLOCKS[angle] + "\nPROMPT_END",
                     tpl, count=1, flags=re.S)
    hk = HOOKS.get(hook, HOOKS["question"])
    plan = FAST_PLANS.get(angle, FAST_PLANS["problem"]).replace("{hook}", hk)
    send(p, tpl.format(product=product, details=details or "-", seconds=seconds, lines=lines, tone=tone,
                       hook=hk, humor=fun, plan=plan, look=LOOK_BLOCK if image else ""), image)
    # The prompt itself shows the markers once; the answer is complete when CAPTION_END appears twice.
    txt = _wait_stable(p, lambda t: t.count("CAPTION_END") >= 2, before=chats)
    out = {k: _block(txt, k.upper()) for k in ("hook", "script", "prompt", "caption", "look")}
    if out["look"].startswith("("):
        out["look"] = ""
    out["script"] = "\n".join(l.strip(" -•*\"") for l in out["script"].splitlines() if l.strip())
    # Safety net: "POV" is screen-text slang; spoken aloud it sounds like "พี่โอวี".
    out["script"] = re.sub(r"(?im)^\s*(?:pov|พีโอวี|พี โอ วี)\s*[:：]?\s*", "", out["script"])
    out["hooks"] = _hooks(out["hook"])
    out["hook"] = out["hooks"][0] if out["hooks"] else ""
    if not out["script"] or out["script"].startswith("(บทพากย์"):
        raise RuntimeError("อ่านบทจากคำตอบของ meta.ai ไม่ได้ — ลองกดใหม่ หรือพิมพ์บทเอง")
    return out


def _hooks(block):
    """Headline options, one per line: "kicker | main with [keyword] | answer" (parts may be missing)."""
    out = []
    for l in (block or "").splitlines():
        l = re.sub(r"^\s*(?:\d+[.)]|แบบที่\s*\d+\s*[:：]?|[-•*])\s*", "", l).strip(" \"'")
        if l and not l.startswith("(") and len(l) > 3:
            out.append(l)
    return out[:3]


VERIFY_PROMPT = """ตรวจบทพากย์คลิปขายของนี้เทียบกับข้อมูลสินค้า แล้วแก้ให้ถูกต้อง
สินค้า: {product}
ข้อมูลสินค้าจากร้าน: {details}
พาดหัวบนจอ (บรรทัดละแบบ รูปแบบ เกริ่น | ประโยคหลัก | ประโยคตอบ):
{hook}
บทพากย์:
{script}
แคปชันโพสต์:
{caption}
กติกา (ใช้กับพาดหัว บทพากย์ และแคปชัน):
- ทุกตัวเลข ขนาด วัสดุ สรรพคุณ ต้องมีอยู่ในข้อมูลสินค้า ถ้าไม่มีให้แก้ให้ตรงหรือลบประโยคนั้น
- ห้ามพูดราคา โปรโมชัน ส่วนลด
- ลบตัวเลขที่เกินจริงชัดเจนจากชื่อสินค้า เช่น ไฟโซล่าหลายแสนหรือหลายล้านวัตต์ (ร้านมักเขียนเว่อร์)
- ห้ามสื่อว่าช่วยเรื่องสุขภาพ การนอน การรักษา ถ้าร้านไม่ได้เขียน
- ห้ามมีคำว่า POV / พีโอวี ในบทพากย์
- มุกตลกเปรียบเทียบแบบขำๆ ที่ไม่ใช่การอ้างสรรพคุณ เก็บไว้ได้
- hook ต้องเข้ากับบท และไม่อ้างสิ่งที่ไม่มีในข้อมูล
- ถ้าถูกต้องอยู่แล้ว ให้คงเดิม รักษาจำนวนบรรทัดใกล้เดิม เขียนตัวเลขเป็นคำอ่านภาษาไทยเหมือนเดิม
- ถ้าบทมีรูปแบบ "คำพูด || ป้ายบนจอ" ให้คงรูปแบบนั้นทุกบรรทัด และตรวจป้ายด้วย
ตอบตามรูปแบบนี้เท่านั้น:
HOOK_START
(พาดหัวที่ตรวจแล้ว จำนวนเท่าเดิม บรรทัดละแบบ คงรูปแบบ เกริ่น | ประโยคหลัก | ประโยคตอบ และเครื่องหมาย [ ] ไว้)
HOOK_END
SCRIPT_START
(บทที่ตรวจแล้ว บรรทัดละประโยค)
SCRIPT_END
CAPTION_START
(แคปชันที่ตรวจแล้ว คงแฮชแท็กไว้)
CAPTION_END
NOTES_START
(สิ่งที่แก้ บรรทัดละข้อ หรือเขียนว่า ไม่มี)
NOTES_END"""


def verify_script(product, details, hook, script, caption=""):
    """Second meta.ai pass: fix or drop claims the shop's own text doesn't support (headlines, script, caption)."""
    p = page()
    new_chat(p)
    chats = _chat_links(p)
    send(p, VERIFY_PROMPT.format(product=product, details=details or "-", hook=hook or "-", script=script,
                                 caption=caption or "-"))
    txt = _wait_stable(p, lambda t: t.count("NOTES_END") >= 2, before=chats)
    out = {k: _block(txt, k.upper()) for k in ("hook", "script", "caption", "notes")}
    if out["caption"].startswith("(แคปชันที่ตรวจ"):
        out["caption"] = ""
    out["script"] = "\n".join(l.strip(" -•*\"") for l in out["script"].splitlines() if l.strip())
    if out["script"].startswith("(บทที่ตรวจ"):
        out["script"] = ""
    out["hooks"] = _hooks(out["hook"])
    out["hook"] = out["hooks"][0] if out["hooks"] else ""
    out["notes"] = [n.strip(" -•*") for n in out["notes"].splitlines() if n.strip(" -•*")]
    return out


def _video_srcs(p):
    return p.evaluate("""() => [...document.querySelectorAll('video')].map(v =>
        v.currentSrc || v.src || (v.querySelector('source') || {}).src || '').filter(Boolean)""")


def _download(p, src, out):
    if src.startswith("blob:"):
        b64 = p.evaluate("""async (u) => { const b = await (await fetch(u)).blob();
            return await new Promise(r => { const f = new FileReader();
            f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(b); }); }""", src)
        data = base64.b64decode(b64)
    else:
        try:
            r = p.context.request.get(src, timeout=60000)
            if not r.ok:
                raise RuntimeError(f"ดาวน์โหลดวิดีโอไม่ได้ ({r.status})")
            data = r.body()
        except Exception as e:  # the CDN sometimes aborts Playwright's request: plain HTTPS gets the same signed URL
            print("video download retry without browser:", str(e)[:80], flush=True)
            import urllib.request
            data = urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
    with open(out, "wb") as f:
        f.write(data)
    return out


def grab_videos(out_dir, skip=()):
    """Download every video currently on the meta.ai page (for when you generate by hand)."""
    import hashlib
    md5 = lambda f: hashlib.md5(open(f, "rb").read()).hexdigest()
    p = page()
    os.makedirs(out_dir, exist_ok=True)
    # The page can show an earlier video again under a new URL: compare content, not just URLs.
    known = {md5(os.path.join(out_dir, f)) for f in os.listdir(out_dir) if f.endswith(".mp4")}
    saved = []
    for src in dict.fromkeys(_video_srcs(p)):
        if src in skip:
            continue
        out = os.path.join(out_dir, f"meta_{int(time.time()*1000)}.mp4")
        try:
            _download(p, src, out)
            if md5(out) in known:
                os.remove(out)  # same bytes as a shot we already have
                if isinstance(skip, set):
                    skip.add(src)  # never offer this copy again; a failed download stays eligible for a retry
            elif os.path.getsize(out) > 20000:
                known.add(md5(out))
                saved.append({"file": out, "src": src})
            else:
                os.remove(out)
        except Exception as e:
            print("skip video", src[:80], e, flush=True)
    return saved


_SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "seen_videos.txt")


def _load_seen():
    """md5 of every clip ever returned, kept on disk so a restart doesn't forget them. First run: hash the
    meta.ai clips of the last 14 days."""
    import glob, hashlib
    if os.path.exists(_SEEN_FILE):
        return set(open(_SEEN_FILE, encoding="utf-8").read().split())
    seen = set()
    for f in glob.glob(os.path.join(os.path.dirname(_SEEN_FILE), "*", "clips", "meta_*.mp4")):
        if time.time() - os.path.getmtime(f) < 14 * 86400:
            with open(f, "rb") as fh:
                seen.add(hashlib.md5(fh.read()).hexdigest())
    os.makedirs(os.path.dirname(_SEEN_FILE), exist_ok=True)
    open(_SEEN_FILE, "w", encoding="utf-8").write("\n".join(sorted(seen)) + "\n")
    return seen


_seen_videos = None  # md5 of every clip gen_video returned: meta.ai sometimes still shows the previous chat's video


def _fresh(got):
    """Drop downloads that are byte-for-byte a clip already used (another product's shot)."""
    import hashlib
    global _seen_videos
    if _seen_videos is None:
        _seen_videos = _load_seen()
    out = []
    for g in got:
        with open(g["file"], "rb") as f:
            h = hashlib.md5(f.read()).hexdigest()
        if h in _seen_videos:
            os.remove(g["file"])
        else:
            _seen_videos.add(h)
            with open(_SEEN_FILE, "a", encoding="utf-8") as fh:
                fh.write(h + "\n")
            out.append(g)
    return out


def gen_video(prompt, out_dir, prefix="Animate: ", image=None, timeout=300):
    """Ask meta.ai for a video and download the new one(s) it shows."""
    p = page()
    new_chat(p)
    chats = _chat_links_settled(p)
    before = set(_video_srcs(p))
    send(p, prefix + prompt, image)
    _progress("ส่งคำสั่งเจนวิดีโอแล้ว รอ meta.ai สร้าง…")
    start = time.time()
    end = start + timeout
    told = start
    while time.time() < end:
        time.sleep(4)
        if time.time() - told >= 20:
            told = time.time()
            _progress(f"รอวิดีโอเจน {_mmss(told - start)} (ปกติ 1–3 นาที)")
        _follow_new_chat(p, chats)
        new = [s for s in _video_srcs(p) if s not in before]
        if not new:
            tail = p.evaluate("() => document.body.innerText.slice(-3000)")
            if re.search(r"I can.t generate|ไม่สามารถสร้าง", tail):
                raise RuntimeError("meta.ai ปฏิเสธการสร้างวิดีโอนี้ (I can't generate this video)")
            if re.search(r"You reached your limit|quota limit on video", tail):
                raise RuntimeError("meta.ai เต็มโควตาสร้างวิดีโอของวันนี้ — รอโควตารีเซ็ตแล้วกดทำต่อ")
            if re.search(r"บัญชีไหน|which (?:Instagram )?account (?:should|would|do) ", tail, re.I):
                raise RuntimeError("meta.ai ถามกลับว่าจะใช้รูปจากไอจีบัญชีไหน แทนที่จะสร้างวิดีโอ")
            if "Something went wrong" in tail:
                raise RuntimeError("meta.ai error: Something went wrong")
            if re.search(r"didn.t go through|overloaded", tail):
                raise RuntimeError("meta.ai ระบบเจนวิดีโอคนใช้เยอะ (overloaded) — ลองใหม่อีกสักพัก")
        if new:
            _progress(f"วิดีโอมาแล้ว ({_mmss(time.time() - start)}) กำลังดาวน์โหลด")
            time.sleep(6)  # let all variants appear
            got = _fresh(grab_videos(out_dir, skip=before))
            if got:
                return got
            before.update(new)  # an old video came back under a new address: keep waiting for the real one
            _progress("ได้วิดีโอเก่าซ้ำ รอวิดีโอใหม่ต่อ…")
    raise TimeoutError("ยังไม่เห็นวิดีโอใน meta.ai — ถ้าคุณกดเจนเองในหน้าต่าง Chrome แล้ว ใช้ปุ่ม 'ดึงวิดีโอจากหน้า meta.ai'")


def _grab(p, out_dir, skip=()):
    """grab_videos for a given tab."""
    os.makedirs(out_dir, exist_ok=True)
    saved = []
    for src in dict.fromkeys(_video_srcs(p)):
        if src in skip:
            continue
        out = os.path.join(out_dir, f"meta_{int(time.time() * 1000)}.mp4")
        try:
            _download(p, src, out)
            if os.path.getsize(out) > 20000:
                saved.append({"file": out, "src": src})
            else:
                os.remove(out)
        except Exception as e:
            print("skip video", src[:80], e, flush=True)
    return saved


def _tab_error(p):
    tail = p.evaluate("() => document.body.innerText.slice(-3000)")
    if re.search(r"I can.t generate|ไม่สามารถสร้าง", tail):
        return "meta.ai ปฏิเสธการสร้างวิดีโอนี้ (I can't generate this video)"
    if re.search(r"You reached your limit|quota limit on video", tail):
        return "meta.ai เต็มโควตาสร้างวิดีโอของวันนี้ — รอโควตารีเซ็ตแล้วกดทำต่อ"
    if "Something went wrong" in tail:
        return "meta.ai error: Something went wrong"
    if re.search(r"didn.t go through|overloaded", tail):
        return "meta.ai ระบบเจนวิดีโอคนใช้เยอะ (overloaded) — ลองใหม่อีกสักพัก"
    return None


PARALLEL_SHOTS = False  # every shot of a clip in its own meta.ai chat at once; False = one after another


def gen_videos(prompts, out_dir, prefix="Animate: ", image=None, timeout=360):
    """All shots of one clip at once: one meta.ai tab + chat per shot, sent back to back, then wait for all.
    Returns one downloaded clip per prompt, in prompt order. A shot that fails here (busy, error) is made again
    the old way (gen_video, one at a time); a refusal or the daily quota stops the clip like before."""
    if not PARALLEL_SHOTS or len(prompts) < 2:
        return [gen_video(pr, out_dir, prefix, image, timeout)[0] for pr in prompts]
    ctx = _context()
    main = page()
    tabs, state = [], []
    try:
        for k, pr in enumerate(prompts):
            p = main if k == 0 else ctx.new_page()
            if k:
                tabs.append(p)
            # A tab Chrome keeps in the background may never start rendering, and Playwright's evaluate has no
            # timeout: the clip then hung for up to an hour (5 Dec 2026). Work in each tab while it is in front.
            p.bring_to_front()
            new_chat(p)
            chats = _chat_links_settled(p)
            state.append({"p": p, "before": set(_video_srcs(p)), "chats": chats, "got": None, "err": None})
            send(p, prefix + pr, image)
        _progress(f"ส่งคำสั่งเจนวิดีโอ {len(prompts)} ช็อตพร้อมกันแล้ว รอ meta.ai สร้าง…")
        start = told = time.time()
        front = 0
        while time.time() < start + timeout and any(s["got"] is None and s["err"] is None for s in state):
            time.sleep(4)
            waiting = [k for k, s in enumerate(state) if s["got"] is None and s["err"] is None]
            if time.time() - told >= 20:
                told = time.time()
                _progress(f"รอวิดีโอเจน {_mmss(told - start)} · เสร็จแล้ว {len(state) - len(waiting)}/{len(state)} ช็อต")
                # a tab in the background may be slowed by Chrome: bring the waiting ones forward in turn
                try:
                    state[waiting[front % len(waiting)]]["p"].bring_to_front()
                except Exception:
                    pass
                front += 1
            for k in waiting:
                s = state[k]
                p = s["p"]
                try:
                    if len(waiting) > 1:
                        p.bring_to_front()
                    _follow_new_chat(p, s["chats"])
                    new = [x for x in _video_srcs(p) if x not in s["before"]]
                    if not new:
                        s["err"] = _tab_error(p)
                        continue
                    time.sleep(6)  # let all variants appear
                    got = _fresh(_grab(p, out_dir, skip=s["before"]))
                    if got:
                        s["got"] = got[0]
                        _progress(f"ช็อต {k + 1} มาแล้ว ({_mmss(time.time() - start)})")
                    else:
                        s["before"].update(new)  # an old video under a new address: keep waiting
                except Exception as e:
                    s["err"] = f"meta.ai error: {e}"
    finally:
        for p in tabs:
            try:
                p.close()
            except Exception:
                pass
    out = []
    for k, s in enumerate(state):
        if s["got"]:
            out.append(s["got"])
            continue
        e = s["err"] or "ยังไม่เห็นวิดีโอใน meta.ai"
        if "ปฏิเสธ" in e or "โควตา" in e:
            raise RuntimeError(e)
        _progress(f"ช็อต {k + 1} ไม่มา ({e}) — เจนใหม่ทีละช็อต")
        out.append(gen_video(prompts[k], out_dir, prefix, image, timeout)[0])
    return out
