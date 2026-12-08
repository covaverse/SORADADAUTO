"""meta.ai's answers -> data. Chat models reorder, merge and translate columns, so every field of a SHOTS line is
recognised by its shape (a cast code, a list of codes, L<n>, a camera word, a beat word, a sound name, English
prose, a phrase that occurs in the dialogue) rather than by its position. Thai names for cameras and beats are
understood too."""
import re

BLOCK = r"{0}_START\s*(.*?)\s*{0}_END"

CAMS = ("CU", "ECU", "MCU", "OTS", "TWO", "WIDE")
CAM_ALIAS = {
    "CU": "CU", "C.U.": "CU", "CLOSE-UP": "CU", "CLOSE UP": "CU", "CLOSEUP": "CU",
    "ECU": "ECU", "EXTREME CLOSE-UP": "ECU", "EXTREME CLOSE UP": "ECU", "BIG CLOSE-UP": "ECU",
    "MCU": "MCU", "MEDIUM CLOSE-UP": "MCU", "MEDIUM CLOSE UP": "MCU", "MEDIUM": "MCU", "MS": "MCU", "MID": "MCU",
    "OTS": "OTS", "OVER THE SHOULDER": "OTS", "OVER-THE-SHOULDER": "OTS",
    "TWO": "TWO", "TWO SHOT": "TWO", "TWO-SHOT": "TWO", "2S": "TWO",
    "WIDE": "WIDE", "WIDE SHOT": "WIDE", "WS": "WIDE", "LONG SHOT": "WIDE", "ESTABLISHING": "WIDE",
    "โคลสอัพ": "CU", "โคลสอัป": "CU", "โคลส-อัพ": "CU", "ระยะใกล้": "CU", "ใกล้": "CU", "หน้าชัด": "CU",
    "โคลสอัพมาก": "ECU", "โคลสอัพตา": "ECU", "ใกล้มาก": "ECU", "ระยะใกล้มาก": "ECU", "เอ็กซ์ตรีมโคลสอัพ": "ECU",
    "ครึ่งตัว": "MCU", "มีเดียม": "MCU", "ระยะกลาง": "MCU", "อกขึ้นไป": "MCU",
    "ข้ามไหล่": "OTS", "มุมข้ามไหล่": "OTS",
    "สองคน": "TWO", "สองช็อต": "TWO", "ทูช็อต": "TWO",
    "มุมกว้าง": "WIDE", "กว้าง": "WIDE", "ไกล": "WIDE", "ระยะไกล": "WIDE", "ภาพกว้าง": "WIDE",
}
BEATS = ("HOOK", "SETUP", "CONFLICT", "TWIST", "CLIFF")
BEAT_ALIAS = {
    "HOOK": "HOOK", "OPENING": "HOOK", "SETUP": "SETUP", "SET-UP": "SETUP", "SET UP": "SETUP", "BUILD": "SETUP",
    "CONFLICT": "CONFLICT", "CLASH": "CONFLICT", "TWIST": "TWIST", "REVEAL": "TWIST", "CLIFF": "CLIFF",
    "CLIFFHANGER": "CLIFF", "CLIFF-HANGER": "CLIFF",
    "ฮุก": "HOOK", "เปิด": "HOOK", "เปิดเรื่อง": "HOOK", "ดึงดูด": "HOOK",
    "ปู": "SETUP", "ปูเรื่อง": "SETUP", "เล่าเรื่อง": "SETUP", "ปูพื้น": "SETUP",
    "ขัดแย้ง": "CONFLICT", "ความขัดแย้ง": "CONFLICT", "ปะทะ": "CONFLICT", "เผชิญหน้า": "CONFLICT",
    "จุดพลิก": "TWIST", "หักมุม": "TWIST", "พลิก": "TWIST", "เฉลย": "TWIST",
    "ค้าง": "CLIFF", "จบค้าง": "CLIFF", "ปมค้าง": "CLIFF", "ทิ้งท้าย": "CLIFF",
}
SFX = ("impact", "boom", "whoosh", "shutter", "riser", "stinger", "heartbeat", "gong", "ting", "pop", "boing",
       "taiko", "glitch", "sparkle", "swoosh", "scratch", "tick", "flash")
SFX_ALIAS = {"ตึง": "impact", "กระแทก": "impact", "บูม": "boom", "ระเบิด": "boom", "วูบ": "whoosh", "ฟิ้ว": "whoosh",
             "ชัตเตอร์": "shutter", "ฆ้อง": "gong", "กลอง": "taiko", "กลองไทโกะ": "taiko", "หัวใจเต้น": "heartbeat",
             "ตุบตับ": "heartbeat", "ติ๊ง": "ting", "ป๊อป": "pop", "ดึ๋ง": "boing", "วิ้ง": "sparkle", "ประกาย": "sparkle",
             "ระทึก": "riser", "ไรเซอร์": "riser", "สติงเกอร์": "stinger", "กลิตช์": "glitch"}
NONE_WORDS = {"-", "–", "—", "none", "no", "ไม่มี", "ไม่ต้อง", "n/a", "na", "เงียบ"}
# emotion words (Thai -> English for the video prompt); longest match wins
EMO = {
    "โกรธจัด": "furious", "โกรธ": "angry", "เดือด": "seething", "แค้น": "vengeful", "เคียดแค้น": "vengeful",
    "เย็นชา": "cold and composed", "นิ่ง": "calm and still", "สงบ": "calm", "เยือกเย็น": "icy calm",
    "เศร้า": "sad", "เสียใจ": "heartbroken", "ร้องไห้": "in tears", "น้ำตาคลอ": "teary-eyed", "เจ็บปวด": "pained",
    "ตกใจ": "shocked", "ช็อก": "stunned", "ตะลึง": "stunned", "อึ้ง": "speechless", "ประหลาดใจ": "surprised",
    "กลัว": "afraid", "หวาดกลัว": "terrified", "สั่น": "trembling", "ตื่นตระหนก": "panicked",
    "เยาะเย้ย": "mocking", "ดูถูก": "contemptuous", "เหยียด": "contemptuous", "หยิ่ง": "arrogant", "ยโส": "arrogant",
    "ยิ้มเยาะ": "smirking", "เจ้าเล่ห์": "sly", "ร้ายกาจ": "scheming", "แสร้ง": "feigning innocence",
    "มั่นใจ": "confident", "เด็ดขาด": "resolute", "ท้าทาย": "defiant", "ไม่ยอม": "defiant", "แน่วแน่": "determined",
    "สงสัย": "suspicious", "ระแวง": "wary", "งุนงง": "confused", "สับสน": "confused",
    "ดีใจ": "joyful", "มีความสุข": "happy", "ยิ้ม": "smiling", "หัวเราะ": "laughing", "ขำ": "amused",
    "เขิน": "shy", "อาย": "embarrassed", "หวาน": "tender", "อ่อนโยน": "gentle", "รัก": "loving", "ห่วงใย": "caring",
    "อ้อนวอน": "pleading", "ขอร้อง": "pleading", "สิ้นหวัง": "desperate", "หมดหวัง": "hopeless",
    "อิจฉา": "jealous", "ริษยา": "envious", "ลังเล": "hesitant", "ผิดหวัง": "disappointed", "ตื่นเต้น": "excited",
    "ข่มขู่": "threatening", "คุกคาม": "menacing", "สะใจ": "triumphant", "ชนะ": "triumphant", "เหนื่อย": "exhausted",
}
_STRIP = " \t-•*·\"'“”‘’「」『』《》()[]"
_NUM_PREFIX = re.compile(r"^\s*(?:ช็อต(?:ที่)?|shot|ฉาก(?:ที่)?|#)?\s*\d{1,2}\s*[.):\-–]\s*", re.I)
_FIELD_LABEL = re.compile(r"^\s*(?:english(?: description(?: of the shot)?)?|action|คนพูด|ประโยค(?:ที่พูด)?|บทพูด|"
                          r"คนในเฟรม|ทุกคนในเฟรม|สถานที่|มุมกล้อง|กล้อง|จังหวะ|อารมณ์|คำเด็ด|เสียงประกอบ|sfx|emotion|"
                          r"keyword|camera|beat|place|location)\s*[:：]\s*", re.I)
THAI = re.compile(r"[฀-๿]")


def block(txt, name):
    m = re.findall(BLOCK.format(name), txt or "", re.S)
    return m[-1].strip() if m else ""


def blocks_all(txt, name):
    return re.findall(BLOCK.format(name), txt or "", re.S)


def _clean(x):
    x = _FIELD_LABEL.sub("", (x or "").strip())
    return x.strip(_STRIP).strip()


def split_fields(line):
    """'A || line || ...' -> fields; also accepts single '|' and tab-separated tables (markdown rows)."""
    l = _NUM_PREFIX.sub("", (line or "").strip().strip("|").strip())
    if "||" in l:
        parts = l.split("||")
    elif l.count("|") >= 3:
        parts = l.split("|")
    elif l.count("\t") >= 3:
        parts = l.split("\t")
    else:
        return []
    parts = [_clean(p) for p in parts]
    if parts and set("".join(parts)) <= set("-: "):  # markdown separator row
        return []
    return parts


def _is_english(x):
    letters = re.findall(r"[A-Za-z]", x)
    return len(letters) >= 12 and len(letters) >= 0.6 * len(re.sub(r"\s", "", x)) and len(x.split()) >= 3


def _alias(x, table, label_re):
    """Exact match of a field against an alias table. Thai words are only taken whole (they also occur inside
    dialogue: เปิดประตู, เข้าใกล้); English codes may sit inside a short field ("โคลสอัพ (CU)", "TWIST!")."""
    u = re.sub(label_re, "", x.upper().strip(" .!:")).strip(" .!:()")
    if u in table:
        return table[u]
    for part in re.split(r"[()/,\-–]+", u):
        if part.strip() in table:
            return table[part.strip()]
    if len(u) <= 28:
        for k in sorted((k for k in table if not THAI.search(k)), key=len, reverse=True):
            if re.search(rf"(?<![A-Z]){re.escape(k)}(?![A-Z])", u):
                return table[k]
    return None


def cam_of(x):
    return _alias(x, CAM_ALIAS, r"^(?:มุมกล้อง|กล้อง|CAMERA|CAM)\s*[:：]?\s*")


def beat_of(x):
    return _alias(x, BEAT_ALIAS, r"^(?:จังหวะ|BEAT)\s*[:：]?\s*")


def sfx_of(x):
    """'impact' / 'เสียง: ฆ้อง' / '-' -> (True, name or ''); not a sound field -> (False, None)."""
    t = x.strip().lower().strip(" .")
    t = re.sub(r"^(?:sfx|เสียง(?:ประกอบ)?)\s*[:：]?\s*", "", t)
    if t in NONE_WORDS:
        return True, ""
    if t in SFX:
        return True, t
    if t in SFX_ALIAS:
        return True, SFX_ALIAS[t]
    if len(t) <= 24:
        for k in SFX:
            if re.fullmatch(rf"(?:a |the )?{k}(?: sound| hit| sfx)?", t):
                return True, k
    return False, None


def emo_en(th):
    th = (th or "").strip()
    if not th:
        return ""
    if not THAI.search(th):
        return th.lower()[:40]
    out = []
    for k, en in sorted(EMO.items(), key=lambda kv: -len(kv[0])):  # longest first; a match is used up
        if k in th:
            th = th.replace(k, " ")
            if en not in out:
                out.append(en)
    return ", ".join(out[:2])


def _code_of(x, codes, names):
    """'A', a cast name, 'A (name)', 'name (A)' or 'A: name' -> the code, else None."""
    u = x.upper().strip()
    if u in codes:
        return u
    if x in names:
        return names[x]
    m = re.fullmatch(r"([A-Z])\s*[(:：\-–]\s*([^)]*)\)?", u)
    if m and m.group(1) in codes and len(x) <= 40:
        return m.group(1)
    m = re.fullmatch(r"(.+?)\s*\(\s*([A-Z])\s*\)", u)
    if m and m.group(2) in codes:
        return m.group(2)
    return None


def _codes_list(x, codes):
    xs = [c.strip().upper() for c in re.split(r"[,/&+、，\s]+|และ", x) if c.strip()]
    return xs if xs and all(c in codes for c in xs) else None


def shot_line(line, codes, names=None, locs=()):
    """One SHOTS2 line -> shot dict, or None when it has no speaker and no line. codes: cast codes (A, B, ...),
    names: {name: code} so a speaker written by name is understood."""
    parts = split_fields(line)
    if len(parts) < 3:
        return None
    names = names or {}
    s, rest = {}, []
    for x in parts:
        if not x:
            continue
        u = x.upper()
        if "who" not in s:
            code = _code_of(x, codes, names)
            if code:
                s["who"] = code
                continue
        lst = _codes_list(x, codes)
        if lst and "who" in s and "in" not in s:
            s["in"] = lst
            continue
        if "loc" not in s and re.fullmatch(r"L\s?\d{1,2}", u):
            s["loc"] = u.replace(" ", "")
            continue
        c = cam_of(x)
        if c and "cam" not in s and len(x) <= 40:
            s["cam"] = c
            continue
        b = beat_of(x)
        if b and "beat" not in s and len(x) <= 30:
            s["beat"] = b
            continue
        is_sfx, name = sfx_of(x)
        if is_sfx and "sfx" not in s and rest:  # a sound field never comes before the dialogue
            s["sfx"] = name
            continue
        rest.append(x)
    if "who" not in s:
        return None
    eng = [x for x in rest if _is_english(x)]
    th = [x for x in rest if x not in eng]
    if not th:
        return None
    # the dialogue: the first Thai field that is not a short label; the key word is a later field inside it
    line_txt = next((x for x in th if len(x) >= 6 and THAI.search(x)), th[0])
    others = [x for x in th if x is not line_txt and len(x) <= 40]
    emo, kw = "", ""
    if len(others) >= 2:  # asked order is emotion then key word; swap when only the first occurs in the line
        a, b = others[0], others[1]
        emo, kw = (b, a) if (a in line_txt and b not in line_txt) else (a, b)
    elif others:
        x = others[0]
        if x in line_txt and not any(k in x for k in EMO):
            kw = x
        else:
            emo = x
    m = re.search(r"\[([^\]]{1,24})\]", line_txt)  # a key word bracketed inside the line
    line_txt = re.sub(r"[\[\]]", "", line_txt).strip(_STRIP)
    if not kw and m:
        kw = m.group(1)
    if kw and kw.replace(" ", "") not in line_txt.replace(" ", ""):
        kw = ""
    out = {"who": s["who"], "line": line_txt, "in": s.get("in") or [s["who"]], "loc": s.get("loc", ""),
           "cam": s.get("cam", ""), "beat": s.get("beat", ""), "emo": emo, "emo_en": emo_en(emo), "kw": kw,
           "sfx": s.get("sfx", ""), "action": re.sub(r"(?i)^english\s*:\s*", "", eng[-1]) if eng else ""}
    if out["who"] not in out["in"]:
        out["in"] = [out["who"]] + out["in"]
    if locs and out["loc"] not in locs:
        out["loc"] = ""
    return out


def candidate_lines(blk):
    """Lines of a block that look like table rows (so the share that could be read can be measured)."""
    out = []
    for l in (blk or "").splitlines():
        l = l.strip()
        if not l or l.startswith("(") and l.endswith(")"):
            continue
        if split_fields(l):
            out.append(l)
    return out


def shots2(txt, cast, locs=()):
    """The SHOTS block -> (shots, report). report: {candidates, usable, ratio, bad: [lines]}."""
    codes = {c["code"].upper() for c in cast}
    names = {c["name"]: c["code"].upper() for c in cast if c.get("name")}
    blk = block(txt, "SHOTS")
    lines = candidate_lines(blk)
    shots, bad = [], []
    for l in lines:
        s = shot_line(l, codes, names, locs)
        if s and s["line"]:
            shots.append(s)
        else:
            bad.append(l)
    ratio = len(shots) / max(1, len(lines))
    finish_beats(shots)
    for k, s in enumerate(shots):
        s["id"] = f"s{k + 1:02d}"
        s["n"] = k + 1  # the shot number the edit plan's manual trims (ep["cut"]) are keyed by
        if not s["cam"]:
            s["cam"] = "CU" if s["beat"] in ("HOOK", "TWIST", "CLIFF") else ("TWO" if len(s["in"]) > 1 else "MCU")
        if not s["loc"] and locs:
            s["loc"] = shots[k - 1]["loc"] if k else sorted(locs)[0]
    return shots, {"candidates": len(lines), "usable": len(shots), "ratio": round(ratio, 3), "bad": bad}


def finish_beats(shots):
    if not shots:
        return
    if not shots[0]["beat"]:
        shots[0]["beat"] = "HOOK"
    if len(shots) > 1 and not shots[-1]["beat"]:
        shots[-1]["beat"] = "CLIFF"
    for s in shots:
        s["beat"] = s["beat"] or "SETUP"


def pitches(txt):
    out = []
    for l in block(txt, "PITCH").splitlines():
        parts = split_fields(l)
        parts = [p for p in parts if p and not re.fullmatch(r"P?\d", p, re.I)]
        if len(parts) >= 2:
            out.append({"title": parts[0][:80], "logline": parts[1], "hook": parts[2] if len(parts) > 2 else ""})
    return out


GENDER = {"ญ": "f", "หญิง": "f", "f": "f", "female": "f", "woman": "f", "ผู้หญิง": "f",
          "ช": "m", "ชาย": "m", "m": "m", "male": "m", "man": "m", "ผู้ชาย": "m"}


def cast(txt):
    out = []
    for l in block(txt, "CAST").splitlines():
        parts = split_fields(l)
        if len(parts) < 4:
            continue
        code = next((p.upper() for p in parts if re.fullmatch(r"[A-Za-z]", p)), None)
        if not code:
            continue
        rest = [p for p in parts if p.upper() != code]
        gender = next((GENDER[p.lower()] for p in rest if p.lower() in GENDER), "")
        rest = [p for p in rest if p.lower() not in GENDER]
        eng = [p for p in rest if _is_english(p)]
        th = [p for p in rest if p not in eng]
        look = re.sub(r"(?i)^english look\s*:\s*", "", eng[0]) if eng else ""
        voice = re.sub(r"(?i)^english voice\s*:\s*", "", eng[1]) if len(eng) > 1 else ""
        if not gender and look:
            gender = "f" if re.search(r"\b(woman|girl|lady|female)\b", look, re.I) else (
                "m" if re.search(r"\b(man|boy|male|gentleman)\b", look, re.I) else "")
        if not th or not look:
            continue
        out.append({"code": code, "name": th[0][:40], "role": th[1] if len(th) > 1 else "",
                    "secret": th[2] if len(th) > 2 else "", "gender": gender, "look": look, "voice": voice})
    seen, uniq = set(), []
    for c in out:
        if c["code"] not in seen:
            seen.add(c["code"])
            uniq.append(c)
    return uniq


def looks(txt, people):
    """The LOOKS block (characters added after the bible) -> {code: {"look", "voice"}}. people = [(code, name)]:
    a row is matched by its code letter, or by the name when meta.ai left the code out. The look is the longest
    English field, the voice the English field that says "voice" (else the other English field)."""
    want = {code: name for code, name in people}
    out = {}
    for l in block(txt, "LOOKS").splitlines():
        parts = split_fields(l)
        if len(parts) < 2:
            continue
        code = next((p.upper() for p in parts if re.fullmatch(r"[A-Za-z]", p) and p.upper() in want), None)
        if not code:
            code = next((c for c, n in want.items() if n and any(n in p for p in parts)), None)
        if not code or code in out:
            continue
        eng = [re.sub(r"(?i)^english (look|voice)\s*:\s*", "", p) for p in parts
               if not THAI.search(p) and len(re.findall(r"[A-Za-z]", p)) >= 4]
        voice = next((p for p in eng if re.search(r"\bvoice\b", p, re.I)), "")
        rest = [p for p in eng if p != voice]
        look = max(rest, key=len, default="")
        if not voice:
            voice = next((p for p in rest if p != look), "")
        if _is_english(look):
            out[code] = {"look": look, "voice": voice}
    return out


def locations(txt):
    out = {}
    for l in block(txt, "LOCATIONS").splitlines():
        parts = split_fields(l)
        if not parts:
            continue
        code = next((p.upper().replace(" ", "") for p in parts if re.fullmatch(r"L\s?\d{1,2}", p.upper())), None)
        if not code:
            continue
        rest = [p for p in parts if p.upper().replace(" ", "") != code]
        eng = [p for p in rest if _is_english(p)]
        th = [p for p in rest if p not in eng and THAI.search(p)]
        desc = re.sub(r"(?i)^english(?: description)?\s*:\s*", "", eng[0]) if eng else (rest[-1] if rest else "")
        if desc:
            out[code] = {"name": th[0][:40] if th else code, "desc": desc}
    return out


def secrets(txt):
    out = []
    for l in block(txt, "SECRETS").splitlines():
        parts = split_fields(l)
        if len(parts) >= 2:
            m = re.search(r"\d+", parts[-1])
            out.append({"text": parts[0], "ep": int(m.group(0)) if m else 0})
    return out


def outline(txt):
    out = []
    for l in block(txt, "OUTLINE").splitlines():
        parts = split_fields(l)
        if len(parts) < 4:
            continue
        m = re.search(r"\d+", parts[0])
        if not m:
            continue
        rest = parts[1:]
        while len(rest) < 4:
            rest.append("")
        out.append({"n": int(m.group(0)), "title": rest[0][:60], "goal": rest[1], "twist": rest[2], "cliff": rest[3]})
    return out


def lines_list(txt, name):
    return [l.strip(_STRIP + "0123456789.") .strip() for l in block(txt, name).splitlines()
            if l.strip(_STRIP + "0123456789.").strip()]


def episode(txt, cast_list, locs=()):
    known = set(locs)
    new_locs = locations(txt)
    shots, rep = shots2(txt, cast_list, known | set(new_locs))
    hook = (block(txt, "HOOK").splitlines() or [""])[0].strip()
    return {"title": block(txt, "TITLE").splitlines()[0].strip(_STRIP) if block(txt, "TITLE") else "",
            "hook": hook, "new_locs": {k: v for k, v in new_locs.items() if k not in known}, "shots": shots,
            "summary": block(txt, "SUMMARY"), "cliff": block(txt, "CLIFF"), "caption": block(txt, "CAPTION"),
            "report": rep}
