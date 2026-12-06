#!/bin/sh
# usage: DISPATCH_RESTART_CMD="checks/restart-docker.sh <container-name>" checks/run.sh <url>
# Abrupt restart: SIGKILL the container's process (no shutdown), then start it again.
docker kill "$1" >/dev/null && docker start "$1" >/dev/null
