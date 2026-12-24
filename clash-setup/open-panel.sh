#!/usr/bin/env bash
# open-panel.sh —— 打开 mihomo Web 面板（官方 metacubexd，未运行则提示）
# 双保险：① URL 参数 ?hostname=&port=&secret= 交给 metacubexd 自动登录；
#         ② ui/config.js 的 window.metacubexd.endpoint 注入接口（前端注册本机后端）。
# 2026-12-22 起 ui/ 已统一为官方版；定制版 v1.273.0 已淘汰且本地无回退包（原备份已入回收站）
SECRET=""; [ -f "/data/cheng/tools/clash-setup/api.secret" ] && SECRET=$(cat "/data/cheng/tools/clash-setup/api.secret")

# 兜底同步：secret 若与 api.secret 不一致（订阅更新/换配置后），自动改正，避免 401 → 后端不可达。
# 用 python 字面替换（sed 遇 & # \ 会被吞或报错），且空 secret 直接跳过以免反向清空配置。
if [ -n "$SECRET" ]; then
  /usr/bin/python3 - "$SECRET" <<'PY' || echo "⚠️ config.js secret 同步失败，请检查 config.js"
import pathlib, re, sys
s = sys.argv[1]
js = s.replace('\\', '\\\\').replace("'", "\\'")   # 写成合法的 JS 单引号字符串字面量
pat = r"(?m)^(window\.metacubexd = \{ endpoint: \{ url: '[^']*', secret: ').*(' \} \};)$"
p = pathlib.Path.home()/'.config/mihomo/ui/config.js'
if p.exists():
    t = p.read_text(encoding='utf-8')
    t2 = re.sub(pat, lambda m: m.group(1) + js + m.group(2), t)
    if t2 != t:
        p.write_text(t2, encoding='utf-8')
PY
else
  echo "⚠️ api.secret 缺失或为空，跳过 config.js 同步（保留原值）"
fi

if pgrep -x mihomo >/dev/null 2>&1 && ss -tln "sport = :9090" 2>/dev/null | grep -q LISTEN; then
  ENC=$(/usr/bin/python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$SECRET")
  /usr/bin/browser360-cn "http://127.0.0.1:9090/ui/?hostname=127.0.0.1&port=9090&secret=${ENC}"
else
  zenity --info --title="提示" --text="mihomo 未运行\n请先在控制面板选择「启动」" --width=300 2>/dev/null \
    || echo "mihomo 未运行，请先在控制面板选择「启动」"
fi
