# Stage 4 summary — cancellations, couriers going offline, undone reports, two-restaurant orders

| Item | Value |
|---|---|
| Spec opened | 2026-12-06T17:47:19+02:00 |
| Accepted | 2026-12-06T18:34:56+02:00 (Auditor VERDICT PASS) |
| Clock | ~48 min (budget 70) |
| Final revision | b2bbce0c3c336ec021b0764e1be4ae82f7b2f6fc (Auditor PASS; stage-4/app identical to a8a0f66 freeze and to the Evaluator's measured 0d1c196). stage-4/ final at b0caf520fcf9d24254a07dbd36bed102f0299e0a = b2bbce0 + the Tester's restart/concurrency checks (R4-6, 209/209 on the same app) |
| Auditor ran | shipped harness --mode isolated: stages 1–4 pass; Tester suite 205/205 in container incl. kill -9; guard modes bad, stuff, otw, offshift, notplaced, offline, mustart, dropbefore, hold all pass; model4 4 runs + forced answer-time overrun run + container 200-courier day 0 violations; compat4 from the accepted stage-1/2/3 services 0 failures; probes4 53/53; SIGKILL restart 7/7; sealed seed days 795,833 / 16,408,914 / 27,404,339 played clean; console walk 0 blockers (30 screens). Record: factory/stage-4/verdicts/auditor-b2bbce0c3c336ec021b0764e1be4ae82f7b2f6fc.md at a42e4e5 |
| Tester coverage | 209 checks (stages 1–3 regression, cancellations, offline, undo, two-restaurant stops/status/money/ledger, as_of, eta, compat from accepted stage-1/2/3, console, restart, concurrency, five S4sim days against an independent model) + 9 guard modes (factory/stage-4/REQMAP.md); slice verdict d6fa358 |
| Planted faults | 24 of 25 caught (S4F04, overdue pick by highest courier_id, is a starting-policy detail, not a service clause) |
| Slowest request | 96.4 ms (Evaluator 92c0ea5, container, optd at 5000/200/300); limit 1 s |
| Rulings | 6 (R4-1 … R4-6) |
| Shipped policy | optd (busy-time congestion charge + exact re-sequencing; stage-3 hybrid off — measured worse on stage-4 days) |

## Measured value against the starting policy (score = (v − base)/(Σprices − base), clipped at 0)
Container, same revision 0d1c196 (Evaluator, held seed 11, `--cpus 2 --memory 3g`, 0 broken):

| size (orders:couriers:restaurants) | base | optd | score | slowest base/optd ms |
|---|---|---|---|---|
| 5000:200:300 | 23,485,226 | 24,441,828 | 0.0476 | 52.7 / 96.4 |
| 5000:80:150 | 12,122,536 | 14,755,224 | 0.0839 | 18.0 / 30.1 |
| 3000:120:120 | 12,518,160 | 14,107,727 | 0.1141 | 27.2 / 30.2 |
| 1000:150:100 | 7,580,788 | 7,614,720 | 0.0302 | 20.7 / 36.3 |
| 200:10:20 | 741,124 | 808,936 | 0.0652 | 14.0 / 19.7 |
| mean | | | 0.0682 | |

Lab (Optimizer factory/stage-4/VALUE.md, HTTP-exact with late and mistaken reports off): held mean 0.0882 (n=15), sealed mean 0.1000 (n=10), 0 broken.
Provenance: every commit since 8390814 carries a seat identity and touches only its seat's paths (Lead's lines on stage-4/ are the folder copy). Builder B's commits 5421440 and fc8a4fd used the e-mail sx-builder-b@band.local (name "Builder B"), without the owner prefix.
Process notes: Builder B's B1–B3 landed 26 min after its design note (steered 18:13, rule 4); three crossed post-freeze commits (b2bbce0 demo script, b0caf52 checks, both kept by R4-5/R4-6); the Evaluator ran three container batches after the freeze despite three stop notes.
