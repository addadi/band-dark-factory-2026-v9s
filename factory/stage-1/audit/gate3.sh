#!/bin/bash
T=/var/tmp/sx-auditor; OUT=$T/out-gate; PORT=19501; NAME=sx-auditor-final; IMG=sx-auditor-img:gate
PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python
trap 'docker rm -f $NAME >/dev/null 2>&1' EXIT
docker volume rm -f sx-auditor-vol >/dev/null 2>&1; docker volume create sx-auditor-vol >/dev/null
start() { docker run -d --name $NAME --cpus 2 --memory 3g -e PORT=$PORT -p 127.0.0.1:$PORT:$PORT -v sx-auditor-vol:/data $IMG >/dev/null; }
wait_h() { for i in $(seq 1 120); do curl -sf -m1 http://127.0.0.1:$PORT/health >/dev/null && return 0; sleep 0.5; done; return 1; }
start; wait_h || exit 4; U=http://127.0.0.1:$PORT
python3.12 -I $T/tools/probes.py snap $U $OUT/snap2.json >/dev/null
docker kill -s KILL $NAME >/dev/null; docker start $NAME >/dev/null; wait_h || { echo NOT HEALTHY AFTER KILL; exit 5; }
python3.12 -I $T/tools/probes.py cmp $U $OUT/snap2.json 2>&1 | tail -3 | cut -c1-300; echo "restart cmp exit ${PIPESTATUS[0]}"
for spec in "21 200 10 20" "21 3000 120 120" "21 5000 200 300"; do set -- $spec; timeout 400 $PY $T/tools/scenario.py $U $1 $2 $3 $4 2>&1 | tail -3; done
docker stats --no-stream $NAME
