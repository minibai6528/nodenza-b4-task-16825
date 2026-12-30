"""Behavior tests for single-record v1 to v2 migration.

Every expected value here is a fixed fixture computed from the contract
in instruction.md, never by calling the implementation under test, so a
wrong implementation cannot drag the oracle along with it.
"""

import copy
import unittest
from datetime import datetime

from app.migrate import (
    fare_to_minor,
    haversine_m,
    local_to_utc,
    migrate_record,
    parse_legacy_distance,
)


def leg(**overrides):
    base = {
        "mode": "rail",
        "from_lat_e6": 0,
        "from_lon_e6": 0,
        "to_lat_e6": 0,
        "to_lon_e6": 1000000,
        "depart_local": "2026-06-15 12:00",
        "zone": "UTC",
        "fare_amount": "10.00",
        "currency": "USD",
        "legacy_distance": "111.2 km",
    }
    base.update(overrides)
    return base


def trip(trip_id="trip-a", legs=None, **overrides):
    record = {"trip_id": trip_id, "shipment_ref": "shipment-0001",
              "legs": legs if legs is not None else [leg()]}
    record.update(overrides)
    return record


class CoordinateAndDistanceTests(unittest.TestCase):
    def test_microdegrees_become_decimal_degrees(self):
        out = migrate_record(trip(legs=[leg(from_lat_e6=41878100,
                                            from_lon_e6=-87629600,
                                            to_lat_e6=41978100,
                                            to_lon_e6=-87629600,
                                            legacy_distance="11.1 km")]))
        self.assertEqual(out["status"], "migrated")
        only = out["legs"][0]
        self.assertEqual(only["from_lat"], 41.8781)
        self.assertEqual(only["from_lon"], -87.6296)
        self.assertEqual(only["to_lat"], 41.9781)

    def test_microdegree_precision_is_preserved(self):
        out = migrate_record(trip(legs=[leg(from_lat_e6=41878123,
                                            from_lon_e6=-87629654,
                                            to_lat_e6=41978123,
                                            to_lon_e6=-87629654,
                                            legacy_distance="11.1 km")]))
        only = out["legs"][0]
        self.assertEqual(only["from_lat"], 41.878123)
        self.assertEqual(only["from_lon"], -87.629654)

    def test_trip_flags_are_sorted_and_unique(self):
        legs = [leg(legacy_distance="10 km"),
                leg(depart_local="2026-06-15 13:00",
                    legacy_distance="10 km", to_lon_e6=2000000)]
        out = migrate_record(trip(legs=legs))
        self.assertEqual(out["flags"], ["DISTANCE_MISMATCH"])

    def test_haversine_one_degree_on_equator(self):
        self.assertEqual(haversine_m(0, 0, 0, 1), 111195)
        self.assertEqual(haversine_m(0, 0, 1, 0), 111195)
        self.assertEqual(haversine_m(0, 0, 0, 0), 0)
        self.assertEqual(haversine_m(0, 0, 0, 0.5), 55598)

    def test_haversine_antipode_and_symmetry(self):
        self.assertEqual(haversine_m(0, 0, 0, 180), 20015114)
        self.assertEqual(haversine_m(41.8781, -87.6296, 40.7128, -74.006),
                         haversine_m(40.7128, -74.006, 41.8781, -87.6296))

    def test_legacy_distance_parsing(self):
        self.assertEqual(parse_legacy_distance("2.5 km"), 2500)
        self.assertEqual(parse_legacy_distance("1 mi"), 1609)
        self.assertEqual(parse_legacy_distance(" 750 m "), 750)
        self.assertIsNone(parse_legacy_distance("12 furlongs"))
        self.assertIsNone(parse_legacy_distance(None))

    def test_distance_mismatch_flag_thresholds(self):
        bad = migrate_record(trip(legs=[leg(legacy_distance="10 km")]))
        self.assertIn("DISTANCE_MISMATCH", bad["flags"])
        close = migrate_record(trip(legs=[leg(legacy_distance="111 km")]))
        self.assertNotIn("DISTANCE_MISMATCH", close["flags"])
        small = migrate_record(trip(legs=[leg(to_lon_e6=1000,
                                              legacy_distance="400 m")]))
        self.assertNotIn("DISTANCE_MISMATCH", small["flags"])
        mid = migrate_record(trip(legs=[leg(to_lon_e6=10000,
                                            legacy_distance="2000 m")]))
        self.assertIn("DISTANCE_MISMATCH", mid["flags"])

    def test_invalid_coordinates_quarantine(self):
        for overrides in ({"from_lat_e6": 90000001}, {"to_lon_e6": -180000001},
                          {"from_lat_e6": 41.5}, {"from_lat_e6": True},
                          {"from_lon_e6": 180000001}, {"to_lat_e6": -90000001}):
            out = migrate_record(trip(legs=[leg(**overrides)]))
            self.assertEqual(out["status"], "quarantined", overrides)
            self.assertIn("INVALID_COORD", out["reasons"])
            self.assertEqual(out["legs"], [])


class TimezoneTests(unittest.TestCase):
    def test_fixed_zones(self):
        utc, flags = local_to_utc(datetime(2026, 1, 15, 12, 0), "Asia/Shanghai")
        self.assertEqual(utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-01-15T04:00:00Z")
        self.assertEqual(flags, [])
        utc, _ = local_to_utc(datetime(2026, 1, 15, 12, 0), "UTC")
        self.assertEqual(utc.strftime("%H:%M"), "12:00")

    def test_us_standard_and_daylight_offsets(self):
        winter, _ = local_to_utc(datetime(2026, 1, 15, 12, 0), "America/New_York")
        summer, _ = local_to_utc(datetime(2026, 7, 15, 12, 0), "America/New_York")
        self.assertEqual(winter.strftime("%H:%M"), "17:00")
        self.assertEqual(summer.strftime("%H:%M"), "16:00")
        chicago, _ = local_to_utc(datetime(2026, 7, 15, 12, 0), "America/Chicago")
        self.assertEqual(chicago.strftime("%H:%M"), "17:00")
        chicago_winter, _ = local_to_utc(datetime(2026, 1, 15, 12, 0),
                                         "America/Chicago")
        self.assertEqual(chicago_winter.strftime("%H:%M"), "18:00")

    def test_us_spring_gap_shifts_forward(self):
        out = migrate_record(trip(legs=[leg(depart_local="2026-03-08 02:30",
                                            zone="America/Chicago")]))
        self.assertEqual(out["legs"][0]["depart_utc"], "2026-03-08T08:30:00Z")
        self.assertIn("DST_GAP_SHIFTED", out["flags"])

    def test_us_fall_fold_takes_earlier_occurrence(self):
        out = migrate_record(trip(legs=[leg(depart_local="2026-11-01 01:30",
                                            zone="America/Chicago")]))
        self.assertEqual(out["legs"][0]["depart_utc"], "2026-11-01T06:30:00Z")
        self.assertIn("DST_FOLD_EARLIER", out["flags"])

    def test_london_gap_and_fold(self):
        gap = migrate_record(trip(legs=[leg(depart_local="2026-03-29 01:30",
                                            zone="Europe/London")]))
        self.assertEqual(gap["legs"][0]["depart_utc"], "2026-03-29T01:30:00Z")
        self.assertIn("DST_GAP_SHIFTED", gap["flags"])
        fold = migrate_record(trip(legs=[leg(depart_local="2026-10-25 01:30",
                                             zone="Europe/London")]))
        self.assertEqual(fold["legs"][0]["depart_utc"], "2026-10-25T00:30:00Z")
        self.assertIn("DST_FOLD_EARLIER", fold["flags"])

    def test_london_summer_offset(self):
        utc, _ = local_to_utc(datetime(2026, 7, 15, 12, 0), "Europe/London")
        self.assertEqual(utc.strftime("%H:%M"), "11:00")

    def test_seconds_are_preserved(self):
        out = migrate_record(trip(legs=[leg(depart_local="2026-06-15 12:00:45")]))
        self.assertEqual(out["legs"][0]["depart_utc"], "2026-06-15T12:00:45Z")


class FareTests(unittest.TestCase):
    def test_bankers_rounding_to_minor_units(self):
        self.assertEqual(fare_to_minor("12.345", "USD"), 1234)
        self.assertEqual(fare_to_minor("12.355", "USD"), 1236)
        self.assertEqual(fare_to_minor("0.005", "EUR"), 0)
        self.assertEqual(fare_to_minor("0.015", "EUR"), 2)

    def test_zero_decimal_currency(self):
        self.assertEqual(fare_to_minor("1500.5", "JPY"), 1500)
        self.assertEqual(fare_to_minor("1501.5", "JPY"), 1502)
        out = migrate_record(trip(legs=[leg(fare_amount="980", currency="jpy")]))
        self.assertEqual(out["legs"][0]["fare_minor"], 980)
        self.assertEqual(out["legs"][0]["currency"], "JPY")

    def test_negative_and_bad_fares_quarantine(self):
        neg = migrate_record(trip(legs=[leg(fare_amount="-1.00")]))
        self.assertIn("NEGATIVE_FARE", neg["reasons"])
        bad = migrate_record(trip(legs=[leg(fare_amount="ten")]))
        self.assertIn("BAD_FARE", bad["reasons"])
        cur = migrate_record(trip(legs=[leg(currency="BTC")]))
        self.assertIn("UNSUPPORTED_CURRENCY", cur["reasons"])


class TripShapeTests(unittest.TestCase):
    def test_dedupe_and_sort_and_totals(self):
        early = leg(depart_local="2026-06-15 08:00", fare_amount="2.50")
        late = leg(depart_local="2026-06-15 12:00", fare_amount="10.00")
        out = migrate_record(trip(legs=[late, dict(early), dict(early)]))
        self.assertEqual(out["status"], "migrated")
        self.assertEqual(len(out["legs"]), 2)
        self.assertEqual(out["duplicates_removed"], 1)
        self.assertEqual(out["first_depart_utc"], "2026-06-15T08:00:00Z")
        self.assertEqual(out["last_depart_utc"], "2026-06-15T12:00:00Z")
        self.assertEqual(out["fare_totals"], {"USD": 1250})
        self.assertEqual(out["total_distance_m"], 222390)

    def test_mixed_currency_totals_stay_separate(self):
        legs = [leg(fare_amount="1.00", currency="USD"),
                leg(depart_local="2026-06-15 13:00", fare_amount="2.00",
                    currency="eur", to_lon_e6=2000000)]
        out = migrate_record(trip(legs=legs))
        self.assertEqual(out["fare_totals"], {"EUR": 200, "USD": 100})
        self.assertEqual(list(out["fare_totals"]), ["EUR", "USD"])

    def test_mode_normalization_and_unknown_mode(self):
        out = migrate_record(trip(legs=[leg(mode=" Rail ")]))
        self.assertEqual(out["legs"][0]["mode"], "rail")
        bad = migrate_record(trip(legs=[leg(mode="rocket")]))
        self.assertIn("UNKNOWN_MODE", bad["reasons"])

    def test_quarantine_reasons_are_sorted_and_unique(self):
        out = migrate_record({"legs": [leg(mode="rocket", zone="Mars/Olympus",
                                           fare_amount="-2", currency="BTC")]})
        self.assertEqual(out["status"], "quarantined")
        self.assertEqual(out["reasons"], sorted(set(out["reasons"])))
        for reason in ("MISSING_TRIP_ID", "UNKNOWN_MODE", "UNKNOWN_ZONE",
                       "NEGATIVE_FARE", "UNSUPPORTED_CURRENCY"):
            self.assertIn(reason, out["reasons"])
        self.assertEqual(out["total_distance_m"], 0)
        self.assertEqual(out["fare_totals"], {})

    def test_empty_legs_and_bad_timestamp(self):
        self.assertIn("EMPTY_LEGS", migrate_record(trip(legs=[]))["reasons"])
        bad = migrate_record(trip(legs=[leg(depart_local="15/06/2026 noon")]))
        self.assertIn("BAD_TIMESTAMP", bad["reasons"])

    def test_idempotent_v2_passthrough(self):
        once = migrate_record(trip())
        snapshot = copy.deepcopy(once)
        twice = migrate_record(once)
        self.assertEqual(twice, snapshot)
        twice["legs"][0]["fare_minor"] = 999999
        self.assertNotEqual(once["legs"][0]["fare_minor"], 999999)

    def test_input_record_is_not_mutated(self):
        record = trip(legs=[leg(), leg(depart_local="2026-06-15 09:00")])
        snapshot = copy.deepcopy(record)
        migrate_record(record)
        self.assertEqual(record, snapshot)


if __name__ == "__main__":
    unittest.main()
