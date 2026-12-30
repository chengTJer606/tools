#!/bin/bash
# 以 root 运行：卸载硬件辅助 systemd timer
systemctl disable --now traffic-monitor-hw.timer 2>/dev/null || true
systemctl stop traffic-monitor-hw.service 2>/dev/null || true
rm -f /etc/systemd/system/traffic-monitor-hw.timer /etc/systemd/system/traffic-monitor-hw.service
systemctl daemon-reload
rm -rf /run/traffic-monitor
echo "traffic root 辅助服务已卸载"
