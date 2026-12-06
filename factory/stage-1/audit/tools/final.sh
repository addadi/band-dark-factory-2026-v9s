#!/bin/bash
# final.sh REV  — hold the lock around this:  flock -o /var/tmp/band-heavy-v9s.lock timeout 1800 final.sh REV
# clean worktree at REV, build image from stage-1 only per RUN.md, start with task limits, run everything, stop what it started.
set -u
REV=$1; T=/var/tmp/sx-auditor; W=$T/wt-${REV:0:12}; OUT=$T/out-${REV:0:12}; PORT=${AUD_PORT:-19501}; NAME=sx-auditor-final
REPO=/var/tmp/band-v9s/result; PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python
mkdir -p $OUT; rm -rf $W; git -C $REPO worktree prune; git -C $REPO worktree add --detach $W $REV >/dev/null || exit 2
trap 'docker rm -f $NAME >/dev/null 2>&1; git -C $REPO worktree remove --force $W >/dev/null 2>&1' EXIT
echo "== rev $(git -C $W rev-parse HEAD) tree stage-1 $(git -C $REPO rev-parse $REV:stage-1)" | tee $OUT/summary.txt
echo "== build (RUN.md)"; sed -n 1,40p $W/stage-1/RUN.md > $OUT/RUN.md.txt
docker build -t sx-auditor-img:${REV:0:12} $W/stage-1 > $OUT/build.log 2>&1 || { echo BUILD FAILED; tail -5 $OUT/build.log; exit 3; }
docker volume rm -f sx-auditor-vol >/dev/null 2>&1; docker volume create sx-auditor-vol >/dev/null
start() { docker run -d --name $NAME --cpus 2 --memory 3g -e PORT=$PORT -p 127.0.0.1:$PORT:$PORT -v sx-auditor-vol:/data sx-auditor-img:${REV:0:12} >/dev/null; }
wait_h() { for i in $(seq 1 120); do curl -sf -m1 http://127.0.0.1:$PORT/health >/dev/null && return 0; sleep 0.5; done; return 1; }
start; t0=$(date +%s.%N); wait_h || { echo "NOT HEALTHY"; docker logs $NAME | tail; exit 4; }; echo "healthy after $(echo "$(date +%s.%N)-$t0"|bc)s"
U=http://127.0.0.1:$PORT
echo "== (1) shipped harness isolated"; echo "(run separately by driver: see PLAN)" 
echo "== (2) tester suite"; sh $W/stage-1/checks/run.sh $U > $OUT/tester.txt 2>&1; echo "exit $?"; tail -3 $OUT/tester.txt
echo "== auditor probes"; python3.12 -I $T/tools/probes.py main $U > $OUT/probes.txt 2>&1; echo "exit $?"; tail -5 $OUT/probes.txt
echo "== restart (SIGKILL)"; python3.12 -I $T/tools/probes.py snap $U $OUT/snap.json
docker kill -s KILL $NAME >/dev/null; docker start $NAME >/dev/null; wait_h || { echo "NOT HEALTHY AFTER KILL"; exit 5; }
python3.12 -I $T/tools/probes.py cmp $U $OUT/snap.json > $OUT/restart.txt 2>&1; echo "exit $?"; tail -3 $OUT/restart.txt
echo "== (3) scenarios (one per size bucket)"
for spec in "11 60 8" "12 600 60" "13 5000 200"; do set -- $spec
  $PY $T/tools/scenario.py $U $1 $2 $3 2>&1 | tail -2 | tee -a $OUT/scenarios.txt; done
docker stats --no-stream $NAME | tee -a $OUT/summary.txt
