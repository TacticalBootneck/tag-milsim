#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run this installer with sudo.' >&2; exit 1; }
bundle="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for instance in TAGTraining01 TAGOperations01; do
  path="/home/amp/.ampdata/instances/$instance/arma-reforger/1874900/Configs/serverconfig.json"
  [[ -f "$path" ]] || { echo "Missing AMP config for $instance." >&2; exit 1; }
done
install -D -m 0755 "$bundle/bot/amp-join-feed.py" /usr/local/lib/tag-amp-join-feed.py
cat > /etc/systemd/system/tag-amp-join-feed.service <<'EOF'
[Unit]
Description=Publish applied TAG game join details locally

[Service]
Type=oneshot
User=amp
Group=amp
SupplementaryGroups=ubuntu
StateDirectory=tag-amp-join
StateDirectoryMode=0700
RuntimeDirectory=tag-amp-join
RuntimeDirectoryMode=0711
RuntimeDirectoryPreserve=yes
ExecStart=/usr/bin/python3 /usr/local/lib/tag-amp-join-feed.py
ProtectSystem=strict
PrivateTmp=yes
NoNewPrivileges=yes
EOF
cat > /etc/systemd/system/tag-amp-join-feed.timer <<'EOF'
[Unit]
Description=Refresh applied TAG game join details

[Timer]
OnBootSec=10s
OnUnitInactiveSec=15s
AccuracySec=2s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl start tag-amp-join-feed.service
systemctl enable tag-amp-join-feed.timer
systemctl restart tag-amp-join-feed.timer
runuser -u ubuntu -- /usr/bin/python3 /usr/local/lib/tag-amp-join-feed.py --status
