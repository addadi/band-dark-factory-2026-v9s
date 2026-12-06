# Dispatch Factory

A seven-seat software factory in Band that built all four stages of the `dispatch` track (a food-delivery dispatch
backend) in one room, from one human message. Every line of product code, every test and every verdict in this
repository came out of the room (`room.json`); the human's only input was the single dispatch.

> **Status.** `room.json` is the Band console's "Download full session" export of the room, unchanged (5,421 events, one human
> message). The console export omits the room's `task` (task-list update) events; the 905 of those that the live API
> paging also returned are not in it, every other event is. Presentation: `presentation-v9s.pdf`. Video: `video-v9s.mp4` (2:10; the room clip in it is from our previous run and is labelled as such on screen).

## Judges' five minutes

| What | Where | Result |
|---|---|---|
| Stages accepted by the band | `stage-1/` … `stage-4/` | **all 4 stages**, each accepted by the Auditor at an exact revision, with the official harness in `--mode isolated` |
| Delivery time (room log) | `room.json`, `factory/stage-N/SUMMARY.md` | spec opened → Auditor PASS: stage 1: 60 min · stage 2: 55 min · stage 3: 51 min · stage 4: 48 min (incl. a 14-min pause when the seats hit a usage limit); dispatch → FINAL REPORT ≈3 h 37 min; first → last seat message 3 h 35 min |
| Dispatch value vs the starting policy | `factory/stage-N/VALUE.md`, `SUMMARY.md` | every stage ships a candidate policy with 0 broken days; container mean on held seed 11 over five day sizes: stage 4 0.068, stage 3 0.096 (largest day 0.183). Stage 2's full-size held day scored 0 (see FACTORY.md §5) |
| Tests written before the code | `stage-N/checks/`, git history | Tester suites 96 / 134 / 168 / 205 checks run by the Auditor at the accepted revisions (209 in the final stage-4 folder); stage 1's first test batch (15:03:48) is committed before the first Builder code (15:05:35) |
| How bad work was caught | `factory/stage-N/verdicts/`, `FAULTS.md`, `RULINGS.md` | planted faults caught 20/21, 11/11, 16/16 (one more equivalent), 24/25; survivors became new tests by rulings; a post-freeze review found a real defect in stage 3 and the gate re-ran on the fix |
| How the factory works | `FACTORY.md`, `mandates/` | seven seats, generic mandates (no track words), one shared protocol, two gates |
| Spend | `usage.json` | 7 sessions, one per seat: claude-opus-5-5 0.42 M output tokens (2 seats), claude-sonnet-5-5 1.37 M (4 seats), claude-haiku-5-5 0.08 M (1 seat). **Derived cost ≈ $83**: the run used Claude subscriptions, so nothing was billed per token; this prices the measured tokens, cache included (384 M cache-read, 4.7 M cache-write), at API list prices (see FACTORY.md §5) |

## Run it

```bash
cd stage-1 && cat RUN.md        # each stage folder builds and starts on its own (Dockerfile + RUN.md)
# shipped checks, as the judges run them:
cd <kickoff> && .venv/bin/python -m harness run --track dispatch --repo <this repo> --stage <n> --mode isolated --out <new dir>
```

Our own run of exactly that, per stage, after the FINAL REPORT: stage N passes suites 1..N and claims stage N, for
N = 1, 2, 3, 4 (`--mode isolated`). Nothing from these runs went back to the band.

## Honest notes
- **One room, one message.** The room holds all four stages. The dispatch names the four spec files; the Lead opened
  each only when the previous stage was accepted. The room was created by the Lead seat through the Band CLI (it has no
  human room-create), so Band shows SX-Lead as its creator.
- The Lead's mention-free `STAGE N ACCEPTED` room line never reached the room (`band send` refuses a message without an
  @mention). Each acceptance is in `factory/stage-N/ACCEPTED.md`, `SUMMARY.md` and the Auditor's committed verdict,
  and the Lead's `ACCEPTED stage N` handoff to the seats is in the room.
- Seat runtime configuration is disclosed in `FACTORY.md` §2 (one allow rule for room posting and reading a seat's own
  queue; everything else goes through the automatic permission check).
- `usage.json` comes from `harness usage` over this run's seat workspace; two sessions from another workspace that matched
  the workspace path were excluded with `--exclude`.
