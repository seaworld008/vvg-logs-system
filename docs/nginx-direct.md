# NGINX 多域名访问日志直写

[按日志类型选路线](access-analytics.md) · [已接 AutoMQ 的主机](../docker-compose/vector/access-analytics/README.md) · [多项目共用大屏](nginx-access.md)

适用于一个项目、一项 NGINX 服务、一台明确指定的采集主机。每个站点的 HTTP 与 HTTPS 追加同一份独立 JSON，保留既有 access_log。Vector 每条只读一次，解析后分送 VictoriaLogs 和 ClickHouse。两端各有自己的持久队列。此方案需要两端均能最终恢复，队列满会反压同一个文件源。

| 先确定日志来源 | NGINX 入口访问 | 应用 Gateway |
|---|---|---|
| 一条代表什么 | 一次完成或关闭的 HTTP 请求，包括静态文件、重定向和协议升级 | 一次应用网关调用，同一 Trace 可能经过多跳 |
| 诊断维度 | 域名、路径、HTTP 状态、连接与上游耗时、NGINX 请求 ID | 网关、调用链、业务码、租户及应用字段，以实际解析约定为准 |
| 数据与看板 | 独立的 nginx_<项目>_access 和 vvg-nginx-<项目> | gateway_access 或 store_gateway_access 和各自 Gateway 大屏 |
| 判断边界 | HTTP 2xx 占比只看 HTTP 状态，无法据此确认支付、报名或登录成功 | 应用返回 HTTP 200 仍可能业务失败，按项目定义业务成功码 |

两类可以共用 ClickHouse 服务和布局组件。查询、表、字段、写入身份和采集位点按来源分开。不要相加两个入口的请求量，也不要假定 NGINX 请求 ID 等于应用 Trace。复用数据源 UID `gateway-clickhouse` 只表示 Grafana 引用，独立环境仍需核对其数据库及权限。不要覆盖已指向其他库的同名数据源。

![隔离 Grafana 中两个虚构域名的合成流量和 HTTP 分析](images/nginx-direct-overview.png)

## 1. 冻结范围，生成待审阅目录

记录主机、实际容器及挂载、`nginx -T` 生效配置、所有 server 和 location 的日志继承、轮转脚本、当前已打开文件与采集所有者。完整配置可能含敏感信息，仅在受控目录检查。新文件必须没有其他读取者，特别留意旧采集器的宽泛 glob。已有 Vector 采集这些文件时，先保留原 source ID、指纹和 state，不要平行启动本示例。应用日志存储机和克隆机不自动成为采集对象。

从仓库根目录执行。示例只写本地文件。将清单中的地址、项目、服务、域名及命令中的实例名替换为获批范围。端点是带端口的 HTTP(S) 源站，不带路径、口令或查询参数。需要额外认证或多租户路由时先按现场完善，不要把密钥写进清单。

```bash
set -euo pipefail
umask 077
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py plan nginx-direct
WORK=$(mktemp -d)
cp docker-compose/vector/nginx-access/direct.example.yaml "$WORK/sites.yaml"
# 编辑 sites.yaml 后执行，空库的切点必须早于首条正式写入
CUT=$(TZ=Asia/Shanghai date '+%F %T')
B="$WORK/bundle"
python3 scripts/render-access.py nginx-direct --catalog "$WORK/sites.yaml" \
  --pod edge-a --database gateway_logs --metrics-port 19626 --cutoff "$CUT" --output "$B"
(cd "$B" && sha256sum -c SHA256SUMS)
```

- [清单](../docker-compose/vector/nginx-access/direct.example.yaml)中的 `project` 对应 cluster，`site` 对应 service、container 及分析表的 server_ip，`--pod` 是实例标签。把项目及正则映射登记到[检索项目目录](../docker-compose/grafana/project-scopes.json)，确认 namespace=web 的明细、统计、趋势和请求 ID 跳转。文件生成器不会替你选择或登录主机。
- 清单使用小写 DNS 名，单个域名一个 server_name。别名共用一个 server 时，$server_name 可能总是主名称。先拆分有独立统计需求的入口，或审计别名到规范站点的白名单映射。不要在同一个 server 内为每个别名挂一份日志，避免一条请求计多次。
- 该生成器仅用于全新表和 reader。已部署的项目先比对 UID、表结构、数据源及现有读者，保留原有筛选和用户授权。`nginx` 与 `nginx-direct` 是同一类 NGINX 日志的两条路径，使用同一项目名会命中同一张表和大屏。

## 2. 先准备分析库与只读查询

有兼容的 ClickHouse 时优先使用已有服务及独立库表。新建独立主机见 [4 核、8 GiB 的 LTS 配置](../docker-compose/clickhouse/README.md#nginx-独立直写实例)。不要运行应用网关的建表脚本。示例库名为 gateway_logs，可用 --database 换成独立库名，Grafana 的 defaultDatabase 也要一致。

1. 用管理连接按需新建库和 `CREATE USER vvg_rollup_owner HOST NONE`。已存在时先核对所有权。单独创建写入用户及查询用户，限制各自源地址。生产时使用新密码和受控通道。
2. 只在确认空库对象名可用后按顺序执行 schema.sql、rollups.sql。前者是[独立访问表](../docker-compose/clickhouse/initdb-nginx-direct.sql.example)，后者创建 5 分钟、小时、日三级状态及视图。明细 180 天，汇总 181 天。切点按 createdtime 和上海时区判断，切点后到达的旧事件也会触发视图。
3. 写入用户只授本项目明细表 INSERT。查询用户只授该明细表和三个汇总表 SELECT。示例如下，替换项目及账号名。写入和查询均不用 default。

```sql
GRANT INSERT ON gateway_logs.nginx_portal_access TO edge_writer;
GRANT SELECT ON gateway_logs.nginx_portal_access TO edge_reader;
GRANT SELECT ON gateway_logs.vvg_nginx_portal_s1000_5m TO edge_reader;
GRANT SELECT ON gateway_logs.vvg_nginx_portal_s1000_1h TO edge_reader;
GRANT SELECT ON gateway_logs.vvg_nginx_portal_s1000_1d TO edge_reader;
ALTER USER edge_reader SETTINGS max_threads=2 MAX 3,
  max_memory_usage=1073741824 MAX 1073741824,
  max_execution_time=45 MAX 60 CHANGEABLE_IN_READONLY, readonly=1, allow_ddl=0;
```

4. 用[版本化插件目录](ai-agent-operations-guide.md)和[只读数据源](../docker-compose/grafana/routes/gateway-clickhouse/datasources/clickhouse.yaml)。保留已用插件并测试签名。数据源健康检查成功后还要用 Grafana 实际执行 SELECT、变量和并发面板查询。若出现 164，核查只读设置与驱动超时，只允许在上限内修改所需设置，等旧连接过期或按既有流程刷新连接池，不扩大写权限。
5. 使用独立测试库和相同权限试写。运行 verify.sql，对照最近 15 分钟及前一个完整自然日。只有完整覆盖一天时才比较整日结果。确认服务端异步写入日志和三级汇总无失败，再导入 dashboard.json。默认 15 分钟、关闭自动刷新、明细上限 500 条，13 个概览加 65 个明细，8 个折叠组另计。只更新大屏无需重启 Grafana。

## 3. 部署采集器，再平滑加载入口

以下以 Linux 和 Docker Compose v2 为例。在选定主机使用独立目录，确认磁盘能同时容纳两个 2 GiB 队列、日志轮转余量和位点。旧 Compose 先做兼容审查。示例不会自动拉取镜像。

```bash
D=/data/vector-nginx
test ! -e "$D"
mkdir -m 0700 "$D"
mkdir -p "$D"/{config,state,secrets/clickhouse}
install -m 0600 "$B/compose.yaml" "$D/compose.yaml"
install -m 0600 "$B/vector.yaml" "$D/config/vector.yaml"
install -m 0600 "$B/env.example" "$D/.env"
```

把 .env 中 VECTOR_IMAGE 改为已入私库的固定版本及真实摘要，NGINX_LOG_DIR 指向实际宿主机目录，须对应 NGINX 内部 /var/log/nginx。按[固定来源与校验值](../k8s-deployment/vector/gateway/geoip/NOTICE.md)准备 config/dbip-city-lite-2026-09.mmdb。通过受控方式在 secrets/clickhouse/ 写入 username 和 password 两个 0600 文件，内容末尾不能有 CR 或 LF。禁止在命令参数、工单或仓库中存放真实口令。

```bash
python3 scripts/check-access-deployment.py --nginx-direct "$D"
(cd "$D" && docker compose config -q &&
 docker compose run --rm --no-deps vector validate --no-environment /etc/vector/vector.yaml)
(cd "$D" && docker compose up -d --pull never --no-deps vector)
```

预检覆盖本地挂载、请求端点、镜像、队列、密钥文件、GeoIP 校验和与指标端口。不能证明目标机是唯一 reader，也不能证明后端可达。指标位于本机回环地址的 /metrics。拒绝事件进入 blackhole，仅保留计数，监控 rejected 和各 dropped 输出的增量。

**NGINX 装配顺序**

- 把生成的 http.conf 在 http 上下文引入一次，放在站点配置之前。不要让 conf.d 的通配符把每域名 .inc 自动加载到 http 级别。
- 把对应 .inc 加在该域名的 HTTP 及 HTTPS server 内，重定向入口也要检查。原日志由上级继承时，新增 access_log 会遮蔽继承，先在相同层显式保留原指令。遇到 location 自带 access_log 或 off，逐个确认有效范围。明确关闭的内部状态页维持原策略。
- 不改转发、证书、真实 IP 信任来源或原日志路径。先用原镜像、只读候选和隔离日志目录运行 nginx -t，再做备份、配置校验和平滑 reload。检查新 worker 与旧 worker 退场，逐个核实实际文件和域名。不要用容器重启代替配置重载。

```nginx
# 在 http 中先加载，路径按容器里的实际只读挂载确定
include /etc/nginx/vvg/http.conf;

# 以下指令分别放到 portal.example.org 的两个 server 中，各引入一次
# include /etc/nginx/vvg/portal.example.org.inc;
```

同一域名共写 vvg-域名-access.log，按首行 checksum 识别轮转代次。文件名变更规则仅匹配日期后缀 -YYYYMMDD，使用 rename、create、delaycompress 和 nginx -s reopen，并给停机追赶留出未压缩窗口。保持同一个 web source 和 state。预演改名后追写、跨日、新文件首行、重启续读及磁盘队列排空。空文件尚无首行时不能据此认定漏采。普通运行不做 EOF 初始化。

## 4. 24 个字段和脱敏边界

[格式定义](../docker-compose/vector/nginx-access/direct-format.conf)用 escape=json，每次请求一行。主机采集器按[通用解析](../docker-compose/vector/nginx-access/parse.vrl)及[直写字段约束](../docker-compose/vector/nginx-access/direct-fields.vrl)重建两个输出。动态域名与实际文件不匹配时拒绝，不使用任意 Host 内容决定文件名。

| 字段 | 记录内容和用途 |
|---|---|
| schema_version | 固定为 vvg-nginx-v2，升级前检查新旧读者的兼容性 |
| time | 带时区的 ISO 8601 请求结束时间 |
| msec | Unix 秒及三位小数，生成毫秒级事件时间 |
| request_id | NGINX 生成的请求标识，入库 trace_id 并保留在检索正文 |
| host | 配置的 server_name，归入固定站点 |
| scheme | http 或 https |
| server_port | 实际监听端口 |
| method | HTTP 方法，解析前即拒绝的请求可记 UNKNOWN |
| uri | 内部重写前路径，不含问号后的参数及分号后的路径参数 |
| status | HTTP 响应状态 |
| protocol | HTTP 协议版本 |
| remote_addr | NGINX 看到的来源地址。只在上游可信范围明确时按既有策略恢复客户端 IP |
| request_time | 请求总耗时，单位秒。严格大于 1 秒为慢请求 |
| request_length | 完整请求字节数，含请求行、头和正文的长度 |
| body_bytes_sent | 返回给客户端的响应体字节数 |
| upstream_response_time | 上游响应耗时。重试时分析表取末次，可缺失 |
| upstream_status | 原始上游状态序列，便于判断重试和代理异常 |
| upstream_connect_time | 连接上游耗时。不是单一数值时派生列留空 |
| upstream_header_time | 上游响应头耗时。不是单一数值时派生列留空 |
| cache_status | 上游缓存状态，未配置时无有效值 |
| tls_version | TLS 协议版本，明文访问时无值 |
| connection_requests | 在该连接上处理过的请求计数 |
| os | 基于 User-Agent 的粗粒度系统分类 |
| browser | 基于 User-Agent 的粗粒度客户端分类 |

不写入请求或响应正文、完整请求头、原始 User-Agent、Cookie、Authorization、完整 Referer、查询串。敏感路径段按已知模式处理，发布前仍须检查自定义路由、编码变体和落盘样本。旧 combined 文件可能仍含参数，按原权限和保留策略单独管理。不要把 IP、域名、URI 或请求 ID 加入流标签。单行上限 2 MiB，检查源端超限计数，不能承诺所有超大事件无损。

## 5. 验收、补采与回退

对每个域名分别请求 80 和 443，用无凭据且无副作用的路径标记。确认两边实际写入、旧日志仍按原配置输出。核查 GET、POST、预检、静态资源、重定向、4xx、5xx、无上游、TLS 和长连接。长连接关闭后才有日志，HTTP 101 的持续时间不能直接当成接口处理耗时。

1. 固定时区和左闭右开窗口，等待两侧写入完成。按域名比对源文件行数、VictoriaLogs count、ClickHouse count 和去重请求 ID。逐项核对最新时间、空正文、拒绝和重试。检查原始 JSON 的 24 个键与序列化后的两份输出。计数一致仍要抽样回查请求 ID 和正文。
2. 用 `{namespace="web",container="nginx-web"} | stats by (domain) count() as requests, count_uniq(trace_id) as ids` 在同一时间窗验收。Grafana 检查全部和单域名、HTTP 状态、慢请求、空窗口、历史窗口、跳转和刷新。低频站点通过清单保留在选择器中，不依靠最近 15 分钟流量发现。
3. 在隔离环境断开一端，检查另一端继续接收。恢复后观察积压回落、两边去重数和两次重启之间的位点。确认、磁盘缓冲与重试不提供端到端恰好一次保证。单独验证轮转后旧文件尾部和新文件首条。
4. 需要历史补采时，先按域名及原格式盘点活动文件、日期归档和 gzip。只读抽样，按实际时区解释事件时间。固定切点 T，历史只收早于 T 的记录。新旧文件同秒重叠时逐条比对，不能单靠秒级时间切分。清单包含已核实文件身份、偏移、批次、散列和异常数。
5. combined 缺耗时的记录保存在独立的可空历史列。请求量、状态码照常计入，平均、分位数和慢请求比例只使用有实测耗时的记录。没有请求 ID 时另建稳定的补采标识并明确来源。单独的 state、限速、固定窗口、最小化授权，脱敏后再导入。新表模板不会自动解析旧格式或回填历史。避免实时视图和手工汇总重复计数，见[切点与级联汇总](access-analytics.md)。补采完成即核对分域总量和去重数，撤销临时权限并清理临时样本。
6. 回退前保存最新配置、位点、队列和数据快照。先撤新增站点日志指令，再撤 http 级定义，nginx -t 通过后平滑加载。等待队列追平才停止指定采集器。仅大屏异常时恢复原 UID、目录和定义。不要清空 checkpoint、删除原日志或用旧版本直接打开已迁移的数据目录。

## 6. 升级后单独验收四个层面

| 检查层 | 通过条件 |
|---|---|
| 运行组件 | 对照实际镜像 ID、版本、容器资源、挂载、签名、重启和 OOM。历史插件先打入新只读版本目录，在副本启动 |
| 文件采集 | 检查实际挂载与文件内容。PHP runtime 即使挂在名为 nginx 的目录，也要按[PHP 请求块、CLI、支付及发票格式](php-runtime-preflight.md)解析。不能把分隔线当成请求 |
| 数据质量 | 同一窗口核对文件位点、最新时间、正文、级别和错误数。有错误文本而 level 为空时，继续检查解析。位点超过大小或轮转后落后需先[核对文件身份](host-log-rotation-recovery.md) |
| Grafana | 读取已保存大屏 UID、实际数据源 UID、查询表达式和浏览器结果。不同环境的修订号不可直接比较。保留旧字段的历史入口，检查有数据、无数据、清空和恢复 |

发布新版本不会自动替换线上大屏或重新解析存量日志。生成器只写待审阅文件，现场变更、验收、回退点须分别记录。
