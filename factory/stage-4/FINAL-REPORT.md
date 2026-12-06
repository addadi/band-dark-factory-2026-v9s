# FINAL REPORT — dispatch track, four stages (Lead)

All four stages accepted on the Auditor's VERDICT PASS. Score = max(0, (value − base)/(Σprices − base)) per day, base = the starting policy on the same day; 0 broken days in every row below.

| Stage | Accepted revision | Clock (budget 70) | What the Auditor ran | Shipped policy | Measured value vs the starting policy |
|---|---|---|---|---|---|
| 1 | 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9 | 60 min | shipped harness isolated (1 pass, 2 fails as expected); Tester suite 96/96 in container incl. kill -9; guard modes; probes 281/281; SIGKILL restart 20/20; sealed days; faults 20/21 | optb | container held means 0.134 / 0.271 / 0.182 / 0.274 (200:10, 3000:120, 5000:80, 5000:200); sealed 0.032 / 0.278 / 0.179 / 0.285; example day 36,821,281 → 38,674,168 |
| 2 | e6ef844fab08828c65a0c14b73d215bdbb22c31d | 55 min | harness isolated (1–2 pass, 3 fails as expected); suite 134/134 in container incl. kill -9; guard modes; probes; model 0 violations; SIGKILL 20/20; compat from accepted stage 1; console walk 0 blockers; faults 11/11 | optc | lab held mean 0.182 (n=15), sealed 0.082 (n=9); container full day seed 11 = 0 (optc 41,615,943 vs base 41,651,539) |
| 3 | cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 | 51 min | harness isolated (1–3 pass, 4 fails as expected); suite 168/168 in container incl. kill -9; 5 guard modes; model3 0 violations; compat from accepted stages 1–2; SIGKILL 20/20; sealed days; console walk 0 blockers; faults 16/17 (1 equivalent) | optd | container held seed 11: 0.183 / 0.099 / 0.097 / 0.007 / 0.097 (5000:200, 5000:80, 3000:120, 1000:150, 200:10); lab held 0.078, sealed 0.089 |
| 4 | b2bbce0c3c336ec021b0764e1be4ae82f7b2f6fc | 48 min | harness isolated (1–4 pass); suite 205/205 in container incl. kill -9; 9 guard modes; model4 + forced-overrun 0 violations; compat from accepted stages 1–3; probes4 53/53; SIGKILL 7/7; sealed days; console walk 0 blockers; faults 24/25 | optd | container held seed 11: 0.048 / 0.084 / 0.114 / 0.030 / 0.065 (mean 0.068), slowest 96.4 ms; lab held 0.088, sealed 0.100 |

Details per stage: factory/stage-N/SUMMARY.md, ACCEPTED.md, verdicts/, RULINGS.md (9 + 3 + 6 + 6 rulings).
