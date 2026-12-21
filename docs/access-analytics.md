# Gateway 与 NGINX 访问分析

[架构选型](log-pipeline-selection.md) · [接入命令](../docker-compose/vector/access-analytics/README.md) · [ClickHouse 操作手册](vector-clickhouse-gateway-runbook.md)

![独立 Grafana 和 ClickHouse 合成流量演示](images/access-overview.png)

## 先按日志来源选路线

NGINX 记录入口 HTTP 请求。应用 Gateway 另按调用链、业务码和项目规则统计。两者独立建表、独立看板，禁止按同一业务事件累加。

| 入口 | 路线 | 适用边界 |
|---|---|---|
| Kubernetes 只做分析 | [直写](../k8s-deployment/vector/gateway/direct-containerd.yaml) 或从它派生的 [AutoMQ 生产者](../k8s-deployment/vector/gateway/automq-containerd-production.yaml) | 原有 `gateway_access` 和独立 65 面板大屏，无需装增强视图 |
| Kubernetes 既要原文又要分析 | `ownership` 分阶段接管原文，`saas` 生成现有表的增强 SQL 和大屏 | 输入为两份实际 Vector 配置。必须与当前生成器的组件名、来源和解析结构匹配 |
| 主机 Java 网关 | `store` 从现场采集器生成排障和结构化两路 | 示例解析器读取 `[统一网关日志：`、顶层两空格缩进、多行 JSON 和毫秒字符串。业务码 200 为成功，活动网关可回退到 status |
| 主机 NGINX 直写 | [nginx-direct](nginx-direct.md) | 新建独立文件，按域名输出 24 个字段，一次解析写入两端，无需消息队列 |
| 主机 NGINX 缓冲 | `nginx`，为每个项目生成独立库表、消费者和完整增强版大屏 | 只处理[规定的单行 JSON access_log](../docker-compose/vector/nginx-access/log-format.conf)，error_log 和 combined 继续用已有检索路线 |
| 多项目 NGINX | [nginx-board](nginx-access.md) 由清单生成普通视图和共用大屏 | 可选完整 CRI 访问行适配器。需对照实际日志格式，清单不创建采集源 |

以下缓冲路线的主机采集把已选服务的原文直写 VictoriaLogs。分析分支只发布结构化字段，其他应用保持原项目 Topic。源文件的 reader、ID、fingerprint 和 state 不变。独立缓冲区允许一侧短暂故障，任何 `block` 队列长时间写满仍可能反压同源的另一路。保留本地轮转窗口，监控两侧实际发送量。

### 原文与访问事件的边界

- 原文分支在排障存储前执行 `credentials.vrl`。检查 Cookie、Set-Cookie、Authorization、令牌、会话、密码、查询参数与 JSON 内嵌字符串。保留其他可识别的 Header、Body 和 Java 堆栈。规则是格式相关的尽力遮蔽，不能保证任意编码、部分截断和未知格式。默认限制原文访问，不能把请求体视为可公开数据。该步骤不会清洗源文件或覆盖历史数据。
- 同一请求的结构化输出必须检查**序列化后的内容**。主机分析使用重新构造的字段集合。避免发布原始头、正文、查询参数和完整 Referer。还需核对自定义 URL 路径、路由名、设备号和追踪标识是否含敏感值。未知格式应只输出技术计数。禁止把被拒绝的事件原文写入文件或失败 Topic。
- 不把 Trace、IP、完整 URL、用户 ID 加入 stream labels。明细按 `source_topic,source_partition,source_offset` 排查传输重放。业务重试需另用请求标识和事件时间判断。跨网关同一 Trace 的多跳会计为多次调用。
- 已有 K8s 双采系统在切换前先核查通用采集是否把网关原文送入应用 Topic。如有该风险，应先将这些记录单独改为受控直写或在维护窗口接管。过渡配置将切点前的目标网关原文遮蔽凭据后直写 VictoriaLogs，切点及之后由专用分支接管。旧 Topic 已有数据需要单独处置。

## 聚合与查询成本

| 时间窗 | 总览查询 | 验证 |
|---|---|---|
| ≤ 6 小时 | 直接查询明细 | 默认 15 分钟，趋势 15 秒一个点 |
| > 6 小时至 2 天 | 完整 5 分钟桶 | 首尾不足一桶用明细 |
| > 2 天至 31 天 | 小时状态 | 验证跨日、整点与非整点 |
| > 31 天 | 上海时区自然日状态 | 验证午夜，避免按 UTC 零点错开 8 小时 |

区间统一左闭右开。先按网关、域名、状态过滤，再合并 `uniq` 与 `quantilesTDigest` 状态。独立 IP 和 P95/P99 是近似量，平均耗时按总耗时除以调用次数。慢请求**严格大于 1000 ms**，恰好 1 秒不计入。每分钟占比以筛选后全部慢请求为分母，分母为零留空。有请求但没有慢请求时，数量为 0。延迟热力图仍保留 500 ms 档位。曲线平滑只影响点间绘制，P99、异常数量和每小时独立访客保留折线。

增强 Gateway 和 NGINX 共用 13 个概览及 65 个明细面板，合计 78 个数据面板。加上 8 个折叠组标题，JSON 递归计数为 86。明细上限 500 行，自动刷新默认关闭。高基数排行最多读所选末 24 小时，同期对比使用相同跨度。历史数据不足时不能用空窗口证明业务下降。示例业务关键词只说明接口被调用，登录、支付或报名完成要用独立业务事件核实。SaaS 示例的历史 0 码可能包含缺失值。

## 首次上线与阈值迁移

1. 对目标表核实类型、分区、时区、TTL、写入者、已挂载视图、投影和剩余空间。保存 DDL、授权、Dashboard、切换时间和一致性数据备份，校验摘要并演练恢复。不要顺带修改已有业务表。
2. 新建的 `store` 和 `nginx` 明细示例保留 180 天，汇总保留 181 天以覆盖边界。原 `gateway_access` 初始化模板默认 30 天，`saas` 不改其 TTL。若要展示完整 180 天，必须单独审批并验证明细保留期与可回填范围。缩短 TTL 可能永久删除历史。旧统计可单独约定两个自然年，用 `INTERVAL 2 YEAR`，按真实视图 UUID 或显式 TO 表定位。汇总、原文、队列、备份各有自己的保留策略。
3. 按实际工作负载在隔离库以受限 INSERT 账号试写。先创建无登录权限的视图所有者，授源表必要列 SELECT 和目标汇总表 SELECT、INSERT，再从下游向上游创建视图。特别检查 `system.asynchronous_insert_log`，HTTP 成功或明细有数据都无法证明视图完整。
4. 切点设为建表完成之后的未来入库时间。实时视图读取 `createdtime >= T`。确认切点前的迟到写入和队列排空，再以 `createdtime < T` 分日回填。**只写 5 分钟表一次**，小时和日由级联视图生成。保存每批范围、计数和 checksum，失败时先对账，避免重复累加。若 `createdtime` 在生产者赋值，必须先验证时钟、乱序和队列最大延迟。
5. 新阈值有独立的 `s1000` 版本。历史 500 ms 次数无法换算成 1000 ms 次数。不要复用旧 `slow` 列。旧数据已过期时只能标注可用覆盖范围。切换面板和变量后检查旧表读者，再停用旧入口视图。切回旧读路径前先补齐停写窗口。
6. 验证同一固定时段的单选、多选、All、无数据和账号权限。逐维度对齐连续 15 分钟、1 天、7 天及 180 天内实际留存数据。用浏览器确认趋势、图例和 Trace 跳转，窄屏检查统计卡有无覆盖。`storefront` 等示例项目需要在日志工作台的项目目录注册后才能联查。

在仓库根目录生成**待审阅**的某一天回填语句。下面示例使用同一上海时区切点。替换示例日期、表名和目标库，使用 `USE` 选定目标库；不要重复执行同一批次。

```bash
PYTHONPATH=scripts python3 - <<'PY'
from access.rollups import select, rollup_table
where = "toDate(timestamp)='2026-01-01' AND createdtime < toDateTime('2026-01-02 00:00:00','Asia/Shanghai')"
print('INSERT INTO', rollup_table('store','5m'), select('store','store_gateway_access','5m',condition=where))
PY
```

固定边界后核对每个桶是否相等。示例返回空集才表示所选维度无差异。对小时和自然日采用相同方法。

```sql
SELECT bucket, server_ip, domain, status, sum(n) AS delta, sum(s) AS slow_delta
FROM (
  SELECT toStartOfFiveMinutes(timestamp) AS bucket, server_ip, domain, status,
         toInt64(count()) AS n, toInt64(countIf(responsetime > 1)) AS s
  FROM gateway_logs.store_gateway_access
  WHERE timestamp >= today()-1 AND timestamp < today()
  GROUP BY bucket, server_ip, domain, status
  UNION ALL
  SELECT bucket, server_ip, domain, status, -toInt64(requests), -toInt64(slow)
  FROM gateway_logs.vvg_store_s1000_5m
  WHERE bucket >= today()-1 AND bucket < today()
) GROUP BY bucket, server_ip, domain, status HAVING delta != 0 OR slow_delta != 0;
```

## 故障经验

| 现象 | 先查 | 恢复与复验 |
|---|---|---|
| 同一路径采集量翻倍 | 比较容器符号链接、实际 inode、打开文件及轮转排除规则 | 按同一个 UTC 切点互斥接管，再排除旧 reader。复核两侧计数与真实正文 |
| 解析拒绝或 Trace 对应错路径 | 检查 CRI P/F、日志头、截断、并发交错 | 保留完整第一条边界。校验首尾 Trace、结束时间和业务码。不能确认时拒绝。补录前按 Trace 核重 |
| 明细正确但长期趋势不足 | 查视图所有者、异步写失败、切点、时间桶对齐 | 独立临时表重建，核对完成再切换。修改明细不会反向修正已有物化视图 |
| 大屏显示空白但 SQL 有行 | 浏览器检查多值卡片的可见尺寸、数据源超时字段类型和实际请求 | 统计卡按可用宽度自动分栏，单独验证 0、空值、跨日和过滤后无结果 |
| 维护后 Pod 或主机 OOM | 看重启追赶峰值、多行边界、每个 sink 原生队列和实际内存配额 | 保留 checkpoint，按节点调节并同步回部署源，观察积压能否持续下降 |
