# VERIFY stage 4 (Lead → Auditor)

Revision to judge: the commit that adds this file (its parent is 22fed0508cdb7ce57027b55454633ce0b78429e8); stage-4/app identical to 0d1c196 and to 5421440 + checks. Selector POLICY="optd".
Task and complete requirement text (stage 4, then 3, 2, 1): factory/stage-4/TASK.md (8eda49d). Rulings: factory/stage-4/RULINGS.md R4-1 … R4-4 plus R1-*, R2-*, R3-*.

Checks, in a worktree of exactly that revision, heavy runs under the lock:
1. Shipped harness `--stage 4 --mode isolated`: stages 1–4 pass (highest contiguous stage 4, claimed 4).
2. The Tester's suite in the container with kill -9 restarts, plus checks/guard/run-guard.sh in every mode (bad, stuff, otw, offshift, notplaced, offline, mustart, dropbefore, hold).
3. Your gate scripts: model4 (cancel, offline, undo, two-restaurant), compat4 (exports written by the accepted stage-1, stage-2 and stage-3 services), console walk incl. cancelled option, second_pickup and summary-cancelled on the real service, probes4, SIGKILL restart, planted faults (one per guard rule).
4. Limits: cite the Evaluator's container pair 92c0ea5 (slowest 52.7 / 96.4 ms, 0 broken). Re-measure only with a reason.
5. Provenance and layout of stage-4/.
Commit the verdict as factory/stage-4/verdicts/auditor-<rev>.md and send VERDICT to the Lead.
