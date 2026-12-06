# Stage 2 requirement map (Tester)

`stage-2/checks/run.sh <base-url> [id-prefix ...]`; guard checks via `stage-2/checks/guard/run-guard.sh <worktree> <port>`; supersession list in `stage-2/checks/SUPERSESSION.md`.
Basis: E = explicit, I = implied by a RULING, A = assumption (never blocking).

| Clause (stage-2 text) | Basis | Test ids |
|---|---|---|
| Capacity: reset `capacity` 1–4 (else 422), default 1 | E | S2cap.reset-capacity-validation |
| Invariants 2/3: holds ≤ capacity; dispatch names courier with room; idle = holds nothing | E | S2cap.holds-at-most-capacity, S2cap.idle-iff-holds-nothing, lib.replay on every response, S2sim.*, R1.guard-bad-*, R1.guard-stuff-capacity |
| Routes: exact stops, pickup before dropoff, `routes` array in every 200/201, dispatch appends, routes applied after dispatches, one route per courier per response | E | S2route.responses-carry-routes, S2route.dispatch-appends-route-then-route-replaces, lib.replay, R1.guard-bad-* |
| On its way keeps its next stop; own report may reorder | E | S2route.on-its-way-keeps-next-stop, S2route.report-reorders-own-route-allowed, lib.replay, R1.guard-bad-* |
| Courier apps leave at response `at`; after a report leave at once at the report `at` | E (model of the apps, not of the service) | S2sim.* (event scheduling follows it; service-side only visible via pay/ledger/as_of) |
| Reports: first stop, refusal order wrong_order → wrong_state → not_ready, response shape, shown courier | E | S2route.report-first-stop-and-refusals, S2route.report-effects-follow-route, R7.* (capacity 1) |
| Courier record (capacity, order_ids, route, status/order_id from route[0]) and `GET /couriers` (ops, courier_id order) | E (order = string order: reading, GAPS) | S2cap.courier-record-and-list, R4.reset-initial-courier, R7.courier-shape, lib.monitor |
| Shared travel pay | E | S2pay.*, S2sim.* (ledger vs model), R9.split-formula (single order) |
| `as_of` order/summary: 422 rules and order of checks, 404 before placement, null fields, status from fields, summary at/accepted/delivered/totals/value | E | S2asof.*, S2sim.* (random as_of vs model) |
| Upgrades: stage-1 export imports, capacity 1, day continues, stored responses repeated | E | S2up.stage1-export-imports-and-day-continues, S2up.stage1-day-continues-like-stage-1, S2up.import-rejects-foreign-documents, S2up.v2-roundtrip-with-routes |
| Console: served by the service, no foreign host, testids, error state, nothing before open, 5 options, first 50 orders, refresh keeps token+filter, ids as text | E | S2con.* |
| Stage 1 clauses not changed | E | all R* checks (updated for shapes, SUPERSESSION.md) |
| Stage-2 starting policy (plans) | not a requirement | S2sim.multi-order-routes-exercised (assumption, Skip if not exercised) |
| Dispatch/route/overdue guards (R1-7 style, decision boundary v2) | E (clauses above) | R1.guard-* via run-guard.sh |
