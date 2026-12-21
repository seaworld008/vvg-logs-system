# ClickHouse Docker Compose

`initdb/001-gateway-schema.sql` 保持原始 30 天明细契约。增强版独立的 `initdb-access.sql.example` 由[访问生成器](../vector/access-analytics/README.md)渲染，默认 180 天，不会自动改动已有表。视图、回填和阈值切换见[分析手册](../../docs/access-analytics.md)。

本目录是仓库中唯一的 ClickHouse 服务部署入口。当前 schema用于 Gateway 结构化访问
日志；Vector采集和 Grafana展示配置分别归入统一的 Kubernetes Vector 与 Grafana
服务目录，不在这里复制部署文件。

验证基线：ClickHouse `26.11.22.26-alpine`（最新已验证稳定版；若需长期 LTS 分支可保留 `26.8` LTS）。生产操作前阅读
[Vector/ClickHouse/Grafana 运行手册](../../docs/vector-clickhouse-gateway-runbook.md) 及
[均衡负载与高性能调优手册](../../docs/performance-tuning-balanced-load-runbook.md)。

## 目录

```text
docker-compose/clickhouse/
  docker-compose.yml
  config/observability.xml
  config/z-tuning.xml
  users/z-profile-tuning.example.xml
  initdb/001-gateway-schema.sql
  README.md
```

关联配置：

- Gateway 直写 Vector：`k8s-deployment/vector/gateway/direct-containerd.yaml`
- Gateway AutoMQ producer：`k8s-deployment/vector/gateway/automq-containerd-production.yaml`
- Grafana可选路线：`docker-compose/grafana/routes/gateway-clickhouse/`
- 四条链路选型：`docs/log-pipeline-selection.md`

## 部署前替换

- 私库 `registry.example.com/observability/...`；
- `CHANGE_ME_BEFORE_DEPLOY` 初始写入密码；
- 数据、日志目录和资源边界。

真实密码、地址和服务器清单不得提交到 Git。生产单文件 Compose若包含实际密码必须
设为 `0600`，并留在目标机的受限目录。

## 镜像交付

在受控机器拉取精确已验证稳定版本、记录 RepoDigest 并推入私库。生产启动禁止在线拉取：

```bash
docker pull clickhouse/clickhouse-server:26.11.22.26-alpine
docker image inspect clickhouse/clickhouse-server:26.11.22.26-alpine \
  --format 'id={{.Id}} digests={{json .RepoDigests}} size={{.Size}}'

docker tag clickhouse/clickhouse-server:26.11.22.26-alpine \
  registry.example.com/observability/clickhouse/clickhouse-server:26.11.22.26-alpine
docker push \
  registry.example.com/observability/clickhouse/clickhouse-server:26.11.22.26-alpine
```

无法出网时使用 `docker save | gzip`、SHA-256、内网传输和 `docker load`；私库确认
可拉取后删除中转包。

## 启动

```bash
cd docker-compose/clickhouse
install -d -m 0750 data logs
chmod 0600 docker-compose.yml
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up -d
docker compose -f docker-compose.yml ps
```

`001-gateway-schema.sql` 只在空数据目录首次初始化时执行。已有数据库升级必须先停止
写入并创建一致性数据副本；不得把新版本直接指向唯一生产目录。

## 长期运行边界

- 月分区、紧凑主键、30 天 Gateway 业务 TTL；
- `query_log`/`error_log` 7 天 TTL，其余 system log 3 天 TTL 且 `flush_interval_milliseconds=30000`，关闭 `trace_log` 与 `processors_profile_log`；
- `config/z-tuning.xml` 按字母序排在 `config.xml` 之后（防止 `<clickhouse replace="true">` 覆盖调优参数），为 8 GiB / 3.0 CPU 共享容器限定内存与线程池上限（`background_pool_size=6` 时必须同步下调 `<merge_tree>` 空闲槽位阈值 `4/6/8`，否则触发 `Code: 36` `sanityCheck`）；
- `users/z-profile-tuning.example.xml` 提供 `async_insert=1` + `wait_for_async_insert=1`（`1000ms–5000ms`）、`max_memory_usage=3GB` 与 `max_threads=2` 模板；如挂载至 `users.d/` 请去掉 `.example` 后单文件只读挂载或合并进现有 `users.xml`，切勿将含 `*.example.xml` 的目录整目录挂载；
- 认证健康检查、120 秒优雅停止、3 CPU/8 GiB（`mem_limit == memswap_limit`，零 swap）和 PID 边界；
- `pull_policy: never`，正式启动不联网；
- 已有业务表的分区、ORDER BY、TTL、MV 和 projection 不随镜像升级修改。

## 验证

```bash
bash scripts/validate-clickhouse-gateway.sh --static
bash scripts/validate-clickhouse-gateway.sh --runtime
```

运行时还要验证最新写入延迟、异步插入失败、parts/mutation、历史查询、Vector buffer、
容器重启和 OOM。仅容器 Running或 HTTP 200不足以证明链路正常。

## NGINX 独立直写实例

仅适用于新实例，已有服务先检查容量与隔离需求。[独立 Compose](nginx-direct.compose.yaml) 使用私库 ClickHouse 26.8.71.3-alpine LTS，固定 4 CPU 和 8 GiB，默认仅绑定宿主机回环端口。内存与 CPU 是容器上限，单次查询仍有线程数和内存限制。此配置不安装应用 Gateway 的初始化表。先根据宿主机可用资源评估，保留业务和磁盘写入余量。

1. 在已授权的独立主机选一个全新目录，例如 /data/clickhouse。保留此处的 config、users、[补充 TTL](nginx-log-ttl.xml) 和 nginx-direct.compose.yaml 相对路径。不要覆盖旧数据。准备 mode 0600 的 .env。CH_REPOSITORY 为私库镜像路径，不含 tag，CH_DIGEST 为已验证的 sha256 摘要（含 sha256 前缀）。先完成镜像入库、拉取及摘要核对。跨机部署时将 CH_BIND 设为专用内网地址并限制网络访问范围。
2. 保留 [default 仅容器本机访问](users/nginx-local.xml) 的限制。首次启动前检查所有配置文件挂载。先在第二份全新数据目录、回环端口做隔离测试，验证下面的命令和错误账号拒绝。再按目标环境应用。

```bash
export COMPOSE_FILE=nginx-direct.compose.yaml
docker compose config -q
docker compose up -d --pull never clickhouse
docker compose exec -T clickhouse clickhouse-client -q "SELECT version(), timezone()"
```

3. 从容器内使用本地管理连接，按[专用写入、只读查询与建表顺序](../../docs/nginx-direct.md)授权。不要给采集器和 Grafana 配置 default。复核非本机的 default 被拒、只读身份无写入权限、写入身份只限指定明细表。
4. 核对 CGroupMaxCPU、CGroupMemoryTotal、实际监听、重启、OOM、写入失败及副本余量。新库可在隔离测试中运行 SYSTEM FLUSH LOGS 触发懒建表，再检查 system.tables。自带 engine 的 opentelemetry_span_log 必须在 engine 内按 finish_date 设置 TTL。不要在既有实例上直接套用该配置，旧表先逐一核实 DDL、所有权和备份。

```sql
SELECT name, value FROM system.asynchronous_metrics
WHERE name IN ('CGroupMaxCPU', 'CGroupMemoryTotal', 'MemoryResident');
SELECT name, total_rows FROM system.tables
WHERE database='system' AND engine='MergeTree' AND position(create_table_query,'TTL')=0;
SELECT status, count() FROM system.asynchronous_insert_log
WHERE event_time >= now() - INTERVAL 15 MINUTE GROUP BY status;
```

该配置为单节点。回退前先停止写入并确认缓冲和备份，不使用 down -v 清数据。
