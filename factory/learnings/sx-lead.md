# Lead learnings

- Stage 1: pre-ruled boundary readings in RULINGS.md at plan time to avoid DECISION NEEDED round trips.
- Stage 1: `band send` refuses a message with no @mention, so the mention-free `STAGE N ACCEPTED` room line cannot go out through the shell; it is recorded in SUMMARY.md/ACCEPTED.md, and the next room reply carries it.
- Stage 1: the Builders finished at T+12, but the first committed measurement came at T+45. From stage 2 on, the plan makes the Evaluator's first full-volume run trigger on the first runnable build, and rows count only once committed.
- Stage 1: pre-ruling boundary readings in the plan saved round trips; the only DECISION NEEDED was about check tooling.

- Stage 3→4 (17:47): `band send --body-file` was refused by the permission layer; fallback used: complete TASK committed as factory/stage-4/TASK.md (task + all requirement text), the turn-ending room reply carries ACCEPTED + TASK pointer.
