# Stage 1 gaps and readings (Tester)

Where the text is silent nothing is tested; readings used by tests:
1. §10 "same body" = same parsed JSON (RULINGS R1-2) — test R10.key-body-equality-parsed.
2. §10 missing/invalid key is checked in the body step, after token/permission/path ids and before stale_time (R1-3) — R10.key-check-order.
3. §10 different path, same caller, same key: no permitted caller has two paths, so untestable; not tested.
4. §10 whether a 422 first response is stored: silent; not tested (only 409 refusals are: R10.repeat-of-refusal).
5. §4 token uniqueness across roles (courier vs customer token equal): silent; not tested. Duplicate id/token within one list is tested as 422.
6. Reset with empty lists, prep_seconds range: silent; not tested.
7. §6 which orders get `no_capacity`: the service's own decision; tests only check that a 409 is shaped right and creates nothing, and that orders on an empty day with idle couriers are accepted (R6.order-shape-201 etc.) — assumption: an order for a far-off but reachable location on an otherwise empty day is accepted by the starting policy.
8. §1.4 with `promised_by <= at` (R1-1): tests assert dispatch at `at == promised_by` for ticks (R1.4-overdue-at-promised-by-exactly) only when the order was not dispatched sooner.
9. §2 restart tests need the harness's container; run.sh takes `DISPATCH_RESTART_CMD` (a command that `kill -9`s/`docker kill`s and restarts the service and returns when it is started).
