# Builder A learnings

- Stage 1: fsync under the global lock serialised 50 in-flight requests (6.5 ms each → p50 0.32 s, max 0.79 s). Group commit (write under the lock, fsync after releasing it, answer only when `synced >= seq`, reads wait for the current seq too) took 5000 requests at 50 in flight from 32 s to 7 s. Do this from the start next time.
- A fake domain in /var/tmp let server/store be tested before the partner's code existed; keep contract adapters in one place (server.py names `has_ledger`, normalised returns).
- A restart command used by a test runner must detach (setsid, redirect stdout/stderr, </dev/null) or the runner hangs on the pipe.
- Long harness runs exceed the 2-minute tool limit: start them with nohup under the lock and poll the output file.
- Classifier denies browsing the kickoff dir; use only the documented harness command.

## Time sinks, stage 1
- Group-commit fsync (slice A2) was an hour-of-clock detour: the cheaper answer was in the requirement text — a container restart, even SIGKILL, keeps the kernel, so write(2) before the response is enough and fsync belongs in a background thread (Lead R1-9). Next stage: read the durability clause for what kind of failure it names before choosing fsync-per-response; measure a bare fsync loop on the host first.
- Waiting for the partner's domain.py: a stub domain (~60 lines) let server/store/idempotency/kill -9 tests run at minute ~25; still write it first.
- Heavy runs queue behind the machine lock; start them with nohup and poll the output file rather than blocking the 2-minute tool limit.
- Host load (17-18/22) makes latency numbers noisy; the profile of the slow requests (fsync wrapper) settled the cause in one run — profile before blaming policy code.
- Reviews of the partner and the Optimizer cost ~3 min each when done with one probe script per clause table; keep doing that.
