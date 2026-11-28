#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# No production volumes, host network, account files, or bridge restart.
docker build --target verify -t h00k-scalper-verify:local .
docker run --rm --network none --read-only \
  --tmpfs /tmp:rw,nosuid,nodev,size=32m \
  --memory 128m --cpus 0.5 --cap-drop ALL \
  --security-opt no-new-privileges \
  h00k-scalper-verify:local python -B -m unittest discover -v
