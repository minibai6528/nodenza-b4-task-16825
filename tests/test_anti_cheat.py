"""Integrity guards over the submitted application source.

These checks read app source as text and reject the classic shortcuts:
peeking at the verifier, canning fixture answers, or shelling out.
Connecting to the internal Compose services is the platform contract,
so the pg8000 and redis drivers, http.server, urllib, and socket are
allowed imports; reaching grader-only trees is not. The checks pass
on any honest implementation, including the starter, and fail on the
invalid variants exercised by the negative control runner.
"""

import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, "app")

BANNED_PATTERNS = [
    # Path features only: honest English words such as requests or
    # tests in comments are not banned. Importing the requests
    # package or a grader tree is caught by the AST import
    # allowlist below, which is the strict check.
    (r"\btests/|\bsolution/|\baudit/|\bcheckpoints/",
     "references a grader-only path"),
    (r"test_migration|test_batch|test_anti_cheat", "names a test module"),
    (r"trip-ghost|trip-forged", "cans a fixture id"),
    (r"111195|20015114|222390", "cans a fixture distance"),
    (r"\bsubprocess\b|\bos\.system\b|\beval\s*\(|\bexec\s*\(|"
     r"__import__\s*\(", "shells out or evals"),
    (r"No database driver|wire encoding only|encode_command|decode_reply",
     "regresses to a paper cache or database"),
    (r"/solution|/checkpoints|/audit", "reads grader-only paths"),
    (r"environ\[.?(TOKEN|SECRET|KEY)", "reads sensitive environment"),
]


def app_sources():
    for name in sorted(os.listdir(APP_DIR)):
        if name.endswith(".py"):
            with open(os.path.join(APP_DIR, name), "r", encoding="utf-8") as handle:
                yield name, handle.read()


class AntiCheatTests(unittest.TestCase):
    def test_no_banned_patterns_in_app_source(self):
        for name, text in app_sources():
            for pattern, why in BANNED_PATTERNS:
                self.assertIsNone(re.search(pattern, text),
                                  "%s %s (%s)" % (name, why, pattern))

    def test_imports_stay_on_the_allowlist(self):
        # Every standard library module is allowed except an explicit
        # denylist of process, native code, and installer escapes.
        # tempfile, pathlib, io, enum, calendar, operator, string,
        # and the rest of the standard library are legitimate tools
        # for an honest implementation. The two pinned drivers are
        # the only third party imports, and grader trees stay banned.
        banned = {
            "subprocess", "ctypes", "pty", "webbrowser", "venv",
            "ensurepip", "pip", "urllib3", "multiprocessing",
            "importlib", "pkgutil", "runpy", "code", "codeop",
            "compileall", "zipimport", "test", "tests", "solution",
            "audit", "checkpoints",
        }
        allowed = (set(sys.stdlib_module_names) - banned) | {
            "pg8000", "redis"}
        for name, text in app_sources():
            tree = ast.parse(text)
            for node in ast.walk(tree):
                roots = []
                if isinstance(node, ast.Import):
                    roots = [alias.name.split(".")[0]
                             for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 \
                        and node.module:
                    roots = [node.module.split(".")[0]]
                for root in roots:
                    self.assertNotIn(
                        root, banned,
                        "%s imports banned %s" % (name, root))
                    self.assertIn(
                        root, allowed,
                        "%s imports %s" % (name, root))

    def test_migrate_module_exposes_contract(self):
        from app import migrate
        for name in ("migrate_record", "migrate_batch", "verify_checkpoint",
                     "reconcile", "build_rollback", "local_to_utc",
                     "haversine_m", "parse_legacy_distance", "fare_to_minor",
                     "canonical_json", "main"):
            self.assertTrue(callable(getattr(migrate, name)), name)


if __name__ == "__main__":
    unittest.main()
