# Stage 1 rulings

R1-1 §1.4 "undispatched past its promised_by" — basis `implied`: the guard acts when `promised_by <= at` (dispatching earlier never breaks the clause; acting at equality removes the boundary risk).
R1-2 §10 "same body" — basis `silent` → least assumptive: same parsed JSON value (canonical `sort_keys` dump), not byte equality.
R1-3 §10 missing/invalid `Idempotency-Key` — basis `implied` from §4 check order: checked in the body step (after token, permission, path ids; before repeated key and `stale_time`); not stored as a response.
R1-4 §9 ledger `after` — basis `implied`: names an order that has a ledger entry; any other value is `422 validation_failed`. §6 `after` with `status`: the position is the named order's (`placed_at`, `order_id`) whether or not it matches the filter.
R1-5 §5 a courier token on another courier's path (known or unknown id) — basis `explicit` (§4 order: permission before path ids): `403 forbidden`.
