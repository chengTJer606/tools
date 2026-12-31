#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# TrafficMonitor 风格桌面挂件（麒麟 ARM64 / Python3 + tkinter + PIL）
# 皮肤格式兼容 TrafficMonitor (skin.xml + background.png)
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import xml.etree.ElementTree as ET
from tkinter import ttk, colorchooser
from PIL import Image, ImageDraw, ImageFont, ImageTk

BASE = os.path.dirname(os.path.abspath(__file__))
SKINS_DIR = os.path.join(BASE, "skins")
SETTINGS = os.path.join(BASE, "settings.ini")
DAILY = os.path.join(BASE, "daily.json")
HISTORY = os.path.join(BASE, "history.json")
HW_FILE = "/run/traffic-monitor/hwdata"
GPU_UTIL_FILE = ("/sys/class/misc/mali0/device/devfreq/gpufreq/"
                 "gpu_scene_aware/utilisation")
LOCK_FILE = "/tmp/traffic-monitor.lock"
AUTOSTART = os.path.expanduser("~/.config/autostart/traffic-monitor.desktop")

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]

ITEM_ORDER = ["up", "down", "cpu", "memory", "gpu", "cpu_temperature",
              "gpu_temperature", "hdd_temperature", "main_board_temperature"]
ITEM_LABELS = {
    "up": "上传", "down": "下载", "cpu": "CPU", "memory": "内存", "gpu": "显卡",
    "cpu_temperature": "CPU温度", "gpu_temperature": "显卡温度",
    "hdd_temperature": "硬盘温度", "main_board_temperature": "主板温度",
}
TEMP_MAP = {
    "cpu_temperature": ["cluster0", "cluster1", "cluster2"],
    "gpu_temperature": ["gpu"],
    "main_board_temperature": ["peri"],
}
BASE_SCALE = 1.5
DEFAULTS = {
    "x": "40", "y": "40",
    "topmost": "1", "locked": "0",
    "alpha": "0.8", "scale": "1",
    "skin": "皮肤12", "layout": "l", "refresh": "1",
    "swap_up_down": "0", "unit": "byte", "speed_short": "1",
    "hide_unit": "0", "hide_percent": "0", "separate_space": "1",
    "double_click": "taskmgr", "fullscreen_hide": "0",
    "nic": "auto", "gpu_slot": "gpu",
    "notify_enable": "0", "notify_memory": "80", "notify_cpu": "90", "notify_temp": "80",
}


class Config:
    def __init__(self):
        self.p = {}
        if os.path.exists(SETTINGS):
            with open(SETTINGS) as f:
                for line in f:
                    if "=" in line:
                        k, v = line.strip().split("=", 1)
                        self.p[k] = v

    def get(self, k, default=None):
        if k in self.p:
            return self.p[k]
        if k in DEFAULTS:
            return DEFAULTS[k]
        return default if default is not None else ""

    def get_bool(self, k, default="0"):
        return self.get(k, default) in ("1", "true", "True")

    def get_int(self, k):
        try:
            return int(float(self.get(k)))
        except (TypeError, ValueError):
            return 0

    def get_float(self, k):
        try:
            return float(self.get(k))
        except (TypeError, ValueError):
            return 0.0

    def set(self, k, v):
        self.p[k] = str(v)

    def show_item(self, key):
        return self.get(f"show_{key}", "1") == "1"

    def save(self):
        keys = list(DEFAULTS.keys())
        for k in ITEM_ORDER:
            keys += [f"show_{k}", f"custom_color_{k}", f"custom_label_{k}"]
        with open(SETTINGS, "w") as f:
            for k in keys:
                f.write(f"{k}={self.get(k)}\n")


def colorref_to_hex(v):
    r, g, b = v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def hex_to_rgb(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def read_hwmon(name):
    for d in sorted(os.listdir("/sys/class/hwmon")):
        try:
            with open(f"/sys/class/hwmon/{d}/name") as f:
                if f.read().strip() == name:
                    with open(f"/sys/class/hwmon/{d}/temp1_input") as f:
                        v = int(f.read())
                    return v // 1000 if v > 0 else None
        except OSError:
            continue
    return None


def workarea():
    try:
        out = subprocess.run(["xprop", "-root", "_NET_WORKAREA"],
                             capture_output=True, text=True, timeout=3).stdout
        nums = [int(x) for x in re.findall(r"-?\d+", out.split("=", 1)[1])[:4]]
        return nums[0], nums[1], nums[2], nums[3]
    except Exception:
        return 0, 0, 2160, 1440


def is_fullscreen():
    """优先问 UKUI/KWin 合成器自己，Wayland 原生窗口也能覆盖；
    D-Bus 不可用时回退 X11 属性（xprop 在 Wayland 下只看得到 Xwayland 窗口）。"""
    try:
        out = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.ukui.KWin",
             "--object-path", "/KWin",
             "--method", "org.ukui.KWin.haveFullScreenWindow"],
            capture_output=True, text=True, timeout=2).stdout.strip()
        if out.startswith("(true") or out.startswith("(false"):
            return out.startswith("(true")
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        aw = subprocess.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                            capture_output=True, text=True, timeout=2).stdout
        m = re.search(r"0x[0-9a-f]+", aw)
        if not m or m.group(0) == "0x0":
            return False
        st = subprocess.run(["xprop", "-id", m.group(0), "_NET_WM_STATE"],
                            capture_output=True, text=True, timeout=2).stdout
        return "_NET_WM_STATE_FULLSCREEN" in st
    except Exception:
        return False


def list_nics():
    try:
        return [n for n in sorted(os.listdir("/sys/class/net")) if n != "lo"]
    except OSError:
        return []


def list_skins():
    try:
        return [d for d in sorted(os.listdir(SKINS_DIR))
                if os.path.exists(os.path.join(SKINS_DIR, d, "skin.xml"))]
    except OSError:
        return [DEFAULTS["skin"]]


def load_pil_font(px):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=px, index=0)
            except OSError:
                continue
    return ImageFont.load_default()


class Skin:
    def __init__(self, skin_dir):
        self.dir = skin_dir
        root = ET.parse(os.path.join(skin_dir, "skin.xml")).getroot()
        skin = root.find("skin")
        colors = skin.findtext("text_color", "").split(",")
        self.colors = {ITEM_ORDER[i]: colorref_to_hex(int(c))
                       for i, c in enumerate(colors) if i < len(ITEM_ORDER)}
        f = skin.find("font")
        self.font_size = int(f.get("size", "9")) if f is not None else 9
        self.font_px = max(8, round(self.font_size * 96 / 72))
        disp = skin.find("display_text")
        self.labels = {k: (disp.findtext(k, "") if disp is not None else "")
                       for k in ITEM_ORDER}
        layout = root.find("layout")
        self.text_height = int(layout.get("text_height", "20"))
        self.layouts = {}
        for l in ("layout_l", "layout_s"):
            node = layout.find(l)
            if node is None:
                continue
            key = "l" if l == "layout_l" else "s"
            self.layouts[key] = {
                "size": (int(node.get("width")), int(node.get("height"))),
                "items": {k: {"x": int(node.find(k).get("x")),
                              "y": int(node.find(k).get("y")),
                              "w": int(node.find(k).get("width")),
                              "show": node.find(k).get("show", "1") == "1"}
                          for k in ITEM_ORDER if node.find(k) is not None},
            }
        self.backgrounds = {}
        for key, fname in (("l", "background_l.png"), ("s", "background.png")):
            path = os.path.join(skin_dir, fname)
            if os.path.exists(path):
                im = Image.open(path).convert("RGBA")
                base = Image.new("RGB", im.size, (14, 20, 32))
                base.paste(im, mask=im.split()[3])
                self.backgrounds[key] = base


class Sampler(threading.Thread):
    def __init__(self, cfg):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.data = {"up": 0.0, "down": 0.0, "cpu": 0, "memory": 0, "gpu": None,
                     "swap": 0,
                     "cpu_temperature": None, "gpu_temperature": None,
                     "hdd_temperature": None, "main_board_temperature": None}
        self.swap_detail = {"used": 0, "total": 0, "zram": False}
        self.today = {"date": time.strftime("%Y-%m-%d"), "up": 0, "down": 0}
        self.history = {}
        self._load_today()
        self._load_history()
        self._last_t = time.monotonic()
        self._cpu_last = None

    def _load_today(self):
        try:
            with open(DAILY) as f:
                d = json.load(f)
            if d.get("date") == self.today["date"]:
                self.today.update({k: d.get(k, 0) for k in ("up", "down")})
        except Exception:
            pass

    def _load_history(self):
        try:
            with open(HISTORY) as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.history = d
        except Exception:
            pass

    def _save_today(self, force=False):
        # 每秒写两个 JSON 对 UFS 是白白损耗，节流到 10 秒；跨天/退出强制落盘
        now = time.monotonic()
        if not force and now - getattr(self, "_last_save", 0.0) < 10:
            return
        self._last_save = now
        try:
            with open(DAILY, "w") as f:
                json.dump(self.today, f)
            self.history[self.today["date"]] = {
                "up": self.today["up"], "down": self.today["down"]}
            # 历史只保留一年，避免 history.json 无限增长
            if len(self.history) > 365:
                for k in sorted(self.history)[:-365]:
                    del self.history[k]
            with open(HISTORY, "w") as f:
                json.dump(self.history, f)
        except Exception:
            pass

    def _read_hwdata(self):
        d = {}
        try:
            with open(HW_FILE) as f:
                for line in f:
                    parts = line.strip().split()
                    if len(parts) == 2:
                        try:
                            d[parts[0]] = int(parts[1])
                        except ValueError:
                            pass
        except OSError:
            pass
        return d

    def _current_nic(self):
        sel = self.cfg.get("nic", "auto")
        if sel and sel != "auto":
            return sel
        dev = os.popen("ip route show default 2>/dev/null").read()
        m = re.search(r"dev (\w+)", dev)
        return m.group(1) if m else "wlan0"

    def _net(self):
        nic = self._current_nic()
        try:
            with open("/proc/net/dev") as f:
                lines = f.read().splitlines()[2:]
            for line in lines:
                if ":" in line:
                    name, stats = line.split(":", 1)
                    if name.strip() == nic:
                        v = [int(x) for x in stats.split()]
                        return v[0], v[8], nic
        except OSError:
            pass
        return None, None, nic

    def run(self):
        rx0, tx0, nic0 = self._net()
        while True:
            time.sleep(max(0.5, self.cfg.get_float("refresh") or 1.0))
            now = time.strftime("%Y-%m-%d")
            if now != self.today["date"]:
                self._save_today(force=True)   # 先把昨天最后一次增量归档
                self.today = {"date": now, "up": 0, "down": 0}
            rx, tx, nic = self._net()
            dt = time.monotonic() - self._last_t
            if nic != nic0:
                rx0, tx0, nic0 = rx, tx, nic
            if rx is not None and rx0 is not None and dt > 0:
                self.data["down"] = max(0.0, (rx - rx0) / dt)
                self.data["up"] = max(0.0, (tx - tx0) / dt)
                self.today["down"] += max(0, rx - rx0)
                self.today["up"] += max(0, tx - tx0)
                self._save_today()
                rx0, tx0 = rx, tx
            self._last_t = time.monotonic()
            self.data["cpu"] = self._cpu()
            mi = self._read_meminfo()
            self.data["memory"] = self._mem(mi)
            self.data["swap"] = self._swap(mi)
            self.data["gpu"] = self._gpu()
            for key, names in TEMP_MAP.items():
                vals = [read_hwmon(n) for n in names]
                vals = [v for v in vals if v is not None]
                self.data[key] = max(vals) if vals else None
            hwd = self._read_hwdata()
            ufs = hwd.get("ufs_temp")
            # 传感器偶发脏值（原始毫度/读取失败）会让温度与阈值提醒失真
            self.data["hdd_temperature"] = ufs if ufs is not None and 0 < ufs < 150 else None

    def _cpu(self):
        try:
            with open("/proc/stat") as f:
                parts = [int(x) for x in f.readline().split()[1:]]
        except (OSError, ValueError, IndexError):
            return self.data["cpu"]
        if len(parts) < 5:
            return self.data["cpu"]
        # Linux 语义：guest/guest_nice 已分别计入 user/nice，不能重复累加
        idle = parts[3] + parts[4]        # idle + iowait
        total = sum(parts[:8])            # user..steal，排除 guest/guest_nice
        last = self._cpu_last
        self._cpu_last = (total, idle)    # 每次采样都推进基线，才是「瞬时」占用率
        if last is None:
            return self.data["cpu"]
        d_total = total - last[0]
        d_idle = idle - last[1]
        # CPU 热插拔 / 休眠唤醒会让 /proc/stat 聚合值回退，丢弃异常样本
        if d_total <= 0 or d_idle < 0:
            return self.data["cpu"]
        return min(100, max(0, round((d_total - d_idle) * 100 / d_total)))

    def _read_meminfo(self):
        info = {}
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0])
        except (OSError, ValueError):
            pass
        return info

    def _mem(self, info=None):
        info = info if info is not None else self._read_meminfo()
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", 0)
        if total <= 0:
            return self.data["memory"]
        return min(100, max(0, round((total - avail) * 100 / total)))

    def _swap(self, info=None):
        info = info if info is not None else self._read_meminfo()
        total = info.get("SwapTotal", 0)
        used = max(0, total - info.get("SwapFree", 0))
        self.swap_detail["used"] = used * 1024
        self.swap_detail["total"] = total * 1024
        if total <= 0:
            return self.data["swap"]
        return min(100, max(0, round(used * 100 / total)))

    def _gpu(self):
        # Mali devfreq 的 gpu_scene_aware governor 自己算的忙碌占比（0-100），无需 root
        try:
            with open(GPU_UTIL_FILE) as f:
                v = int(f.read().strip())
            return min(100, max(0, v)) if v >= 0 else None
        except (OSError, ValueError):
            return None


def fmt_speed(bps, cfg):
    sep = " " if cfg.get_bool("separate_space", "1") else ""
    hide = cfg.get_bool("hide_unit")
    if cfg.get("unit") == "bit":
        bps *= 8
        units = ["bps", "Kbps", "Mbps", "Gbps"]
    else:
        units = ["B/s", "KB/s", "MB/s", "GB/s"]
    v = float(bps)
    idx = 0
    if cfg.get_bool("speed_short", "1"):
        while v >= 1024 and idx < len(units) - 1:
            v /= 1024
            idx += 1
    else:
        v /= 1024
        idx = 1
    if hide:
        return f"{v:.1f}" if idx > 0 else f"{int(v)}"
    return f"{v:.1f}{sep}{units[idx]}" if idx > 0 else f"{int(v)}{sep}{units[0]}"


def fmt_percent(v, cfg):
    if cfg.get_bool("hide_percent"):
        return f"{v}"
    return f"{v}%"


def fmt_temp(v, cfg):
    if v is None:
        return "--"
    sep = " " if cfg.get_bool("separate_space", "1") else ""
    return f"{v}{sep}°C"


def fmt_bytes(n):
    units = ["B", "KB", "MB", "GB", "TB"]
    v = float(n)
    for u in units:
        if v < 1024 or u == units[-1]:
            return f"{v:.2f} {u}" if u != "B" else f"{int(v)} B"
        v /= 1024


def fmt_swap_range(used, total):
    """用量与总量同单位时共用一个单位：1.98 / 9.95 GB"""
    a, b = fmt_bytes(used), fmt_bytes(total)
    av, au = a.rsplit(" ", 1)
    bv, bu = b.rsplit(" ", 1)
    if au == bu and au != "B":
        return f"{av} / {b}"
    return f"{a} / {b}"


class Widget(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("traffic-monitor")
        self.cfg = Config()
        self.skin_name = self.cfg.get("skin")
        self.skin = Skin(os.path.join(SKINS_DIR, self.skin_name))
        self.sampler = Sampler(self.cfg)
        self.sampler.start()
        self._hidden_fs = False
        self._drag_off = None
        self._canvas_items = {}
        self._item_photos = {}
        self._item_meta = {}
        self._bg_scaled = None
        self._pil_font = None

        self.overrideredirect(True)
        try:
            self.wm_attributes("-type", "dock")
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg="#0e1420")
        self.canvas.pack()

        self._apply_window_attrs()
        self._rebuild()
        x, y = self.cfg.get_int("x"), self.cfg.get_int("y")
        self.geometry(f"+{x}+{y}")

        self._tip = None
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Double-Button-1>", lambda e: self._on_double_click())
        self.canvas.bind("<Button-3>", self._popup_menu)
        self.canvas.bind("<Enter>", self._show_tip)
        self.canvas.bind("<Leave>", self._hide_tip)
        self._menu = self._build_menu()
        self.after(800, self._tick)

    def _show_tip(self, e=None):
        if self._tip is not None:
            return
        t = self.sampler.today
        d = self.sampler.data
        sd = self.sampler.swap_detail
        gpu = f"{d['gpu']}%" if d.get("gpu") is not None else "--"
        # 两列布局：左列流量，右列显卡/Swap；右列统一从 col_x 起画，保证左侧对齐
        rows = [
            (f"今日流量: {fmt_bytes(t['up'] + t['down'])}", None),
            (f"上传: {fmt_bytes(t['up'])}", f"显卡/GPU: {gpu}"),
            (f"下载: {fmt_bytes(t['down'])}", f"Swap: {fmt_swap_range(sd['used'], sd['total'])}"),
        ]
        font = self._pil_font
        pad_x, pad_y, gap = 10, 8, 3
        ascent, descent = font.getmetrics()
        line_h = ascent + descent
        col_gap = max(12, round(font.getlength("  ")))
        col_x = pad_x + max(int(font.getlength(left)) for left, right in rows if right) + col_gap
        width = max(
            [pad_x + int(font.getlength(left)) for left, right in rows if right is None]
            + [col_x + int(font.getlength(right)) for _, right in rows if right]
        ) + pad_x
        height = pad_y * 2 + line_h * len(rows) + gap * (len(rows) - 1)
        img = Image.new("RGB", (width, height), (28, 36, 48))
        draw = ImageDraw.Draw(img)
        color = hex_to_rgb(self.skin.colors.get("cpu", "#bfdfff"))
        y0 = pad_y
        for left, right in rows:
            draw.text((pad_x, y0), left, font=font, fill=color)
            if right:
                draw.text((col_x, y0), right, font=font, fill=color)
            y0 += line_h + gap
        tip = tk.Toplevel(self)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        self._tip_photo = ImageTk.PhotoImage(img)
        tk.Label(tip, image=self._tip_photo, bd=0, highlightthickness=0,
                 bg="#1c2430").pack()
        tip.update_idletasks()
        th = tip.winfo_reqheight()
        wa_x, wa_y, wa_w, wa_h = workarea()
        x = self.winfo_x()
        y = self.winfo_y() + self.winfo_height() + 4
        if y + th > wa_y + wa_h:
            y = self.winfo_y() - th - 4
        x = max(wa_x, min(x, wa_x + wa_w - tip.winfo_reqwidth()))
        tip.geometry(f"+{x}+{y}")
        self._tip = tip

    def _hide_tip(self, e=None):
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None

    def _apply_window_attrs(self):
        self.attributes("-topmost", self.cfg.get_bool("topmost", "1"))
        self.attributes("-alpha", max(0.1, min(1.0, self.cfg.get_float("alpha") or 0.8)))

    def _rebuild(self):
        skin_name = self.cfg.get("skin")
        if skin_name != self.skin_name and os.path.isdir(os.path.join(SKINS_DIR, skin_name)):
            self.skin = Skin(os.path.join(SKINS_DIR, skin_name))
            self.skin_name = skin_name
        self.layout = self.cfg.get("layout", "l")
        if self.layout not in self.skin.layouts:
            self.layout = "l"
        ui_scale = max(0.3, min(3.0, self.cfg.get_float("scale") or 1.0))
        self.scale = ui_scale * BASE_SCALE
        self._pil_font = load_pil_font(max(8, round(self.skin.font_px * self.scale)))
        lay = self.skin.layouts[self.layout]
        w, h = lay["size"]
        sw, sh = round(w * self.scale), round(h * self.scale)
        bg = self.skin.backgrounds.get(self.layout)
        if bg is not None:
            self._bg_scaled = bg.resize((sw, sh), Image.LANCZOS) if (sw, sh) != bg.size else bg
        else:
            self._bg_scaled = Image.new("RGB", (sw, sh), (14, 20, 32))
        self.canvas.config(width=sw, height=sh)
        self.canvas.delete("all")
        self._bg_photo = ImageTk.PhotoImage(self._bg_scaled)
        self.canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
        self._canvas_items = {}
        self._item_photos = {}
        self._item_meta = {}
        th = self.skin.text_height
        for key in ITEM_ORDER:
            item = lay["items"].get(key)
            if not item or not item["show"]:
                continue
            if not self.cfg.show_item(key):
                continue
            x, y, iw = round(item["x"] * self.scale), round(item["y"] * self.scale), round(item["w"] * self.scale)
            self._item_meta[key] = (x, y, iw, max(4, round(th * self.scale)))
            self._paint_item(key, self._label(key) + "--")
        self._apply_window_attrs()

    def _label(self, key):
        custom = self.cfg.get(f"custom_label_{key}")
        if custom:
            label = custom if custom.endswith(" ") else custom + " "
            return label
        if key == "gpu" and self.cfg.get("gpu_slot") == "swap":
            return "Swap: "
        label = self.skin.labels.get(key, "") or f"{ITEM_LABELS[key]}: "
        if not label.endswith(" "):
            label += " "
        return label

    def _value(self, key):
        d = self.sampler.data
        c = self.cfg
        if key in ("up", "down"):
            src = key
            if c.get_bool("swap_up_down"):
                src = "down" if key == "up" else "up"
            return fmt_speed(d[src], c)
        if key in ("cpu", "memory"):
            return fmt_percent(d[key], c)
        if key == "gpu":
            if c.get("gpu_slot") == "swap":
                return fmt_percent(d["swap"], c)
            return "--" if d.get("gpu") is None else fmt_percent(d["gpu"], c)
        return fmt_temp(d.get(key), c)

    def _item_color(self, key):
        custom = self.cfg.get(f"custom_color_{key}")
        if custom:
            return custom
        if self.cfg.get_bool("notify_enable"):
            d = self.sampler.data
            over = False
            if key == "memory":
                over = d["memory"] > self.cfg.get_int("notify_memory")
            elif key == "cpu":
                over = d["cpu"] > self.cfg.get_int("notify_cpu")
            elif key == "gpu":
                if self.cfg.get("gpu_slot") == "swap":
                    over = d["swap"] > self.cfg.get_int("notify_memory")
                else:
                    over = d.get("gpu") is not None and d["gpu"] > self.cfg.get_int("notify_cpu")
            elif key.endswith("_temperature") and d.get(key) is not None:
                over = d[key] > self.cfg.get_int("notify_temp")
            if over:
                return "#ff5050"
        return self.skin.colors.get(key, "#ffffff")

    def _paint_item(self, key, text):
        x, y, w, th = self._item_meta[key]
        bg = self._bg_scaled
        if bg is not None and x + w <= bg.width and y + th <= bg.height:
            patch = bg.crop((x, y, x + w, y + th))
        else:
            patch = Image.new("RGB", (w, th), (14, 20, 32))
        draw = ImageDraw.Draw(patch)
        draw.text((0, th // 2), text, font=self._pil_font,
                  fill=hex_to_rgb(self._item_color(key)), anchor="lm")
        photo = ImageTk.PhotoImage(patch)
        self._item_photos[key] = photo
        if key in self._canvas_items:
            self.canvas.itemconfigure(self._canvas_items[key], image=photo)
        else:
            self._canvas_items[key] = self.canvas.create_image(x, y, anchor="nw", image=photo)

    def _tick(self):
        for key in list(self._item_meta):
            self._paint_item(key, self._label(key) + self._value(key))
        self._check_fullscreen()
        self.after(max(300, int(self.cfg.get_float("refresh") * 1000)), self._tick)

    def _check_fullscreen(self):
        if not self.cfg.get_bool("fullscreen_hide"):
            if self._hidden_fs:
                self.deiconify()
                self._hidden_fs = False
            return
        # 节流到 2 秒一次，避免每次 tick 都拉起外部查询进程
        now = time.monotonic()
        if now - getattr(self, "_last_fs_check", 0.0) < 2:
            return
        self._last_fs_check = now
        fs = is_fullscreen()
        if fs and not self._hidden_fs:
            self.withdraw()
            self._hidden_fs = True
        elif not fs and self._hidden_fs:
            self.deiconify()
            self._hidden_fs = False

    def _press(self, e):
        if self.cfg.get_bool("locked"):
            return
        self._drag_off = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag(self, e):
        if self._drag_off is None:
            return
        self.geometry(f"+{e.x_root - self._drag_off[0]}+{e.y_root - self._drag_off[1]}")

    def _release(self, e):
        if self._drag_off is None:
            return
        self._drag_off = None
        wx, wy = self.winfo_x(), self.winfo_y()
        ww, wh = self.winfo_width(), self.winfo_height()
        wa_x, wa_y, wa_w, wa_h = workarea()
        snap = 12
        if abs(wx - wa_x) < snap:
            wx = wa_x
        if abs(wy - wa_y) < snap:
            wy = wa_y
        if abs(wx + ww - (wa_x + wa_w)) < snap:
            wx = wa_x + wa_w - ww
        if abs(wy + wh - (wa_y + wa_h)) < snap:
            wy = wa_y + wa_h - wh
        wx = max(wa_x, min(wx, wa_x + wa_w - ww))
        wy = max(wa_y, min(wy, wa_y + wa_h - wh))
        self.geometry(f"+{wx}+{wy}")
        self.cfg.set("x", wx)
        self.cfg.set("y", wy)
        self.cfg.save()

    def _on_double_click(self):
        if self.cfg.get("double_click") != "none":
            self._open_taskmgr()

    def _build_menu(self):
        m = tk.Menu(self, tearoff=0)
        self._topmost_var = tk.BooleanVar(value=self.cfg.get_bool("topmost", "1"))
        self._locked_var = tk.BooleanVar(value=self.cfg.get_bool("locked"))
        self._autostart_var = tk.BooleanVar(value=os.path.exists(AUTOSTART))
        self._layout_var = tk.StringVar(value=self.layout)
        m.add_checkbutton(label="置顶显示", variable=self._topmost_var,
                          command=self._toggle_topmost)
        m.add_checkbutton(label="锁定位置", variable=self._locked_var,
                          command=self._toggle_locked)
        m.add_separator()
        sub = tk.Menu(m, tearoff=0)
        sub.add_radiobutton(label="大布局（含温度）", variable=self._layout_var,
                            value="l", command=self._switch_layout)
        sub.add_radiobutton(label="小布局（仅CPU内存网速）", variable=self._layout_var,
                            value="s", command=self._switch_layout)
        m.add_cascade(label="布局", menu=sub)
        m.add_command(label="流量统计…", command=self._show_today)
        m.add_separator()
        m.add_checkbutton(label="开机自启", variable=self._autostart_var,
                          command=self._toggle_autostart)
        m.add_command(label="设置…", command=self._open_settings)
        m.add_separator()
        m.add_command(label="退出", command=self._quit)
        return m

    def _popup_menu(self, e):
        self._menu.tk_popup(e.x_root, e.y_root)

    def _toggle_topmost(self):
        self.cfg.set("topmost", "1" if self._topmost_var.get() else "0")
        self.cfg.save()
        self.attributes("-topmost", self._topmost_var.get())

    def _toggle_locked(self):
        self.cfg.set("locked", "1" if self._locked_var.get() else "0")
        self.cfg.save()

    def _toggle_autostart(self):
        if self._autostart_var.get():
            with open(AUTOSTART, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Traffic Widget\n"
                        f"Name[zh_CN]=内存管理\nExec=/home/huawei/.local/bin/python3 "
                        f"{os.path.abspath(__file__)}\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n")
        elif os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)

    def _switch_layout(self):
        self.cfg.set("layout", self._layout_var.get())
        self.cfg.save()
        self._rebuild()
        self._place_in_workarea()

    def _place_in_workarea(self):
        wa_x, wa_y, wa_w, wa_h = workarea()
        ww, wh = self.winfo_width(), self.winfo_height()
        wx = min(self.winfo_x(), wa_x + wa_w - ww)
        wy = min(self.winfo_y(), wa_y + wa_h - wh)
        wx = max(wa_x, wx)
        wy = max(wa_y, wy)
        self.geometry(f"+{wx}+{wy}")
        self.cfg.set("x", wx)
        self.cfg.set("y", wy)
        self.cfg.save()

    def _show_today(self):
        t = self.sampler.today
        win = tk.Toplevel(self)
        win.title("流量统计")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        frm = tk.Frame(win, padx=14, pady=10)
        frm.pack(fill="both", expand=True)
        top = tk.Frame(frm)
        top.pack(fill="x")
        rows = [("今日", t["date"]), ("上传", fmt_bytes(t["up"])),
                ("下载", fmt_bytes(t["down"])),
                ("合计", fmt_bytes(t["up"] + t["down"]))]
        for i, (k, v) in enumerate(rows):
            tk.Label(top, text=k, anchor="w",
                     font=("Noto Sans CJK SC", 10, "bold")).grid(row=0, column=i * 2, sticky="w", padx=(0, 4))
            tk.Label(top, text=v, anchor="w",
                     font=("Noto Sans CJK SC", 10)).grid(row=0, column=i * 2 + 1, sticky="w", padx=(0, 14))
        cols = ("date", "up", "down", "total")
        tv = ttk.Treeview(frm, columns=cols, show="headings", height=12)
        for c, txt, w in (("date", "日期", 110), ("up", "上传", 100),
                          ("down", "下载", 100), ("total", "合计", 100)):
            tv.heading(c, text=txt)
            tv.column(c, width=w, anchor="center")
        sb = ttk.Scrollbar(frm, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True, pady=(8, 0))
        sb.pack(side="right", fill="y", pady=(8, 0))
        hist = dict(getattr(self.sampler, "history", {}) or {})
        hist[t["date"]] = {"up": t["up"], "down": t["down"]}
        for date in sorted(hist.keys(), reverse=True)[:90]:
            h = hist[date]
            up, down = h.get("up", 0), h.get("down", 0)
            tv.insert("", "end", values=(date, fmt_bytes(up), fmt_bytes(down),
                                         fmt_bytes(up + down)))

    def _open_settings(self):
        win = tk.Toplevel(self)
        win.title("挂件设置")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)

        style_pad = {"padx": 10, "pady": 4}

        page_appear = ttk.Frame(nb)
        skin_var = tk.StringVar(value=self.cfg.get("skin"))
        ttk.Label(page_appear, text="皮肤").grid(row=0, column=0, sticky="w", **style_pad)
        ttk.Combobox(page_appear, textvariable=skin_var, values=list_skins(),
                     state="readonly", width=16).grid(row=0, column=1, sticky="w", **style_pad)
        layout_var = tk.StringVar(value=self.cfg.get("layout"))
        ttk.Label(page_appear, text="布局").grid(row=1, column=0, sticky="w", **style_pad)
        lf = ttk.Frame(page_appear)
        lf.grid(row=1, column=1, sticky="w", **style_pad)
        ttk.Radiobutton(lf, text="大布局（含温度）", variable=layout_var, value="l").pack(anchor="w")
        ttk.Radiobutton(lf, text="小布局（仅CPU内存网速）", variable=layout_var, value="s").pack(anchor="w")
        scale_var = tk.StringVar(value=self.cfg.get("scale"))
        ttk.Label(page_appear, text="界面缩放").grid(row=2, column=0, sticky="w", **style_pad)
        sf = ttk.Frame(page_appear)
        sf.grid(row=2, column=1, sticky="w", **style_pad)
        ttk.Combobox(sf, textvariable=scale_var, values=["0.8", "1", "1.5", "2"],
                     state="normal", width=8).pack(side="left")
        ttk.Label(sf, text="1=默认大小，可自填").pack(side="left", padx=(8, 0))
        alpha_var = tk.StringVar(value=str(round(self.cfg.get_float("alpha") * 100)))
        ttk.Label(page_appear, text="透明度").grid(row=3, column=0, sticky="w", **style_pad)
        af = ttk.Frame(page_appear)
        af.grid(row=3, column=1, sticky="w", **style_pad)
        ttk.Combobox(af, textvariable=alpha_var,
                     values=["100", "90", "80", "70", "60", "50", "40"],
                     state="normal", width=8).pack(side="left")
        ttk.Label(af, text="% (可自填 20-100)").pack(side="left", padx=(8, 0))
        nb.add(page_appear, text="外观")

        page_items = ttk.Frame(nb)
        show_vars, color_vars, label_vars = {}, {}, {}
        ttk.Label(page_items, text="显示").grid(row=0, column=0, sticky="w", **style_pad)
        ttk.Label(page_items, text="颜色").grid(row=0, column=1, **style_pad)
        ttk.Label(page_items, text="自定义显示文本").grid(row=0, column=2, sticky="w", **style_pad)
        for i, key in enumerate(ITEM_ORDER):
            sv = tk.BooleanVar(value=self.cfg.show_item(key))
            show_vars[key] = sv
            ttk.Checkbutton(page_items, text=ITEM_LABELS[key], variable=sv).grid(
                row=i + 1, column=0, sticky="w", **style_pad)
            cv = tk.StringVar(value=self.cfg.get(f"custom_color_{key}"))
            color_vars[key] = cv
            cf = ttk.Frame(page_items)
            cf.grid(row=i + 1, column=1, **style_pad)
            base_hex = self.skin.colors.get(key, "#ffffff")
            btn = tk.Button(cf, text=" ■ ", bg=base_hex, fg="#000000", width=3, bd=1,
                            command=None)
            btn._color_var = cv
            btn._key = key
            btn._base_hex = base_hex
            if cv.get():
                btn.configure(bg=cv.get())
            btn.configure(command=lambda b=btn: self._pick_color(b, color_vars, win))
            btn.pack(side="left")
            rbtn = tk.Button(cf, text="默认", width=3,
                             command=lambda b=btn: self._reset_color(b, color_vars))
            rbtn.pack(side="left", padx=(2, 0))
            lv = tk.StringVar(value=self.cfg.get(f"custom_label_{key}"))
            label_vars[key] = lv
            ttk.Entry(page_items, textvariable=lv, width=12).grid(
                row=i + 1, column=2, sticky="w", **style_pad)
        nb.add(page_items, text="显示内容")

        page_fmt = ttk.Frame(nb)
        swap_var = tk.BooleanVar(value=self.cfg.get_bool("swap_up_down"))
        ttk.Checkbutton(page_fmt, text="交换上行/下行", variable=swap_var).grid(
            row=0, column=0, sticky="w", **style_pad)
        unit_var = tk.StringVar(value=self.cfg.get("unit"))
        ttk.Label(page_fmt, text="网速单位").grid(row=1, column=0, sticky="w", **style_pad)
        uf = ttk.Frame(page_fmt)
        uf.grid(row=1, column=1, sticky="w", **style_pad)
        ttk.Radiobutton(uf, text="字节 (KB/s)", variable=unit_var, value="byte").pack(side="left")
        ttk.Radiobutton(uf, text="比特 (Kbps)", variable=unit_var, value="bit").pack(side="left", padx=(12, 0))
        short_var = tk.BooleanVar(value=self.cfg.get_bool("speed_short", "1"))
        ttk.Checkbutton(page_fmt, text="速度短模式（KB/s 自动进位 MB/s）",
                        variable=short_var).grid(row=2, column=0, columnspan=2, sticky="w", **style_pad)
        hide_unit_var = tk.BooleanVar(value=self.cfg.get_bool("hide_unit"))
        ttk.Checkbutton(page_fmt, text="隐藏单位", variable=hide_unit_var).grid(
            row=3, column=0, sticky="w", **style_pad)
        hide_pct_var = tk.BooleanVar(value=self.cfg.get_bool("hide_percent"))
        ttk.Checkbutton(page_fmt, text="隐藏百分比", variable=hide_pct_var).grid(
            row=4, column=0, sticky="w", **style_pad)
        sep_var = tk.BooleanVar(value=self.cfg.get_bool("separate_space", "1"))
        ttk.Checkbutton(page_fmt, text="数值与单位间加空格", variable=sep_var).grid(
            row=5, column=0, columnspan=2, sticky="w", **style_pad)
        nb.add(page_fmt, text="显示格式")

        page_gen = ttk.Frame(nb)
        top_var = tk.BooleanVar(value=self.cfg.get_bool("topmost", "1"))
        lock_var = tk.BooleanVar(value=self.cfg.get_bool("locked"))
        fs_var = tk.BooleanVar(value=self.cfg.get_bool("fullscreen_hide"))
        auto_var = tk.BooleanVar(value=os.path.exists(AUTOSTART))
        notif_var = tk.BooleanVar(value=self.cfg.get_bool("notify_enable"))
        dc_var = tk.StringVar(value="无" if self.cfg.get("double_click") == "none" else "任务管理器")
        refresh_var = tk.StringVar(value=self.cfg.get("refresh"))
        nic_var = tk.StringVar(value=self.cfg.get("nic"))
        n_mem = tk.StringVar(value=self.cfg.get("notify_memory"))
        n_cpu = tk.StringVar(value=self.cfg.get("notify_cpu"))
        n_temp = tk.StringVar(value=self.cfg.get("notify_temp"))
        ttk.Checkbutton(page_gen, text="始终置顶", variable=top_var).grid(
            row=0, column=0, sticky="w", **style_pad)
        ttk.Checkbutton(page_gen, text="锁定位置（禁止拖动）", variable=lock_var).grid(
            row=0, column=1, sticky="w", **style_pad)
        ttk.Checkbutton(page_gen, text="全屏应用时隐藏挂件", variable=fs_var).grid(
            row=1, column=0, sticky="w", **style_pad)
        ttk.Checkbutton(page_gen, text="开机自启", variable=auto_var).grid(
            row=1, column=1, sticky="w", **style_pad)
        ttk.Label(page_gen, text="双击动作").grid(row=2, column=0, sticky="w", **style_pad)
        ttk.Combobox(page_gen, textvariable=dc_var, values=["任务管理器", "无"],
                     state="readonly", width=10).grid(row=2, column=1, sticky="w", **style_pad)
        ttk.Label(page_gen, text="刷新间隔(秒)").grid(row=3, column=0, sticky="w", **style_pad)
        ttk.Spinbox(page_gen, from_=0.5, to=5, increment=0.5, width=8,
                    textvariable=refresh_var).grid(row=3, column=1, sticky="w", **style_pad)
        ttk.Label(page_gen, text="监控网卡").grid(row=4, column=0, sticky="w", **style_pad)
        ttk.Combobox(page_gen, textvariable=nic_var, values=["auto"] + list_nics(),
                     state="readonly", width=10).grid(row=4, column=1, sticky="w", **style_pad)
        ttk.Checkbutton(page_gen, text="阈值提醒（超限文字变红）", variable=notif_var).grid(
            row=5, column=0, columnspan=2, sticky="w", **style_pad)
        tf = ttk.Frame(page_gen)
        tf.grid(row=6, column=0, columnspan=2, sticky="w", **style_pad)
        ttk.Label(tf, text="内存%").pack(side="left")
        ttk.Spinbox(tf, from_=10, to=100, width=4, textvariable=n_mem).pack(side="left", padx=(2, 8))
        ttk.Label(tf, text="CPU%").pack(side="left")
        ttk.Spinbox(tf, from_=10, to=100, width=4, textvariable=n_cpu).pack(side="left", padx=(2, 8))
        ttk.Label(tf, text="温度°C").pack(side="left")
        ttk.Spinbox(tf, from_=30, to=120, width=4, textvariable=n_temp).pack(side="left", padx=(2, 0))
        slot_var = tk.StringVar(
            value="Swap 占用" if self.cfg.get("gpu_slot") == "swap" else "GPU 利用率")
        ttk.Label(page_gen, text="显卡位显示").grid(row=7, column=0, sticky="w", **style_pad)
        ttk.Combobox(page_gen, textvariable=slot_var,
                     values=["GPU 利用率", "Swap 占用"],
                     state="readonly", width=12).grid(row=7, column=1, sticky="w", **style_pad)
        nb.add(page_gen, text="常规")

        def apply():
            self.cfg.set("skin", skin_var.get())
            self.cfg.set("layout", layout_var.get())
            try:
                sc = max(0.3, min(3.0, float(scale_var.get())))
            except (TypeError, ValueError):
                sc = 1.0
            self.cfg.set("scale", f"{sc:g}")
            try:
                al = max(20.0, min(100.0, float(alpha_var.get()))) / 100.0
            except (TypeError, ValueError):
                al = 0.8
            self.cfg.set("alpha", f"{al:.2f}")
            self.cfg.set("topmost", "1" if top_var.get() else "0")
            self.cfg.set("locked", "1" if lock_var.get() else "0")
            self.cfg.set("fullscreen_hide", "1" if fs_var.get() else "0")
            self.cfg.set("double_click", "none" if dc_var.get() == "无" else "taskmgr")
            self.cfg.set("refresh", refresh_var.get())
            self.cfg.set("nic", nic_var.get())
            self.cfg.set("gpu_slot", "swap" if slot_var.get() == "Swap 占用" else "gpu")
            self.cfg.set("notify_enable", "1" if notif_var.get() else "0")
            self.cfg.set("notify_memory", n_mem.get())
            self.cfg.set("notify_cpu", n_cpu.get())
            self.cfg.set("notify_temp", n_temp.get())
            self.cfg.set("swap_up_down", "1" if swap_var.get() else "0")
            self.cfg.set("unit", unit_var.get())
            self.cfg.set("speed_short", "1" if short_var.get() else "0")
            self.cfg.set("hide_unit", "1" if hide_unit_var.get() else "0")
            self.cfg.set("hide_percent", "1" if hide_pct_var.get() else "0")
            self.cfg.set("separate_space", "1" if sep_var.get() else "0")
            for key in ITEM_ORDER:
                self.cfg.set(f"show_{key}", "1" if show_vars[key].get() else "0")
                self.cfg.set(f"custom_color_{key}", color_vars[key].get())
                self.cfg.set(f"custom_label_{key}", label_vars[key].get())
            if auto_var.get():
                if not os.path.exists(AUTOSTART):
                    with open(AUTOSTART, "w") as f:
                        f.write("[Desktop Entry]\nType=Application\nName=Traffic Widget\n"
                                f"Name[zh_CN]=内存管理\nExec=/home/huawei/.local/bin/python3 "
                                f"{os.path.abspath(__file__)}\nTerminal=false\n"
                                "X-GNOME-Autostart-enabled=true\n")
            elif os.path.exists(AUTOSTART):
                os.remove(AUTOSTART)
            self.cfg.save()
            self._rebuild()
            self._place_in_workarea()
            self._topmost_var.set(top_var.get())
            self._locked_var.set(lock_var.get())
            self._autostart_var.set(auto_var.get())
            self._layout_var.set(self.layout)

        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(btns, text="取消", command=win.destroy).pack(side="right")
        ttk.Button(btns, text="应用", command=apply).pack(side="right", padx=(0, 6))
        ttk.Button(btns, text="确定", command=lambda: (apply(), win.destroy())).pack(side="right", padx=(0, 6))

    def _pick_color(self, btn, color_vars, parent):
        key = btn._key
        init = color_vars[key].get() or btn._base_hex
        res = colorchooser.askcolor(color=init, parent=parent,
                                    title=f"{ITEM_LABELS[key]} 颜色")
        if res and res[1]:
            color_vars[key].set(res[1])
            btn.configure(bg=res[1])

    def _reset_color(self, btn, color_vars):
        key = btn._key
        color_vars[key].set("")
        btn.configure(bg=btn._base_hex)

    def _open_taskmgr(self):
        subprocess.Popen(["ukui-system-monitor"])

    def _quit(self):
        self.cfg.save()
        self.sampler._save_today(force=True)
        self.destroy()


def main():
    lock_fp = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock_fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("traffic 已在运行，跳过重复启动")
        sys.exit(0)
    app = Widget()
    app._lock_fp = lock_fp
    app.mainloop()


if __name__ == "__main__":
    main()
