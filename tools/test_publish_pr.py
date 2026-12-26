"""Testy pravidel tools/publish_pr.py, bez sítě.

Použití: python3 -I -X utf8 tools/test_publish_pr.py
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish_pr as p  # noqa: E402

README = "Text. Podklady odpovídají vydání Orcy `v1.4.9`. Konec."


class CheckDataTest(unittest.TestCase):
    def setUp(self):
        self.before = {p.MANIFEST: {"id": "czech", "version": "0.2.9", "engines": {"orca": ">=1.4.9"}, "execution": "data"},
                       p.OVERRIDES: {"a": "A", "b": "B"}}
        self.after = copy.deepcopy(self.before)
        self.after[p.MANIFEST].update(version="0.2.10", engines={"orca": ">=1.4.10"})
        self.readme = README.replace("1.4.9", "1.4.10")

    def check(self):
        return p.check_data(self.before, self.after, README, self.readme)

    def rejected(self):
        with self.assertRaises(p.Rejected):
            self.check()

    def test_valid_update(self):
        del self.after[p.OVERRIDES]["a"]
        self.assertEqual(self.check(), "v1.4.10")

    def test_manifest_cannot_gain_code(self):
        self.after[p.MANIFEST]["execution"] = "worker"
        self.rejected()

    def test_version_must_be_next_patch(self):
        for version in ("0.2.9", "0.2.11", "1.0.0"):
            self.after[p.MANIFEST]["version"] = version
            self.rejected()

    def test_orca_version_cannot_go_back(self):
        self.after[p.MANIFEST]["engines"] = {"orca": ">=1.4.8"}
        self.rejected()

    def test_override_cannot_change(self):
        self.after[p.OVERRIDES]["a"] = "jinak"
        self.rejected()

    def test_readme_cannot_change(self):
        self.readme += " https://example.com"
        self.rejected()


class EligibleTest(unittest.TestCase):
    PR = {"state": "open", "draft": False, "base": {"ref": "main"}, "user": {"login": p.AUTHOR},
          "head": {"ref": "orca-update/1.4.10", "repo": {"full_name": p.REPO}}}

    def test_only_our_bot_branch(self):
        self.assertTrue(p.eligible(self.PR))
        for change in ({"user": {"login": "nekdo"}}, {"draft": True}, {"base": {"ref": "dev"}},
                       {"head": {"ref": "orca-update/1.4.10", "repo": {"full_name": "nekdo/orca-czech"}}},
                       {"head": {"ref": "orca-update/1.4.10", "repo": None}}):
            self.assertFalse(p.eligible({**self.PR, **change}), change)


if __name__ == "__main__":
    unittest.main()
