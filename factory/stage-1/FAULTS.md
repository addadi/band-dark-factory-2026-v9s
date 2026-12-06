# Stage 1 planted faults (Auditor)

Planted on throwaway copies of `git archive 7027a7e5a68be9fd6f7e4bdef852a29dae273882 stage-1` (product main at that revision), one fault each, native run on ports 19510+. Order of checks: Auditor probes (`audit/tools/probes.py`, 281 assertions) → restart probes → Tester suite (`stage-1/checks/run.sh`) → Builder unit tests (`stage-1/tests`, only for survivors). Patches: `audit/faults1.json`. Driver: `audit/tools/plant.py`.

| id | fault | result | first failing test |
|---|---|---|---|
| F01 | repeated key not recognised | detected | probes `repeat same` |
| F02 | idempotency key not scoped to caller | detected | probes `other caller fresh` |
| F03 | stale_time on `at <= max` | detected | probes `equal at ok` |
| F04 | no_capacity refusal raises highest `at` | detected (Tester) | `R6.no-capacity-refusal`; **my probes missed it** (fixture never produced a refusal) |
| F05 | courier cap `min` removed | detected | probes `courier capped` |
| F05b | restaurant share rounds up | detected | probes `floor 70%` |
| F06 | value bracket `late < 1800` | detected | probes `value late 1800` |
| F06b | undelivered penalty at `>= +1800` | detected | probes `not yet penalised at +1800` |
| F07 | overdue guard `promised_by < at` | detected (unit tests only: 2 failures) | `stage-1/tests` — Tester suite and probes passed |
| F07b | overdue guard off | detected (unit tests only: 3 failures) | `stage-1/tests` — Tester suite and probes passed |
| F08 | refusals not journaled (lost after SIGKILL) | detected | restart probe `after restart orders` |
| F09 | wrong_order only when idle | detected | probes `wrong_order unknown` |
| F10 | not_ready at `at <= ready_at` | detected | probes `value late -5` |
| F11 | other customer's order readable | detected | probes `other customer 404` |
| F12 | promised_by buffer 600 | detected | probes `promised_by` |
| F13 | dispatch guard: non-idle courier accepted | **SURVIVED** | none (probes, Tester suite, unit tests) |
| F15 | `after` inclusive | detected | Tester `R9.ledger-order-and-paging` |
| F15b | has_more never true | detected | probes `limit1 has_more` |
| F16 | import drops idempotency entries | detected | probes `idem restored` |
| F17 | delivered_count += 2 | detected | probes `delivered_count 1` |

Catch rate: 19 / 20 detected (F13 survived). Not plantable on this machine: removing `fsync` (needs power loss; SIGKILL cannot show it) — noted as residual risk.

## Survivors → behaviour the suite must cover
- **F13 / §1.3 (and §1.1, §1.2)**: the dispatch guard is not exercised by anything. Behaviour: with a selected non-base policy that returns a dispatch naming a courier who is not idle (or an order already dispatched, or the same courier/order twice), no response contains it, and no courier ends up carrying two orders. Base never produces such a decision, so only a test-only policy (`DISPATCH_POLICY` override) reaches it.
- F07/F07b were caught by Builder B's unit tests only; the Tester suite does not cover the §1.4 guard end to end (a policy that holds every order; at `at >= promised_by` with an idle courier the response must dispatch it, at `at < promised_by` it must not be forced).

## Re-plant after R1-7 (guard checks 43e9fe36c2f40f5cdc7d202ba755911378869c2b, product tree at 0553c0d)
Run: `stage-1/checks/guard/run-guard.sh <planted copy> <port>` (modes bad, hold), baseline first.
| fault | result |
|---|---|
| baseline | bad 2/2, hold 2/2 (2887 illegal dispatches offered) |
| F13 dispatch guard accepts non-idle courier | **SURVIVED**: bad 2/2, hold 2/2 pass, with 2890 illegal dispatches offered. Same fault + same test-only policy copied into my scratch and exercised with Auditor probes: 11 failures (`courier idle at dispatch`, `conc no dup courier dispatch`: courier c1 named in 49 of 50 dispatches) — the behaviour is reachable, the Tester assertion does not see it |
| F07b overdue guard off | detected: `R1.guard-hold-1.4` |
| F07 overdue guard `<` instead of `<=` | survived — no explicit clause broken (§1.4 says "past promised_by"; equality is R1-1's extra margin) → note only, not a blocker |

## F13 closed (suite 6247c1d972d0982ace0cbc3e675413d9727c5c98, product tree at f04bcc7)
Re-planted by the Auditor on a fresh archive of main f04bcc7 and run with `stage-1/checks/guard/run-guard.sh`: bad mode R1.guard-bad-1.1-1.3, R1.guard-bad-no-double-dispatch-direct, R1.guard-bad-replay-burst all FAIL (0/3); hold R1.guard-hold-1.4 also FAIL. F13 → **detected**. Final catch rate: 20 / 21 planted (the one survivor, F07 `<` vs `<=`, breaks no explicit clause — note only).
