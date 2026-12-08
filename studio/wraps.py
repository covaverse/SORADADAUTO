"""The only places the studio changes how old code behaves. Each wrapper is installed only when contract.check()
found its target unchanged; the original stays reachable as fn.__wrapped__.

fit_drama_render  drama.render: the finished episode is shrunk to settings.max_mb (44 MiB) so it can be posted
                  (Playwright refuses files over 50 MB); the full-quality file is kept as final_hq.mp4
quota             meta.gen_video / gen_videos / drama.ensure_face: count generations in the quota ledger
drama_engine2     drama.step: series made by the new story engine (engine: 2) run studio.story.engine.step
episode_guard     the "next episode" route answers 409 while the previous episode is unfinished
studio_home       / serves the new studio UI when settings.ui == "studio" (the old page stays at /classic)"""
import functools, re

from . import CTX, contract, settings

INSTALLED = []


def _wrap(mod, name, make):
    orig = getattr(mod, name)
    if getattr(orig, "_studio", False):
        return
    new = make(orig)
    functools.update_wrapper(new, orig)
    new._studio = True
    setattr(mod, name, new)


def install():
    import drama, meta
    if contract.ok("fit_drama_render"):
        _wrap(drama, "render", _fit_render)
        INSTALLED.append("fit_drama_render")
    if contract.ok("quota"):
        _wrap(meta, "gen_video", _count_one)
        _wrap(meta, "gen_videos", _count_many)
        if hasattr(drama, "ensure_face"):
            _wrap(drama, "ensure_face", _face_flag)
        INSTALLED.append("quota")
    if contract.ok("drama_engine2"):
        _wrap(drama, "step", _engine_step)
        INSTALLED.append("drama_engine2")
    app = CTX["app"]
    if contract.ok("episode_guard"):
        app.view_functions["drama_episode"] = _episode_guard(app.view_functions["drama_episode"])
        INSTALLED.append("episode_guard")
    if contract.ok("studio_home"):
        app.view_functions["index"] = _home(app.view_functions["index"])
        INSTALLED.append("studio_home")


# ---------- drama.render: fit the size budget ----------
def _fit_render(orig):
    def render(d, ep, clips, log=print):
        out, notes = orig(d, ep, clips, log)
        try:
            import os
            from .editkit import encode
            mb = int(settings.get("max_mb") or 44)
            r = encode.fit_mb(out, mb, keep="final_hq.mp4", log=log)
            if r:
                notes = list(notes or []) + [f"ย่อไฟล์จาก {r['before'] / encode.MIB:.0f} MB เหลือ "
                                             f"{r['after'] / encode.MIB:.0f} MB ให้โพสต์ได้ (ไฟล์เต็มอยู่ที่ "
                                             f"{os.path.basename(os.path.dirname(out))}/final_hq.mp4)"]
        except Exception as e:
            notes = list(notes or []) + [f"ย่อไฟล์ไม่ได้: {e}"]
        return out, notes
    return render


# ---------- meta.ai usage ledger ----------
LIMIT_RE = re.compile(r"reached your limit|quota limit", re.I)


def _count_one(orig):
    def gen_video(prompt, out_dir, prefix="Animate: ", *a, **kw):
        from . import quota
        try:
            inner = getattr(quota._T, "batch", False)
            quota.record(1, (prefix or "") + prompt, retry=inner)
        except Exception:
            pass
        try:
            return orig(prompt, out_dir, prefix, *a, **kw)
        except Exception as e:
            if LIMIT_RE.search(str(e)):
                quota.hit_limit()
            raise
    return gen_video


def _count_many(orig):
    def gen_videos(prompts, out_dir, prefix="Animate: ", *a, **kw):
        from . import quota
        import meta
        parallel = getattr(meta, "PARALLEL_SHOTS", False) and len(prompts) > 1
        if parallel:  # shots sent at once; a failed one is redone through gen_video and counted there as a retry
            for p in prompts:
                quota.record(1, (prefix or "") + p)
            quota._T.batch = True
        try:
            return orig(prompts, out_dir, prefix, *a, **kw)
        except Exception as e:
            if LIMIT_RE.search(str(e)):
                quota.hit_limit()
            raise
        finally:
            quota._T.batch = False
    return gen_videos


def _face_flag(orig):
    def ensure_face(model, d, log=print):
        from . import quota
        quota._T.face = True
        try:
            return orig(model, d, log)
        finally:
            quota._T.face = False
    return ensure_face


# ---------- drama.step: series from story engine v2 ----------
def _engine_step(orig):
    def step(job_dir, a, log=print):
        sr = None
        if a.get("series"):
            try:
                import drama
                sr = drama.load_series(a["series"])
            except Exception:
                sr = None
        if sr and sr.get("engine") == 2:
            from .story import engine
            return engine.step(job_dir, a, log, sr)
        return orig(job_dir, a, log)
    return step


# ---------- next-episode guard ----------
def _episode_guard(view):
    def drama_episode(sid):
        from flask import request
        a = request.get_json(force=True, silent=True) or {}
        if not a.get("n"):
            try:
                import drama
                sr = drama.load_series(sid)
                eps = sr.get("episodes") or []
                if eps and eps[-1].get("status") != "เสร็จ":
                    return {"error": f"ตอนที่ {eps[-1]['n']} ยังไม่เสร็จ ทำตอนนั้นให้จบก่อนเริ่มตอนใหม่",
                            "n": eps[-1]["n"]}, 409
            except Exception:
                pass
        return view(sid)
    return drama_episode


# ---------- / : the new studio UI ----------
def _home(view):
    def index():
        if settings.get("ui") == "studio":
            from . import routes
            return routes.studio_page()
        return view()
    return index
