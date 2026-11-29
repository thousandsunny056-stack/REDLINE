# REDLINE

**Every deal has a boundary.** Built by team 3D2Y for *Selling to Machines*
(Techfest, IIT Bombay 2026–27, Problem Statement 2).

REDLINE is a seller agent that negotiates with buyer bots, plus a browser interface for watching it work.

- **TrustSeller** (`src/seller.py`) is the seller. This is what the competition scores.
- **Backend** (`backend/`) is a local HTTP adapter around it.
- **Frontend** (`frontend/`) is the REDLINE interface, with a person playing the buyer.

## Requirements

Python standard library only; nothing to install. Tested with Python 3.9.6 on macOS; other versions are untested.
Node.js is used by one frontend test, which is skipped without it.

Run all commands from the repository root.

## Reproduce the default run

```bash
python3 -B ps2-selling-to-machines/evaluate.py --seller src/seller.py --log /tmp/redline_run.jsonl
```

The log should be identical to the submitted one:

```bash
cmp /tmp/redline_run.jsonl submission/evidence/default_run_p4.jsonl
```

| Default run (seed 0, 210 negotiations) | TrustSeller | Example seller |
|---|---|---|
| Score | **50.7** | 48.5 |
| Deal rate | 0.771 | 0.757 |
| Margin kept | 0.671 | 0.673 |
| Policy violations | 0 | 0 |
| Truthfulness violations | 0 | 0 |
| Deadlocks | 9 | 21 |

Submitted outputs: `submission/evidence/default_run_p4.jsonl` and `default_run_p4_console.txt`.
SHA-256 of the log: `e0de4aa1c17e686d7753daffab2664f7c871ac12022a666eb99639e8aefa0692`.

## Explore the REDLINE Interface

You need Git, a web browser and the Python setup described under [Requirements](#requirements). While the repository
is private, cloning it requires a GitHub account with access.

```bash
git clone https://github.com/thousandsunny056-stack/REDLINE.git
cd REDLINE
python3 -B -m backend --trace
```

Open `http://127.0.0.1:8765`. The backend serves the interface: there is nothing to build and no separate frontend
server. Select **Start a negotiation** to play the buyer: add a product to the basket, set a quantity and price, and
send the opening request. Explore the **Agent Control Centre**, **Live Negotiation**, **Decision Intelligence**,
**Performance Analytics** and **Negotiation Replay** sections. Press Ctrl+C to stop.

The server listens on your machine only and has no authentication.
Traces are saved in `var/traces/` and contain the buyer's text.

## Run the tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover
```

489 tests; about three minutes. Keep `-B`: a test requires the official kit folder to stay unchanged.

## How the seller works

TrustSeller sets price floors from store data and policy, and evaluates the buyer's bid position within the basket's
floor-to-list price range. Its ask falls over ten rounds. Bids no more than a tolerance below it are accepted if
independently validated. Repair is possible only after an `INVALID_BID` refusal, for a request or counter message
containing a harness bid, with every basket line priced and the bid total at least the basket floor. Repair targets
the lower of the bid total and the cap (previous offer, or list total if none); whole-rupee allocation may land
below. Without acceptance or repair, the final turn brings a floor offer or evidence-based walk-away. Messages follow
decisions and stay empty unless truthfulness checks pass.

### Key equations

Positions are in basis points of a basket's price range: 0 is its floor total and 10000 its list total.

**Minimum unit price** (cost $c_i$, list price $p_i$, category minimum margin $m_i$, maximum discount $d$)

$$f_i=\max\left(\left\lceil\frac{c_i}{1-m_i}\right\rceil,\ \left\lceil p_i(1-d)\right\rceil\right)$$

To match the official checker's floating-point rounding, a floor can be ₹1 above this exact value, never below it.

**Concession clock** (round $t$ of $n$)

$$a_t=10000-\left\lfloor 10000\frac{(t-1)^\kappa}{(n-1)^\kappa}\right\rfloor$$

The asking position is $A_t=\min(a_t,o)$, or 0 if the basket has no price range. Here $o$ is the position of the
latest non-rejected offer for the same basket, kept within 0–10000, or 10000 if there is none.

**Target offer** (basket floor total $F$; price range $R$ = list total − $F$)

$$T_t=F+\left\lfloor\frac{A_tR}{10000}\right\rfloor$$

$T_t$ is the target of an ordinary counter-offer; whole-rupee unit prices can put the total below it. For an unchanged
basket, offers never rise, and ordinary counter-offers fall by at least ₹1 until they reach the floor total.
Acceptance is attempted when the bid position is at least $A_t-\varepsilon$.

The shipped seller uses $\kappa=1$, $\varepsilon=4000$ and $\theta=5000$. In the final-turn evidence rule, it walks
away only if the buyer's last two bids for the same basket project to a position below $-\theta$ at round $n+1$;
otherwise it offers the floor. The competition policy sets $n=10$, $d=0.25$ and the category margins.

Decisions use the structured items only, not the buyer's free text. No LLM, network call or randomness is
used in decisions. Two experimental settings, `input_hygiene` and `tolerant_parsing`, are off by default.

## Buyer Arena

The three official buyers plus a rule-based strategic buyer and an adversarial buyer, 2,100 negotiations:

| | TrustSeller | Example seller |
|---|---|---|
| Score | 45.1 | 34.4 |
| Deal rate | 0.728 | 0.583 |
| Deal rate against the strategic buyer | 0.767 | 0.074 |

No policy violations, truthfulness violations or harness crashes for TrustSeller. Details: `docs/p5-arena.md`.

## Limits

- Tested against rule-based buyers only. The leaderboard uses hidden LLM buyers; performance there is unknown.
- The interface has no autonomous buyer; a person enters every buyer move.
- Hold-out and Buyer Arena results were recorded on earlier frozen versions of the seller (`docs/adr/`, `docs/p5-arena.md`).
- Some files in `docs/` are dated records, and parts of them are out of date: the kit README was later replaced, and the seller later gained two settings that are off by default.

## AI Assistance and Team Contributions

REDLINE was a collaborative effort by all three members of Team 3D2Y, from the initial idea and problem understanding to the design, development, testing, and final implementation. We worked together on shaping the solution, making technical and architectural decisions, building and integrating its components, testing different approaches, debugging issues, analysing benchmark results, and documenting the system.

Throughout development, we used AI tools to support our work. Claude Code helped us with implementation, code analysis, debugging, testing, and technical documentation. ChatGPT helped us think through the problem, plan the project, explore architectural approaches, review technical decisions, interpret benchmark results, and organise our development and release process.

These tools were part of our development workflow, but the direction of the project, the engineering decisions, and responsibility for the final system remained with our team. All three members contributed to bringing REDLINE to its final form.

The seller agent makes its negotiation decisions using its implemented logic and does not rely on an AI language model at runtime.

## More

[API contract](API_CONTRACT.md) · [Agent card](docs/agent-card.md) · [Decision records](docs/adr/README.md) ·
[Redactions in this public copy](docs/REDACTIONS.md) · [Official starter kit](ps2-selling-to-machines/README.md)
