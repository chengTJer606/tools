# Changelog

## 2026-12-31

- **修复 CPU% 超 100%（曾观测到 102%）**：`_cpu()` 在 `d_total > 0` 时提前 return 导致基线永不推进，显示成"开机以来累计平均"；叠加麒麟 990 温控 CPU 热插拔使 `/proc/stat` 聚合 idle 回退，算出 >100%
  - 每次采样推进基线（真·瞬时值）、`total` 排除重复计入的 `guest`/`guest_nice`、计数器回退时丢弃样本、结果 clamp 0-100、短行/脏行保护
- 其他健壮性：`_mem()` clamp；`list_skins()` 未定义的 `DEFAULT_SKIN`；UFS 温度脏值校验；`daily.json`/`history.json` 写盘节流到 10 秒（退出/跨天强制落盘）、跨天先归档昨天、history 保留 365 天
- 全屏检测改走 UKUI/KWin D-Bus `org.ukui.KWin.haveFullScreenWindow`（覆盖 Wayland 原生窗口），失败回退 xprop，并节流到 2 秒，避免每秒拉起 2 个 xprop 进程
- **显卡位接上真实 GPU 利用率**：Mali `gpu_scene_aware/utilisation`（0-100，无需 root）；新增「显卡位显示」设置，可一键切换为 **Swap 占用%**；悬停提示补 GPU 利用率与 Swap 用量/总量（zram 标注）
- 悬停提示的显卡行标注为「显卡/GPU」，明确该项是 GPU 利用率而非 CPU
- 悬停提示改三行两列紧凑排版：首行今日流量合计，上传/下载在左列，显卡/GPU 与 Swap 在右列按固定列起点绘制保证左对齐；Swap 用量与总量同单位时合并显示（`2.10 / 9.95 GB`）
- 文档同步：README 修正"Mali 无利用率接口"的过时描述，补充 CPU/内存/Swap 口径与 systemd 托管方式

## 2026-12-30

- 初始入库：traffic 工具（kylin 挂件 + win 原版源码）
- kylin：TrafficMonitor 皮肤 12 兼容渲染（PIL 逐项像素渲染，界面缩放可调）
- kylin：设置面板（外观/显示内容/显示格式/常规）、历史流量、悬停提示、单实例保护
- kylin：root 辅助服务补 UFS 硬盘温度；双击打开任务管理器
