# Dispatch console — design

## Brief
- **Audience:** the operations team watching a live delivery day, often on a laptop beside other tools, sometimes on a phone while away from the desk.
- **Primary job:** at a glance, which couriers hold what and where they are headed next, which orders are stuck unassigned, and whether the day's numbers move.
- **Required states:** locked (no token yet, nothing of the day shown), loading, ready with data, empty courier list, empty order list (also under a filter), token error (nothing of the day shown), service unreachable (last data kept, marked stale).
- **Constraints:** one self-contained page served by the service, no outside host (no web fonts, no CDN), exact `data-testid` texts (plain integers, `1/2`, `pickup o4 > dropoff o4`), keyboard-only operable, readable at 390 / 820 / 1440 px.

## Three directions
1. **Control room.** Near-black glass panels, cyan/violet glow, large gradient KPI numbers. Rejected: it is the default look of generated dashboards and says nothing about routes; low-contrast small text hurts at a glance.
2. **Order tickets.** Warm paper, one card per order like a kitchen ticket, couriers as a side list. Rejected: orders are the long list (50 rows) and tickets waste the width; couriers' routes — the new thing this stage — would be secondary.
3. **Route lines (chosen).** Light paper board with ink type, a courier per row drawn as a transit line: each stop is a dot on the line — filled for a pickup, ring for a dropoff — in the order the courier will make them. Chosen because the stage's new information is the route and the load, and a line of dots reads in one glance; it also keeps the exact required text (`pickup o4 > dropoff o4`) as the thing drawn, not a duplicate of it.

## Anchor
The **route line**: the `courier-{id}-route` text *is* the diagram — every stop is a span with a CSS dot (● pickup in amber, ○ dropoff in teal) and each ` > ` separator is a small muted arrow. Next to the load text `1/2` sit capacity pips (filled = held), drawn by CSS from `data-held` / `data-cap`.

## Tokens
| Token | Value | Use |
|---|---|---|
| `--paper` | `#f6f5f1` | page |
| `--card` | `#ffffff` | rows, panels |
| `--ink` | `#16202a` | text (14.6:1 on paper) |
| `--muted` | `#566170` | secondary text (5.6:1 on paper, 6.2:1 on card) |
| `--line` | `#d9d6cd` | hairlines |
| `--pickup` | `#9a4a06` | pickup dot/text (6.1:1 on card) |
| `--dropoff` | `#0a6259` | dropoff dot/text (7.0:1 on card) |
| `--idle` | `#566170` | idle badge |
| `--danger` / `--danger-bg` | `#9b1c23` / `#fbecec` | token error (7.4:1) |
| `--focus` | `#1a56c4` | 3 px focus ring, offset 2 px |
| radius | 6 px (rows), 999 px (badges) | |
| spacing | 4, 8, 12, 16, 24, 32 px | |
| type | UI: `"Avenir Next","Segoe UI","Helvetica Neue",Arial,sans-serif`; ids and numbers: `ui-monospace,"SF Mono","Cascadia Mono",Menlo,Consolas,monospace`, tabular figures | |
| sizes | 13 (meta) / 15 (body) / 22 (summary numbers) / 20 (title) | |

## Components
- **Bar:** brand mark (a two-dot line), title, token form: label, input (password, no autofill), **Open**, **Refresh**. Buttons 44 px tall; primary = ink fill, secondary = outlined.
- **Day strip:** four stat cells (At, Accepted, Delivered, Value) — label above, mono number below; At also shows `h:mm:ss`, Value also shows shekel text; the testid element holds only the plain integer.
- **Courier row:** id (mono), status badge (`idle` grey, `to_pickup` amber, `to_dropoff` teal), load `1/2` + pips, route line below (wraps).
- **Order row:** id, status badge (`placed` outlined, `dispatched` amber, `picked_up` teal, `delivered` ink), courier id (placeholder `—` via CSS when empty), price and promised-by as meta.
- **Notices:** `console-error` (role=alert, danger colours, icon-free text), `console-status` (role=status), empty-state lines (siblings of the containers, so container children stay rows only).

## Responsive
- ≥1100 px: two columns, couriers left (wider), orders right, each scrolls independently.
- 600–1099 px: single column, day strip as 4 cells in one row, couriers then orders.
- <600 px: day strip 2×2, rows become stacked blocks: id + badge on the first line, route below, controls full-width; touch targets ≥ 44 px.

## States
Locked: bar only plus a one-line hint. Loading: status text "Reading the day…", `aria-busy` on the day section, buttons disabled. Ready: all sections. Empty: sentence in place of the list ("No couriers in this day." / "No orders match this filter."). Token error: red panel under the bar, day section hidden and emptied. Unreachable: amber status line "Could not reach the service. Showing data from hh:mm:ss.", data kept.

## Accessibility
Real `<label>` for the token and filter, form submit on Enter, visible 3 px focus ring on every control, text/background pairs ≥ 4.5:1 (table above), status never by colour alone (the status word is always printed), `role="alert"` for the token error, `aria-live="polite"` for status, no motion except a 150 ms colour transition (disabled under `prefers-reduced-motion`).

## Evidence
Screens at 390, 820 and 1440 px for each state: `factory/stage-2/design/*.png` (rendered in headless Chromium against `demo/`), one critique/revision pass noted in `CRITIQUE.md`.
