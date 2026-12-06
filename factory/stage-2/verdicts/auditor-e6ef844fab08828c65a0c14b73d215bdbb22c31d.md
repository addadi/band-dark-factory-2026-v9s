# Auditor verdict — stage 2 — revision e6ef844fab08828c65a0c14b73d215bdbb22c31d

**VERDICT PASS e6ef844fab08828c65a0c14b73d215bdbb22c31d**

Clean worktree of exactly that revision (`git worktree add --detach`), image built only from its `stage-2/Dockerfile`, container `--cpus 2 --memory 3g`, heavy runs under `/var/tmp/band-heavy-v9s.lock` (scripts `audit/gate-s2.sh`, `audit/gate-h2.sh`; outputs reproduced below). Selector `POLICY="optc"` (R2-3).

| # | Check | Result |
|---|---|---|
| 1 | Shipped harness `--stage 2 --mode isolated` (`gate-h2.sh`) | stage 1 pass, stage 2 pass, stage 3 fail (overshoot, expected); `highest contiguous stage: 2`, `claimed stage: 2 on the shipped checks`, exit 0 |
| 2a | Tester suite in the container incl. kill -9 restarts + restart-under-load (`docker-suite.sh`) | `run=134 passed=134 failed=0 skipped=5 max_latency=0.059s`; ids R1–R11 (stage-1 regression) and S2asof S2cap S2con S2pay S2route S2sim S2up covered |
| 2b | Guard modes `guard/run-guard.sh` | bad 2/2 (5926 illegal items offered), stuff 1/1 (211), **otw 1/1 (2021)**, hold 1/1 |
| 3a | Auditor stage-1 regression probes with v2 shapes, in the container (`probes2.py`) | 281/281, max 27 ms |
| 3b | Replay model (`model.py`): every response replayed — capacity, dispatch of pending orders only, no order twice, routes = exactly the needed stops with pickup first, on-its-way keeps its next stop, §1.4 with capacity, `GET /couriers` record, orders, shared-travel pay, ledger, summary and `as_of` for orders and summary | seeds 11, 12, 13 (20 couriers, ~240 orders each) and seed 14 (**200 couriers**, 1500 orders, 7487 requests): **0 violations**, max latency 20 ms |
| 3c | SIGKILL restart (`docker kill -s KILL` + `docker start`, volume kept) | state and every recorded response (incl. stored refusals) identical: 20/20 |
| 3d | Compat: export written by the ACCEPTED stage-1 service (worktree of 5c9a30de) imported into the stage-2 container (`compat.py`) | 0 failures: capacity 1, routes derived (`to_pickup` → pickup+dropoff, `to_dropoff` → dropoff), summary/ledger/orders equal, stored responses byte-exact on repeat, `stale_time` carried, stage-1 pay on the in-flight deliveries |
| 3e | Console walk on the real service (`consolewalk.py` on the container seeded by `demo/seed.py`), Chromium at 390 / 820 / 1440 | **0 blockers**: no horizontal scroll, no browser console error, visible keyboard focus on every control, touch targets ≥ 44 px, text contrast ≥ 4.5, no request to another host, no content outside the viewport, no raw machine text; initial state shows nothing, wrong token → visible `console-error` and nothing of the day, opened state matches the API, every filter value, refresh keeps token + filter, reload resets, Enter in the token field opens. Screens: `factory/stage-2/screens/` (27 PNG: 01-initial, 02-bad-token, 03-opened, 04-filter-*, 05-after-refresh, 06-after-reload at each width) |
| 4 | One sealed day per size bucket over HTTP in the container (`scenario.py`, `STAGE_N=2`, seed 21) vs the Optimizer's sealed rows (`factory/stage-2/optimizer/sealed-optc.txt`) | small 200:10:20 **1,409,151** (row: 1,409,151); typical 3000:120:120 **24,966,689** (24,966,689); largest 5000:200:300 **42,519,091** (42,519,091). Equal. Zero broken (play completed; no rule break, no state mismatch). Largest day: 15,738 calls in 80.5 s |
| 5 | Slowest request | not re-measured. Reuse the Evaluator's committed container row c34af80 (e82816d = this stage-2 tree, optc, 5000/200/300 seed 11): value 41,615,943, slowest **260.2 ms**, 0 broken. Limit 1 s; half-limit 500 ms. My probes max 27 ms; model max 20 ms; Tester suite 59 ms |
| 6 | Tree check | `git rev-parse e6ef844:stage-2` = `a34eea0c2839867455e622ca14716de8759ad6bb` = `git rev-parse e82816d:stage-2` (the measured revision); `git diff e82816d e6ef844 -- stage-2` is empty |
| 7 | Scope / provenance | Commits since 25e675b: Tester 15, Builder A 9, Optimizer 8, Auditor 7, Lead 6, Builder B 5, Evaluator 4, all under `addadi/<seat>@band.local` (my S2 commits too); paths: Builders `app/`, `demo/`, `tests/`; Optimizer `app/policy/`; Tester `checks/`; Lead only the stage-2 copy of the accepted stage-1 (9deb31c) and its own factory files. `stage-1/` and `mandates/` untouched (`git diff 25e675b e6ef844 -- stage-1 mandates` empty). No symlinks, submodules or nested `.git`; no bytecode/journals tracked. |
| 8 | Planted faults | `FAULTS.md`: 11 planted at e0f0e11 (stage-2 code), **11/11 detected** after R2-2 (H02 → guard mode otw, re-planted on e82816d). Stage-1 record (20/21, F07 note) unchanged |

## Blockers
None.

## Notes (never blocking)
1. R2-1: order rows were first shown with raw agorot/seconds; fixed in ba6b611 (`price ₪184.00 · placed 0:00:33 · promised by 0:47:13`); re-shot and clean.
2. Demo-state walk: no courier with a 3+ stop route in the demo state (couriers hold up to 2 orders, routes of 2 stops each, e.g. `dropoff … > dropoff …`); a longer route is shown only by the layout, not by this state — owner Builder A, next stage.
3. Optimizer's optc equals base on the typical/light sealed days (score 0 there; 0.0823 mean over n=9, above the starting policy overall) — documented in `VALUE.md`; not a requirement break.
4. Tester guard runner (`run-guard.sh`) and my stage-1 gate left a scratch service on port 19504 that made my first guard run fail with `reset` errors; the same runner on a free port passes (above). Owner: Auditor/Tester (runner should kill by the process it started) — FOLLOWUPS.
5. Faults in the code changed since my last planting (optc policy, A6 gc threshold, A4 console formatting) were not planted: the changed policy code is guarded by the guard modes (all four pass) and the replay model (0 violations), so no invariant can differ; recorded as residual risk.

## Residual risk
Power-loss durability (stage-1 R1-9 background fsync, unchanged). Slowest request is the Evaluator's number (260.2 ms), not mine. Value on days I did not replay (held/sealed seeds beyond 21, sizes light/tight) rests on the Optimizer's and Evaluator's committed rows.
