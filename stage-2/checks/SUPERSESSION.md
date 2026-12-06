# Stage 2 supersession list (Tester) — earlier clause replaced by the stage-2 text, and the tests that asserted it

| Stage-1 clause | Replaced by (stage 2) | Tests updated (one marked commit "T-S2: supersession") |
|---|---|---|
| §1.2/§1.3 courier carries one order / dispatch names an idle courier | "holds at most capacity"; dispatch names a courier holding fewer than its capacity | lib.replay (capacity-aware), R1.1-one-order-per-courier-*, R8.dispatch-shape-and-effect, guard checks (policy interface v2 → rewritten) |
| §7 courier record (5 keys) | courier record with capacity, order_ids, route | R4.reset-initial-courier, R7.courier-shape, lib.monitor |
| §7/§8 responses `{dispatches}` / `{courier,dispatches}` / `{order,dispatches}` | every 200/201 also carries `routes` | R3.tick-response-shape, R6.order-shape-201, R7.pickup-lifecycle, lib.monitor |
| §7 "What the courier apps do with a dispatch" | route-following app model (leaves at the response's `at`; after a report leaves at the report's `at` for the first stop of the route it now has) | R1.scenario-* (Sim rewritten for routes in t_scenario2.py; stage-1 Sim kept for capacity 1) |
| §7 report effects ("courier is to_pickup for this order") | allowed when the reported stop is the route's first stop; refusals wrong_order (not held) → wrong_state (not first stop) → not_ready | R7.* (capacity-1 behaviour unchanged), new R-ROUTE reports |
| §9 courier part `10 × blocks` | shared travel `pay` | R9.split-formula (single order: unchanged), new R-PAY |
| §11 export/import (service's own format) | import also accepts a stage-1 export | R11.* unchanged; new R-COMPAT |
| §12 starting policy | stage-2 starting policy (plans of stops) | no black-box assertion beyond acceptance on a quiet day |
| `GET /orders/{id}`, `GET /summary` | `as_of` | new R-ASOF |
