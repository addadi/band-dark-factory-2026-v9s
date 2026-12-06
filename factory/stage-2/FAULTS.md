# Stage 2 planted faults (Auditor) — light run at e0f0e11da336fd4444e8076fff5d0280f9ab3dc8 (stage-2/app = 3769deb)

Throwaway copies of `git archive e0f0e11 stage-2`, native on ports 19530+. Detection order: `probes2.py` (stage-1 regression, v2 shapes) → `model.py` seeds 2,3 (replay model) → Tester suite (`stage-2/checks/run.sh`) → Tester guard modes (`checks/guard/run-guard.sh`). Patches `audit/faults3.json`.

| id | fault | result | first failing test |
|---|---|---|---|
| H01 | dispatch guard ignores capacity | detected | guard bad `R1.guard-bad-capacity-routes-days`, `R1.guard-stuff-capacity` (probes/model/suite miss: base policies never over-assign) |
| H02 | route guard lets a courier on its way change its next stop | **SURVIVED** | none: probes, model, suite, guard bad/stuff/hold all pass (policy offers 5926 illegal items) |
| H03 | shared pay never shared (`10×blocks`) | detected | model: ledger pay |
| H03b | shared pay rounds up | detected | model: ledger pay |
| H04 | `as_of` hides events at `as_of` (`>=`) | detected | model: order as_of |
| H05 | `as_of` summary penalty at `>= promised+1800` | detected | Tester `S2asof.summary-value-undelivered` |
| H06 | `as_of` keeps `courier_id` of an undispatched order | detected | model: order as_of |
| H07 | `as_of` summary counts later deliveries | detected | model: summary as_of |
| H08 | wrong_order reported as wrong_state | detected | probes2 `wrong_order unknown` |
| H09 | overdue guard off | detected | guard hold `R1.guard-hold-days` |
| H11 | `not_ready` removed | detected | probes2 `not_ready` |

Survivor to the Lead and Tester: H02 (§Routes, explicit: "While it is on its way, a new route for it must start with that same stop").

## H02 closed (guard mode otw, Tester e82816d996fb791d7f513ae2bff633c84544203c)
Re-planted by the Auditor (route guard `_route_ok(c, stops, False)`) on a fresh archive of main e82816d and run with `checks/guard/run-guard.sh`: bad 2/2, stuff 1/1, hold 1/1 pass; **otw FAIL `R1.guard-otw-first-stop-kept`** (87 illegal items offered). H02 → detected. Stage-2 light-run catch rate: 11/11.
