# Stage 3 rulings

(stage-1 R1-1 … R1-9 and stage-2 R2-1 … R2-3 continue to apply)

R3-1 `as_of` with late reports — basis `explicit` (stage-2 "Reading the past": `dispatched_at`, `picked_up_at` and `delivered_at` are null "if what they record happened after `as_of`"): a read of the past uses the times the fields record (a late report's own `at`), not the time the report was accepted.
R3-2 Late reports, "the courier's previous accepted report" — basis `implied`: the courier's most recent accepted report of either event. A report whose `at` is at or above the highest accepted `at` is an ordinary report and raises it.
R3-3 `eta` — basis `explicit` (stage-3 "Delivery estimates", stage-1 §10): it appears in every order object the service returns (order responses, `GET /orders/{id}`, `GET /orders`), computed from the routes at the highest accepted `at` when the response is made; a repeat of a stored response returns the stored body unchanged.
R3-4 Late report response — basis `explicit`: its dispatches carry `dispatched_at` = the highest accepted `at`, and the courier leaves its stop at that time (its `leave_at` for `eta` and for the policy view).
