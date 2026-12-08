#!/bin/bash
# Worker container entrypoint (FEATURES § 1.3). Without LOOPSTER_SANDBOX_FIREWALL=1 it only runs the command.
# With it (the runner then adds --cap-add NET_ADMIN and starts the container as root, passing LOOPSTER_UID and
# LOOPSTER_GID instead of --user), it sets up the default-deny firewall and drops to LOOPSTER_UID:LOOPSTER_GID.
set -euo pipefail

if [ "${LOOPSTER_SANDBOX_FIREWALL:-0}" = "1" ]; then
  if [ "$(id -u)" != "0" ]; then
    echo "entrypoint: LOOPSTER_SANDBOX_FIREWALL=1 needs the container to start as root (no --user)" >&2
    exit 125
  fi
  /usr/local/bin/init-firewall.sh
  uid="${LOOPSTER_UID:-1001}" gid="${LOOPSTER_GID:-1001}"
  case "$uid$gid" in *[!0-9]*) echo "entrypoint: bad LOOPSTER_UID/LOOPSTER_GID" >&2; exit 125 ;; esac
  if [ "$uid" = "0" ]; then
    echo "entrypoint: refusing to run the worker as root" >&2
    exit 125
  fi
  exec setpriv --reuid="$uid" --regid="$gid" --clear-groups --inh-caps=-all --bounding-set=-all -- "$@"
fi
exec "$@"
