#!/usr/bin/env bash
# Run (route, variant) pairs serially. Usage: run_orion_queue.sh QUEUE_FILE
# Queue lines: "ROUTE VARIANT" ('#' comments ok). Lines appended while running are picked up.
# Each run refuses to overwrite an existing result, so re-running the queue resumes it.
Q=${1:?queue file}; LOG=/content/orion/runs/queue.log
while read -r ROUTE VARIANT _; do
  case "$ROUTE" in ''|\#*) continue;; esac
  echo "$(date -u +%FT%TZ) START $ROUTE $VARIANT" >> $LOG
  /content/orion/run_orion_route.sh "$ROUTE" 2000 "$VARIANT" >> $LOG 2>&1
  RC=$?
  echo "$(date -u +%FT%TZ) END $ROUTE $VARIANT rc=$RC" >> $LOG
  pkill -u carla-runner; sleep 10; pkill -9 -u carla-runner; sleep 5   # evaluator may leave the server behind
done < "$Q"
echo "$(date -u +%FT%TZ) QUEUE_DONE" >> $LOG
