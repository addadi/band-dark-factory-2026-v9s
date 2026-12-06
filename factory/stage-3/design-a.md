# Builder A design (stage 3) — what the contract leaves open

Slices: A1 `app/eta.py` (+ `history.py` eta null), A2 `app/compat.py`/`store.py` (v1 and v2 imports, export v3), A3 console shift column + real screens. Unit tests `stage-3/tests/a/`. Stage-2 files were copied forward; RUN.md now builds `dispatch-s3` from `stage-3` (no other stage-2 name or path remains in my files).

## eta (`app/eta.py`)
`etas(state, courier_ids=None) -> {order_id: eta}`: pure, reads `state.couriers[c]["location"|"leave_at"|"route"]`, `state.orders`, `state.restaurants`, `state.max_at` and the traffic table through Builder B's `traffic.travel`. Per courier: `t = leave_at`, `loc = location`; each stop: `t += travel(loc, stop_location, t)` (rate at the departure `t`), pickup: `t = max(t, ready_at)`, then `t = max(t, max_at)` (an unreported stop is made no earlier than the highest accepted `at`; every stop of a route is unreported); the courier leaves the stop at that `t`; a dropoff's `t` is the order's eta. Only orders in a route (held orders) get an eta; Builder B renders `eta: null` for the others. No state is written, no caching: a `GET /orders` page asks for the page's couriers only (≤ 200 × 4 orders).
`as_of` (history.py): `order_as_of` always sets `eta: null` (R3-3 and the spec: no eta in a read of the past).

## Upgrades (`app/compat.py`, `store.py`)
Import accepts `dispatch-export-v1` (stage 1), `-v2` (stage 2) and `-v3`; export writes v3 and so does the journal base. v1 → v2 conversion as in stage 2, then v2 → v3 adds what stage 3 added: no courier shift, default traffic table (20 s/block), no order scheduled (`scheduled_for` null), `last_report_at` null. Stored responses repeat byte-exact (no `eta`, `scheduled_for` or `shift` is added to them). Anything else, or a document that does not convert cleanly: 422, state unchanged. The v3 field names come from `factory/stage-3/design-b.md`.

## Console
`courier-{id}-shift` shows `start-end` (`3600-28800`) from `GET /couriers` `shift`, empty text for null (CSS `:empty::before` shows "all day"); a small shift label in the courier row on every width. Stage-2 states and formatting kept; real-service screens at 390/820/1440 are redone for the new column.
