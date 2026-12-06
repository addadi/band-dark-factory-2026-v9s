# Stage 1 value (Optimizer)

Score per day (RULINGS R1-6): `max(0, (value − base_value) / (Σ prices − base_value))`; mean over days.
Days with no room (base already = Σ prices: every `light` day) are left out of the mean, kept for breakage.

## Reproduce
```
# in-process lab (world model from §7/§8, days from make_day; black box)
cd /var/tmp/sx-optimizer && /home/guy/src/tlv-buildathon-2026/.venv/bin/python \
  /var/tmp/band-v9s/result/factory/stage-1/optimizer/yard.py /var/tmp/band-v9s/result/stage-1 <policy> <tune|held|sealed>
# over HTTP against a running service
/home/guy/src/tlv-buildathon-2026/.venv/bin/python factory/stage-1/optimizer/http_play.py <url> <seed> <orders> <couriers> <restaurants>
```
Sizes (orders, couriers, restaurants): small (200,10,20), light (1000,150,100), typical (3000,120,120),
tight (5000,80,150), largest (5000,200,300). Seeds: tune 1,2; held 11,12,13; sealed 21,22.

## Measurement control
Base over HTTP (service at f0e91f4b7936c57b3c6c9ab3083b3c6e42e5ef89, POLICY=base), small seed 1 measured twice:
value 1161590 both times (refused 46, 154 delivered); small seed 2: 1257161. Lab gives the identical values
(1161590, 1257161), so the lab reproduces the simulator exactly.

## Baseline (starting policy §12, `base`) — lab
| size | seed | value | Σ prices | refused | late |
|---|---|---|---|---|---|
| small | 1 | 1161590 | 1648900 | 46 | 49 |
| small | 2 | 1257161 | 1711400 | 51 | 37 |
| light | 1 | 8602500 | 8602500 | 0 | 0 |
| light | 2 | 8804100 | 8804100 | 0 | 0 |
| typical | 1 | 21549283 | 25818800 | 419 | 840 |
| typical | 2 | 22128065 | 26360800 | 408 | 824 |
| tight | 1 | 20941084 | 43748000 | 2474 | 1183 |
| tight | 2 | 20461790 | 43709300 | 2486 | 1258 |
| largest | 1 | 37150499 | 43767700 | 648 | 1320 |
| largest | 2 | 37065403 | 43791200 | 635 | 1427 |
| held small 11/12/13 | | 1239520 / 1309956 / 1311699 | 1781000 / 1705500 / 1696000 | | |
| held typical 11/12/13 | | 21788848 / 21055224 / 21688664 | 26443800 / 25535400 / 26172100 | | |
| held tight 11/12/13 | | 20918181 / 21293338 / 20972988 | 43512600 / 43257400 / 43350100 | | |
| held largest 11/12/13 | | 36821281 / 36796197 / 36344496 | 43593000 / 43331000 / 43305600 | | |

Broken scenarios: none. Slowest decision (lab, in-process): 7.7 ms (largest). HTTP: small day 1348 calls in 13.7–21.5 s.

Where base loses value (typical seed 1, 4.27 M lost): 419 refusals ≈ 3.6 M (orders arrive in two peaks,
587/h vs ≈360/h courier capacity), 840 late deliveries ≈ 0.67 M. Price is uncorrelated with ride length
(r = 0.02), so at peaks short orders earn more per courier-second.

## Candidates (tune set, mean clipped score, n=8)
| candidate | principle | tune | held (n=12) |
|---|---|---|---|
| opta thresh 0 / 0.5 / 0.9 / 1.0 | §12 insertion, other acceptance threshold | −0.76 / −0.20 / −0.01 / −0.16 (unclipped) | — |
| opta steal+hold | insertion + idle couriers take queued orders + late dispatch | 0.0012 (max 168 ms) | — |
| optb MU=2 B0=1800 (47128e57) | opportunity cost of courier time when fleet backlog > 1800 s | 0.0999 | 0.1109 (min 0); sealed 0.1083 |
| optb MU=1 B0=1800 | same, lower charge | 0.1513 | — |
| optb MU=0.5 B0=1800 | same | 0.1242 | — |
| optb MU=4 B0=1800 | same | 0.0133 | — |
| optb MU=1 B0=1200 | same | 0.1465 | — |
| optb MU=1.5 B0=1500 | same | 0.1615 | — |
| optb MU=1.2, ramp 1000–2000 s | charge rises linearly with backlog | 0.1734 | 0.1814 (min 0.073) |
| **optb MU=1 B0=1500 (shipped default, 6aec5cc4)** | step charge 1 agorot/s when backlog > 1500 s | **0.1912** | **0.2231 (min 0.116)**; sealed **0.1937** (n=8, min 0) |
| optb THRESH 0.65 / 0.85 | acceptance threshold | 0.1614 / 0.1359 | — |
| optb MU 0.75 / B0 1650 | neighbourhood | 0.1588 / 0.1840 | — |
| optb place by gain, accept by net | placement rule | 0.1926 (noise vs 0.1912; not kept) | — |
| optb MU=2 B0=900 | same, triggers earlier | 0.0352 | — |
| optb MU=2 B0=3000 | same, never triggers | 0.0000 | — |

Shipped optb (MU=1, B0=1500) held per size: small 0.135, typical 0.275, tight 0.174, largest 0.309; slowest
decision 6.0 ms in-process; zero broken days, zero overruns. Rows: factory/stage-1/optimizer/held-optb-mu1-b1500.txt,
sealed rows factory/stage-1/optimizer/sealed-optb-mu1-b1500.txt (small 0.032, typical 0.278, tight 0.179, largest 0.285).
HTTP control at 6aec5cc4: small seed 11 value 1312977 = lab.

Host HTTP at full volume (outside the lock, load 17/22): days fail on 'no response within 1 s' for optb AND base;
instrumented (os.fsync, decide, _view, mutations): only fsync is slow (max 0.539 s); decide never > 50 ms.
After A5 (f9377e63cf0d64721367702aad787ba737b6eddf, fsync off the response path, policy unchanged): the same
day over HTTP on the host completes — value 38674168 = lab 38674168, 14357 calls, 36.1 s, no 1 s timeout.
