# Stage 4 guard modes (Tester + Auditor list, one mode per guard rule; each offers an item that breaks ONLY that rule)

Run: `GUARD_SCRATCH=<dir> stage-4/checks/guard/run-guard.sh <worktree> <port>`; the test-only policy (guard/opt_tester_bad.py) is copied into a scratch copy of stage-4/app, never into the repo.
The policy counts the illegal items it offers in $GUARD_HITS; a mode that offers none fails ("policy was not exercised").

| Guard rule (stage-4 contract) | Mode | Illegal item offered (and nothing else wrong with it) | Check |
|---|---|---|---|
| dispatch: courier capacity (carried) | stuff | every pending order to one courier | R1.guard-stuff-capacity |
| dispatch: courier on shift (carried) | offshift | dispatch to a courier off shift at the request's at | S3guard.offshift-never-dispatched |
| dispatch: order must be `placed` (cancelled, dispatched, picked up, delivered) | notplaced | a dispatch of an order that is cancelled / already dispatched / delivered, to a courier with room, on shift, online | S4guard.notplaced-* |
| dispatch: courier not offline | offline | a dispatch of a placed order to an offline courier with room, on shift | S4guard.offline-* |
| route: first stop = the stop the courier is on its way to (carried) | otw | a legal permutation with a different first stop | R1.guard-otw-first-stop-kept |
| route: after an undo it starts with `must_start` | mustart | for a courier whose last report was undone: a legal permutation whose first stop is not the taken-back stop (the courier is NOT on its way by the stage-2 definition, so only must_start refuses it) | S4guard.mustart-* |
| route: dropoff after BOTH pickups of a two-restaurant order | dropbefore | a route that places the dropoff between the two pickups (first pickup < dropoff < second pickup) | S4guard.dropbefore-* |
| route: exact stop set / pickups before dropoff (carried) | bad | missing stops, dropoff before pickup, foreign orders, duplicates | R1.guard-bad-* |
| overdue: idle, on shift, not offline, lowest courier_id | hold | policy holds everything; with offline couriers and shifts the overdue guard must dispatch only to an idle on-shift online courier | S4guard.hold-offline-* |
| answer-time (0.35 s, then base) | (service switch DISPATCH_FORCE_OVERRUN=1, Auditor) | forced overrun | Auditor |
