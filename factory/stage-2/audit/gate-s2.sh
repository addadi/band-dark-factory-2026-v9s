#!/bin/bash
# gate-s2.sh REVFILE  (REV in $1) — hold the lock around it. Stage-2 gate: container, suites, probes, model, compat, console, scenarios.
REV=$1; T=/var/tmp/sx-auditor; W=$T/wt-g2; OUT=$T/out-g2; PORT=19501; NAME=sx-auditor-final2; IMG=sx-auditor-img:s2
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python; R=/var/tmp/band-v9s/result
mkdir -p $OUT; rm -rf $W; git -C $R worktree prune; git -C $R worktree add --detach $W $REV >/dev/null || exit 2
trap 'docker rm -f $NAME >/dev/null 2>&1; kill $(cat $T/g2s1.pid) 2>/dev/null' EXIT
echo "== rev $(git -C $W rev-parse HEAD) tree stage-2 $(git -C $R rev-parse $REV:stage-2)"
echo "== build $(date +%T)"; docker build -t $IMG $W/stage-2 > $OUT/build.log 2>&1 || { echo BUILD FAILED; tail -5 $OUT/build.log; exit 3; }
echo "== tester docker-suite $(date +%T)"; sh $W/stage-2/checks/docker-suite.sh $IMG 19503 > $OUT/dsuite.txt 2>&1; echo "exit $?"; tail -3 $OUT/dsuite.txt | cut -c1-200
echo "== guard $(date +%T)"; bash $W/stage-2/checks/guard/run-guard.sh $W 19504 > $OUT/guard.txt 2>&1; echo "exit $?"; grep -E "^(==|run=|illegal|failed)" $OUT/guard.txt
docker volume rm -f sx-auditor-vol2 >/dev/null 2>&1; docker volume create sx-auditor-vol2 >/dev/null
start() { docker run -d --name $NAME --cpus 2 --memory 3g -e PORT=$PORT -p 127.0.0.1:$PORT:$PORT -v sx-auditor-vol2:/data $IMG >/dev/null; }
wait_h() { for i in $(seq 1 120); do curl -sf -m1 http://127.0.0.1:$PORT/health >/dev/null && return 0; sleep 0.5; done; return 1; }
start; wait_h || { echo NOT HEALTHY; exit 4; }; U=http://127.0.0.1:$PORT
echo "== probes2 $(date +%T)"; python3.12 -I $T/tools/probes2.py main $U > $OUT/probes2.txt 2>&1; echo "exit $?"; tail -3 $OUT/probes2.txt | cut -c1-250
echo "== model"; for sd in 11 12 13; do python3.12 -I $T/tools/model.py $U $sd 20 400 2>&1 | tail -3 | cut -c1-300; done
python3.12 -I $T/tools/model.py $U 14 200 1500 2>&1 | tail -3 | cut -c1-300
echo "== SIGKILL restart"; python3.12 -I $T/tools/probes2.py snap $U $OUT/snap.json >/dev/null; docker kill -s KILL $NAME >/dev/null; docker start $NAME >/dev/null; wait_h || { echo NOT HEALTHY AFTER KILL; exit 5; }
python3.12 -I $T/tools/probes2.py cmp $U $OUT/snap.json 2>&1 | tail -2 | cut -c1-250
echo "== compat (stage-1 accepted service native 19508 -> container)"; rm -rf $T/g2d1; mkdir $T/g2d1; git -C $R worktree add --detach $T/wt-g2s1 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9 >/dev/null 2>&1
(cd $T/wt-g2s1/stage-1 && PORT=19508 DATA_DIR=$T/g2d1 /usr/bin/python3.12 -m app.main >/dev/null 2>&1 & echo $! > $T/g2s1.pid); sleep 1.5
python3.12 -I $T/tools/compat.py http://127.0.0.1:19508 $U 2>&1 | tail -4 | cut -c1-300
echo "== console demo $(date +%T)"; python3.12 -I $W/stage-2/demo/seed.py $U | tail -1 | cut -c1-200; rm -rf $T/screens-g2; mkdir $T/screens-g2
$PY $T/tools/consolewalk.py $U demo-ops $T/screens-g2 > $OUT/walk.json 2> $OUT/walk.err; echo "walk exit $?"; python3.12 -c "
import json;d=json.load(open('$OUT/walk.json'));print('blockers',len(d['blockers']));[print(' ',x[:250]) for x in d['blockers']];print('notes',len(d['notes']))"
echo "== scenarios stage=2 $(date +%T)"
for spec in "21 200 10 20" "21 3000 120 120" "21 5000 200 300"; do set -- $spec; STAGE_N=2 timeout 600 $PY $T/tools/scenario.py $U $1 $2 $3 $4 2>&1 | tail -2 | cut -c1-300; done
docker stats --no-stream $NAME; echo "== done $(date +%T)"
