"""What the studio needs from the old code, checked once at start.

The studio wraps three things (drama.render, drama.step, the drama_episode view) and calls a few helpers. An
upstream merge can rename or reshape them; when that happens the matching wrapper is simply not installed and the
problem is printed, instead of the studio breaking the app."""
import inspect

NEEDS_G = ("tasks", "q", "_note", "_Feed", "job_dir", "KIND_TH", "LOG_DIR", "RUNNING", "_queue", "JOBS", "HERE")

# module.function -> the parameter names it must start with
SIGNATURES = {
    "drama.render": ["d", "ep", "clips", "log"],
    "drama.step": ["job_dir", "a", "log"],
    "drama.load_series": ["sid"],
    "drama.save_series": ["sr"],
    "drama.list_series": [],
    "pipeline.duration": ["path"],
    "pipeline.load_whisper": [],
    "pipeline.face_spans": ["video", "times"],
    "meta.gen_video": ["prompt", "out_dir"],
    "meta.gen_videos": ["prompts", "out_dir"],
}
VIEWS = ("index", "drama_episode")

# which wrapper depends on which names (see wraps.py)
DEPENDS = {
    "fit_drama_render": ["drama.render"],
    "drama_engine2": ["drama.step", "drama.load_series"],
    "episode_guard": ["view:drama_episode", "drama.load_series"],
    "quota": ["meta.gen_video", "meta.gen_videos"],
    "studio_home": ["view:index"],
}


def _params(fn):
    try:
        return list(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        return None


def check(g, app):
    """Return a list of problems (empty when everything the studio wraps is where it expects)."""
    import importlib
    problems, broken = [], set()
    for n in NEEDS_G:
        if n not in g:
            problems.append(f"app.py has no {n}")
    for full, want in SIGNATURES.items():
        mod, name = full.split(".")
        try:
            fn = getattr(importlib.import_module(mod), name)
        except Exception as e:
            problems.append(f"{full} missing ({e})")
            broken.add(full)
            continue
        got = _params(fn)
        if got is None or got[:len(want)] != want:
            problems.append(f"{full} signature changed: {got} (expected to start with {want})")
            broken.add(full)
    for v in VIEWS:
        if v not in app.view_functions:
            problems.append(f"view {v} missing")
            broken.add("view:" + v)
    check.broken = broken
    return problems


check.broken = set()


def ok(wrapper):
    """True when every name the wrapper depends on passed check()."""
    return not any(d in check.broken for d in DEPENDS.get(wrapper, []))
