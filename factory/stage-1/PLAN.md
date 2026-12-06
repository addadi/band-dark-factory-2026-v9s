# Stage 1 plan — Dispatch: one order per courier

Spec opened: 2026-12-06T14:59:04+02:00 (T+0). Budget: **70 minutes** (accept by 16:09).

## Milestones
| Milestone | Due |
|---|---|
| Tester first batch committed | T+10 (15:09) |
| First runnable build (container answers /health, POST /orders works with base policy) | T+20 (15:19) |
| First full-volume measurement (Evaluator, 5000 orders / 200 couriers, in container) | T+30 (15:29) |
| Last slice READY | T+50 (15:49) |
| O-ship + freeze | T+55 (15:54) |

## Working rules (binding on every seat, Lead included)
1. Build against this contract; a contract question is a `DECISION NEEDED` within 5 minutes, not a guess.
2. Builders commit runnable increments every slice; never leave `main` unable to start.
3. One measurement owner: the Evaluator measures value + latency at full volume in the container (`docker run --cpus 2 --memory 3g`), commits to `factory/stage-1/evaluator/`; everyone else cites it.

## Mode: PARALLEL (disjoint file sets)

## Contract

Language: **Python 3.12, standard library only** (`python:3.12-slim` image, no pip install). HTTP: `http.server.ThreadingHTTPServer`, HTTP/1.1 keep-alive, binds `0.0.0.0:$PORT` (default 8080). Data dir `$DATA_DIR` (default `/data`, created at start).

### Files and owners
| Path (under `stage-1/`) | Owner |
|---|---|
| `Dockerfile`, `RUN.md`, `.gitignore` (Lead commits initial), `app/server.py`, `app/store.py`, `app/main.py` | Builder A |
| `app/validate.py`, `app/domain.py`, `app/money.py` | Builder B |
| `app/policy/__init__.py` (the one selector switch), `app/policy/base.py`, `app/policy/opt*.py` | Optimizer |
| `checks/` | Tester |

Entry point: `python -m app.main` from `stage-1/`.

### Server (A) ↔ domain (B)
- `server.py` does, in the spec §4 check order: token → permission → path ids (via domain lookups) → body (`validate.py`) → `Idempotency-Key` presence/length (same step as body) → repeated key (§10) → hand to domain (domain does `stale_time` then state checks).
- One process-wide `threading.Lock` held by the server around every request that touches state (reads included), from the idempotency lookup to the journal fsync.
- Errors: domain/validate raise `ApiError(status:int, code:str, message:str)` defined in `app/domain.py`; server renders `{"error":{"code","message"}}`.
- `domain.State` API (B):
  - `State.from_reset(body) -> State` (body validated by `validate.reset(body)`), `State.from_doc(doc) -> State` (raises `ValueError` on anything it did not produce), `state.to_doc() -> dict` (JSON-safe).
  - `state.caller(token) -> ("customer"|"courier"|"ops", id) | None`.
  - `state.has_order(oid)`, `state.has_courier(cid)`, `state.order_owner(oid) -> customer_id`.
  - Mutations return `(status:int, body:dict, delta:dict)`: `place_order(customer_id, body)`, `report(courier_id, body)`, `tick(body)`. A refusal raises `ApiError` and changes nothing.
  - Reads return `(status, body)`: `get_order(oid)`, `list_orders(query:dict)`, `get_courier(cid)`, `ledger(query)`, `summary()`.
  - `state.apply_delta(delta)` re-applies a mutation's effect exactly (used by replay). Delta shape (B's): `{"orders":{oid: full order}, "couriers":{cid: full courier incl. internal fields}, "ledger":[entries appended], "max_at":int, "queues":{cid:[oid]}, "next_seq":int}`.
- `validate.py` (B): `reset(body)`, `order(body, restaurants)`, `report(body)`, `tick(body)`, `orders_query(q, known)`, `ledger_query(q, known)`; raise `ApiError(422,"validation_failed",...)`.

### Persistence (A): `store.py`
- `$DATA_DIR/journal.jsonl`; one line per completed state-changing request or stored refusal: `{"delta": <delta or null>, "idem": [scope, key, fingerprint, status, body] or null}`; `write + flush + os.fsync` **before** the response is sent.
- Reset/import: write `journal.tmp` with first line `{"base": <doc>}`, fsync, `os.replace` onto `journal.jsonl`, fsync the dir.
- Start: replay journal (base doc then deltas + idem entries). A torn last line is ignored.
- Idempotency store: key `(caller scope, key)`, fingerprint = method + path + canonical JSON of parsed body (`json.dumps(sort_keys=True, separators)`); stores responses from the repeated-key step on (successes and refusals incl. `stale_time`, `wrong_state`, `no_capacity`).
- Export doc: `{"format":"dispatch-export-v1","state":state.to_doc(),"idem":[...]}`; import refuses (422, no change) anything else.

### Decision boundary (B calls, Optimizer implements)
`app/policy/__init__.py`: `POLICY = "base"` — the one selector switch; `get(name)` returns a module; env `DISPATCH_POLICY` overrides only for tests.
Every policy module exposes `decide(view, event, deadline) -> decision` and may raise `policy.Overrun`.
```
view = {"at": int,
  "restaurants": {rid: {"x","y","prep_seconds"}},
  "couriers": {cid: {"status","location":{x,y},"order_id","free_at":int,"free_location":{x,y}}},
  "pending": {oid: {"order_id","restaurant_id","dropoff","price","placed_at","ready_at","promised_by"}},  # accepted, undispatched
  "queues": {cid: [oid, ...]}}
event = {"kind": "order"|"report"|"tick", "at": int, "order": {...candidate with its order_id, kind "order" only}}
decision = {"accept": bool (order only), "queues": {cid: [oid]}, "dispatches": [[cid, oid], ...]}
```
`free_at/free_location` (domain computes, from §7 courier behaviour): idle → (at, location); to_pickup → max(at, max(dispatched_at + travel(loc, rest), ready_at) + travel(rest, dropoff)), dropoff; to_dropoff → max(at, picked_up_at + travel(rest, dropoff)), dropoff.

### Guards in the domain (B), independent of the policy
1. Dispatch guard (§1.1–1.3, §8): drop any dispatch naming a non-idle courier, an order not pending, or a courier/order twice; drop dispatched/unknown ids from queues.
2. Overdue guard (§1.4): after the decision, every pending order with `promised_by <= at`, in `promised_by` then `order_id` order, goes to the nearest idle courier (travel to restaurant, tie lowest `courier_id`) while any idle courier remains.
3. Answer-time guard: when the selected policy is not `base`, call it with `deadline = now + 0.35 s`; on `Overrun` or return after the deadline, call `base.decide` on the same view/event and use its decision. Env `DISPATCH_FORCE_OVERRUN=1` makes every non-base call count as an overrun (the test forces it).
4. Money (§9) is computed once at the `delivered` transition and stored in the ledger entry.

### Time budget per request
At 200 couriers / 5,000 orders: every response ≤ **500 ms** measured in the container (limit 1 s); non-base decision share 350 ms, base fallback ≤ 150 ms. Start to healthy ≤ 10 s with a full day's journal.

## Slices
| Id | Req § | Owner | Owned paths | Depends | Est |
|---|---|---|---|---|---|
| A1 | §2, §4, §5 | Builder A | Dockerfile, RUN.md, app/main.py, app/server.py | — | 15 |
| A2 | §10, §1 concurrency | Builder A | app/server.py | A1 | 15 |
| A3 | §2 restart, §4 reset | Builder A | app/store.py | A1, B2 delta | 15 |
| A4 | §11 | Builder A | app/store.py, app/server.py | A3 | 10 |
| B1 | §4, §6, §7, §8 validation, query params | Builder B | app/validate.py | — | 15 |
| B2 | §3, §6, §7, §8 state, transitions, refusals, stale_time | Builder B | app/domain.py | B1 | 15 |
| B3 | §1 guards 1–3, §9 money/ledger/summary/value | Builder B | app/domain.py, app/money.py | B2, O1 | 15 |
| B4 | §6 list, §9 ledger pagination, to_doc/from_doc/apply_delta | Builder B | app/domain.py | B2 | 10 |
| O1 | §12 starting policy + selector | Optimizer (review: Builder A) | app/policy/__init__.py, base.py | — | 20 |
| O-ship | §9 value vs base | Optimizer (review: Builder A, check: Tester) | app/policy/opt*.py, selector | O1 | due T+55 |
| T | all | Tester | checks/, REQMAP, GAPS | — | first batch T+10 |

Slice `READY` → Tester; Tester's slice verdict → owner, cc Lead + Auditor.

## PLAN update 15:32 (T+33)
- Slice **A5** (Builder A, `app/store.py`, `app/server.py`; est 10 min, READY by 15:45): per R1-9, the journal record is written and flushed to the OS before the response; `os.fsync` leaves the response path (background or none). Tester re-checks with the kill -9 restart checks; Evaluator measures the full-volume day at the A5 revision.
- Working rule 4: any latency over 0.5 s goes to the Lead with a profile at once (as the Optimizer did); no seat retries a timing failure more than once.

## Freeze 15:46 (T+47)
All slices passed (A1–A5, B1–B4, O1; O-ship = optb as selected at f9377e6, reviewed by Builder A at 47128e5/6aec5cc, run by the Tester's suite at f9377e6). Proven RESULT: Evaluator e4e2e74 at f9377e6, 0 broken. Stage folder frozen at e4e2e7450a6247c4fd3a4978e5991ce3e18fe1a9 (stage-1/ differs from f9377e6 only in checks/). Commits to stage-1/ from now only answer a FIX. Stage VERIFY sent to the Auditor.

## Accepted 2026-12-06T15:59:34+02:00
Auditor VERDICT PASS 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9. Clock: opened 2026-12-06T14:59:04+02:00, accepted 2026-12-06T15:59:34+02:00.
