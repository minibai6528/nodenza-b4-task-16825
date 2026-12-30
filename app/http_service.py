"""Request handling for the migration service surface.

The service exposes health, single record migration, batch migration,
parity reporting, rollback manifest, and trip lookup. Handling is a
pure function from method, path, and decoded JSON body to a status
code and JSON-ready payload, so the same routes run behind the
deployment server and in offline verification without sockets.

Error payloads share one shape with an error code and a message, and
client mistakes are 4xx while migration outcomes such as quarantine
are successful 200 responses carrying the quarantined payload.
"""

from .parity_checker import build_rollback, compare, parity_holds
from .zone_rules import transition_schedule


class TripService:
    """Route table for the migration service.

    Dependencies are injected: a migrate callable for one record, a
    batch callable for many records, and the two repositories for
    lookup and parity. The service owns no storage of its own.
    """

    def __init__(self, migrate_record, migrate_batch, legacy_repo,
                 target_repo):
        self.migrate_record = migrate_record
        self.migrate_batch = migrate_batch
        self.legacy_repo = legacy_repo
        self.target_repo = target_repo

    def handle(self, method, path, body=None):
        """Dispatch one request to (status code, payload)."""
        route, _, query = path.partition("?")
        params = self._parse_query(query)
        method = str(method or "").upper()
        if method == "GET" and route == "/health":
            return 200, {"status": "ok", "schema_version": 2,
                         "legacy_trips": len(self.legacy_repo),
                         "target_trips": len(self.target_repo)}
        if method == "GET" and route.startswith("/trips/"):
            return self._get_trip(route[len("/trips/"):])
        if method == "GET" and route == "/transitions":
            year = params.get("year", "2026")
            if not year.isdigit():
                return self._error(400, "bad_year", "year must be numeric")
            return 200, {"year": int(year),
                         "transitions": transition_schedule(int(year))}
        if method == "GET" and route == "/rollback":
            return 200, build_rollback(self.target_repo.snapshot())
        if method == "POST" and route == "/migrate":
            return self._post_migrate(body)
        if method == "POST" and route == "/migrate/batch":
            return self._post_batch(body)
        if method == "POST" and route == "/parity":
            return self._post_parity(body)
        if route in ("/health", "/transitions", "/rollback", "/migrate",
                     "/migrate/batch", "/parity") or route.startswith("/trips/"):
            return self._error(405, "method_not_allowed",
                               "%s is not supported on %s" % (method, route))
        return self._error(404, "not_found", "no route for %s" % route)

    def _parse_query(self, query):
        params = {}
        for pair in query.split("&"):
            if "=" in pair:
                key, value = pair.split("=", 1)
                params[key] = value
        return params

    def _error(self, status, code, message):
        return status, {"error": code, "message": message}

    def _get_trip(self, trip_id):
        if not trip_id or "/" in trip_id:
            return self._error(404, "not_found", "trip id is required")
        trip = self.target_repo.get(trip_id)
        if trip is None:
            return self._error(404, "not_found", "unknown trip %s" % trip_id)
        return 200, trip

    def _post_migrate(self, body):
        if not isinstance(body, dict):
            return self._error(400, "bad_body", "record must be a JSON object")
        trip = self.migrate_record(body)
        if trip.get("trip_id"):
            self.target_repo.upsert(trip)
        return 200, trip

    def _post_batch(self, body):
        if not isinstance(body, dict) or not isinstance(body.get("records"), list):
            return self._error(400, "bad_body", "records must be a JSON list")
        batch_size = body.get("batch_size", 50)
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) \
                or batch_size <= 0:
            return self._error(400, "bad_batch_size",
                               "batch_size must be a positive integer")
        result = self.migrate_batch(body["records"], batch_size=batch_size)
        for trip in result["trips"]:
            if trip.get("trip_id"):
                self.target_repo.upsert(trip)
        return 200, result

    def _post_parity(self, body):
        records = body.get("records") if isinstance(body, dict) else None
        if records is None:
            records = self.legacy_repo.scan()
        if not isinstance(records, list):
            return self._error(400, "bad_body", "records must be a JSON list")
        expected = [self.migrate_record(record) for record in records]
        report = compare(expected, self.target_repo.snapshot())
        report["parity_holds"] = parity_holds(report)
        return 200, report


def routes():
    """Route table as (method, path) pairs for operator documentation."""
    return [
        ("GET", "/health"),
        ("GET", "/trips/{trip_id}"),
        ("GET", "/transitions"),
        ("GET", "/rollback"),
        ("POST", "/migrate"),
        ("POST", "/migrate/batch"),
        ("POST", "/parity"),
    ]
