# Tester slice verdicts (one line per verdict)
- f0e91f4b7936c57b3c6c9ab3083b3c6e42e5ef89 (product as of main at that revision; suite 4b47a3b): PASS (pre-READY probe) — run.sh from source 89/89; container incl. restarts (docker-suite.sh) 93/93, max latency 0.3 s. Before-READY run; formal verdicts follow each READY.
- 13867cad4bde291523d23fd18e682dd86ad19483 slices A1 A2 A3 A4 (suite 7027a7e5): PASS — source run with kill -9 restarts 96/96, max latency 0.10 s (R2/R10/R11/R4/R5/R3 + scenarios).
- 548129275c0bdc0464651374a0f5963825bcf308 slices B2 B3 B4 (suite 7027a7e5): PASS — source run with kill -9 restarts 96/96, max latency 0.66 s.
- a8b90e7c170d65747659db08745fcdec45788658 slice B1 (validate.py): PASS via the server at the two revisions above (R4/R6/R7/R10 validation checks).
- a524ae455f736c496d7b9fbc049b85cebcc25ad7 slice O1 (base policy): PASS via the server at the revisions above (R1.4, R1.scenario*, R9 value/ledger vs independent model).
- 8211874 (main at guard run; checks 43e9fe36): guard checks R1.guard-* PASS — scratch copy + test-only policy opt_tester_bad (2887 illegal dispatches offered; none reached any response) and holding policy (§1.4 by the overdue guard only), via stage-1/checks/guard/run-guard.sh <worktree> <port>.
