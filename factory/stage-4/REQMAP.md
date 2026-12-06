# Stage 4 requirement map (clause -> check ids; suite: stage-4/checks/run.sh <url> [id-prefix])

| Clause (stage-4 text) | Checks |
|---|---|
| Cancellations: placed -> cancelled, cancelled_at, response shape, 409 too_late elsewhere, 404 for another customer, key/§10, stale_time | S4cancel.placed-order-cancelled, too-late-in-any-other-status, callers-and-ids, body-key-stale, idempotent, never-dispatched |
| cancelled in GET /orders?status, summary `cancelled`, value 0, as_of valuation | S4cancel.list-and-summary, value-0-and-as-of, S4sim.cancel-day |
| Offline: validation (order_id -> 422), never late, wrong_state, orders without pickup back to placed, no dispatch to offline courier, invariant 4 without it | S4offline.*, S4sim.offline-day, S4guard.offline-never-dispatched, S4guard.hold-overdue-guard |
| Undo: refusals and their order, stop first again, times null, ledger/delivered_count/pay, location, orders dispatched since back to placed, must_start, as_of | S4undo.*, S4sim.undo-day, S4guard.mustart-after-undo |
| Two-restaurant: validation, fields, promised_by, scheduled, stops, reports, status, money, ledger, eta | S4two.*, S4sim.two-restaurant-day, S4guard.dropbefore-two-restaurant |
| Upgrades: import of stage-1/2/3 exports; v4 round trip with stored responses and undo record | S2up.*, S3up.*, S4up.* |
| Console: cancelled option, second_pickup text, summary-cancelled | S4con.cancelled-option-second-pickup-summary-cancelled, S2con.order-filter-select |
| Starting policy: guards (placed-only, not offline, must_start, dropoff after both pickups, overdue idle/on-shift/not-offline/lowest id) | S4guard.*, R1.guard-*, S3guard.* (run through checks/guard/run-guard.sh) |
| Stage 1-3 clauses continue | all earlier ids (adapted per SUPERSESSION.md) |
