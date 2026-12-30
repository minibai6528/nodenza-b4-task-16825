"""HTTP service surface for the migration platform.

The service exposes health, single record migration, batch
migration, parity reporting, rollback manifest, and trip lookup.
TripService.handle is the route table as a function from method,
path, and decoded JSON body to a status code, payload, and headers,
and serve() puts that route table on a real TCP socket with the
standard library ThreadingHTTPServer, so
python3 -m app.http_service --host 0.0.0.0 --port 8080 is a live
HTTP service backed by the Postgres and Redis repositories.

Routes:
  GET  /health                  Postgres SELECT 1 plus Redis PING
  POST /v1/migrate/record       migrate and dual write one record
  POST /v1/migrate/batch        migrate and dual write a batch
  GET  /v1/trips/<trip_id>      cache-aside lookup, X-Cache header
  GET  /v1/parity               fresh migration versus stored trips
  GET  /v1/rollback             rollback manifest over stored trips
The unversioned spellings /migrate, /migrate/batch, /trips/<id>,
/parity, /rollback, and /transitions stay available for operators.

Error payloads share one shape with an error code and a message, and
client mistakes are 4xx while migration outcomes such as quarantine
are successful 200 responses carrying the quarantined payload.
"""

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse, parse_qs

from .zone_rules import transition_schedule


class TripService:
    """Route table for the migration service.

    Dependencies are injected: a migrate callable for one record, a
    batch callable for many records, the two repositories for lookup
    and parity, and the reconcile and rollback callables from the
    migration engine. Parity and rollback always go through those
    injected engine callbacks, never around them, so the HTTP
    surface reports exactly what app.migrate computes. When the
    callbacks are omitted they default to app.migrate.reconcile and
    app.migrate.build_rollback, resolved lazily to avoid a cycle.
    Health probes reach through the repositories to the live
    Postgres store and Redis cache when they are wired.
    """

    def __init__(self, migrate_record, migrate_batch, legacy_repo,
                 target_repo, reconcile_fn=None, rollback_fn=None):
        self.migrate_record = migrate_record
        self.migrate_batch = migrate_batch
        self.legacy_repo = legacy_repo
        self.target_repo = target_repo
        self.reconcile_fn = reconcile_fn
        self.rollback_fn = rollback_fn

    def _reconcile(self, records, snapshot):
        if self.reconcile_fn is not None:
            return self.reconcile_fn(records, snapshot)
        from .migrate import reconcile
        return reconcile(records, snapshot)

    def _rollback(self, snapshot):
        if self.rollback_fn is not None:
            return self.rollback_fn(snapshot)
        from .migrate import build_rollback
        return build_rollback(snapshot)

    def handle(self, method, path, body=None):
        """Dispatch one request to (status code, payload)."""
        status, payload, _headers = self.handle_with_headers(
            method, path, body)
        return status, payload

    def handle_with_headers(self, method, path, body=None):
        """Dispatch one request to (status, payload, headers)."""
        parsed = urlparse(path)
        route = parsed.path
        params = {key: values[0]
                  for key, values in parse_qs(parsed.query).items()}
        method = str(method or "").upper()
        if method == "GET" and route == "/health":
            return self._health()
        if method == "GET" and route.startswith("/v1/trips/"):
            return self._get_trip(unquote(route[len("/v1/trips/"):]))
        if method == "GET" and route.startswith("/trips/"):
            return self._get_trip(unquote(route[len("/trips/"):]))
        if method == "GET" and route == "/transitions":
            year = params.get("year", "2026")
            if not year.isdigit():
                return self._error(400, "bad_year", "year must be numeric")
            return 200, {"year": int(year),
                         "transitions": transition_schedule(int(year))}, {}
        if method == "GET" and route in ("/rollback", "/v1/rollback"):
            return 200, self._rollback(self.target_repo.snapshot()), {}
        if method == "GET" and route == "/v1/parity":
            return self._parity(None)
        if method == "POST" and route in ("/migrate", "/v1/migrate/record"):
            return self._post_migrate(body)
        if method == "POST" and route in ("/migrate/batch",
                                          "/v1/migrate/batch"):
            return self._post_batch(body)
        if method == "POST" and route == "/parity":
            return self._parity(body)
        known = ("/health", "/transitions", "/rollback", "/v1/rollback",
                 "/migrate", "/v1/migrate/record", "/migrate/batch",
                 "/v1/migrate/batch", "/parity", "/v1/parity")
        if route in known or route.startswith(("/trips/", "/v1/trips/")):
            return self._error(405, "method_not_allowed",
                               "%s is not supported on %s" % (method, route))
        return self._error(404, "not_found", "no route for %s" % route)

    def _error(self, status, code, message):
        return status, {"error": code, "message": message}, {}

    def _health(self):
        store = getattr(self.legacy_repo, "store", None)
        cache = getattr(self.target_repo, "cache", None)
        postgres = "memory"
        redis_state = "memory"
        try:
            if store is not None and store.is_live:
                postgres = "ok" if store.ping() else "down"
            if cache is not None and cache.is_live:
                redis_state = "ok" if cache.ping() else "down"
        except Exception as exc:
            return 503, {"status": "down", "postgres": postgres,
                         "redis": redis_state,
                         "error": str(exc)}, {}
        status = "ok" if "down" not in (postgres, redis_state) else "down"
        code = 200 if status == "ok" else 503
        return code, {"status": status, "schema_version": 2,
                      "postgres": postgres, "redis": redis_state,
                      "legacy_trips": len(self.legacy_repo),
                      "target_trips": len(self.target_repo)}, {}

    def _get_trip(self, trip_id):
        if not trip_id or "/" in trip_id:
            return self._error(404, "not_found", "trip id is required")
        trip, hit = self.target_repo.get_with_cache_status(trip_id)
        if trip is None:
            return self._error(404, "not_found",
                               "unknown trip %s" % trip_id)
        return 200, trip, {"X-Cache": "HIT" if hit else "MISS"}

    def _dual_write(self, record, trip):
        if isinstance(record, dict) and record.get("trip_id"):
            self.legacy_repo.put(record)
        if trip.get("trip_id"):
            self.target_repo.upsert(trip)

    def _post_migrate(self, body):
        if not isinstance(body, dict):
            return self._error(400, "bad_body",
                               "record must be a JSON object")
        record = body.get("record", body)
        if not isinstance(record, dict):
            return self._error(400, "bad_body",
                               "record must be a JSON object")
        trip = self.migrate_record(record)
        self._dual_write(record, trip)
        return 200, trip, {}

    def _post_batch(self, body):
        if not isinstance(body, dict) or not isinstance(
                body.get("records"), list):
            return self._error(400, "bad_body",
                               "records must be a JSON list")
        batch_size = body.get("batch_size", 50)
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) \
                or batch_size <= 0:
            return self._error(400, "bad_batch_size",
                               "batch_size must be a positive integer")
        result = self.migrate_batch(body["records"],
                                    batch_size=batch_size)
        for record, trip in zip(body["records"], result["trips"]):
            self._dual_write(record, trip)
        return 200, result, {}

    def _parity(self, body):
        records = body.get("records") if isinstance(body, dict) else None
        if records is None:
            records = self.legacy_repo.scan()
        if not isinstance(records, list):
            return self._error(400, "bad_body",
                               "records must be a JSON list")
        report = self._reconcile(records, self.target_repo.snapshot())
        report["parity_holds"] = not (
            report["missing_in_v2"] or report["extra_in_v2"]
            or report["fare_mismatches"]
            or report["distance_mismatches"])
        return 200, report, {}


def routes():
    """Route table as (method, path) pairs for operator documentation."""
    return [
        ("GET", "/health"),
        ("POST", "/v1/migrate/record"),
        ("POST", "/v1/migrate/batch"),
        ("GET", "/v1/trips/{trip_id}"),
        ("GET", "/v1/parity"),
        ("GET", "/v1/rollback"),
        ("GET", "/trips/{trip_id}"),
        ("GET", "/transitions"),
        ("GET", "/rollback"),
        ("POST", "/migrate"),
        ("POST", "/migrate/batch"),
        ("POST", "/parity"),
    ]


def make_handler(service):
    """Request handler class bound to one TripService."""

    class TripRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            sys.stderr.write("http %s\n" % (format % args))

        def _dispatch(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b""
            body = None
            if raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self._reply(400, {"error": "bad_json",
                                      "message": "body must be JSON"}, {})
                    return
            status, payload, headers = service.handle_with_headers(
                method, self.path, body)
            self._reply(status, payload, headers)

        def _reply(self, status, payload, headers):
            data = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return TripRequestHandler


def make_server(host, port, service):
    """Threading HTTP server bound to host and port, not yet serving."""
    return ThreadingHTTPServer((host, int(port)), make_handler(service))


def serve(host, port, service):
    """Serve the route table on a real TCP port until interrupted."""
    server = make_server(host, port, service)
    sys.stderr.write("listening on %s:%d\n" % (host, int(port)))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def build_service():
    """Service wired to the environment repositories and engine."""
    from .legacy_repo import LegacyTripRepo
    from .migrate import (
        build_rollback, migrate_batch, migrate_record, reconcile)
    from .target_repo import TargetTripRepo
    legacy = LegacyTripRepo.from_env()
    target = TargetTripRepo.from_env()
    if legacy.store.is_live:
        legacy.store.ensure_schema()
    return TripService(migrate_record, migrate_batch, legacy, target,
                       reconcile_fn=reconcile,
                       rollback_fn=build_rollback)


def main(argv=None):
    """Command line entry point for the live HTTP service."""
    parser = argparse.ArgumentParser(
        description="Serve the migration HTTP API.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    return serve(args.host, args.port, build_service())


if __name__ == "__main__":
    sys.exit(main())
