#!/bin/bash
# gate-c4.sh REV — heavy part (hold the lock): image per RUN.md, Tester suite in the container, model4 + SIGKILL restart cmp + sealed days in the container.
REV=$1; T=/var/tmp/sx-auditor; W=$T/wt-c4; OUT=$T/out-c4; PORT=19501; NAME=sx-auditor-final4; IMG=sx-auditor-img:s4
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python; R=/var/tmp/band-v9s/result
mkdir -p $OUT; rm -rf $W; git -C $R worktree prune; git -C $R worktree add --detach $W $REV >/dev/null || exit 2
trap 'docker rm -f $NAME >/dev/null 2>&1' EXIT
docker rm -f $NAME >/dev/null 2>&1
echo "== rev $(git -C $W rev-parse HEAD) tree stage-4 $(git -C $R rev-parse $REV:stage-4)"
echo "== build $(date +%T)"; docker build -t $IMG $W/stage-4 > $OUT/build.log 2>&1 || { echo BUILD FAILED; tail -5 $OUT/build.log; exit 3; }
echo "== tester docker-suite $(date +%T)"; sh $W/stage-4/checks/docker-suite.sh $IMG 19503 > $OUT/dsuite.txt 2>&1; echo "exit $?"; tail -3 $OUT/dsuite.txt | cut -c1-200
docker volume rm -f sx-auditor-vol4 >/dev/null 2>&1; docker volume create sx-auditor-vol4 >/dev/null
start() { docker run -d --name $NAME --cpus 2 --memory 3g -e PORT=$PORT -p 127.0.0.1:$PORT:$PORT -v sx-auditor-vol4:/data $IMG >/dev/null; }
wait_h() { for i in $(seq 1 120); do curl -sf -m1 http://127.0.0.1:$PORT/health >/dev/null && return 0; sleep 0.5; done; return 1; }
start; wait_h || { echo NOT HEALTHY; exit 4; }; U=http://127.0.0.1:$PORT
echo "== model4 in the container $(date +%T)"; python3.12 -I $T/tools/model4.py $U 14 200 1500 2>&1 | tail -4 | cut -c1-400
echo "== SIGKILL restart (state left by the model day)"; python3.12 -I $T/tools/snap4.py snap $U $OUT/snap.json >/dev/null; docker kill -s KILL $NAME >/dev/null; docker start $NAME >/dev/null; wait_h || { echo NOT HEALTHY AFTER KILL; exit 5; }
python3.12 -I $T/tools/snap4.py cmp $U $OUT/snap.json 2>&1 | tail -3 | cut -c1-250
echo "== scenarios stage=4 $(date +%T)"
for spec in "21 200 10 20" "21 3000 120 120" "21 5000 200 300"; do set -- $spec; STAGE_N=4 timeout 600 $PY $T/tools/scenario.py $U $1 $2 $3 $4 2>&1 | tail -2 | cut -c1-300; done
docker stats --no-stream $NAME; echo "== container done $(date +%T)"
