# Stage 1 audit plan (Auditor)

Surface: HTTP API only — there is no browser surface in stage 1, so no screenshots / widths / contrast. Stated here once; nothing to walk.
Tools (committed copies in `audit/tools/`, run from `/var/tmp/sx-auditor/tools/`): `probes.py` (black-box probes, ~400 assertions, stdlib), `plant.py` (fault planter on throwaway copies), `scenario.py` (simulator play), `final.sh` (isolated final run).
Ports: 19500–19599 only (probes 19501, plants 19510+).

## Probe coverage (light runs on passed slices)
| § | probe |
|---|---|
| §1.1–1.3 | `p_courier_behaviour_rules`, `p_concurrency` (50 in flight; same-key ×20; no dup order/courier) |
| §1.4 / §8 | `p_14_delivery_triggers_dispatch`, `p_overdue_guard` (idle courier + undispatched order at/after promised_by must be dispatched in that response) |
| §3 stale_time | `p_stale` (equal ok, refusals do not raise max, stale precedes state, 401/403 precede stale, reset → 0) |
| §4 order/validation | `p_auth`, `p_validation` (every type/range/extra-field/unknown-restaurant case, key 1/200/201, reset invalid → unchanged) |
| §5 | `p_auth` (matrix incl. R1-5, 404 for other customer's order) |
| §6 | `p_order_shape` (ready_at, promised_by, ids unique, shapes), `p_lists` (limit/after/status, has_more, bad params, R1-4), `p_ids_string_order` |
| §7 | `p_flow_money` (pickup/deliver effects, refusal precedence wrong_order→wrong_state→not_ready, own-dispatch shown, locations, delivered_count) |
| §9 | `p_flow_money` (split, courier cap, floor, ledger, summary), `p_value` (late brackets 0/1/1799/900/1800/1801, undelivered +1800/+1801, value frozen after late delivery) |
| §10 | `p_idem` (repeat, key reorder, diff body/at 409, caller scope, repeat before stale, refusal replay, report replay no 2nd ledger/delivered_count) |
| §2 restart | `final.sh`: `probes.py snap` → `docker kill -s KILL` → `docker start` → `probes.py cmp` (state equal, every recorded idempotent call replays identically, stale holds) |
| §11 | `p_export_import` (round trip after reset, idem + at restored, 6 invalid docs + missing-key docs → 422 unchanged, export stable) |
| limits | max latency printed by probes; full-volume latency is the Evaluator's measurement (reuse, never re-measure) |

## Faults to plant (ranked, one per high-risk obligation; patterns filled in `faults.json` when code is committed)
1. §10 repeat creates a second order (dedupe lookup skipped)  2. §10 key not scoped to caller  3. §3 stale uses `<=`  4. §3 refusals (409/422) raise highest `at`
5. §9 courier cap `min` removed / restaurant share rounds up  6. §9 late boundary `<` instead of `<=` (1800) / undelivered penalty at `>=`  7. §1.4 overdue guard off (or `<` instead of `<=`)
8. §2 stored refusal not journaled (lost after kill) / fsync removed  9. §7 wrong_order/wrong_state swapped  10. §7 not_ready `>` vs `>=`  11. §5 other customer's order → 403
12. §6 promised_by buffer 900→600  13. §1.1–1.3 dispatch guard removed (non-idle courier accepted)  14. answer-time guard fallback disabled  15. §6/§9 `after` inclusive / has_more off by one  16. §11 import accepts garbage / does not restore idem.
Record detected / survived / invalid with the first failing test in `FAULTS.md`; survivors → Lead + Tester as behaviours.

## Final isolated run (stage VERIFY → verdict within 15 min)
```
cd /var/tmp/sx-auditor/tools
flock -o /var/tmp/band-heavy-v9s.lock timeout 1800 ./final.sh <rev>        # worktree, docker build per RUN.md, --cpus 2 --memory 3g, probes, Tester suite, SIGKILL restart, 3 scenario buckets
cd /home/guy/src/tlv-buildathon-2026 && .venv/bin/python -m harness run --track dispatch --repo <worktree> --stage 1 --mode isolated --out /var/tmp/band-v9s/checks/auditor-<rev12>   # under the same lock
git -C /var/tmp/band-v9s/result rev-parse <measured>:stage-1 ; git -C ... rev-parse <frozen>:stage-1     # equal
git -C ... log --format='%h %an <%ae> %s' <prev>..<rev> ; git diff --stat <prev> <rev>                       # scope + identity
python3.12 plant.py <rev> faults-delta.json                                                                 # only code changed since last planting
```
Also: history check (`git log --diff-filter=A` for `stage-1/checks/` earlier than app files; `git diff` of checks since T1 shows no weakening), one scenario compared against the Optimizer's reported value, the Evaluator's committed latency reused.
