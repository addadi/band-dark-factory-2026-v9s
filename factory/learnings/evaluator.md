# Evaluator learnings — stage 1

Time sinks and fixes:
- Port collision: I used 19300 (Builder B's range) for the first batches; Builder B's simulator day hit my container and my 7027a7e5 rows were contaminated. Fix: ports come from the plan table (Evaluator 19700–19799) before the first run. Discarded rows kept out of the leaderboard.
- Simulator API: I read only signatures and the Result fields (orders, refused, calls, at) and never the scenario source. Day value is computed from per-order records; check on each run that the value matches a second run (it did: base run 1 and run 2 agreed wherever both ran).
- 1 s timeouts: base and candidate both broke 1 s under fsync stalls (6aec5cc4, load 17–18). Only f9377e63 (A5, fsync off the response path) ran clean. Those early rows are excluded.
- Heavy-lock cost: one full-volume play is about 40–150 s depending on host load; base repeat set to 1 for full sizes to fit the 10-minute tool timeout.
- Ruling R1-6 changed the denominator to the sum of all day prices (refused included). Driver updated the same hour.

Working rule proposed to the Lead: the Evaluator's batch script should record host load (`uptime`) in each run's output, so timeouts can be read against load without a rerun.

## Stage 2 — time sinks and measurements

- Tool timeout (10 min) killed batches that ran base and candidate back to back; a full-volume stage-2 play takes about 180–400 s depending on host load. Fix made: `MODES` in batch.sh, one mode per call. Cost: about 15 minutes of lost run time across two batches.
- Wrong argument order (`held` passed as a seed) cost one failed call. Fix: check arguments against batch.sh's usage line before each run.
- Base and optb on the same held day (5000/200/300 seed 11): base 41756547 (1b58374e) and 41756547 again at 087601d4, so the simulator is reproducible across revisions.
- optc at e82816d9 on the same day: 41615943, 140604 below base at 1b58374e. Base at e82816d9 was not measured, so the comparison may not be like for like. This is the only optc row; the Lead's RULING R2-3 ships optc on the held and sealed evidence, not on this row.
- Not measured by me in stage 2: seeds 12, 13, sealed 21, 22 for every candidate; optc at sizes other than 5000/200/300.
