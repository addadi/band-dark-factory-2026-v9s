# Builder B design notes — stage 1 (B1–B4: validate.py, domain.py, money.py)

What the contract leaves open, and how I close it. Decisions are mine unless a ruling (R1-x) says otherwise.

## Modules
- `app/validate.py` — pure input checking, returns normalised copies; raises `ApiError(422, "validation_failed")`. Also `idempotency_key(value)` (1..200 chars) for the server's body step.
- `app/money.py` — `split(price, restaurant_loc, dropoff)`, `order_value(price, late)`, `undelivered_value(price)`, `travel()`. No state.
- `app/domain.py` — `ApiError`, `State`. Imports `validate` lazily (validate imports `ApiError` from domain).
- Unit tests: `stage-1/tests/test_validate.py`, `test_money.py`, `test_domain.py` (stdlib `unittest`; run `python3.12 -m unittest discover -s tests -t .` from `stage-1/`).

## Data model
- `restaurants {rid: {x,y,prep_seconds}}`, `couriers {cid: {courier_id, token, status, location, order_id, delivered_count, dispatched_at}}`, `customers {cid: token}`, `ops_token`.
- `orders {oid: public order dict}` plus `order_ids` (insertion list). Order ids are `ord-%07d` from `next_seq`, so insertion order == (`placed_at`, `order_id`) order (at never decreases, ids are zero-padded) and `after` is a list index lookup. A reset restarts `next_seq` at 1.
- `pending {oid: order}` (status `placed`), `queues {cid: [oid]}` (non-empty only; the policy's decision replaces the whole map), `ledger [entries]` with `ledger_idx {oid: i}`, `max_at`.
- Every mutation mutates the live state only after every refusal point has passed, records the touched orders/couriers, and returns a delta of full final records; `apply_delta` is the single re-application path (replay and import use it). Response bodies are fresh copies, never aliases of state.

## Order in which a request is handled (domain part; server does token → permission → path → body → key before)
1. `stale_time` (`at < max_at`), 2. state checks (report: `wrong_order` → `wrong_state` → `not_ready`), 3. place order: policy decides, `accept:false` → `409 no_capacity`, nothing changes; report: apply the event, then decide. 4. dispatch guard, 5. overdue guard (`promised_by <= at`), 6. `max_at = at`, delta built.
- Refusals (`stale_time`, `wrong_order`, `wrong_state`, `not_ready`, `no_capacity`) never change state, never raise `max_at`.
- Policy call: `deadline` is an absolute `time.monotonic()` value (now + 0.35 s). `Overrun`, any other exception, a late return or `DISPATCH_FORCE_OVERRUN=1` → `base.decide` on the same view/event. Base is called directly with no deadline.
- A decision's `queues` is a full replacement; entries naming non-pending/unknown orders or duplicates are dropped. `dispatches` run in order through the guard (courier idle now, order pending, none twice).

## Rules tables
- Report table (state × event × order id × ready) → unit test over every cell.
- Validation table (field × wrong type / missing / extra / out of range) → one test per cell.
- Courier `location` changes only at reports (`picked_up` → restaurant, `delivered` → drop-off).
- `value` (summary) = sum over delivered ledger-order values + `-floor(price/2)` for each accepted undelivered order with `max_at > promised_by + 1800`.
- Export doc: `to_doc()` holds everything incl. tokens; `from_doc` checks structure, types, ranges, references and status/courier consistency, raising `ValueError` otherwise.
