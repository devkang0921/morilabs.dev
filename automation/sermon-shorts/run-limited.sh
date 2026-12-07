#!/usr/bin/env bash
# Run as the render account; sudo must allow transient systemd units.
set -euo pipefail
if [[ $# != 2 ]]; then
  echo "Usage: bash run-limited.sh MANIFEST OUTPUT.mp4" >&2
  exit 2
fi
root="$(cd "$(dirname "$0")" && pwd)"
manifest="$(realpath "$1")"
output="$(realpath -m "$2")"
# Fixed unit name prevents simultaneous jobs, even from different invocations.
exec sudo -n systemd-run --unit=sermon-shorts-preview --wait --pipe --collect \
  --uid="$(id -un)" --gid="$(id -gn)" \
  --setenv="HOME=$HOME" \
  -p CPUQuota=200% -p CPUQuotaPeriodSec=100ms -p CPUWeight=10 \
  -p MemoryMax=3G -p MemorySwapMax=0 -p TasksMax=64 \
  -p Nice=15 -p IOWeight=10 -p RuntimeMaxSec=1000 \
  -p UMask=0077 -p NoNewPrivileges=yes -p PrivateTmp=yes \
  /usr/bin/python3 "$root/render.py" "$manifest" "$output" --settings-wait 90
