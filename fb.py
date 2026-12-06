# Facebook Reels posting in the same Chrome profile as meta.ai (user's own login).
import os, re, time

import meta


def _tab(url=None):
    """Facebook tab for this lane. If Chrome dropped this thread's connection ("Target page, context or browser has
    been closed"), reconnect once and try again; nothing has been uploaded yet at this point, so it is safe."""
    try:
        return _tab1(url)
    except Exception as e:
        if "has been closed" not in str(e):
            raise
        meta._T.browser = None  # _context() reconnects on the next call
        return _tab1(url)


def _tab1(url=None):
    ctx = meta._context()
    for p in ctx.pages:
        if not p.is_closed() and "facebook.com" in p.url and "login" not in p.url:
            if url:
                _goto(p, url)
            return p
    # no Facebook tab open: reuse an Affiliate tab for Affiliate pages instead of leaving a new one behind each time
    aff = "https://affiliate.shopee.co.th/"
    p = next((x for x in ctx.pages if not x.is_closed() and x.url.startswith(aff)), None) if (url or "").startswith(aff) else None
    p = p or ctx.new_page()
    _goto(p, url or "https://www.facebook.com/")
    return p


def look(out_png, url=None, clicks=(), wait=4):
    """Debug helper: open url, click elements by visible text in order, screenshot, list buttons."""
    p = _tab(url)
    time.sleep(wait)
    for c in clicks:
        if c.startswith("role:"):
            _, role, name = c.split(":", 2)
            p.get_by_role(role, name=name).first.click(timeout=8000)
        elif c.startswith("dupload:"):
            p.locator("[role=dialog] input[type=file]").last.set_input_files(c[8:])
        elif c.startswith("upload:"):
            p.locator("input[type=file]").first.set_input_files(c[7:])
        elif c.startswith("nth:"):  # nth:css:index
            _, idx, css = c.split(":", 2)
            p.locator(css).nth(int(idx)).click(timeout=8000)
        elif c.startswith("hover:"):  # menus whose submenus open on hover (Business Suite "Manage post")
            p.get_by_text(c[6:], exact=False).first.hover(timeout=8000)
        elif c.startswith("key:"):
            p.keyboard.press(c[4:])
        elif c.startswith("type:"):
            p.keyboard.type(c[5:])
        elif c.startswith("goto:"):
            p.goto(c[5:], wait_until="domcontentloaded")
        elif c.startswith("css:"):
            p.locator(c[4:]).first.click(timeout=8000)
        else:
            p.get_by_text(c, exact=False).first.click(timeout=8000)
        time.sleep(wait)
    p.bring_to_front()
    try:
        p.screenshot(path=out_png, timeout=10000, animations="disabled")
    except Exception as e:
        print("screenshot", e)
    btns = p.evaluate("""() => [...document.querySelectorAll('[role=button],a[href],[role=menuitem],[role=tab],input,[contenteditable]')]
        .filter(e => e.offsetParent).map(e => (e.getAttribute('aria-label') || e.innerText || e.placeholder || '').trim().slice(0, 50))
        .filter(Boolean)""")
    inputs = p.evaluate("""() => [...document.querySelectorAll('input,[contenteditable=true],[role=textbox],[role=combobox],[role=spinbutton]')]
        .filter(e => e.offsetParent).map(e => [e.tagName, e.type||'', e.getAttribute('role')||'', e.getAttribute('aria-label')||e.placeholder||'', e.value||e.innerText||''].join(' | '))""")
    reels = p.evaluate("""() => [...new Set([...document.querySelectorAll('a[href*="/reel/"]')].map(a => a.href.split('?')[0]))]""")
    main = p.evaluate("""() => { const d = [...document.querySelectorAll('[role=dialog]')].filter(e => e.offsetParent).pop();
        const m = d || document.querySelector('[role=main]') || document.body;
        const btn = [...m.querySelectorAll('[role=button],[role=menuitem],[role=option],[role=radio],[role=checkbox],[role=switch],input,textarea,[contenteditable]')]
          .filter(e => e.offsetParent).map(e => '[' + (e.getAttribute('role') || e.tagName) + '] ' + (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.value || '').trim().slice(0, 60));
        const lb = [...document.querySelectorAll('[role=listbox],ul[role],[role=menu]')].filter(e => e.offsetParent)
          .map(e => e.innerText.slice(0, 1500)).join('\\n~~\\n');
        return (d ? 'DIALOG\\n' : '') + m.innerText.slice(0, 4000) + '\\n--- controls\\n' + btn.join('\\n') + '\\n--- lists\\n' + lb; }""")
    cards = p.evaluate("""() => [...document.querySelectorAll('a[href*="product_offer/"],a[href*="/product/"]')].map(a => a.href + ' | ' +
        ((a.closest('[class*=card],[class*=Card],[class*=item]') || a).innerText || '').replace(/\\s+/g, ' ').slice(0, 260))""")
    return {"url": p.url, "cards": list(dict.fromkeys(cards)), "main": main, "text": p.evaluate("() => document.body.innerText.slice(0, 3000)"), "reels": reels, "inputs": inputs, "buttons": list(dict.fromkeys(btns))[:150]}


CREATE = "https://www.facebook.com/reels/create/?surface=ADDL_PROFILE_PLUS"
LANG_URL = "https://www.facebook.com/settings/?tab=language"


def _ensure_english(p):
    """Every button AutoClip presses is found by its English or Thai text, so any other Facebook UI breaks
    switching profiles and posting halfway. Stop early with a clear fix instead."""
    try:
        lang = (p.evaluate("() => document.documentElement.lang") or "").lower()
    except Exception:
        return
    if lang and not lang.startswith(("en", "th")):
        raise RuntimeError(
            f"Facebook ของบัญชีนี้แสดงเป็นภาษา '{lang}' แต่ SORADADAUTO กดปุ่ม Facebook ได้เฉพาะเมนูภาษาอังกฤษหรือไทย — "
            "เปลี่ยนภาษา Facebook เป็น English (US) ก่อน: หน้าแรก SORADADAUTO → เมนูล็อกอิน → 'ตั้งภาษา Facebook เป็น English' "
            "(หรือ Facebook → การตั้งค่า → ภาษาและภูมิภาค → ภาษาของ Facebook) แล้วสั่งโพสต์ใหม่")


def _any(*names):
    """Exact-match regex for a UI label in any of Facebook's languages (English, Thai)."""
    return re.compile(r"^\s*(" + "|".join(re.escape(n) for n in names) + r")\s*$")


# The same label in English and Thai (Thai seen on a Thai-language page profile, 2026-12-01).
NEXT = _any("Next", "ถัดไป")
CAPTION = _any("Describe your reel...", "อธิบายคลิป Reels ของคุณ...")
ADD_PRODUCT = _any("Add product", "เพิ่มสินค้า")
ADD_AFFILIATE = _any("Add affiliate product", "เพิ่มสินค้าแอฟฟิลิเอต")
SHOP_NOW = _any("Shop now", "เลือกซื้อเลย")
LINK_NAME = _any("Link name (optional)", "ชื่อลิงก์ (ระบุหรือไม่ก็ได้)")
SAVE = _any("Save", "บันทึก")
PRODUCT_ADDED = re.compile(r"Affiliate product added\.|เพิ่มสินค้าแอฟฟิลิเอตแล้ว")
SAFE = re.compile(r"safe to publish|ปลอดภัยที่จะเผยแพร่")
CHECKING = re.compile(r"Checking for copyrighted content|กำลังตรวจ.{0,12}ลิขสิทธิ์")  # check still running
SCHED_OPTIONS = _any("Scheduling options", "ตัวเลือกการกำหนดเวลา")
CREATE_REEL = re.compile(r"Create reel|สร้างคลิป Reels")
AI_LABEL = ("Add AI label", "เพิ่มป้าย AI")
PROFILE_BTN = _any("Account, your profile", "บัญชี โปรไฟล์ของคุณ")
ALL_PROFILES = _any("See all profiles", "ดูโปรไฟล์ทั้งหมด")
COMMISSION = ("Commission eligible", "มีสิทธิ์รับค่าคอมมิชชั่น")


def _leave_ok(p):
    """One dialog handler per tab: say yes to "Leave page?" from a half-made post (we only leave on purpose).
    Without a handler Playwright dismisses it, the navigation is cancelled and goto times out."""
    if getattr(p, "_ac_dialogs", False):
        return
    p.on("dialog", lambda d: d.accept())
    p._ac_dialogs = True


def _same_page(a, b):
    from urllib.parse import urlsplit
    a, b = urlsplit(a), urlsplit(b)
    return a.netloc == b.netloc and a.path.rstrip("/") == b.path.rstrip("/")


def _goto(p, url, tries=3, timeout=60000):
    """goto that survives Facebook redirecting mid-load ("interrupted by another navigation", e.g. home -> /?_ps=1,
    6 Dec 2026 comment failure) and a slow home page while meta.ai renders in the same Chrome (30 s timeouts)."""
    _leave_ok(p)
    for i in range(tries):
        try:
            return p.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as e:
            m = re.search(r'interrupted by another navigation to "([^"]+)"', str(e))
            if m and _same_page(m.group(1), url):  # Facebook only added a query (/?_ps=1): that page is the one we want
                try:
                    p.wait_for_load_state("domcontentloaded", timeout=timeout)
                    return None
                except Exception:
                    pass
            if i == tries - 1:
                raise
            time.sleep(3)


def _vis(p, css):
    return p.locator(css + " >> visible=true").first


def _wait_for(p, fn, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError(f"รอ{what}นานเกินไป")


def post_reel(video, caption, product_link, link_name="", when=None, ai_label=True, dry_run=False,
              shot=None, log=print, pressed=None, page=None, cover=None):
    """Upload one Reel from the Facebook web composer of the logged-in profile, pin the Shopee affiliate
    product (Add product → URL must be the s.shopee.co.th affiliate link; full product URLs are refused),
    optionally schedule it (when = datetime), then press Post/Schedule. dry_run stops just before that."""
    p = _tab()
    _leave_ok(p)  # "leave page?" from an unfinished draft
    if page:
        switch_profile(page, log)
    log("เปิดหน้าสร้าง Reel")
    _goto(p, CREATE)  # a reel page left open can redirect mid-load ("interrupted by another navigation")
    p.bring_to_front()
    if "login" in p.url:
        raise RuntimeError("Facebook หลุดล็อกอิน — กดปุ่มล็อกอิน Facebook ก่อน")
    _ensure_english(p)
    _wait_for(p, lambda: p.locator("input[type=file]").count() > 0, 40, "ช่องอัปโหลดวิดีโอ")
    log("อัปโหลดคลิป")
    p.locator("input[type=file]").first.set_input_files(video)
    nxt = p.get_by_role("button", name=NEXT)
    _wait_for(p, lambda: nxt.first.is_visible() and nxt.first.get_attribute("aria-disabled") != "true", 180,
              "อัปโหลดคลิป")
    time.sleep(2)
    # Two composer layouts exist: profile-style (Next → Next → settings with caption) and the page-style one
    # (caption box already on the edit screen, one Next, separate Schedule button).
    box = p.get_by_role("textbox", name=CAPTION)
    page_style = box.first.is_visible()
    if page_style:
        _type_caption(p, box, caption, log)
        if cover and os.path.exists(cover):
            _set_cover(p, cover, log, ("Choose cover", "เลือกภาพปก"))
            cover = None  # done here, before Next
        nxt.first.click()
        _wait_for(p, lambda: p.get_by_text(ADD_PRODUCT).first.is_visible(), 40, "หน้าตั้งค่า Reel")
    else:
        nxt.first.click()
        time.sleep(3)
        _wait_for(p, lambda: nxt.first.is_visible(), 30, "ปุ่ม Next หน้าแก้ไข")
        nxt.first.click()
        _wait_for(p, lambda: box.first.is_visible(), 40, "หน้าตั้งค่า Reel")
        _type_caption(p, box, caption, log)

    if cover and os.path.exists(cover):
        _set_cover(p, cover, log)

    if product_link:  # drama episodes go up without a cart
        log("ปักตะกร้า Shopee")
        addp = p.get_by_text(ADD_PRODUCT)
        try:  # on some pages the option shows up a little after the caption screen settles
            _wait_for(p, lambda: addp.first.is_visible(), 30, "ปุ่ม Add product")
        except RuntimeError:
            dbg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "fbtest")
            os.makedirs(dbg, exist_ok=True)
            p.screenshot(path=os.path.join(dbg, "noaddproduct.png"))
            open(os.path.join(dbg, "noaddproduct.txt"), "w", encoding="utf-8").write(p.evaluate(
                "() => [...document.querySelectorAll('[role=button],[role=switch],[role=link]')].filter(e => e.offsetParent)"
                ".map(e => (e.getAttribute('aria-label')||e.innerText||'').trim().replace(/\\s+/g,' ').slice(0,60)).filter(Boolean).join('\\n')"))
            raise
        addp.first.click()
        url = p.get_by_role("textbox", name="URL")
        signup = p.get_by_text("Sign up to turn your style into earnings")
        # Since 2026-11-26 Facebook first asks "Add product" (own shop) or "Add affiliate product"
        aff = p.get_by_text(ADD_AFFILIATE)
        try:
            _wait_for(p, lambda: aff.first.is_visible() or url.first.is_visible() or signup.first.is_visible(), 15,
                      "เมนูเพิ่มสินค้า")
            if aff.first.is_visible():
                aff.first.click()
        except RuntimeError:
            pass
        try:
            _wait_for(p, lambda: url.first.is_visible() or signup.first.is_visible(), 20, "ช่องลิงก์สินค้า")
        except RuntimeError:  # Facebook changed the Add product dialog: keep evidence for fixing the selectors
            dbg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "fbtest")
            os.makedirs(dbg, exist_ok=True)
            p.screenshot(path=os.path.join(dbg, "addproduct.png"))
            info = p.evaluate("""() => [...document.querySelectorAll('[role=dialog] input,[role=dialog] [role=textbox],[role=dialog] [role=button],[role=dialog] [role=tab],[role=dialog] [role=radio]')]
                .filter(e => e.offsetParent).map(e => [e.tagName, e.getAttribute('role')||'', e.getAttribute('aria-label')||e.placeholder||'', (e.innerText||'').slice(0,40)].join(' | '))""")
            open(os.path.join(dbg, "addproduct.txt"), "w", encoding="utf-8").write(
                "\n".join(info) + "\n\n" + p.evaluate("() => [...document.querySelectorAll('[role=dialog]')].map(d => d.innerText).join('\\n----\\n')"))
            raise
        if not url.first.is_visible():
            p.keyboard.press("Escape")
            raise RuntimeError("เพจนี้ยังไม่ได้สมัคร Affiliate ของ Facebook — สลับไปเป็นเพจนี้แล้วไปที่ Creator Dashboard → "
                               "Monetisation → Affiliate partnerships → ผูก Shopee ก่อน (ต้องกดยอมรับเงื่อนไขเอง)")
        url.first.click()
        p.keyboard.insert_text(product_link)
        _wait_for(p, lambda: p.get_by_text(SHOP_NOW).first.is_visible(), 30,
                  "Facebook ตรวจลิงก์สินค้า (ลิงก์ต้องเป็น s.shopee.co.th ของคุณ)")
        if link_name:
            p.get_by_role("textbox", name=LINK_NAME).first.click()
            p.keyboard.insert_text(link_name[:60])
        time.sleep(1)
        # the "Add affiliate product" modal isn't always marked role=dialog: take the visible Save button anywhere
        save = p.locator('[aria-label="Save"] >> visible=true').or_(p.locator('[aria-label="บันทึก"] >> visible=true')).or_(
            p.get_by_role("button", name=SAVE)).or_(p.get_by_text(SAVE))
        try:
            _wait_for(p, lambda: any(save.nth(i).is_visible() for i in range(save.count())), 15, "ปุ่มบันทึกสินค้า")
        except RuntimeError:
            dbg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "fbtest")
            p.screenshot(path=os.path.join(dbg, "nosave.png"))
            open(os.path.join(dbg, "nosave.txt"), "w", encoding="utf-8").write(p.evaluate(
                "() => [...document.querySelectorAll('[role=dialog] [role=button],[role=dialog] input,[role=dialog] [role=textbox]')].filter(e => e.offsetParent)"
                ".map(e => (e.getAttribute('aria-label')||e.innerText||e.placeholder||'').trim().replace(/\\s+/g,' ').slice(0,60)).join('\\n')"))
            raise
        next(save.nth(i) for i in range(save.count() - 1, -1, -1) if save.nth(i).is_visible()).click()
        _wait_for(p, lambda: p.get_by_text(PRODUCT_ADDED).first.is_visible(), 20, "บันทึกสินค้า")

    if ai_label and not _ai_label(p, False):
        log("ติดป้าย AI")
        _ai_label(p, True)
        time.sleep(1)
        if not _ai_label(p, False):
            raise RuntimeError("เปิดป้าย AI ไม่ได้")

    if _promote(p, False):  # a paid boost must never ride along with a post
        log("ปิดปุ่มโปรโมทคลิป")
        _promote(p, True)
        time.sleep(1)
        if _promote(p, False):
            raise RuntimeError("ปิดปุ่มโปรโมทคลิปไม่ได้ — ไม่โพสต์เพื่อกันเสียเงินค่าโฆษณา")

    try:
        _wait_for(p, lambda: p.get_by_text(SAFE).first.is_visible(), 900, "Facebook ตรวจคลิป")  # 420 s ran out on some page-6 clips
    except RuntimeError:
        # Some clips sit on "Checking for copyrighted content" for good while Schedule stays usable.
        # A still-running check (no match found) is let through; anything else is kept and raised.
        if p.get_by_text(CHECKING).first.is_visible():
            log("Facebook ยังตรวจลิขสิทธิ์ไม่จบหลัง 15 นาที (ยังไม่เจอปัญหา) — ตั้งเวลาต่อ")
        else:
            try:  # keep what Facebook showed instead, to see why
                p.screenshot(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "fbtest",
                                               "fbcheck_timeout.png"))
            except Exception:
                pass
            raise
    if when:
        log(f"ตั้งเวลา {when:%d/%m %H:%M}")
        opt = p.get_by_text(SCHED_OPTIONS)
        direct = not (opt.count() and opt.first.is_visible())  # page-style: "Schedule for later" books it at once
        if direct:
            _vis(p, '[role=button]:has-text("Schedule")').click()
        else:
            opt.first.click()
        _fill_when(p, when)
        if direct:
            if shot:
                p.screenshot(path=shot)
            if dry_run:
                p.keyboard.press("Escape")
                log("ทดสอบเสร็จ — ไม่ได้กด Schedule for later")
                return {"dry_run": True, "button": "Schedule"}
            if pressed is not None:
                pressed.append("Schedule")  # from here a failure may still have booked it: never auto-retry
            sfl = p.locator('[role=button]:has-text("Schedule for later") >> visible=true')
            done = p.locator('[role=dialog] [role=button]:has-text("Done") >> visible=true').or_(
                p.get_by_role("button", name="Done", exact=True))
            if sfl.count():  # layout A: "Schedule for later" is itself the booking button
                log("กด Schedule for later")
                btn = sfl.first
                btn.click()
                _wait_for(p, lambda: not btn.is_visible(), 120, "Facebook ตั้งเวลา")
                time.sleep(4)
                return {"done": "Schedule", "url": p.url}
            # layout B (newer pages): radio "Schedule for later" + Done, then the bottom button reads "Schedule"
            log("กด Done ในหน้าตั้งเวลา")
            done.first.click()
            time.sleep(2)
            final = p.locator("[role=button] >> visible=true").filter(has_text=re.compile(r"^\s*Schedule( Post)?\s*$")).last
            _wait_for(p, lambda: final.count() > 0, 20, "ปุ่ม Schedule")
            log("กด Schedule")
            final.click()
            _wait_for(p, lambda: not p.get_by_text(CREATE_REEL).first.is_visible(), 120, "Facebook ตั้งเวลา")
            time.sleep(4)
            return {"done": "Schedule", "url": p.url}
        _vis(p, '[role=button]:has-text("Schedule for later")').or_(
            p.locator('[role=dialog] [role=button]:has-text("เสร็จ") >> visible=true')).first.click()
        time.sleep(2)

    final = p.locator("[role=button] >> visible=true").filter(
        has_text=re.compile(r"^\s*(Post|Schedule|Schedule Post|โพสต์|ก(?:ำ|ํา)หนดเวลา)\s*$")).last
    label = final.inner_text().strip()
    if label.endswith("หนดเวลา"):  # Thai "Schedule": posts.run keys on the English names
        label = "Schedule"
    if when and not label.startswith("Schedule"):
        raise RuntimeError("ปุ่มยังเป็น Post ทั้งที่ตั้งเวลาแล้ว — ไม่กดเพื่อกันโพสต์ทันที")
    if shot:
        p.screenshot(path=shot)
    if dry_run:
        log(f"ทดสอบเสร็จ — ไม่ได้กด {label}")
        return {"dry_run": True, "button": label}
    log(f"กด {label}")
    if pressed is not None:
        pressed.append(label)
    final.click()
    _wait_for(p, lambda: not final.is_visible(), 180, "Facebook โพสต์")
    time.sleep(3)
    return {"done": {"โพสต์": "Post"}.get(label, label), "url": p.url}  # posts.run keys the cart check on "Post"


def _type_caption(p, box, caption, log):
    log("ใส่แคปชัน")
    box.first.click()
    for i, line in enumerate(caption.strip().split("\n")):
        if i:
            p.keyboard.press("Shift+Enter")
        if line:
            p.keyboard.insert_text(line)
    time.sleep(1)


def _switch(p, labels, click):
    """State of a settings switch found by its row text (one layout has no aria-label); click=True toggles it."""
    return p.evaluate("""([labels, click]) => {
        const t = [...document.querySelectorAll('span,div')].find(e => e.offsetParent && e.childElementCount === 0
            && labels.includes(e.innerText.trim()));
        let n = t; while (n && !n.querySelector('input[role=switch],input[type=checkbox]')) n = n.parentElement;
        const sw = n && n.querySelector('input[role=switch],input[type=checkbox]');
        if (!sw) return false;
        if (click) sw.click();
        return sw.checked; }""", [list(labels), click])


def _ai_label(p, click):
    return _switch(p, AI_LABEL, click)


def _promote(p, click):
    """The "Promote reel" (paid boost) switch on the settings screen."""
    return _switch(p, ("Promote reel", "โปรโมทคลิป Reels"), click)


def _fill_when(p, when):
    combos = p.locator("input[role=combobox] >> visible=true")
    _wait_for(p, lambda: combos.count() >= 2, 15, "ช่องวันเวลา")
    # the page-wide search box is a combobox too: use the last two (date, time)
    n = combos.count()
    for i, val in ((n - 2, when.strftime("%d %b %Y").lstrip("0")), (n - 1, when.strftime("%H:%M"))):
        combos.nth(i).click()
        p.keyboard.press("Control+A")
        p.keyboard.type(val)
        p.keyboard.press("Enter")
        time.sleep(0.5)
    got = [combos.nth(n - 2).input_value(), combos.nth(n - 1).input_value()]
    if got[1] != when.strftime("%H:%M") or str(when.day) not in got[0]:
        raise RuntimeError(f"ตั้งเวลาไม่ติด: {got}")


def check_cart(caption, tries=3, log=print):
    """Find the newest own Reel whose caption starts like ours and report whether Facebook shows the pinned
    product ("Commission eligible" + product card). The card can appear minutes after posting."""
    first = caption.strip().split("\n")[0][:25]
    p = _tab()
    # /me/reels always opens the main page; profile.php resolves to the profile we're acting as now
    _goto(p, "https://www.facebook.com/profile.php")
    time.sleep(3)
    base = p.url.split("#")[0]
    reels = base + "&sk=reels_tab" if "profile.php" in base else base.split("?")[0].rstrip("/") + "/reels/"
    for n in range(tries):
        _goto(p, reels)
        time.sleep(6)
        links = p.evaluate("""() => [...new Set([...document.querySelectorAll('a[href*="/reel/"]')]
            .map(a => a.href.split('?')[0]).filter(h => /reel.[0-9]+/.test(h)))].slice(0, 4)""")
        for url in links:
            _goto(p, url)
            time.sleep(6)
            t = p.evaluate("() => document.body.innerText")
            if first in t:
                ok = any(c in t for c in COMMISSION)
                if ok or n == tries - 1:
                    return {"url": url, "cart": ok}
                break
        log(f"ยังไม่เห็นตะกร้า รอเช็กใหม่ ({n + 1}/{tries})")
        time.sleep(60)
    return {"url": None, "cart": False}


def comment_link(url, text, page=None, log=print):
    """Comment `text` (the cart link) on our own Reel, as the page. Skips if a comment with the link is already there."""
    if page:
        switch_profile(page, log)
    p = _tab()
    _goto(p, url)
    _ensure_english(p)
    box = None
    for n in range(20):
        time.sleep(1.5)
        cand = p.locator("[role=textbox][aria-label^='Comment as'] >> visible=true").or_(
            p.locator("[role=textbox][aria-label^='แสดงความคิดเห็นในชื่อ'] >> visible=true"))
        if cand.count():
            box = cand.first
            break
        if n in (5, 12):  # the side panel can start collapsed: open it with the reel's comment button
            try:
                p.locator("[role=button][aria-label='Comment'] >> visible=true").or_(
                    p.locator("[role=button][aria-label='แสดงความคิดเห็น'] >> visible=true")).first.click(timeout=3000)
            except Exception:
                pass
    if box is None:
        raise RuntimeError("ไม่เจอช่องคอมเมนต์ในหน้ารีล")
    link = re.search(r"https?://\S+", text)
    body = p.evaluate("() => document.body.innerText")
    if link and link.group(0) in body:
        log("มีคอมเมนต์ลิงก์อยู่แล้ว — ข้าม")
        return "exists"
    box.click()
    time.sleep(0.5)
    p.keyboard.type(text, delay=15)
    time.sleep(1.5)
    p.keyboard.press("Enter")
    for _ in range(20):
        time.sleep(1.5)
        left = box.inner_text().strip() if box.count() else ""
        body = p.evaluate("() => document.body.innerText")
        if not left and (not link or link.group(0) in body):
            log("คอมเมนต์ลิงก์ตะกร้าแล้ว ✓")
            return "ok"
    raise RuntimeError("กดส่งคอมเมนต์แล้วแต่ยังไม่เห็นคอมเมนต์ขึ้น — เช็กในเพจ")


def current_profile(p):
    """Name we're acting as, from the home feed composer "What's on your mind, NAME?"."""
    if p.url.rstrip("/") != "https://www.facebook.com":
        _goto(p, "https://www.facebook.com/")
    for _ in range(15):
        t = p.evaluate("""() => document.body.innerText + '\\n' + [...document.querySelectorAll('[role=button]')]
            .map(e => e.getAttribute('aria-label') || e.innerText || '').join('\\n')""")
        m = re.search(r"What's on your mind, (.+?)\?", t) or re.search(r"คุณคิดอะไรอยู่,? *([^\n?]+)", t) \
            or re.search(r"(?:What's on your mind, |คุณกำลังคิดอะไรอยู่\s*)(.+?)\s*\?", t)
        if m:
            return m.group(1).strip()
        time.sleep(1)
    return ""


def switch_profile(name, log=print):
    """Act as the given page/profile (same Facebook login). Pages under another login need their own Chrome profile."""
    p = _tab()
    _goto(p, "https://www.facebook.com/")
    time.sleep(4)
    if "login" in p.url:
        raise RuntimeError("Facebook หลุดล็อกอิน — กดปุ่มล็อกอิน Facebook ก่อน")
    _ensure_english(p)
    if current_profile(p) == name:
        return
    log(f"สลับไปเพจ {name}")
    p.get_by_role("button", name=PROFILE_BTN).first.click()
    time.sleep(2)
    target = p.locator("[role=dialog] >> visible=true").get_by_text(name, exact=True)
    if not target.count():
        p.get_by_text(ALL_PROFILES).first.click()
        time.sleep(3)
        target = p.locator("[role=dialog] >> visible=true").get_by_text(name, exact=True)
    if not target.count():
        p.keyboard.press("Escape")
        raise RuntimeError(f"ไม่เจอเพจ \"{name}\" ในบัญชี Facebook นี้ — ชื่อต้องตรงกับในเมนูสลับโปรไฟล์")
    target.last.click()
    for _ in range(6):
        time.sleep(5)
        try:
            _goto(p, "https://www.facebook.com/")
            if current_profile(p) == name:
                log(f"ตอนนี้โพสต์ในนาม {name}")
                return
        except Exception:
            pass
    raise RuntimeError(f"สลับไปเพจ {name} ไม่สำเร็จ")


def _set_cover(p, path, log, names=("Choose cover", "Add thumbnail", "Edit", "เลือกภาพปก", "เพิ่มภาพขนาดย่อ", "แก้ไข")):
    """Upload our cover image as the Reel thumbnail (Choose cover / Edit → Upload → Save).
    Best effort: a layout without the option just keeps Facebook's own frame.
    Page-style composers call this on the edit screen with names=("Choose cover",): their settings screen has an
    "Edit" breadcrumb that would jump back to the edit screen and lose the Add product option."""
    for name in names:
        btn = p.locator(f"[role=button][aria-label='{name}'] >> visible=true")
        if not btn.count():
            btn = p.get_by_text(name, exact=True)
        if btn.count() and btn.first.is_visible():
            try:
                btn.first.click(timeout=8000)
            except Exception:
                try:  # an overlay (e.g. the cover badge) can sit on top of the tile
                    btn.first.click(timeout=5000, force=True)
                except Exception as e:
                    log(f"กดปุ่มภาพปกไม่ได้ ({str(e)[:60]}) — ใช้ภาพจากคลิปแทน")
                    return
            break
    else:
        log("ไม่เจอปุ่มเปลี่ยนภาพปก — ใช้ภาพจากคลิปแทน")
        return
    dlg = p.locator("[role=dialog]:has(input[type=file]) >> visible=true").last
    try:
        _wait_for(p, lambda: dlg.count() > 0, 15, "หน้าต่างภาพปก")
        log("ใส่ภาพปก")
        dlg.locator("input[type=file]").last.set_input_files(path)
        time.sleep(4)
        dlg.locator('[role=button]:has-text("Save") >> visible=true').or_(
            dlg.locator('[role=button]:has-text("บันทึก") >> visible=true')).last.click()
        time.sleep(2)
    except Exception as e:
        log(f"ใส่ภาพปกไม่ได้ ({str(e)[:80]}) — ใช้ภาพจากคลิปแทน")
        p.keyboard.press("Escape")


TRASHABLE = re.compile(r"ได้เพิ่มวิดีโอใหม่|ได้เพิ่มรูปภาพ|ได้อัปเดตสถานะ|ได้แชร์|ได้โพสต์|ได้อัพเดต|ได้อัปเดต"
                       r"|added a new video|added a new photo|added \d+ new photos|updated (his|her|their) status|shared|posted")
TO_TRASH = _any("Move to trash", "ย้ายไปที่ถังขยะ", "ย้ายไปถังขยะ")
CONFIRM_TRASH = _any("Move", "Move to trash", "ย้าย", "ย้ายไปที่ถังขยะ", "ย้ายไปถังขยะ", "Confirm", "ยืนยัน")


def trash_old(keep_ids=(), keep_text=(), dry_run=False, limit=2000, log=print, stop=None):
    """Move the acting page's own posts and reels to Facebook's trash (restorable for 30 days) one by one from
    the activity log, skipping anything linked to keep_ids or containing keep_text. Never uses Delete.
    dry_run only opens each menu to confirm the trash option is there, then closes it."""
    p = _tab()
    _goto(p, "https://www.facebook.com/me/allactivity")
    time.sleep(5)
    sel = ("[role=button][aria-label^='ตัวเลือกเพิ่มเติมสำหรับ']:not([data-ac-done]),"
           "[role=button][aria-label^='More options for']:not([data-ac-done])")
    done = kept = skipped = idle = 0
    while done < limit and not (stop and stop.is_set()):
        btns = p.locator(sel + " >> visible=true")
        if not btns.count():
            idle += 1
            if idle > 8:
                break
            # the log loads older items as its last entry scrolls into view (End alone doesn't trigger it)
            p.evaluate("""() => { const b = [...document.querySelectorAll("[role=button][aria-label^='ตัวเลือกเพิ่มเติม'],[role=button][aria-label^='More options']")];
                if (b.length) b[b.length - 1].scrollIntoView({block: 'center'}); window.scrollBy(0, 2000); }""")
            p.mouse.wheel(0, 4000)
            time.sleep(4)
            continue
        idle = 0
        b = btns.first
        info = b.evaluate("""e => { e.dataset.acDone = 1;
            let n = e, links = [];
            for (let k = 0; k < 8 && n; k++) { n = n.parentElement;
                if (n) links = [...n.querySelectorAll('a[href]')].map(a => a.href);
                if (links.some(h => /\\/(reel|videos|posts|photo|permalink|story)/.test(h))) break; }
            return {label: e.getAttribute('aria-label') || '', text: n ? n.innerText : '', links}; }""")
        if not TRASHABLE.search(info["label"]):
            continue  # likes, comments, mentions: not the page's own posts
        blob = info["text"] + " " + " ".join(info["links"])
        if any(k and k in blob for k in list(keep_ids) + list(keep_text)):
            kept += 1
            log("ข้ามคลิปที่ต้องเก็บไว้")
            continue
        what = info["text"].replace("\n", " ")[:70]
        b.scroll_into_view_if_needed(timeout=5000)
        b.click(timeout=8000)
        item = p.get_by_role("menuitem", name=TO_TRASH)
        try:
            _wait_for(p, lambda: item.first.is_visible(), 6, "เมนูย้ายไปถังขยะ")
        except RuntimeError:
            p.keyboard.press("Escape")
            skipped += 1
            log(f"ไม่มีตัวเลือกย้ายไปถังขยะ — ข้าม: {what}")
            continue
        if dry_run:
            p.keyboard.press("Escape")
            done += 1
            log(f"[ทดสอบ] จะย้ายไปถังขยะ: {what}")
            time.sleep(1)
            continue
        item.first.click()
        time.sleep(2)
        ok = p.locator("[role=dialog] >> visible=true").get_by_role("button", name=CONFIRM_TRASH)
        if ok.count():
            ok.last.click()
        _wait_for(p, lambda: not p.locator("[role=dialog] >> visible=true").count(), 30, "Facebook ย้ายไปถังขยะ")
        done += 1
        log(f"ย้ายไปถังขยะแล้ว {done}: {what}")
        time.sleep(8 + (done % 5) * 2)  # go slowly: hundreds of quick removals can get the account rate-limited
    seen = p.locator("[data-ac-done]").count()
    log(f"รายการในบันทึกกิจกรรมที่ไล่ดู {seen} — ท้ายหน้า: " + p.evaluate("() => document.body.innerText.slice(-400)").replace("\n", " | "))
    return {"trashed": 0 if dry_run else done, "would_trash": done if dry_run else 0, "kept": kept, "skipped": skipped,
            "seen": seen}


def feed_trash(url, keep_text=(), dry_run=False, limit=2000, log=print, stop=None):
    """Move the acting page's posts to Facebook's trash one by one from its own timeline (url), using each
    post's "..." menu. Skips posts whose text contains any keep_text. Trash empties itself after 30 days."""
    if stop:
        stop.clear()  # a stop sent to an earlier task must not end this one
    p = _tab()
    _goto(p, url)
    time.sleep(6)
    sel = ("[role=button][aria-label^='การดำเนินการสำหรับโพสต์นี้']:not([data-ac-done]),"
           "[role=button][aria-label^='Actions for this post']:not([data-ac-done])")
    done = kept = skipped = idle = fails = 0
    while done < limit and not (stop and stop.is_set()):
        btns = p.locator(sel + " >> visible=true")
        if not btns.count():
            idle += 1
            if idle > 8:
                break
            p.mouse.wheel(0, 3000)
            time.sleep(4)
            continue
        idle = 0
        b = btns.first
        text = b.evaluate("""e => { e.dataset.acDone = 1; let n = e;
            const sel = "[aria-label^='การดำเนินการสำหรับโพสต์นี้'],[aria-label^='Actions for this post']";
            while (n.parentElement && n.parentElement.querySelectorAll(sel).length === 1) n = n.parentElement;
            return n.innerText || ''; }""")
        if any(k and k in text for k in keep_text):
            kept += 1
            log("ข้ามคลิปที่ต้องเก็บไว้")
            continue
        what = text.replace("\n", " ")[:70]
        try:
            b.scroll_into_view_if_needed(timeout=5000)
            b.click(timeout=8000)
        except Exception:
            p.keyboard.press("Escape")
            skipped += 1
            continue  # post re-rendered or left the page; the next pass picks it up again
        item = p.get_by_role("menuitem", name=re.compile("ย้ายไปที่ถังขยะ|ย้ายไปถังขยะ|Move to trash"))
        try:
            _wait_for(p, lambda: item.first.is_visible(), 6, "เมนูย้ายไปถังขยะ")
        except RuntimeError:
            p.keyboard.press("Escape")
            skipped += 1
            log(f"ไม่มีตัวเลือกย้ายไปถังขยะ — ข้าม: {what}")
            continue
        if dry_run:
            p.keyboard.press("Escape")
            done += 1
            log(f"[ทดสอบ] จะย้ายไปถังขยะ: {what}")
            time.sleep(1)
            continue
        item.first.click()
        time.sleep(2)
        ok = p.locator("[role=dialog] >> visible=true").get_by_role("button", name=CONFIRM_TRASH)
        if ok.count():
            ok.last.click()
        try:
            _wait_for(p, lambda: not p.locator("[role=dialog] >> visible=true").count(), 30, "Facebook ย้ายไปถังขยะ")
        except RuntimeError:
            p.keyboard.press("Escape")
            fails += 1
            log(f"Facebook ไม่ตอบสนอง ({fails}): {what}")
            if fails >= 3:
                break
            time.sleep(30)
            continue
        fails = 0
        done += 1
        log(f"ย้ายไปถังขยะแล้ว {done}: {what}")
        time.sleep(6 + (done % 5) * 2)
    return {"trashed": 0 if dry_run else done, "would_trash": done if dry_run else 0, "kept": kept,
            "skipped": skipped, "stuck": fails}


def reels_delete(page_url, keep_ids=(), dry_run=False, limit=2000, log=print, stop=None):
    """PERMANENTLY delete the acting page's reels one by one: gather reel links from the page's Reels tab,
    open each, "..." → Delete → confirm. Reels whose id is in keep_ids are never opened."""
    if stop:
        stop.clear()
    p = _tab()
    tab = page_url + ("&" if "?" in page_url else "?") + "sk=reels_tab"
    done = fails = rounds = 0
    tried = set()
    while done < limit and not (stop and stop.is_set()) and rounds < 50:
        rounds += 1
        _goto(p, tab)
        time.sleep(5)
        ids = []
        for _ in range(6):
            ids = p.evaluate("""() => [...new Set([...document.querySelectorAll('a[href*="/reel/"]')]
                .map(a => (a.href.match(/\\/reel\\/(\\d+)/) || [])[1]).filter(Boolean))]""")
            p.mouse.wheel(0, 4000)
            time.sleep(2)
        todo = [i for i in ids if i not in keep_ids and i not in tried]
        log(f"คลิป Reels บนหน้าเพจ {len(ids)} — จะลบ {len(todo)}")
        if not todo:
            break
        for rid in todo:
            if done >= limit or (stop and stop.is_set()):
                break
            tried.add(rid)
            _goto(p, f"https://www.facebook.com/reel/{rid}/")
            time.sleep(4)
            if rid not in p.url:
                log(f"เปิดคลิป {rid} ไม่ได้ — ข้าม")
                continue
            try:
                p.locator("[aria-label='ตัวเลือกเพิ่มเติม'],[aria-label='More options'] >> visible=true").first.click(timeout=8000)
                item = p.get_by_role("menuitem", name=_any("ลบ", "Delete"))
                _wait_for(p, lambda: item.first.is_visible(), 6, "เมนูลบ")
            except Exception:
                p.keyboard.press("Escape")
                log(f"ไม่มีเมนูลบ — ข้าม {rid}")
                continue
            if rid not in p.url:  # the viewer moved on to another reel while the menu opened
                p.keyboard.press("Escape")
                continue
            if dry_run:
                p.keyboard.press("Escape")
                done += 1
                log(f"[ทดสอบ] จะลบ {rid}")
                continue
            item.first.click()
            time.sleep(2)
            ok = p.locator("[role=dialog] >> visible=true").get_by_role("button", name=_any("ลบ", "Delete", "ยืนยัน", "Confirm"))
            if ok.count():
                ok.last.click()
            try:
                _wait_for(p, lambda: not p.locator("[role=dialog] >> visible=true").get_by_role(
                    "button", name=_any("ลบ", "Delete", "ยืนยัน", "Confirm")).count(), 30, "Facebook ลบคลิป")
            except RuntimeError:
                p.keyboard.press("Escape")
                fails += 1
                log(f"Facebook ไม่ตอบสนอง ({fails}) {rid}")
                if fails >= 3:
                    return {"deleted": done, "stuck": fails}
                time.sleep(30)
                continue
            fails = 0
            done += 1
            log(f"ลบคลิปถาวรแล้ว {done}: {rid}")
            time.sleep(6 + (done % 5) * 2)
    return {"deleted": 0 if dry_run else done, "would_delete": done if dry_run else 0, "stuck": fails}


LIBRARY = ("https://www.facebook.com/professional_dashboard/content/content_library/?date_range=LIFETIME"
           "&filter=PUBLISHED&placement_type=ALL&post_type=ALL_CONTENT&sort_by=DATE&sorting_method=METRICS_DESCENDING")


def _library_rows(p):
    """Content library rows: [{i, text}] for each row checkbox (text = the row's preview + "status • date" line)."""
    return p.evaluate("""() => [...document.querySelectorAll("input[aria-label='เลือกโพสต์'],input[aria-label='Select post']")]
        .map((c, i) => { let n = c;
            // the row = the nearest ancestor that also holds the row's own "..." actions button
            for (let k = 0; k < 14 && n; k++) { n = n.parentElement;
                if (n && n.querySelector("[aria-label='การดำเนินการสำหรับโพสต์นี้'],[aria-label='Actions for this post']")) break; }
            return {i, text: n ? n.innerText.slice(0, 5000) : '', checked: c.checked}; })""")


def delete_old(keep_text=(), dry_run=False, batch=50, log=print, stop=None):
    """PERMANENTLY delete the acting page's own published posts/reels from the Business dashboard content library,
    50 at a time, keeping rows that contain any keep_text. Only rows whose line reads "เผยแพร่แล้ว •"/"Published •"
    (the page's own timeline) are picked; posts the page made in groups are left alone."""
    p = _tab()
    total = rounds = idle = 0
    while not (stop and stop.is_set()):
        _goto(p, LIBRARY)
        time.sleep(8)
        pick, kept, others = [], 0, 0
        same = 0
        for _ in range(60):  # the table renders only the rows in view: scroll it until page posts show up
            rows = _library_rows(p)
            pick, kept, others = [], 0, 0
            for r in rows:
                t = r["text"]
                if any(k and k in t for k in keep_text):
                    kept += 1
                elif re.search(r"(เผยแพร่แล้ว|Published)\s*•", t):
                    pick.append(r)
                else:
                    others += 1
            if pick:
                break
            sig = [r["text"][:60] for r in rows]
            last = p.locator("input[aria-label='เลือกโพสต์'],input[aria-label='Select post']").last
            try:
                box = last.bounding_box()
                p.mouse.move(box["x"] + 300, box["y"])  # wheel over the table, not the page
            except Exception:
                pass
            p.mouse.wheel(0, 1200)
            time.sleep(3)
            if [r["text"][:60] for r in _library_rows(p)] == sig:
                same += 1
                if same >= 3:
                    break  # bottom of the table
            else:
                same = 0
        pick = pick[:batch]
        log(f"โหลดได้ {len(rows)} แถว: โพสต์ของเพจ {len(pick)}, เก็บไว้ {kept}, อื่นๆ {others}")
        if not pick:
            log(f"ไม่เหลือโพสต์ของเพจให้ลบแล้ว (เก็บไว้ {kept}, โพสต์ในกลุ่ม/อื่นๆ {others})")
            break
        if dry_run:
            log(f"[ทดสอบ] รอบแรกจะลบ {len(pick)} โพสต์ (เก็บไว้ {kept}, ข้ามโพสต์ในกลุ่ม/อื่นๆ {others})")
            picked = {r["i"] for r in pick}
            for r in rows:
                if r["i"] not in picked:
                    log("  (ไม่ลบ) " + r["text"].replace("\n", " ")[:110])
            for r in pick[:8]:
                log("  - " + r["text"].replace("\n", " ")[:90])
            break
        boxes = p.locator("input[aria-label='เลือกโพสต์'],input[aria-label='Select post']")
        for r in pick:
            boxes.nth(r["i"]).check(timeout=8000)
            time.sleep(0.3)
        rows = _library_rows(p)
        bad = [r for r in rows if r["checked"] and (any(k and k in r["text"] for k in keep_text)
                                                     or not re.search(r"(เผยแพร่แล้ว|Published)\s*•", r["text"]))]
        got = sum(r["checked"] for r in rows)
        if bad or got != len(pick):
            raise RuntimeError(f"เลือกโพสต์ไม่ตรง (เลือก {got}, ตั้งใจ {len(pick)}, ผิด {len(bad)}) — หยุดก่อนลบ")
        # the toolbar's "..." (first one on the page) holds the bulk "Delete post" action
        p.locator("[aria-label='การดำเนินการสำหรับโพสต์นี้'],[aria-label='Actions for this post']").first.click(timeout=8000)
        p.get_by_role("menuitem", name=_any("ลบโพสต์", "Delete post", "Delete posts")).first.click(timeout=8000)
        dlg = p.locator("[role=dialog] >> visible=true").last
        _wait_for(p, lambda: dlg.count() > 0, 10, "กล่องยืนยันการลบ")
        dlg.get_by_role("button", name=_any("ยืนยัน", "Confirm", "ลบ", "Delete")).last.click(timeout=8000)
        _wait_for(p, lambda: not p.locator("[role=dialog] >> visible=true").count(), 60, "Facebook ลบโพสต์")
        total += len(pick)
        rounds += 1
        log(f"ลบถาวรแล้ว {total} โพสต์ (รอบที่ {rounds})")
        time.sleep(20)  # pause between batches so Facebook doesn't throttle the account
    return {"deleted": total, "rounds": rounds, "dry_run": dry_run}


PUBLISHED = "https://business.facebook.com/latest/posts/published_posts"


def page_stats(name, log=print, pages=40):
    """Read the Business Suite "Published" table for one page: caption, date, views, viewers, follows,
    interactions per post. Scrolls the table's own container until no new rows come (older posts load
    as it scrolls); before, only the first ~9 rows were read. No export/download."""
    switch_profile(name, log)
    p = _tab(PUBLISHED)
    time.sleep(8)
    for label in ("Dismiss", "Close"):
        try:
            for b in p.get_by_role("button", name=label).all()[:4]:
                if b.is_visible():
                    b.click(timeout=2000)
        except Exception:
            pass
    rows, seen, idle = [], set(), 0
    for _ in range(pages):
        before = len(rows)
        got = p.evaluate(r"""() => {
            const out = [];
            for (const r of document.querySelectorAll('[role=row], tr')) {
                const t = r.innerText.trim();
                if (!t || !/\b(Reel|Text|Photo|Video)\b/.test(t)) continue;
                out.push(t.split('\n').map(s => s.trim()).filter(Boolean));
            }
            return out;
        }""")
        for cells in got:
            key = "|".join(cells[:3])
            if key not in seen:
                seen.add(key)
                rows.append(cells)
        idle = idle + 1 if len(rows) == before else 0
        if idle >= 3:
            break
        # the table scrolls inside its own container: scroll that container (the nearest scrollable parent
        # of the last row) to its end, and wheel over the last row too, so older posts load
        box = p.evaluate(r"""() => {
            const r = [...document.querySelectorAll('[role=row], tr')], last = r[r.length - 1];
            if (!last) { window.scrollTo(0, document.body.scrollHeight); return null; }
            last.scrollIntoView({block: 'end'});
            for (let el = last.parentElement; el && el !== document.body; el = el.parentElement) {
                const s = getComputedStyle(el);
                if (/(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 5) { el.scrollTop = el.scrollHeight; break; }
            }
            const b = last.getBoundingClientRect();
            return {x: b.left + b.width / 2, y: Math.max(5, Math.min(b.top + b.height / 2, innerHeight - 5))};
        }""")
        if box:
            p.mouse.move(box["x"], box["y"])
        p.mouse.wheel(0, 3000)
        for t in ("See more", "Load more", "Show more", "ดูเพิ่มเติม", "โหลดเพิ่มเติม", "แสดงเพิ่มเติม"):  # en / th UI
            try:
                b = p.get_by_role("button", name=t)
                if b.count() and b.first.is_visible():
                    b.first.click(timeout=2000)
            except Exception:
                pass
        time.sleep(4)
    log(f"{name}: อ่านสถิติ {len(rows)} โพสต์")
    return rows
