#!/bin/bash
T=/var/tmp/sx-auditor; W=$T/wt-gate; OUT=$T/out-gate; PORT=19501; NAME=sx-auditor-final; IMG=sx-auditor-img:gate
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python
mkdir -p $OUT; trap 'docker rm -f $NAME >/dev/null 2>&1' EXIT
echo "== build $(date +%T)"; docker build -t $IMG $W/stage-1 > $OUT/build.log 2>&1 || { echo BUILD FAILED; tail -5 $OUT/build.log; exit 3; }
echo "== tester docker-suite $(date +%T)"; sh $W/stage-1/checks/docker-suite.sh $IMG 19503 > $OUT/dsuite.txt 2>&1; echo "exit $?"; tail -3 $OUT/dsuite.txt
echo "== guard $(date +%T)"; bash $W/stage-1/checks/guard/run-guard.sh $W 19504 > $OUT/guard.txt 2>&1; echo "exit $?"; grep -E "^(==|run=|illegal|failed)" $OUT/guard.txt
docker volume rm -f sx-auditor-vol >/dev/null 2>&1; docker volume create sx-auditor-vol >/dev/null
start() { docker run -d --name $NAME --cpus 2 --memory 3g -e PORT=$PORT -p 127.0.0.1:$PORT:$PORT -v sx-auditor-vol:/data $IMG >/dev/null; }
wait_h() { for i in $(seq 1 120); do curl -sf -m1 http://127.0.0.1:$PORT/health >/dev/null && return 0; sleep 0.5; done; return 1; }
start; wait_h || { echo NOT HEALTHY; exit 4; }; U=http://127.0.0.1:$PORT
echo "== auditor probes $(date +%T)"; python3.12 -I $T/tools/probes.py main $U > $OUT/probes.txt 2>&1; echo "exit $?"; tail -4 $OUT/probes.txt | cut -c1-250
echo "== restart SIGKILL"; python3.12 -I $T/tools/probes.py snap $U $OUT/snap.json >/dev/null
docker kill -s KILL $NAME >/dev/null; docker start $NAME >/dev/null; wait_h || { echo NOT HEALTHY AFTER KILL; exit 5; }
python3.12 -I $T/tools/probes.py cmp $U $OUT/snap.json > $OUT/restart.txt 2>&1; echo "exit $?"; tail -3 $OUT/restart.txt | cut -c1-250
echo "== scenarios $(date +%T)"
for spec in "21 60 8" "22 600 60" "23 5000 200"; do set -- $spec; timeout 600 $PY $T/tools/scenario.py $U $1 $2 $3 2>&1 | tail -2 | tee -a $OUT/scenarios.txt | cut -c1-600; done
docker stats --no-stream $NAME
echo "== done $(date +%T)"
