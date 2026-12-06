# Optimizer learnings

## Stage 1
- The world is deterministic given the policy: an in-process lab (own §7/§8 world model, days from
  make_day, policy called directly) reproduces the simulator's value exactly (base small 1/2, optb small 11
  over HTTP = lab). Lab days run in 2–25 s vs minutes over HTTP: tune in the lab, control over HTTP.
- Where value is lost under §12: refusals at demand peaks (two peaks ≈ 1.6× courier capacity), then late
  deliveries. Price is uncorrelated with ride length, so courier-seconds are the scarce resource.
- §12's acceptance threshold (3/4 price) is a local optimum for its own family (0, 0.5, 0.9, 1.0 all lose).
  Rebalancing queued orders onto idle couriers and late dispatch gave ≈ +0.001 at 168 ms max: dropped.
- Winner: charge 1 agorot per courier-second an insertion adds, only when mean fleet backlog > 1500 s.
  Parameter landscape is bumpy with 2 seeds/size: always confirm on the held-out set (3 seeds/size).
- zsh does not word-split `$v`: `set -- $v` silently gave empty env vars and a no-op run. Use explicit env.
- `git commit -- <paths>` fails for untracked files: `git add <paths>` first (index is shared; path-limited).
- The machine runs at load ≈ 18/22 while all seats work: HTTP timing under that load is not the
  container measurement; the Evaluator's locked run is.

### Stage 1 time sinks (recorded after the 15:46 freeze)
- The container proof came last. The Evaluator's first batch landed at 15:45, and the sealed and
  largest held 12/13 days were never run in the container. Next stage: send the Evaluator its
  batch spec (seeds, sizes, base values) the moment O1 lands, and keep the candidate's revision
  stable so one batch covers it.
- I lost ~5 min on lab runs that silently did nothing (the zsh word-split no-op) or were too slow
  (an O(idle × queued) steal pass). Next stage: time one day before launching a full yard run.
- The fsync stall at full volume was found by the Optimizer's host HTTP control, not by a
  planned measurement. Next stage: play one full-volume HTTP day as soon as the service runs.
- Carry over: optb (MU=1, B0=1500) is the floor for stage 2. Re-measure it first (item 0). Its
  sealed seeds 21/22 have lab numbers only.
- Sealed container rows (Evaluator, f9377e63) ended up 10/10 with none broken, slowest 45.1 ms.
  Every value equals my lab's sealed table. The lab is trustworthy for ranking; the container
  run is only needed as the proof of no broken days and latency.

## Stage 2
- A lab that matched in stage 1 can drift silently when the boundary changes. Diff every
  decision (event, view summary, plans) between the lab and the service's own policy calls
  (logwrap.py wraps base.decide in the server process). It found the first divergence in minutes:
  ticks start at 60, idle leave_at is None, and the domain dropped whole plans. The last was a
  value bug in the domain, which Builder B fixed.
- Ship families that complement each other: the congestion charge wins on tight days and exact
  re-sequencing wins on typical/largest days. The combination beat both.
- Light days can carry 1–3 late orders of room; their scores (0.2–1.0) dominate a mean. Report the
  mean with and without them.
- The Evaluator kept running a superseded revision. Name the exact revision, its order of sizes and
  the deadline in one message, and resend when the candidate changes.
- Carry-over to stage 3 (Builder A's review nit): optb.best_insertion, which optc uses, never checks
  the deadline. Add a per-courier time.monotonic() check that raises Overrun as the first change.

### Stage 2 time sinks (recorded after the 16:49 freeze)
- Container proof came last: one full-volume play takes ~400 s in the container, so the 10-minute
  tool limit allows one mode per call, and only one optc day landed before the freeze. Next stage:
  brief the Evaluator with item 0 at T+5 (one day per call, the full size first, base and candidate
  at the same revision) and replace the revision in one message when the candidate changes.
- Comparing against a base row from an older revision nearly shipped base (the Lead's 16:46 PLAN,
  later withdrawn). Every RESULT must cite base and candidate at the same domain revision, or state
  the lab's base at that revision next to the container row.
- The 1 s host miss cost ~15 min of investigation outside my files (the cause was gen-2 GC, fixed by
  A6). Instrument once with per-phase timing and gc callbacks before guessing at locks.

## Stage 3
- The Lead froze at T+30 (17:25), well before the planned T+55. I learnt it only from git log at 17:31, after
  committing a better variant (29f26aec, held +0.0044), which R3-6 then made me restore. Rule for me:
  run `band brief --json` and `git log` after every lab run (every ~2 min); a freeze commit
  ("S3-freeze") ends all stage-folder commits.
- Lab = HTTP exactly once late reports are off on both sides (day["late"] share 0). The world's own
  late-report draw is unknown, so the lab approximates it with its own RNG: fine for ranking, not for
  exact values.
- Scheduled orders break end-time based costs: waiting for a far-off ready_at is not congestion.
  optd charges travel seconds only (tune 0.0768 -> 0.1279).
- Carry to stage 4: optd hybrid (uncongested: re-sequence only for a strict value gain): held 0.0825
  vs 0.0781, sealed 0.1030 vs 0.0894. Container pair needed at the same revision first.
- Builder A's review of the hybrid (29f26aec): STRICT is process-global and only order requests set it.
  In stage 4, compute it per request from the view (the backlog measure), so report decisions and
  post-restart decisions do not depend on the previous order.

## Stage 4
- O1 at T+5 (17:52) by coding against the plan's field names before Builder B's view doc landed;
  the doc (bbb0b51) matched. Write the policy defensively for two shapes (kind=offline or
  kind=report+event=offline) when the doc is late.
- Carry-overs must be re-measured on the new stage's days: the stage-3 hybrid (+0.0044 held on
  stage 3) lost on stage 4 (held 0.0814 vs 0.0882 without it), so it ships off.
- The machine was loaded (load ~11), so a 15-day held run took ~9 min instead of ~2; plan the
  candidate decision with that margin (held runs started 17:57 finished 18:16).
- The lab = HTTP exact control needs every world randomness off on both sides: late reports and
  mistaken reports (day["mistakes"] share 0).
