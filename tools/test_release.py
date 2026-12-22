"""Testy tools/release.py na dočasné kopii repozitáře, bez sítě.

Použití: python3 -I -X utf8 tools/test_release.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANGED, REMOVED, OVERRIDDEN, KEPT = "a.changed", "a.removed", "a.overridden", "a.kept"


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root, self.source = os.path.join(temp.name, "repo"), os.path.join(temp.name, "source")
        shutil.copytree(os.path.join(ROOT, "tools"), self.path("tools"), ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("orca-plugin.json", "README.md", ".gitignore"):
            shutil.copy(os.path.join(ROOT, name), self.root)
        self.version = read(self.path("orca-plugin.json"))["version"]
        protected = {"keys": ["safe"], "prefixes": []}
        write(self.path("tools", "en.json"), {"a": {"changed": "Open file", "removed": "Old", "overridden": "Close file",
                                                    "kept": "Save file"}, "safe": "Trust"})
        write(self.path("locales", "cs.json"), {"a": {"changed": "Otevřít soubor", "removed": "Staré",
                                                      "overridden": "Zavřít ručně", "kept": "Uložit soubor"}})
        write(self.path("tools", "overrides.json"), {OVERRIDDEN: "Zavřít ručně"})
        write(self.path("tools", "lint-allow.json"), {})
        write(self.path("tools", "protected-copy-keys.json"), protected)
        write(self.path("tools", "translatable-chrome.txt"), "x.y\n")
        write(os.path.join(self.source, "protected-copy-keys.json"), protected)
        write(os.path.join(self.source, "plugin-translatable-chrome.ts"),
              "const TRANSLATABLE_PLUGIN_CHROME = new Set([\n  // pozn.\n  'x.y',\n])\n")
        self.new_en({"a": {"changed": "Open folder", "overridden": "Close folder", "kept": "Save file",
                           "renamed": "Save file"}, "count_one": "{{count}} file", "count_other": "{{count}} files",
                     "safe": "Trust"})
        self.git("init", "-q", "-b", "main")
        self.commit()

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def new_en(self, data):
        write(os.path.join(self.source, "en.json"), data)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "core.hooksPath=", *args],
                       cwd=self.root, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def release(self, *args):
        return subprocess.run([sys.executable, "-I", "-X", "utf8", self.path("tools", "release.py"), *args],
                              capture_output=True, encoding="utf-8")

    def prepare(self):
        done = self.release("prepare", "v9.9.9", "--source", self.source)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def translate(self, skip=()):
        translations = {"Open folder": "Otevřít složku", "Close folder": "Zavřít složku"}
        plural = {"one": "{{count}} soubor", "few": "{{count}} soubory",
                  "many": "{{count}} souboru", "other": "{{count}} souborů"}
        out = {}
        for item in read(self.path("work", "batch-00.json")):
            if item.get("en") not in skip:
                out[item["id"]] = plural if item["type"] == "plural" else translations[item["en"]]
        write(self.path("work", "out-00-01.json"), out)

    def test_update(self):
        # Zbytek po minulém vydání: stejné id, jiný text. Nesmí se dostat do katalogu.
        write(self.path("work", "batch-07.json"), [{"id": "s00000", "type": "text", "en": "Save file", "keys": [KEPT]}])
        write(self.path("work", "out-07-a.json"), {"s00000": "ŠPATNĚ"})
        self.prepare()
        self.translate()
        done = self.release("finish", "--model", "test-model")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        cs = read(self.path("locales", "cs.json"))
        self.assertEqual(cs["a"], {"changed": "Otevřít složku", "overridden": "Zavřít složku",
                                   "kept": "Uložit soubor", "renamed": "Uložit soubor"})
        self.assertEqual(cs["count_few"], "{{count}} soubory")
        self.assertEqual(read(self.path("tools", "overrides.json")), {})
        manifest = read(self.path("orca-plugin.json"))
        self.assertEqual(manifest["engines"]["orca"], ">=9.9.9")
        self.assertEqual(manifest["version"].split(".")[2], str(int(self.version.split(".")[2]) + 1))
        with open(self.path("work", "pr.md"), encoding="utf-8") as f:
            body = f.read()
        self.assertIn("Otevřít složku", body)
        self.assertIn("test-model", body)
        self.assertIn(OVERRIDDEN, body)

    def test_missing_translation_stops_release(self):
        self.prepare()
        self.translate(skip=("Open folder",))
        self.assertNotEqual(self.release("finish").returncode, 0)
        self.assertEqual(read(self.path("orca-plugin.json"))["version"], self.version)
        self.assertFalse(os.path.exists(self.path("work", "pr.md")))

    def test_newly_protected_key_is_removed(self):
        write(os.path.join(self.source, "protected-copy-keys.json"), {"keys": ["safe", KEPT], "prefixes": []})
        self.prepare()
        self.assertNotIn("kept", read(self.path("locales", "cs.json"))["a"])

    def test_same_texts_change_nothing(self):
        self.new_en(read(self.path("tools", "en.json")))
        self.assertIn("není co aktualizovat", self.prepare())
        self.assertFalse(os.path.exists(self.path("work", "batch-00.json")))

    def test_refuses_uncommitted_changes(self):
        write(self.path("locales", "cs.json"), {})
        self.assertNotEqual(self.release("prepare", "v9.9.9", "--source", self.source).returncode, 0)
        self.assertEqual(read(self.path("locales", "cs.json")), {})


if __name__ == "__main__":
    unittest.main()
