#!/bin/bash
# 安装：桌面图标 + 开机自启（root 辅助服务另行执行 root-helper/install-root.sh）
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="/home/huawei/.local/bin/python3"
DESKTOP_DIR="$HOME/桌面"
mkdir -p "$DESKTOP_DIR" "$HOME/.config/autostart"

cat > "$DESKTOP_DIR/traffic-monitor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=流量管理
Name[zh_CN]=流量管理
Comment=TrafficMonitor 风格桌面监控挂件
Exec=$PY $DIR/traffic_monitor.py
Terminal=false
Icon=utilities-system-monitor
Categories=System;Monitor;
StartupNotify=false
EOF
chmod +x "$DESKTOP_DIR/traffic-monitor.desktop"

cat > "$HOME/.config/autostart/traffic-monitor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=流量挂件
Exec=$PY $DIR/traffic_monitor.py
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

echo "已安装桌面图标（流量管理）与开机自启"
echo "如需显示硬盘温度，请执行：pkexec bash $DIR/root-helper/install-root.sh"
