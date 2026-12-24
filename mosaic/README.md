# mosaic · 批量图片马赛克工具

简易 GUI 打码工具：批量载入图片，鼠标框选范围打马赛克。系统 Python 自带 tkinter + Pillow，零额外安装。

## 用法

```bash
python3 mosaic.py <图片目录>        # 批量处理目录下所有图片（按文件名排序）
python3 mosaic.py a.png b.jpg ...   # 只处理指定文件
```

## 操作

| 操作 | 效果 |
|------|------|
| 鼠标左键拖拽 | 画马赛克框（一张图可画多个） |
| 鼠标右键 / Ctrl+Z | 撤销上一个框 |
| C | 清空当前图全部框 |
| 空格 / 回车 | 对全部框打码、覆盖保存并跳到下一张 |
| N / → | 不打码直接跳过 |
| + / - | 调整马赛克粒度（默认 12，越大越糊） |
| Q / Esc | 退出 |

**安全机制**：首次覆盖保存前，自动把原图备份到 `图片目录/_backup_original/`（每张只备份一次，反复打码不会覆盖最初的备份）。仅支持静态图片。

## 配套：docx 图片批量导出 / 回写

针对「Word 文档截图要批量打码再塞回去」的场景：

```bash
# 1. 导出 docx 全部图片（原字节导出，不经过重编码），并生成图文对照表
python3 export_docx_images.py <文档.docx> <输出目录>

# 2. 用 mosaic.py 打码
python3 mosaic.py <输出目录>

# 3. 打码完成后批量写回 docx（自动备份原文件、zip 完整性校验、只替换同名文件）
python3 import_docx_images.py <文档.docx> <输出目录>
```

- `export_docx_images.py` 生成的 `image-map.txt` 按文档出现顺序列出每张图及紧随的图注，方便定位。
- `import_docx_images.py` 只替换 `word/media/` 下同名且内容有变化的文件，docx 其余部分原样保留；原文件自动备份为 `<文件名>.bak-时间戳`；`_backup_original/` 子目录自动忽略。

## 本次手册打码工作流（2026-11-17）

图片已导出到 `images/`（20 张，对照表见 `images/image-map.txt`）：

```bash
python3 mosaic.py images
```

打完码后执行回写（或叫湛卢来跑）：

```bash
python3 import_docx_images.py "/home/huawei/桌面/电商运营平台_用户操作手册_v1.docx" images
```

重点打码区域参考（来自安全审查）：

| 图片 | 必打码内容 |
|------|-----------|
| image1（登录页） | 底部「闽ICP备2023007214号」按需 |
| image2（首页） | 店铺名（Lacoo Fashion.th、Floves Shop 等）、GMV/业绩数字 |
| image3/5/6/8 | 店铺名、商品ID、货号、价格库存 |
| image4/10/11 | 经营数字（GMV、销售额、广告花费/余额） |
| image7 | 榜单 GMV 数字（店铺为平台公开数据，可不打） |
| image9 | 真实订单号、金额 |
| image12/13 | eBay 卖家账号（jewelrysmart87、mi_822413）、ItemID |
| image15 | eBay 财务流水号、金额 |
| image16/19 | **已绑定店铺清单、绑定码前缀、Token 到期时间、今日单量** |
| image17 | **明文密码列（lyc123/Test123）、全部用户名** —— 最高优先级 |
| image18 | 左侧账号列表 |
