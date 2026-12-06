# Builder A design (stage 1) — what the contract leaves open

Modules: `app/main.py` (replay then bind), `app/server.py` (HTTP, auth, order of checks, idempotency), `app/store.py` (journal), `Dockerfile`, `RUN.md`. Unit tests: `stage-1/tests/a/`.

## Order of a request (server.py)
body fully read first (keeps keep-alive in sync) → under the global lock: route (unknown path 404 not_found, wrong method 405) → token (missing/unknown 401) → role table (403) → courier path id must equal the token's courier (403, R1-5) → other path ids (404; a customer's foreign order is 404) → body parse + `validate.*` (422) → `Idempotency-Key` 1..200 chars (422) → repeated key (replay stored response or 409 idempotency_key_reuse) → domain mutation (stale_time, state) → idempotency record + journal line (write(2)) → response.
`/health` and `/_test/*` need no token.

## Idempotency
Key = (caller kind, caller id, Idempotency-Key). Fingerprint = method + path (no query) + canonical JSON of the parsed body (R1-2). Stored: every response from the repeated-key step on, successes and refusals (ApiError from domain). 409 idempotency_key_reuse, 4xx before that step: never stored.

## Durability
`$DATA_DIR/journal.jsonl`, one line per state-changing request that reached the domain: `{"delta":…|null,"idem":[[kind,id],key,fp,status,body]}`. write(2) (unbuffered, so in the kernel) before the response is written (R1-9: a container restart, SIGKILL included, kills the process, not the kernel); fsync is off the response path, in a background flusher every 50 ms (`DISPATCH_FSYNC=1` answers only after a group-commit fsync). Reset/import/compaction (every 100000 lines): `journal.tmp` = `{"base": {export doc}}`, fsync, `os.replace`, fsync dir. Start: replay; a torn or corrupt line ends the replay and the file is truncated there (the response for it was never sent, because the write precedes send). A journal write failure after memory was mutated ends the process (`os._exit`) so the journal stays the truth.
Empty service before first reset: empty State, every token unknown (401).

## HTTP
ThreadingHTTPServer, HTTP/1.1 keep-alive, TCP_NODELAY, headers+body in one write, Content-Length always, chunked request bodies accepted. Listening starts only after replay (so a connect means healthy). Query: repeated `status|limit|after` → 422.
