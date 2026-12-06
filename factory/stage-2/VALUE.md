# Stage 2 value (Optimizer)

Score per day (R1-6): `max(0, (value − base_value) / (Σ prices − base_value))`, base = stage-2 starting
policy (`DISPATCH_POLICY=base`); mean over days with room.

## Reproduce
```
cd /var/tmp/sx-optimizer && /home/guy/src/tlv-buildathon-2026/.venv/bin/python \
  /var/tmp/band-v9s/result/factory/stage-2/optimizer/yard2.py <stage-2 dir> <policy> <tune|held|sealed>
/home/guy/src/tlv-buildathon-2026/.venv/bin/python factory/stage-2/optimizer/http_play2.py <url> <seed> <orders> <couriers> <restaurants>
```
Sizes (orders, couriers, restaurants): small (200,10,20), light (1000,150,100), typical (3000,120,120),
tight (5000,80,150), largest (5000,200,300). Seeds: tune 1,2; held 11,12,13; sealed 21,22. Days from
make_day(seed, stage=2) (courier capacities 1–3).

## Measurement control
lab2 (stage-2 world model) vs the service over HTTP, small seed 1:
- at c6427876 (DISPATCH_POLICY=base): HTTP 1189167 vs lab 1229330. Cause, found by diffing every decision:
  the domain dropped a courier's whole stored plan when the overdue guard took one of its planned orders.
  Builder B fixed it in 3769deb (keep the valid stops). Lab also aligned: ticks start at 60, idle leave_at None.
- at 861863f2 (POLICY=optc): HTTP 1226263 = lab 1226263.

## Item 0 — stage-1 shipped logic on stage-2 days
optb ported to boundary v2 (congestion charge 1 agorot/s): tune with B0 1500 → 0.0479, 2000 → 0.0642,
3000 → 0.0000. With B0 2000: held 0.0286 (n=15, min 0; tight 0.108, typical 0.017, largest 0.019).
It beats the baseline, so it became the selector default at 087601d4. Rows: optimizer/held-optb-b2000.txt
(measured before the lab alignment).

## Candidates (tune set, n=9 with room)
| candidate | principle | tune | held (n=15) | sealed (n=9) |
|---|---|---|---|---|
| optb B0=2000 | insertion with congestion charge (stage-1 family) | 0.0642 | 0.0286 | — |
| optc, no charge | exact re-sequencing (DFS ≤ 9 stops) of the inserted courier's and the reporter's plan | 0.0428 (typical 0.147, tight 0.005) | — | — |
| **optc + charge (shipped, 861863f2)** | both | **0.0894** | **0.1822** (0.0548 without light) | **0.0823** |

optc held per size: small 0.002, light 0.692 (room is 1–3 late orders per day), typical 0.037, tight 0.126,
largest 0.055. Sealed: small 0.043, typical 0 (both days slightly below base), tight 0.115, largest 0.212.
Slowest decision in-process 50.5 ms (held), zero overruns, zero broken days in the lab.
Rows: optimizer/held-optc.txt, optimizer/sealed-optc.txt.

## Latency (host, outside the lock, load 16–23/22)
At 861863f2, the full-volume day seed 11 over HTTP failed once ('POST /couriers/c183/reports at 9914: no
response within 1 s'). Instrumented: no decide > 50 ms, no mutation > 100 ms, 12 background fsyncs
> 0.1 s (max 0.241 s). This is outside the policy; the container measurement decides.
