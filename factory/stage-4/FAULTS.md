# Stage 4 planted faults (Auditor)
Throwaway `git archive` copies outside version control of a8a0f6655159c68882693e24d74c4ee5d694d5cb (stage-4/app identical to the judged b2bbce0), one fault per guard rule / high-risk obligation (`audit/tools/faults4.json`, `plant.py`). Detectors: model4 (seeds 2,3, 14 couriers/300 orders), then the Tester's committed suite (`checks/run.sh`); the guard-rule faults also through `checks/guard/run-guard.sh` (every mode).

| id | fault | result | first failing |
|---|---|---|---|
| S4F01 | cancel allowed when dispatched | detected (model4) | cancel of dispatched order -> 200 |
| S4F02 | dispatch guard ignores `offline` | detected by guard mode offline only | S4guard.offline-never-dispatched |
| S4F03 | overdue guard ignores `offline` | detected (model4) | dispatch to offline courier |
| S4F04 | overdue guard picks the highest courier_id | **survived** (suite and every guard mode) | – |
| S4F05 | offline sends started orders back to placed | detected (model4) | courier record after offline |
| S4F06 | second offline accepted | detected (model4) | second offline -> 200 |
| S4F07 | late offline accepted | detected (model4) | late offline wrong code |
| S4F08 | undo keeps the ledger entry | detected (model4) | summary differs |
| S4F09 | undo does not lower delivered_count | detected (model4) | courier record |
| S4F10 | undo leaves pay on orders | detected (model4) | ledger |
| S4F11 | undo does not restore location | detected (model4) | courier record |
| S4F12 | undo keeps orders dispatched since | detected (model4) | courier record after undo |
| S4F13 | undo wrong_order never refused | detected (model4) | undo wrong order -> 200 |
| S4F14 | undo route may be reordered (must_start) | detected by guard mode mustart only | S4guard.mustart-after-undo |
| S4F15 | route accepts dropoff before the second pickup | detected by guard mode dropbefore only | S4guard.dropbefore-two-restaurant |
| S4F16 | dispatch of a non-placed order allowed | detected by guard modes notplaced and bad | S4guard.notplaced-never-dispatched |
| S4F17 | pay boards only from the first-restaurant pickup | detected (model4) | ledger |
| S4F18 | second restaurant share rounds up | detected (model4) | ledger |
| S4F19 | cancelled orders valued as undelivered | detected (model4) | summary differs |
| S4F20 | restaurant_total ignores the second share | detected (model4) | summary differs |
| S4F21 | offline courier leaves at its old leave time | detected (suite) | S4sim.everything-day |
| S4F22 | undo: courier sets out at its old leave time | detected (suite) | S4undo.pickup-taken-back, S4sim.undo-day |
| S4F23 | promised_by of a two-restaurant order from the first ready time | detected (model4) | order fields wrong |
| S4F24 | eta ignores the second restaurant's ready time | detected (model4) | eta mismatch |
| S4F25 | as_of keeps cancelled_at | detected (model4) | order as_of read |

Catch rate: 24 of 25. S4F04 (a planted overdue-guard choice of the highest instead of the lowest `courier_id`) survives: the lowest-id rule comes from the spec's starting policy, not from a requirement clause, and no check pins it. Sent to the Lead and the Tester as a possible behaviour to cover; not a blocker. F02, F14, F15 and F16 are held by the guard modes only (not by plain suite days), as designed.
