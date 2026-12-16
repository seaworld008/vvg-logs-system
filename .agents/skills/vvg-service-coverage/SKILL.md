---
name: vvg-service-coverage
description: Audit VVG service collection, distinguish idle sources from missing logs, trace Vector file and sink failures, and verify Grafana catalog refresh. Use for deployments, service moves and missing dropdown entries on direct VictoriaLogs or Kafka-buffered routes.
---

# VVG 服务覆盖验收

从仓库根目录工作。先读 AGENTS.md 与指定运行手册。主机变更加读 docs/host-log-rotation-recovery.md、docs/php-runtime-preflight.md，目录变更加读 docker-compose/grafana/service-catalog/README.md。

## 先确定环境和职责

- 固定测试或生产、业务组、时区、查询窗口、保留期。确认数据源地址、实际运行的镜像、Compose 项目及挂载。凭据、清单、样本和现场输出只保存在受控私有目录。
- 从运行配置确认 sink。直写沿 file/kubernetes_logs → transform → Loki 写入接口 → VictoriaLogs 查验。只有现场确实使用 Kafka 时才增加 Broker、分区和 consumer group 检查。保持现用路线。
- 按 scope、namespace、container、pod 或 instance 建立对照，不依赖下拉框生成预期清单。项目名、日志服务名与容器名可能不同。

## 区分无输出、漏采和目录问题

1. Kubernetes 按容器对照同一时间窗的标准输出与后端最新时间。排除项逐条查运行中的过滤条件。比对 DaemonSet 期望与就绪节点、实际挂载和重启。只有配置覆盖而无业务输出时标记“低频或静默”，不能宣称入库验证成功。
2. 主机从运行进程和容器实际挂载反查日志根，再对照采集容器挂载及 include、exclude。留意安全发布或版本目录迁移、共享卷、宿主机 Java 和 CLI。分别核实当前文件与轮转代次。旧目录仍存在不能证明新目录可采。
3. 用 scripts/preflight-php-logs.py 与 scripts/audit-host-file-offsets.py 只读检查。核对 /proc 中进程的 open files 软上限、已用描述符、读取位置和磁盘缓冲。进程 Running 且无最新日志时，检查是否同时出现无法打开文件、保存位点和发送 HTTP 的错误。诊断方法见 docs/service-coverage.md。
4. 先核对原文件，再查 VictoriaLogs 的项目、服务、实例、正文、偏移、时间来源和截断。存在源输出但无入库时，查漏配、解析过滤、读位点、发送重试及保留期。后端有记录而面板没有时复查变量域、权限、目录及旧浏览器页。
5. 授权修复后，先备份配置、位点和缓冲，验证候选、按归属逐个切换。补挂正确目录时保留旧来源的 ID 和历史读取位置。新增服务复用同类解析和脱敏。不要将旧业务文件整体重灌，不重置 Kafka 位点。
6. 检查实时新增、已确认发送、缓冲下降、重启和 OOM。积压未排空时单列剩余字节与追赶进度。比较原文件和后端的同一闭合时间窗，单独报告重复及无法核验的事件。回放结束后在目录容器发送 HUP 并复核结果。
7. 浏览器分别测试 F5、手动 Refresh、相对及固定时间、项目切换、多选和并发。比对实际保留期内相同过滤条件的 stream_field_values。最终保留最近 15 分钟、空过滤和关闭自动刷新。

交付汇总应注明检查范围、分母、无输出项、未确认项、已修复项、剩余积压、验证时间及回退位置。不得把服务列表数量当成采集完整率。
