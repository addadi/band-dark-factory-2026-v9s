# Stage 3 summary — traffic, shifts, scheduled orders, late reports, delivery estimates

| Item | Value |
|---|---|
| Spec opened | 2026-12-06T16:55:11+02:00 |
| Accepted | 2026-12-06T17:46:28+02:00 (Auditor VERDICT PASS) |
| Clock | ~51 min (budget 70) |
| Final revision | cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 (stage-3/ final at 3ab56d01860f0d60e7380fdaaa90982fd35efea5 = cd6ea07 + the Tester's R3-5 check in checks/t_s3.py) |
| Auditor ran | shipped harness --mode isolated: stages 1–3 pass, 4 fails as expected; Tester suite 168/168 in container incl. kill -9; guard modes bad 2/2, stuff 1/1, otw 1/1, offshift 1/1, hold 2/2; model3 (traffic, shifts, scheduled, late reports, eta) 4 runs 0 violations; compat from the accepted stage-1 and stage-2 services 0 failures; SIGKILL restart 20/20; sealed seed 21 days played clean (785,050 / 18,059,276 / 29,503,689); console walk 0 blockers incl. shift column (27 screens). Record: factory/stage-3/verdicts/auditor-cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4.md at 7b3b3a1 |
| Tester coverage | 169 checks (stages 1–2 regression, traffic, shifts, scheduled, late reports incl. R3-5, eta, compat from accepted stage-1/2, console shift column, scenario model) + 5 guard modes (factory/stage-3/REQMAP.md); B1-fix slice PASS e8d33e2 |
| Planted faults | 15 of 17 detected by the Auditor's run on the cd6ea07 suite; 1 equivalent (S3F17); survivor S3F15 is covered by the Tester's check at 074762d (fails on 8f35125, passes on cd6ea07) → 16 of 16 non-equivalent caught by the final suite |
| Slowest request | 136.0 ms (Evaluator af174b5, container, base at 5000/200/300); optd 119.5 ms |
| Rulings | 6 (R3-1 … R3-6) |
| Shipped policy | optd (starting-policy insertion carried from optc, traffic-aware) |

## Measured value against the starting policy (score = (v − base)/(Σprices − base), clipped at 0)
Container, same revision pairs (Evaluator, held seed 11, `--cpus 2 --memory 3g`, 0 broken):

| size (orders:couriers:…) | base | optd | score | slowest base/optd ms |
|---|---|---|---|---|
| 5000:200:300 | 24,199,851 | 27,750,564 | 0.1831 | 136.0 / 119.5 |
| tight (Evaluator be74b24) | — | — | 0.0988 | 70.1 / 66.5 |
| 3000:120:120 | 14,582,997 | 15,727,869 | 0.0965 | 21.9 / 60.3 |
| 1000:150:100 | 8,113,472 | 8,117,864 | 0.0074 | 46.8 / 16.2 |
| 200:10:20 | 862,238 | 950,969 | 0.0966 | 20.3 / 15.0 |

Lab (Optimizer factory/stage-3/VALUE.md): held mean 0.0781 (n=15), sealed mean 0.0894 (n=10), 0 broken.
Provenance: every commit since 13ef68c carries a seat identity and touches only its seat's paths (checked by author × path).
Process notes: two post-freeze commits (Builder B's real defect → FIX S3-F1 by R3-5; the Optimizer's tweak reverted by R3-6); the Evaluator kept running batches after the freeze (5353e51, 3f16423).
