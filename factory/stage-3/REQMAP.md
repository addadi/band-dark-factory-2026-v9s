# Stage 3 requirement map (Tester). Clause → check ids (stage-3/checks, `run.sh <url> <id-prefix>`)

| Clause (stage-3 text) | Basis | Checks |
|---|---|---|
| Traffic: table validation (≥1 entry, first from 0, strictly rising, spb 5..120 integer), invalid reset 422 changing nothing | explicit | S3traffic.reset-validation |
| Traffic: rate = last entry with from ≤ t; promised_by uses the rate at ready_at; default 20 s | explicit | S3traffic.promised-by-rate-at-ready-at, S3traffic.rate-first-entry-is-at-from, S3sim.traffic-day |
| Traffic: whole trip takes the rate in force at departure; courier share counts blocks | explicit | S3sim.* (courier arrival, pay, ledger vs model), S3eta.exact-single-order |
| Shifts: validation; record gains `shift` (null without) | explicit | S3shift.reset-validation, S3shift.courier-record, S3sim.shifts-day |
| Shifts: dispatch names a courier on shift at the request's `at` (start ≤ at < end) | explicit | S3shift.never-dispatched-off-shift, S3shift.boundaries-start-inclusive-end-exclusive, lib.replay on every response |
| Shifts: courier keeps its orders after the end and finishes the route | explicit | S3shift.keeps-orders-after-shift-end, S3sim.shifts-day |
| Shifts: invariant 4 counts only couriers on shift | explicit | S3shift.invariant4-on-shift-only, t_sim3.check_inv4 on every response |
| Scheduled: `scheduled_for` ≥ at + prep else 422; ready_at = scheduled_for; promised_by; field null otherwise; accepted/refused when placed | explicit | S3sched.* , S3sim.scheduled-day |
| Late reports: stale only below own previous report / dispatched_at; at its own `at`; located at the stop; not_ready still | explicit | S3late.accepted-below-highest-at, S3late.report-at-equal-previous, R7.report-stale, R3.stale-time-before-state |
| Late reports: value follows delivered_at; clock not lowered; ledger acceptance order; dispatches at the highest at | explicit | S3late.value-follows-delivered-at, S3late.ledger-in-acceptance-order, S3late.dispatches-at-highest-at, S3sim.late-reports-day |
| eta: null unless dispatched/picked_up; leave time/place; rate; wait for ready_at; unreported stops ≥ highest at; as_of null | explicit | S3eta.*, S3sim.* (every order on every compare) |
| Upgrades: import of any earlier stage's export; no schedules/shifts, 20 s; stored responses repeat | explicit | S2up.* (stage 1, adapted), S3up.stage2-*, S3up.v3-roundtrip-keeps-traffic-shifts-schedules |
| Console: courier-{id}-shift | explicit | S3con.shift-column (+ every S2con check shows the shift) |
| Stage 1–2 requirements | explicit | all R*/S2* checks (see stage-2/checks/SUPERSESSION.md and the stage-2 REQMAP) |
| Policy guards (capacity, routes, on-its-way, overdue; shift guard) | explicit (Builders' guards) | R1.guard-* via guard/run-guard.sh (guard policy updated for the stage-3 view: GUARD below) |
