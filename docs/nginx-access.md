# NGINX 访问分析与多项目大屏

新建独立 reader 并直写两个后端时，使用[分域名 24 字段 JSON 和直写步骤](nginx-direct.md)。应用 Gateway 使用[独立路线](access-analytics.md)。

已有主机缓冲链路上，单个项目用 `nginx`，多个独立项目共用一张大屏时再用 `nginx-board`。两者都从 [Gateway 模板](../docker-compose/grafana/routes/gateway-clickhouse/README.md) 派生。默认最近 15 分钟，关闭自动刷新。只更新大屏时不用重启 Grafana。

![隔离 Grafana 实例与合成访问事件](images/nginx-access-overview.png)

## 先核对每个入口

1. 在拥有配置的主机核对实际加载的 `server_name`、`access_log`、日志格式、轮转文件和采集器已打开的文件。按项目、站点、域名、日志路径、采集所有者和业务用途记账。区分业务入口、内部工具、预发布、健康检查及重定向。域名能解析或短期没有访问都不能单独决定是否接入。
2. 已有单行 JSON 且字段满足 [解析契约](../docker-compose/vector/nginx-access/parse.vrl) 时沿用原读取者。用 [单项目命令](../docker-compose/vector/access-analytics/README.md) 从真实 Vector 配置派生。保持 source ID、指纹、checkpoint、挂载、队列和确认策略。先核对文件正好由一个目标 source 拥有。不要让 access 和 error 共用同一服务标识。
3. 现有格式无法提供分析字段时，可在目标虚拟主机上增加[独立 JSON 日志](../docker-compose/vector/nginx-access/log-format.conf)。先确认继承关系，保留原访问日志，再执行配置测试、平滑加载和轮转验证。原日志已进入搜索时，要避免把第二份副本再次计入相同检索范围。主机生成器含原文分支，启用前要明确检索归属。
4. 在低流量入口发一次无凭据、无副作用的标记请求，检查对应源文件、消费进度和明细。对活跃入口再按固定窗口核对实际 GET、POST、静态资源、预检和 4xx。不要仅凭 User-Agent 或方法排除探测，这样可能漏掉正常程序调用。

## 一个项目一套写入，多项目共用读取

每个项目沿用独立的 Topic、消费组、身份、state 和 ClickHouse 表。`--name` 为项目短名，连字符在表名中转换成下划线。选项 `--service` 必须与相应采集服务名一致。一个项目有多台采集主机时，各自生成生产者，复用项目消费者和表，不能反复初始化。演示清单使用两个独立项目 `portal` 和 `academy`。

```bash
python3 -m pip install -r scripts/requirements-automq.txt
umask 077
WORK=$(mktemp -d)
SRC=docker-compose/vector/nginx-access
python3 scripts/render-access.py nginx-board --database gateway_logs \
  --catalog "$SRC/catalog.example.yaml" --output "$WORK/board"
(cd "$WORK/board" && sha256sum -c SHA256SUMS)
```

`nginx-board` 只生成文件。无需传入采集凭据、真实主机清单或新的回填切点。将[清单示例](../docker-compose/vector/nginx-access/catalog.example.yaml)复制到受限目录后再改。每项包含以下三个字段，合计最多 100 项。

| 字段 | 如何取值 | 示例 |
|---|---|---|
| `project` | 已有单项目的 `--name`，对应 `nginx_<项目>_access` 及三级汇总 | `portal` |
| `site` | NGINX 解析器写入 `server_ip` 的服务名 | `nginx-web` |
| `domain` | 日志中实际归属的 host 或已核准的共享入口别名 | `web.example.org` |

- 先检查每个项目的表、字段和三级状态类型，数据源 `gateway-clickhouse` 的默认库须与 `--database` 对应。在隔离库检查 `views.sql`。它创建明细、5 分钟、小时和日四个普通视图，按项目限制合法的站点与域名组合。不会写入或回填源表，也不创建账户。使用 `SQL SECURITY INVOKER`，查询账号须能读取视图及所需的底层列。目录用于统计范围，敏感数据隔离仍须依赖数据库授权。
- 在干净的目标库首次部署时，先由管理员审阅并创建视图，再用 Grafana 的只读身份试查。备份原 Dashboard 后导入 `dashboard.json`，UID 为 `vvg-access-nginx-board`。单项目仍为 `vvg-nginx-<项目>`。避免 API 和 provisioning 同时管理同一 UID。
- 项目、站点、域名逐级筛选，目录内低频入口仍可选择。多选时取消 All 再选子集，移开焦点后检查当前条件。HTTP 状态支持精确 200 或类别。IP 和路径按当前条件取前 100，仅影响所在专题，避免把实际客户地址和路径保存进默认模板。
- 变更目录时，同时重新生成视图和大屏。先导出当前 `SHOW CREATE TABLE` 和 Dashboard，核对每张视图的所有权、字段和差异。在隔离库验证新增、移除和无流量站点后按变更流程替换视图定义，再同步下拉项。生成的 `CREATE VIEW` 不覆盖同名对象。移除条目会从合并视图隐藏其历史数据，底层数据仍按原 TTL 保留。

## 可选的 Ingress 文本解析

仅适用于与 [样例格式](../docker-compose/vector/nginx-access/ingress.vrl) 一致的完整 CRI `stdout F` 访问行。控制器未记录 Host 时，使用上游字段方括号内的名称与[归属表](../docker-compose/vector/nginx-access/ingress.example.yaml)精确匹配。多个域名共享上游时，只分配一个共享别名，不能推断具体域名。若需要拆分，先让日志源可靠记录 Host。

```bash
python3 scripts/render-access.py nginx-board --catalog "$SRC/catalog.example.yaml" \
  --ingress-map "$SRC/ingress.example.yaml" --output "$WORK/with-ingress"
(cd "$WORK/with-ingress" && sha256sum -c SHA256SUMS)
```

输出按项目区分的 `ingress-<项目>.vrl`。它只包含解析逻辑。先核实命名空间、工作负载、容器及实际日志头，按来源限定输入。相同上游键只能出现一次。将完整行交给对应项目的 `remap`，设置 `drop_on_error`、`drop_on_abort` 与 `reroute_dropped`，拒绝分支立即重建为技术计数，禁止记录被拒绝行的正文。通过的事件进入该项目独立的结构化 sink。不能把适配器接在已剥离 CRI 头的输入上。存在 `P` 分片时先在采集端正确重组并验证边界。错误流、未命中上游、格式不符的行不应计入某个业务项目。

配置维护只保留一个权威目录。发布前比较实际挂载和配置摘要，先预演、再逐节点滚动，复核每个副本、采集位点和队列。旧清单、原始导出和校验和放在自动加载目录之外。保留可回退版本。仅增删站点时不要改动其他采集服务或复位 Kafka offset。

## 统计口径与验收

首页 13 项，明细分组依次为全局 4、请求与耗时 17、异常 9、URI 7、用户与地域 13、指定 IP 8、指定接口 6、日志明细 1。共 78 张数据面板。递归统计 JSON 时另有 8 个组标题。验收还要比对 ID、顺序、坐标、宽高、面板类型、转换和展示选项，不能只比较总数。

- **时间与性能**　[完整桶与明细边界](access-analytics.md#聚合与查询成本)使用左闭右开窗口。总览按时间跨度自动选择明细或三级汇总。高基数排行和明细最多读取所选结束时刻前 24 小时，实时链路固定最近 15 分钟。慢请求严格大于 1000 ms。不要把历史缺口当作请求归零。
- **字段缺失**　HTTP 正常响应不代表业务成功。业务成功率、业务码、未采集的用户字段留空。租户、版本、后端占比、程序请求、独立处理时长、来源、系统、浏览器、型号、品牌及两个 UA 面板共 12 项保留空位。其余有整体曲线的图仍可展示整体值。新增来源字段要同时更新解析器、表、视图、[字段映射](../scripts/access/nginx_dashboard.py)与回放，再启用对应查询。
- **请求与地址**　无 ID 记录不补造 Trace。400 等早期拒绝没有方法时记为 `UNKNOWN`，缺失路径记为 `/_unknown`。多次上游调用仅记录最后一次可解析的末项，缺失留空。独立 IP 为日志可见地址的估计数。地域图仅取有效坐标，保留 DB-IP 署名。
- **对账**　先留足入库延迟，按项目、站点、域名和状态分组，对比源文件含轮转、消费记录、明细和完整 5 分钟桶。用请求 ID 与时间核对请求，另用 Topic、分区、offset 核查重放。汇总对账 SQL 见[回填手册](access-analytics.md)。查漏时先确认入口、时间、文件归属和拒绝数，再考虑补采。
- **浏览器**　依次检查全部、单项目、多项目、低流量站点、空匹配和长时间窗口。展开全部 8 组，验证色卡、图例、分页和筛选。SQL 返回十行而排行只有一个值时核查面板是否仅取最后一个值。最新明细最多 500 条，页长由面板高度决定，检查最后一页和最右列。检查只读数据源错误、耗时和内存。最后恢复默认窗口与筛选。

## 回退与回归

仅更新大屏时按原 UID、目录和当前版本号恢复备份。合并视图改动需同步恢复原目录和视图定义。采集变更按原节点恢复配置和挂载，保留日志、位点、缓冲和表。按相同时间窗复验，禁止用历史清单整体覆盖其他项目。

```bash
python3 -m unittest discover -s scripts/tests -p 'test_access*.py' -v
python3 scripts/test-access-compose.py
python3 scripts/test-access-runtime.py
python3 scripts/check-docs.py
```

运行时测试使用 [CI 锁定的镜像](../.github/workflows/validate.yml)，需要提前缓存。它回放脱敏、异常行、上游映射、跨项目筛选及面板 SQL。真实业务归属、域名解析和浏览器显示仍需在目标环境核实。

## 共享型 ELB 与 Ingress 源地址

适用于经服务方核实的华为云 CCE、共享型 ELB 四层监听器、NGINX Ingress 和 `externalTrafficPolicy: Local` 组合。先核对区域、控制面能力、插件版本、Service 与 ELB 实例 ID、前端协议和后端端口。Service 端口名可以是 http 或 https，实际协议以 `spec.ports[].protocol` 和监听器详情为准。

1. **确定配置归属。** 先检查插件编辑页和 Service 支持的字段。若准入校验拒绝源地址注解，保留服务端 dry-run 报错并向云厂商核实。一次存量实例验证中，区域插件编辑页缺少开关，厂商复测后确认可在 ELB 侧逐监听开启且该组合可保留设置。其他区域、插件或自动管理监听器需要独立确认，尤其要核实控制器重新同步时的行为。
2. **建立基线。** 记录所有监听器健康状态、原始开关、后端节点、就绪副本及回退方式。从外部和集群内各节点测试同一业务域名的 HTTP 跳转与 HTTPS 响应。特别核实后端兼作客户端的回访路径。切换可引起短时断流，按健康检查间隔和厂商说明安排低峰窗口。参阅[共享型 ELB 获取客户端真实 IP](https://support.huaweicloud.com/usermanual-elb/elb_ug_jt_0515.html)。
3. **逐端口切换。** 在已确认的 TCP/80 监听器开启“获取客户端 IP”。持续探测，确认健康检查、状态码、超时、同节点与跨节点回访恢复，再处理 TCP/443。两个端口独立生效。若异常持续，在受影响监听器恢复原值，再验证全部路径。
4. **逐层验收。** 发起无凭据标记请求，将已知出口与控制器 access 日志、ClickHouse 明细及 Grafana 用户 IP 列对应。用切换完成后的固定窗口，排除探测和旧连接，按项目及站点计算公网、内网和共享地址比例。单独核对地域字段和 HTTP 错误率。保留历史记录原值。NAT、CDN 和其他代理仍可能只提供出口地址，禁止直接信任客户端提交的转发头。
5. **后续维护。** 插件升级、节点替换和 Service 更新后检查开关及后端健康，再次核对控制器日志和大屏。仅在受控位置保存实例与监听器标识、工单记录和原始样本。
