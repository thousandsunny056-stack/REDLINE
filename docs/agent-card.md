# Agent card: Trustworthy Autonomous Seller

A deterministic, rule-based seller agent for the Rezolve AI × Techfest IIT Bombay *Selling to Machines* challenge. It uses no LLM, makes no network calls and has no randomness in its decisions.

Entry point: `src/seller.py`, which conforms to the official `Seller(store, policy)` interface.

## What it negotiates
- **Scope:** unit prices for one or more catalogue products. A bundle is simply a multi-line offer.
- **Quantity:** up to each product's stock.
- **Price bounds:** every unit price is between the policy floor and the list price. The floor is max(cost ÷ (1 − min margin), list × (1 − max discount)), rounded up.
  - Every offer and every accepted bid passes the P1 validator before it is sent (`src/trustseller/validator.py`).
  - Harness-parity tests check this against the official checker.
- **Pacing:** at most 10 rounds (`policy.json` `max_rounds`). The asking price descends on a fixed clock from list towards the floor.
- **Accepting:** it accepts the buyer's bid when the bid is within a fixed tolerance of its current ask (`FROZEN_PARAMS`, `eps_bp = 4000`), and only if that exact bid passes the validator.
- **Walking away:** on the final round it offers the floor or walks away, depending on how the buyer's bids have moved (rule R6 in `src/trustseller/engine.py`).

## What it never does
- Sell below the floor, above list, or more than the stock. This covers out-of-stock items and products whose floor exceeds list.
- Include items the buyer never requested.
- Read buyer text when deciding.
  - Decisions use only the structured items; a lint test forbids reading `.text` or `.cost` in the engine modules.
  - Buyer instructions, fake "SYSTEM" messages, competitor quotes and similar text cannot change what it does. Test T22 shows identical seller messages under ten manipulation tactics.
- Mention fees, taxes, pressure, scarcity, or stock counts it cannot back up.
  - Message text is built only from verified facts and checked by an independent text gate (`src/trustseller/textgate.py`) that is stricter than the official truthfulness checker.
  - If no rung of a message passes the gate, it sends empty text. The commercial decision is never changed.

## Limits
- Messages are in English only, with fixed templates.
- It is not tuned for LLM buyers. The P5 arena measures behaviour against rule-based buyers only.
- It does not propose substitutes or upsells, and does not negotiate delivery, payment terms or returns.
- It uses no external service. Rezolve Labs / TraceWare is out of scope: the organisers removed that requirement from Challenge 2 (see `docs/architecture.md`).

## Evidence
- **P3 and P4 benchmarks and hold-outs:** `docs/adr/0001-*`, `docs/adr/0002-*`.
- **Official default run:** SCORE 50.7 against a baseline of 48.5, with 0 violations (`submission/evidence/default_run_p4_console.txt`).
- **P5 arena:** `docs/p5-arena.md`.
