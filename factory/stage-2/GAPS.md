# Stage 2 gaps and readings (Tester)

Stage-1 readings (factory/stage-1/GAPS.md, RULINGS R1-1…R1-9) continue. New:
1. `GET /couriers` "in courier_id order": string comparison character by character (stage-1 §6 rule for ids), so c1, c10, c11, c2. Not numeric.
2. "On its way": a courier with a non-empty route at the start of a response that is not its own report must keep route[0]; a courier that received its first route in the same response is free (the state is taken before the response). Checked by lib.replay.
3. `as_of` value: an order placed by `as_of` that is undelivered at `as_of` counts −floor(price/2) only when `as_of > promised_by + 1800`; delivered by `as_of` uses its delivered_at lateness. Orders placed after `as_of` do not count.
4. as_of on an order: customer may read their own order with `as_of`; other customer's is 404 before the `as_of` check.
5. Stage-1 export imports: "repeated exactly" = same status and same parsed JSON body (the stage-1 response has no `routes`, and none is added).
6. Multi-order grouping depends on the starting policy (stage-2 policy §"A starting policy"); checks that need a courier holding 2+ orders Skip if the policy does not group them. Routes are validated whatever the policy does (replay).
7. Console: first 50 orders of `GET /orders` with the chosen status; order of courier rows = `GET /couriers`. Unspecified: layout, labels, token persistence across a page reload — not tested. Responsive (375 px) is asserted only as "no horizontal overflow and controls inside the viewport".
8. Chromium: Playwright from the kickoff venv; PLAYWRIGHT_BROWSERS_PATH=/home/guy/.cache/ms-playwright does not exist on this machine, so console_check.py falls back to /usr/bin/chromium (--no-sandbox).
