# Stage 1 evaluator leaderboard

Revision f9377e63cf0d64721367702aad787ba737b6eddf (A5). Candidate = optb as committed (selector POLICY="optb"); base = same revision with DISPATCH_POLICY=base.
Per day: score = max(0, (value - base) / (sum of day's order prices - base)); broken day = 0 (ruling R1-6). Held seeds only. Equal seeds per size.

| set | size (orders:couriers:restaurants) | seed | base value | cand value | score | broken | slowest cand (ms) | command |
|---|---|---|---|---|---|---|---|---|
| held | 1000:150:100 | 12 | 8782900 | 8782900 | 0.0000 | no | 17.6 | seeds via batch.sh REV held 12 1000:150:100 (BASE_REPEAT=1) |
| held | 1000:150:100 | 13 | 8568600 | 8568600 | 0.0000 | no | 18.7 | seeds via batch.sh REV held 13 1000:150:100 (BASE_REPEAT=1) |
| held | 200:10:20 | 12 | 1309956 | 1370008 | 0.1518 | no | 14.1 | seeds via batch.sh REV held 12 200:10:20 (BASE_REPEAT=1) |
| held | 200:10:20 | 13 | 1311699 | 1356294 | 0.1160 | no | 23.2 | seeds via batch.sh REV held 13 200:10:20 (BASE_REPEAT=1) |
| held | 3000:120:120 | 12 | 21055224 | 22296420 | 0.2770 | no | 21.1 | seeds via batch.sh REV held 12 3000:120:120 (BASE_REPEAT=1) |
| held | 3000:120:120 | 13 | 21688664 | 22877926 | 0.2653 | no | 20.7 | seeds via batch.sh REV held 13 3000:120:120 (BASE_REPEAT=1) |
| held | 5000:200:300 | 11 | 36821281 | 38674168 | 0.2736 | no | 22.9 | seeds via batch.sh REV held 11 5000:200:300 (BASE_REPEAT=1) |
| held | 5000:80:150 | 12 | 21293338 | 25676548 | 0.1996 | no | 76.3 | seeds via batch.sh REV held 12 5000:80:150 (BASE_REPEAT=1) |
| held | 5000:80:150 | 13 | 20972988 | 24646324 | 0.1642 | no | 26.7 | seeds via batch.sh REV held 13 5000:80:150 (BASE_REPEAT=1) |

## Bucket means (held)

| set | size | days | mean score | min | broken | slowest cand (ms) |
|---|---|---|---|---|---|---|
| held | 1000:150:100 | 2 | 0.0000 | 0.0000 | 0 | 18.7 |
| held | 200:10:20 | 2 | 0.1339 | 0.1160 | 0 | 23.2 |
| held | 3000:120:120 | 2 | 0.2711 | 0.2653 | 0 | 21.1 |
| held | 5000:200:300 | 1 | 0.2736 | 0.2736 | 0 | 22.9 |
| held | 5000:80:150 | 2 | 0.1819 | 0.1642 | 0 | 76.3 |

No room to improve (base value = sum of prices, so the score denominator is 0): size 1000:150:100 seeds 12,13 are listed above as 0.0000 but must be left out of means. Not included: out/6aec5cc4-A (predates A5; base broke 1 s under fsync stalls). Not included: out/DISCARDED-* (port 19300 contamination). Sealed seeds not run yet.

## Sealed seeds 21,22 at f9377e63 (complete, not partial)

| size | seed | base value | cand value | score | broken | slowest cand (ms) |
|---|---|---|---|---|---|---|
| 5000:200:300 | 21 | 37259745 | 38975010 | 0.2737 | no | 20.4 |
| 5000:200:300 | 22 | 36651076 | 38743069 | 0.2969 | no | 26.8 |
| 5000:80:150 | 21 | 20949617 | 25322746 | 0.1941 | no | 37.3 |
| 5000:80:150 | 22 | 21417327 | 25090787 | 0.1646 | no | 29.3 |
| 3000:120:120 | 21 | 21861776 | 23197609 | 0.2936 | no | 32.2 |
| 3000:120:120 | 22 | 21413081 | 22666480 | 0.2622 | no | 45.1 |
| 200:10:20 | 21 | 1246739 | 1280358 | 0.0645 | no | 39.1 |
| 200:10:20 | 22 | 1253070 | 1242207 | 0.0000 | no | 17.6 |
| 1000:150:100 | 21 | 8805600 | 8805600 | 0.0000 | no | 17.3 |
| 1000:150:100 | 22 | 8665300 | 8665300 | 0.0000 | no | 25.7 |

Sealed bucket means (sizes with headroom): 5000:200:300: 0.2853; 5000:80:150: 0.1793; 3000:120:120: 0.2779; 200:10:20: 0.0323. 1000:150:100 has no headroom (left out).
