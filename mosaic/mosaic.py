#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mosaic.py —— 简易批量图片马赛克工具（tkinter + Pillow，系统 Python 自带，零额外安装）

用法：
    python3 mosaic.py <图片目录>              # 批量处理目录下所有图片
    python3 mosaic.py a.png b.jpg ...         # 只处理指定文件

操作：
    鼠标左键拖拽      画框，松开立即看到马赛克效果（可画多个框）
    鼠标滚轮          以鼠标为中心缩放图片（只影响显示，不影响打码精度）
    鼠标右键 / Ctrl+Z 撤销上一个框
    C                 清空当前图全部框
    空格 / 回车        打码保存并跳到下一张
                       （首次覆盖前自动把原图备份到 图片所在目录/_backup_original/）
    N / 右方向键       不打码，直接跳到下一张
    + / -             调整马赛克粒度（数值越大色块越大、越糊）
    Q / Esc           退出
"""
import shutil
import sys
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageTk

IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
BACKUP_DIRNAME = "_backup_original"
DEFAULT_BLOCK = 12      # 马赛克色块大小（原图像素）
MIN_SCALE_RATIO = 0.3   # 最小缩放 = fit 的 0.3 倍
MAX_SCALE = 8.0         # 最大缩放（相对原图）
ZOOM_FACTOR = 1.15      # 每格滚轮缩放倍率


def apply_mosaic(img: Image.Image, box, block: int = DEFAULT_BLOCK) -> Image.Image:
    """对 img 中 box=(x0, y0, x1, y1) 区域就地像素化。box 为 img 自身坐标。"""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, x1), min(img.height, y1)
    w, h = x1 - x0, y1 - y0
    if w < 2 or h < 2:
        return img
    region = img.crop((x0, y0, x1, y1))
    pixelated = region.resize((max(1, w // block), max(1, h // block)), Image.BILINEAR)
    pixelated = pixelated.resize((w, h), Image.NEAREST)
    img.paste(pixelated, (x0, y0))
    return img


def save_image(img: Image.Image, path: Path):
    """按原格式保存；JPEG 不支持透明通道，需转 RGB。"""
    if path.suffix.lower() in {".jpg", ".jpeg"} and img.mode != "RGB":
        img = img.convert("RGB")
    img.save(path)


def collect_images(args) -> list:
    files = []
    for a in args:
        p = Path(a)
        if p.is_dir():
            files.extend(
                f for f in sorted(p.iterdir())
                if f.is_file() and f.suffix.lower() in IMG_EXTS
            )
        elif p.is_file() and p.suffix.lower() in IMG_EXTS:
            files.append(p)
    return files


class MosaicApp:
    def __init__(self, root: tk.Tk, files: list):
        self.root = root
        self.files = files
        self.idx = 0
        self.block = DEFAULT_BLOCK

        self.img = None          # 原图（PIL，保持干净，预览不污染它）
        self.fit = 1.0           # 适应窗口时的缩放
        self.scale = 1.0         # 当前显示缩放（显示尺寸 = 原图 * scale）
        self.boxes = []          # 原图坐标 [(x0,y0,x1,y1), ...]
        self.start = None        # 拖拽起点（canvas 坐标）
        self.cur_rect = None
        self._render_pending = False

        root.title("mosaic - 批量马赛克工具")
        self.info = tk.Label(root, text="", anchor="w", justify="left",
                             font=("sans-serif", 10))
        self.info.pack(fill="x", padx=8, pady=(6, 0))

        frame = tk.Frame(root)
        frame.pack(expand=True, fill="both", padx=8, pady=8)
        self.canvas = tk.Canvas(frame, highlightthickness=0, cursor="crosshair",
                                bg="#808080")
        self.hbar = tk.Scrollbar(frame, orient="horizontal", command=self._on_xview)
        self.vbar = tk.Scrollbar(frame, orient="vertical", command=self._on_yview)
        self.canvas.configure(xscrollcommand=self.hbar.set,
                              yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.hint = tk.Label(
            root,
            text="左键拖框（松手即打码） | 滚轮=缩放 | 右键/Ctrl+Z 撤框 | C 清空 | 空格=保存并下一张 | N=跳过 | +/- 调粒度 | Q 退出",
            anchor="w", font=("sans-serif", 9), fg="#555555")
        self.hint.pack(fill="x", padx=8, pady=(0, 6))

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-3>", lambda e: self.undo_box())
        self.canvas.bind("<Button-4>", self.on_zoom)      # X11 滚轮上
        self.canvas.bind("<Button-5>", self.on_zoom)      # X11 滚轮下
        self.canvas.bind("<MouseWheel>", self.on_zoom)    # 其他平台
        self.canvas.bind("<Configure>", lambda e: self.schedule_render())
        root.bind("<Control-z>", lambda e: self.undo_box())
        root.bind("<Key-c>", lambda e: self.clear_boxes())
        root.bind("<Key-C>", lambda e: self.clear_boxes())
        root.bind("<space>", lambda e: self.save_and_next())
        root.bind("<Return>", lambda e: self.save_and_next())
        root.bind("<Key-n>", lambda e: self.next_image(skipped=True))
        root.bind("<Key-N>", lambda e: self.next_image(skipped=True))
        root.bind("<Right>", lambda e: self.next_image(skipped=True))
        root.bind("<Key-q>", lambda e: root.destroy())
        root.bind("<Key-Q>", lambda e: root.destroy())
        root.bind("<Escape>", lambda e: root.destroy())
        root.bind("<plus>", lambda e: self.adjust_block(2))
        root.bind("<equal>", lambda e: self.adjust_block(2))
        root.bind("<minus>", lambda e: self.adjust_block(-2))
        root.bind("<KP_Add>", lambda e: self.adjust_block(2))
        root.bind("<KP_Subtract>", lambda e: self.adjust_block(-2))

        self.load_current()

    # ---------- 视口渲染（只渲染可见区域，恒定开销） ----------
    def schedule_render(self):
        if not self._render_pending:
            self._render_pending = True
            self.root.after_idle(self._do_render)

    def _do_render(self):
        self._render_pending = False
        if self.img is None:
            return
        scale = self.scale
        self.canvas.update_idletasks()
        vw = max(2, self.canvas.winfo_width())
        vh = max(2, self.canvas.winfo_height())
        W = self.img.width * scale
        H = self.img.height * scale
        # 视口可见范围（canvas 坐标），并夹紧到图片范围
        cx0 = min(max(self.canvas.canvasx(0), 0.0), W - 1)
        cy0 = min(max(self.canvas.canvasy(0), 0.0), H - 1)
        cx1 = min(max(self.canvas.canvasx(vw), 1.0), W)
        cy1 = min(max(self.canvas.canvasy(vh), 1.0), H)
        if cx1 - cx0 < 2 or cy1 - cy0 < 2:
            return
        # 对应原图坐标（整像素裁剪）
        ox0, oy0 = int(cx0 / scale), int(cy0 / scale)
        ox1 = min(self.img.width, int(cx1 / scale) + 1)
        oy1 = min(self.img.height, int(cy1 / scale) + 1)
        # 裁剪可见区域 -> 放大到显示尺寸
        disp = self.img.crop((ox0, oy0, ox1, oy1))
        disp = disp.resize((max(1, int(disp.width * scale)),
                            max(1, int(disp.height * scale))), Image.BILINEAR)
        # 即时预览：只处理与可见区域相交的框
        block_disp = max(1, round(self.block * scale))
        for box in self.boxes:
            ix0, iy0 = max(box[0], ox0), max(box[1], oy0)
            ix1, iy1 = min(box[2], ox1), min(box[3], oy1)
            if ix1 - ix0 < 2 or iy1 - iy0 < 2:
                continue
            apply_mosaic(disp, ((ix0 - ox0) * scale, (iy0 - oy0) * scale,
                                (ix1 - ox0) * scale, (iy1 - oy0) * scale),
                         block_disp)
        self.tkimg = ImageTk.PhotoImage(disp)
        self.canvas.delete("img")
        self.canvas.create_image(ox0 * scale, oy0 * scale, anchor="nw",
                                 image=self.tkimg, tags="img")
        # 绿框标记已打码区域（全量坐标，canvas 自行裁剪）
        self.canvas.delete("boxmark")
        for box in self.boxes:
            x0, y0, x1, y1 = (v * scale for v in box)
            self.canvas.create_rectangle(x0, y0, x1, y1,
                                         outline="#00C853", width=2,
                                         tags="boxmark")
        self.refresh_info()

    def load_current(self):
        path = self.files[self.idx]
        self.img = Image.open(path)
        self.img.load()
        self.boxes = []
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        max_w, max_h = int(screen_w * 0.90), int(screen_h * 0.78)
        self.fit = min(max_w / self.img.width, max_h / self.img.height, 1.0)
        self.scale = self.fit
        # 初始窗口刚好装下图片（不超过屏幕 95%）
        win_w = min(int(self.img.width * self.scale) + 60, int(screen_w * 0.95))
        win_h = min(int(self.img.height * self.scale) + 120, int(screen_h * 0.95))
        self.root.geometry(f"{win_w}x{win_h}")
        self.canvas.config(scrollregion=(
            0, 0, self.img.width * self.scale, self.img.height * self.scale))
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self.schedule_render()

    def refresh_info(self, msg=""):
        if self.img is None:
            return
        path = self.files[self.idx]
        base = (f"[{self.idx + 1}/{len(self.files)}] {path.name}  "
                f"{self.img.width}x{self.img.height}  缩放 {int(self.scale * 100)}%"
                f"  |  框: {len(self.boxes)}  |  粒度: {self.block}")
        self.info.config(text=base + (f"  |  {msg}" if msg else ""))

    # ---------- 滚动条联动重渲染 ----------
    def _on_xview(self, *args):
        self.canvas.xview(*args)
        self.schedule_render()

    def _on_yview(self, *args):
        self.canvas.yview(*args)
        self.schedule_render()

    # ---------- 框选 ----------
    def on_press(self, event):
        if self.img is None:
            return
        self.start = (self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        self.cur_rect = self.canvas.create_rectangle(
            *self.start, *self.start, outline="#FF3333", width=2)

    def on_drag(self, event):
        if self.start and self.cur_rect:
            self.canvas.coords(
                self.cur_rect, self.start[0], self.start[1],
                self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))

    def on_release(self, event):
        if not self.start:
            return
        x0, y0 = self.start
        x1 = self.canvas.canvasx(event.x)
        y1 = self.canvas.canvasy(event.y)
        self.start = None
        if self.cur_rect:
            self.canvas.delete(self.cur_rect)
            self.cur_rect = None
        if abs(x1 - x0) < 4 or abs(y1 - y0) < 4:  # 误触
            return
        # canvas 坐标 -> 原图坐标（缩放不影响打码精度）
        box = (min(x0, x1) / self.scale, min(y0, y1) / self.scale,
               max(x0, x1) / self.scale, max(y0, y1) / self.scale)
        self.boxes.append(box)
        self.schedule_render()  # 松手立即显示马赛克效果

    # ---------- 滚轮缩放（锚点跟随鼠标） ----------
    def on_zoom(self, event):
        if self.img is None:
            return
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            factor = ZOOM_FACTOR
        elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
            factor = 1 / ZOOM_FACTOR
        else:
            return
        new = min(MAX_SCALE, max(self.fit * MIN_SCALE_RATIO,
                                 self.scale * factor))
        if abs(new - self.scale) < 1e-9:
            return
        # 鼠标位置对应的原图坐标（锚点）
        ax = self.canvas.canvasx(event.x) / self.scale
        ay = self.canvas.canvasy(event.y) / self.scale
        self.scale = new
        W = self.img.width * self.scale
        H = self.img.height * self.scale
        self.canvas.config(scrollregion=(0, 0, W, H))
        # 缩放后让锚点回到鼠标位置
        vx = ax * self.scale - event.x
        vy = ay * self.scale - event.y
        if W > 0:
            self.canvas.xview_moveto(min(max(vx / W, 0.0), 1.0))
        if H > 0:
            self.canvas.yview_moveto(min(max(vy / H, 0.0), 1.0))
        self.schedule_render()

    # ---------- 框管理 ----------
    def undo_box(self):
        if self.img is not None and self.boxes:
            self.boxes.pop()
            self.schedule_render()
            self.refresh_info("已撤销上一个框")

    def clear_boxes(self):
        if self.img is None:
            return
        self.boxes.clear()
        self.schedule_render()
        self.refresh_info("已清空全部框")

    def adjust_block(self, delta):
        if self.img is None:
            return
        self.block = max(4, min(60, self.block + delta))
        self.schedule_render()  # 粒度变化即时反映到预览
        self.refresh_info()

    # ---------- 保存与翻页 ----------
    def save_and_next(self):
        if self.img is None:
            return
        if not self.boxes:
            self.next_image(skipped=True)
            return
        path = self.files[self.idx]
        backup_dir = path.parent / BACKUP_DIRNAME
        backup = backup_dir / path.name
        if not backup.exists():
            backup_dir.mkdir(exist_ok=True)
            shutil.copy2(path, backup)
        # 对原图按原图坐标打码（与预览路径分离，保证精度）
        img = Image.open(path)
        img.load()
        for box in self.boxes:
            apply_mosaic(img, box, self.block)
        save_image(img, path)
        self.refresh_info("已打码保存")
        self.next_image()

    def next_image(self, skipped=False):
        if self.idx + 1 >= len(self.files):
            self.img = None
            self.canvas.delete("all")
            self.tkimg = None
            self.canvas.create_text(
                10, 10, anchor="nw", text="全部处理完成，可以关闭窗口",
                font=("sans-serif", 14), fill="#FFFFFF")
            self.info.config(text=f"[{len(self.files)}/{len(self.files)}] 完成")
            self.hint.config(text="")
            return
        self.idx += 1
        self.load_current()
        if skipped:
            self.refresh_info("已跳过（未修改）")


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)
    files = collect_images(args)
    if not files:
        print("未找到图片文件")
        sys.exit(1)
    root = tk.Tk()
    MosaicApp(root, files)
    root.mainloop()


if __name__ == "__main__":
    main()
