# Stage 2 evaluator rows

Revision 1b58374eb6b456413ea2aff9b73b59e395f9c279 (first runnable stage-2 build, base policy).

- rows/1b58374e-base-full11.csv: base policy (DISPATCH_POLICY=base), stage=2, make_day(11, orders=5000, couriers=200, restaurants=300), container under --cpus 2 --memory 3g, port 19700. value 41756547 (ideal 43593000), slowest request 402.5 ms, broken no, wall 408.5 s.
- The candidate half of that batch was killed by the 10-minute tool timeout; no candidate row exists yet.
