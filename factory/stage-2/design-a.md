# Builder A design (stage 2) — what the contract leaves open

Slices: A1 console (page, `GET /console`, `demo/`), A2 reading the past (`app/history.py`), A3 upgrades (`app/compat.py`, export v2), A4 console states/screens. Unit tests `stage-2/tests/a/`.

## Console (`app/console.html`, served by `server.py`, `GET /console`, no token, CSP `default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'`)
- Client-side rendering, DOM APIs with `textContent` only (ids come from the API). One `fetch` chain: `/summary` first (a 401/403 there is the token error and nothing else is requested), then `/couriers` and `/orders?limit=50[&status=…]` in parallel.
- `console-error` (hidden attribute otherwise) shows for an empty token, 401 and 403; the day section is emptied and hidden with it. A network/5xx failure is a different element (`console-status`) and keeps the last data, labelled stale.
- Before the first success the `summary`, `couriers` and `orders` containers have no children and the day section is `hidden`. `couriers`/`orders` hold only rows (empty-state text is a sibling), so child counts are the row counts.
- `console-refresh` = same load as `console-open` using the current token input and filter. Changing `orders-status` reloads only the orders and keeps the rest. Token is held in the input only, never stored.
- Testid texts are exact: plain decimal integers for the summary, `1/2` for load, `pickup o4 > dropoff o4` for routes (spans built without whitespace; dots/arrows are CSS pseudo-elements, so `textContent` is exact), empty courier text for an order without courier (placeholder via `:empty::before`).
- Design: `factory/stage-2/design/DESIGN.md`.

## Reading the past (`app/history.py`)
Pure functions over the public order/ledger data: `order_as_of(order, t)` nulls `dispatched_at/picked_up_at/delivered_at` that are `> t`, nulls `courier_id` when the order was not dispatched by `t`, status from the surviving fields; `placed_at > t` is 404 (`None`). `summary_as_of(state, t)`: `accepted` = orders with `placed_at <= t`; delivered/totals from ledger entries whose order has `delivered_at <= t`; `value` per §9 with delivered-by-t and the undelivered penalty when `t > promised_by + 1800`. `as_of` accepted as ASCII digits only, `0..max_at`, one value; checked after the path id (404 first) and after token/permission. Customers get it on their own orders too.

## Upgrades (`app/compat.py`, `dispatch-export-v2`)
Import detects `format`: v2 straight to `State.from_doc`; v1 converted to B's v2 doc shape (`factory/stage-2/design-b.md`): every courier capacity 1, `order_ids` = [order_id] unless idle, `route` = pickup+dropoff for `to_pickup`, dropoff for `to_dropoff`, pay 0 for the in-flight order (the remaining legs are paid by the v2 rule exactly as stage 1 paid `10 × blocks`), idempotency entries copied byte-for-byte (no `routes` added). Anything else, or a v1 document that does not convert cleanly: 422, nothing changed. Export always writes v2; the journal base is v2.
