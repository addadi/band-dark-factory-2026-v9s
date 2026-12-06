# Stage 4 value (Optimizer)

Score per day (R1-6): `max(0, (value − base) / (Σ prices − base))`. A broken day scores 0. The stage score is the mean over days. Sizes are written orders/couriers/restaurants:

| Size | Orders/couriers/restaurants |
|---|---|
| small | 200/10/20 |
| light | 1000/150/100 |
| typical | 3000/120/120 |
| tight | 5000/80/150 |
| largest | 5000/200/300 |

Seeds: tune 1, 2; held 11, 12, 13; sealed 21, 22.

## Reproduce (kickoff venv; lab, in-process, 5 workers)
```
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python
$PY factory/stage-4/optimizer/yard4.py stage-4 optd held       # base rows cached in /var/tmp/sx-optimizer/s4-base-held.jsonl
$PY factory/stage-4/optimizer/yard4.py stage-4 optd sealed
$PY factory/stage-4/optimizer/lab4.py stage-4 <policy> <seed> <orders> <couriers> <restaurants>
```
Variants are set by environment variable, e.g. `OPTD_HYBRID=1`.

## Measurement control
The lab models:
- cancellations, at `cancel_at` and only while the order is placed;
- couriers going offline at `day["offline"]`: when idle, or else right after the courier's next stop report;
- two-restaurant orders;
- traffic, shifts and scheduled orders, as in stage 3.

Approximations:
- Late reports come from the lab's own random generator.
- Reports sent by mistake and then undone (`day["mistakes"]`, 2%) are not modelled.

With both switched off on both sides (`NOLATE=1`: day late share 0, mistakes share 0), lab = HTTP exactly at 0d1c196, on 200/10/20 seed 1:

| Policy | HTTP | Lab |
|---|---|---|
| base | 705605 | 705605 |
| optd | 689537 | 689537 |

## Candidates (lab, R1-6 mean)
| Candidate | tune | held (n=15) | sealed (n=10) | Slowest decision |
|---|---|---|---|---|
| base (O1, stage-4 starting policy) | 0 | 0 | 0 | 22.0 ms |
| optd, hybrid on (stage-3 carry-over, STRICT per request) | 0.0847 | 0.0814 | – | |
| **optd, hybrid off (shipped candidate, 2cbdb650)** | **0.0983** | **0.0882** (min 0) | **0.1000** (min 0) | 70.6 ms |

optd: the starting policy's insertion and acceptance, with two additions:
- a congestion charge of 1 agorot per busy second, applied when the mean busy backlog exceeds 2000 s;
- exact re-sequencing of the courier that took the order and of the reporting courier.

Offline and undo re-tries use the same charge.

The hybrid helped on stage-3 days (held +0.0044) but loses on stage-4 days on both tune and held, so it is off. The code stays, behind `OPTD_HYBRID=1`.

Mean score per size:

| Set | small | light | typical | tight | largest |
|---|---|---|---|---|---|
| held | 0.0566 | 0.0472 | 0.1297 | 0.0928 | 0.1149 |
| sealed | 0.0588 | 0.0558 | 0.1342 | 0.1089 | 0.1424 |

Only one day scores 0: light 11 (−8805 on a 933k room) in held, and light 21 in sealed.

Per-day tables:
- `optimizer/held4-optd-h0.txt`: optd, hybrid off
- `optimizer/held4-optd-h1.txt`: optd, hybrid on
- `optimizer/sealed4-optd.txt`
- `optimizer/base-rows.txt`

## Container (Evaluator, same revision, one day per call)
- 2cbdb650: base full11 broken on the first order (422 `second_restaurant_id`). B1–B3 were not in yet, so that pair cannot be scored (53e1840).
- 0d1c196 (policy = 2cbdb650), held seed 11, 5000/200/300: base 23485226, optd 24441828, score 0.0476, 0 broken, slowest request 52.7 / 96.4 ms (92c0ea5).
- 0d1c196, held seed 11, 5000/80/150: base 12122536, optd 14755224, score 0.0839, 0 broken, slowest 18.0 / 30.1 ms (7f79f75).
- 0d1c196, held seed 11, 3000/120/120: base 12518160, optd 14107727, score 0.1141, 0 broken, slowest 27.2 / 30.2 ms (33ab2fc; run after the 18:23 freeze).
- 0d1c196, held seed 11, 1000/150/100: base 7580788, optd 7614720, score 0.0302; 200/10/20: base 741124, optd 808936, score 0.0652; 0 broken, slowest 36.3 / 19.7 ms (1a8775a, after the freeze).
- Held seed 11 in the container, all five sizes: mean 0.0682 (0.0476, 0.0839, 0.1141, 0.0302, 0.0652), 0 broken, slowest request 96.4 ms.

## Known deviation (Builder A review of 2cbdb650, not changed before the freeze)
The stage-4 starting-policy text says a two-restaurant order is on board from its first pickup. base.step() counts it as 0.5 per pickup made, so a plan with capacity >= 2 holding a half-picked two-restaurant order can be judged feasible one stop earlier than that definition. The service's dispatch guard checks capacity on held orders, so no rule breaks. The fix (count 1 at the first pickup, state n = (count, half-picked set)) is in factory/FOLLOWUPS.md.

## Latency
The answer-time guard is 0.35 s, after which the service falls back to base. Slowest optd decision in the lab over held and sealed: 70.6 ms. base.best_insertion and optc.resequence raise base.Late, a TimeoutError, once the deadline has passed.
