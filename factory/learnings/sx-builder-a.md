# Builder A learnings

- Stage 1: fsync under the global lock serialised 50 in-flight requests (6.5 ms each → p50 0.32 s, max 0.79 s). Group commit (write under the lock, fsync after releasing it, answer only when `synced >= seq`, reads wait for the current seq too) took 5000 requests at 50 in flight from 32 s to 7 s. Do this from the start next time.
- A fake domain in /var/tmp let server/store be tested before the partner's code existed; keep contract adapters in one place (server.py names `has_ledger`, normalised returns).
- A restart command used by a test runner must detach (setsid, redirect stdout/stderr, </dev/null) or the runner hangs on the pipe.
- Long harness runs exceed the 2-minute tool limit: start them with nohup under the lock and poll the output file.
- Classifier denies browsing the kickoff dir; use only the documented harness command.
