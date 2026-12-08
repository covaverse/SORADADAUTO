"""The Studio UI modules: every menu entry has a page module, every named import exists in the module it comes
from, and every module parses (node --check, when node is installed). A page whose module fails to load only shows
"can't open this page", so these catch it before the owner does.
Run from the app folder:  python -m unittest discover -s studio/tests -t ."""
import os, re, shutil, subprocess, tempfile, unittest

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui")


def read(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


def modules():
    return sorted(n for n in os.listdir(UI) if n.endswith(".js"))


def exported(src):
    names = set(re.findall(r"^export\s+(?:async\s+)?(?:function\*?|const|let|var|class)\s+([A-Za-z_$][\w$]*)", src, re.M))
    for group in re.findall(r"^export\s*\{([^}]*)\}", src, re.M):
        for part in group.split(","):
            part = part.strip()
            if part:
                names.add(part.split(" as ")[-1].strip())
    if re.search(r"^export\s+default\b", src, re.M):
        names.add("default")
    return names


class Modules(unittest.TestCase):
    def test_every_menu_entry_has_a_module(self):
        src = read("app.js")
        table = src[src.index("export const PAGES"):src.index("const DOCK")]
        entries = re.findall(r"\{\s*id:\s*'([\w-]+)'([^}]*)\}", table)
        self.assertGreaterEqual(len(entries), 14)
        for pid, rest in entries:
            mod = re.search(r"mod:\s*'([\w-]+)'", rest)
            name = (mod.group(1) if mod else pid) + ".js"
            with self.subTest(page=pid):
                self.assertTrue(os.path.isfile(os.path.join(UI, name)), f"menu entry {pid} has no {name}")
                self.assertIn("default", exported(read(name)), f"{name} has no default export")

    def test_named_imports_exist(self):
        for name in modules():
            src = read(name)
            for names, target in re.findall(r"^import\s*\{([^}]*)\}\s*from\s*'\./([\w-]+\.js)'", src, re.M):
                have = exported(read(target))
                for n in (x.strip().split(" as ")[0].strip() for x in names.split(",")):
                    if n:
                        with self.subTest(module=name, name=n):
                            self.assertIn(n, have, f"{name} imports {n} from {target}, which does not export it")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_modules_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in modules():
                path = os.path.join(tmp, name[:-3] + ".mjs")
                shutil.copyfile(os.path.join(UI, name), path)
                r = subprocess.run(["node", "--check", path], capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=60)
                with self.subTest(module=name):
                    self.assertEqual(r.returncode, 0, (r.stderr or r.stdout)[-800:])


if __name__ == "__main__":
    unittest.main()
