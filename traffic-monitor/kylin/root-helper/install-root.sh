#!/bin/bash
# 以 root 运行：安装并启用硬件辅助 systemd timer
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
sed "s|__HELPER__|$DIR/hw-helper.sh|" "$DIR/traffic-monitor-hw.service" > /etc/systemd/system/traffic-monitor-hw.service
cp "$DIR/traffic-monitor-hw.timer" /etc/systemd/system/traffic-monitor-hw.timer
chmod 755 "$DIR/hw-helper.sh"
systemctl daemon-reload
systemctl enable --now traffic-monitor-hw.timer
systemctl start traffic-monitor-hw.service
echo "== 安装完成，当前数据 =="
cat /run/traffic-monitor/hwdata
