# Stage 3 supersession list (Tester) — earlier clause replaced by the stage-3 text, and the tests that asserted it

(Stage-2 list: stage-2/checks/SUPERSESSION.md; everything there still stands unless replaced below.)

| Earlier clause | Replaced by (stage 3) | Tests updated |
|---|---|---|
| §3 "a request whose `at` is lower than the highest accepted `at` is refused 409 stale_time" (also reports) | Late reports: a report is stale only below the courier's previous accepted report or, for `picked_up`, below the order's `dispatched_at` (checked where §4 puts stale_time); it does not lower the clock | R7.report-stale, R3.stale-time-orders-reports-share-clock, R3.stale-time-before-state (updated); new S3late.* |
| §7 report effect "`at` is the report time / courier leaves at the report's `at`" | A late report takes effect at its own `at`; dispatches in its response are made at the highest accepted `at`, the courier leaves then (R3-4) | lib.replay (dispatch time = highest accepted at), t_sim3 (leave = clock after the response) |
| §3 travel_seconds = 20 × blocks | rate(t) × blocks, t = departure; promised_by uses the rate at ready_at | S3traffic.*, S3sim.*; all older checks run with the default table (20 s) unchanged |
| §6 order object (13 keys) / stage-2 courier record | + `scheduled_for`, `eta`; + courier `shift` | lib.monitor ORDER_KEYS/COURIER_KEYS, R6/R7 shape checks, t_orders ORDER_KEYS |
| §1.4 invariant 4 (all idle couriers) | counts only couriers on shift | t_sim3 `check_inv4`; stage-2 sims have no shifts, so unchanged |
| §1.3 dispatch names an idle/free courier | + on shift at the request's `at` | lib.replay shift check; S3shift.* |
| Stage 2 import: stage-1 exports | stage-1 AND stage-2 exports | t_compat (stage-1, adapted to the new keys), t_compat3 (stage-2, v3 round trip) |
| Stage 2 console states | + `courier-{id}-shift` | console_check.check_day, t_console (S3con.shift-column) |
| Stage-2 starting policy | stage-3 starting policy | no black-box assertion beyond acceptance on a quiet day, the §1.4/shift invariants and replay guards |
