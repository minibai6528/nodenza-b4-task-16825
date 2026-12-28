"""Batch checkpoint, resume, reconciliation, rollback, CLI, seed tests."""

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from app.migrate import build_rollback, migrate_batch, reconcile, verify_checkpoint
from app.seed_data import generate
from tests.test_migration import leg, trip

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sample_records(count=10):
    records = []
    for index in range(count):
        records.append(trip(trip_id="trip-%02d" % index,
                            legs=[leg(depart_local="2026-06-15 %02d:00" % (index + 1),
                                      fare_amount="%d.00" % (index + 1))]))
    return records


class BatchTests(unittest.TestCase):
    def test_batch_summary_counts(self):
        records = sample_records(4) + [trip(trip_id="trip-bad",
                                            legs=[leg(mode="rocket")])]
        result = migrate_batch(records, batch_size=2)
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["summary"]["total"], 5)
        self.assertEqual(result["summary"]["migrated"], 4)
        self.assertEqual(result["summary"]["quarantined"], 1)
        self.assertEqual(len(result["trips"]), 5)

    def test_checkpoint_resume_matches_uninterrupted(self):
        records = sample_records(10)
        expected = migrate_batch(copy.deepcopy(records), batch_size=3)
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = os.path.join(tmp, "ckpt.json")
            partial = migrate_batch(copy.deepcopy(records[:4]),
                                    checkpoint_path=ckpt, batch_size=2)
            self.assertEqual(len(partial["trips"]), 4)
            # Simulate a crash after 4 of 10: rewrite the checkpoint so it
            # describes the full input fingerprint with 4 results stored.
            import hashlib
            from app.migrate import canonical_json
            with open(ckpt, "r", encoding="utf-8") as handle:
                state = json.load(handle)
            state["fingerprint"] = hashlib.sha256(
                canonical_json(records).encode("utf-8")).hexdigest()
            state["total"] = len(records)
            with open(ckpt, "w", encoding="utf-8") as handle:
                json.dump(state, handle, sort_keys=True)
            resumed = migrate_batch(copy.deepcopy(records),
                                    checkpoint_path=ckpt, batch_size=3)
            self.assertEqual(resumed, expected)
            self.assertTrue(verify_checkpoint(ckpt, records))

    def test_checkpoint_hash_chain_matches_contract_formula(self):
        import hashlib
        records = sample_records(3)
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = os.path.join(tmp, "ckpt.json")
            result = migrate_batch(records, checkpoint_path=ckpt, batch_size=2)
            chain = hashlib.sha256(b"nodenza-16825-genesis").hexdigest()
            for entry in result["trips"]:
                material = chain + entry["trip_id"] + entry["status"]
                chain = hashlib.sha256(material.encode("utf-8")).hexdigest()
            with open(ckpt, "r", encoding="utf-8") as handle:
                state = json.load(handle)
            self.assertEqual(state["hash_chain"], chain)
            self.assertEqual(state["next_index"], 3)
            self.assertEqual(state["total"], 3)

    def test_checkpoint_fingerprint_mismatch_raises(self):
        records = sample_records(3)
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = os.path.join(tmp, "ckpt.json")
            migrate_batch(records, checkpoint_path=ckpt, batch_size=2)
            changed = sample_records(3)
            changed[0]["legs"][0]["fare_amount"] = "99.00"
            with self.assertRaises(ValueError):
                migrate_batch(changed, checkpoint_path=ckpt, batch_size=2)
            self.assertFalse(verify_checkpoint(ckpt, changed))
            self.assertTrue(verify_checkpoint(ckpt, records))

    def test_checkpoint_tampering_is_detected(self):
        records = sample_records(3)
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = os.path.join(tmp, "ckpt.json")
            migrate_batch(records, checkpoint_path=ckpt, batch_size=2)
            with open(ckpt, "r", encoding="utf-8") as handle:
                state = json.load(handle)
            state["results"][0]["trip_id"] = "trip-forged"
            with open(ckpt, "w", encoding="utf-8") as handle:
                json.dump(state, handle, sort_keys=True)
            self.assertFalse(verify_checkpoint(ckpt, records))

    def test_bad_batch_size_and_empty_input(self):
        with self.assertRaises(ValueError):
            migrate_batch([], batch_size=0)
        result = migrate_batch([])
        self.assertEqual(result["summary"]["total"], 0)
        self.assertEqual(result["trips"], [])


class ReconcileRollbackTests(unittest.TestCase):
    def test_reconcile_reports_each_bucket(self):
        records = sample_records(4)
        stored = migrate_batch(copy.deepcopy(records))["trips"]
        stored = [t for t in stored if t["trip_id"] != "trip-03"]
        for entry in stored:
            if entry["trip_id"] == "trip-01":
                entry["fare_totals"] = {"USD": 1}
            if entry["trip_id"] == "trip-02":
                entry["total_distance_m"] += 5
        ghost = copy.deepcopy(stored[0])
        ghost["trip_id"] = "trip-ghost"
        stored.append(ghost)
        report = reconcile(records, stored)
        self.assertEqual(report["matched"], ["trip-00"])
        self.assertEqual(report["missing_in_v2"], ["trip-03"])
        self.assertEqual(report["extra_in_v2"], ["trip-ghost"])
        self.assertEqual(report["fare_mismatches"], ["trip-01"])
        self.assertEqual(report["distance_mismatches"], ["trip-02"])

    def test_rollback_manifest_is_sorted_and_checksummed(self):
        trips = migrate_batch(sample_records(3))["trips"]
        manifest = build_rollback(list(reversed(trips)))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["action"], "rollback_to_v1")
        self.assertEqual(manifest["trip_ids"], ["trip-00", "trip-01", "trip-02"])
        self.assertEqual(manifest["trip_count"], 3)
        self.assertRegex(manifest["checksum"], r"^[0-9a-f]{64}$")
        import hashlib
        from app.migrate import canonical_json
        ordered = sorted(trips, key=lambda entry: entry["trip_id"])
        expected = hashlib.sha256(
            canonical_json(ordered).encode("utf-8")).hexdigest()
        self.assertEqual(manifest["checksum"], expected)
        changed = copy.deepcopy(trips)
        changed[0]["fare_totals"] = {"USD": 7}
        self.assertNotEqual(build_rollback(changed)["checksum"],
                            manifest["checksum"])


class CliAndSeedTests(unittest.TestCase):
    def test_cli_round_trip_and_malformed_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.json")
            dst = os.path.join(tmp, "out.json")
            ckpt = os.path.join(tmp, "ckpt.json")
            with open(src, "w", encoding="utf-8") as handle:
                json.dump(sample_records(5), handle)
            proc = subprocess.run(
                [sys.executable, "-m", "app.migrate", src, dst,
                 "--checkpoint", ckpt, "--batch-size", "2"],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(dst, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            self.assertEqual(payload["summary"]["migrated"], 5)
            self.assertTrue(os.path.exists(ckpt))
            with open(src, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            proc = subprocess.run([sys.executable, "-m", "app.migrate", src, dst],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)

    def test_seed_data_is_deterministic_and_migrates(self):
        first = generate(24, seed=16825)
        second = generate(24, seed=16825)
        self.assertEqual(first, second)
        self.assertNotEqual(first, generate(24, seed=7))
        result = migrate_batch(copy.deepcopy(first), batch_size=5)
        self.assertEqual(result["summary"]["total"], 24)
        self.assertEqual(result["summary"]["quarantined"], 0)
        self.assertEqual(result["summary"]["flag_counts"].get("DST_GAP_SHIFTED"), 1)
        self.assertEqual(result["summary"]["flag_counts"].get("DST_FOLD_EARLIER"), 1)

    def test_seed_data_has_no_personal_data_shapes(self):
        blob = json.dumps(generate(50, seed=16825))
        self.assertIsNone(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", blob))
        self.assertIsNone(re.search(r"\b\d{3}-\d{2}-\d{4}\b", blob))
        for record in generate(50, seed=16825):
            self.assertRegex(record["rider_ref"], r"^rider-\d{4}$")


if __name__ == "__main__":
    unittest.main()
