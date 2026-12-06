# Run

```
docker build -t dispatch-s1 stage-1
docker run --rm -e PORT=8080 -p 8080:8080 dispatch-s1
```

Check: `curl http://localhost:8080/health`.

State is journaled under `/data` inside the container (`journal.jsonl`, written to the OS before each
response and fsynced in the background) and survives `docker restart` / `docker kill` + `docker start`. To keep it across
container removal, add `-v dispatch-data:/data`.

Env: `PORT` (default 8080), `DATA_DIR` (default `/data`).
Stdlib only, Python 3.12; no build-time downloads other than the base image.
Run from source: `cd stage-1 && PORT=8080 DATA_DIR=/tmp/d python3.12 -m app.main`.
