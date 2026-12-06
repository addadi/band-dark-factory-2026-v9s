# Stage 4 — requirement text silent or loose (Tester readings; nothing here is a blocking requirement)

1. After an undo the courier's `eta`/position: "it sets out for the stop at the undo's `at`, from where it was before the report" — the model leaves at the highest accepted `at` after the response (stage-3 R3-4), which equals the undo's `at` because an undo is never late. Same reading as the Builders; the day drivers pass on it.
2. Between a report and its undo the courier is treated as "reported, not yet left" (leave = highest accepted `at`); the spec does not describe `eta` in that window beyond stage 3. Tested only through the day drivers where the same model applies.
3. Offline courier's `route` reordering "may be reordered" is permitted, not required: the replay accepts any legal order for the offline courier in its own response only.
4. `as_of` for an order that went back to placed (offline/undo): dispatch intervals are [dispatch `at`, return `at`) — the spec says "everything else the undo changes, it changes at its own at"; offline likewise. Tested in S4sim (as_of reads at random times) and S4offline/S4undo.
5. Two-restaurant order, cancelled-order counting for invariant 4: a cancelled order does not count (spec); a two-restaurant order with one pickup reported cannot be cancelled and stays with an offline courier (spec text, S4two.cancel-and-offline-with-second-restaurant).
6. No `online` event exists: offline is for the rest of the day (spec); no test of coming back.
7. Silent on whether `cancel` of an unknown order id by an ops/courier token is 403 or 404: tested with the stage-1 §5/§4 rule (role check first -> 403 for non-customers; unknown or another customer's order -> 404).
