# Builder B learnings

## Stage 1
- The shared working tree moves under you: the Tester commits fixtures live into `stage-1/checks/`. A failing shipped-style check can be fixed upstream minutes later; re-run on a clean start before reporting a defect.
- Port ranges: Builder B owns 19300-19399, but the Evaluator's container published 19300. `ss -ltnp | grep <port>` (and `docker ps`) before every start; a stranger's listener silently receives your run.
- No decision fixture is policy-independent: the starting policy legitimately refuses far-off first pickups (§6 `no_capacity`); fixtures should place couriers at restaurants.
- Dropping pass-through helpers early: I wrote `has_ledger` and A guessed `has_ledger_entry`; aliasing both cost nothing. Next time publish the State API names to the partner in the first READY.
- A deterministic export (`GET /_test/export` byte-compare before/after `kill -9`) is the fastest restart check.
