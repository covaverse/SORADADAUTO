# Batch mode: a list of Shopee links (or the Affiliate bulk-link CSV) -> one finished clip per product.
# Runs on the app's clip lane; the voice/edit half of each clip runs on the edit lane (EDIT below), so meta.ai starts
# the next product while the last one is being edited. State lives in batches/<id>/batch.json so a stopped or
# crashed batch resumes where it left off; finished clips + captions + manifest.csv land in that folder.
import concurrent.futures, csv, io, json, os, random, re, shutil, threading, time

import meta, pipeline, shopee

HERE = os.path.dirname(os.path.abspath(__file__))
BATCHES = os.path.join(HERE, "batches")
JOBS = os.path.join(HERE, "jobs")
for _d in (BATCHES, JOBS):  # a fresh install starts without them
    os.makedirs(_d, exist_ok=True)
STOP = set()  # batch ids asked to stop
EDIT = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="lane-edit")  # one edit at a time (GPU)
_SAVE = threading.RLock()  # the clip lane and the edit lane both update the same batch dict


# ---------- input ----------
def parse_links(text="", csv_bytes=None):
    """Items from pasted links and/or the Shopee Affiliate "multiple links" CSV export."""
    items, seen = [], set()

    def add(url, aff=None, title="", commission="", sold=""):
        m = re.search(r"https?://\S+", url or "")
        if not m:
            return
        url = m.group(0).rstrip(",;")
        key = url
        try:
            key = "/".join(shopee.resolve(url)) if "s.shopee" not in url else url
        except Exception:
            pass
        if key in seen:
            return
        seen.add(key)
        items.append({"url": url, "affiliate": aff, "title": title, "commission": commission, "sold": sold,
                      "status": "รอคิว"})

    if csv_bytes:
        rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig", "replace"))))
        head = [h.strip() for h in rows[0]] if rows else []
        col = lambda *names: next((head.index(n) for n in names if n in head), None)
        c_url, c_aff = col("ลิงก์สินค้า", "Product Link"), col("ลิงก์ข้อเสนอ", "Offer Link")
        c_title, c_com = col("ชื่อสินค้า", "Product Name"), col("คอมมิชชัน", "Commission")
        c_sold = col("ขาย", "Sold")
        for r in rows[1:]:
            get = lambda c: r[c].strip() if c is not None and c < len(r) else ""
            if c_url is not None:
                add(get(c_url), get(c_aff) or None, get(c_title), get(c_com), get(c_sold))
            else:
                for cell in r:
                    if "shopee" in cell:
                        add(cell)
    for line in (text or "").splitlines():
        if "shopee" in line:
            add(line)
    return items


# ---------- automatic fact-check ----------
_TH = {"ศูนย์": 0, "หนึ่ง": 1, "เอ็ด": 1, "สอง": 2, "ยี่": 2, "สาม": 3, "สี่": 4, "ห้า": 5, "หก": 6, "เจ็ด": 7,
       "แปด": 8, "เก้า": 9}
_MUL = {"สิบ": 10, "ร้อย": 100, "พัน": 1000, "หมื่น": 10000, "แสน": 100000, "ล้าน": 1000000}


def _thai_numbers(s):
    """Numbers spoken as Thai words ("สามร้อยยี่สิบ" -> 320) plus plain digits."""
    out = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", s)]
    tok = sorted(list(_TH) + list(_MUL), key=len, reverse=True)
    i = 0
    while i < len(s):
        total, cur, used, j = 0, 0, False, i
        while j < len(s):
            w = next((t for t in tok if s.startswith(t, j)), None)
            if not w:
                break
            if w in _TH:
                cur = _TH[w]
            else:
                total += (cur or 1) * _MUL[w]
                cur = 0
            used, j = True, j + len(w)
        if used:
            n = float(total + cur)
            # decimals spoken as "X จุด Y" (สี่จุดสี่ = 4.4, ศูนย์จุดศูนย์สี่ = 0.04): digits after จุด are read one by one
            if s.startswith("จุด", j):
                k, digits = j + 3, ""
                while k < len(s):
                    w = next((t for t in _TH if s.startswith(t, k)), None)
                    if not w or w in ("เอ็ด", "ยี่"):
                        break
                    digits += str(_TH[w]); k += len(w)
                if digits:
                    n, j = float(f"{int(n)}.{digits}"), k
            if n > 1 and not (s[i:j] in ("หนึ่ง", "สอง") and n <= 2) or (0 < n < 1):  # skip "one/two" as words
                out.append(n)
            i = j
        else:
            i += 1
    return out


def number_flags(script, details):
    """Script numbers that never appear in the shop's text (likely invented)."""
    known = set(_thai_numbers(details))
    # "สองพันแปดร้อยกว่า" for 2,805: a number rounded down by up to ~5% still counts as the shop's number
    ok = lambda n: n in known or any(k > 0 and 0 <= (k - n) / k <= 0.05 for k in known)
    flags = []
    for line in script.splitlines():
        bad = [n for n in _thai_numbers(line) if not ok(n) and n not in (1.0, 2.0, 3.0)]
        if bad:
            flags.append(f"ตัวเลขไม่มีในข้อมูลร้าน {', '.join(str(int(b)) if b == int(b) else str(b) for b in bad)}: {line}")
    return flags


BANNED = [(r"ราคา|บาท|ลดราคา|โปรโมชัน|ส่วนลด|ฟรีค่าส่ง", "พูดถึงราคา/โปร"),
          (r"รักษา|หายขาด|นอนหลับ|ช่วยให้หลับ|ลดน้ำหนัก|ผอม|ปลอดภัย 100|ดีต่อสุขภาพ|ปวดคอ|ปวดเกร็ง|บ่าไหล่|ลดปวด|แพ้ง่าย|ภูมิแพ้|ทางเดินหายใจ|กรน(?:น้อย|ดัง)|(?:นอน|เสียง|แก้|เลิก|หาย|เรื่อง|ลด)(?:การ)?กรน|ปวดหลัง|ปวดขา|ปวดเมื่อย|จาม|คันจมูก|พยาธิ|ท้องเสีย", "อ้างเรื่องสุขภาพ"),
          (r"(?i)\bpov\b|พีโอวี|speaking style|สไตล์การพูด","คำกำกับฉากถูกอ่านออกเสียง"),
          (r"ได้รับของแล้ว|แกะกล่อง(?:แล้ว|มา)", "อ้างว่าได้ของจริง")]


def rule_fix(script):
    """Drop lines that break hard rules; return (script, notes)."""
    keep, notes = [], []
    # The Reels cart sits under the clip (and the link in the comments): never say "yellow cart"
    yellow = r"ต(?:ระ|ะ)กร้า(?:สี)?เหลือง"
    for line in script.splitlines():
        if "||" not in line and line.count("|") == 1:
            # meta.ai sometimes writes one bar ("spoken | label"): without this the label is read aloud and the
            # whole line becomes the on-screen label (Haby clip, 5 Dec 2026)
            line = line.replace("|", "||")
        said, bar, label = line.partition("||")
        line = re.sub(yellow, "ตะกร้าล่างคลิป หรือในคอมเมนต์", said) + bar + re.sub(yellow, "ตะกร้าใต้คลิป", label)
        hit = next((why for pat, why in BANNED if re.search(pat, line)), None)
        if hit:
            notes.append(f"ตัดออก ({hit}): {line}")
        else:
            keep.append(line)
    return "\n".join(keep), notes


# ---------- state ----------
def _path(bid):
    return os.path.join(BATCHES, bid, "batch.json")


def load(bid):
    return json.load(open(_path(bid), encoding="utf-8"))


def _dumps(b):
    for n in range(20):  # the other lane may be adding a key to its item right now: just serialize again
        try:
            return json.dumps(b, ensure_ascii=False, indent=1)
        except RuntimeError:
            time.sleep(0.05)
    return json.dumps(json.loads(json.dumps(b, default=str)), ensure_ascii=False, indent=1)


def save(b):
    os.makedirs(os.path.dirname(_path(b["id"])), exist_ok=True)
    with _SAVE:
        _save(b)


def _save(b):
    tmp = _path(b["id"]) + ".tmp"
    data = _dumps(b)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    for n in range(20):  # OneDrive/antivirus briefly lock batch.json while syncing ([WinError 5] Access is denied)
        try:
            os.replace(tmp, _path(b["id"]))
            return
        except PermissionError:
            if n == 19:
                raise
            time.sleep(0.5)


def create(items, settings, name=""):
    bid = time.strftime("%Y%m%d-%H%M%S")
    while os.path.exists(os.path.join(BATCHES, bid)):  # two batches made in the same second must not overwrite
        time.sleep(1)
        bid = time.strftime("%Y%m%d-%H%M%S")
    b = {"id": bid, "name": name or bid, "settings": settings, "items": items, "created": time.time()}
    save(b)
    return b


def list_batches():
    if not os.path.isdir(BATCHES):
        return []
    out = []
    for bid in sorted(os.listdir(BATCHES), reverse=True)[:20]:
        try:
            b = load(bid)
            done = sum(1 for it in b["items"] if it["status"] == "เสร็จ")
            out.append({"id": bid, "name": b["name"], "total": len(b["items"]), "done": done})
        except Exception:
            pass
    return out


def _safe(s, n=40):
    s = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", s or "").strip()
    return re.sub(r"\s+", "_", s)[:n] or "clip"


def write_manifest(b):
    """manifest.csv: everything a later posting step needs (file, caption, affiliate link)."""
    folder = os.path.join(BATCHES, b["id"])
    with _SAVE:
        b = json.loads(_dumps(b))  # a still copy: the other lane keeps editing the live one
    with open(os.path.join(folder, "manifest.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["no", "status", "title", "video_file", "caption_file", "affiliate_link", "product_url",
                    "commission", "hook", "flags", "error", "video_b", "hook_b", "video_c", "hook_c"])
        for i, it in enumerate(b["items"], 1):
            w.writerow([i, it["status"], it.get("title", ""), it.get("video", ""), it.get("caption_file", ""),
                        it.get("affiliate") or "", it.get("product_url", ""), it.get("commission", ""),
                        it.get("hook", ""), " | ".join(it.get("flags", [])), it.get("error", ""),
                        it.get("video_b", ""), (it.get("hooks") or ["", ""])[1:2][0] if len(it.get("hooks") or []) > 1 else "",
                        it.get("video_c", ""), (it.get("hooks") or [""] * 3)[2] if len(it.get("hooks") or []) > 2 else ""])


# ---------- one product ----------
def make_clip(b, i, log):
    it = b["items"][i]
    st = {**b["settings"], **(it.get("st") or {})}  # per-item overrides, e.g. the story angle (stock.make angles)
    stop = lambda: b["id"] in STOP
    job = f"{b['id']}-{i + 1:03d}"
    d = os.path.join(JOBS, job)
    os.makedirs(os.path.join(d, "clips"), exist_ok=True)
    it["job"] = job
    raw, n, t0 = log, len(b["items"]), time.time()

    def log(m):
        # every line says which clip: "[1/2] หม้อชาบู KAWU · …" (activity panel on the web pages)
        name = re.sub(r"\s+", " ", it.get("title") or it.get("catalog") or "")[:32]
        raw(f"[{i + 1}/{n}] {name} · {m}")

    def step(name):
        if stop():
            raise InterruptedError("หยุดโดยผู้ใช้")
        it["status"] = name
        save(b)
        log(f"{name} (เริ่มคลิปนี้มา {int(time.time() - t0) // 60} นาที)" if time.time() - t0 > 60 else name)

    # meta.ai waits (script answer, video generation) report how long they have been waiting
    meta.PROGRESS = lambda m: log(f"{it.get('status', '')} — {m}")

    img = None
    if it.get("catalog"):
        # Harvested earlier into the catalog: no Shopee page load (and no bot check) during clip making.
        import catalog
        step("ใช้ข้อมูลจากคลังสินค้า")
        info = catalog.stored_info(it["catalog"])
        item = info["item"]
        src = os.path.join(catalog.folder(it["catalog"]), "product.jpg")
        if os.path.exists(src):
            img = os.path.join(d, "product.jpg")
            shutil.copyfile(src, img)
    else:
        step("ดึงข้อมูลสินค้า")
        shop, item = shopee.resolve(it["url"])
        info = shopee.product(shop, item)
        if info["images"]:
            img = os.path.join(d, "product.jpg")
            shopee.download(info["images"][0], img)
    it.update(title=info["title"], product_url=info["url"])
    json.dump(info, open(os.path.join(d, "shopee.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not it.get("affiliate"):
        step("แปลงลิงก์ Affiliate")
        it["affiliate"] = shopee.affiliate_link(info["url"])

    clips = []
    src = st.get("source", "meta")
    if src in ("auto", "both") and info["videos"]:
        try:
            p = os.path.join(d, "clips", f"shopee_{item}_0.mp4")
            got = os.path.join(catalog.folder(it["catalog"]), "shop_video.mp4") if it.get("catalog") else ""
            if got and os.path.exists(got):
                shutil.copyfile(got, p)
            else:
                shopee.download(info["videos"][0], p)
            clips.append(p)
        except Exception as e:
            log(f"โหลดวิดีโอร้านไม่ได้: {e}")

    # Retry after a failure at the voice/edit step: reuse the checked script and the meta.ai shots already made
    # (re-generating them costs ~6 minutes and gives different footage).
    sj = os.path.join(d, "script.json")
    old = sorted((f for f in os.listdir(os.path.join(d, "clips")) if f.startswith("meta_")),
                 key=lambda f: os.path.getmtime(os.path.join(d, "clips", f))) if os.path.isdir(os.path.join(d, "clips")) else []
    voice = _voice(st)
    resume = (os.path.exists(sj) and len(old) >= 3 and voice != pipeline.META_VOICE
              and src in ("meta", "both"))
    social = shopee.social_line(info)
    if resume:
        step("ใช้บทและช็อตเดิม (ลองใหม่จากขั้นพากย์)")
        s = json.load(open(sj, encoding="utf-8"))
        script, hooks, hook = s["script"], s.get("hooks") or [], s.get("hook", "")
        it["flags"] = s.get("notes", [])
        it["hook"], it["hooks"], it["script"] = hook, hooks, script
        clips += [os.path.join(d, "clips", f) for f in old[-(meta.SHOT_COUNT.get(st.get("angle") or "", 3) if st.get("story") == "fast" else 3):]]
    else:
        step("คิดสคริปต์ (meta.ai เขียนบท)")
        details = info["description"][:1200]
        if not info.get("sold") and it.get("sold"):  # Shopee's page API often hides the count; the CSV has it
            info["sold_text"] = it["sold"]
        social = shopee.social_line(info)
        if social:
            details += "\n" + social
        voice = _voice(st)
        secs = int(st.get("seconds") or 25)
        if voice == pipeline.META_VOICE:
            secs = min(secs, 20)  # three ~10 s meta.ai shots hold about 20 s of speech
        s = meta.write_script(info["title"], details, secs, st.get("tone") or "สนุก เป็นกันเอง",
                              img, st.get("hook") or "question", st.get("humor", True), st.get("story") or "classic",
                              _model_face(st), st.get("angle") or "problem")

        step("ตรวจสคริปต์กับข้อมูลร้าน")
        script, notes = rule_fix(s["script"])
        hooks = s.get("hooks") or ([s["hook"]] if s.get("hook") else [])
        try:
            v = meta.verify_script(info["title"], details, "\n".join(hooks), script, s.get("caption", ""))
            if v.get("caption"):
                s["caption"] = v["caption"]
            if v.get("script"):
                script, hooks = v["script"], v.get("hooks") or hooks
                notes += [n for n in v.get("notes", []) if n and n != "ไม่มี"]
        except Exception as e:
            notes.append(f"ตรวจด้วย meta.ai ไม่สำเร็จ: {e}")
        script, more = rule_fix(script)  # the rewrite must still obey the hard rules
        notes += more
        hooks = [h for h in hooks if not any(re.search(pat, h) for pat, _ in BANNED)] or hooks
        if "ผู้ชาย" in (st.get("voice_style") or ""):  # a male narrator must not be subtitled with คะ/ค่ะ
            script = re.sub(r"ค่ะ|คะ(?!แนน)", "ครับ", script)
        known = info["title"] + " " + info["description"] + " " + social
        m = re.search(r"([\d.]+)\s*(พัน|หมื่น|แสน|ล้าน)", it.get("sold") or "")
        if m:  # Shopee's "20พัน+" is 20,000: let the script say "สองหมื่นกว่า" without a false flag
            known += " " + str(int(float(m.group(1)) * {"พัน": 1e3, "หมื่น": 1e4, "แสน": 1e5, "ล้าน": 1e6}[m.group(2)]))
        it["flags"] = notes + number_flags(script, known)
        hook = hooks[0] if hooks else ""
        it["hook"], it["hooks"], it["script"] = hook, hooks, script
        json.dump({**s, "script": script, "hook": hook, "hooks": hooks, "notes": it["flags"]},
                  open(os.path.join(d, "script.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    groups = None
    if not resume and (src == "meta" or src == "both" or not clips):
        n_shots = meta.SHOT_COUNT.get(st.get("angle") or "", 3) if st.get("story") == "fast" else 3  # makeover reels: 4-5
        shots = [x.strip(" -•*") for x in (s.get("prompt") or "").splitlines() if x.strip(" -•*")][:n_shots]
        if not shots:
            shots = [f"Vertical 9:16 realistic video of real hands using this product: {info['title']}, no text, no faces"]
        import library
        model = library.get("model", int(st["model_id"])) if st.get("model_id") else None
        if model and st.get("lock"):
            model = {**model, "look": st["lock"]}  # look text edited in the form wins
        elif not model and st.get("lock"):
            model = {"look": st["lock"], "face": 0}
        # Product lock: catalog/<id>/product_lock.txt (editable by hand) wins, else meta.ai's description of the photo
        look = (s.get("look") or "").strip()
        if it.get("catalog"):
            import catalog
            lf = os.path.join(catalog.folder(it["catalog"]), "product_lock.txt")
            if os.path.exists(lf) and open(lf, encoding="utf-8").read().strip():
                look = open(lf, encoding="utf-8").read().strip()
            elif look:
                open(lf, "w", encoding="utf-8").write(look)
        if look:
            it["flags"].append("ล็อกหน้าตาสินค้า: " + look)
        groups = None
        if voice == pipeline.META_VOICE:
            groups, dropped = pipeline.split_for_shots(script.splitlines(), len(shots))
            it["flags"] += [f"ตัดบรรทัดออกเพราะยาวเกิน 10 วิของช็อต: {l.split('||')[0].strip()}" for l in dropped]
            shots = shots[:len(groups)]
        fulls = []
        for k, shot in enumerate(shots):
            full = library.shot_text(shot, model)
            face = library.photo_path(model)
            if face:  # first attached photo = the presenter, second = the product
                full += (". Use the person in the first attached photo as the presenter (same face)"
                         + (" and the product exactly as in the second attached photo" if img else ""))
            if look:
                full += (f". Whenever the product appears it must look exactly like the product photo: {look}"
                         ". Keep the same color, shape, logo and design in every shot; never show another color,"
                         " model or a different product. Do not copy any shop logo, watermark, badge or text overlay"
                         " from the product photo into the video")
            if st.get("vstyle"):
                full += f". Visual style: {st['vstyle']}"
            if groups:
                said = " ".join(l.split("||")[0].strip() for l in groups[k])
                if face or _model_face(st):  # a described presenter without a photo speaks on camera too
                    full += (". The presenter talks to the camera in Thai language only (natural Bangkok Thai, no English)"
                             f" and says exactly: \"{said}\"")
                else:  # hands-only styles: an off-screen narrator, so meta.ai doesn't add a person to speak
                    who = "female" if "ผู้หญิง" in (st.get("voice_style") or "") else "male"
                    full += (f". Off-screen {who} voice-over narration only: no person, face or head ever appears on"
                             " screen, only hands. The narrator speaks Thai language only (natural Bangkok Thai,"
                             f" no English) and says exactly: \"{said}\"")
            fulls.append(full)
        step(f"เจนวิดีโอ {len(fulls)} ช็อต" + (" พร้อมกัน" if meta.PARALLEL_SHOTS and len(fulls) > 1 else "") + " (meta.ai)"
             + (f" · {model['name']}" if model and model.get("name") else ""))
        got = meta.gen_videos(fulls, os.path.join(d, "clips"), st.get("prefix") or "Animate: ",
                              [face, img] if face and img else (face or img))
        clips += [g["file"] for g in got]
    if not clips:
        raise RuntimeError("ไม่ได้ภาพวิดีโอเลย")

    def finish():
        """Voice, subtitles, edit, cover, files: runs on the edit lane while meta.ai already makes the next clip."""
        nonlocal voice
        step("ตัดต่อ: พากย์เสียง + ใส่ซับ + รวมคลิป")
        lines = [l for l in script.splitlines() if l.strip()]
        if voice == pipeline.META_VOICE and groups and len(clips) >= len(groups):
            out, notes2 = pipeline.render_meta(d, clips[:len(groups)], groups, hook, st.get("hl_style") or "keyword",
                                               st.get("anim", True), st.get("cta", True), st.get("sub") or {}, log,
                                               presenter=_model_face(st))
            it["flags"] += notes2
        else:
            if voice == pipeline.META_VOICE:
                if st.get("fallback_voice") == pipeline.META_VOICE:  # "meta voice only": fail rather than narrate with another voice
                    raise RuntimeError("ทำเสียง meta.ai ในช็อตไม่ได้ (ตั้งให้ใช้เสียง meta เท่านั้น)")
                # no meta shots to speak: narrate with the model's voice, else Google Puck (ElevenLabs billing is broken)
                mv = None
                if st.get("model_id"):
                    import library
                    mv = (library.get("model", int(st["model_id"])) or {}).get("voice")
                voice = st.get("fallback_voice") or mv or "google:Puck"
                log("ใช้เสียง meta.ai ไม่ได้ในงานนี้ — พากย์ด้วย " + voice + " แทน")
            out = None
            for attempt in range(3):  # Gemini's free tier limits requests per minute: wait and retry before falling back
                try:
                    out = pipeline.render(d, clips, lines, voice, float(st.get("keep_original") or 0), st.get("sub") or {},
                                          log, st.get("voice_style") or "", hook, st.get("hl_style") or "keyword",
                                          st.get("anim", True), st.get("cta", True), st.get("story") or "classic",
                                          st.get("motion", True))
                    break
                except RuntimeError as e:
                    if "โควตา" in str(e) and voice.startswith("google:") and attempt < 2:
                        log(f"โควตาเสียง Google ชั่วคราวเต็ม — รอ 70 วิแล้วลองใหม่ ({attempt + 1}/2)")
                        time.sleep(70)
                        continue
                    err = e
                    break
            try:
                if out is None:
                    raise err
            except RuntimeError as e:
                fb = st.get("fallback_voice")
                if "โควตา" in str(e) and fb and fb != voice:
                    log("โควตาเสียงเต็ม — สลับไปเสียงสำรอง")
                    it["flags"].append("ใช้เสียงสำรองเพราะโควตาเสียงหลักเต็ม")
                    out = pipeline.render(d, clips, lines, fb, float(st.get("keep_original") or 0), st.get("sub") or {}, log, "",
                                          hook, st.get("hl_style") or "keyword", st.get("anim", True), st.get("cta", True),
                                          st.get("story") or "classic", st.get("motion", True))
                else:
                    raise

        caption = (s.get("caption") or "").strip()
        caption, cap_notes = rule_fix(caption)  # no prices/POV in the caption either
        it["flags"] += [f"แคปชัน: {n}" for n in cap_notes + number_flags(caption, info["title"] + " " + info["description"])]
        caption += f"\n\n🛒 {it['affiliate']}" if it.get("affiliate") else ""
        folder = os.path.join(BATCHES, b["id"])
        base = f"{i + 1:03d}_{_safe(info['title'])}"
        shutil.copyfile(out, os.path.join(folder, base + ".mp4"))
        extra = {}
        try:  # high-CTR cover: clean product frame + proof card + big headline (uploaded as the Reel cover)
            import cover
            lab, val = cover.proof(info, it.get("sold") or "")
            cover.make(os.path.join(folder, base + "_cover.jpg"), cover.frame_for(d), hook, lab, val,
                       os.path.join(d, "product.jpg"))
            extra["cover"] = base + "_cover.jpg"
        except Exception as e:
            it["flags"].append(f"ทำภาพปกไม่ได้: {e}")
        if st.get("ab3") and len(hooks) > 1:
            # A/B/C: same voice and footage, only the headline differs (one overlay pass each).
            for tag, h in zip("BC", hooks[1:3]):
                step(f"ทำเวอร์ชันพาดหัว {tag}")
                o = pipeline.compose(d, f"final_{tag}.mp4", h, st.get("hl_style") or "keyword", st.get("anim", True),
                                     st.get("cta", True), 0.0 if groups else float(st.get("keep_original") or 0),
                                     st.get("sub") or {}, log)
                shutil.copyfile(o, os.path.join(folder, f"{base}_{tag}.mp4"))
                extra[f"video_{tag.lower()}"] = f"{base}_{tag}.mp4"
        open(os.path.join(folder, base + ".txt"), "w", encoding="utf-8").write(caption)
        it.update(video=base + ".mp4", caption_file=base + ".txt", caption=caption, status="เสร็จ", error="", **extra)
        if it.get("catalog"):
            import catalog
            catalog.clip_done(it["catalog"], job, os.path.join(b["id"], base + ".mp4"))


    return finish

def _voice(st):
    """Form voice, unless the chosen model has its own (a male model gets a male narrator)."""
    voice = st.get("voice") or pipeline.META_VOICE  # meta.ai in-shot voice is the default; Google/ElevenLabs are options
    if st.get("model_id") and voice != pipeline.META_VOICE:  # "presenter speaks" picked in the form wins
        import library
        mv = (library.get("model", int(st["model_id"])) or {}).get("voice")
        if mv:
            voice = mv
    return voice


def _model_face(st):
    if not st.get("model_id"):
        return False
    import library
    m = library.get("model", int(st["model_id"]))
    return bool(m and m.get("face"))


BETWEEN = None  # hook run between products (app.py posts due link comments here)


def run(bid, log=print):
    """Process every unfinished item; safe to call again to resume."""
    STOP.discard(bid)
    b = load(bid)
    b.pop("paused", None)
    save(b)
    todo = [i for i, it in enumerate(b["items"]) if it["status"] not in ("เสร็จ", "ข้าม")]  # ข้าม = dropped by the user
    edits = []

    def failed(i, e):
        msg = str(e)
        b["items"][i].update(status="ไม่สำเร็จ", error=msg[:400])
        log(f"[{i + 1}] ไม่สำเร็จ: {msg[:200]}")
        if "ยืนยันว่าไม่ใช่บอต" in msg or "ล็อกอิน" in msg or "เต็มโควตา" in msg:
            b["paused"] = msg  # needs the user (CAPTCHA/login) or a new day (meta.ai quota); stop instead of failing every item

    def edit(i, finish):
        try:
            finish()
            log(f"[{i + 1}/{len(b['items'])}] เสร็จ ✓ {b['items'][i].get('video', '')}")
        except InterruptedError:
            b["items"][i]["status"] = "หยุด"
        except Exception as e:
            failed(i, e)
        save(b)
        write_manifest(b)

    for n, i in enumerate(todo):
        if bid in STOP or b.get("paused"):
            break
        try:
            finish = make_clip(b, i, log)  # script + meta.ai shots (clip lane)
            b["items"][i]["status"] = "รอตัดต่อ"
            edits.append(EDIT.submit(edit, i, finish))  # voice + edit (edit lane), meanwhile the next product starts
        except InterruptedError:
            b["items"][i]["status"] = "หยุด"
            save(b)
            break
        except Exception as e:
            failed(i, e)
        save(b)
        write_manifest(b)
        if BETWEEN and n < len(todo) - 1:
            try:
                BETWEEN(log)  # set by app.py: post cart-link comments that came due while this clip was made
            except Exception as e:
                log(f"คอมเมนต์ลิงก์ระหว่างทำคลิปไม่สำเร็จ: {e}")
        it = b["items"][i]
        if n < len(todo) - 1 and bid not in STOP and not (it.get("catalog") and it.get("affiliate")):
            wait = random.randint(25, 60)  # spacing between products keeps Shopee's bot check calm
            log(f"พัก {wait} วินาทีก่อนสินค้าถัดไป")  # (stock products never open Shopee here: no wait)
            for _ in range(wait):
                if bid in STOP:
                    break
                time.sleep(1)
    if edits:
        log("รอตัดต่อคลิปสุดท้ายให้เสร็จ")
    for f in edits:
        f.result()
    meta.PROGRESS = None
    b = load(bid)
    write_manifest(b)
    return {"id": bid, "done": sum(1 for it in b["items"] if it["status"] == "เสร็จ"), "total": len(b["items"])}
