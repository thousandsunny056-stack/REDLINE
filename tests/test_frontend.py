"""REDLINE frontend: files are served by the backend, the page is self-contained and safe, every endpoint it calls
exists, and its data model works on real backend output (the model tests need Node and are skipped without it)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from .backend_support import ROOT, message, running_server, stocked_product

from backend.config import ServerConfig
from backend.sessions import SessionService

FRONTEND = ROOT / "frontend"
ENDPOINTS = {"/api/health", "/api/metrics", "/api/start", "/api/turn", "/api/trace/", "/api/replay/"}
UNSAFE = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function\(")
EXTERNAL = re.compile(r"(?:https?:)?//(?!www\.w3\.org/2000/svg)[a-z0-9-]+\.[a-z]{2,}", re.I)
IMPORT = re.compile(r"""(?:from|import)\s+['"](\.{1,2}/[^'"]+)['"]""")


def files(*suffixes):
    return sorted(p for p in FRONTEND.rglob("*") if p.is_file() and p.suffix in suffixes)


def text(path):
    return path.read_text(encoding="utf-8")


class FrontendFileTests(unittest.TestCase):
    def test_every_file_is_served_with_its_content_type(self):
        expected = {".html": "text/html", ".js": "javascript", ".css": "text/css", ".svg": "image/svg+xml"}
        served = files(*expected)
        self.assertGreaterEqual(len(served), 10)
        with running_server(static_dir=FRONTEND) as client:
            for path in served:
                url = "/" + path.relative_to(FRONTEND).as_posix()
                status, headers, body = client.request("GET", url)
                self.assertEqual(status, 200, url)
                self.assertIn(expected[path.suffix], headers["Content-Type"], url)
                self.assertEqual(body, path.read_bytes(), url)
            self.assertEqual(client.request("GET", "/")[2], (FRONTEND / "index.html").read_bytes())

    def test_the_page_is_self_contained_with_a_strict_content_policy(self):
        page = text(FRONTEND / "index.html")
        self.assertIn("default-src 'self'", page)
        self.assertNotIn("unsafe-inline", page)
        self.assertFalse(re.search(r"<style|\sstyle=|\son[a-z]+=", page), "inline style or handler")
        self.assertFalse(re.search(r"<script(?![^>]*\ssrc=)", page), "inline script")
        for reference in re.findall(r"""(?:href|src)=["']([^"'#]+)["']""", page):
            self.assertTrue((FRONTEND / reference.lstrip("/")).is_file(), reference)

    def test_no_unsafe_dom_writes_and_no_external_resources(self):
        for path in files(".js", ".css", ".html", ".svg"):
            body = text(path)
            self.assertIsNone(UNSAFE.search(body), path.name)
            self.assertIsNone(EXTERNAL.search(body), f"{path.name}: {EXTERNAL.search(body)}")

    def test_every_import_resolves(self):
        for path in files(".js"):
            for target in IMPORT.findall(text(path)):
                self.assertTrue((path.parent / target).resolve().is_file(), f"{path.name} -> {target}")

    def test_the_client_calls_exactly_the_six_endpoints(self):
        found = set()
        for path in files(".js"):
            found |= set(re.findall(r"""['"`](/api/[a-z]+/?)""", text(path)))
        self.assertEqual(found, ENDPOINTS)

    def test_branding_and_palette_are_present(self):
        page = text(FRONTEND / "index.html")
        for words in ("REDLINE", "Autonomous Commerce Intelligence", "Built by 3D2Y"):
            self.assertIn(words, page)
        styles = " ".join(text(p) for p in files(".css")).upper()
        for colour in ("#310B19", "#791B32", "#C62E4B", "#F5F3EF", "#222222", "#B9B5B2"):
            self.assertIn(colour, styles)


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class FrontendModelTests(unittest.TestCase):
    def fixture(self, directory):
        """Real backend output: a traced negotiation that ends in a deal."""
        sku, row, floor = stocked_product()
        service = SessionService(ServerConfig(trace_enabled=True, trace_dir=directory / "traces"))
        sid = service.start().session_id
        service.turn(sid, message("request", sku, 2, floor - 1, "opening"))
        service.turn(sid, message("counter", sku, 2, floor, "again"))
        session = service.turn(sid, message("accept", text="done")).session
        path = directory / "fixture.json"
        path.write_text(json.dumps({"events": list(session.events), "transcript": list(session.transcript),
                                    "outcome": session.outcome, "sku": sku, "list_price": row["price"]}),
                        encoding="utf-8")
        return path

    def test_model_functions_on_unit_and_real_data(self):
        with tempfile.TemporaryDirectory() as temp:
            done = subprocess.run(
                [shutil.which("node"), "--test", str(ROOT / "tests" / "frontend" / "model.test.mjs")],
                env=dict(os.environ, REDLINE_FIXTURE=str(self.fixture(Path(temp)))), cwd=str(ROOT),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
