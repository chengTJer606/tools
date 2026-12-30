# traffic-monitor · 麒麟版（流量管理 / 流量挂件）

TrafficMonitor 风格桌面监控挂件，本机适配（华为擎云 L410 / 麒麟 990 / 银河麒麟 V10 SP1 / UKUI Wayland）。

## 依赖

- `/home/huawei/.local/bin/python3`（Python 3.12，含 tkinter）
- Pillow（已装 13.x）
- `xprop`（x11-utils，取工作区/全屏状态）

## 运行与安装

```bash
/home/huawei/.local/bin/python3 traffic_monitor.py     # 直接运行（单实例保护）
bash install.sh                                # 安装桌面图标「流量管理」+ 开机自启
pkexec bash root-helper/install-root.sh        # 可选：root 小服务，补 UFS 硬盘温度
```

## 功能

- **显示**（皮肤 12 大布局 9 项）：CPU%、内存%、显卡、上传/下载速度、CPU 温度（三簇最高）、显卡温度、硬盘温度（UFS）、主板温度（=周边）
  - 显卡百分比：本机 Mali-G76 内核无利用率接口，显示 `--`（GPU 频率见 `/run/traffic-monitor/hwdata`）
  - 硬盘温度：需要 root-helper 服务（读 `/sys/devices/platform/f8200000.ufs/ufs_temp`），未装则显示 `--`
- **交互**：左键拖动（松手吸附工作区边缘，避开任务栏）、右键菜单（置顶/锁定位置/布局/流量统计/开机自启/设置/退出）、双击打开任务管理器（ukui-system-monitor）、悬停提示今日流量
- **设置面板**（右键→设置）：外观（皮肤/布局/界面缩放 0.8·1·1.5·2 可自填，1=默认大小/透明度百分比 40-100 可自填）、显示内容（9 项开关、每项颜色、自定义文本）、显示格式（上下行交换、字节/比特、短模式、隐藏单位/百分比、空格）、常规（置顶/锁定/全屏隐藏/自启/双击动作/刷新间隔/网卡/阈值提醒）
- **历史流量**：按日累计写入 `history.json`，流量统计窗口查看最近 90 天
- **单实例**：文件锁 `/tmp/traffic-monitor.lock`，重复启动直接退出

## 数据文件（本目录，已在 .gitignore 忽略）

| 文件 | 内容 |
|---|---|
| `settings.ini` | 全部设置 |
| `daily.json` | 今日流量 |
| `history.json` | 按日历史流量 |

## root 辅助服务

`root-helper/` 安装 systemd oneshot 服务 + timer（每 2 秒）读仅 root 可读的传感器，写到 `/run/traffic-monitor/hwdata`（644）：
- `ufs_temp`（UFS 硬盘温度）
- `gpu_freq` / `gpu_freq_max`（GPU 频率 MHz）

卸载：`pkexec bash root-helper/uninstall-root.sh`

## 卸载

```bash
bash uninstall.sh            # 停进程、删桌面图标与自启
bash uninstall.sh --purge    # 额外删除设置/流量数据与 root 服务
```
