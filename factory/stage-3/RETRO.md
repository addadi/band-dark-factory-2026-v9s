# Stage 2 retrospective (from git and verdict timestamps)

Stage 2: spec opened 15:59:59, all Builder slices passed 16:28 (708c630), freeze 16:49, Auditor PASS ~16:54 → ~55 min (budget 70).

| # | Time sink | Minutes | Evidence |
|---|---|---|---|
| 1 | The ship candidate was never measured in the container until the last minutes: the Evaluator ran revisions the Optimizer had already replaced (087601d4, optb) from 16:30 to 16:41 despite two redirects; the only optc row landed 16:42 (c34af80); one batch was killed by the 10-minute tool limit (16:25). | ~20 of Evaluator capacity | f2a129b, e18485e, e76cc32, c34af80; Optimizer NOTEs 16:30, 16:36, 16:40 |
| 2 | Latency outlier chased in the wrong place: the Lead assigned base-policy speed-up (O1-perf, 16:24) before a phase profile; the real cause (gen-2 GC pauses 110–151 ms) was named at 16:36 (8165feb) and fixed at 16:38 (A6). | ~14 | f2a129b, 8165feb, 00d206b |
| 3 | Ship decision taken on mismatched revisions: the Lead's 16:46 PLAN compared optc with a base row from 1b58374e (before the plan fix) and was withdrawn at 16:48 (R2-3). | ~3 (+ risk of shipping the wrong policy) | RULINGS R2-3 |

Also measured: H02 check gap closed in 3 minutes after the ruling (good: rule 2 of stage 2 worked).
