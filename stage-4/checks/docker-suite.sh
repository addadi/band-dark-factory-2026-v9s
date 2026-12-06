#!/bin/sh
# usage: docker-suite.sh <image-tag> <host-port> [id-prefix ...]   (build is the caller's; runs image, full suite incl. restart tests, removes container)
IMG=$1; PORT=$2; shift 2
D=$(cd "$(dirname "$0")" && pwd)
NAME=sx-tester-$PORT
docker rm -f "$NAME" >/dev/null 2>&1
docker run -d --name "$NAME" --cpus 2 --memory 3g -e PORT=8080 -p "$PORT:8080" "$IMG" >/dev/null || exit 2
trap 'docker rm -f "$NAME" >/dev/null 2>&1' EXIT
for i in $(seq 1 60); do curl -fs "http://127.0.0.1:$PORT/health" >/dev/null && break; sleep 1; done
DISPATCH_RESTART_CMD="$D/restart-docker.sh $NAME" "$D/run.sh" "http://127.0.0.1:$PORT" "$@"
