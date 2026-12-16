# 访问分析生成器

[架构与回填手册](../../../docs/access-analytics.md) · [主机采集](../host-automq/README.md) · [Kubernetes](../../../k8s-deployment/vector/gateway/README.md)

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
python3 scripts/render-access.py nginx --live "$WORK/nginx-base/vector.yaml" --raw "$WORK/nginx-vl/vector.yaml" --name website --service nginx-web --cutoff "$CUT" --output "$WORK/nginx"
for route in store saas nginx; do (cd "$WORK/$route" && sha256sum -c SHA256SUMS); done
```

`store` 以项目 `storefront` 展示多个网关。来源服务名在 `scripts/access/dashboard.py` 的 `GATES` 集中维护，改名应同步核对 `pipeline.py`、解析器、内外网关与业务码分类。`nginx` 需要独占 access 文件，不能和 error 共用同一 source。每个项目采用独立 state、账号、Topic 和组。已有部署传入真实 `vector.yaml`，核对来源、fingerprint、队列和回退副本，避免重复叠加。

## 交付清单

| 产物 | 使用方法 |
|---|---|
| `schema.sql` | 只对新建的 `store` 或 `nginx` 明细执行。默认数据库 `gateway_logs` 必须先存在 |
| `rollups.sql` | 创建三级汇总、最小权限及视图。先由管理员核对 `CREATE USER vvg_rollup_owner HOST NONE`，确认覆盖范围与入库切点，手册另列历史回填 |
| `dashboard.json` | 数据源 `gateway-clickhouse`，Grafana 只读账号需要必要列与三级汇总 SELECT。`saas` 和默认 65 面板使用相同 UID，替换已有定义前备份，不能同时 provision |
| `producer.yaml` | 交给原主机采集服务。沿用其 Compose 和挂载，显式补充 `VICTORIALOGS_URL` 与 `VICTORIALOGS_TENANT_ID` 环境变量。`secrets/access` 为独立生产密钥。兼容普通应用日志的原 `secrets/password` 保留 |
| `consumer.yaml` | 放到独立消费者的 `config/vector.yaml`，使用本目录 `compose.yaml` 和 `config/`、`state/`、`secrets/`。消费者仅持有 `secrets/kafka/access` 及 `secrets/clickhouse/{username,password}`，写入账号仅授明细 INSERT |

- `.env` 设置已缓存的私库镜像 `VECTOR_IMAGE`（精确 tag 和 digest）、`CLICKHOUSE_URL`、`CLICKHOUSE_DATABASE`，网络 `automq` 需要已存在。多项目需使用不同 Compose 项目、容器名和宿主端口。目录 0700，密钥 0600。GeoIP 文件按 [固定资产声明](../../../k8s-deployment/vector/gateway/geoip/NOTICE.md)校验后放入 `config/`。
- 新建并核对 `consumer.yaml` 指定的 Topic 和 group，生产者仅写目标 Topic，消费者只读指定 Topic 和 group。用 `docker compose config -q`、`docker compose run --rm --no-deps consumer validate --no-environment /etc/vector/vector.yaml` 检查。先验证含密钥挂载的隔离副本，确认 consumer 能写再按节点切 producer。不能把两个不同 Topic 的 offset 当作一个连续序列。
- 默认 `scrape.yaml` 与 `alerts.yaml` 面向两个示例项目，按实际 job、分区数和容量调整。`collect-health.sh` 要求本机容器名 `clickhouse`，专用 `healthcheck` 用户能读目标的入库时间列、`system.asynchronous_insert_log`、`system.parts`、`system.query_log` 及 `system.disks`。使用脚本前核对本地指标写入地址、认证目录、项目和库名。`vvg-access-health.service` 与 timer 为可选示例，部署路径见 unit。只启用一个项目时按实际表修改探针和预期指标数。告警启用后验证通知和恢复。
- 自动恢复 watchdog 默认关闭该可选组。仅在项目、容器名、group 与脚本完全匹配且已评估重启风险时启用对应 marker。回退先保留 state，排空可恢复队列，按新旧边界恢复生成前配置。生产凭据、实际清单和渲染产物禁止提交。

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
