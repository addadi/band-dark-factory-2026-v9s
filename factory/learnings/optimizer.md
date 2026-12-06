# Optimizer learnings

## Stage 1
- The world is deterministic given the policy: an in-process lab (own §7/§8 world model, days from
  make_day, policy called directly) reproduces the simulator's value exactly (base small 1/2, optb small 11
  over HTTP = lab). Lab days run in 2–25 s vs minutes over HTTP: tune in the lab, control over HTTP.
- Where value is lost under §12: refusals at demand peaks (two peaks ≈ 1.6× courier capacity), then late
  deliveries. Price is uncorrelated with ride length, so courier-seconds are the scarce resource.
- §12's acceptance threshold (3/4 price) is a local optimum for its own family (0, 0.5, 0.9, 1.0 all lose).
  Rebalancing queued orders onto idle couriers and late dispatch gave ≈ +0.001 at 168 ms max: dropped.
- Winner: charge 1 agorot per courier-second an insertion adds, only when mean fleet backlog > 1500 s.
  Parameter landscape is bumpy with 2 seeds/size: always confirm on the held-out set (3 seeds/size).
- zsh does not word-split `$v`: `set -- $v` silently gave empty env vars and a no-op run. Use explicit env.
- `git commit -- <paths>` fails for untracked files: `git add <paths>` first (index is shared; path-limited).
- The machine runs at load ≈ 18/22 while all seats work: HTTP timing under that load is not the
  container measurement; the Evaluator's locked run is.
