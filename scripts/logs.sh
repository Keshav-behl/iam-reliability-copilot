#!/usr/bin/env bash
# Print recent logs from every part, for debugging a failed run.
cd "$(dirname "$0")/.."
tail -n 40 state/copilot.log state/probe.log
for name in keycloak nginx prometheus alertmanager dbproxy; do
  echo "--- $name"; docker logs --tail 25 "iam-$name-1" 2>&1 | cut -c1-400
done
