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
