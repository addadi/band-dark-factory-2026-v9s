# Stage 3 plan — traffic, shifts, scheduled orders, late reports, delivery estimates

Spec opened: 2026-12-06T16:55:11+02:00 (T+0). Budget: **70 minutes** (accept by 18:05).
`stage-3/` is an exact copy of the accepted `stage-2/` at 2a60eea (git archive; no symlinks, no nested repo).

## Working rules (binding on every seat, Lead included) — from factory/stage-3/RETRO.md
1. **Same-revision pairs only.** Every value comparison plays base (`DISPATCH_POLICY=base`) and the candidate on the same revision, in the container, one day per tool call (each call under 10 minutes). The Evaluator always measures **current main** unless the Optimizer names a later revision. No seat — Lead included — cites a base number from another revision.
2. **Profile before you assign.** A latency or value anomaly is first split by phase (lock, domain, policy, journal, GC) by the seat that saw it; the slice goes to the owner of the slow phase only after that.
3. **One candidate from T+40.** The Optimizer names its single ship candidate by T+40 (17:35); from then until T+52 the Evaluator plays only that candidate and base, at full volume first, then the other sizes. No new candidate after T+40.

## Milestones
| Milestone | Due |
|---|---|
| Tester first batch | T+10 (17:05) |
| First runnable build (traffic, shifts, scheduled, late reports, base v3) | T+25 (17:20) |
| First full-volume measurement (base + current candidate, same revision, container) | T+30 (17:25) |
| Ship candidate named | T+40 (17:35) |
| Last slice READY | T+50 (17:45) |
| O-ship + freeze | T+55 (17:50) |

## Mode: PARALLEL (disjoint file sets)

## Contract (changes from factory/stage-2/PLAN.md; everything else stands)

### Files and owners (under `stage-3/`)
| Path | Owner |
|---|---|
| `Dockerfile`, `RUN.md`, `app/main.py`, `app/server.py`, `app/store.py`, `app/history.py`, `app/compat.py`, `app/eta.py` (new), `app/console.html`, `demo/`, `tests/a/` | Builder A |
| `app/validate.py`, `app/domain.py`, `app/money.py`, `app/traffic.py` (new), `tests/` (except `tests/a/`) | Builder B |
| `app/policy/` | Optimizer |
| `checks/` | Tester |

### Builder B
- `app/traffic.py`: `rate(table, t)`, `travel(a, b, t, table)`; default table `[{"from":0,"seconds_per_block":20}]`. Every seat's code uses it (policy included).
- Reset: `traffic` (validated as the spec states), courier `shift` (`0 ≤ start < end`); courier record gains `shift` (null without one).
- Orders: `scheduled_for` (≥ `at + prep_seconds`, else 422), `ready_at = scheduled_for`, `promised_by` with the rate at `ready_at`; order object gains `scheduled_for` and `eta` (eta from `eta.order_eta`, see Builder A).
- Late reports: the stale exemption and effects exactly as the spec's "Late reports"; per-courier `last_report_at`; dispatches in the response at the highest accepted `at`, and the courier's `leave_at` is that highest `at`.
- Guards: dispatch guard adds "courier on shift at the request's `at`"; overdue guard dispatches only to idle couriers on shift.
- Policy view v3 adds: `"traffic"` (table), `"max_at"`, courier `"shift"` (or null), `"last_report_at"`, order `"scheduled_for"`. Publish the v3 doc shape in `factory/stage-3/design-b.md` in your first commit.

### Builder A
- `app/eta.py`: `etas(state, courier_ids=None) -> {oid: eta}` per the spec's "Delivery estimates" (leave from `location` at `leave_at`, rate at each departure, wait for `ready_at` at a pickup, every unreported stop made no earlier than the highest accepted `at`). Builder B's order rendering calls it; `as_of` reads (history.py) show `eta: null`.
- `compat.py`: imports of stage-1 and stage-2 exports (no schedules, no shifts, 20 s/block); export `dispatch-export-v3`; the compatibility tests write their exports with the accepted stage-1 and stage-2 services.
- Console: `courier-{id}-shift` as `3600-28800`, empty without a shift; keep the stage-2 states and formatting.

### Optimizer
- `base.py` = the stage-3 starting policy (rate at departure, late-report leave time, shift start/end, no dispatch earlier than 1,800 s before `ready_at`), ≤ 250 ms at full volume. Candidates carry the stage-2 optc ideas forward. One candidate named by T+40 (working rule 3).

### Guards (B), unchanged otherwise: dispatch (capacity, pending, once, **on shift**), route (valid, on-its-way first stop), overdue (idle **on-shift** couriers), answer-time (0.35 s, then base).

### Time budget per request
Every response ≤ 500 ms in the container at 200 couriers / 5,000 orders, including `eta` on `GET /orders` pages of 200.

## Pre-rulings (RULINGS.md R3-1 … R3-4)

## Slices
| Id | Req (stage-3 sections) | Owner | Owned paths | Depends | Est |
|---|---|---|---|---|---|
| B1 | Traffic, shifts (reset/record), scheduled orders, traffic.py, v3 doc | Builder B | domain.py, validate.py, traffic.py | — | 15 |
| B2 | Late reports | Builder B | domain.py | B1 | 15 |
| B3 | Guards (shift), policy view v3, eta hook in order rendering | Builder B | domain.py | B1, A1 | 10 |
| A1 | Delivery estimates (`eta.py`), as_of eta null | Builder A | eta.py, history.py | B1 doc shape | 20 |
| A2 | Upgrades: stage-1 and stage-2 exports import (compatibility slice) | Builder A | compat.py, store.py | B1 doc shape | 15 |
| A3 | Console shift column + screens of the real service | Builder A | console.html, demo/ | B1 | 10 |
| O1 | Stage-3 starting policy (≤ 250 ms) + selector | Optimizer (review: Builder A) | app/policy/ | B1 traffic.py | 20 |
| O-ship | One candidate by T+40, same-revision container pairs | Optimizer (review: Builder A, check: Tester) | app/policy/ | O1 | due T+55 |
| T | all stage-3 sections + stages 1–2 regression; compat from accepted stage-1 and stage-2 services | Tester | checks/, REQMAP, GAPS | — | first batch T+10 |

## Freeze 17:26 (T+31)
All slices passed (B1–B3, A1–A3, O1 at 2687426, verdict a001aa1). O-ship: optd named (5987d5e), reviewed by Builder A (no blocking findings), run by the Tester's suite (stage-3/app as of 5987d5e selects optd), proven by the Evaluator's same-revision container pair af174b5 (full 5000/200/300 seed 11: base 24,199,851, optd 27,750,564, score 0.1831, 0 broken, slowest 136.0 / 119.5 ms). optd ships under the Optimizer's rule. Commits to stage-3/ from now only answer a FIX; the Evaluator stops batches; the lock goes to the Auditor.

## Accepted 2026-12-06T17:46:28+02:00 (T+51)
Auditor VERDICT PASS cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 (7b3b3a1). Clock: 16:55:11 → 17:46:28.
