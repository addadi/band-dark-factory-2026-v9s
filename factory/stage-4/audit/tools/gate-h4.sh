#!/bin/bash
REV=$1; R=/var/tmp/band-v9s/result; W=/var/tmp/sx-auditor/wt-h4
rm -rf $W; git -C $R worktree prune; git -C $R worktree add --detach $W $REV >/dev/null || exit 2
cd /home/guy/src/tlv-buildathon-2026 && .venv/bin/python -m harness run --track dispatch --repo $W --stage 4 --mode isolated --out /var/tmp/band-v9s/checks/auditor-s4-${REV:0:12} > /var/tmp/sx-auditor/gate-h4.out 2>&1
echo "exit $?" >> /var/tmp/sx-auditor/gate-h4.out
