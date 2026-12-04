# AutoClip — handoff (2026-11-23)

Personal tool: Shopee product → meta.ai script + footage → Thai voice → 9:16 clip + cover → Facebook Reel with pinned Shopee cart.
Runs locally: `python app.py` / `start.bat` (or preview launch config "autoclip") → http://127.0.0.1:5177.
Keep the server running from `start.bat`, its own window. The Claude desktop app stops preview servers when a turn ends, which stalls the comment ticker. On 26 Nov comments ran hours late because of this.
New machine: run `setup.bat`. It installs requirements.txt and checks for ffmpeg, Chrome and GEMINI_API_KEY. Then log in to meta.ai, Shopee and Facebook again from the UI; the Chrome profile is not synced. Never run AutoClip on two machines at once, because catalog.db syncs through OneDrive.
One Chrome profile (`%LOCALAPPDATA%\autoclip\meta-profile`, DevTools port 9333) holds the meta.ai, Shopee and Facebook logins.
Never attach a second Playwright client to port 9333 while the server runs. Tasks run one at a time on a single worker.

## Skill + command line (2026-11-30)
- Claude Code skill `autoclip` (source `tools/skill/SKILL.md`, installed to `%USERPROFILE%\.claude\skillsutoclip` by `setup.bat`) holds the routine.
- `tools/ac.py` runs the whole flow through the server: `status`, `make <preset> <links>`, `check <batch>`, `relabel <batch> <idx> "old=new"`, `schedule <page_id> <batch>[:idx]`, `look <url> [clicks]`.
- Style presets in `tools/presets.json`: hands_male, hands, presenter_me (model 6), bow (model 11), bow_modest (underwear held up).
- Pages: 1 พ่อแมวส้มโซระ, 6 พ่อริวิวหาค่านม, 7 โบว์ป้ายยา (created 2026-11-29, Affiliate works).

## Pipeline (files)
| Stage | Card | Code | Data |
|---|---|---|---|
| Catalog: import links/CSV/search, harvest each product once | 🗂 | `catalog.py`, `shopee.py` | `catalog.db` (products), `catalog/<shop>_<item>/` |
| Clip: script → verify → 3 meta.ai shots → voice → cut → cover | 📦 / 🗂 "ทำคลิปจากที่ติ๊ก" | `auto.py`, `meta.py`, `pipeline.py`, `cover.py` | `jobs/<job>/`, `batches/<id>/` (mp4, txt, `_cover.jpg`, manifest.csv) |
| Post Reels (switch page → upload → caption → cover → Add product → AI label → schedule/post → cart check) | 📤 | `fb.py`, `posts.py` | `posts` table in catalog.db |
| Models (นายแบบ/นางแบบ) + pages | 👥 | `library.py` | `models`, `pages` tables; `models/<id>.jpg` |

## Settings that matter
- **Voice**
  - Default is `meta` (user's choice, 2026-11-23). Google/ElevenLabs stay as options. Where meta can't be used (single clips, missing shots), it narrates with the model voice or `google:Puck`.
  - `google:Puck` is male; Gemini's free tier runs out after a few clips a day.
  - `meta` = the presenter speaks Thai inside the meta.ai shots. This uses `pipeline.split_for_shots` + `render_meta`, and the script is capped at about 20 s.
  - ElevenLabs is blocked: the subscription invoice failed (401 payment_issue).
  - When the Gemini API returns its quota error, `pipeline.google_tts` speaks the same script through the AI Studio web page instead. This is `aistudio.py`, using the user's Google login in AutoClip's Chrome; that login is done with the `login` task, site `google`.
    - Only the script text is sent: the page reads whatever is in the box aloud.
    - Debug dumps go to `jobs/fbtest/ai_*`.
    - Tested 2026-11-26 with voice Puck through the `tts_fallback_test` task.
- **Web UI (2026-12-04 redesign):** `index.html` is one page with a Business-Suite-style sidebar and hash routes: `#/home` (KPI tiles, views chart, today's reels with link-comment state, held clips, login ticks, activity), `#/stock`, `#/make`, `#/queue` (week planner), `#/library` (`/clips` redirects here; `#/library/held` = clips on hold), `#/drama`, `#/stats`, `#/settings`. The older forms live unchanged under the "ขั้นสูง" sections. Read-only data comes from `dash.py` (`/api/dashboard`, `/api/planner`, `/api/logins`). Login ticks read the cookie backup (`meta.COOKIE_BACKUP`, written by the `cookies` task) for cookie names and expiry only. Held clips come from `catalog/clip_notes.json` when the clip checker writes one; the queue page's schedule button sends `idxs` (the batch's unbooked clips that are not on hold) to `/api/stock/schedule`, which then books only those; without `idxs` the endpoint still books every unbooked clip of the batch.
- **Edit style:** `motion=True` gives the hype slide-in labels, now styled like the cover (white Kanit Black, black outline, yellow numbers). The user prefers this one. `motion="anime"` is still selectable, but the user disliked it.
- **Model:** model 6 "นายแบบ (หน้าจริง)" uses the user's own selfie, face=1, voice Puck.
- **Product lock:** the script prompt asks meta.ai for a LOOK block (one English sentence describing the product photo). It is saved to `catalog/<id>/product_lock.txt` (hand-editable, wins on reuse) and appended to every shot prompt.
- **Adding products:** the user sends s.shopee.co.th links. Automated Shopee search hits a CAPTCHA every time, so don't use it.
- **Shot rule:** shot 1 (the problem shot) is used only up to "พอเลย!"; product lines use shots 2–3 only.
- **Retry:** a retry after a voice/edit failure reuses `script.json` and the existing meta shots.

## Facebook facts
- Page "พ่อแมวส้มโซระ" has Shopee connected under Affiliate partnerships.
- Add product accepts only `s.shopee.co.th` affiliate links.
- There are two composer layouts:
  - Profile-style: Next → Next, with "Scheduling options".
  - Page-style: caption on the first screen, one Next, and a separate Schedule button. Its "Schedule for later" books the post immediately.
- **Cart-link comment.** `fb.comment_link` comments "<link_name> 👉 <affiliate>" as the page.
  - Immediate posts get the comment right after the cart check.
  - Scheduled posts are picked up by `app.comment_ticker`, which runs every 10 min while the server is up, through `posts.comment_due`.
  - State is kept in `posts.commented`. Reels posted before this feature (ids 2, 3, 5) are marked `skip`.
  - Tested on reel id 6.
- Since 2026-11-26, Facebook's Add product dialog first asks "Add product" (own shop) or "Add affiliate product". fb.post_reel clicks the affiliate one. If the URL box is ever missing again, it saves a screenshot and the dialog text to `jobs/fbtest/addproduct.png` and `addproduct.txt`.
- **Composer layout B (new page พ่อริวิวหาค่านม, page id 6, presenter model 6).** It was verified 2026-11-26.
  - The caption goes on the edit screen. "Add product" appears only after Next.
  - The settings screen has an "Edit" breadcrumb, so the cover is set before Next. Uploading the cover still fails on this page and it falls back to a frame.
  - The affiliate modal isn't role=dialog.
  - Scheduling: Schedule → radio "Schedule for later" + date/time → Done → bottom button "Schedule Post".
- Page "บ้านสวยด้วยมือเรา" (id 5) was created under another Facebook account, so the main Facebook login can't post to it.
- Clips close with "กดตะกร้าล่างคลิป หรือในคอมเมนต์" (never "ตะกร้าเหลือง"). `rule_fix` rewrites the old wording.
- The cart can show up minutes to hours after posting; don't repost too early.
- Other pages (e.g. เงินก้อนสุดท้าย) must join Affiliate first. The user has to do this, because it means accepting terms.

## State now
- **Batch 20261122-203634 (10 household clips):** all posted or scheduled on พ่อแมวส้มโซระ.
  - Watsuno, HOMESTIC, Hrold, magnetic rack and pull-out basket were scheduled for 23 Nov.
  - Moon lamp and oil pot were scheduled for 24 Nov 10:00 / 12:45.
- **Batch 20261123-031359 (garden: firefly lights, MODI, wisteria):** done with covers, **not posted**.
  - Previews were sent to the user.
- **Not done / known issues**
  - Hype labels still break Thai words mid-word when long (e.g. "กดตะก/ร้าเหลือง"). `_wrap(lab, 11)` in `label_events` needs the same shrink-to-one-line fix as `_anime_labels`.
  - The cover headline can split a word ("แก้ยัง/ไงดี").
  - Clips were checked from frames and Whisper transcripts only, not by listening.
  - Posting to a second page and the page-style schedule path have only been dry-run or partly tested.

## Debug helpers
- Task `fblook` (`{"kind":"fblook","url":..., "clicks":[...]}`) screenshots the Facebook tab to `jobs/fbtest/fb.png` and lists buttons/inputs.
- Task `fbswitch` (`{"name": page}`) switches the profile.
- Gotcha: writing Python that contains ASS tags (`\f`, `\t`, `\a`, `\b`) through bash heredocs eats the backslashes. Write snippets with a file-writing tool and splice them in.
