"""The pacing rules of an episode, checked in code. Problems go back to meta.ai's chat (prompts.DOCTOR) as plain
Thai sentences; a script that passes is never sent back (a "fix" of a good script only makes it worse)."""

HOOK_MIN, HOOK_MAX = 14, 55      # asked for 20-45 characters; a little slack before calling it broken
LINE_MAX = 100                   # about 8 seconds of speech
TWIST_GAP = 5                    # most shots in a row without a twist
TWO_MAX = 4                      # shots with two people in frame


def lint(shots, codes, target=None):
    out = []
    if not shots:
        return ["ไม่มีช็อตเลย"]
    s0 = shots[0]
    if s0.get("beat") != "HOOK":
        out.append("ช็อต 1 ต้องเป็น HOOK")
    n0 = len(s0.get("line") or "")
    if not HOOK_MIN <= n0 <= HOOK_MAX:
        out.append(f"ประโยคของช็อต 1 (HOOK) ต้องยาว 20-45 ตัวอักษร ตอนนี้ {n0} ตัวอักษร")
    if len(shots) >= 4 and not any(s.get("beat") in ("CONFLICT", "TWIST") for s in shots[1:3]):
        out.append("ความขัดแย้งต้องเริ่มภายในช็อต 2-3 (ใส่จังหวะ CONFLICT หรือ TWIST ในช็อต 2 หรือ 3)")
    gap, start = 0, 1
    for k, s in enumerate(shots[1:], 2):
        if s.get("beat") in ("TWIST", "CLIFF"):
            gap, start = 0, k + 1
            continue
        gap += 1
        if gap > TWIST_GAP:
            out.append(f"ช็อต {start}-{k} ยาวเกินไปโดยไม่มีจุดพลิก ใส่ TWIST ทุก 2-3 ช็อต")
            gap, start = 0, k + 1
    if len(shots) > 1 and shots[-1].get("beat") != "CLIFF":
        out.append(f"ช็อตสุดท้าย (ช็อต {len(shots)}) ต้องเป็น CLIFF จบค้างให้อยากดูตอนต่อไป")
    long_ = [str(k) for k, s in enumerate(shots, 1) if k > 1 and len(s.get("line") or "") > LINE_MAX]
    if long_:
        out.append(f"ประโยคของช็อต {', '.join(long_)} ยาวเกิน 90 ตัวอักษร พูดไม่จบใน 8 วินาที ให้ตัดให้สั้นลง")
    stray = sorted({s["who"] for s in shots if s.get("who") not in codes})
    if stray:
        out.append(f"มีคนพูดที่ไม่อยู่ในรายชื่อตัวละคร: {', '.join(stray)}")
    two = sum(1 for s in shots if len(s.get("in") or []) > 1)
    if two > TWO_MAX:
        out.append(f"มีช็อตที่มีหลายคนในเฟรม {two} ช็อต ให้เหลือไม่เกิน {TWO_MAX} ช็อต ที่เหลือเป็นช็อตคนเดียว")
    if target and len(shots) < max(5, int(target * 0.7)):
        out.append(f"บทมีแค่ {len(shots)} ช็อต ต้องมีประมาณ {target} ช็อต")
    out += _place_jumps(shots)
    return out


def _place_jumps(shots, within=3):
    """A character seen at one place, then elsewhere, then back at the first place within a few shots: the same
    scene got split across two places (the rebirth pilot had the heroine answer the prince 'in his study' between
    two bridal-chamber shots)."""
    out, seen = [], {}
    for k, s in enumerate(shots, 1):
        loc = s.get("loc")
        if not loc:
            continue
        for code in {s.get("who")} | set(s.get("in") or []):
            if not code:
                continue
            hist = seen.setdefault(code, [])
            away = hist[-1][0] if hist else 0
            if len(hist) >= 2 and hist[-1][1] != loc and hist[-2][1] == loc \
                    and k - away <= within and away - hist[-2][0] <= within:
                msg = (f"ช็อต {away} พาตัวละคร {code} ไปอยู่ {hist[-1][1]} ระหว่างช็อต {hist[-2][0]} กับ {k} ที่อยู่ {loc} "
                       f"ถ้าเป็นฉากเดียวกันให้ช็อต {away} อยู่ {loc} ด้วย")
                if msg not in out:
                    out.append(msg)
            hist.append((k, loc))
    return out


def better(old_shots, new_shots, codes, target=None):
    """Keep meta.ai's fix only when it breaks fewer rules and did not lose shots."""
    if not new_shots or (target and len(new_shots) < min(len(old_shots), int(target * 0.7))):
        return False
    return len(lint(new_shots, codes, target)) < len(lint(old_shots, codes, target))
