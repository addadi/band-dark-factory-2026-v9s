#!/bin/bash
# usage: run-guard.sh <worktree-root-of-a-revision> <port>
# Copies the revision's stage-4/app into a scratch dir under $GUARD_SCRATCH (default /var/tmp/sx-tester), adds the test-only policy there (never into the repo),
# starts it with DISPATCH_POLICY=opt_tester_bad and runs the R1.guard-* checks over HTTP in modes bad, stuff, otw, offshift, hold. Stops what it started.
W=$1; P=$2; D=$(cd "$(dirname "$0")/.." && pwd)
S=${GUARD_SCRATCH:-/var/tmp/sx-tester}/guard4-$P; rm -rf $S; mkdir -p $S/data; cp -r $W/stage-4/app $S/app; cp "$D/guard/opt_tester_bad.py" $S/app/policy/
find $S -name __pycache__ -prune -exec rm -rf {} +
for MODE in bad stuff otw offshift notplaced offline mustart dropbefore hold; do
  rm -rf $S/data/*; H=$S/hits-$MODE; rm -f $H
  cd $S; GUARD_MODE=$MODE GUARD_HITS=$H DISPATCH_POLICY=opt_tester_bad PORT=$P DATA_DIR=$S/data python3.12 -m app.main > $S/log-$MODE 2>&1 &
  echo $! > $S/pid; cd - >/dev/null
  sleep 2
  echo "== guard mode $MODE"
  GUARD_RUN=$MODE "$D/run.sh" http://127.0.0.1:$P R1.guard-$MODE S3guard.$MODE S4guard.$MODE
  RC=$?
  if [ $MODE != hold ]; then N=$(cat $H 2>/dev/null | paste -sd+ | bc 2>/dev/null); echo "illegal items offered by the policy: ${N:-0}"; [ "${N:-0}" -gt 0 ] || { echo "FAIL policy was not exercised"; RC=1; }; fi
  kill -9 $(cat $S/pid) 2>/dev/null
  for i in $(seq 1 40); do (exec 3<>/dev/tcp/127.0.0.1/$P) 2>/dev/null || break; sleep 0.25; done
  [ $RC -ne 0 ] && FAIL=1
done
exit ${FAIL:-0}
