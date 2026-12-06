# Stage 3 leaderboard — revision 64bd5a6 (main), candidate POLICY=optd

Score per day = max(0, (cand − base) / (sum of day's prices − base)); broken day = 0 (ruling R1-6).
Policy files at fbb7cad6 and 64bd5a6 are identical; 64bd5a6 accepts the stage-3 reset body (`traffic`), fbb7cad6 does not (422).

| set | size | seed | base value | optd value | score | broken base/optd | slowest base/optd (ms) |
|---|---|---|---|---|---|---|---|
| held | 5000:200:300 | 11 | 24199851 | 27750564 | 0.1831 | no/no | 136.0 / 119.5 |

| held | 5000:80:150 | 11 | 13440338 | 16412344 | 0.0988 | no/no | 70.1 / 66.5 |

| held | 3000:120:120 | 11 | 14582997 | 15727869 | 0.0965 | no/no | 21.9 / 60.3 |

| held | 1000:150:100 | 11 | 8113472 | 8117864 | 0.0074 | no/no | 46.8 / 16.2 |
| held | 200:10:20 | 11 | 862238 | 950969 | 0.0966 | no/no | 20.3 / 15.0 |

Not yet run: (3000,120,120) 11, seeds 12, 13, sealed 21, 22.
