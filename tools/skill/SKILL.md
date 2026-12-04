---
name: autoclip
description: Make and post the user's Shopee affiliate clips with AutoClip (meta.ai footage + Thai voice → 9:16 Reel with pinned Shopee cart → scheduled on Facebook → automatic link comment). Use for any request like "ทำคลิปเพิ่ม", "ทำคลิปน้องโบว์/พ่อแมวส้มโซระ/พ่อริวิว", "หาสินค้ามาทำคลิป", "ตั้งเวลาโพสต์", "คลิปลงถึงวันไหน", "แก้ป้ายข้อความ", "ทำปก/รูปเพจ", or when the user sends s.shopee.co.th links, even if AutoClip isn't named.
---

# AutoClip

The app lives in the `autoclip` folder (on the original machine `OneDrive\เดสก์ท็อป\1-toptreader\autoclip`). Read `autoclip/HANDOFF.md` once per session for details; this skill is the working routine.

## Before anything
- The server must be running from `start.bat` (its own window, port 5177). Check with `python -X utf8 tools/ac.py status`. If it says the server doesn't answer, ask the user to open `start.bat`. Never start it as a preview server (the desktop app kills those at turn end, and the comment ticker stops).
- Never attach a second Playwright/CDP client to Chrome port 9333. Everything browser-side goes through the server (`tools/ac.py` does).
- Reply to the user in Thai.
- After editing pipeline.py/auto.py/fb.py, restart the server (kill python running app.py, then start.bat) when the worker is idle: the server keeps the old code until restarted, so its clips miss the fix (e.g. labels landed on faces).

## Pages and styles

| Page (page_id) | Who is on camera | Preset |
|---|---|---|
| พ่อแมวส้มโซระ (1) | hands only, male narrator (google:Puck), jokes, DIY home | `hands_male` (or `hands`) |
| พ่อริวิวหาค่านม (6) | the user's own face (model 6), speaks Thai in the shots | `presenter_me` |
| โบว์ป้ายยา (7) | น้องโบว์ (model 11, AI woman, cream lace bows, white SORADAD tee) | `bow` |
| โบว์ป้ายยา, underwear | น้องโบว์ holding the item over her T-shirt | `bow_modest` |

The deck-tile reel on พ่อแมวส้มโซระ made the first sale: cheap DIY home makeover items, hands-only, narrated, funny, ~30 s.

## The routine (one product batch)
1. **Products.** Prefer links the user sends (`s.shopee.co.th/...`). When asked to find products, use WebSearch with `allowed_domains: ["shopee.co.th"]` and keep only `shopee.co.th/product/<shop>/<item>` or `...-i.<shop>.<item>` links; skip `sv.shopee.co.th` video links. Old links are often dead ("ดึงไม่ได้"); pick a spare. Don't repeat products already in the catalog. No prices in clips.
2. **Make:** `python -X utf8 tools/ac.py make <preset> <link> <link> ...` (run in the background; ~20 min per clip). It imports, harvests (waits out a Shopee CAPTCHA, retrying every 6 min, ask the user to clear it in AutoClip's Chrome), then makes the batch and prints the batch id.
3. **Check:** `python -X utf8 tools/ac.py check <batch>` then Read each frame strip. Look for:
   - labels cut mid-word (`\N` inside a word), numbers spelled as Thai words, `★ 4.9 / 18 รีวิว` with few reviews
   - claims of personal use on the presenter pages ("ใช้จริง", "ลองแล้ว", "ตัดจริง") → remake (reset the item and `POST /api/batch/<id>/start`), "รีวิว… คนใช้จริงชอบ" about reviewers is fine
   - wrong product colour/model, English leaking into speech, anything sexual (underwear must be held, never worn)
   - Google voice (hands presets) may read its English directive aloud ("Read only the Thai script…"); pipeline.google_tts now detects and redoes it, but still listen to the first seconds
   - Whisper sometimes invents a "สวัสดีครับ" at the end; recheck the last seconds with VAD before acting
4. **Fix labels:** `python -X utf8 tools/ac.py relabel <batch> <idx> "old label=new label" "★*=ใส่สบายทั้งวัน"` (a trailing `*` matches by prefix). Keep labels ≤ ~12 Thai characters. Labels move off faces automatically (YuNet, `face_yunet.onnx`).
5. **Schedule:** `python -X utf8 tools/ac.py schedule <page_id> <batch> [<batch>:<idx> ...]` → fills the page's next empty slots at 08:30, 12:00, 15:30, 19:00 and 21:30 (five a day, stock.TIMES; gaps before the last booking first), then books them on Facebook (cart + AI label + cover). Link comments post automatically when each reel goes live (comment ticker, every 10 min while the server runs).
6. Report in Thai: what was made, what you fixed, the schedule table, anything the user must do.

**Stock flow (home page, stock.py, 2026-12-01).** The user can also do this from the home page: 1) paste links → "เพิ่มเข้าสต็อก" (`POST /api/stock/add`, harvests in the background), 2) pick a style (STYLES in stock.py map preset → page) and N, or tick products → `POST /api/stock/make`, 3) "ตั้งเวลา" on a finished batch → `POST /api/stock/schedule` (same slot logic as `ac.py schedule`; the page sends `idxs` so clips on hold in `catalog/clip_notes.json` are skipped). Stock = catalog products with status "ดึงแล้ว"; oldest first. The live activity panel (bottom right, `/api/activity`) shows every step with clip name; the CLI's messages go there too.

**Installed copies (installer/, 2026-12-04).** `SORADADAUTO-Setup.exe` (installer/SORADADAUTO.cs, built by installer/build.ps1 with Windows' own csc; no tools to download) installs into `%LOCALAPPDATA%\SORADADAUTO` (python\ embeddable, ffmpeg\, app\ = code + data, update\, logs\server.log, agent.ini) and runs as a tray agent that keeps app.py alive (env AC_AGENT=1, AC_PORT), opens the UI as an Edge app window, and installs new GitHub releases when `/api/activity` is idle, rolling back if the new version does not answer within 2 min (`updatead.txt` remembers it). Publish a release with `python -X utf8 tools/release.py` from a clean main. The user's own main machine still runs the git checkout with start.bat.

**Move stock to another computer (stockio.py, 2026-12-03).** Home page → "⇄ ย้ายสต็อกไปเครื่องอื่น", or `GET /api/stock/export.zip?links=keep|clear&used=0|1&video=0|1` and `POST /api/stock/import` (form field `file`). The zip holds products only (no posts, pages, models, logins). `links=clear` drops the affiliate links; make_clip then builds new ones from the Shopee Affiliate login on the other computer. Never copy catalog.db to a second running machine: it carries the post queue, so link comments and posts would repeat.

**Story angles (2026-12-02).** One product can make several different clips: `POST /api/stock/make {"style", "ids", "angles": 3}` (or a list such as `["story","top3"]`) gives each product one clip per angle in `meta.FAST_PLANS`: `problem` (เคยเป็นไหม… พอเลย!), `story` (a daily-life mini story), `top3` (3 เหตุผลที่…). Products already posted (status ทำคลิปแล้ว/โพสต์แล้ว) can be reused this way. `stock.schedule` keeps the same product on one page at least 2 days apart (`SAME_GAP`). Home page step 2 has the "สินค้าละ 3 แบบเล่า" checkbox.

**Speed and other machines (2026-12-02).** `pipeline.load_whisper()` runs Whisper on an NVIDIA GPU when there is one (about 6x faster than CPU here) and picks large-v3 / medium / small by RAM; `pipeline.venc()` uses libx264 on CPUs with more than 8 threads, otherwise the first hardware encoder that works (NVENC, QSV, AMF). Overrides: `AC_WHISPER`, `AC_WHISPER_DEVICE`, `AC_ENCODER`. The server log prints `[speed] ...` with the choice. For weak machines, prefer LAN mode (`lan.py`): the header button "📱 ใช้จากเครื่องอื่น" sets a password and serves the page to other devices on the same Wi-Fi; settings live in `%LOCALAPPDATA%\autoclip\lan.json` (never in the repo). The user must allow Python in the Windows Firewall prompt themselves.

## Hard rules
- Confirm before posting unless the user asked to post/schedule. Never delete Facebook posts yourself (the permission system blocks it): open the menu with `tools/ac.py look`, then ask the user to press the final Delete.
- Never accept terms (Affiliate, Facebook), solve CAPTCHAs, or create accounts/pages; the user does those.
- meta.ai refuses anyone shown only in underwear, so use `bow_modest`.
- Keep the user's email, API keys, `ref.wav`, `my-video/`, `story2/` private.
- On a new page, the Shopee cart can take ~2 days to show "Commission eligible"; don't repost.

## Other jobs
- **Page images (profile/cover):** Codex CLI image generation with the model photo attached, Thai text included (check spelling). Example in `autoclip/page-assets/make_bow.py` and `page-assets/bow/`.
- **Clip library page:** `cliplib.py` lists every clip with its post/cart/comment state; the local page is `http://127.0.0.1:5177/#/library` (`/clips` redirects there).
- **Debugging Facebook:** `python -X utf8 tools/ac.py look <url> [clicks]` (clicks: text, `role:button:Name`, `css:...`, `nth:N:css`, `hover:Text`, `key:Escape`), screenshot at `jobs/fbtest/fb.png`. Business Suite scheduled list: `https://business.facebook.com/latest/posts/scheduled_posts`.

## Results and reliability (2026-11-30)
- `/clips` shows reel views per clip (Business Suite "Published" table, `fb.page_stats` → `stats.save_fb`) and Shopee Affiliate clicks/orders/commission (`shopee.report_text` → `stats.save_shopee`). Refresh: button on the สถิติ page (`/#/stats`) or `POST /api/stats/refresh`; the server also refreshes every 6 h when idle.
- Shopee clicks carry no Sub_id, so clicks can't be tied to a clip; orders are matched to a clip only when the bought item is that clip's product.
- `tools/watchdog.ps1` (installed in the Windows Startup folder by `tools/install_watchdog.ps1`) restarts the server within ~2 min and shows a Windows alert when link comments are more than 1 h behind (`tools/ac.py backlog`).
- Link comments outrank other tasks, and a long batch posts due comments between products (`auto.BETWEEN`).
