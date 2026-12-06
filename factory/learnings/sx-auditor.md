# Auditor learnings
- S1: prepare probes/planter/final script from requirements alone before code exists; the simulator source is off-limits (black box) — do not open it.
- S1 slowed me: (a) heavy lock queue at the gate — start the gate script early (queued behind Evaluator/Tester runs; tell the Lead at once); (b) my own probe bugs (export compared after my stale call; snapshot shape) — run probes against a baseline before any plant so a probe bug is never read as a detection; (c) scenario timing hook missed because the simulator client is not http.client — time at a proxy next stage.
- S1 working rule proposed: planted faults on guards need a test-only policy; the Tester asserted the guard from final responses only until the replay rule (R1-8) — start a stage by asking for response-replay invariants (no courier named twice before delivery).
- Probes and tools in factory/stage-1/audit/tools are reusable for stage 2 (copy, extend, re-run earlier-stage states first: regression blocks).
- Commit identity: `addadi/sx-auditor@band.local` (handle without @).
- S2 slowed me: (a) turn ended at 16:05 and I resumed at 16:29 — the replay model and compat were ready, so light runs after slices landed took minutes; keep polling `git log` at every checkpoint; (b) my own scratch leaked a service on port 19504 (Tester's run-guard.sh started by my gate) and broke a later guard run — use a fresh port per run, stop only exact PIDs I started; (c) Playwright path in the brief did not exist: use CHROMIUM=/usr/bin/chromium with --no-sandbox.
- S2 worked: replay model (independent courier-app world, replays every response) is the strongest tool; planted faults on guards need test-only adversarial policies and replay assertions; H02 only fell once a guard mode isolated the single rule.
- Stage 3 plan: copy audit/tools, re-run stage-1 probes2 + stage-2 model + console walk on every stage (regression blocks).

## Stage 3
- Slowed me: the VERIFY revision moved after the freeze (R3-5/R3-6) while my gate ran on the first one — read RULINGS and `git log <rev>..HEAD -- stage-N` before starting the gate, and run the gate on the revision the latest ruling names.
- Port leaks from my own earlier natives broke the guard run again (19504/19508/19509); my own parallel guard run raced the gate's guard on the same port and scratch dir. Rule: the gate script starts by killing its own recorded pids, and no manual run uses a gate port while the gate runs.
- My model bug (max_at advanced on a 409 order) cost ~15 min; models must advance state only on accepted responses.
- Probes of earlier stages need a v-next shape pass at the start of each stage (not at the gate).
- Add per-request timing to scenario.py; plant faults on the changed lines first (R3-5 change survived the suite).

## Stage 4 (prep)
- Prepared before any build existed: model4 with feature flags and an `M4_V3=1` regression mode that runs the same model against the accepted stage-3 service (0 violations on seeds 1–2, so the base replay is sound before the new rules are tested), compat4 with three accepted sources, probes4, snap4, console walk 4, gate split into a native part (no lock, runs beside) and a container part (lock) so the 15-minute verdict is reachable.
- Open interpretation risks to watch when the build lands: as_of of orders that went back to placed (offline/undo) is excluded from the model's per-order as_of checks (spec silent for offline); leave time after offline = the offline response's `at`.
