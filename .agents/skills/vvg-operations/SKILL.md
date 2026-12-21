---
name: vvg-operations
description: Deploy, audit, upgrade or troubleshoot VVG and Nightingale. Use for version reviews requested by operators, monitoring, dashboards, performance work and post-change learning.
---

# VVG 与夜莺操作入口

1. 从仓库根目录读 [AGENTS.md](../../../AGENTS.md)，安装 `python3 -m pip install -r scripts/requirements-automq.txt`。
2. 运行 `python3 scripts/ops.py list` 与 `python3 scripts/ops.py plan TASK`。读取对应手册，先确认目标环境、组件所有者、授权范围、验收窗口和回退边界。
3. 接到版本检查请求再执行 `python3 scripts/ops.py versions`。维护期按[升级流程](../../../docs/operations/upgrade.md)逐步验证，服务遗漏先用[覆盖核查](../vvg-service-coverage/SKILL.md)。
4. 按 `python3 scripts/ops.py lessons 关键词` 定位已知问题。以现场证据判断是否适用。保护真实配置、凭据、日志和原始截图。
5. 每个环境分别运行 `python3 scripts/ops.py review 文件路径`，交付中明确在线、升级、数据时效和回退状态。把可复用经验写入 `ops/lessons.yaml`，执行 `render`、`check` 和对应回归，随同 PR 审核。

处理金蝶 ERP 或 SQL Server 大屏时，参考[审核慢案例](../../../docs/cases/kingdee-erp/README.md)。对齐请求日志、IIS 窗口和 SQL 缓存增量。逐图核对实际查询、单位和空值，说明写明算法与解读边界，来源另存。Grafana 的历史曲线用时序图和范围查询。抽查两个采样点的提示时间和图例最新值，单点 P95 保持无请求时显示横线。两个模板独立验收，夜莺递归检查折叠分区和数据源绑定，保留按需联动。使用未登录的浅色浏览器验证暗色分享、时间切换与服务端隔离。不要提交真实对象映射、分享链接和现场数据。
