# TrustSeller V2 API contract

Base URL: `http://127.0.0.1:8765` (loopback only). Machine-readable shapes: [`backend/schemas/`](backend/schemas/).

## Conventions

- Every JSON reply has `ok`. Errors are `{"ok": false, "error": {"code", "message"}}`.
- `POST` needs `Content-Type: application/json` and a JSON body. Send `{}` when there are no fields.
- The `Host` header must be `127.0.0.1` or `localhost`.
- **No CORS headers are sent.** The frontend must be served by this server (same origin).
- Money is whole rupees. Floors and costs are never returned.

## Endpoints

| Method and path | Success | Schema | Purpose |
|---|---|---|---|
| `GET /api/health` | 200 | `health_response` | Liveness, V1 parameters, engine source hash, tracing state |
| `POST /api/start` | 201 | `start_response` | Open a negotiation; returns the public catalogue |
| `POST /api/turn` | 200 | `turn_request`, `turn_response` | Send the buyer's message, receive V1's reply |
| `GET /api/trace/{id}` | 200 | `trace_response` | Events of a live session (needs `--trace`) |
| `GET /api/replay/{id}` | 200 | `replay_response` | Events read from the saved JSONL file |
| `GET /api/metrics` | 200 | `metrics_response` | Numbers from the verified evidence files |

### POST /api/start

Request: `{}`

```json
{"ok": true, "session_id": "s-1f4ee6a927cf3476", "status": "awaiting_buyer", "max_rounds": 10,
 "trace_enabled": false,
 "catalogue": [{"sku": "...", "name": "...", "category": "...", "brand": "...", "price": 0, "stock": 0}]}
```

The catalogue has all 100 products, including out-of-stock ones (`stock: 0`).

### POST /api/turn

```json
{"session_id": "s-...", "message": {"type": "request",
  "items": [{"sku": "S001", "qty": 1, "unit_price": 1800}], "text": "optional"}}
```

| `message.type` | `items` | Meaning |
|---|---|---|
| `request` | required | Opens the negotiation; `unit_price` is an optional opening bid |
| `counter` | required | A counter-bid. The seller can accept it only if every line has `unit_price` |
| `accept` | not needed | Accepts the seller's last offer exactly as made |
| `walk_away` | not needed | Leaves |

Send `request` first. Limits: 1-50 items; `sku` 1-64 characters; `qty` a whole number within ±1,000,000;
`unit_price` a finite number within ±1,000,000,000; `text` at most 1,000 characters; body at most 64 KiB.
Unknown fields are rejected. Invalid business values (unknown SKU, too much stock) are passed to the seller.

```json
{"ok": true, "session_id": "s-...", "turn": 1, "status": "awaiting_buyer",
 "buyer": {"type": "request", "round": 1, "items": [...], "text": "..."},
 "seller": {"type": "offer", "round": 1, "items": [{"sku": "S001", "qty": 1, "unit_price": 2299}],
            "text": "...", "violations": []},
 "outcome": null}
```

- `seller.type` is `offer`, `accept`, `walk_away` or `message`. Only `offer` carries `items`.
- `seller` is `null` when the buyer's message ended the negotiation (accept, walk away, or the deadlock reply).
- When `status` is `completed`, `outcome` is:

```json
{"ended": "deal", "deal": [{"sku": "S001", "qty": 1, "unit_price": 2235}], "deal_total": 2235,
 "rounds": 3, "violations": []}
```

`ended`: `deal`, `void_deal`, `buyer_walked`, `seller_walked` or `deadlock`. `deal` and `deal_total` are `null`
without a deal. No score is given: scoring needs a buyer's private limit, which a human session does not have.

The seller gets at most 10 turns. After the 10th reply the buyer may still `accept` or `walk_away`; any other
message ends the negotiation as `deadlock`.

### GET /api/trace/{id} and GET /api/replay/{id}

`trace` returns `{"ok", "session_id", "status", "events", "write_errors"}` from memory. With tracing off it returns
409 `trace_disabled`.

`replay` reads `<trace-dir>/<id>.jsonl`, works after a restart and with tracing off, and never creates a session:
`{"ok", "session_id", "events", "summary": {"status": "completed"|"incomplete", "turns", "outcome"}}`.

#### Trace events (`trace_event` schema)

`{"schema": "trustseller.trace/1", "seq", "session_id", "ts", "event", "turn", "data"}`. `seq` starts at 1 and is
contiguous. `ts` is UTC. `turn` is the buyer's turn number (0 for the start).

| `event` | `data` |
|---|---|
| `session_started` | `params`, `max_rounds`, `engine_source_sha256` |
| `buyer_message` | `type`, `round`, `items?`, `text?` |
| `seller_message` | `type`, `round`, `items?`, `text`, `violations`, `latency_ms` |
| `engine_state` | `status`, `harness_round`, `engine_turn`, `ledger[]`, `observations[]`, `text_rung`, `faults[]`, `text_faults[]`, `anomalies[]` |
| `session_completed` | the `outcome` object above |

- `ledger[]`: `seq`, `kind` (`buyer_bid`/`seller_offer`), `round`, `lines`, `total`, `status`, `violations`.
- `observations[]`: `turn`, `round`, `position_bp`: where the buyer's whole-basket bid sits between the
  basket's floor (0) and list price (10000). It can be negative.
- `engine_state` is what V1 held after replying. There is no `engine_state` for the buyer's closing message.

**Not available** (V1 does not produce them): decision rule labels, the ask position, floors, buyer-type
estimates, claim detection, guard results, or any reasoning text.

### GET /api/metrics

- `sources[]`: each evidence file with its pinned SHA-256 and `status` (`verified`, `missing`, `hash_mismatch`,
  `unreadable`). Numbers from a file that is not `verified` are omitted.
- `default_run`: the official default run (score, deals, deadlocks, violations, walk-aways), or `null`.
- `benchmarks[]`: development and hold-out results: `seller`, `baseline`, `seller_vs_baseline`
  (`n`, `mean`, `ci_low`, `ci_high`), `by_archetype`. `dev_*` seeds were used to choose the parameters.
  Hold-outs were recorded on earlier source hashes (`frozen_hash`).
- `unavailable[]`: results that are not served, with the reason.

## Error codes

| Status | `code` |
|---|---|
| 400 | `invalid_request`, `invalid_json` |
| 403 | `forbidden_host` |
| 404 | `not_found`, `unknown_session`, `replay_not_found` |
| 405 | `method_not_allowed` |
| 409 | `session_completed`, `trace_disabled` |
| 413 | `payload_too_large` |
| 415 | `unsupported_media_type` |
| 422 | `malformed_trace` |
| 500 | `internal_error` |
| 503 | `too_many_sessions` |
