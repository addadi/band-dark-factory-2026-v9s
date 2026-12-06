# Stage 1 retrospective (from git and verdict timestamps)

Stage 1: spec opened 14:59:04, freeze 15:46, VERIFY 15:46, Auditor PASS 15:59 → ~60 min (budget 70).

| # | Time sink | Minutes | Evidence |
|---|---|---|---|
| 1 | First committed full-volume measurement late: due T+30 (15:29), first committed Evaluator RESULT 15:44 (e4e2e74). Causes: container on another seat's port (19300) → measurement discarded (15:22); rows kept in scratch, not committed, until the Lead asked (15:42). | ~15 | Evaluator commits; Lead NOTE 15:42 |
| 2 | 1 s limit broken by `os.fsync` stalls under host load, found only at 15:30 (Optimizer full-volume day), fixed by A5 (READY 15:32, PASS 15:41). A full-volume day at the first runnable build (15:15) would have shown it 15 min earlier. | ~11 | Optimizer NOTE 15:30; f9377e6; tester verdict f04bcc7 |
| 3 | Gate wait and guard-check rounds: two Auditor survivor rounds on the dispatch guard (15:22 → 15:39, single-response assertions); Auditor gate runs queued on the lock behind an Evaluator batch after the freeze (15:46 → ~15:52). | ~6 on the critical path (+17 off it) | FAULTS.md d7a497e, 4f63996, b1c1dcb; Auditor NOTE 15:5x |

Carried forward: optb loses to base on a small sealed day (200:10:20 seed 22) — the Optimizer must ship on held + sealed across every size.
