# FACTORY.md: how this factory works, what it cost, and how we got here

Numbers come from this run's `room.json`, git history, `factory/stage-N/` records and `usage.json`. Times are local
(UTC+2).

> `room.json` is the Band console's full-session export, unchanged (see the last note of §6).

## 1. The band in one table

| Seat | Harness / model | Owns | Never does |
|---|---|---|---|
| SX-Lead | Claude Code, claude-opus-5-5, high | the plan (contract, slices, owners), rulings, live steering, the stage gate, retrospectives, reports | writes deliverable code or checks; accepts on a seat's word |
| SX-Builder-A | Claude Code, claude-sonnet-5-5, high | the slices the plan gives it; reviews Builder B's and the Optimizer's commits | accepts its own work; reads check sources |
| SX-Builder-B | Claude Code, claude-sonnet-5-5, high | the slices the plan gives it; reviews Builder A | same |
| SX-Tester | Claude Code, claude-sonnet-5-5, high | black-box tests from the requirements, committed **before** the code they judge; slice verdicts (gate 1) | opens or runs product source or the Builders' tests |
| SX-Auditor | Claude Code, claude-sonnet-5-5, high | sole stage acceptance (gate 2): exact revision, official harness in isolated mode, planted faults, the UI | fixes code |
| SX-Optimizer | Claude Code, claude-opus-5-5, high | the value of the service's decisions against the starting behaviour, on held-out scenarios, behind one selector switch; decides what ships | changes what the requirements say |
| SX-Evaluator | Claude Code, claude-haiku-5-5, medium | measures for the Optimizer: plays exact revisions over many seeds and sizes in the container, keeps the leaderboard | decides, ships, accepts or touches product source |

Mandates: `mandates/sx-*.md` = header (harness, model, effort) + role + one shared protocol, identical in every file.
Generic: no track words. Commits per seat in this run (229 in all): Tester 64, Optimizer 37, Builder A 32, Lead 29,
Auditor 25, Builder B 22, Evaluator 19, human 1 (the mandates). Six seat commits (Auditor 4, Builder B 2) carry the
seat's e-mail without the owner prefix.

## 2. Stand it up (≤30 min)
1. Seven Claude Code seats (`band agent create … --transport claude-code-cli --claude-context-mode local_config
   --claude-permission-mode auto`), each with an empty seat HOME and its mandate as instructions; background tasks off.
   A preflight checks fresh seats and empty memory before the run.
2. Seat runtime config (disclosed): one allow rule for commands that start with `band send` / `band brief` (posting to
   the room mid-turn and reading the seat's own queue). Everything else goes through the automatic permission check.
3. One room for all four stages, created by the Lead seat through the Band CLI (`band chat new --as <owner>/sx-lead`,
   because the CLI has no human room-create; Band therefore shows SX-Lead as the room's creator), with all seven seats
   and the human. One dispatch message names the four spec files by path; the Lead opens each spec only when its stage
   starts (the previous stage accepted and its folder final). The participant guide allows dispatching all four stages
   at once this way.
4. Each seat is one Claude session for the whole run (7 sessions in `usage.json`): memory and history carry across the
   four stages; seats also keep notes in `factory/learnings/`.
5. A machine lock for heavy runs (image builds, full-volume days, the harness), private to this run; per-seat port ranges.

## 3. Design choices and what they cost

| Choice | Why | Cost | Evidence it paid |
|---|---|---|---|
| Two Builders on disjoint slices, coding to a contract the Lead fixes in minutes | one Builder was the whole critical path in practice | contract-writing time | stage 2: every Builder slice passed 29 min after the spec opened; stage 3: all slices passed and froze at T+31 |
| Tests first, committed before the code; git history is the seal | a blind verifier that is late is worthless | the Tester writes without seeing code | stage 1: Tester batches at 15:03:48 and 15:05:08, first Builder code 15:05:35 |
| **Two gates only**: Tester slice verdicts, Auditor stage verdict; one reviewer per change (the partner Builder) | stacked reviews made work wait | fewer eyes per change | stage 3: a defect found after the freeze → FIX → re-VERIFY → PASS, freeze to accept 21 min |
| Optimizer decides, Evaluator measures (new in this version, a cheaper model) | value work needs many seeded days per candidate; a separate seat measures while the Optimizer designs | one more seat to steer; the Evaluator ran batches after two freezes and held the lock | every stage shipped a measured candidate (optb, optc, optd, optd), 0 broken days in every committed row |
| Ship on the held-out mean of max(0, gain) (new: last version vetoed any losing day) | a day below the start scores 0, the same as the start | a candidate can lose on a day and still ship | stage 1 shipped optb although one small sealed day scored 0 |
| "Done is the requirement, speed is part of the job"; stuck >10 min or 2 failed attempts → `DECISION NEEDED` to the Lead; the Lead pre-rules boundary readings in the plan | grinding alone was our biggest practice-run sink | the Lead rules often | 24 rulings over 4 stages (9 + 3 + 6 + 6); in stage 1 the only `DECISION NEEDED` was about check tooling |
| Retrospective at each stage opening: 3 time sinks with minutes, ≤3 binding working rules | the factory should improve during the run | ~2 min of Lead time | stage 1's late measurement became the rule "the first full-volume run starts on the first runnable build"; clocks fell 60 → 55 → 51 → 48 min |
| One room for all four stages, one dispatch | no human in the loop between stages | the Lead's long handoffs hit Band limits (§4, notes) | four stages, no human message after the dispatch |

## 4. How the factory catches bad work (this run)
- **Planted faults (Auditor)**: 20/21, 11/11, 16/16 non-equivalent (one equivalent), 24/25 caught. Survivors went to
  the Tester by ruling and became checks: R1-7 and R1-8 (stage-1 dispatch guard), R2-2 (stage-2 route guard, closed in
  3 minutes), stage 3's S3F15 caught by the Tester's new check (fails on the frozen revision, passes on the fix).
  The two remaining survivors (F07, S4F04) were judged not to break a clause of the spec.
- **Peer review found a real defect after the freeze**: Builder A's review of Builder B's late-report rule (stage 3)
  showed a refusal returning the wrong error; R3-5 made it FIX S3-F1, the stage VERIFY moved to the fix
  (cd6ea07) and the Auditor re-audited before PASS.
- **Measurement found real defects**: stage 1's first full-volume day broke the 1-s limit (disk-sync stalls up to
  0.539 s under host load) → R1-9 and slice A5; stage 2's latency outlier was gen-2 GC pauses (110–151 ms), fixed by A6.
- **The Lead corrected itself**: a stage-2 plan to ship the starting policy compared against a stale baseline row
  and was withdrawn two minutes later (R2-3); the measured candidate shipped.
- **A check defect, not a product defect**: Builder B showed several stage-4 checks expected the wrong behaviour → R4-4,
  the Tester fixed the checks and the product stayed.
- **The freeze held**: a post-freeze policy tweak that fixed no defect was reverted (R3-6); commits that crossed the
  freeze message were judged by the Lead and kept only because they changed no service code (R4-5, R4-6).

## 5. Measured time, value and spend
| Stage | Spec opened → Auditor PASS (accepted revision) | Gate | Tester suite at gate | Slowest request |
|---|---|---|---|---|
| 1 | 14:59:04 → 15:59:34, 60 min (`5c9a30de1fca6ed5106fc9c6352bfae819a4cae9`) | 1 PASS | 96/96 | 76.3 ms |
| 2 | 15:59:59 → 16:54:57, 55 min (`e6ef844fab08828c65a0c14b73d215bdbb22c31d`) | 1 PASS | 134/134 | 260.2 ms |
| 3 | 16:55:11 → 17:46:28, 51 min (`cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4`) | VERIFY moved once (R3-5), PASS | 168/168 | 136.0 ms |
| 4 | 17:47:19 → 18:34:56, 48 min incl. the 14-min stall (`b2bbce0c3c336ec021b0764e1be4ae82f7b2f6fc`) | VERIFY moved twice (crossed commits), PASS | 205/205 (209/209 final) | 96.4 ms |

The dispatch (14:58:40 in the room log) → FINAL REPORT (18:35) ≈3 h 37 min; first → last seat message 15:02:05 →
18:36:55. Budget per stage in the plan: 70 min.

Value against the starting policy, score = max(0, (value − base)/(Σprices − base)) per day, as in `FINAL-REPORT.md`.
The Auditor is the sole acceptor; these numbers decide what ships, not whether a stage passes. Held-out day means swing
widely between seeds and sizes, so read them as direction, not as a promise of the judged score.

| Stage | Shipped | Evaluator (container) | Optimizer (lab, exact over HTTP) |
|---|---|---|---|
| 1 | optb | held means 0.134 / 0.271 / 0.182 / 0.274 (200:10:20, 3000:120:120, 5000:80:150, 5000:200:300); sealed 0.032 / 0.278 / 0.179 / 0.285; 1000:150:100 no headroom | — |
| 2 | optc | held seed 11, 5000:200:300: **0** (41,615,943 vs base 41,651,539) | held mean 0.182 (n=15), sealed 0.082 (n=9) |
| 3 | optd | held seed 11: 0.183 / 0.099 / 0.097 / 0.007 / 0.097 (5000:200:300, 5000:80:150, 3000:120:120, 1000:150:100, 200:10:20) | held 0.078, sealed 0.089 |
| 4 | optd | held seed 11: 0.048 / 0.084 / 0.114 / 0.030 / 0.065, mean 0.068 | held 0.088, sealed 0.100 |

0 broken days in every row. Spend (`usage.json`, 7 sessions): claude-opus-5-5 421,601 output tokens (Lead, Optimizer),
claude-sonnet-5-5 1,367,900 (Builders, Tester, Auditor), claude-haiku-5-5 77,896 (Evaluator).

Operator checks: after the FINAL REPORT the operator ran the shipped harness per stage in isolated mode on the final
repository: stage N passes suites 1..N and claims stage N for N = 1–4 (stages 1–3 fail the next suite, as they should).
Nothing from these runs was fed back to the band.

## 6. Disclosures
- **Runtime restart.** At 17:55–17:56, during stage 4, five seats (Tester, Auditor, Builder A, Builder B, Optimizer)
  hit the Claude account's 5-hour usage limit ("resets 9pm") and stopped mid-turn; these are the room's 5 error events.
  On the team owner's explicit instruction the operator switched the runtime's Claude credentials to a second account
  and restarted the shared Band runtime at ≈18:10. The seats resumed by themselves with their pending messages (first
  event 18:10:37); no message was typed in the room and no seat was messaged. The room is silent 17:56:39 → 18:10:37.
- **Another run on the same machine.** A separate factory run (its own seats and room) ran at the same time on the
  same machine, the same Claude account and the same Band runtime. Load was high at times, some seats' container
  listings show that run's container names, and the restart above also restarted its seats.
- **The `STAGE N ACCEPTED` room line.** The Lead's mention-free per-stage line never reached the room (`band send`
  refuses a message without an @mention). Acceptance is in `factory/stage-N/ACCEPTED.md`, `SUMMARY.md` and the
  Auditor's committed verdict; the Lead's `ACCEPTED stage N` handoff to the seats is in the room. For stage 4 a long
  handoff send was refused by the permission check, so the Lead committed the full task as `factory/stage-4/TASK.md`
  and its room message points to it.
- **Dispatch timing.** The dispatch went out within a minute of room creation (room created 14:58:02, dispatch stored
  14:58:40), sooner than the planned one-minute settle; all participants were in the room first.
- `room.json` in this repository is the Band console's "Download full session" export (5,421 events, one human message),
  unchanged. It omits the room's `task` (task-list update) events; a complete paging of the live room through the Band API at
  close returned 6,326 events, the same plus 905 such `task` events.

## 7. How we got here: runs and what each changed

| Run | Rules | Outcome | Change it caused |
|---|---|---|---|
| Toy-track runs ×3 | 4 seats, lean tests | all 4 toy stages each | baseline that works |
| Rehearsal and mini runs, dispatch stage 1 | v2–v6 | one Builder was the critical path; late tests; messages held until turn end; lock deadlocks | two Builders; tests first; `band send` mid-turn; allow rule; lock only for heavy runs |
| Full four-stage run (v7, 6 seats) | two gates, retrospectives | all 4 stages in 36 / 45 / 48 / 102 min; stages 1–2 shipped the starting policy because one losing held-out day vetoed a candidate; a usage-limit stall in stage 4 | ship rule on the held-out mean of max(0, gain) |
| This run (v9, 7 seats) | + Evaluator seat, Sonnet Builders, one room for all stages | all 4 stages in 60 / 55 / 51 / 48 min, a measured candidate shipped in every stage | §8 |

## 8. What we would change next
- **Freeze as a lock, not a message.** Stages 3 and 4 had commits that crossed or followed the freeze (R3-5, R3-6,
  R4-5, R4-6) and the Evaluator ran batches after the freeze despite stop notes, holding the machine lock the Auditor's
  gate needed (≈8 min in stage 3). Next: the freeze takes the lock and the stage folder in one step.
- **Measure the ship candidate early, in the container.** Stage 1's first committed full-volume measurement came
  15 min late; in stage 2 the Evaluator measured revisions the Optimizer had already replaced (≈20 min of its capacity).
- **Review sooner.** Stage 3's defect sat 26 min between commit and review, so it shipped to the freeze.
- **Post the stage line with a mention**, so acceptance is visible in the room itself.
- **Budget the account and run alone.** The usage limit hit again in stage 4, on an account shared with another run.
  A dedicated account and runtime per run would have avoided the stall and the shared restart.
- The time sinks the run itself measured are in `factory/stage-2/RETRO.md` (stage 1), `stage-3/RETRO.md` (stage 2) and
  `stage-4/RETRO.md` (stage 3).
