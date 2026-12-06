# Console critique (one pass) — rendered with `stage-2/demo/screens.py` against `stage-2/demo/mock_server.py`, headless Chromium (`/usr/bin/chromium`), 390 / 820 / 1440 px

States rendered at each width: `1-locked`, `2-token-error`, `3-loading`, `4-ready`, `5-filtered-placed`, `6-focus`, `7-unreachable`, `8-empty` (file `<state>-<width>.png`).

## First pass found
1. 1440 px: the orders list ran 50 rows down the page, pushing the couriers off the first screen → at ≥1100 px each list now scrolls inside its panel (`max-height: calc(100vh − 330px)`).
2. 1440 px: "Couriers" and "Orders" lists started at different heights because of the filter control → both panel heads have a 56 px minimum height.
3. 390 px: every order row took three lines (id/badge, courier, meta) → two lines (id + badge, then courier + meta), about a third shorter.
4. Contrast checked against DESIGN.md tokens (all text pairs ≥ 4.5:1); touch targets (buttons, token field, select) are 44 px high; focus ring visible in `6-focus-*`.
5. Token error: nothing of the day remains (`2-token-error-*`), message says what to do.

6. Found by the Tester's browser check, fixed: route text must read `pickup o4 > dropoff o4` through `innerText` too (flex items made newlines) → the route is now inline flow; capacity pips were `<i>` elements, which a markup-injection check counts → plain `span`s. Regression test `stage-2/tests/a/test_console_browser.py`.

## Accepted, not changed
- A `>` separator can end a wrapped route line at 820 px (the exact text `pickup o4 > dropoff o4` is the diagram; breaking inside it would change the text).
- Screens use the mock day; the real day comes from `demo/seed.py`.
