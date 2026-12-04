# Use SORADADAUTO from other computers/phones on the same Wi-Fi: this machine does all the work, the others
# only open the web page. Off by default. When on, the server listens on the LAN, every request from another
# device must log in with a password, and only private (home/office network) addresses are let in.
# Settings live outside the repo: %LOCALAPPDATA%\autoclip\lan.json (password hash + session key).
import ipaddress, json, os, secrets, socket

from urllib.parse import urlsplit

from flask import redirect, request, session
from werkzeug.security import check_password_hash, generate_password_hash

CFG = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "autoclip", "lan.json")
PORT = int(os.environ.get("AC_PORT") or 5177)
OPEN = {"/login", "/api/login", "/favicon.ico"}  # reachable before logging in


def load():
    try:
        return json.load(open(CFG, encoding="utf-8"))
    except Exception:
        return {}


def save(cfg):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    json.dump(cfg, open(CFG, "w", encoding="utf-8"), indent=1)


def enabled():
    c = load()
    return bool(c.get("enabled") and c.get("pw_hash"))


def host():
    return "0.0.0.0" if enabled() else "127.0.0.1"


def addresses():
    """This machine's LAN addresses (what the other devices type in)."""
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))  # no packet is sent: picks the interface that faces the router
        main = s.getsockname()[0]
        s.close()
        return [f"http://{main}:{PORT}"]  # the others are virtual adapters (WSL, Hyper-V, VPN)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return [f"http://{ip}:{PORT}" for ip in sorted(ips) if ipaddress.ip_address(ip).is_private
            and not ipaddress.ip_address(ip).is_loopback]


def is_local():
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


def setup(app):
    cfg = load()
    if not cfg.get("secret"):
        cfg["secret"] = secrets.token_hex(32)
        save(cfg)
    app.secret_key = cfg["secret"]
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30)

    @app.before_request
    def _guard():
        # Another website open in the browser must not be able to send commands here (CSRF, DNS rebinding).
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            return {"error": "คำสั่งต้องมาจากหน้า SORADADAUTO เท่านั้น"}, 403
        if is_local():
            if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
                return {"error": "forbidden host"}, 403
            return None
        try:
            if not ipaddress.ip_address(request.remote_addr or "").is_private:
                return "ใช้ได้เฉพาะเครื่องในวง Wi-Fi/LAN เดียวกัน", 403
        except ValueError:
            return "forbidden", 403
        if request.path.startswith("/api/lan"):
            return {"error": "ตั้งค่านี้ได้จากเครื่องหลักเท่านั้น"}, 403
        if session.get("ok") or request.path in OPEN:
            return None
        if request.path.startswith("/api/"):
            return {"error": "ต้องล็อกอินก่อน"}, 401
        return redirect("/login?next=" + request.path)

    @app.get("/login")
    def _login_page():
        return LOGIN_HTML

    @app.post("/api/login")
    def _login():
        pw = (request.get_json(force=True, silent=True) or request.form or {}).get("password", "")
        h = load().get("pw_hash")
        if not (h and check_password_hash(h, pw)):
            return {"error": "รหัสผ่านไม่ถูก"}, 401
        session.permanent = True
        session["ok"] = True
        return {"ok": True}

    @app.get("/api/lan")
    def _lan_get():
        c = load()
        return {"enabled": bool(c.get("enabled")), "has_password": bool(c.get("pw_hash")),
                "listening": host() == "0.0.0.0", "urls": addresses()}

    @app.post("/api/lan")
    def _lan_set():
        a = request.get_json(force=True)
        c = load()
        if a.get("password"):
            if len(a["password"]) < 6:
                return {"error": "รหัสผ่านอย่างน้อย 6 ตัว"}, 400
            c["pw_hash"] = generate_password_hash(a["password"])
            c["secret"] = secrets.token_hex(32)  # new password: log every other device out
        if "enabled" in a:
            if a["enabled"] and not c.get("pw_hash"):
                return {"error": "ตั้งรหัสผ่านก่อน"}, 400
            c["enabled"] = bool(a["enabled"])
        save(c)
        return {"ok": True, "restart": True, "urls": addresses()}


LOGIN_HTML = """<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SORADADAUTO · เข้าสู่ระบบ</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f6f3ee;font:16px system-ui,sans-serif;color:#222}
form{background:#fff;padding:28px 24px;border-radius:16px;box-shadow:0 6px 24px rgba(0,0,0,.08);width:min(340px,calc(100vw - 32px))}
h1{margin:0 0 4px;font-size:22px}h1 b{color:#e4572e}p{margin:0 0 18px;color:#777;font-size:14px}
input{width:100%;box-sizing:border-box;padding:12px;border:1px solid #ddd;border-radius:10px;font-size:16px}
button{margin-top:12px;width:100%;padding:12px;border:0;border-radius:10px;background:#e4572e;color:#fff;font-size:16px;font-weight:600}
.err{color:#c62828;font-size:14px;margin-top:10px;min-height:18px}</style></head><body>
<form onsubmit="go(event)"><h1>SORADAD<b>AUTO</b></h1><p>ใส่รหัสผ่านที่ตั้งไว้บนเครื่องหลัก</p>
<input type="password" id="pw" autofocus placeholder="รหัสผ่าน"><button>เข้าใช้งาน</button><div class="err" id="err"></div></form>
<script>async function go(e){e.preventDefault();
const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:document.getElementById('pw').value})});
if(r.ok){const n=new URLSearchParams(location.search).get('next')||'/';let u;try{u=new URL(n,location.origin)}catch(_){}
location.href=u&&u.origin===location.origin?u.href:'/';}
else{document.getElementById('err').textContent=(await r.json().catch(()=>({}))).error||'เข้าไม่ได้';}}</script></body></html>"""
