# Stage 1 summary — Dispatch: one order per courier

| Item | Value |
|---|---|
| Spec opened | 2026-12-06T14:59:04+02:00 |
| Accepted | 2026-12-06T15:59:34+02:00 (Auditor VERDICT PASS received 15:59) |
| Clock | ~60 min (budget 70) |
| Final revision | 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9 (stage-1/ = f9377e63 + checks) |
| Auditor ran | shipped harness --mode isolated: stage 1 pass, stage 2 fail as expected, highest contiguous 1; Tester docker-suite 96/96 incl. kill -9; guard bad 3/3, hold 2/2; Auditor probes 281/281; SIGKILL restart 20/20; sealed seed 21 over HTTP in container at 3 sizes equal to Optimizer values, 0 broken. Record: factory/stage-1/verdicts/auditor-5c9a30de1fca6ed5106fc9c6352bfae819a4cae9.md |
| Tester coverage | 96 checks + 5 guard checks over §1–§11 (factory/stage-1/REQMAP.md) |
| Planted faults | 20 of 21 caught (F07, `<` vs `<=` in the overdue guard, breaks no explicit clause; F13 survived round 1, caught after R1-8) |
| Slowest request | 76.3 ms (Evaluator, container, full volume) |
| Rulings | 9 (R1-1 … R1-9) |
| Shipped policy | optb (§12 insertion with a courier-time charge when fleet backlog > 1500 s) |

## Measured value against the starting policy (Evaluator, container, f9377e63; score = (v − base)/(Σprices − base), clipped at 0)

| size (orders:couriers:restaurants) | held 11–13 mean | sealed 21–22 mean |
|---|---|---|
| 200:10:20 | 0.1339 | 0.0323 (seed 22: 0, cand below base) |
| 3000:120:120 | 0.2711 | 0.2779 |
| 5000:80:150 | 0.1819 | 0.1793 |
| 5000:200:300 | 0.2736 (n=1) | 0.2853 |
| 1000:150:100 | no headroom | no headroom |

Example day, held seed 11 at 5000:200:300: base 36,821,281 → optb 38,674,168 (Σ prices 43,593,000). Broken days: 0 in every row.
Provenance: every commit since 9bbe970 carries a seat identity and touches only its seat's paths.
