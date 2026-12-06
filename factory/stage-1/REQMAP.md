# Stage 1 requirement map (Tester)

Tests live in `stage-1/checks/` (`run.sh <base-url> [id-prefix ...]`). A test id starts with the spec section (`R<section>.`).
Basis: E = explicit, I = implied by a RULING, A = assumption (never blocking).

| Clause | Basis | Test ids |
|---|---|---|
| §1.1–1.3 one order/one courier/dispatch names idle courier + undispatched order | E | R1.1-one-order-per-courier-no-double-dispatch, R8.dispatch-shape-and-effect, R1.scenario-*, R1.concurrency-50-in-flight, R10.concurrent-* |
| §1.1–1.3 dispatch guard with an adversarial policy (R1-7, R1-8) | E | R1.guard-bad-* (run via checks/guard/run-guard.sh; replay of every response in lib.replay) |
| §1.4 no idle courier with order past promised_by | E (R1-1 for `<=`) | R1.4-* (4 tests), R1.guard-hold-* (overdue guard alone), scenario driver checks on every response (strict `>`) |
| §1.5 split exactly once, sums to price | E | R9.split-formula, R9.split-exactly-once, monitor on every ledger entry |
| §2 restart: every response stays true | E | R2.restart-* (need `DISPATCH_RESTART_CMD`) |
| §2 limits: 1 s per request | E | every call asserted ≤1 s (10 s reset/import); latency under 50 concurrent in R1.concurrency-50-in-flight |
| §3 stale_time, clock only rises with 200/201, at ints ≥0 | E | R3.* |
| §3 map/travel, location limits | E | R3.location-limits, R6.ready-promised |
| §4 /health, 404/422 shapes, unknown fields, check order | E | R4.* |
| §4 reset 204/422/no-change, initial courier state | E | R4.reset-* |
| §5 401/403/404-for-other-customer matrix | E | R5.*, R4.check-order-* |
| §6 orders: shape, ready_at, promised_by, price bounds, 409 no_capacity, list/paging/filters | E | R6.* |
| §7 courier record, reports, refusal order wrong_order→wrong_state→not_ready | E | R7.* |
| §8 dispatch effect at request `at`, one response never names twice | E | R8.*, monitor |
| §9 split formula, ledger order/paging, value table, undelivered after 1800, summary | E (R1-4 for `after`) | R9.* |
| §10 key required (1–200), repeat, reuse 409, scoped to caller, before stale_time, after restart | E (R1-2, R1-3) | R10.*, R2.restart-state-survives |
| §11 export/import round trip, behaves as exporter, invalid 422 no change | E | R11.* |
| §12 starting policy / value vs base | not a requirement | measured by Optimizer/Evaluator; Tester only checks acceptance is plausible (scenario driver) |
