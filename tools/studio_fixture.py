"""Give this checkout the installed app's data for the studio dev server (tools/studio_dev.py), without touching
the installed app.

  catalog.db         SQLite backup API (a consistent copy even while the app writes)
  series/ models/    copied
  batches/ jobs/     hard-linked file by file: same disk, no extra space; new files written here stay here
  --copy JOB ...     these jobs get real copies instead, for test renders that may rewrite files in place

Usage: python tools/studio_fixture.py [--live C:\\Users\\com\\SORADADAUTO\\app] [--copy drama-...-ep01 ...]"""
import argparse, os, shutil, sqlite3, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def link_tree(src, dst, copy=False):
    n = 0
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        out = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(out, exist_ok=True)
        for f in files:
            s, d = os.path.join(root, f), os.path.join(out, f)
            if os.path.exists(d):
                continue
            if copy:
                shutil.copy2(s, d)
            else:
                try:
                    os.link(s, d)
                except OSError:
                    shutil.copy2(s, d)
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", default=r"C:\Users\com\SORADADAUTO\app")
    ap.add_argument("--copy", nargs="*", default=[])
    a = ap.parse_args()
    live = os.path.abspath(a.live)
    if os.path.normcase(live) == os.path.normcase(HERE):
        sys.exit("--live is this checkout")
    src = sqlite3.connect(f"file:{os.path.join(live, 'catalog.db')}?mode=ro", uri=True)
    dst = sqlite3.connect(os.path.join(HERE, "catalog.db"))
    src.backup(dst)
    dst.close()
    src.close()
    print("catalog.db copied")
    for d in ("series", "models"):
        if os.path.isdir(os.path.join(live, d)):
            print(d, link_tree(os.path.join(live, d), os.path.join(HERE, d), copy=True), "files copied")
    for d in ("batches", "jobs"):
        if not os.path.isdir(os.path.join(live, d)):
            continue
        n = 0
        for name in os.listdir(os.path.join(live, d)):
            s = os.path.join(live, d, name)
            t = os.path.join(HERE, d, name)
            if os.path.isdir(s):
                n += link_tree(s, t, copy=name in a.copy)
            elif not os.path.exists(t):
                os.makedirs(os.path.dirname(t), exist_ok=True)
                shutil.copy2(s, t)
        print(d, n, "files linked/copied")
    for f in ("library.json", "pages.json"):
        if os.path.exists(os.path.join(live, f)) and not os.path.exists(os.path.join(HERE, f)):
            shutil.copy2(os.path.join(live, f), os.path.join(HERE, f))


if __name__ == "__main__":
    main()
