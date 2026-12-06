# Stage 4 supersession list (Tester) — earlier clause replaced by the stage-4 text, and the tests that asserted it

(Earlier lists: stage-3/checks/SUPERSESSION.md, stage-2/checks/SUPERSESSION.md; everything there still stands unless replaced below.)

| Earlier clause | Replaced by (stage 4) | Tests updated |
|---|---|---|
| Order object: 17 keys (stage 3) / status one of placed, dispatched, picked_up, delivered | + `cancelled_at`, `second_restaurant_id`, `second_ready_at`, `second_picked_up_at` (null for one-restaurant, uncancelled orders); status also `cancelled` | lib.monitor ORDER_KEYS + status consistency, t_orders ORDER_KEYS, ostrip in t_compat*, all sims |
| Courier record keys | + `offline` (bool) | lib.monitor COURIER_KEYS, R7.courier-shape, R4.reset-initial-courier, strip in t_compat*, S2cap/S3shift |
| Ledger entry keys; `restaurant_total` = sum of `restaurant` | + `second_restaurant_id`, `second_restaurant`; `restaurant_total` sums both parts; split: restaurants = floor(70%), second = floor(restaurants/2) | lib.chk_entry, t_money, t_scenario, t_sim2/t_sim3 expected entries |
| Summary keys | + `cancelled`; `accepted` still counts cancelled; value of a cancelled order is 0 | t_sim2/t_sim3 exp_summary (cancelled 0), R9.summary-*, S2asof.summary*, lstrip/sstrip |
| Report events picked_up, delivered | + second_picked_up, offline, undo (never late; R4-1 refusal order) | lib.replay, S4offline.*, S4undo.* ; R7 "event must be one of" message not asserted |
| Route stop actions pickup, dropoff | + second_pickup; courier `to_pickup` when its first stop is either pickup | lib.monitor route/status, lib.replay stop sets |
| §1 invariant 1 "each order is dispatched at most once" | an order is dispatched to at most one courier at a time; a dispatch names a `placed` order; orders go back to placed (offline, undo) | lib.replay (disp set, cancelled, returned orders) |
| §1.3 dispatch names an idle/free courier on shift | + not offline; invariant 4 does not count offline couriers or cancelled orders | lib.replay, t_sim4.check_inv4, S4guard.* |
| Stage-3 Idempotency-Key applies to /orders, /ticks, reports | + POST /orders/{id}/cancel | lib.needs_key |
| Import: stage-1/2 exports | stage-1, 2 AND 3 exports; stage-4 round trip incl. undo record | t_compat (s1), t_compat3 (s2, v3 round trip), t_compat4 (s3, v4 round trip) |
| Console: orders-status five options | six (+ cancelled); `second_pickup o4` in the route text; `summary-cancelled` | console_check, t_console (S2con.order-filter-select, S4con.*) |
| Stage-3 starting policy | stage-4 starting policy | no black-box assertion beyond acceptance on a quiet day, the §1.4/offline/cancel invariants and replay guards |
