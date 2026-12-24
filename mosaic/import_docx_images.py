#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
import_docx_images.py —— 把目录里的同名图片批量写回 docx 的 word/media/

用法：
    python3 import_docx_images.py <docx路径> <图片目录>

说明：
    - 只替换「图片目录中与 word/media/ 下同名的文件」，docx 其余内容原样保留
    - 替换前自动备份原 docx 为 <原文件>.bak-YYYYMMDD-HHMMSS
    - 替换后自动做 zip 完整性校验
    - 图片目录下的 _backup_original/ 子目录会被自动忽略
"""
import sys
import time
import zipfile
from pathlib import Path


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    docx, imgdir = Path(sys.argv[1]), Path(sys.argv[2])
    if not docx.is_file():
        print(f"docx 不存在: {docx}")
        sys.exit(1)
    if not imgdir.is_dir():
        print(f"图片目录不存在: {imgdir}")
        sys.exit(1)

    backup = docx.with_name(docx.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    backup.write_bytes(docx.read_bytes())

    replaced, skipped = [], []
    tmp = docx.with_name(docx.name + ".tmp")
    with zipfile.ZipFile(docx) as zin, \
         zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("word/media/") and not item.filename.endswith("/"):
                cand = imgdir / Path(item.filename).name
                if cand.is_file():
                    new_data = cand.read_bytes()
                    if new_data != data:
                        data = new_data
                        replaced.append(item.filename)
                    else:
                        skipped.append(Path(item.filename).name + "(内容相同)")
            zout.writestr(item, data)

    # zip 完整性校验
    with zipfile.ZipFile(tmp) as z:
        bad = z.testzip()
    if bad:
        tmp.unlink()
        print(f"校验失败（{bad}），已放弃替换，原文件未动")
        sys.exit(1)
    tmp.replace(docx)

    print(f"原文件已备份: {backup}")
    print(f"替换 {len(replaced)} 张: {', '.join(Path(p).name for p in replaced)}")
    if skipped:
        print(f"跳过 {len(skipped)} 张（内容相同）: {', '.join(skipped)}")
    unchanged = len([1 for p in zipfile.ZipFile(docx).namelist()
                     if p.startswith('word/media/') and not p.endswith('/')]) - len(replaced)
    print(f"docx 内 media 图片共 {len(replaced) + unchanged} 张，其中未变动 {unchanged} 张")


if __name__ == "__main__":
    main()
