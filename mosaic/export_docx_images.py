#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_docx_images.py —— 从 docx 导出全部图片，并生成「图片 ↔ 图注」对照表

用法：
    python3 export_docx_images.py <docx路径> <输出目录>

说明：
    - docx 本质是 zip，图片都在 word/media/ 下，本脚本原样导出（不压缩、不改名）
    - 同时在输出目录生成 image-map.txt：按图片在文档中出现的顺序列出，
      并尽量配对紧随其后的「图 x-x ...」图注，方便定位每张图属于哪一页
"""
import re
import sys
import zipfile
from pathlib import Path

from PIL import Image


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    docx, outdir = Path(sys.argv[1]), Path(sys.argv[2])
    if not docx.is_file():
        print(f"文件不存在: {docx}")
        sys.exit(1)
    outdir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(docx) as z:
        # rId -> media 文件名
        rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
        rid_map = dict(re.findall(r'Id="(rId\d+)"[^>]*Target="media/([^"]+)"', rels))
        # document.xml 中图片出现顺序 + 全部文本段落
        doc = z.read("word/document.xml").decode("utf-8")
        tokens = re.findall(
            r'r:embed="(rId\d+)"|<w:t[^>]*>([^<]*)</w:t>', doc)
        # 导出 media 下所有图片（原字节，不经过 PIL，避免任何重编码）
        exported = {}
        for name in z.namelist():
            if name.startswith("word/media/") and not name.endswith("/"):
                data = z.read(name)
                fname = Path(name).name
                (outdir / fname).write_bytes(data)
                exported[fname] = len(data)

    # 按文档顺序排图片，并配对紧随的图注
    order, captions, pending = [], {}, None
    for rid, text in tokens:
        if rid and rid in rid_map:
            pending = rid_map[rid]
            if pending not in order:
                order.append(pending)
        elif text and pending:
            captions.setdefault(pending, []).append(text)
            if len("".join(captions[pending])) > 60:
                pending = None

    lines = ["# 图片对照表（按文档出现顺序）", ""]
    for i, fname in enumerate(order, 1):
        size = exported.get(fname, 0)
        try:
            with Image.open(outdir / fname) as im:
                dims = f"{im.width}x{im.height}"
        except Exception:
            dims = "?"
        cap = "".join(captions.get(fname, []))[:70]
        lines.append(f"{i:2d}. {fname}  ({dims}, {size//1024}KB)  {cap}")
    (outdir / "image-map.txt").write_text("\n".join(lines), encoding="utf-8")

    print(f"共导出 {len(exported)} 张图片到: {outdir}")
    print(f"对照表: {outdir}/image-map.txt")
    only_on_disk = set(exported) - set(order)
    if only_on_disk:
        print("注意：以下文件在 media 中但未在正文引用（可能是残留）:",
              ", ".join(sorted(only_on_disk)))


if __name__ == "__main__":
    main()
