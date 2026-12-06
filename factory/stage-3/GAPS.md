# Stage 3 — where the text is silent or ambiguous (Tester). Readings used; tests assert nothing beyond them.

1. **Unknown order in a report, no previous accepted report of the courier, `at` below the clock.** Not stale (the late-report rule), so `409 wrong_order`. (R3.stale-time-orders-reports-share-clock, R3.stale-time-before-state.)
2. **Stale check for a report**: `at` below the courier's previous accepted report is `stale_time` before `wrong_order`/`wrong_state`/`not_ready`; equal is accepted. `picked_up` below `dispatched_at` is `stale_time` (checked at the same step) even when also before `ready_at`.
3. **Leave time after a late report** = the highest accepted `at` after its response (R3-4 / "the courier leaves its stop then"); after an ordinary report it is that report's `at` (= the new clock). The test day (t_sim3) sends the late report at sim time t with the stop's `at` and treats the clock as the highest accepted `at` only.
4. **eta** of every unreported stop: arrival = max(leave + rate(leave) × blocks, highest accepted at); a pickup waits for `ready_at`; the next leave is that moment. eta of an order = its dropoff arrival. For imported orders the leave time is not in an export: only "integer when dispatched/picked_up, else null" is asserted.
5. **`scheduled_for: null`**, and `scheduled_for` on a bad type other than integer: only wrong types listed in S3sched.validation are tested; `null` is not.
6. **Starting policy details** (dispatch window of 1,800 s before `ready_at`, shift-aware plans) are not asserted black-box except through the invariants: no dispatch off shift (replay), invariant 4 for on-shift couriers, capacity/route guards.
7. **Shift** is `start <= at < end`; a courier keeps its orders after the end and its late/ordinary reports are accepted whenever the report rules allow.
8. **Import**: v3 documents are the service's own; stage-1 and stage-2 exports are read from the accepted services started from the repo's stage-1/ and stage-2/. Documents of unknown format are 422 and change nothing.
9. **Customer `GET /orders`** stays ops-only (stage-1 §5); eta is read by id for customers.
