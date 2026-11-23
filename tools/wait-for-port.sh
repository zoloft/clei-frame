#!/bin/bash
# Wait until a container is listening, or explain why it never did.
#
# A fixed sleep is a race with a slow machine and hides the interesting
# failure: when the daemon dies at startup, the test suite only reports
# "connection refused" and the traceback stays in the container's log.
#
#   tools/wait-for-port.sh <container> <port> [timeout-seconds]
set -u

container=$1
port=$2
timeout=${3:-60}

for _ in $(seq 1 "$timeout"); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
        exec 3>&-
        exit 0
    fi

    if [ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null)" != "true" ]; then
        echo "container $container exited before listening on $port:" >&2
        docker logs "$container" >&2 2>&1
        exit 1
    fi

    sleep 1
done

echo "container $container did not listen on $port within ${timeout}s:" >&2
docker logs "$container" >&2 2>&1
exit 1
