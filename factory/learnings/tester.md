# Tester learnings

## Stage 1
- Slowed me: first batch assumed no Idempotency-Key (§10 requires it on every POST); read all of part 4 before writing the client. Next stage: pull the whole requirement text into a clause list first, then write the client.
- Fixtures matter: the starting policy (§12) refuses orders it cannot deliver on time, so a courier seeded far from a restaurant makes `no_capacity` legitimate. Seed couriers at the restaurants; assert acceptance only where it must be, and force `no_capacity` with a courier at (399,399).
- A throwaway reference of the spec (outside the repo, /var/tmp/sx-tester/ref) validates the checks before any product exists; false failures cost the Builders minutes.
- Concurrency check found (on the reference) that ThreadingHTTPServer's default listen backlog of 5 yields ~1 s responses under 50 simultaneous connects; told Builder A before they hit it.
- Working rule to propose: every check driver sends a fresh Idempotency-Key by default, asserts error envelope on every non-2xx and invariants on every 2xx (lib.monitor).
