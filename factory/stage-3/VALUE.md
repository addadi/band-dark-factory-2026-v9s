# Stage 3 value (Optimizer)

Score per day (R1-6): `max(0, (value − base) / (Σ prices − base))`. A broken day scores 0. The stage score is the mean over days. The sizes are small 200/10/20, light 1000/150/100, typical 3000/120/120, tight 5000/80/150 and largest 5000/200/300. Seeds: tune 1,2; held 11,12,13; sealed 21,22.

## Reproduce (kickoff venv; lab, in-process, 5 workers)
```
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python
$PY factory/stage-3/optimizer/yard3.py stage-3 optd held      # base rows cached in /var/tmp/sx-optimizer/s3-base-held.jsonl
$PY factory/stage-3/optimizer/yard3.py stage-3 optd sealed
$PY factory/stage-3/optimizer/lab3.py stage-3 <policy> <seed> <orders> <couriers> <restaurants>
```
Over HTTP: `NOLATE=1 $PY factory/stage-3/optimizer/http_play3.py http://localhost:<port> <seed> 200 10 20`.

## Measurement control
- Late reports are the world's own random choice and the lab does not know it. The lab draws late reports from its own generator with the day's `late` share and its longest delay, so lab values with late reports are approximations, used for ranking only.
- With late reports off (`NOLATE=1` on both sides, day["late"] share 0), lab = HTTP exactly at 64bd5a6:

  | Policy | Day | HTTP value | Lab value |
  |---|---|---|---|
  | base | 200/10/20 seed 1 | 761052 | 761052 |
  | optd | 200/10/20 seed 1 | 688578 | 688578 |
  | optd | 200/10/20 seed 2 | 678862 | 678862 |

- Container truth is the Evaluator's leaderboard (factory/stage-3/evaluator/): base and candidate at the same revision.

## Item 0: the previous stage's shipped logic (optc) on stage-3 days
| Set | Mean | Days |
|---|---|---|
| tune | 0.0768 | n=10 |
| held | 0.0480 | n=15 |

It holds (> base), so the selector default would be optc; optd replaces it.

## Candidates (lab, R1-6 mean)
| Candidate | Family | tune | held | sealed | Slowest decision |
|---|---|---|---|---|---|
| base (O1) | stage-3 starting policy | 0 | 0 | 0 | 21.2 ms |
| optc | stage-2 ship: end-time congestion charge + exact re-sequencing | 0.0768 | 0.0480 | – | 36.5 ms |
| optc, MU=0 | re-sequencing only | 0.0424 | – | – | |
| **optd (shipped, frozen at cd6ea07)** | busy-time congestion charge + exact re-sequencing | **0.1279** | **0.0781** | **0.0894** | 49.1 ms |
| optd hybrid (29f26aec, after the 17:25 freeze; removed by R3-6, carried to stage 4) | as optd; uncongested → re-sequence only for strict value gain | 0.1300 | 0.0825 | 0.1030 (min 0.0219) | 51.6 ms |
| optd, MIN_GAIN=1 | re-sequence only on strict value gain | 0.1241 | – | – | |
| optd, MU=2 / MU=0.5 / B0=1000 / B0=3000 | charge settings | 0.0825 / 0.1113 / 0.1060 / 0.0769 | – | – | |

The optd idea: with scheduled orders, a plan's end time includes waiting for a far-off `ready_at`. optc charged that waiting as congestion, so it refused about 165 orders per light day that base accepts. optd charges only travel seconds.

Per size, held: small 0.0377, light 0.0000 (all three light days lose 50–135k on 300–550k of room), typical 0.1218, tight 0.0993, largest 0.1314.
Per size, sealed: small 0.0409, light 0.0159, typical 0.1248, tight 0.1179, largest 0.1476.

The light-day loss comes from re-sequencing; without it, optd equals base on those days. The strict-gain variant fixes light, but its tune mean is lower (0.1241), so it is not kept.

Per-day tables: optimizer/held-optd.txt, optimizer/sealed-optd.txt, optimizer/held-optc.txt, optimizer/base-rows.txt.

## Shipped candidate
optd as frozen at cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 (policy behaviour = fbb7cad6 = 5987d5e2; hybrid off). Rows: optimizer/held-optd.txt, optimizer/sealed-optd.txt.
The hybrid (29f26aec) came after the freeze and was restored away by R3-6 (f58e6b3). Its rows, optimizer/held-optd-hybrid.txt and optimizer/sealed-optd-hybrid.txt, are evidence for stage 4.

## Container (Evaluator, same revision, one day per call)
- 64bd5a6, held seed 11, 5000/200/300: base 24199851, optd 27750564, score 0.1831, 0 broken, slowest request 136.0 / 119.5 ms (af174b5).
- 64bd5a6, held seed 11, 5000/80/150: base 13440338, optd 16412344, score 0.0988, 0 broken, slowest 70.1 / 66.5 ms (be74b24).
- 64bd5a6, held seed 11, 3000/120/120: base 14582997, optd 15727869, score 0.0965, 0 broken, slowest 21.9 / 60.3 ms (5353e51).
- 64bd5a6, held seed 11, 1000/150/100: base 8113472, optd 8117864, score 0.0074; 200/10/20: base 862238, optd 950969, score 0.0966; 0 broken, slowest 46.8 / 16.2 and 20.3 / 15.0 ms (3f16423).
- Held seed 11 in the container, all five sizes: mean score 0.0965 (0.1831, 0.0988, 0.0965, 0.0074, 0.0966), 0 broken, slowest request 136.0 ms.

## Latency
The answer-time guard is 0.35 s, after which the service falls back to base. Slowest optd decision in the lab across all held and sealed days: 49.1 ms. optd.best_insertion and optb.best_insertion raise Overrun once the deadline has passed.
