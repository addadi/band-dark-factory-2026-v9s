#!/bin/bash
# gate-n4.sh REV — native (ordinary, no lock) part of the stage-4 gate: guard modes, probes2, model4, compat4 x3, console walk. Runs beside the container part.
REV=$1; T=/var/tmp/sx-auditor; W=$T/wt-n4; OUT=$T/out-n4; PY=/home/guy/src/tlv-buildathon-2026/.venv/bin/python; R=/var/tmp/band-v9s/result
PIDS=$T/n4.pids; [ -f $PIDS ] && kill $(cat $PIDS) 2>/dev/null; : > $PIDS
mkdir -p $OUT; rm -rf $W $T/n4d*; mkdir $T/n4d0 $T/n4d1 $T/n4d2 $T/n4d3 $T/n4d4 $T/n4d5
git -C $R worktree prune; git -C $R worktree add --detach $W $REV >/dev/null || exit 2
trap 'kill $(cat $PIDS) 2>/dev/null' EXIT
startsvc() { # dir port data
  (cd $1 && PORT=$2 DATA_DIR=$3 nohup /usr/bin/python3.12 -m app.main >/dev/null 2>&1 & echo $! >> $PIDS); }
for p in 19520 19521 19522 19523 19524 19525 19526 19527; do ss -ltn | grep -q ":$p " && { echo "PORT $p BUSY"; exit 9; }; done
echo "== rev $(git -C $W rev-parse HEAD) tree stage-4 $(git -C $R rev-parse $REV:stage-4)"
echo "== guard modes $(date +%T)"; bash $W/stage-4/checks/guard/run-guard.sh $W 19526 > $OUT/guard.txt 2>&1; echo "exit $?"; grep -E "^(== |run=|failed|illegal)" $OUT/guard.txt | cut -c1-200
git -C $R worktree add --detach $T/wt-n4s1 5c9a30de1fca6ed5106fc9c6352bfae819a4cae9 >/dev/null 2>&1; git -C $R worktree add --detach $T/wt-n4s2 e6ef844fab08828c65a0c14b73d215bdbb22c31d >/dev/null 2>&1; git -C $R worktree add --detach $T/wt-n4s3 cd6ea071b9e4e95ff601f04e6fd94fe7b16255f4 >/dev/null 2>&1
mkdir -p $T/n4d6; (cd $W/stage-4 && DISPATCH_FORCE_OVERRUN=1 PORT=19527 DATA_DIR=$T/n4d6 nohup /usr/bin/python3.12 -m app.main >/dev/null 2>&1 & echo $! >> $PIDS)
startsvc $W/stage-4 19520 $T/n4d0; startsvc $W/stage-4 19524 $T/n4d4; startsvc $W/stage-4 19525 $T/n4d5
startsvc $T/wt-n4s1/stage-1 19521 $T/n4d1; startsvc $T/wt-n4s2/stage-2 19522 $T/n4d2; startsvc $T/wt-n4s3/stage-3 19523 $T/n4d3; sleep 2
echo "== probes2 (stage-1..3 black box; shape differences expected) $(date +%T)"; python3.12 -I $T/tools/probes2.py main http://127.0.0.1:19520 > $OUT/probes2.txt 2>&1; echo "exit $?"; grep -E "^passed|^ - " $OUT/probes2.txt | cut -c1-200
echo "== model4 $(date +%T)"; for sd in 11 12 13; do python3.12 -I $T/tools/model4.py http://127.0.0.1:19524 $sd 20 400 2>&1 | tail -4 | cut -c1-400; done
echo "== answer-time guard (DISPATCH_FORCE_OVERRUN=1) model4"; python3.12 -I $T/tools/model4.py http://127.0.0.1:19527 21 14 200 2>&1 | tail -3 | cut -c1-300
echo "== compat4 $(date +%T)"; for k in 1 2 3; do python3.12 -I $T/tools/compat4.py http://127.0.0.1:1952$k http://127.0.0.1:19520 s$k 2>&1 | tail -4 | cut -c1-300; done
echo "== console demo $(date +%T)"; python3.12 -I $W/stage-4/demo/seed.py http://127.0.0.1:19525 | tail -1 | cut -c1-200; rm -rf $T/screens-n4; mkdir $T/screens-n4
$PY $T/tools/consolewalk4.py http://127.0.0.1:19525 demo-ops $T/screens-n4 > $OUT/walk.json 2> $OUT/walk.err; echo "walk exit $?"; python3.12 -c "
import json;d=json.load(open('$OUT/walk.json'));print('blockers',len(d['blockers']));[print(' ',x[:250]) for x in d['blockers']];print('notes',len(d['notes']));[print(' ',x[:200]) for x in d['notes']]"
echo "== native done $(date +%T)"
