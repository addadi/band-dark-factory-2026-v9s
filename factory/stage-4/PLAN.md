# Stage 4 plan — cancellations, couriers going offline, undone reports, two-restaurant orders

Spec opened: 2026-12-06T17:47:19+02:00 (T+0). Budget: **70 minutes** (accept by 18:57).
`stage-4/` is an exact copy of the accepted `stage-3/` as committed at 3ab56d01860f0d60e7380fdaaa90982fd35efea5 (git archive; no symlinks, no nested repo).

## Working rules (binding on every seat, Lead included) — from factory/stage-4/RETRO.md
1. **Freeze means freeze.** From the Lead's freeze NOTE, no seat commits to `stage-4/` and no seat starts a heavy run, except to answer a `FIX` or the Auditor's own `VERIFY` runs. A defect found after the freeze goes to the Lead as `DECISION NEEDED` *before* any commit; an improvement goes to `factory/FOLLOWUPS.md`. Before every heavy run, read `git log -3` for a freeze commit.
2. **Rule table first, review within 10 minutes.** Each Builder writes the spec's rules for its slice as table cells in its design note and as tests *before* the code; the partner reviews every slice commit within 10 minutes of its READY (one check run cited), so a defect lands before the freeze, not after it.
3. **One guard mode per guard rule, listed at opening.** The Tester and the Auditor list the stage-4 guard rules from the contract below in the Tester's first batch; each rule gets its own guard mode offering an item that breaks only that rule.

Carried (still binding): same-revision container pairs only, one day per call; profile before assigning; one candidate from T+40.

## Milestones
| Milestone | Due |
|---|---|
| Tester first batch (incl. guard-mode list) | T+10 (17:57) |
| First runnable build (cancel, offline, undo, two restaurants, base v4) | T+25 (18:12) |
| First full-volume measurement (base + current candidate, same revision, container) | T+30 (18:17) |
| Ship candidate named | T+40 (18:27) |
| Last slice READY | T+50 (18:37) |
| O-ship + freeze | T+55 (18:42) |

## Mode: PARALLEL (disjoint file sets)

## Contract (changes from factory/stage-3/PLAN.md; everything else stands)

### Files and owners (under `stage-4/`)
| Path | Owner |
|---|---|
| `Dockerfile`, `RUN.md`, `app/main.py`, `app/server.py`, `app/store.py`, `app/history.py`, `app/compat.py`, `app/eta.py`, `app/console.html`, `demo/`, `tests/a/` | Builder A |
| `app/validate.py`, `app/domain.py`, `app/money.py`, `app/traffic.py`, `tests/` (except `tests/a/`) | Builder B |
| `app/policy/` | Optimizer |
| `checks/` | Tester |

### Data model (v4 state document; Builder B publishes its exact shape in `factory/stage-4/design-b.md` in the first commit, before code)
- Order: status gains `cancelled`; fields `cancelled_at`, `second_restaurant_id`, `second_ready_at`, `second_picked_up_at` (null by default). Stop kinds `pickup`, `second_pickup`, `dropoff`.
- Courier: `offline` (bool). Per courier, the undo record of its last accepted stop report: the pre-report location, `leave_at`, the order fields it set, the pay it added per order, the ledger entry and `delivered_count` it changed, and the order ids dispatched to that courier since (in the report's response or later). An `undo` or `offline` report clears it.
- Courier field `must_start` (stop id or null): the stop taken back by an undo; a new route for the courier must start with it until it is reported.
- Ledger entry: `second_restaurant_id`, `second_restaurant`. Summary: `cancelled`; `restaurant_total` sums both restaurants.

### Builder B
- `POST /orders/{id}/cancel` handler as a domain function (§10 idempotency; 404 for another customer's order; `409 too_late` unless `placed`); Builder A routes it in `server.py` with the function name B gives in design-b.md.
- Reports `offline`, `undo`, `second_picked_up` exactly as the spec's sections; refusal order per R4-1.
- Two-restaurant orders: validation, `second_ready_at`, `promised_by`, stops, status, money split, ledger fields.
- Summary `cancelled`; `GET /orders?status=cancelled`; cancelled value 0; invariant 4 excludes cancelled orders and offline couriers.
- Guards (in the service, independent of the policy): **dispatch** (order `placed`; courier on shift, not offline, capacity, at most one courier at a time); **route** (valid stops incl. `second_pickup`; dropoff after both pickups; first stop = the stop the courier is on its way to; after an undo, starts with `must_start`); **overdue** (idle, on shift, not offline, lowest `courier_id`); **answer-time** (0.35 s, then base; `DISPATCH_FORCE_OVERRUN=1` forces it).
- Policy view v4: adds the order and courier fields above, event kinds `cancel`/`offline`/`undo`/`second_picked_up`, and for an `offline`/`undo` event the order ids that went back to `placed`.

### Builder A
- `server.py`: the cancel route; `GET /orders?status=cancelled` passes through.
- `history.py` (`as_of`): `cancelled_at` null and the order valued as it stood if cancelled after `as_of`; summary `cancelled` as of the time; `second_picked_up_at` null if after `as_of`; an undone report's stop never made, everything else the undo changed changes at the undo's `at`.
- `eta.py`: waits at both pickups for that restaurant's ready time; after an undo the courier sets out for the taken-back stop at the undo's `at` from its pre-report location.
- `compat.py`: imports of stage-1, stage-2 and stage-3 exports (no cancellations, no second restaurants, nobody offline); export `dispatch-export-v4`; stored responses repeated exactly.
- Console: `orders-status` option `cancelled`; route shows `second_pickup o4`; `summary-cancelled`; keep stage-1–3 states and formatting; real-service screens.

### Optimizer
- `base.py` = the stage-4 starting policy (spec's "A starting policy"), ≤ 250 ms at full volume. Candidate carries optd forward, plus the stage-3 hybrid with STRICT computed **per request** from the view (Builder A's review note, factory/learnings/optimizer.md). One candidate named by T+40.

### Time budget per request
Every response ≤ 500 ms in the container at 200 couriers / 5,000 orders (stage-1 limit 1 s), including `eta` on `GET /orders` pages of 200; the policy's share is 0.35 s, after which the answer-time guard answers with base.

## Pre-rulings: factory/stage-4/RULINGS.md R4-1 … R4-3

## Slices
| Id | Req (stage-4 sections) | Owner | Owned paths | Depends | Est |
|---|---|---|---|---|---|
| B1 | Cancellations (domain), two-restaurant orders (validation, times, promised_by, stops, money, ledger), summary `cancelled`, v4 doc | Builder B | domain.py, validate.py, money.py | — | 15 |
| B2 | Couriers going offline, `second_picked_up` report and status rules | Builder B | domain.py | B1 | 15 |
| B3 | Undoing a report (undo record), guards (placed-only, offline, must_start, second_pickup), view v4 | Builder B | domain.py | B2 | 15 |
| A1 | Cancel route; `as_of` for cancellations, second pickups, undo; `eta` for two pickups and undo | Builder A | server.py, history.py, eta.py | B1 doc shape | 20 |
| A2 | **Compatibility slice**: import stage-1, stage-2, stage-3 exports (written by the accepted services), export v4 | Builder A | compat.py, store.py | B1 doc shape | 15 |
| A3 | Console cancelled option, second_pickup in route, summary-cancelled, real screens | Builder A | console.html, demo/ | B1 | 10 |
| O1 | Stage-4 starting policy (≤ 250 ms) + selector | Optimizer (review: Builder A) | app/policy/ | B1 doc shape | 20 |
| O-ship | One candidate by T+40, same-revision container pairs | Optimizer (review: Builder A, check: Tester) | app/policy/ | O1 | due T+55 |
| T | all stage-4 sections + stages 1–3 regression; compat from accepted stage-1/2/3 services; guard modes per rule | Tester | checks/, REQMAP, GAPS | — | first batch T+10 |

## Steer 18:13 (T+26)
Builder B: no commit since 17:52 (bbb0b51) and the first runnable build (T+25) is due; domain.py/money.py/validate.py sit uncommitted while the 196-check suite fails on v3 shapes at 7b9a6b0. Builder B commits what passes now as B1 READY (cancellations, two-restaurant orders, v4 shapes), whatever B2/B3 parts are already done may ride along behind feature-complete tests, the rest follows as B2/B3. Working rule 4 (binding): no seat holds more than 15 minutes of work uncommitted.

## Freeze 18:23 (T+36)
All slices passed (A1–A3, B1–B3 at 5421440, verdict d6fa358; 205/205, nine guard modes). O1/O-ship: optd selected (2cbdb65), reviewed by Builder A (no blocking findings), run by the Tester's suite (stage-4/app at 5421440 selects optd), proven by the Evaluator's same-revision container pair 92c0ea5 at 0d1c196 (stage-4/app identical to HEAD): full 5000/200/300 seed 11 base 23,485,226, optd 24,441,828, score 0.0476, 0 broken, slowest 52.7 / 96.4 ms. optd ships under the Optimizer's rule. Working rule 1 applies from now: no commit to stage-4/ and no heavy run except to answer a FIX or the Auditor's VERIFY. Stage VERIFY at the freeze commit.

## Accepted 2026-12-06T18:34:56+02:00 (T+48)
Auditor VERDICT PASS b2bbce0c3c336ec021b0764e1be4ae82f7b2f6fc (a42e4e5). Clock: 17:47:19 → 2026-12-06T18:34:56+02:00.
