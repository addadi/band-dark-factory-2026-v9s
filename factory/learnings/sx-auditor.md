# Auditor learnings
- S1: prepare probes/planter/final script from requirements alone before code exists; the simulator source is off-limits (black box) — do not open it.
- S1 slowed me: (a) heavy lock queue at the gate — start the gate script early (queued behind Evaluator/Tester runs; tell the Lead at once); (b) my own probe bugs (export compared after my stale call; snapshot shape) — run probes against a baseline before any plant so a probe bug is never read as a detection; (c) scenario timing hook missed because the simulator client is not http.client — time at a proxy next stage.
- S1 working rule proposed: planted faults on guards need a test-only policy; the Tester asserted the guard from final responses only until the replay rule (R1-8) — start a stage by asking for response-replay invariants (no courier named twice before delivery).
- Probes and tools in factory/stage-1/audit/tools are reusable for stage 2 (copy, extend, re-run earlier-stage states first: regression blocks).
- Commit identity: `addadi/sx-auditor@band.local` (handle without @).
