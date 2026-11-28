#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(pwd -P)
[[ $EUID == 0 ]] || { echo 'Run as root'; exit 1; }
[[ "$ROOT" == /home/ubuntu/trader ]] || { echo 'Clone into /home/ubuntu/trader first'; exit 1; }
docker compose -p h00k-impulse-trader build
docker compose -p h00k-impulse-trader up -d --no-build
if systemctl cat h00k-impulse-bridge.service >/dev/null 2>&1; then
    systemctl disable --now h00k-impulse-bridge.service
fi
