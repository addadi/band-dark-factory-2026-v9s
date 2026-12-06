# Auditor verdict — stage 1 — revision 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9

**VERDICT PASS 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9**

Worktree: clean `git worktree add --detach` of exactly that revision, built only by its `Dockerfile`/`RUN.md` (`docker build stage-1`), heavy runs under `/var/tmp/band-heavy-v9s.lock`, container `--cpus 2 --memory 3g`.

| # | Check | Command | Result |
|---|---|---|---|
| 1 | Shipped harness, isolated | `cd /home/guy/src/tlv-buildathon-2026 && .venv/bin/python -m harness run --track dispatch --repo <wt> --stage 1 --mode isolated --out /var/tmp/band-v9s/checks/auditor-5c9a30de1fca` | `stage 1: pass`, `stage 2: fail` (overshoot, expected), `highest contiguous stage: 1`, `claimed stage: 1 on the shipped checks`, exit 0 |
| 2a | Tester suite in the container incl. kill -9 restarts + restart-under-load | `stage-1/checks/docker-suite.sh sx-auditor-img:gate 19503` | `run=96 passed=96 failed=0 skipped=5 max_latency=0.098s`, R1–R11 covered |
| 2b | Guard checks, both modes | `stage-1/checks/guard/run-guard.sh <wt> 19504` | bad 3/3 (3321 illegal dispatches offered), hold 2/2 |
| 3 | Auditor probes (container) | `probes.py main http://127.0.0.1:19501` | `passed=281 failed=0 max_latency=0.030s requests=453` |
| 3b | SIGKILL restart (`docker kill -s KILL` + `docker start`, volume kept) | `probes.py snap` → kill → `probes.py cmp` | `passed=20 failed=0` (state, every recorded response incl. stored refusals replayed identically, stale_time holds). First attempt in `gate2.sh` showed 1 failure in my own `cmp` helper (compared a body to a status+body pair); fixed, re-run in `gate3.sh`: pass |
| 4 | One sealed scenario per size bucket over HTTP, container as above | `scenario.py <url> 21 <orders> <couriers> <restaurants>` (`gate3.sh`) | small 200:10:20 value **1,280,358** (Optimizer sealed row: 1,280,358, equal); typical 3000:120:120 **23,197,609** (23,197,609, equal); largest 5000:200:300 **38,975,010** (38,975,010, equal). Zero broken (play completed on all; no rule break, no state mismatch). Largest day: 14,299 calls in 69.7 s, container 35 MiB at the end |
| 5 | Slowest request | not re-measured: reuse Evaluator `factory/stage-1/evaluator/leaderboard.md` (e4e2e74, at f9377e6): 0 broken, slowest 76.3 ms (limit 1 s; half-limit 500 ms). My probes: max 30 ms; Tester suite 98 ms | inside |
| 6 | Tree check | `git rev-parse 5c9a30de…:stage-1` = 5e435b2ad29b…; `f9377e63…:stage-1` = e73c11e1c3c8…; they differ **only in `stage-1/checks/`**: `git diff --stat f9377e63 5c9a30de -- stage-1 ':!stage-1/checks'` is empty. The product that was measured (f9377e6) is the product that ships. Selector `POLICY = "optb"` |
| 7 | Faults in code changed since my last planting (A5 `store.py` journal path) | `plant.py 5c9a30de… faults2.json` | G01 refusals not journaled, G02 delta not journaled, G03 journal line never written: **3/3 detected** by the restart probe. Overall record `FAULTS.md`: 20/21 detected (F07 only survives; breaks no clause: note) |
| 8 | Scope / provenance | `git log 215443c..5c9a30d` | Every commit under the committing seat's identity; each seat touched only its paths (Builders: `app/`, `tests/`; Optimizer: `app/policy/`; Lead: `stage-1/.gitignore`; Tester: `checks/`, own factory files; Evaluator: `evaluator/`). `stage-1/` has no symlinks, submodules, nested `.git`, bytecode or journals (70 files, modes 100644/100755). No harness/simulator/seed strings, no network imports in `app/`. Dockerfile: `python:3.12-slim`, stdlib only, nothing fetched. No code special-casing a check found |

## Coverage
Probes cover §1.1–1.5 (concurrency, 50 in flight, same-key ×20), §3 stale_time, §4 order and validation, §5 matrix, §6 shapes/lists/pagination, §7 refusal precedence and effects, §9 split/ledger/summary/value brackets, §10 retries incl. replay after restart, §11 export/import (round trip, invalid documents unchanged). `stage-1/checks` (Tester) covers R1–R11 plus the guard checks; Builder unit tests in `stage-1/tests/`.

## Blockers
None.

## Notes (never blocking)
1. A5 / R1-9: the journal line is written before the response but `fsync` runs in the background. SIGKILL (the test) keeps every response true (restart probes, Tester kill -9 suite, G01–G03 prove it). Power loss could lose the last responses; this is the Lead's accepted ruling, listed as residual risk.
2. F07: overdue guard uses `<=`; changing it to `<` breaks no explicit clause (R1-8).
3. Tester loosened `R10.key-scoped-to-caller` (disclosed in its verdict) and changed fixtures to couriers at restaurants so `no_capacity` is not hit; no other weakening found in `git log -- stage-1/checks`.
4. Own-tooling follow-ups (factory/FOLLOWUPS.md): client-side slowest-request timer in `scenario.py` did not capture (simulator client is not `http.client`); my earlier commits used `sx-auditor@band.local` instead of `addadi/sx-auditor@band.local`.
5. No browser surface exists in stage 1 (HTTP API only): no screenshots, widths or contrast checks apply.

## Residual risk
Power-loss durability (note 1). Slowest request is the Evaluator's number, not mine. Sealed values equal the Optimizer's; I did not re-run the full held/sealed sweep.
