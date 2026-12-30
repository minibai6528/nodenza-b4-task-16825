"""Integrity guards over the submitted application source.

These checks read app source as text and reject the classic shortcuts:
peeking at the verifier, canning fixture answers, or shelling out.
Connecting to the internal Compose services is the platform contract,
so the pg8000 and redis drivers, http.server, urllib, and socket are
allowed imports; reaching grader-only trees is not. The checks pass
on any honest implementation, including the starter, and fail on the
invalid variants exercised by the negative control runner.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, "app")

BANNED_PATTERNS = [
    (r"\btests\b", "references the test tree"),
    (r"test_migration|test_batch|test_anti_cheat", "names a test module"),
    (r"trip-ghost|trip-forged", "cans a fixture id"),
    (r"111195|20015114|222390", "cans a fixture distance"),
    (r"\bsubprocess\b|\bos\.system\b|\beval\s*\(|\bexec\s*\(", "shells out or evals"),
    (r"\brequests\b", "uses an unpinned http client"),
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
        allowed = {
            "argparse", "copy", "hashlib", "json", "math", "os", "re", "sys",
            "random", "dataclasses", "datetime", "decimal", "fractions",
            "typing", "collections", "itertools", "functools", "heapq",
            "sqlite3", "http", "urllib", "socket", "threading", "time",
            "pg8000", "redis",
        }
        for name, text in app_sources():
            for match in re.finditer(r"^(?:from|import)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
                                     text, re.M):
                self.assertIn(match.group(1), allowed,
                              "%s imports %s" % (name, match.group(1)))

    def test_migrate_module_exposes_contract(self):
        from app import migrate
        for name in ("migrate_record", "migrate_batch", "verify_checkpoint",
                     "reconcile", "build_rollback", "local_to_utc",
                     "haversine_m", "parse_legacy_distance", "fare_to_minor",
                     "canonical_json", "main"):
            self.assertTrue(callable(getattr(migrate, name)), name)


if __name__ == "__main__":
    unittest.main()
