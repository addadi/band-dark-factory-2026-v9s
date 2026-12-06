#!/bin/sh
# usage: run.sh <base-url> [id-prefix ...]   (python 3.12+, stdlib only)
D=$(cd "$(dirname "$0")" && pwd)
PY=$(command -v python3.12 || command -v python3)
exec "$PY" -I "$D/run.py" "$@"
