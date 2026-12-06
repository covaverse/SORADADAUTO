# Google AI Studio "Generate speech" on the web, driven in AutoClip's Chrome (the user's own Google login).
# Fallback for pipeline.google_tts when the Gemini API free quota is used up: the web page has its own quota.
import base64, os, re, time

import meta

URL = "https://aistudio.google.com/generate-speech"
DBG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs", "fbtest")


def _tab():
    ctx = meta._context()
    for p in ctx.pages:
        if "aistudio.google.com" in p.url:
            return p
    return ctx.new_page()


def _dump(p, name):
    os.makedirs(DBG, exist_ok=True)
    try:
        p.screenshot(path=os.path.join(DBG, f"ai_{name}.png"))
    except Exception:
        pass
    try:
        info = _controls(p)
    except Exception:  # page still navigating (AI Studio redirects after load): a debug dump must not fail the voice
        return
    open(os.path.join(DBG, f"ai_{name}.txt"), "w", encoding="utf-8").write("\n".join(info))


def _controls(p):
    return p.evaluate("""() => [...document.querySelectorAll('button,[role=button],[role=option],[role=menuitem],[contenteditable],textarea,input,audio')]
        .filter(e => e.offsetParent || e.tagName === 'AUDIO').map(e => [e.tagName, e.getAttribute('role')||'', e.getAttribute('aria-label')||'',
        (e.innerText||e.value||'').trim().replace(/\\s+/g,' ').slice(0,50), e.getAttribute('contenteditable')||''].join(' | '))""")


def _wait(fn, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError(f"AI Studio: รอ{what}นานเกินไป")


def tts(text, voice, out_wav, style="", log=print):
    """Speak `text` with prebuilt voice `voice` (e.g. "Puck") and save a wav to out_wav. Raises on failure
    (a screenshot + control list of the failing screen goes to jobs/fbtest/ai_fail.*)."""
    p = _tab()
    for attempt in range(2):
        try:
            return _tts(p, text, voice, out_wav, style, log)
        except Exception as e:
            _dump(p, "fail")
            # "Execution context was destroyed": the page navigated under us (5 Dec 2026) - start over once
            if attempt or "context was destroyed" not in str(e):
                raise
            log("AI Studio: หน้าเว็บโหลดใหม่กลางทาง ลองอีกครั้ง")
            time.sleep(5)


def _tts(p, text, voice, out_wav, style, log):
    p.bring_to_front()
    p.goto(URL, wait_until="domcontentloaded")
    if "accounts.google.com" in p.url:
        raise RuntimeError("AI Studio ยังไม่ได้ล็อกอิน Google — กดล็อกอิน Google ใน SORADADAUTO ก่อน")
    _wait(lambda: p.get_by_text("Create new dialog").first.is_visible(), 40, "หน้า Generate speech")
    p.get_by_text("Create new dialog").first.click()
    box = p.locator("textarea[aria-label='Speech block text'] >> visible=true")
    _wait(lambda: box.count() > 0, 20, "ช่องใส่บท")
    _dump(p, "1_open")

    # voice: the speaker chip opens a list of prebuilt voices
    chip = p.locator("button:has-text('Speaker 1') >> visible=true").first
    if voice and voice.lower() not in (chip.inner_text() or "").lower():
        chip.click()
        time.sleep(1.5)
        _dump(p, "2_voices")
        search = p.locator("input[aria-label='Search voices'] >> visible=true")
        _wait(lambda: search.count() > 0, 10, "ช่องค้นหาเสียง")
        search.first.fill(voice)
        opt = p.locator(f"button[aria-label='{voice}'] >> visible=true")
        _wait(lambda: opt.count() > 0, 15, f"เสียง {voice} ในรายการ")
        opt.first.click()
        time.sleep(1.5)
        close = p.locator("button[aria-label='Close panel'] >> visible=true")
        if close.count():
            close.first.click()
            time.sleep(1)
        if voice.lower() not in (chip.inner_text() or "").lower():
            raise RuntimeError(f"AI Studio: เลือกเสียง {voice} ไม่ได้")
    log(f"AI Studio: เสียง {voice}")

    prompt = (f"{style.strip()}\n" if style.strip() else "") + text
    box.first.fill(prompt)
    time.sleep(1)
    _dump(p, "3_text")
    p.locator("button:has-text('Run') >> visible=true").last.click()
    log("AI Studio: กด Run แล้ว รอเสียง")
    audio = p.locator("audio")
    _wait(lambda: audio.count() > 0 and (audio.last.get_attribute("src") or ""), 240, "ไฟล์เสียง")
    # The page now streams: the player and Download appear while the voice is still being made (a "Stop" button
    # shows), and downloading then saved an empty file (5 Dec 2026). Wait for the run to finish first.
    stop = p.locator("button:has-text('Stop') >> visible=true")
    _wait(lambda: stop.count() == 0, 300, "เสียงเจนเสร็จ")
    time.sleep(2)
    _dump(p, "4_done")
    dl_btn = p.locator("[role=button][aria-label='Download'] >> visible=true")
    _wait(lambda: dl_btn.count() > 0, 30, "ปุ่ม Download")
    os.makedirs(os.path.dirname(out_wav) or ".", exist_ok=True)
    tmp = out_wav + ".src"
    for attempt in range(4):
        with p.expect_download(timeout=60000) as dl:
            dl_btn.last.click()
        dl.value.save_as(tmp)
        if os.path.getsize(tmp) > 2000:
            break
        time.sleep(5)  # still empty: the file isn't ready yet
    else:
        raise RuntimeError("AI Studio: ไฟล์เสียงที่ดาวน์โหลดว่างเปล่า")
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-ac", "1", "-ar", "24000", out_wav], check=True)
    os.remove(tmp)
    log("AI Studio: ได้ไฟล์เสียงแล้ว")
    return out_wav
