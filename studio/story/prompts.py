"""What the story engine asks meta.ai's chat, in Thai. Every answer comes back in NAME_START ... NAME_END blocks
(the same convention as drama.py), read by parse.py from the shape of each field.

PITCH    three series ideas for a genre (and the user's own idea, if any)
BIBLE    the chosen idea as a series: logline, rules of the world, cast with looks and voices, secrets, places
OUTLINE  the season, episode by episode: goal, twist, cliffhanger (asked in the same chat right after the bible)
EPISODE  one episode as SHOTS2 lines: who, line, who is in frame, place, camera, beat, emotion, key word, sound
REPAIR   when too few SHOTS lines can be read: the same chat is asked to send the block again
DOCTOR   when the pacing rules are broken (see doctor.py): the same chat is asked to fix exactly those problems
LOOKS    characters the owner adds after the bible: their English look and voice, matched to the cast's style"""

ERA_TH = {"ancient": "ย้อนยุคจีนโบราณ", "modern": "ยุคปัจจุบัน"}

COMMON_RULES = ("ห้ามใช้ชื่อ เรื่อง หรือหน้าตาของดารา ซีรีส์ นิยาย หรือแบรนด์ที่มีอยู่จริง "
                "ไม่มีคำหยาบ ไม่มีเนื้อหาทางเพศ ไม่มีภาพความรุนแรงโจ่งแจ้ง")

PITCH = """คุณคือหัวหน้าทีมเขียนบทซีรีส์สั้นแนวตั้ง (ตอนละ 1-2 นาที ดูบนมือถือ) ที่ทำเรื่องติดเทรนด์จนคนดูต่อทุกตอน
แนว: {label} ({era})
แก่นของแนวนี้: {blurb}
ขนบที่คนดูแนวนี้ชอบ: {tropes}
กฎของแนวนี้: {pacing}
{idea}
เสนอพล็อตซีรีส์ {k} แบบ ที่ต่างกันชัดเจน แต่ละแบบต้องมี
- ชื่อเรื่องติดหู สั้น จำง่าย
- logline 1-2 ประโยค: ตัวเอกเป็นใคร ต้องการอะไร ใครขวาง เดิมพันคืออะไร
- ฮุกของตอนแรก: เหตุการณ์ใน 3 วินาทีแรกที่ทำให้คนหยุดเลื่อน
ข้อห้าม: {taboo}
ตอบตามรูปแบบนี้เท่านั้น:
PITCH_START
(บรรทัดละแบบ รูปแบบ: P1 || ชื่อเรื่อง || logline || ฮุกตอนแรก)
PITCH_END"""

BIBLE = """คุณคือหัวหน้าทีมเขียนบทซีรีส์สั้นแนวตั้ง แนว {label} ({era}) ยาว {episodes} ตอน ตอนละประมาณ {seconds} วินาที
ชื่อเรื่อง: {title}
logline: {logline}
ฮุกตอนแรก: {hook}
ขนบของแนวนี้: {tropes}
สำนวนพูดของตัวละคร: {speech}
ตัวละครตั้งต้นที่ใช้ได้ (ปรับชื่อ อายุ และรายละเอียดให้เข้ากับเรื่องนี้): {cast_hint}
เขียนไบเบิลของซีรีส์นี้
- ตัวละครที่พูดได้ {n_cast} ตัว ต้องมีทุกคนที่ logline และฮุกข้างบนพูดถึง (เช่น คู่หมั้นหรือตัวร้ายที่ลงมือ) ชื่อเข้ากับแนวเรื่อง แต่ละตัวมีเป้าหมายและความลับของตัวเอง
- หน้าตาแต่ละตัวต่างกันชัดเจนในช็อตโคลสอัพ (อายุ ทรงผม เครื่องประดับ สีชุด) และใส่ชุดเดิมทุกตอน
- น้ำเสียงของแต่ละตัว (ภาษาอังกฤษสั้นๆ เช่น calm low man's voice) ใช้เหมือนเดิมทุกตอน
- ความลับใหญ่ของเรื่อง 2-3 ข้อ และตอนที่จะเฉลย
- สถานที่ประจำ 3-5 แห่ง ที่ใช้ซ้ำได้ทั้งซีซัน
ข้อห้าม: {taboo}
ตอบตามรูปแบบนี้เท่านั้น:
TITLE_START
(ชื่อเรื่อง)
TITLE_END
LOGLINE_START
(logline 1-2 ประโยค)
LOGLINE_END
WORLD_START
(กติกาของโลกในเรื่อง 3-5 ข้อ บรรทัดละข้อ)
WORLD_END
CAST_START
(ตัวละครละบรรทัด รูปแบบ: รหัส || ชื่อ || บทบาท/นิสัย || เพศ ญ/ช || เป้าหมายและความลับ || English look: nationality, age, face, hair, outfit || English voice
 ตัวอย่าง: A || {ex_name} || {ex_role} || ญ || อยากล้างมลทินให้แม่ แอบรู้ว่าใครวางยา || {ex_look} || {ex_voice})
CAST_END
SECRETS_START
(บรรทัดละข้อ รูปแบบ: ความลับ || ตอนที่เฉลย)
SECRETS_END
LOCATIONS_START
(บรรทัดละแห่ง รูปแบบ: L1 || ชื่อสถานที่ภาษาไทย || English description: place, architecture, props, time of day, lighting, colour palette)
LOCATIONS_END"""

OUTLINE = """ต่อจากไบเบิลของ "{title}" ข้างบน วางโครงทั้งซีซัน {episodes} ตอน ตามบันไดเรื่องของแนวนี้
{ladder}
- แต่ละตอนมี เป้า (ตัวเอกต้องการอะไรในตอนนี้) จุดพลิก และปมค้างตอนจบที่ทำให้ต้องดูตอนต่อไป
- ตอนถัดไปต้องคลี่ปมค้างของตอนก่อนภายใน 10 วินาทีแรก
- เฉลยความลับตามตอนที่กำหนดในไบเบิล
ตัวละคร: {roster}
ตอบตามรูปแบบนี้เท่านั้น:
OUTLINE_START
(ตอนละบรรทัด รูปแบบ: ตอนที่ || ชื่อตอน || เป้า || จุดพลิก || ปมค้าง)
OUTLINE_END"""

EPISODE = """เขียนบทซีรีส์สั้นแนวตั้ง "{title}" ตอนที่ {n} จาก {episodes} ตอน ภาษาไทย ยาวประมาณ {seconds} วินาที ทั้งหมด {shots} ช็อต
แนว: {label} ({era}) ให้อารมณ์เหมือนดูซีรีส์จริง
กฎของแนวนี้: {pacing}
สำนวนพูด: {speech}
เรื่องของซีรีส์: {logline}
กติกาของโลก: {world}
ตัวละคร (ใช้แค่นี้ ห้ามเพิ่มตัวละครที่พูดได้):
{roster}
สถานที่ประจำ (ใช้รหัสเดิม):
{places}
{story}
โครงของตอนนี้: เป้า: {goal} | จุดพลิก: {twist} | ปมค้างตอนจบ: {cliff}
{idea}
กฎจังหวะ (สำคัญที่สุด):
- ช็อต 1 เป็น HOOK ประโยคสั้น 20-45 ตัวอักษร พูดจบใน 3 วินาที ทำให้คนหยุดเลื่อนทันที
- ความขัดแย้งต้องมาภายในช็อต 2-3
- มีจุดพลิก (TWIST) ทุก 2-3 ช็อต
- ช็อตสุดท้ายเป็น CLIFF จบค้างให้อยากดูตอนต่อไป
- ช็อตอื่นพูด 1-2 ประโยค 40-90 ตัวอักษร (พูดจบใน 8 วินาที) ช็อตละ 1 คนพูด
- มุมกล้อง 1 แบบต่อช็อต: CU (โคลสอัพหน้า) ECU (โคลสอัพตา/ปาก) MCU (ครึ่งตัว) OTS (ข้ามไหล่คนฟัง เห็นหน้าคนพูด) TWO (สองคนในเฟรม) WIDE (มุมกว้างเห็นสถานที่)
  คนพูดต้องเห็นหน้าชัดทุกช็อต หันหน้าเข้ากล้อง ช็อตแรกของแต่ละสถานที่ใช้ WIDE หรือ MCU จุดสำคัญใช้ CU หรือ ECU มีสองคนในเฟรมได้ไม่เกิน 4 ช็อต
- ใช้สถานที่ 1-3 แห่งต่อตอน ช่วงเวลาและแสงเหมือนเดิมทั้งตอน
- คำเด็ด = 1 คำหรือวลีสั้นที่อยู่ในประโยคนั้นจริง
- เสียงประกอบเลือกจาก: impact boom whoosh shutter riser stinger heartbeat gong ting pop boing taiko glitch sparkle หรือ - ถ้าไม่ต้องมี
- เขียนตัวเลขเป็นคำอ่าน {rules}
ตอบตามรูปแบบนี้เท่านั้น:
TITLE_START
(ชื่อตอนสั้นๆ)
TITLE_END
HOOK_START
(พาดหัวบนภาพปก 1 บรรทัด รูปแบบ: เกริ่นสั้น | ประโยคหลักครอบคำเด็ด 1 คำด้วย [ ] | ประโยคตอบ)
HOOK_END
LOCATIONS_START
(เฉพาะสถานที่ใหม่ที่ไม่มีในรายการข้างบน ถ้าไม่มีให้ตอบ - รูปแบบ: L{next_loc} || ชื่อสถานที่ภาษาไทย || English description)
LOCATIONS_END
SHOTS_START
(ช็อตละบรรทัด 10 ช่อง รูปแบบ: คนพูด || ประโยคที่พูด || ทุกคนในเฟรม คั่นด้วย , || สถานที่ || มุมกล้อง || จังหวะ HOOK/SETUP/CONFLICT/TWIST/CLIFF || อารมณ์ || คำเด็ด || เสียงประกอบ || English: action, expression, where they stand
 ตัวอย่าง: {example})
SHOTS_END
SUMMARY_START
(สรุปเหตุการณ์ในตอนนี้ 3-4 ประโยค)
SUMMARY_END
CLIFF_START
(ปมค้างตอนจบ 1 ประโยค)
CLIFF_END
CAPTION_START
(แคปชันโพสต์ 1-2 บรรทัด ชวนคอมเมนต์ + แฮชแท็ก 3-5 อัน)
CAPTION_END"""

REPAIR = """บางบรรทัดในบล็อก SHOTS ของคำตอบที่แล้วอ่านไม่ได้ เพราะไม่ครบ 10 ช่องหรือไม่ได้คั่นด้วย ||
{bad}
ส่งบล็อก SHOTS ใหม่ทั้งหมด ({shots} ช็อต) ช็อตละบรรทัด 10 ช่องคั่นด้วย || ตามรูปแบบเดิม:
คนพูด || ประโยคที่พูด || ทุกคนในเฟรม || สถานที่ || มุมกล้อง || จังหวะ || อารมณ์ || คำเด็ด || เสียงประกอบ || English: action
SHOTS_START
(บรรทัดของช็อต)
SHOTS_END"""

DOCTOR = """ตรวจบทตอนนี้แล้ว ยังผิดกฎข้อต่อไปนี้:
{problems}
แก้บทให้ผ่านทุกข้อ โดยคงเรื่องเดิม ตัวละครเดิม และรูปแบบ 10 ช่องเดิม
ส่งบล็อก SHOTS ที่แก้แล้วทั้งหมด และบอกสิ่งที่แก้:
SHOTS_START
(บรรทัดของช็อต)
SHOTS_END
FIXNOTES_START
(สิ่งที่แก้ บรรทัดละข้อ)
FIXNOTES_END"""

LOOKS = """ซีรีส์สั้นแนวตั้ง "{title}" แนว {label} ({era})
เรื่อง: {logline}
ตัวละครเดิม (หน้าตา | น้ำเสียง ที่ใช้ถ่ายอยู่แล้ว):
{roster}
ตัวละครใหม่ที่ต้องเพิ่มเข้าเรื่อง:
{people}
เขียนหน้าตาและน้ำเสียงภาษาอังกฤษของตัวละครใหม่ทุกตัว ให้เข้ากับยุคและภาพของตัวละครเดิม
- หน้าตา: สัญชาติ อายุ รูปหน้า ทรงผม เครื่องประดับ ชุด ต้องต่างจากตัวละครเดิมชัดเจนในช็อตโคลสอัพ (โดยเฉพาะสีชุดและทรงผม) และใส่ชุดเดิมทุกตอน
- น้ำเสียง: ภาษาอังกฤษสั้นๆ ไม่ซ้ำกับตัวละครเดิม
- ถ้ามีคำใบ้จากผู้สร้าง ให้ทำตามคำใบ้
ข้อห้าม: {taboo}
ตอบตามรูปแบบนี้เท่านั้น:
LOOKS_START
(ตัวละครละบรรทัด รูปแบบ: รหัส || ชื่อ || English look: nationality, age, face, hair, outfit || English voice: ...
 ตัวอย่าง: {example})
LOOKS_END"""


def _join(xs, sep=" / "):
    return sep.join(x for x in xs if x)


def pitch(g, idea="", k=3):
    return PITCH.format(label=g["label"], era=ERA_TH.get(g.get("era"), ""), blurb=g.get("blurb", ""),
                        tropes=_join(g.get("tropes") or []), pacing=g.get("pacing", ""), k=k,
                        idea=(f"ไอเดียจากผู้สร้าง (ต้องใช้เป็นแกนของทุกแบบ): {idea.strip()}" if idea.strip()
                              else "ไอเดียตั้งต้นที่ใช้ได้: " + _join(g.get("seeds") or [], " | ")),
                        taboo=_join((g.get("taboo") or []) + [COMMON_RULES]))


MAX_CAST = 5  # faces cost meta.ai quota; a plot that names more people than the genre template still gets them all


def bible(g, p, episodes=8, seconds=110, n_cast=4):
    cast = g.get("cast") or []
    ex = cast[0] if cast else {"role": "นางเอก", "look": "woman, 24, long black hair, white blouse"}
    hint = _join([f"{c['role']} ({c['look']})" for c in cast], " ; ")
    return BIBLE.format(label=g["label"], era=ERA_TH.get(g.get("era"), ""), episodes=episodes, seconds=seconds,
                        title=p.get("title", ""), logline=p.get("logline", ""), hook=p.get("hook", ""),
                        tropes=_join(g.get("tropes") or []), speech=g.get("speech", ""), cast_hint=hint or "-",
                        n_cast=n_cast if n_cast >= MAX_CAST else f"{n_cast}-{MAX_CAST}", taboo=_join((g.get("taboo") or []) + [COMMON_RULES]),
                        ex_name="หลินเยว่" if g.get("group") == "จีน" else "แพรวา", ex_role=ex["role"],
                        ex_look=ex["look"],
                        ex_voice=(g.get("voices") or {}).get("lead_f") or "clear young woman's voice")


def outline(g, sr, episodes=8):
    ladder = "\n".join(f"ตอน {i + 1}: {x}" for i, x in enumerate(g.get("ladder") or []))
    return OUTLINE.format(title=sr.get("title", ""), episodes=episodes, ladder=ladder or "-",
                          roster=_join([f"{c['code']} {c['name']} ({c.get('role', '')})" for c in sr.get("cast") or []],
                                       ", "))


def episode(g, sr, n, idea="", example=None):
    o = next((x for x in sr.get("outline") or [] if int(x.get("n") or 0) == n), {}) or {}
    roster = "\n".join(f"- {c['code']}: {c['name']} — {c.get('role', '')}"
                       + (f" (เป้าหมาย/ความลับ: {c['secret']})" if c.get("secret") else "") for c in sr.get("cast") or [])
    locs = sr.get("locs") or {}
    places = "\n".join(f"- {k}: {v.get('name', '')} — {v.get('desc', '')}" for k, v in sorted(locs.items())) or "- (ยังไม่มี)"
    nums = [int(k[1:]) for k in locs if k[1:].isdigit()]
    done = [e for e in sr.get("episodes") or [] if e.get("n", 0) < n and e.get("summary")]
    if done:
        story = "เรื่องที่ผ่านมา:\n" + "\n".join(f"ตอนที่ {e['n']} {e.get('title', '')}: {e['summary']}" for e in done[-4:])
        last = done[-1]
        if last.get("cliff"):
            story += f"\nปมค้างจากตอนที่ {last['n']} (ต้องคลี่ใน 1-2 ช็อตแรกของตอนนี้): {last['cliff']}"
    else:
        story = "นี่คือตอนแรก: เปิดด้วยฮุกที่แรงที่สุด แล้วบอกให้รู้ว่าใครเป็นใคร ต้องการอะไร"
        if sr.get("pitch", {}).get("hook"):
            story += f"\nฮุกตอนแรกที่วางไว้: {sr['pitch']['hook']}"
    secrets = [s for s in (sr.get("bible") or {}).get("secrets") or [] if int(s.get("ep") or 0) == n]
    if secrets:
        story += "\nตอนนี้ต้องเฉลย: " + _join([s["text"] for s in secrets])
    cast = sr.get("cast") or [{"code": "A", "name": "ตัวเอก"}]
    ex = example or (f"{cast[0]['code']} || เจ้าคิดว่าข้าจะยอมตายซ้ำสองหรือ || {cast[0]['code']} || "
                     f"{next(iter(sorted(locs)), 'L1')} || CU || HOOK || เย็นชา || ตายซ้ำสองหรือ || impact || "
                     "English: cold stare into the camera, candlelight on her face, standing by the window")
    tgt = sr.get("targets") or {}
    return EPISODE.format(title=sr.get("title", ""), n=n, episodes=tgt.get("episodes", 8),
                          seconds=tgt.get("seconds") or sr.get("seconds") or 110,
                          shots=tgt.get("shots") or sr.get("shots") or 15, label=g["label"],
                          era=ERA_TH.get(g.get("era"), ""), pacing=g.get("pacing", ""), speech=g.get("speech", ""),
                          logline=(sr.get("bible") or {}).get("logline") or sr.get("world", ""),
                          world=_join((sr.get("bible") or {}).get("world") or []) or "-", roster=roster,
                          places=places, story=story, goal=o.get("goal") or "-", twist=o.get("twist") or "-",
                          cliff=o.get("cliff") or "-",
                          idea=f"สิ่งที่ผู้สร้างอยากให้เกิดในตอนนี้: {idea.strip()}" if idea.strip() else "",
                          rules=COMMON_RULES, next_loc=(max(nums) + 1) if nums else 1, example=ex)


def repair(bad, shots):
    return REPAIR.format(bad="\n".join(f"- {b[:160]}" for b in bad[:8]), shots=shots)


def doctor(problems):
    return DOCTOR.format(problems="\n".join(f"- {p}" for p in problems))


def cast_more(g, sr, people):
    """meta.ai writes the English look and voice of characters added after the bible (people: their cast rows,
    with the owner's Thai hints if any). The cast that is already filmed is shown so the newcomer looks different."""
    have = [c for c in sr.get("cast") or [] if c.get("look") and not c.get("look_pending")]
    roster = "\n".join(f"- {c['code']} {c['name']} ({c.get('role', '')}): {c['look']} | {c.get('voice', '')}"
                       for c in have) or "- (ยังไม่มี)"
    sex = {"f": "ผู้หญิง", "m": "ผู้ชาย"}
    rows = []
    for c in people:
        bits = [f"- {c['code']}: {c['name']}", c.get("role") or "ตัวละครในเรื่อง", sex.get(c.get("gender"), "")]
        if c.get("secret"):
            bits.append(f"เป้าหมาย/ความลับ: {c['secret']}")
        if c.get("look_hint"):
            bits.append(f"คำใบ้หน้าตา: {c['look_hint']}")
        if c.get("voice_hint"):
            bits.append(f"คำใบ้น้ำเสียง: {c['voice_hint']}")
        rows.append(" — ".join(b for b in bits if b))
    nat = next((c["look"].split()[0] for c in have if c["look"].split()), "")  # "Chinese", "Thai"
    first = people[0]
    who = {"f": "woman", "m": "man"}.get(first.get("gender"), "person")
    ex = (f"{first['code']} || {first['name']} || English look: {(nat + ' ') if nat else ''}{who}, <age>, <face>, "
          "<hair>, <outfit and its colour> || English voice: <voice>")
    return LOOKS.format(title=sr.get("title", ""), label=g["label"], era=ERA_TH.get(g.get("era"), ""),
                        logline=(sr.get("bible") or {}).get("logline") or sr.get("world") or "-", roster=roster,
                        people="\n".join(rows), taboo=_join((g.get("taboo") or []) + [COMMON_RULES]), example=ex)
