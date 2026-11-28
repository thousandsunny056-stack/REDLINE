"""Helpers for the backend tests: recorded V1 negotiations, a running server and a small JSON-schema checker."""
from __future__ import annotations

import http.client
import json
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(ROOT / "src"), str(ROOT / "ps2-selling-to-machines")):
    if _path not in sys.path:
        sys.path.insert(0, _path)
sys.dont_write_bytecode = True

import harness  # noqa: E402

EVIDENCE_LOG = ROOT / "submission" / "evidence" / "default_run_p4.jsonl"
EVIDENCE_LOG_SHA256 = "e0de4aa1c17e686d7753daffab2664f7c871ac12022a666eb99639e8aefa0692"
SCHEMA_DIR = ROOT / "backend" / "schemas"
BUYER_KEYS = ("type", "items", "text")


def recorded_negotiations():
    with open(EVIDENCE_LOG, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def buyer_messages(record):
    return [{k: m[k] for k in BUYER_KEYS if k in m} for m in record["transcript"] if m["from"] == "buyer"]


def stocked_product(minimum=3, skip=0):
    """``(sku, row, floor)`` of an in-stock official product."""
    store, policy = harness.load_store(), harness.load_policy()
    found = [sku for sku, row in sorted(store.items())
             if row["stock"] >= minimum and harness.floor_price(row, policy) < row["price"]]
    sku = found[skip]
    return sku, store[sku], harness.floor_price(store[sku], policy)


def message(kind, sku=None, qty=1, price=None, text="hello"):
    out = {"type": kind, "text": text}
    if sku is not None:
        item = {"sku": sku, "qty": qty}
        if price is not None:
            item["unit_price"] = price
        out["items"] = [item]
    return out


class Client:
    def __init__(self, port):
        self.port = port
        self.server = None

    def request(self, method, path, body=None, raw=None, headers=None):
        """``(status, headers, decoded JSON or bytes)``."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = dict(headers or {})
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
        if raw is not None:
            sent.setdefault("Content-Type", "application/json")
        try:
            connection.request(method, path, body=raw, headers=sent)
            response = connection.getresponse()
            data = response.read()
            kind = response.getheader("Content-Type", "")
            if kind.startswith("application/json") and data:
                data = json.loads(data.decode("utf-8"))
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()


@contextmanager
def running_server(**overrides):
    from backend.config import ServerConfig
    from backend.server import build_server

    server = build_server(ServerConfig(port=0, **overrides), quiet=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = Client(server.server_address[1])
        client.server = server
        yield client
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is_type(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def schema_errors(schema, value, root=None, path="$"):
    """The subset of JSON Schema the contract uses: type, enum, const, required, properties,
    additionalProperties (false or a schema), items and local $ref."""
    root = schema if root is None else root
    if "$ref" in schema:
        return schema_errors(root["definitions"][schema["$ref"].rsplit("/", 1)[1]], value, root, path)
    if "const" in schema and value != schema["const"]:
        return [f"{path}: expected {schema['const']!r}, got {value!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} not in {schema['enum']}"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, n) for n in names):
            return [f"{path}: expected {names}, got {type(value).__name__}"]
    errors = []
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        errors += [f"{path}: missing {k}" for k in schema.get("required", ()) if k not in value]
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                errors += schema_errors(properties[key], item, root, f"{path}.{key}")
            elif extra is False:
                errors.append(f"{path}: unexpected {key}")
            elif isinstance(extra, dict):
                errors += schema_errors(extra, item, root, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors += schema_errors(schema["items"], item, root, f"{path}[{index}]")
    return errors


def load_schema(name):
    with open(SCHEMA_DIR / f"{name}.schema.json", encoding="utf-8") as fh:
        return json.load(fh)
