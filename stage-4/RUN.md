# Run

```
docker build -t dispatch-s4 stage-4
docker run --rm -e PORT=8080 -p 8080:8080 dispatch-s4
```

Check: `curl http://localhost:8080/health`.

State is journaled under `/data` inside the container (`journal.jsonl`, written to the OS before each
response and fsynced in the background) and survives `docker restart` / `docker kill` + `docker start`. To keep it across
container removal, add `-v dispatch-data:/data`.

Env: `PORT` (default 8080), `DATA_DIR` (default `/data`).
Stdlib only, Python 3.12; no build-time downloads other than the base image.
Run from source: `cd stage-4 && PORT=8080 DATA_DIR=/tmp/d python3.12 -m app.main`.

Console: open `http://localhost:8080/console`, enter the ops token (the `ops_token` of the reset body), choose Open.
Demonstration day: `python3 demo/seed.py http://localhost:8080` resets the service and plays a short day; the token is `demo-ops`.
