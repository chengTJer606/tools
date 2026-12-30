#!/bin/sh
# 读取仅 root 可读的硬件传感器（UFS 硬盘温度 / GPU 频率），写 /run/traffic-monitor/hwdata 供挂件读取
OUT=/run/traffic-monitor/hwdata
mkdir -p /run/traffic-monitor
{
    v=$(cat /sys/devices/platform/f8200000.ufs/ufs_temp 2>/dev/null)
    [ -n "$v" ] && echo "ufs_temp $v"
    f=$(cat /sys/class/misc/mali0/device/devfreq/gpufreq/cur_freq 2>/dev/null)
    [ -n "$f" ] && echo "gpu_freq $((f / 1000000))"
    m=$(cat /sys/class/misc/mali0/device/devfreq/gpufreq/max_freq 2>/dev/null)
    [ -n "$m" ] && echo "gpu_freq_max $((m / 1000000))"
} > "$OUT.tmp"
chmod 644 "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
