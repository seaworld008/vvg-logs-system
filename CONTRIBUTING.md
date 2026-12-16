# 如何贡献

请先说明要解决的故障、受影响的路线和预期行为。提供合成输入、最小复现步骤、期望事件数、过滤结果和回滚方式。对性能改动，请注明 CPU、内存、磁盘、保留期、活跃流数量、时间窗和重复测量结果。新增接入不能覆盖已有 checkpoint 或把真实日志放进测试。

在分支上修改唯一配置源。更改 Kubernetes 直写模板后，运行 `python3 scripts/render-automq-example-manifests.py` 重新生成派生清单。面板变更运行对应生成器并附合成数据截图。需要 Python 3.10+、Node.js 22+、Go 和 Linux Docker Compose v2。

```bash
python3 -m pip install -r scripts/requirements-automq.txt
node scripts/render-vvg-message-filter.mjs
node scripts/validate-vvg-message-filter.mjs
node scripts/sanitize-clickhouse-gateway-dashboard.mjs
node scripts/test-service-catalog.mjs
python3 scripts/check-docs.py
bash scripts/validate-configs.sh --static
git diff --check
```

完整运行时检查参见 [CI](.github/workflows/validate.yml)。在隔离主机运行带 Docker 的测试。提交 PR 时说明变更范围、验证内容、未覆盖项和兼容性，等待检查通过再合并。发布使用已合并并复验的 `main` 提交。敏感报告见[安全说明](SECURITY.md)。
