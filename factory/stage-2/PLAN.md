# Stage 2 plan — routes, reading the past and the console

Spec opened: 2026-12-06T15:59:59+02:00 (T+0). Budget: **70 minutes** (accept by 17:10).
`stage-2/` is an exact copy of the accepted `stage-1/` at 25e675b (git archive; no symlinks, no nested repo).

## Working rules (binding on every seat, Lead included) — from factory/stage-2/RETRO.md
1. The first full-volume day (base policy, 5000 orders / 200 couriers, in the container) runs **the moment the first runnable stage-2 build lands** (Evaluator), and every measurement row is committed the moment it exists. A number in scratch counts as not measured.
2. Every invariant check replays all responses in order, tracking holds, capacity, routes and the on-its-way rule. A check that looks at one response alone does not count as evidence for §1.
3. No heavy batch starts after T+50 (16:50); the first heavy run after the freeze is the Auditor's. Each seat uses only its own port hundred and checks the port is free before starting.

## Milestones
| Milestone | Due |
|---|---|
| Tester first batch (capacity/routes/reports, pay, as_of, compat, console) | T+10 (16:10) |
| Console slice visible against the demo state | T+15 (16:15) |
| First runnable build (routes + base policy) | T+25 (16:25) |
| First full-volume measurement (Evaluator, container) | T+30 (16:30) |
| Last slice READY | T+50 (16:50) |
| O-ship + freeze | T+55 (16:55) |

## Mode: PARALLEL (disjoint file sets)

## Contract (changes from factory/stage-1/PLAN.md; everything else stands)

### Files and owners (under `stage-2/`)
| Path | Owner |
|---|---|
| `Dockerfile`, `RUN.md`, `app/main.py`, `app/server.py`, `app/store.py`, `app/history.py` (new), `app/compat.py` (new), `app/console.html` (new), `demo/` (new), `tests/a/` | Builder A |
| `app/validate.py`, `app/domain.py`, `app/money.py`, `tests/` (except `tests/a/`) | Builder B |
| `app/policy/` (selector, `base.py` = stage-2 starting policy, `opt*.py`) | Optimizer |
| `checks/` | Tester |

### Domain data model (Builder B; publish the v2 doc shape in `factory/stage-2/design-b.md` in your first commit, Builder A builds compat and history against it)
- Courier: `capacity` (1–4, default 1), `order_ids` (held, in dispatch order), `route` (list of stops `{"order_id","action"}`), `location` (last reported stop or seed), `leave_at` (the `at` it left `location` for `route[0]`: its last report's `at`, or the `at` of the response that gave an idle courier a route), `legs` bookkeeping for pay. Public record per the spec's "The courier record" (status/order_id derived from `route[0]`).
- Order: unchanged fields; `pay` accumulated (internal).
- Reports: the stage-2 "Reports" refusal order (`wrong_order` = courier does not hold it; `wrong_state` = not the first stop; `not_ready`).
- Shared travel: at each accepted report, the leg is `location → this stop`; every order on board when the courier left (picked up, not yet delivered) gets `floor(10 × blocks / n)`; at delivery `courier = min(600 + pay, price − restaurant)`.
- `GET /couriers` (ops): `state.list_couriers()`.

### Decision boundary v2 (B calls, Optimizer implements) — `decide(view, event, deadline) -> decision`
```
view = {"at", "restaurants": {rid: {"x","y","prep_seconds"}},
  "couriers": {cid: {"capacity", "location":{x,y}, "leave_at": int, "route": [stops], "order_ids": [...],
                     "on_its_way": bool}},          # on_its_way: route non-empty and this request is not its own report
  "orders": {oid: {order fields + "picked_up": bool}},   # every held or pending order
  "pending": [oid, ...],                             # accepted, undispatched
  "plans": {cid: [stops]}}                           # the policy's own plans from the previous request (persisted in the delta)
event = {"kind": "order"|"report"|"tick", "at", "order": {...candidate}, "courier_id": reporter (report only)}
decision = {"accept": bool, "plans": {cid: [stops]}, "dispatches": [[cid, oid], ...], "routes": {cid: [stops]}}
```
### Guards in the domain (B), independent of the policy
1. Dispatch guard: drop a dispatch to a courier at capacity (counting this response's earlier dispatches), an order not pending, an order twice.
2. Route guard: a policy route is applied only if it holds exactly the stops the courier's held orders still need, each pickup before its dropoff, and, when `on_its_way`, starts with the current first stop; otherwise it is dropped and the courier keeps its route with each new dispatch's pickup+dropoff appended (always valid). Never two routes for one courier in a response.
3. Overdue guard (§1.4): unchanged — every pending order with `promised_by <= at` goes to the nearest idle courier while one remains.
4. Answer-time guard: unchanged (non-base share 0.35 s, then `base.decide`); `DISPATCH_FORCE_OVERRUN=1` forces it.

### Builder A pieces
- `GET /console`: one self-contained HTML page (inline CSS/JS, no other host), client-side `fetch` with `Authorization: Bearer <console-token>`; every `data-testid` in the spec table; `console-error` on 401/403 with nothing of the day shown; refresh keeps token and filter; responsive layout, clear empty/loading/error states.
- `demo/seed.py <base-url>`: resets and plays a short day so the console shows couriers with multi-stop routes, every order status, and a summary — the demonstration state for screenshots.
- `history.py`: `order_as_of(state, oid, t)`, `summary_as_of(state, t)`; `as_of` an integer 0..highest accepted `at`, else 422, checked after the order id in the path.
- `compat.py`: import of a stage-1 export (`dispatch-export-v1`) → v2 state: capacity 1, `order_ids`/`route` derived from the stage-1 courier state (`to_pickup` → pickup+dropoff, `to_dropoff` → dropoff), pay for the in-flight order derived so a later delivery pays as stage 1 would have, stored responses repeated byte-exact. Export becomes `dispatch-export-v2`; import accepts v1 and v2, anything else 422.

### Time budget per request
At 200 couriers (capacity up to 4) / 5,000 orders: every response ≤ **500 ms** in the container; the stage-2 starting policy itself must stay ≤ 250 ms (it is the answer-time fallback), non-base share 0.35 s. The pair insertion is O(couriers × stops²) evaluations: the Optimizer prunes infeasible couriers first and reports its slowest decision at full volume in its O1 READY.

## Slices
| Id | Req (stage-2 sections) | Owner | Owned paths | Depends | Est |
|---|---|---|---|---|---|
| A1 | Console (page against fixtures + demo state), starts minute 0 | Builder A | app/console.html, server.py route, demo/ | — | 20 |
| A2 | Reading the past | Builder A | app/history.py, server.py | B1 doc shape | 15 |
| A3 | Upgrades (compatibility slice: a stage-1 export imports and the day continues) | Builder A | app/compat.py, store.py | B1 doc shape | 15 |
| A4 | Console states, responsive, screenshots of demo state | Builder A | app/console.html | A1 | 10 |
| B1 | Capacity, routes, courier record, `GET /couriers`, reports, v2 doc/delta | Builder B | domain.py, validate.py | — | 20 |
| B2 | Decision boundary v2 + guards 1–4 | Builder B | domain.py | B1, O1 | 15 |
| B3 | Shared travel pay | Builder B | domain.py, money.py | B1 | 10 |
| O1 | Stage-2 starting policy + selector (base must be ≤ 250 ms at full volume) | Optimizer (review: Builder A) | app/policy/ | contract | 20 |
| O-ship | Value vs base, held + sealed across every size | Optimizer (review: Builder A, check: Tester) | app/policy/ | O1 | due T+55 |
| T | all stage-2 sections + stage-1 regression; compat test uses the accepted stage-1 service to write the export | Tester | checks/, REQMAP, GAPS | — | first batch T+10 |

## PLAN updates
- 16:24 O1-perf (Optimizer): base ≤ 250 ms at full volume (Evaluator base day 402.5 ms, f2a129b). 16:33: closed as not the cause — Optimizer profile at 861863f shows no decide > 50 ms.
- 16:20 B2 follow-up (Builder B): plan sanitiser keeps valid stops (Optimizer value finding) — passed in 708c630 verdict.
- 16:29 A4 open item (Builder A, by 16:45): real-service console screens at 390/820/1440 + R2-1 formatting of order rows.
- 16:33 S1 (Builder B, investigation by 16:45): phase of every request over 200 ms on a full-volume day (host 1 s miss at 861863f outside policy and domain); fix by Builder A if in server/store/main.

## Freeze 16:49 (T+50)
All slices passed (A1–A6, B1–B3 + follow-up, O1; O-ship = optc reviewed by Builder A, run by the Tester's suite at main). Ship: optc per R2-3. Stage folder frozen at the commit after c34af80 (stage-2/ unchanged since e82816d). Commits to stage-2/ from now only answer a FIX. Stage VERIFY sent to the Auditor.

## Accepted 2026-12-06T16:54:57+02:00
Auditor VERDICT PASS e6ef844. Clock: opened 2026-12-06T15:59:59+02:00, accepted 2026-12-06T16:54:57+02:00.
