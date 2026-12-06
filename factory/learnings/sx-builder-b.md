# Builder B learnings

## Stage 1
- The shared working tree moves under you: the Tester commits fixtures live into `stage-1/checks/`. A failing shipped-style check can be fixed upstream minutes later; re-run on a clean start before reporting a defect.
- Port ranges: Builder B owns 19300-19399, but the Evaluator's container published 19300. `ss -ltnp | grep <port>` (and `docker ps`) before every start; a stranger's listener silently receives your run.
- No decision fixture is policy-independent: the starting policy legitimately refuses far-off first pickups (§6 `no_capacity`); fixtures should place couriers at restaurants.
- Dropping pass-through helpers early: I wrote `has_ledger` and A guessed `has_ledger_entry`; aliasing both cost nothing. Next time publish the State API names to the partner in the first READY.
- A deterministic export (`GET /_test/export` byte-compare before/after `kill -9`) is the fastest restart check.

## Stage 1 time sinks (recorded at freeze)
- ~6 min: chasing 7 failing checks that were fixture defects (couriers far from the restaurant make the starting policy refuse); fixed upstream by the Tester while I was debugging. Next stage: ask the Tester for the failing request before debugging, and re-pull before concluding.
- ~4 min: port clash (Evaluator container on 19300) polluted a before/after export; check `ss -ltnp` before each run.
- ~3 min: my tests assumed the base policy while the selector moved to optb; tests that depend on a policy must pin it via `domain._select`.
- Working rule proposed: a seat's fixtures and tests never assume which policy is selected.

## Stage 2
- Publishing the v2 document/delta shape in design-b.md as the first commit (T+5) let Builder A and the Optimizer code against it without a question; do the same for every boundary change.
- Two copy-tests of the whole domain took longer than the code: write the day-replay test (simulated courier app + every §1 invariant per response) first, then the code; it found the plan/route cases at once.
- Stage-1 helper tests (tests/a) assert response shapes; when a response shape grows, grep the partner's tests for the old shape before READY.
- Full-volume in-process check (5000 orders / 200 couriers, capacity 1-4, real v2 base): slowest request 24.5 ms; run it as soon as the policy lands (perf2.py in /var/tmp/sx-builder-b, not committed).

## Stage 2 time sinks (recorded at freeze)
- ~8 min: the 1 s outlier. Per-request timing split by phase plus gc callbacks named it in one run (gen-2 GC 110-151 ms, landing in a random phase); guessing at lock/fsync first would have cost more. Next stage: run a full-volume day with the gc callback + phase timer wrapper (/var/tmp/sx-builder-b/prof_main.py) the moment the first runnable build lands, before any partner optimises the policy.
- ~5 min: tests written for the old stage-1 tick shape in tests/a broke when responses grew `routes`; grep the partner's tests for a response shape before READY.
- ~3 min: plan sanitiser dropped a whole plan for one stale stop (found by the Optimizer through a value difference, not a check): when a guard discards state, test the partial-validity case, not only the all-valid and all-invalid cases.
- Working rule proposed: a full-volume HTTP day with per-phase timing and gc pauses is part of the first runnable build's READY, not a later measurement.

## Stage 3
- Publishing design-b.md (v3 doc/delta shape, `eta.etas(state, ids)` contract, late-report time `T`, view v3) as the first commit at T+3 again let A (eta.py, compat.py) and the Optimizer (view v3 fields) land code that fit mine with zero questions. B1 (traffic/shifts/scheduled/doc v3) took 9 minutes from the first read to a passing `S3traffic S3shift S3sched` run.
- Writing late-report and guard code inside B1 and the tables afterwards (B2/B3) was faster than three separate code/test rounds, but READY for B2/B3 only followed the table tests. Cell tables found 3 wrong expectations in my own tests, no product defect.
- The old fake `PREP` dummies in tests (`{"r1": 1}`) silently made `r3` an unknown restaurant, so the stage-2 day replay never placed r3 orders; a dummy that is not shaped like the real value hides cells. Use real-shaped fixtures.
- A scratch runner that writes under another seat's scratch directory (checks/guard/run-guard.sh uses /var/tmp/sx-tester/...) is not safe to run for a review; ask the Tester for a stage/scratch argument.
- Full-volume HTTP day (5000 orders / 200 couriers, stage 3, optd, prof3.py wrapper): slowest request 49.2 ms, GC pauses at most 5.2 ms (gen-2 disabled by threshold). In-process pages of 200 with eta: below 25 ms.
- A leftover scratch service of mine (19330, stage-2 guard run) sat in my port range for hours; kill what you started when the run ends.
- Container measurement at af174b5 (docker build of stage-3, optd, hload.py: 5000 orders / 200 couriers / 300 restaurants, traffic table, half the couriers on shifts, 20% scheduled, 15% late reports, GET /orders pages of 200 every 20 requests): 12,155 requests, slowest 196.6 ms (POST /orders 409) under machine load average 25 (not alone), GET /orders pages max 39.5 ms, POST reports max 72.2 ms, ticks 69.8 ms. Limit 500 ms; to repeat alone: `flock -o /var/tmp/band-heavy-v9s.lock /var/tmp/sx-builder-b/measure.sh <worktree> <port>`.
- Shipped harness at the same tree (`--stage 3`): stages 1, 2, 3 pass, stage 4 fails as expected (/var/tmp/band-v9s/checks/builder-b-s3-172032).

## Stage 3 time sinks (recorded at freeze)
- ~4 min: late-report stale rule restricted to the courier's own orders in my first cut, against my own design-b.md ("known and has a dispatched_at"). Builder A's review caught it (00fafcb). Next stage: write the design note's rule into a table test cell before coding, and implement exactly what the note says.
- ~3 min: running the Tester's guard runner for a review wrote into the Tester's scratch dir and served the wrong stage; check a shipped runner's target before pointing it at a port.
- ~2 min: the freeze message arrived while I was fixing that finding; my commit 00fafcb landed after the freeze at 8f35125 (not answering a FIX). Next stage: read the room for a freeze (git log, PLAN.md) before touching the stage folder.

## Stage 4
- design-b.md v4 first (bbb0b51) again meant A (history.py via `dispatch_log`, eta.py, compat.py) and the Optimizer (view v4) fit my domain with no questions; B1–B3 were one commit (5421440) because cancel, offline, undo and the second restaurant share the doc, delta and view — splitting them would have cost three rounds of v4 test updates.
- Time sinks: ~6 min updating v3 test expectations to v4 shapes before the new tables; ~5 min of my own table tests failing because a courier's route is fixed once it has one (the first stop only changes in the response that dispatches it) — install routes through a scripted policy at dispatch, not by a later tick; ~4 min finding that 19310 was still held by my own stage-3 service, so a "healthy" stage-4 start was the old service (check `ss -ltnp` after starting).
- Check defects found by running the Tester's committed checks against my port with a tiny logging proxy (/var/tmp/sx-builder-b/proxy.py): the cancel call carried no Idempotency-Key. Capturing the request beats arguing from the response.
- Full-volume HTTP day at stage 4 (hload4.py, 5000 accepted orders / 200 couriers / 300 restaurants, 30% two-restaurant, cancels, offline couriers, 6% undo after reports, map 25x25 so capacity is not the limit), native service, machine loaded: 24,017 requests, slowest 119.1 ms (POST /couriers report), POST /orders max 71.9 ms, GET /orders pages of 200 with eta max 7.8 ms. Container run was not repeated: the Lead's freeze (18:23) came before I queued it and VERIFY cites the Evaluator's pair (92c0ea5, slowest 52.7 / 96.4 ms).
- Rule for next stage: when the Lead commits a freeze, cancel any queued heavy run by exact PID at once; read `git log` before queuing one.
