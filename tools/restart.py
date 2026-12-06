"""Restart SORADADAUTO (server + its Chrome) and write every step to logs/restart.log.

If a restart hangs, the last line of logs/restart.log says which step it was stuck on. The server itself writes
logs/activity-YYYYMMDD.log and logs/running.json, and on boot starts again any clip batch or product fetch that the
restart cut off.

  python tools/restart.py            refuse if a clip is being made (say so and stop)
  python tools/restart.py --wait     wait until no clip is being made, then restart
  python tools/restart.py --force    restart now; the cut-off clip batch is resumed after boot
  python tools/restart.py --keep-chrome   restart only the server, leave Chrome open
"""
import json, os, subprocess, sys, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
B = "http://127.0.0.1:5177"
LOG = os.path.join(ROOT, "logs", "restart.log")
RUN_ID = time.strftime("%Y%m%d-%H%M%S")


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{RUN_ID}] {msg}"
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def get(path, timeout=15):
    return json.loads(urllib.request.urlopen(B + path, timeout=timeout).read())


def note(msg):  # also lands in the server's own activity log, if the server is answering
    try:
        req = urllib.request.Request(B + "/api/activity/note", data=json.dumps({"kind": "server", "msg": msg}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass


def busy_clip(a):
    lanes = a.get("lanes")
    if lanes is None:  # older server shows only one task, so a clip may hide behind it: treat any work as busy
        return [a["running"]] if a.get("running") or a.get("queued") else []
    return [x for x in lanes if x.get("lane") == "clip"]


def wait_until(what, test, limit, every=3):
    t0 = time.time()
    last = 0
    while time.time() - t0 < limit:
        if test():
            log(f"  ✓ {what} ({time.time() - t0:.0f} วิ)")
            return True
        if time.time() - last > 15:
            log(f"  … รอ {what} ({time.time() - t0:.0f}/{limit} วิ)")
            last = time.time()
        time.sleep(every)
    log(f"  ✗ ค้าง: {what} เกิน {limit} วิ")
    return False


def main():
    args = set(sys.argv[1:])
    log("=== เริ่มรีสตาร์ท " + " ".join(sorted(args)))

    log("1/6 ดูงานที่กำลังทำ")
    try:
        a = get("/api/activity")
        log(f"  server pid {a.get('pid', '?')} · กำลังทำ: "
            + (", ".join(f"{x.get('lane', '?')}:{x.get('label')} {x.get('batch') or ''} ({x.get('last', '')[:60]})"
                         for x in (a.get("lanes") or ([a["running"]] if a.get("running") else []))) or "ว่าง")
            + f" · รอคิว: {a.get('queued') or '-'}")
        clip = busy_clip(a)
        if clip and "--wait" in args:
            log("  กำลังทำคลิปอยู่ — รอให้ว่างก่อน (--wait)")
            while busy_clip(get("/api/activity")):
                time.sleep(30)
            log("  ✓ ช่องทำคลิปว่างแล้ว")
        elif clip and "--force" not in args:
            log("  ✗ หยุด: กำลังทำคลิปอยู่ ใช้ --wait เพื่อรอ หรือ --force เพื่อรีสตาร์ทเลย (จะทำต่อให้หลังเปิดใหม่)")
            return 2
        note(f"รีสตาร์ท {RUN_ID} — กำลังปิดเซิร์ฟเวอร์")
    except Exception as e:
        log(f"  เซิร์ฟเวอร์ไม่ตอบ ({e}) — ข้ามไปขั้นถัดไป")

    log("2/6 ปิดเซิร์ฟเวอร์ (app.py)")
    ps = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object { $_.CommandLine -match 'app\\.py' } | "
          "ForEach-Object { $_.ProcessId; Stop-Process -Id $_.ProcessId -Force }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], cwd=ROOT, capture_output=True, text=True, timeout=60)
    log(f"  ปิด pid: {' '.join(r.stdout.split()) or '(ไม่มี)'}")

    import meta
    if "--keep-chrome" in args:
        log("3/6 ไม่ปิด Chrome (--keep-chrome)")
    else:
        log("3/6 ปิด Chrome ของโปรแกรม")
        meta._close_chrome()
        wait_until("Chrome ปิดหมด", lambda: not meta._profile_chrome_pids(), 60)

    log("4/6 เปิดเซิร์ฟเวอร์ (start.bat)")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$env:AC_NOBROWSER='1'; Start-Process -FilePath 'start.bat' -WindowStyle Minimized"], cwd=ROOT, timeout=60)

    def up():
        try:
            get("/api/activity", timeout=5)
            return True
        except Exception:
            return False
    if not wait_until("เซิร์ฟเวอร์ตอบ", up, 180):
        return 1

    log("5/6 รอ Chrome (CDP 9333)")
    wait_until("Chrome พร้อม", meta._cdp_up, 120)

    log("6/6 งานที่ทำต่อหลังเปิดใหม่")
    a = get("/api/activity")
    for e in a.get("feed") or []:
        if e.get("kind") == "server":
            log(f"  {e.get('msg')}")
    log(f"  server pid {a.get('pid')} · กำลังทำ: "
        + (", ".join(f"{x['lane']}:{x['label']} {x.get('batch') or ''}" for x in a.get("lanes") or []) or "ว่าง"))
    log("=== รีสตาร์ทเสร็จ")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"✗ ผิดพลาด: {e!r}")
        sys.exit(1)
