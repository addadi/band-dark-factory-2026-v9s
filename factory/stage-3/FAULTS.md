# Stage 3 planted faults (Auditor)
Throwaway `git archive` copies outside version control, planted in lines changed in stage 3 (`audit/tools/plant.py`, faults in `audit/tools/faults3s.json`, `faults3t.json`). Detectors in order: model3 (seeds 2,3: 14 couriers/300 orders, traffic, shifts, scheduled, late reports, eta), then the Tester's committed suite `checks/run.sh`; shift-guard faults also through `checks/guard/run-guard.sh`. Revision planted: 8f35125cc1497d3699bafb131c0f913fad5d4e83 (F01–F14), cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 (F15–F17, the R3-5 change).

| id | fault | result | first failing |
|---|---|---|---|
| S3F01 | traffic rate lookup `bisect_left` (boundary rate) | detected (model3) | rate boundary mismatch |
| S3F02 | shift end inclusive (`<= end`) | detected (suite) | S3sim.everything-day |
| S3F03 | late report refused below the highest `at` | detected (model3) | report 409 stale_time where accepted |
| S3F04 | courier leaves at its own report `at` | detected (model3) | eta of ord-0000036 4147, model 4368 |
| S3F05 | late report decisions made at its own `at` | detected (model3) | eta of ord-0000036 4147, model 4368 |
| S3F06 | late picked_up below dispatched_at accepted | detected (suite) | R7.report-stale, S3late.accepted-below-highest-at |
| S3F07 | overdue guard ignores shift | detected (suite + guard hold) | S3guard.hold-shifts-overdue-guard |
| S3F08 | dispatch guard ignores shift | detected only by guard mode offshift (not by the plain suite) | S3guard.offshift-never-dispatched |
| S3F09 | eta not clamped to the highest `at` | detected (model3) | eta 2074, model 2077 |
| S3F10 | eta ignores the courier's `leave_at` | detected (model3) | eta 1888, model 1709 |
| S3F11 | `scheduled_for` ignored by ready_at | detected (model3) | order times wrong |
| S3F12 | as_of keeps eta | detected (suite) | S2sim.routes-day-* |
| S3F13 | last_report_at not recorded | detected (suite) | S3up.v3-roundtrip…, R3.stale-time-before-state |
| S3F14 | promised_by rate at placement | detected (model3) | order times wrong |
| S3F15 | picked_up stale check only for orders the courier holds (R3-5 reverted) | survived the suite at cd6ea07; **detected** by the Tester's check added at 074762d (stage-3/app identical to cd6ea07) | S3late.picked-up-below-dispatched-at-of-another-couriers-order |
| S3F16 | stale check `<=` dispatched_at | detected (suite) | S3sim.shifts-day, S2route.report-first-stop-and-refusals |
| S3F17 | stale check also for delivered | survived — equivalent: a delivered below dispatched_at is already below the courier's own pickup report | – |

Catch rate: 16 of 17 (F15 closed by 074762d, F17 equivalent). F08 is held by the guard mode only; F01 first line empty (model3 violation).
