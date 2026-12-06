# TASK stage 4 (Lead) — complete handoff, committed because the room send command was refused

Stage 3 was accepted at cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 (17:46:28). stage-1/, stage-2/ and stage-3/ are final: no commit touches them.

## The task (the human's message; spec file names and paths left out)
Build the `dispatch` track stage by stage in /var/tmp/band-v9s/result (branch main). stage-4/ is a complete service with its own Dockerfile, RUN.md and source; factory/ holds evidence; mandates/ stays untouched; nothing else. No nested .git, submodules or symlinks; the build may fetch third-party dependencies, never the band's own code. Commit as your seat in small steps; never amend, rebase or squash. Only part of the stage's checks ship; build to the spec, never read shipped test sources. Shipped checks: `cd /home/guy/src/tlv-buildathon-2026 && .venv/bin/python -m harness run --track dispatch --repo /var/tmp/band-v9s/result --stage 4 --out /var/tmp/band-v9s/checks/<new-name>` (--out must not exist; suites 1–4 must pass; stage 4 has no overshoot suite); the final check adds `--mode isolated` (no network, 2 vCPU, 3 GiB). Simulator, black box only: `make_day(seed, stage=4, orders=, couriers=)`, `World(day, Http(url), stage=4).play()` (kickoff .venv). Docker: images started with -e PORT=<port>. Headless Chromium: PLAYWRIGHT_BROWSERS_PATH=/home/guy/.cache/ms-playwright. Measure limits in the container RUN.md builds. One heavy check at a time (the lock). Judged days score 0 on a rule break, a response over 1 s, or state that differs from the simulator; day score = max(0, (value − base)/(Σprices − base)).

## Plan, rules, rulings
factory/stage-4/PLAN.md (contract, owners, slices, guards, budget), RETRO.md, RULINGS.md R4-1…R4-3, at 839081472ca0c9ae7edaf62697450cd68d3cd8ee. Clock started 17:47:19; candidate named by 18:27; freeze at 18:42; accept by 18:57.
Working rules: (1) freeze means freeze — after the freeze NOTE no commit to stage-4/ and no heavy run except to answer a FIX or the Auditor's VERIFY; a post-freeze defect goes to the Lead first; (2) rule table first, partner review within 10 minutes of each READY with one check cited; (3) one guard mode per guard rule, listed in the Tester's first batch. Carried: same-revision container pairs, profile before assigning, one candidate from T+40.

## Assignments
- Tester: first batch by 17:57 — cancellations, offline, undo, two-restaurant orders (stops, status, money, ledger), summary/`as_of`, eta with two pickups, compat from exports written by the accepted stage-1, stage-2 and stage-3 services, console (cancelled option, second_pickup, summary-cancelled), replay invariants, and the guard-mode list (placed-only, offline, must_start after undo, dropoff after both pickups, overdue on-shift-not-offline). Slice verdicts to the owner, copying the Lead and the Auditor.
- Builder B: design-b.md with the v4 document first, then B1 → B2 → B3. Reviews Builder A.
- Builder A: A1 cancel route + `as_of` + eta, A2 compatibility slice, A3 console + real screens. Reviews Builder B and the Optimizer.
- Optimizer: O1 stage-4 starting policy (≤ 250 ms) by 18:07; candidate = optd + hybrid with per-request STRICT; name one by 18:27; O-ship by 18:42. Yardstick: stage-4 days.
- Evaluator: batch driver for stage=4 now; base and the current candidate at current main, same revision, full volume first, the moment the first runnable build lands; record `uptime` with each row; stop at the freeze NOTE.
- Auditor: audit plan, model4, compat4 (accepted stage-1/2/3 exports), planted faults (one per guard rule) and console walk, prepared now.

## Requirement text
Below, verbatim: stage 4 (current), then stages 3, 2 and 1, which it extends. FINAL part is stage 1.

---- part 1/4: STAGE 4 (current) ----
# Dispatch — Stage 4: cancellations, couriers going offline, undone reports and two-restaurant orders

The requirements of stages 1 to 3 continue to apply, with the changes below. Numbered section
references such as §6 and §9 refer to `stage-1.md`.

A day no longer goes to plan. Customers cancel, couriers stop working in the middle of a
route, couriers' apps take back reports sent by mistake, and an order may come from two
restaurants.

## Cancellations

```
POST /orders/{order_id}/cancel        customer
{"at": 3700}
```

The request needs an `Idempotency-Key` and follows §10. Another customer's order is
`404 not_found`.

- While the order is `placed`: it becomes `cancelled`, with `cancelled_at = at`. The response
  is `200 {"order": {...}, "dispatches": [...], "routes": [...]}`.
- In any other status: `409 too_late`, changing nothing.

`cancelled` is a fifth order status. The order object gains `cancelled_at`, `null` unless
cancelled, and in a read of the past (`as_of`, stage 2) also when the order was cancelled
after `as_of`. A cancelled order is never dispatched, has value 0 even if it had already been
counted as lost, and does not count for invariant 4. `GET /orders` accepts
`status=cancelled`. `GET /summary` gains `cancelled`, the number of cancelled orders; `accepted`
still counts them. As of a time, `cancelled` counts the orders cancelled by then, and an order
cancelled later is valued as it stood then.

## Couriers going offline

A courier's app may report that the courier has stopped taking work:

```
POST /couriers/{courier_id}/reports
{"event": "offline", "at": 20400}
```

An `offline` report has no `order_id`; one with an `order_id` is `422 validation_failed`. It
is never late: an `at` lower than the highest accepted `at` is `409 stale_time`. The
app sends it only when the courier is idle, or right after the courier has reported a stop
and before it leaves for the next one.

- The courier is offline for the rest of the day. The courier record gains `offline`, a
  boolean. A second `offline` report is `409 wrong_state`.
- Every order the courier holds and has picked nothing up for goes back to `placed`: its
  `courier_id` and `dispatched_at` are `null` again and its stops leave the courier's route.
  It may be dispatched again, to another courier.
- The courier keeps the other orders it holds and finishes its route.
- No dispatch names an offline courier, and invariant 4 does not count one.

The response is `200 {"courier": {...}, "dispatches": [...], "routes": [...]}`, as for any
report. The offline courier has not left yet, so its remaining stops may be reordered in it.

Invariant 1 of §1 becomes: an order is dispatched to at most one courier at a time. A
dispatch names an order that is `placed`.

## Undoing a report

A courier's app may take back the courier's last report of a stop when it was sent by
mistake, before the courier had made the stop:

```
POST /couriers/{courier_id}/reports
{"event": "undo", "order_id": "...", "at": 20460}
```

`order_id` names the order of the report taken back. Like `offline`, an `undo` is never late:
an `at` lower than the highest accepted `at` is `409 stale_time`. Refusals, each changing
nothing, in this order: the courier's last accepted report is not `picked_up`,
`second_picked_up` or `delivered`, which includes a courier with no report and one whose last
report was `offline` or `undo`, `409 wrong_state`; `order_id` is not that report's order,
`409 wrong_order`.

An undo puts back what the report it takes back changed:

- The stop is the first stop of the courier's route again. The order's `picked_up_at`,
  `second_picked_up_at` or `delivered_at` is `null` again, with the status that follows. A
  delivered order is held by the courier again, in its place in `order_ids`; its ledger entry
  is removed, the courier's `delivered_count` goes back down and the order is valued as one
  not delivered.
- The `pay` the report added to the orders on board (stage 2, "Shared travel") is taken off
  again.
- The courier is located where it was before that report.
- Every order dispatched to the courier in the response to that report or since goes back
  to `placed`, as when a courier goes offline.

The courier is on its way to the stop again: it sets out for it at the undo's `at`, from where
it was before the report, and a new route for it must start with that stop. In a read of the
past (`as_of`), the stop was never made; everything else the undo changes, it changes at its
own `at`.

The response is `200 {"courier": {...}, "dispatches": [...], "routes": [...]}`.

## Two-restaurant orders

`POST /orders` may carry `"second_restaurant_id"`: part of the order comes from a second
restaurant. It must name a known restaurant other than `restaurant_id`; anything else is
`422 validation_failed`.

The order object gains three fields, all `null` for an order from one restaurant:
`second_restaurant_id`, `second_ready_at` and `second_picked_up_at`. In a read of the past,
`second_picked_up_at` is `null` if the second pickup was made after `as_of`.

- `second_ready_at = placed_at + prep_seconds` of the second restaurant, or `scheduled_for`
  for a scheduled order. The earliest `scheduled_for` allowed still follows from the first
  restaurant's `prep_seconds` alone.
- With `ready = max(ready_at, second_ready_at)`:

  ```
  promised_by = ready + travel_seconds(restaurant, second restaurant, ready)
                      + travel_seconds(second restaurant, dropoff, ready) + 900
  ```

**Stops.** The order needs three stops: `pickup`, at the first restaurant; `second_pickup`,
at the second; and `dropoff`. The two pickups may come in either order; the dropoff comes
after both. A dispatch adds them to the end of the route as pickup, second pickup, dropoff.

**Reports.** `picked_up` reports the first restaurant's stop, needs `at ≥ ready_at` and sets
`picked_up_at`, whether or not the other pickup has been made. A new
event, `second_picked_up`, reports the second restaurant's stop, needs `at ≥ second_ready_at`
and sets `second_picked_up_at`. The courier is then located at that restaurant. The
refusals of stage 2 apply to both. At either pickup the courier app waits for that
restaurant's ready time, and so does a courier in `eta` (stage 3). A late
`second_picked_up` follows the stage-3 rules for a late `picked_up`.

**Status.** The order is `picked_up` once both pickups are reported. Until then it stays
`dispatched`. A courier's `status` is `to_pickup` when its first stop is either kind of
pickup. An order with one pickup reported has been picked up for the purposes of a
cancellation and of a courier going offline: it cannot be cancelled, and the courier keeps
it.

**Money.** The order is on board from its first pickup, either one, until it is delivered;
`pay` is its share of the legs travelled in that time (stage 2).

```
restaurants       = floor(price × 70 / 100)
second_restaurant = floor(restaurants / 2)
restaurant        = restaurants − second_restaurant
courier           = min(600 + pay, price − restaurants)
platform          = price − restaurants − courier
```

A ledger entry gains `second_restaurant_id` and `second_restaurant`, `null` and 0 for an
order from one restaurant. `restaurant_total` in the summary sums both restaurants' parts.

## Upgrades

`POST /_test/import` also accepts a document exported by the service of any earlier stage. No
order in it is cancelled or has a second restaurant, and no courier is offline. A response
completed before the export is repeated exactly as it was.

## Console

- `orders-status` has a sixth option, `cancelled`.
- A second pickup appears in `courier-{courier_id}-route` as `second_pickup o4`.
- `summary-cancelled` shows the summary's `cancelled`.

## A starting policy

The stage-3 policy, with these changes:

> An order from two restaurants is tried with its two pickups next to each other, in either
> order.
>
> A cancelled order leaves the plan it was in.
>
> When a courier goes offline, its plan keeps only the orders it still holds. Each order
> that left it is tried in the other couriers' plans as a newly placed order is, earliest
> `promised_by` first, and stays unplanned where a newly placed order would be refused.
>
> An offline courier's plan takes no new order.
>
> After an undo, the courier's plan starts with the stop taken back and loses the orders that
> went back to `placed`. Each of those is tried in every plan as a newly placed order is,
> earliest `promised_by` first, and stays unplanned where a newly placed order would be
> refused.
>
> An order that is undispatched past its `promised_by` is dispatched to an idle courier who
> is on shift and not offline, if there is one: the lowest `courier_id`.

---- part 2/4: STAGE 3 ----
# Dispatch — Stage 3: traffic, shifts, scheduled orders and delivery estimates

The requirements of stages 1 and 2 continue to apply, with the changes below. Numbered
section references such as §3 and §6 refer to `stage-1.md`.

Three things that were constant now vary: how long a block takes to travel, when a courier
works, and when an order has to be ready. And every order on its way carries an estimate of
when it will be delivered.

## Traffic

The reset body may carry `"traffic"`: how many seconds one block takes, by time of day.

```json
"traffic": [{"from": 0, "seconds_per_block": 20},
            {"from": 14400, "seconds_per_block": 32},
            {"from": 21600, "seconds_per_block": 20}]
```

The table has at least one entry, the first entry has `from` 0, `from` rises strictly from
entry to entry, and
`seconds_per_block` is an integer from 5 to 120. Without `traffic`, a block takes 20 seconds
all day.

The rate at a time `t` is the `seconds_per_block` of the last entry whose `from` is at most
`t`. The travel time of §3 becomes

```
travel_seconds(a, b, t) = rate(t) × (|a.x − b.x| + |a.y − b.y|)
```

where `t` is the moment the courier leaves `a`. The whole trip takes the rate in force when
it starts.

An order's promise uses the rate at its `ready_at`:

```
promised_by = ready_at + travel_seconds(restaurant, dropoff, ready_at) + 900
```

The courier's share of §9 still counts blocks, not seconds.

## Shifts

A courier in the reset body may carry `"shift": {"start": 3600, "end": 28800}`, integers with
`0 ≤ start < end`. A courier without it is on shift all day. The courier record gains `shift`,
`null` for a courier without one.

A courier is **on shift** at `at` when `start ≤ at < end`.

- A dispatch names a courier who is on shift at the request's `at`.
- A courier keeps the orders it holds when its shift ends, and finishes its route.
- Invariant 4 of §1 counts only couriers who are on shift: no response leaves a courier who
  is on shift idle while an accepted order is undispatched past its `promised_by`.

## Scheduled orders

`POST /orders` may carry `"scheduled_for"`, an integer: the customer wants the food made for
that time. It must be at least `at + prep_seconds` of the restaurant; an earlier value is
`422 validation_failed`.

For a scheduled order `ready_at = scheduled_for`. Its `promised_by` follows from `ready_at` as
for any order. The order object gains `scheduled_for`, `null` for an order that is not
scheduled.

A scheduled order is accepted or refused when it is placed, like any other.

## Late reports

Sometimes a courier's app has no signal when the courier makes a stop. The courier waits at
the stop, and the app sends the report when the signal returns, with the `at` at which the
stop was made. That `at` may be lower than the highest accepted `at`.

- Such a report is not refused with `stale_time` unless its `at` is lower than the `at` of
  the courier's previous accepted report, or, for `picked_up`, lower than the order's
  `dispatched_at`. Both are checked where §4 orders the `stale_time` check.
- It takes effect at its own `at`: `picked_up_at` or `delivered_at` is the report's `at`, and
  the courier is located at the stop. `picked_up` still needs `at ≥ ready_at`.
- The order's value (§9) follows from its `delivered_at`, even if the order had already been
  counted as undelivered past `promised_by + 1800`.
- The report does not lower the highest accepted `at`. The ledger keeps the order in which
  `delivered` reports were accepted.
- Dispatches in its response are made at the highest accepted `at`: that is their
  `dispatched_at`. The courier leaves its stop then.

## Delivery estimates

The order object gains `eta`: when the order will be delivered if every courier makes the
stops of its route in turn, as the courier apps do, and every trip takes exactly its
`travel_seconds`. It is worked out from the routes as they stand at the highest accepted
`at`:

- A courier leaves for the first stop of its route when and where it set out for it: at the
  time the dispatches of the response that sent it there were made, from its location then.
- It reaches a stop `travel_seconds(from, stop, t)` after leaving at `t`. At a pickup it
  waits until the order's `ready_at` if it is early. It leaves for the next stop as soon as
  it has made one.
- A stop the courier has not reported is made no earlier than the highest accepted `at`.
- An order's `eta` is the time its courier makes its dropoff.

`eta` is `null` for an order that is not `dispatched` or `picked_up`, and in a read of the
past (`as_of`, stage 2).

## Upgrades

`POST /_test/import` also accepts a document exported by the service of any earlier stage. No
order in it is scheduled, no courier has a shift, and a block takes 20 seconds all day. A
response completed before the export is repeated exactly as it was.

## Console

`courier-{courier_id}-shift` shows the courier's shift as `3600-28800`, and is empty for a
courier without one.

## A starting policy

The stage-2 policy, with three changes:

> Travel times in a plan use the rate in force when the courier would leave. A courier whose
> last report was late leaves its stop no earlier than the highest accepted `at` then.
>
> A courier's plan starts no earlier than its shift does, and a plan is impossible if the
> courier would leave for an order's pickup at or after the end of its shift.
>
> An order is not dispatched earlier than 1,800 seconds before its `ready_at`. A courier with
> room is dispatched the planned orders that are within that time, in plan order, passing over
> those that are not.

---- part 3/4: STAGE 2 ----
# Dispatch — Stage 2: routes, reading the past and the console

The stage-1 requirements continue to apply, with the changes below. Numbered section
references such as §7 and §9 refer to `stage-1.md`.

This stage has three parts. A courier may now hold several orders at once and visit their
restaurants and customers in an order the service chooses. The operations team can read an
order and the summary as they stood earlier in the day. And it gets a console in the
browser.

## Capacity

A courier in the reset body may carry `"capacity"`, an integer from 1 to 4. A courier without
it has capacity 1.

A courier **holds** an order from the moment it is dispatched to it until it is delivered.
Invariants 2 and 3 of §1 become:

2. A courier holds at most `capacity` orders at a time.
3. A dispatch names a courier who holds fewer orders than its capacity and an accepted order
   that has not been dispatched.

A courier is `idle` when it holds no order. Invariant 4 is unchanged.

## Routes

A courier's **route** is the ordered list of the stops it still has to make. A stop is
`{"order_id": "...", "action": "pickup"}` or `{"order_id": "...", "action": "dropoff"}`.
The route always holds exactly the stops its held orders still need: a pickup and a dropoff
for an order not yet picked up, a dropoff for one that is. An order's pickup comes before its
dropoff.

A dispatch adds the order's pickup and dropoff to the end of the courier's route. One
response may name a courier in several dispatches; it still never names an order twice.

Every `200` or `201` response to placing an order, a courier report or a tick carries, beside
`dispatches`, a `routes` array. It may be empty. Each item replaces one courier's route:

```json
{"dispatches": [{"courier_id": "c1", "order_id": "o7"}],
 "routes": [{"courier_id": "c1", "stops": [
   {"order_id": "o4", "action": "pickup"}, {"order_id": "o7", "action": "pickup"},
   {"order_id": "o7", "action": "dropoff"}, {"order_id": "o4", "action": "dropoff"}]}]}
```

A route in a response is applied after that response's dispatches. It names a courier at most
once per response and must be a valid route for the orders the courier then holds.

**A courier on its way keeps its next stop.** A courier is on its way from the moment a
response leaves it with a route until it reports the route's first stop. While it is on its
way, a new route for it must start with that same stop. The response to a courier's own report
may reorder all of that courier's remaining stops: it has not left yet.

### What the courier apps do

This replaces the last paragraph of §7.

- An idle courier stays where it is. When a response gives it a route, it leaves at that
  response's `at` for the first stop.
- It reaches a stop `travel_seconds` after leaving for it. At a pickup it waits until the
  order's `ready_at` if it is early. Then it reports the stop: `picked_up` or `delivered`.
- After the response to that report it leaves at once, at the report's `at`, for the first
  stop of the route it now has. With an empty route it is idle.

### Reports

A report is allowed when the stop it reports is the first stop of the courier's route:
`picked_up` for a pickup, `delivered` for a dropoff. `picked_up` still needs `at ≥ ready_at`.
The stop then leaves the route.

Refusals, each changing nothing, in this order: the courier does not hold the order, which
includes an unknown id, `409 wrong_order`; the stop the event reports is not the first stop of
the courier's route, `409 wrong_state`; `picked_up` before `ready_at`, `409 not_ready`.

A successful report returns `200 {"courier": {...}, "dispatches": [...], "routes": [...]}`,
the courier shown as that response's dispatches and routes leave it.

### The courier record

```json
{"courier_id": "c1", "status": "to_pickup", "location": {"x": 3, "y": 40},
 "order_id": "o4", "delivered_count": 4, "capacity": 2, "order_ids": ["o4", "o7"],
 "route": [{"order_id": "o4", "action": "pickup"}, {"order_id": "o7", "action": "pickup"},
           {"order_id": "o7", "action": "dropoff"}, {"order_id": "o4", "action": "dropoff"}]}
```

- `order_ids` are the orders the courier holds, in the order they were dispatched to it;
  those dispatched in one response, in the order of its `dispatches`.
- `route` is the courier's current route.
- `status` is `idle` with an empty route, `to_pickup` when the first stop is a pickup and
  `to_dropoff` when it is a dropoff. `order_id` is the first stop's order, or `null`.

`GET /couriers` (ops) returns `{"couriers": [...]}`: every courier's record, in `courier_id`
order.

## Shared travel

A courier carrying several orders is paid once for its travel, and the orders share it. This
replaces `10 × blocks` in the courier's part of §9:

```
courier = min(600 + pay, price − restaurant)
```

`pay` is the order's share of the legs it travelled. A leg is the courier's trip from one
stop to the next. Its `blocks` are `|a.x − b.x| + |a.y − b.y|` between the two stops, and
the `n` orders on board when the courier leaves each get `floor(10 × blocks / n)` agorot of
it. An order is on board from the stop where it is picked up until the stop where it is
delivered. A trip with no order on board pays nothing.

## Reading the past

`GET /orders/{order_id}` and `GET /summary` accept an `as_of` query parameter: a time of the
day, an integer from 0 to the highest accepted `at`. Anything else is
`422 validation_failed`, checked after the order id in the path.

With `as_of` the response shows the day as it stood at that time: everything that happened at
or before `as_of`, in the order it happened, and nothing that happened later.

- An order placed after `as_of` is `404 not_found`.
- In an order, `dispatched_at`, `picked_up_at` and `delivered_at` are `null` if what they
  record happened after `as_of`, and so is the `courier_id` of an order not dispatched to a
  courier at that time. `status` is the status those fields give.
- The summary's `at` is `as_of`. `accepted` counts the orders placed by then, `delivered` and
  the three totals the orders delivered by then, and `value` (§9) is worked out as of
  `as_of`: an order counts as delivered if it was delivered by then, and as undelivered past
  its promise if `as_of` is past its `promised_by + 1800` and it was not.

## Upgrades

`POST /_test/import` also accepts a document exported by the stage-1 service. Every courier
in it has capacity 1, and the day continues from where the export left it. A response
completed before the export is repeated exactly as it was.

## Console

`GET /console` serves a page for the operations team. It is served by the service itself and
loads nothing from any other host. Server-side and client-side rendering are both permitted.

The page must expose the `data-testid` attributes below. Additional elements are permitted
and the visual design is the team's choice.

| `data-testid` | Element |
|---|---|
| `console-token` | Text input for the ops token |
| `console-open` | Button. Reads the day with the token in `console-token` and shows it |
| `console-refresh` | Button. Reads the day again, keeping the token and the order filter |
| `console-error` | Visible, with a message, when the token is not the ops token. No part of the day is shown with it. Absent or hidden otherwise |
| `summary-at`, `summary-accepted`, `summary-delivered`, `summary-value` | The four fields of `GET /summary`, each as a plain decimal integer |
| `couriers` | Container. Its children are the courier rows, in `courier_id` order |
| `courier-{courier_id}` | One courier's row |
| `courier-{courier_id}-status` | The courier's `status` |
| `courier-{courier_id}-load` | Orders held and capacity, as `1/2` |
| `courier-{courier_id}-route` | The route: each stop as `pickup o4` or `dropoff o4`, joined by ` > `. Empty for an idle courier |
| `orders-status` | `select` with five options, whose values are the empty string (every order) and the four order statuses. Choosing one shows the matching orders |
| `orders` | Container. Its children are the order rows: the first 50 orders of `GET /orders` with the chosen status, in that order |
| `order-{order_id}` | One order's row |
| `order-{order_id}-status` | The order's `status` |
| `order-{order_id}-courier` | The order's `courier_id`, empty when it has none |

Before `console-open` succeeds the page shows no summary, courier or order.

## A starting policy

The policy of §12, with a courier's queue replaced by a plan of stops:

> Keep a plan for each courier: the stops of its route, followed by a pickup and a dropoff
> for every order planned for it and not yet dispatched. A plan's value is the sum of what
> its orders are worth when the courier makes the stops in turn. A plan is impossible if the
> courier would have more orders on board than its capacity at any point, if it would leave
> for an order's pickup after the order's `promised_by`, or if an order would arrive more
> than 1,800 seconds late.
>
> When an order is placed, try its pickup and its dropoff at every pair of positions in every
> courier's plan, leaving the next stop of a courier on its way where it is. Put the order
> where a plan's value rises most; on a tie, the lowest `courier_id`, then the earliest
> pickup position, then the earliest dropoff position. If no place raises a plan's value
> by at least three quarters of the order's `price`, refuse the order.
>
> Whenever a request is handled, each courier with room is dispatched the planned orders
> whose pickups come first in its plan, and its route becomes the plan's stops for the orders
> it holds.

---- part 4/4 FINAL: STAGE 1 ----
# Dispatch — Stage 1: one order per courier

This stage defines the initial service and its API.

Work from the requirements in this document. Source code, API documentation and schemas from
existing products in this domain must not be used.

## 1. Scope

Dispatch is the backend of a food-delivery platform. Customers order from restaurants,
couriers carry the orders, and the service decides which courier carries which order. Only
the HTTP API is required.

The service does not run the world. Customer, restaurant and courier apps call it: they place
orders, report what couriers have done, and act on the dispatches the service returns. Which
order goes to which courier, and when, is the service's decision.

The following apply to all operations, including concurrent requests and retries:

1. An order is dispatched to at most one courier, once.
2. A courier carries at most one order at a time.
3. A dispatch names a courier who is idle and an accepted order that has not been dispatched.
4. No response leaves a courier idle while an accepted order is undispatched past its
   `promised_by`.
5. A delivered order's price is split exactly once between restaurant, courier and platform,
   and the three parts sum to the price.

All times are exact integer seconds and all money is an exact integer count of agorot.
Menus, payments, ratings, tips and customer support are out of scope. Restaurants, couriers
and customers all exist before they can be referenced.

## 2. Delivery and deployment

Deliver an HTTP service, a `Dockerfile` and a `RUN.md` with a command that builds and
starts the service without manual setup. Language, framework and storage are unrestricted.

The submitted `Dockerfile` is built, the resulting image is started with `-e PORT=<port>`
and a port mapping, and only its HTTP behaviour is exercised. Runtime networking has no
outbound access.

### Resource limits

| Limit | Value |
|---|---|
| CPU | 2 vCPU |
| Memory | 3 GiB |
| Start to first healthy response | 60 s |
| Concurrent requests | up to 50 in flight |
| Data volume | up to 300 restaurants, 200 couriers and 5,000 orders in a day |
| Per-request timeout | 1 s (10 s for `POST /_test/reset` and `POST /_test/import`) |
| Outbound network | available during `docker build`, **none at run time** |
| Disk | kept across a restart of the container |

State survives a restart of the container, including one that gives the process no chance to
shut down: every response the service has sent stays true after it.

## 3. Time and the map

**Time.** A day starts at second 0. Every request that changes state carries `at`, an integer
number of seconds since the day started, 0 or more. The service takes the time from `at` and never from
its own clock. A request whose `at` is lower than the highest `at` the service has accepted
is refused with `409 stale_time`, changing nothing. The highest accepted `at` rises only with a
`200` or `201` response.

**Map.** A location is `{"x": int, "y": int}` with both in `0..399`. The travel time between
two locations is

```
travel_seconds(a, b) = 20 × (|a.x − b.x| + |a.y − b.y|)
```

A courier travels straight to its task and takes exactly that long.

## 4. Runtime contract

- `GET /health` returns `200` once the service is ready.
- Errors are `{"error": {"code": "<code>", "message": "<text>"}}` with the status given in
  this document. A malformed body, a missing field, a wrong type or a value out of range is
  `422 validation_failed`, and so is an unknown `restaurant_id` in a body. A request body,
  or an object inside it, with a field that is not named for it is `422 validation_failed`. An unknown id in a
  path is `404 not_found`.
- A request is checked in this order, and the first failure is the response: the token, what
  the caller may do, the ids in the path, the body, a repeated key (§10), `stale_time` (§3),
  then the state the request needs.
- `POST /_test/reset` replaces all state with the body below and returns `204`. An invalid
  body is `422 validation_failed` and changes nothing.

```json
{
  "restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600}],
  "couriers":    [{"courier_id": "c1", "location": {"x": 3, "y": 40}, "token": "..."}],
  "customers":   [{"customer_id": "u1", "token": "..."}],
  "ops_token": "..."
}
```

Ids and tokens are unique non-empty strings. After a reset the highest accepted `at` is 0,
every courier is `idle` at its seeded location, and there are no orders.

## 5. Callers

Every endpoint except `/health` and the `/_test/` endpoints requires
`Authorization: Bearer <token>`. A missing or unknown token is `401 unauthenticated`. A token
that is known but not allowed to make the call is `403 forbidden`.

| Caller | May |
|---|---|
| customer | place orders; read their own orders |
| courier | send their own reports; read their own courier record |
| ops | send ticks; read every order, courier, the summary and the ledger |

Another customer's order is `404 not_found` to a customer, not `403`.

## 6. Orders

```
POST /orders          customer
{"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 3605}
```

`price` is an integer from 1,000 to 100,000. The service either accepts or refuses.

**Accepted:** `201` with the order and any dispatches (§8):

```json
{
  "order": {
    "order_id": "...", "customer_id": "u1", "restaurant_id": "r1",
    "dropoff": {"x": 30, "y": 18}, "price": 8400,
    "status": "placed", "placed_at": 3605, "ready_at": 4205, "promised_by": 5625,
    "courier_id": null, "dispatched_at": null, "picked_up_at": null, "delivered_at": null
  },
  "dispatches": []
}
```

- `ready_at = placed_at + prep_seconds` of the restaurant.
- `promised_by = ready_at + travel_seconds(restaurant, dropoff) + 900`.
- `status` is `placed`, `dispatched`, `picked_up` or `delivered`. If this response dispatches
  the order itself, the order in it already shows `dispatched`.

**Refused:** `409 no_capacity`. Nothing is created. The service may refuse any order it
judges it cannot deliver; the decision is its own.

`GET /orders/{order_id}` returns the order object. `GET /orders` (ops) returns
`{"orders": [...], "has_more": bool}` in `placed_at` order, then `order_id`, with optional
`status`, `limit` (1 to 200, default 50) and `after` (an `order_id`) query parameters.
An unknown `status`, a `limit` outside its range or an `after` that is not a known order is
`422 validation_failed`. Wherever ids give an order, they compare as strings, character by
character.

## 7. Couriers

A courier is `idle`, `to_pickup` or `to_dropoff`.

```
GET /couriers/{courier_id}
{"courier_id": "c1", "status": "to_pickup", "location": {"x": 3, "y": 40},
 "order_id": "...", "delivered_count": 4}
```

`location` is where the courier was at its last report, or its seeded location.
`order_id` is `null` when idle.

A courier's app reports what the courier has done:

```
POST /couriers/{courier_id}/reports
{"event": "picked_up", "order_id": "...", "at": 4300}
```

| `event` | Allowed when | Effect |
|---|---|---|
| `picked_up` | the courier is `to_pickup` for this order and `at ≥ ready_at` | order `picked_up`, `picked_up_at = at`; courier `to_dropoff`, located at the restaurant |
| `delivered` | the courier is `to_dropoff` for this order | order `delivered`, `delivered_at = at`; courier `idle`, located at the drop-off; `delivered_count` rises by one; the price is split (§9) |

Refusals, each changing nothing, in this order: `order_id` is not this courier's current
order, which includes an unknown id and a courier with no order, `409 wrong_order`; the
courier is not in the state the event needs, `409 wrong_state`; `picked_up` before
`ready_at`, `409 not_ready`.

A successful report returns `200 {"courier": {...}, "dispatches": [...]}`. The courier is
shown as that response's own dispatches leave it.

What the courier apps do with a dispatch: the courier leaves its location at the dispatch's
`at`, reaches the restaurant `travel_seconds` later, waits there until `ready_at` if it is
early, reports `picked_up`, travels to the drop-off and reports `delivered`. An idle courier
stays where it is.

## 8. Dispatches

A dispatch gives one order to one courier: `{"courier_id": "c1", "order_id": "..."}`.

The service issues dispatches only in the `dispatches` array of a `201` or `200` response to
one of three requests: placing an order, a courier report, and a tick.

```
POST /ticks           ops
{"at": 3660}
→ 200 {"dispatches": [...]}
```

Ticks arrive every 60 seconds of the day. They are the service's chance to act when nothing
else is happening. A tick is valid at any `at`.

A dispatch takes effect at the request's `at`: the order becomes `dispatched` with
`courier_id` and `dispatched_at = at`, and the courier becomes `to_pickup` with that
`order_id`. A courier who reports `delivered` is idle from that moment and may be dispatched
in the same response. One response never names a courier or an order twice.

## 9. Money and the day's value

When an order is delivered its price is split:

```
restaurant = floor(price × 70 / 100)
courier    = min(600 + 10 × blocks, price − restaurant)
platform   = price − restaurant − courier
```

where `blocks = |restaurant.x − dropoff.x| + |restaurant.y − dropoff.y|`.

`GET /ledger` (ops) returns `{"entries": [...], "has_more": bool}`, one entry per delivered
order, in the order the `delivered` reports were accepted, with the same `limit` and `after`
(an `order_id`) parameters:

```json
{"order_id": "...", "courier_id": "c1", "restaurant_id": "r1",
 "price": 8400, "restaurant": 5880, "courier": 860, "platform": 1660}
```

An order's **value** depends on when it arrives. With `late = delivered_at − promised_by`:

| Outcome | Value |
|---|---|
| delivered, `late ≤ 0` | `price` |
| delivered, `0 < late ≤ 1800` | `floor(price × (1800 − late) / 1800)` |
| delivered, `late > 1800` | `−floor(price / 2)` |
| accepted and still undelivered when the latest `at` is past `promised_by + 1800` | `−floor(price / 2)` |
| refused | 0 |

An undelivered order's value does not change if it is delivered after that point.

`GET /summary` (ops) returns the day so far, as of the highest accepted `at`:

```json
{"at": 86400, "accepted": 2950, "delivered": 2901, "value": 21877340,
 "restaurant_total": 17012880, "courier_total": 2466350, "platform_total": 4824770}
```

`value` is the sum of the values above over accepted orders that have one. The three totals
are sums over the ledger.

## 10. Retries

`POST /orders`, `POST /couriers/{id}/reports` and `POST /ticks` require an `Idempotency-Key`
header of 1 to 200 characters; a missing or invalid one is `422 validation_failed`.

Keys are scoped to the caller. Repeating a request with the same key and the same body
returns the first response again, status and body, and changes nothing: no second order, no
second dispatch, no second ledger entry. That includes a first response that was a refusal.
The same key with a different body or on a different path is `409 idempotency_key_reuse`. A repeat is recognised
before the `stale_time` check, so a retry of an earlier request still returns its response.

A repeat is recognised after a restart of the container (§2).

## 11. State transfer

`GET /_test/export` returns a JSON document from which `POST /_test/import` restores the
service: the restaurants, couriers, customers and tokens of the reset, every order and ledger
entry, the highest accepted `at`, and the completed responses of §10. A successful import
returns `204`. After an import, the service behaves as the exporting one would have. The
format of the document is the service's own. An import of a document the service did not
produce is `422 validation_failed` and changes nothing.

## 12. A starting policy

The following policy satisfies this document. It is a starting point, not a requirement.

> Keep a queue of orders for each courier. A courier's queue has a value: starting from when
> and where the courier will next be free, the courier carries the queued orders in turn,
> and each is worth what §9 gives for the time it would arrive. A queue is impossible if
> any order in it would be dispatched after its `promised_by` or arrive more than 1,800
> seconds late.
>
> When an order is placed, try it at every position of every courier's queue and put it
> where a queue's value rises most; on a tie, the lowest `courier_id`, then the earliest
> position. If no position raises a queue's value by at least three quarters of the
> order's `price`, refuse the order.
>
> Whenever a request is handled, each idle courier with a queue is dispatched the first
> order in it.

How well a day went is its `value` (§9). A service that dispatches better than this policy
ends the same day with a higher one.
