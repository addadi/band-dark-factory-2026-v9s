# Stage 2 summary — routes, reading the past and the console

| Item | Value |
|---|---|
| Spec opened | 2026-12-06T15:59:59+02:00 |
| Accepted | 2026-12-06T16:54:57+02:00 (Auditor VERDICT PASS) |
| Clock | ~55 min (budget 70) |
| Final revision | e6ef844fab08828c65a0c14b73d215bdbb22c31d (stage-2/ = e82816d) |
| Auditor ran | shipped harness --mode isolated: stages 1–2 pass, 3 fails as expected; Tester suite 134/134 in container incl. kill -9; guard modes bad 2/2, stuff 1/1, otw 1/1, hold 1/1; probes 281/281; replay model 0 violations on 4 seeds; SIGKILL restart 20/20; compat from the accepted stage-1 service, byte-exact; console walk at 390/820/1440 with 0 blockers (27 screens). Record: factory/stage-2/verdicts/auditor-e6ef844fab08828c65a0c14b73d215bdbb22c31d.md |
| Tester coverage | 138 checks (stage-1 regression, capacity, routes, pay, as_of, upgrades, console via Playwright, scenario model) + 4 guard modes (factory/stage-2/REQMAP.md) |
| Planted faults | 11 of 11 caught (H02, the on-its-way route guard, survived round 1 and is caught after R2-2) |
| Slowest request | 260.2 ms (Evaluator, container, optc full volume); gen-2 GC pauses removed by A6 |
| Rulings | 3 (R2-1 … R2-3) |
| Shipped policy | optc (stage-2 starting-policy insertion + congestion charge + exact re-sequencing of the changed plan) |

## Measured value against the starting policy (score = (v − base)/(Σprices − base), clipped at 0)
Container (Evaluator c34af80): held seed 11, 5000:200:300 — optc 41,615,943, equal to the lab; lab base 41,651,539, so that day scores 0. 0 broken.
Lab (exact over HTTP, Optimizer factory/stage-2/VALUE.md, 0 broken):

| size | held 11–13 | sealed 21–22 |
|---|---|---|
| 200:10:20 | 0.002 | 0.043 |
| 1000:150:100 | 0.692 (1–3 late orders of room) | — |
| 3000:120:120 | 0.037 | 0.000 |
| 5000:80:150 | 0.126 | 0.115 |
| 5000:200:300 | 0.055 | 0.212 |
| mean | 0.182 (n=15) | 0.082 (n=9) |

Auditor: sealed seed 21 over HTTP (small 1,409,151, typical 24,966,689, largest 42,519,091) equal to the Optimizer's rows.
Provenance: every commit since 9deb31c carries a seat identity and touches only its seat's paths.
Lead correction recorded: a 16:46 PLAN to ship base compared optc with a stale base row and was withdrawn (R2-3).
