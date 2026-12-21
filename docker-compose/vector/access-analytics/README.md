# 访问分析生成器

[架构与回填手册](../../../docs/access-analytics.md) · [主机采集](../host-automq/README.md) · [Kubernetes](../../../k8s-deployment/vector/gateway/README.md)

单机 NGINX 直接写入两个后端时，选 [nginx-direct](../../../docs/nginx-direct.md)。下面的 nginx、store 属于缓冲路线，不能和直写重复读取同一文件。

在仓库根目录执行。需要 Python 3.10+ 和 `python3 -m pip install -r scripts/requirements-automq.txt`。仅渲染配置，不连接服务，不部署，不覆盖已有输出目录。以下使用合成 inventory，现场必须换为实际导出。`consumer.template.yaml` 由生成器注入 GeoIP 处理，不可直接部署。

```bash
umask 077
WORK=$(mktemp -d)
CUT=$(TZ=Asia/Shanghai date -d '+1 hour' '+%F %T')
python3 scripts/render-host-log-collector.py docker-compose/vector/access-analytics/store.inventory.example.yaml "$WORK/store-base"
python3 scripts/render-host-log-collector.py consumer "$WORK/store-vl" --project storefront
python3 scripts/render-access.py store --live "$WORK/store-base/vector.yaml" --raw "$WORK/store-vl/vector.yaml" --cutoff "$CUT" --output "$WORK/store"
python3 scripts/render-access.py saas --cutoff "$CUT" --output "$WORK/saas"
python3 scripts/render-host-log-collector.py docker-compose/vector/nginx-access/nginx.inventory.example.yaml "$WORK/nginx-base"
python3 scripts/render-host-log-collector.py consumer "$WORK/nginx-vl" --project website
python3 scripts/render-access.py nginx --live "$WORK/nginx-base/vector.yaml" --raw "$WORK/nginx-vl/vector.yaml" --name website --service nginx-web --metrics-port 19626 --cutoff "$CUT" --output "$WORK/nginx"
for route in store saas nginx; do (cd "$WORK/$route" && sha256sum -c SHA256SUMS); done
```

`store` 以项目 `storefront` 展示多个网关。来源服务名在 `scripts/access/dashboard.py` 的 `GATES` 集中维护，改名应同步核对 `pipeline.py`、解析器、内外网关与业务码分类。`nginx` 需要独占 access 文件，不能和 error 共用同一 source。每个项目采用独立 state、账号、Topic 和组。已有部署传入真实 `vector.yaml`，核对来源、fingerprint、队列和回退副本，避免重复叠加。

### 汇总多个 NGINX 项目

`nginx` 为单项目生成 78 个数据面板。需要同时筛选多个项目时，另用 `nginx-board` 生成 4 个只读视图的建表语句及独立大屏。可以单独渲染并审阅。部署前要先准备清单中的每个项目表和汇总，示例中的两个项目与上方单项目 `website` 分开演示。见[多项目接入和版本迁移](../../../docs/nginx-access.md)。

```bash
python3 scripts/render-access.py nginx-board \
  --catalog docker-compose/vector/nginx-access/catalog.example.yaml \
  --output "$WORK/board"
(cd "$WORK/board" && sha256sum -c SHA256SUMS)
```

## 交付清单

| 产物 | 使用方法 |
|---|---|
| `schema.sql` | 只对新建的 `store` 或 `nginx` 明细执行。默认数据库 `gateway_logs` 必须先存在 |
| `rollups.sql` | 创建三级汇总、最小权限及视图。先由管理员核对 `CREATE USER vvg_rollup_owner HOST NONE`，确认覆盖范围与入库切点，手册另列历史回填 |
| `dashboard.json` | 数据源 `gateway-clickhouse`，Grafana 只读账号需要必要列与三级汇总 SELECT。`saas` 和默认 65 面板使用相同 UID，替换已有定义前备份，不能同时 provision |
| `producer.yaml` 和 `producer.override.yaml` | 原主机采集器的 Vector 配置和 Compose 补充项，保留主机专属挂载和 state |
| `consumer.yaml`、`consumer.compose.yaml`、`consumer.env.example` | 独立消费者的配置、启动文件和环境示例。由 `store` 与 `nginx` 同步生成 |
| `scrape.yaml` | 同网络抓取目标，容器名或网络变化时同步检查抓取任务 |

## 部署与维护

### 一次准备一个消费者目录

使用支持 `bind.create_host_path` 和 `config --format json` 的 Docker Compose V2。在 Linux 上先运行上面的渲染命令。`--metrics-port` 为本机回环端口，范围 1024 到 65535，默认 19625。示例网关和 NGINX 分别使用 19625 和 19626。新增项目要分配空闲端口。容器内统一监听 9599。不要在多个目录共用同一份 `.env`。

以下只准备新目录。示例使用临时目录，正式部署先将 `DEST` 改为持久目录。`BUNDLE` 指向已验证的单项目产物。新目录内的配置和秘密文件分开交付。已有系统升级时跳过初始化，按差异更新，沿用原 Compose 项目名、容器名、端口、密钥和 state。

```bash
set -eu
umask 077
BUNDLE="$WORK/nginx"
DEST="$WORK/consumer-website"
(cd "$BUNDLE" && sha256sum -c SHA256SUMS)
mkdir -m 0700 "$DEST"
mkdir -p "$DEST/config" "$DEST/state" "$DEST/secrets/kafka" "$DEST/secrets/clickhouse"
install -m 0600 "$BUNDLE/consumer.compose.yaml" "$DEST/compose.yaml"
install -m 0600 "$BUNDLE/consumer.env.example" "$DEST/.env"
install -m 0600 "$BUNDLE/consumer.yaml" "$DEST/config/vector.yaml"
```

1. 按[固定资产声明](../../../k8s-deployment/vector/gateway/geoip/NOTICE.md)放置 `config/dbip-city-lite-2026-09.mmdb`。用密钥管理工具写入 `secrets/kafka/access`、`secrets/clickhouse/username` 和 `secrets/clickhouse/password`，文件权限 0600。写入身份仅授明细 INSERT。不要把整个渲染包复制到消费者。
2. 在 `.env` 中填入已缓存的私库 `VECTOR_IMAGE` 精确标签和 SHA-256。设置消费者容器可访问的 `CLICKHOUSE_URL`，不含凭据。仓库 ClickHouse 示例使用 host 网络，不能假设容器内的 localhost 或服务名可用。核对 `CLICKHOUSE_DATABASE` 与本次 SQL 库名一致。检查 `AUTOMQ_NETWORK` 已存在、`AUTOMQ_BOOTSTRAP_SERVERS` 及 Broker 返回的地址均可达。目录缺失时 Compose 会拒绝挂载。
3. 按 `consumer.yaml` 核对 Topic 和 group。生产者仅写目标 Topic，消费者只读指定 Topic 和 group。先在隔离副本验证，再切换目标。清除 shell 中可能覆盖项目 `.env` 的同名变量。使用与正式启动一致的执行用户和环境。

```bash
# 在仓库根目录执行，可在命令末尾继续列出同机的其他消费者目录
python3 scripts/check-access-deployment.py "$DEST"
(
  cd "$DEST"
  docker compose --env-file .env -f compose.yaml config -q
  docker compose --env-file .env -f compose.yaml run --rm --no-deps consumer validate --no-environment /etc/vector/vector.yaml
)
```

预检只读取本机文件与 Compose 展开结果，检查密钥、挂载、镜像格式、GeoIP 校验和、端口和项目隔离。同一命令内会检查重复的项目、容器、端口、state、Topic、消费组及库表。按同机、同一套后端分批检查。还要独立核对本地镜像摘要、端口实际占用、网络、数据库权限和剩余磁盘。包含敏感值的展开结果仅限在本地查看。

### 先启动消费者，再切换采集端

确认数据库、权限、Topic 和回填切点已准备好，先启动对应消费者。

```bash
(cd "$DEST" && docker compose --env-file .env -f compose.yaml up -d --no-deps --pull never consumer)
(cd "$DEST" && docker compose --env-file .env -f compose.yaml ps)
```

在原采集目录备份配置及其摘要。`producer.yaml` 对应原 `config/vector.yaml`，`producer.override.yaml` 放到原 `compose.yaml` 旁。在现有 `.env` 补充 `VICTORIALOGS_URL` 和 `VICTORIALOGS_TENANT_ID`，保留原应用日志密钥 `secrets/password`，独立生产密钥写入 `secrets/access`。原有 Compose 如包含额外 `-f` 或 `-p` 参数，须完整保留并把补充文件放在最后。核对配置挂载、日志路径和 state 没有发生意外变化。先在副本验证以下命令，现场只重建获批的采集服务。

```bash
docker compose -f compose.yaml -f producer.override.yaml config -q
docker compose -f compose.yaml -f producer.override.yaml run --rm --no-deps vector validate --no-environment /etc/vector/vector.yaml
# 核对无误后逐节点执行，每次都使用同一组 Compose 文件
docker compose -f compose.yaml -f producer.override.yaml up -d --no-deps --pull never vector
```

- `healthy` 只验证容器内指标接口。每个节点发送一条无敏感信息的测试请求，依次检查检索正文、生产者拒绝计数、Topic 与组进度、明细和汇总。不同 Topic 的 offset 不能连续比较。部署监控时将生成的 `scrape.yaml` 合并到可访问该容器网络的抓取器，确认目标上线。
- [告警示例](alerts.yaml)与 `collect-health.sh` 按示例项目设计。部署前核对表、任务名、分区数和容量。脚本要求本机容器名 `clickhouse`，专用 `healthcheck` 用户能读目标入库时间列、`system.asynchronous_insert_log`、`system.parts`、`system.query_log` 及 `system.disks`。核对指标地址、认证目录和预期指标数。可选的 `vvg-access-health.service` 与 timer 路径见 unit。验证通知和恢复。
- watchdog 中的访问分析组默认关闭，现有规则只对应示例 `storefront` 的项目、容器和消费组。不要直接套用到 NGINX。旧配置与校验和归档到自动加载目录之外，按版本保留回退点。回退前排空可恢复队列，按原边界恢复配套文件和挂载。保留 state、checkpoint 和消费位点。生产凭据、清单、备份与渲染产物禁止提交。

## Kubernetes 单一采集者迁移

`--gateway`、`--general` 分别是已通过仓库 AutoMQ 生成器派生、从实际 ConfigMap 提取的 **Vector YAML**。以下示例假定专用采集文件已明确配置为 `/var/log/containers/gw-*_prod_api-*.log`，日志头、命名空间和容器格式与模板相同。`--cutoff` 此处是原文所有权的 UTC 切点，和汇总入库切点相互独立。

```bash
python3 scripts/render-access.py ownership --gateway "$WORK/gateway-live.yaml" \
  --general "$WORK/general-live.yaml" --namespace prod --pod gw --container api \
  --tenant 99:99 --cutoff "$(date -u -d '+30 minutes' '+%FT%TZ')" --output "$WORK/handoff"
```

1. 备份两份 DaemonSet、ConfigMap、Secret 引用及 checkpoint，检查 `VLS_ENDPOINT` 在专用 DaemonSet 已注入。通用项目原文的历史路由须先通过安全检查。不能把实际未脱敏的网关 Header 或 Body 送入通用 Kafka Topic。
2. 在隔离环境回放合法、异常、交错、堆栈和 CRI P/F 样本。对每份渲染结果执行实际 Vector 版本校验。每步使用新 ConfigMap 与 `vector-config-sha256`，检查 `kubectl diff` 及 `rollout status`。
3. 在切点前先滚动 `general-transition.yaml`，验证直写和普通应用路由，再滚动专用 `gateway.yaml`。如无法按时完成，在切点前重新生成并发布具有更晚切点的配对配置，避免恢复不安全的历史路由。专用分支只接收切点及之后的原文，过渡配置将切点前的目标原文遮蔽凭据后直写同一租户，预留额外 1 GiB 磁盘队列。`kubernetes_logs` 源不支持端到端确认，sink 确认无法消除进程异常退出造成的缺口，保留轮转文件并逐时间桶对账。确认两侧时钟使用同一条 CRI 首行时间，排空队列后再切最终配置。
4. 验证两侧后再发布 `general-final.yaml` 排除轮转文件，复查实际打开的 inode，每条源应只剩一个所有者。失败时先确定最后已写入的时间边界，反向接管并核对重复。不要重置 checkpoint。
