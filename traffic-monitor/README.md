# traffic-monitor · 内存管理

TrafficMonitor 风格的桌面监控挂件：内存 / CPU / 网速 / 各硬件温度常驻桌面，皮肤格式兼容 TrafficMonitor（直接加载 skin.xml + 背景图）。

| 平台 | 目录 | 说明 |
|------|------|------|
| 麒麟（aarch64 / UKUI） | [`kylin/`](kylin/) | Python + tkinter + PIL 复刻实现，支持右键菜单/拖动/工作区吸附/设置面板/历史流量 |
| Windows | [`win/`](win/) | 上游原版 TrafficMonitor 源码（GitHub 开源，MFC），皮肤与 kylin 版互通 |

## 来源

- 上游：https://github.com/zhongyang219/TrafficMonitor
- `win/TrafficMonitor/` 为上游源码快照；`kylin/` 为本机（华为擎云 L410 / 麒麟 990 / 银河麒麟 V10 SP1）的独立实现，与 win 版无代码依赖。

## 快速开始（麒麟）

```bash
bash kylin/install.sh                 # 装桌面图标（内存管理）+ 开机自启
pkexec bash kylin/root-helper/install-root.sh   # 可选：root 小服务，补 UFS 硬盘温度
```

详见 [`kylin/README.md`](kylin/README.md)。
