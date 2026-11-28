#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(pwd -P)
[[ $EUID == 0 ]] || { echo 'Run as root'; exit 1; }
[[ "$ROOT" == /home/ubuntu/trader ]] || { echo 'Clone into /home/ubuntu/trader first'; exit 1; }
SOURCE=$(docker volume inspect h00k_app_data --format '{{.Mountpoint}}')/impulse_hunter.json
[[ -f "$SOURCE" ]] || { echo 'Hunter store not found; check production volume'; exit 1; }
mkdir -p signals; chmod 755 signals
# Only output public fields into this independent directory. The trader never mounts the original volume.
cat > /etc/systemd/system/h00k-impulse-bridge.service <<EOF
[Unit]
Description=Read-only Hunter signal bridge
After=docker.service
[Service]
Type=simple
WorkingDirectory=$ROOT
EnvironmentFile=-$ROOT/bridge.env
ExecStart=/usr/bin/python3 $ROOT/bridge.py $SOURCE $ROOT/signals/signals.json
Restart=always
RestartSec=2
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
CPUQuota=10%
MemoryMax=64M
PrivateTmp=true
ProtectHome=read-only
ReadWritePaths=$ROOT/signals
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now h00k-impulse-bridge.service
systemctl restart h00k-impulse-bridge.service
docker compose -p h00k-impulse-trader up -d --build
