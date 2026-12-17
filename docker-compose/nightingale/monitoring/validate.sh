#!/usr/bin/env bash
# 离线检查，除仓库文件外只需 Node.js、Bash 与 promtool。
set -euo pipefail
cd -- "$(dirname -- "$0")"
promtool_bin=${PROMTOOL:-promtool}

node render.mjs --check
"$promtool_bin" check rules alert-rules.yml
node render.mjs --queries | "$promtool_bin" check rules /dev/stdin
"$promtool_bin" test rules alert-rules.test.yml

# promtool 不会因为新规则缺少测试而失败。
diff -u <(awk '$2 == "alert:" {print $3}' alert-rules.yml | LC_ALL=C sort) \
        <(awk '$2 == "alertname:" {print $3}' alert-rules.test.yml | LC_ALL=C sort -u)
