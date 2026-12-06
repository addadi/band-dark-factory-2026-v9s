# Evaluator learnings — stage 1

Time sinks and fixes:
- Port collision: I used 19300 (Builder B's range) for the first batches; Builder B's simulator day hit my container and my 7027a7e5 rows were contaminated. Fix: ports come from the plan table (Evaluator 19700–19799) before the first run. Discarded rows kept out of the leaderboard.
- Simulator API: I read only signatures and the Result fields (orders, refused, calls, at) and never the scenario source. Day value is computed from per-order records; check on each run that the value matches a second run (it did: base run 1 and run 2 agreed wherever both ran).
- 1 s timeouts: base and candidate both broke 1 s under fsync stalls (6aec5cc4, load 17–18). Only f9377e63 (A5, fsync off the response path) ran clean. Those early rows are excluded.
- Heavy-lock cost: one full-volume play is about 40–150 s depending on host load; base repeat set to 1 for full sizes to fit the 10-minute tool timeout.
- Ruling R1-6 changed the denominator to the sum of all day prices (refused included). Driver updated the same hour.

Working rule proposed to the Lead: the Evaluator's batch script should record host load (`uptime`) in each run's output, so timeouts can be read against load without a rerun.
