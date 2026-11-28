"""The local HTTP server: the six endpoints, their JSON schemas, errors and static files."""
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .backend_support import load_schema, message, running_server, schema_errors, stocked_product


class HttpCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.static = self.root / "frontend"
        self.static.mkdir()
        (self.static / "index.html").write_text("<!doctype html><title>t</title>", encoding="utf-8")
        (self.static / "app.js").write_text("1;", encoding="utf-8")
        (self.static / ".secret").write_text("hidden", encoding="utf-8")
        (self.root / "private.txt").write_text("private", encoding="utf-8")
        self.sku, _, self.floor = stocked_product()

    def server(self, trace=True, **extra):
        return running_server(static_dir=self.static, trace_dir=self.root / "traces", trace_enabled=trace, **extra)

    def assert_schema(self, name, payload):
        self.assertEqual(schema_errors(load_schema(name), payload), [], name)

    def start(self, client):
        status, _, body = client.request("POST", "/api/start", {})
        self.assertEqual(status, 201, body)
        return body

    def turn(self, client, sid, msg):
        return client.request("POST", "/api/turn", {"session_id": sid, "message": msg})

    def negotiate(self, client):
        sid = self.start(client)["session_id"]
        replies = [self.turn(client, sid, message("request", self.sku, 2, self.floor - 1))[2],
                   self.turn(client, sid, message("counter", self.sku, 2, self.floor))[2],
                   self.turn(client, sid, message("accept"))[2]]
        return sid, replies


class EndpointTests(HttpCase):
    def test_human_negotiation_over_http_uses_all_six_endpoints(self):
        with self.server() as client:
            status, _, health = client.request("GET", "/api/health")
            self.assertEqual((status, health["status"], health["engine"]), (200, "ok", "V1"))
            self.assert_schema("health_response", health)
            started = self.start(client)
            self.assert_schema("start_response", started)
            self.assertEqual(len(started["catalogue"]), 100)
            self.assertEqual(set(started["catalogue"][0]), {"sku", "name", "category", "brand", "price", "stock"})
            sid, replies = self.negotiate(client)
            for reply in replies:
                self.assert_schema("turn_response", reply)
            self.assertEqual([r["status"] for r in replies], ["awaiting_buyer", "awaiting_buyer", "completed"])
            self.assertEqual(replies[0]["seller"]["type"], "offer")
            self.assertIsNone(replies[2]["seller"])
            self.assertEqual(replies[2]["outcome"]["ended"], "deal")
            status, _, trace = client.request("GET", f"/api/trace/{sid}")
            self.assertEqual((status, trace["status"]), (200, "completed"))
            self.assert_schema("trace_response", trace)
            for event in trace["events"]:
                self.assert_schema("trace_event", event)
            status, _, replay = client.request("GET", f"/api/replay/{sid}")
            self.assertEqual((status, replay["events"]), (200, trace["events"]))
            self.assert_schema("replay_response", replay)
            status, _, metrics = client.request("GET", "/api/metrics")
            self.assertEqual((status, metrics["default_run"]["deals"]), (200, 162))
            self.assert_schema("metrics_response", metrics)

    def test_request_examples_satisfy_the_request_schema(self):
        schema = load_schema("turn_request")
        self.assertEqual(schema_errors(schema, {"session_id": "s-1", "message": message("request", "S001", 1, 5)}), [])
        self.assertTrue(schema_errors(schema, {"session_id": "s-1"}))

    def test_trace_is_refused_when_tracing_is_off_but_play_works(self):
        with self.server(trace=False) as client:
            sid, replies = self.negotiate(client)
            self.assertEqual(replies[2]["status"], "completed")
            self.assertEqual(client.request("GET", "/api/health")[2]["trace_enabled"], False)
            status, _, body = client.request("GET", f"/api/trace/{sid}")
            self.assertEqual((status, body["error"]["code"]), (409, "trace_disabled"))
            self.assertEqual(client.request("GET", f"/api/replay/{sid}")[0], 404)
            self.assertFalse((self.root / "traces").exists())

    def test_concurrent_sessions_match_a_sequential_run(self):
        with self.server() as client:
            expected = [r["seller"] for r in self.negotiate(client)[1][:2]]
            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(lambda _: self.negotiate(client), range(24)))
        self.assertEqual(len({sid for sid, _ in results}), 24)
        for _, replies in results:
            self.assertEqual([r["seller"] for r in replies[:2]], expected)


class ErrorTests(HttpCase):
    def assert_error(self, response, status, code):
        self.assertEqual(response[0], status, response[2])
        self.assertEqual(response[2]["error"]["code"], code)
        self.assert_schema("error", response[2])

    def test_malformed_requests_get_structured_errors(self):
        with self.server() as client:
            post = lambda raw, **kw: client.request("POST", "/api/turn", raw=raw, **kw)
            self.assert_error(post(b"{oops"), 400, "invalid_json")
            self.assert_error(post(b"\xff\xfe"), 400, "invalid_json")
            self.assert_error(post(b'{"a": NaN}'), 400, "invalid_json")
            self.assert_error(post(b"[" * 20000 + b"]" * 20000), 400, "invalid_json")
            self.assert_error(post(b""), 400, "invalid_request")
            self.assert_error(post(b"{}", headers={"Content-Type": "text/plain"}), 415, "unsupported_media_type")
            self.assert_error(post(b" " * (70 * 1024)), 413, "payload_too_large")
            self.assert_error(client.request("GET", "/api/nothing"), 404, "not_found")
            self.assert_error(client.request("GET", "/api/start"), 405, "method_not_allowed")
            self.assert_error(client.request("DELETE", "/api/health"), 405, "method_not_allowed")
            self.assert_error(client.request("GET", "/api/trace/s-missing"), 404, "unknown_session")
            self.assert_error(client.request("GET", "/api/replay/s-missing"), 404, "replay_not_found")
            self.assert_error(client.request("GET", "/api/replay/..%2F..%2Fetc"), 400, "invalid_request")
            self.assert_error(self.turn(client, "s-missing", message("accept")), 404, "unknown_session")
            sid, _ = self.negotiate(client)
            self.assert_error(self.turn(client, sid, message("accept")), 409, "session_completed")
            self.assert_error(client.request("POST", "/api/start", {"seed": 1}), 400, "invalid_request")

    def test_a_foreign_host_header_is_refused(self):
        with self.server() as client:
            response = client.request("GET", "/api/health", headers={"Host": "evil.example"})
            self.assert_error(response, 403, "forbidden_host")

    def test_internal_errors_do_not_leak_details(self):
        def boom(*_):
            raise RuntimeError("secret internal detail")

        with self.server() as client:
            client.server.api.sessions.start = boom
            log = io.StringIO()
            with contextlib.redirect_stderr(log):
                response = client.request("POST", "/api/start", {})
        self.assert_error(response, 500, "internal_error")
        self.assertNotIn("secret", str(response[2]))
        self.assertIn("secret internal detail", log.getvalue())


class StaticTests(HttpCase):
    def test_static_files_are_served(self):
        with self.server() as client:
            status, headers, body = client.request("GET", "/")
            self.assertEqual((status, b"<title>" in body), (200, True))
            self.assertTrue(headers["Content-Type"].startswith("text/html"))
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(client.request("GET", "/app.js?v=1")[2], b"1;")
            status, headers, body = client.request("HEAD", "/app.js")
            self.assertEqual((status, body, headers["Content-Length"]), (200, b"", "2"))

    def test_nothing_outside_the_static_directory_is_served(self):
        (self.static / "link.txt").symlink_to(self.root / "private.txt")
        with self.server() as client:
            for path in ("/../private.txt", "/%2e%2e/private.txt", "/..%2fprivate.txt", "/link.txt", "/.secret",
                         "/%00", "/missing.html", "/" + "a" * 5000):
                status, _, body = client.request("GET", path)
                self.assertEqual(status, 404, path[:40])
                self.assertNotIn("private", str(body))
            self.assertEqual(client.request("POST", "/app.js", {})[0], 405)

    def test_a_missing_frontend_directory_is_a_clear_404(self):
        with running_server(static_dir=self.root / "absent") as client:
            status, _, body = client.request("GET", "/")
            self.assertEqual((status, body["error"]["code"]), (404, "not_found"))
            self.assertEqual(client.request("GET", "/api/health")[2]["frontend_present"], False)


if __name__ == "__main__":
    unittest.main()
