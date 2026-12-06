# Stage 3 retrospective (from git and verdict timestamps)

Stage 3: spec opened 16:55:11, all slices passed 17:24 (a001aa1), freeze 17:25 (8f35125, T+31), Auditor PASS 17:46 (7b3b3a1) → 51 min (budget 70). Freeze-to-accept took 21 min; the three sinks below are all in it.

| # | Time sink | Minutes | Evidence |
|---|---|---|---|
| 1 | Post-freeze commits to the stage folder: Builder B's defect fix (00fafcb 17:29) and the Optimizer's policy tweak (29f26ae 17:30) arrived without a FIX; the Lead ruled twice (R3-5, R3-6), the Optimizer reverted (f58e6b3), the VERIFY moved from 8f35125 to cd6ea07, and the Auditor's finished gate on 8f35125 was partly redone. | ~10 (Lead + Auditor) | cd6ea07, f9f06e1, f58e6b3; auditor verdict "VERIFY moved" |
| 2 | Heavy lock held after the freeze: the Evaluator ran three container batches after the freeze NOTE (be74b24 17:27, 5353e51 17:38, 3f16423 17:44), two of them after a second stop NOTE; the Auditor's cd6ea07 container run queued behind them. | ~8 (verdict delay) | Auditor NOTE "queued behind other seats on the heavy lock (Evaluator batch 64bd5a6)" |
| 3 | A rule defect found by review only after the freeze: the late-report stale rule restricted to the courier's own orders (5be657d 17:03) was caught by Builder A's review at 17:29, 26 min after the commit; the Tester's suite had no check for it (planted fault S3F15 survived until 074762d). | ~26 latency of a review (defect shipped to the freeze) | 00fafcb, 074762d, FAULTS.md S3F15 |

What worked (keep): same-revision container pairs; one candidate from T+40; early freeze at T+31 once every slice and O-ship had passed.
