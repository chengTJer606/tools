#!/bin/bash
# 卸载：停止挂件，删除桌面图标与开机自启；--purge 同时删除运行数据与 root 辅助服务
DIR="$(cd "$(dirname "$0")" && pwd)"
pkill -f "$DIR/traffic_monitor.py" 2>/dev/null || true
rm -f "$HOME/桌面/traffic-monitor.desktop" "$HOME/.config/autostart/traffic-monitor.desktop"
if [ "$1" = "--purge" ]; then
    rm -f "$DIR/settings.ini" "$DIR/settings.ini.bak" "$DIR/daily.json" "$DIR/history.json"
    pkexec bash "$DIR/root-helper/uninstall-root.sh"
fi
echo "已卸载 traffic 挂件"
