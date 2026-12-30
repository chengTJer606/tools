#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
视频转音频工具 - Linux 便携版
依赖: 系统 ffmpeg / ffprobe（或同目录下的 ffmpeg）
基于原 Windows 版改编，适配麒麟 ARM64 Linux
v1.1: 智能模式（无损优先）、码率封顶、并行转换、单文件实时进度
"""

import os
import re
import sys
import json
import time
import queue
import threading
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "视频转音频工具 v1.1 (Linux)"
VIDEO_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm",
    ".ts", ".m4v", ".mpg", ".mpeg", ".3gp", ".rmvb", ".rm",
    ".vob", ".ogv", ".mts", ".m2ts", ".f4v",
}

FORMATS = {
    "智能（推荐）":            ("smart", None),
    "MP3 320kbps":            ("mp3", 320),
    "MP3 192kbps":            ("mp3", 192),
    "MP3 128kbps":            ("mp3", 128),
    "MP3 64kbps（人声）":      ("mp3", 64),
    "M4A/AAC 192kbps（较慢）": ("m4a", 192),
    "M4A/AAC 128kbps（较慢）": ("m4a", 128),
    "WAV 无损 PCM（体积大）":  ("wav", None),
    "原流复制（最快/无损）":   ("copy", None),
}

SMART_COPY_CODECS = ("aac", "mp3", "opus", "alac", "flac", "vorbis", "mp2")
CODEC_TO_EXT = {
    "aac": "m4a", "mp3": "mp3", "opus": "opus", "alac": "m4a",
    "flac": "flac", "vorbis": "ogg", "mp2": "mp2", "ac3": "ac3",
    "eac3": "eac3", "dts": "dts", "pcm_s16le": "wav", "pcm_s24le": "wav",
    "pcm_f32le": "wav", "pcm_u8": "wav", "wmav2": "wma", "wmav1": "wma",
}

SUFFIX_DEFAULT = "_audio"
IS_WINDOWS = os.name == "nt"
CREATE_FLAGS = 0x08000000 if IS_WINDOWS else 0
CPU_COUNT = os.cpu_count() or 2
DEFAULT_PARALLEL = max(1, min(4, CPU_COUNT - 1))


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def locate_ffmpeg():
    for name in ("ffmpeg", "ffmpeg.exe"):
        local = os.path.join(app_dir(), name)
        if os.path.isfile(local) and os.access(local, os.X_OK):
            return local
    result = os.popen("command -v ffmpeg 2>/dev/null").read().strip()
    if result:
        return result
    return "ffmpeg"


def locate_ffprobe():
    for name in ("ffprobe", "ffprobe.exe"):
        local = os.path.join(app_dir(), name)
        if os.path.isfile(local) and os.access(local, os.X_OK):
            return local
    result = os.popen("command -v ffprobe 2>/dev/null").read().strip()
    if result:
        return result
    return "ffprobe"


def _sub_kwargs():
    kw = {}
    if IS_WINDOWS:
        kw["creationflags"] = CREATE_FLAGS
    return kw


_OMX_LOG_RE = re.compile(r"\d{2}:\d{2}:\d{2}\.\d{3}\s+\d+\s+\d+\s+\[LOG_[^\n]*\n?")


def _extract_json(text):
    if not text:
        return None
    cleaned = _OMX_LOG_RE.sub("", text)
    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(cleaned)):
        c = cleaned[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start:i + 1])
                except Exception:
                    return None
    return None


def probe_audio(ffp, src):
    try:
        cmd = [ffp, "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", "-select_streams", "a", src]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=60, **_sub_kwargs())
        data = _extract_json(p.stdout)
        if not isinstance(data, dict):
            return None
    except Exception:
        return None

    def _int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0

    def _float(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    streams = data.get("streams") or []
    if not streams:
        return None
    s = streams[0]
    fmt = data.get("format") or {}
    dur = _float(fmt.get("duration")) or _float(s.get("duration"))
    return {
        "codec": (s.get("codec_name") or "").lower(),
        "bit_rate": _int(s.get("bit_rate")),
        "container_bit_rate": _int(fmt.get("bit_rate")),
        "duration": dur,
        "channels": s.get("channels"),
        "sample_rate": s.get("sample_rate"),
    }


def build_plan(fmt_key, info):
    kind, kbps = FORMATS[fmt_key]
    dur = (info or {}).get("duration")
    if kind == "smart":
        if not info or not info.get("codec"):
            raise RuntimeError("未检测到音频流")
        codec = info["codec"]
        if codec in SMART_COPY_CODECS:
            ext = CODEC_TO_EXT.get(codec, "m4a")
            return {"mode": "copy", "ext": ext, "args": ["-c:a", "copy"],
                    "kbps": None, "note": f"智能·复制{codec}音轨",
                    "duration": dur}
        src_k = info.get("bit_rate", 0) // 1000
        k = max(48, min(192, src_k)) if src_k else 192
        note = f"智能·MP3 {k}k"
        if src_k and k < 192:
            note += "(按源码率封顶)"
        return {"mode": "encode", "ext": "mp3",
                "args": ["-c:a", "libmp3lame", "-ac", "2", "-b:a", f"{k}k"],
                "kbps": k, "note": note, "duration": dur}
    if kind == "copy":
        codec = (info or {}).get("codec") or ""
        ext = CODEC_TO_EXT.get(codec)
        if not ext:
            raise RuntimeError(
                f"源音轨编码 {codec or '未知'} 不适合原流复制，请改用「智能」或 MP3/AAC")
        return {"mode": "copy", "ext": ext, "args": ["-c:a", "copy"],
                "kbps": None, "note": f"原流复制({codec})", "duration": dur}
    if kind == "wav":
        return {"mode": "encode", "ext": "wav", "args": ["-c:a", "pcm_s16le"],
                "kbps": None, "note": "WAV 无损", "duration": dur}

    src_k = (info or {}).get("bit_rate", 0) // 1000
    eff = kbps
    capped = False
    if kbps and src_k and 32 <= src_k < kbps:
        eff = src_k
        capped = True
    if kind == "mp3":
        args = ["-c:a", "libmp3lame", "-ac", "2", "-b:a", f"{eff}k"]
        note = f"MP3 {eff}k"
    else:
        args = ["-c:a", "aac", "-b:a", f"{eff}k"]
        note = f"AAC {eff}k"
    if capped:
        note += f"(源{src_k}k封顶)"
    return {"mode": "encode", "ext": kind, "args": args,
            "kbps": eff, "note": note, "duration": dur}


def estimate_size(plan, info):
    dur = (info or {}).get("duration")
    if not dur:
        return None
    if plan["mode"] == "copy":
        br = (info or {}).get("bit_rate") or 0
        return br / 8.0 * dur if br else None
    if plan["ext"] == "wav":
        try:
            sr = int((info or {}).get("sample_rate") or 44100)
        except (TypeError, ValueError):
            sr = 44100
        try:
            ch = int((info or {}).get("channels") or 2)
        except (TypeError, ValueError):
            ch = 2
        return sr * 2 * ch * float(dur)
    if plan["kbps"]:
        return plan["kbps"] * 1000 / 8.0 * dur
    return None


def convert_file(ff, src, out_path, plan, on_progress=None):
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats",
           "-progress", "pipe:1", "-i", src, "-vn", "-map", "0:a:0"] \
        + plan["args"] + [out_path]
    kwargs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                  universal_newlines=True)
    if IS_WINDOWS:
        kwargs["creationflags"] = CREATE_FLAGS
    proc = subprocess.Popen(cmd, **kwargs)

    err_lines = []

    def _pump_err():
        for line in proc.stderr:
            if len(err_lines) < 300:
                err_lines.append(line.rstrip())

    err_thread = threading.Thread(target=_pump_err, daemon=True)
    err_thread.start()

    dur = plan.get("duration") or 0
    last_pct = -1.0
    for line in proc.stdout:
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, val = line.partition("=")
        if key == "out_time_ms" and val.isdigit() and dur and on_progress:
            pct = min(100.0, int(val) / 1e6 / dur * 100.0)
            if pct - last_pct >= 1.0:
                last_pct = pct
                on_progress(pct)
    proc.wait()
    err_thread.join(timeout=5)
    err_text = "\n".join(e for e in err_lines if e)
    return proc.returncode, err_text


def fmt_size(n):
    if n is None:
        return ""
    try:
        f = float(n)
    except Exception:
        return ""
    for u in ["B", "KB", "MB", "GB"]:
        if f < 1024:
            return f"{f:.1f} {u}"
        f /= 1024
    return f"{f:.1f} TB"


def fmt_dur(sec):
    if sec is None or sec < 0:
        return ""
    if sec < 60:
        return f"{sec:.1f} 秒"
    total = int(sec)
    m, s = divmod(total, 60)
    if m < 60:
        return f"{m:02d}:{s:02d}"
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


class VideoToAudioApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1060x680")
        self.root.minsize(920, 560)

        self.tasks = []
        self.task_lock = threading.Lock()
        self.msg_queue = queue.Queue()
        self.running = False
        self.worker_thread = None
        self.total_start = None
        self.total_end = None

        self.suffix_var = tk.StringVar(value=SUFFIX_DEFAULT)
        self.format_var = tk.StringVar(value="智能（推荐）")
        self.delete_var = tk.BooleanVar(value=False)
        self.parallel_var = tk.IntVar(value=DEFAULT_PARALLEL)

        self._build_ui()
        self._poll_messages()
        self._tick_total()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 6}

        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        ttk.Button(top, text="选择视频文件…", command=self.pick_files).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="选择文件夹（批量）…", command=self.pick_folder).pack(side="left", padx=6)
        ttk.Button(top, text="移除选中", command=self.remove_selected).pack(side="left", padx=6)
        ttk.Button(top, text="清空列表", command=self.clear_list).pack(side="left", padx=6)

        list_frame = ttk.LabelFrame(self.root, text="任务列表")
        list_frame.pack(fill="both", expand=True, **pad)

        cols = ("file", "status", "src_size", "out_size", "elapsed")
        self.tree = ttk.Treeview(list_frame, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("file", text="视频文件")
        self.tree.heading("status", text="状态")
        self.tree.heading("src_size", text="原视频大小")
        self.tree.heading("out_size", text="输出音频大小")
        self.tree.heading("elapsed", text="处理耗时")
        self.tree.column("file", width=420, anchor="w")
        self.tree.column("status", width=180, anchor="center")
        self.tree.column("src_size", width=110, anchor="e")
        self.tree.column("out_size", width=120, anchor="e")
        self.tree.column("elapsed", width=100, anchor="center")
        vsb = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.tag_configure("done", foreground="#2e7d32")
        self.tree.tag_configure("fail", foreground="#c62828")
        self.tree.tag_configure("run",  foreground="#1565c0")
        self.tree.tag_configure("wait", foreground="#616161")

        opt = ttk.LabelFrame(self.root, text="输出参数")
        opt.pack(fill="x", **pad)
        ttk.Label(opt, text="音频格式：").grid(row=0, column=0, sticky="w", padx=6, pady=8)
        ttk.Combobox(opt, textvariable=self.format_var, values=list(FORMATS.keys()),
                     state="readonly", width=24).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(opt, text="文件名后缀：").grid(row=0, column=2, sticky="w", padx=(20, 6))
        ttk.Entry(opt, textvariable=self.suffix_var, width=12).grid(row=0, column=3, sticky="w")
        ttk.Label(opt, text="(原名 + 后缀 + .扩展名)", foreground="#666").grid(
            row=0, column=4, sticky="w", padx=6)

        ttk.Label(opt, text="并行任务数：").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        ttk.Spinbox(opt, from_=1, to=max(1, CPU_COUNT), width=4,
                    textvariable=self.parallel_var).grid(row=1, column=1, sticky="w")
        ttk.Label(opt, text=f"(本机 {CPU_COUNT} 核；批量转换时并行可大幅提速)",
                  foreground="#666").grid(row=1, column=2, columnspan=3, sticky="w", padx=6)

        ttk.Label(opt, text="智能模式：源音轨已是 AAC/MP3 等通用编码时直接无损复制（秒级完成、体积必小于源），"
                            "否则自动转为不高于源码率的 MP3。", foreground="#555").grid(
            row=2, column=0, columnspan=5, sticky="w", padx=6, pady=4)
        ttk.Checkbutton(
            opt, text="转换成功后删除原视频（不可撤销，请谨慎勾选）",
            variable=self.delete_var
        ).grid(row=3, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 4))
        ttk.Label(opt, text="输出位置：与输入文件相同的目录", foreground="#555").grid(
            row=4, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 8))

        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", **pad)
        self.progress = ttk.Progressbar(bottom, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.start_btn = ttk.Button(bottom, text="▶  开始转换", command=self.start)
        self.start_btn.pack(side="right", padx=(8, 0))

        self.status_var = tk.StringVar(value="就绪。请选择视频文件或文件夹。  |  总用时：00:00")
        ttk.Label(self.root, textvariable=self.status_var, anchor="w", relief="sunken").pack(
            fill="x", side="bottom")

    def pick_files(self):
        paths = filedialog.askopenfilenames(
            title="选择一个或多个视频",
            filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.webm *.ts *.m4v "
                                 "*.mpg *.mpeg *.3gp *.rmvb *.rm *.vob *.ogv *.mts *.m2ts *.f4v"),
                       ("所有文件", "*")],
        )
        if paths:
            self._add_files(paths)

    def pick_folder(self):
        folder = filedialog.askdirectory(title="选择一个文件夹（会递归读取子文件夹中的视频）")
        if not folder:
            return
        found = []
        for dirpath, _d, files in os.walk(folder):
            for f in files:
                if os.path.splitext(f)[1].lower() in VIDEO_EXTS:
                    found.append(os.path.join(dirpath, f))
        if not found:
            messagebox.showinfo("提示", "该文件夹下未找到任何视频文件。")
            return
        self._add_files(found)

    def _add_files(self, files):
        with self.task_lock:
            existing = {t["src"] for t in self.tasks}
            for f in files:
                if f in existing:
                    continue
                try:
                    size = os.path.getsize(f)
                except Exception:
                    size = None
                self.tasks.append({
                    "src": f,
                    "status": "等待",
                    "src_size": size,
                    "out_size": None,
                    "elapsed": None,
                    "started_at": None,
                    "iid": None,
                    "msg": "",
                })
        self._refresh_tree()
        self._set_status(f"已加入 {len(files)} 个视频，等待开始。")

    def clear_list(self):
        if self.running:
            messagebox.showwarning("提示", "正在转换中，无法清空。")
            return
        with self.task_lock:
            self.tasks.clear()
        self._refresh_tree()
        self.progress["value"] = 0
        self.total_start = None
        self.total_end = None
        self._set_status("列表已清空。")

    def remove_selected(self):
        if self.running:
            messagebox.showwarning("提示", "正在转换中，无法修改列表。")
            return
        sel = set(self.tree.selection())
        if not sel:
            return
        with self.task_lock:
            self.tasks = [t for t in self.tasks if t["iid"] not in sel]
        self._refresh_tree()

    def _refresh_tree(self):
        for iid in list(self.tree.get_children()):
            self.tree.delete(iid)
        with self.task_lock:
            for t in self.tasks:
                iid = self.tree.insert(
                    "", "end",
                    values=self._row_values(t),
                    tags=(self._tag_for(t["status"]),))
                t["iid"] = iid

    @staticmethod
    def _row_values(t):
        return (
            t["src"],
            t["status"],
            fmt_size(t.get("src_size")),
            fmt_size(t.get("out_size")),
            fmt_dur(t.get("elapsed")),
        )

    @staticmethod
    def _tag_for(status):
        for key, tag in (("转换中", "run"), ("完成", "done"), ("失败", "fail")):
            if status.startswith(key):
                return tag
        return "wait"

    def start(self):
        if self.running:
            return
        with self.task_lock:
            todo = list(self.tasks)
        if not todo:
            messagebox.showinfo("提示", "请先选择视频。")
            return
        suffix = self.suffix_var.get().strip()
        if not suffix:
            messagebox.showwarning("提示", "请填写文件名后缀（不可为空）。")
            return
        fmt_key = self.format_var.get()
        if fmt_key not in FORMATS:
            messagebox.showwarning("提示", "请选择有效的音频格式。")
            return
        try:
            parallel = max(1, min(8, int(self.parallel_var.get())))
        except Exception:
            parallel = DEFAULT_PARALLEL

        delete_original = self.delete_var.get()
        if delete_original:
            if not messagebox.askyesno(
                "确认删除原视频",
                "你已勾选「转换成功后删除原视频」。\n\n"
                "每个视频成功转出音频后，其原视频会被永久删除（不可恢复）。\n\n"
                "确定继续吗？",
                icon="warning", default="no",
            ):
                return

        self.running = True
        self.start_btn.config(state="disabled")
        self._set_status("正在探测音频流…")

        ffp = locate_ffprobe()
        infos = {}
        with ThreadPoolExecutor(max_workers=min(8, CPU_COUNT)) as ex:
            futs = {ex.submit(probe_audio, ffp, t["src"]): t for t in todo}
            for fu in as_completed(futs):
                task = futs[fu]
                try:
                    infos[task["src"]] = fu.result()
                except Exception:
                    infos[task["src"]] = None

        jobs = []
        est_total = 0.0
        src_total = 0
        for t in todo:
            info = infos.get(t["src"])
            try:
                plan = build_plan(fmt_key, info)
            except Exception as e:
                plan = None
                jobs.append((t, None, info, str(e)[:200]))
                continue
            jobs.append((t, plan, info, ""))
            est = estimate_size(plan, info)
            if est and t["src_size"]:
                est_total += est
                src_total += t["src_size"]

        warn_lines = []
        if est_total and src_total and est_total > src_total:
            warn_lines.append(
                f"预计输出音频总大小约 {fmt_size(est_total)}，将超过输入视频总大小 {fmt_size(src_total)}。\n"
                "（源音轨码率偏低时，固定码率重编码的输出可能比源视频大，属正常现象；\n"
                "改用「智能（推荐）」或「原流复制」可避免。）")
        if fmt_key.startswith("WAV") and est_total > 1024 ** 3:
            warn_lines.append(
                f"WAV 为未压缩 PCM，预计输出约 {fmt_size(est_total)}，体积非常大。")
        if warn_lines:
            if not messagebox.askyesno(
                    "开始前确认", "\n\n".join(warn_lines) + "\n\n仍然继续吗？",
                    icon="warning", default="no"):
                self.running = False
                self.start_btn.config(state="normal")
                self._set_status("已取消。")
                return

        if all(p is None for _t, p, _i, _e in jobs):
            self.running = False
            self.start_btn.config(state="normal")
            errs = "\n".join(f"• {os.path.basename(t['src'])}\n    → {e}"
                             for t, _p, _i, e in jobs if e)
            messagebox.showerror("无法开始", "所有任务均无法提取音频：\n\n" + errs)
            self._set_status("已取消。")
            return

        self.progress["value"] = 0
        self.progress["maximum"] = len(todo)
        self.total_start = time.time()
        self.total_end = None

        self.worker_thread = threading.Thread(
            target=self._worker,
            args=(jobs, suffix, delete_original, parallel),
            daemon=True,
        )
        self.worker_thread.start()

    def _worker(self, jobs, suffix, delete_original, parallel):
        ff = locate_ffmpeg()
        total = len(jobs)
        ok = fail = 0
        fail_details = []
        lock = threading.Lock()

        def run_one(idx, task, plan, info, pre_err):
            src = task["src"]
            start_t = time.time()
            self.msg_queue.put(("start", task, idx, total))
            try:
                if plan is None:
                    raise RuntimeError(pre_err or "无法制定转换方案")
                base = os.path.splitext(os.path.basename(src))[0]
                dirname = os.path.dirname(src)
                out_path = os.path.join(dirname, f"{base}{suffix}.{plan['ext']}")
                if os.path.abspath(out_path) == os.path.abspath(src):
                    out_path = os.path.join(dirname, f"{base}{suffix}_audio.{plan['ext']}")

                def on_progress(pct):
                    self.msg_queue.put(("prog", task, pct))

                code, err = convert_file(ff, src, out_path, plan, on_progress)
                if code != 0:
                    last = err.strip().splitlines()[-1] if err.strip() else f"ffmpeg 退出码 {code}"
                    raise RuntimeError(last[:200])
                if not os.path.isfile(out_path):
                    raise RuntimeError("输出文件未生成")

                out_size = os.path.getsize(out_path)
                elapsed = max(0.001, time.time() - start_t)
                dur = plan.get("duration")
                speed = f"{dur / elapsed:.0f}x" if dur else ""
                return ("ok", task, out_size, elapsed, plan, speed)
            except Exception as e:
                elapsed = time.time() - start_t
                return ("fail", task, elapsed, str(e)[:240])

        with ThreadPoolExecutor(max_workers=parallel) as ex:
            futs = [ex.submit(run_one, i, t, p, inf, e)
                    for i, (t, p, inf, e) in enumerate(jobs)]
            for fu in as_completed(futs):
                r = fu.result()
                with lock:
                    if r[0] == "ok":
                        _, task, out_size, elapsed, plan, speed = r
                        del_note = ""
                        if delete_original:
                            try:
                                os.remove(task["src"])
                                del_note = "（原视频已删除）"
                            except Exception as ex_:
                                del_note = f"（删除原视频失败：{ex_}）"
                        ok += 1
                        self.msg_queue.put(("done", task, out_size, elapsed, plan, speed, del_note))
                    else:
                        _, task, elapsed, err_msg = r
                        fail += 1
                        fail_details.append(f"• {os.path.basename(task['src'])}\n    → {err_msg}")
                        self.msg_queue.put(("fail", task, elapsed, err_msg))
                self.msg_queue.put(("progress", ok + fail))

        self.msg_queue.put(("finish", ok, fail, fail_details))

    def _poll_messages(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]
                if kind == "start":
                    _k, task, idx, total = msg
                    with self.task_lock:
                        task["status"] = "转换中 0%"
                        task["started_at"] = time.time()
                        task["elapsed"] = 0.0
                        task["out_size"] = None
                        task["msg"] = ""
                    self._update_row(task)
                    self._set_status(f"({idx + 1}/{total}) 正在转换：{os.path.basename(task['src'])}")
                elif kind == "prog":
                    _k, task, pct = msg
                    with self.task_lock:
                        if task["status"].startswith("转换中"):
                            task["status"] = f"转换中 {pct:.0f}%"
                    self._update_row(task)
                elif kind == "done":
                    _k, task, out_size, elapsed, plan, speed, del_note = msg
                    status = f"完成·{plan['note']}"
                    if speed:
                        status += f"·{speed}"
                    if task["src_size"] and out_size > task["src_size"]:
                        status += "·输出大于源"
                    status += del_note
                    with self.task_lock:
                        task["status"] = status
                        task["out_size"] = out_size
                        task["elapsed"] = elapsed
                    self._update_row(task)
                elif kind == "fail":
                    _k, task, elapsed, err = msg
                    with self.task_lock:
                        task["status"] = "失败"
                        task["elapsed"] = elapsed
                        task["out_size"] = None
                        task["msg"] = err
                    self._update_row(task)
                elif kind == "progress":
                    self.progress["value"] = msg[1]
                elif kind == "finish":
                    _k, ok, fail, details = msg
                    self.total_end = time.time()
                    self.running = False
                    self.start_btn.config(state="normal")
                    self._set_status(f"全部完成：成功 {ok}，失败 {fail}")
                    if details:
                        messagebox.showwarning(
                            "部分任务失败",
                            "以下视频转换失败：\n\n" + "\n".join(details)
                        )
        except queue.Empty:
            pass
        self.root.after(80, self._poll_messages)

    def _update_row(self, task):
        iid = task.get("iid")
        if not iid or not self.tree.exists(iid):
            return
        self.tree.item(
            iid,
            values=self._row_values(task),
            tags=(self._tag_for(task["status"]),),
        )

    def _elapsed_total(self):
        if self.total_start is None:
            return 0
        end = self.total_end if self.total_end is not None else time.time()
        return end - self.total_start

    def _set_status(self, text):
        self.status_var.set(f"{text}  |  总用时：{fmt_dur(self._elapsed_total())}")

    def _tick_total(self):
        if self.running and self.total_end is None:
            with self.task_lock:
                running = [t for t in self.tasks if t["status"].startswith("转换中")]
                for t in running:
                    if t["started_at"]:
                        t["elapsed"] = time.time() - t["started_at"]
                        self._update_row(t)
            cur = self.status_var.get()
            idx = cur.rfind("  |  总用时：")
            base = cur[:idx] if idx >= 0 else cur
            self.status_var.set(f"{base}  |  总用时：{fmt_dur(self._elapsed_total())}")
        self.root.after(500, self._tick_total)


def main():
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("clam")
    except Exception:
        pass
    VideoToAudioApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
