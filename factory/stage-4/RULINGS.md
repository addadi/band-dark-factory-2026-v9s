# Stage 4 rulings

(stage-1 R1-1 … R1-9, stage-2 R2-1 … R2-3 and stage-3 R3-1 … R3-6 continue to apply)

R4-1 Refusal order for `offline` and `undo` — basis `implied` (§4 orders validation, then `stale_time`, then the state the request needs; the spec's "Undoing a report" lists its refusals "in this order"): `offline`: unknown courier `404`, `order_id` present `422 validation_failed`, `at` below the highest accepted `at` `409 stale_time`, already offline `409 wrong_state`. `undo`: `404`, missing `order_id` `422`, `409 stale_time`, then `409 wrong_state`, then `409 wrong_order`.
R4-2 "The courier's last accepted report" (undo) — basis `explicit` + `implied`: a courier's own accepted reports never go down in `at` (stage-3 Late reports, R3-2), so it is the report the service accepted most recently for that courier; an `offline` or an `undo` is a report, so after either one an `undo` is `409 wrong_state`.
R4-3 Orders that go back to `placed` (offline, undo) — basis `explicit`: only orders held by that courier; `courier_id` and `dispatched_at` become null and their stops leave its route. With an undo, these are the orders dispatched to that courier in the response to the taken-back report or after it; with offline, every order it holds that has no pickup reported (an order with either pickup reported stays with it).
