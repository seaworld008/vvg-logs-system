# 均衡负载与高性能调优手册

> 验证基线：ClickHouse `26.11.22.26-alpine`、VictoriaMetrics `v1.158.0`、VictoriaLogs `v1.56.0`、Vector `0.64.0-alpine`、Nginx `1.30+`
>
> 目标边界：在**严格禁用 Swap**（宿主机零 Swap 且所有容器 `mem_limit == memswap_limit`）的前提下，通过批处理合批、去重降噪、GC 与 Linux Page Cache 协同，在现有硬件配置下发挥最大吞吐与查询性能，同时将宿主机单核负载控制在合理安全区间。

本文沉淀在两类典型 4C 16 GiB 生产角色宿主机上的实测调优经验，适用于需要在当前环境不扩容、不仓促跨机迁移、保持服务隔离与可回滚的前提下提升性能并消除虚高负载。所有示例均已脱敏。

---

## 1. 调优前原则与决策边界

1. **严格禁用 Swap，拒绝“虚高内存占位”**：
   数据库、时序库和日志检索服务一旦触发 Swap 抖动，尾延迟会成数量级恶化。容器统一配置 `memswap_limit == mem_limit`，内存余量保留给内核 Page Cache 与峰值并发，不用无意义大数组占位来“刷高”`used` 指标。
2. **先消除写放大与 GC 抖动，再评估是否跨机迁移**：
   - 当宿主机通过合批、减少 system log 写放大和线程池裁剪即可把 5 分钟单核负载降至安全线以下且保留充裕内存余量时，**暂不跨机迁移**，避免把独立故障域耦合成单点放大风险。
   - 仅当连续多天出现真实排队超时、内存不可压缩不足或单机磁盘带宽触顶时，再结合 [ELK 退役与专用主机容量手册](./elk-retirement-and-victorialogs-capacity-runbook.md) 与 [共享宿主机负载管理手册](./shared-host-load-runbook.md) 做受控拆分。
3. **所有运行时变更必须持久化回写**：
   不允许只用 `docker update` 或临时 CLI 参数改完即走；必须同步更新对应 `docker-compose.yml` / `.env` / `config.d` / `conf.d`，保存修改前只读备份，并用静态与配置校验确认重启后参数不丢失。

---

## 2. 场景一：共享 4C 16 GiB 主机写放大治理（ClickHouse + AutoMQ + VictoriaMetrics）

### 2.1 高负载根因特征

在同时运行 ClickHouse、AutoMQ 消费者和夜莺/VictoriaMetrics 的共享 4 核主机上，触发“5 分钟单核平均负载持续 > 1.0”的常见原因并非吞吐已触及物理极限，而是：

1. **高频小批写入导致的 MergeTree 写放大**：每秒/每秒多次微小写入产生大量小 part（`NewPart`），随后触发频繁后台 `MergeParts` 与锁/CPU 竞争。
2. **过度频繁且不必要的 ClickHouse system log 剖析落盘**：默认 `trace_log`（采样堆栈）与 `processors_profile_log` 以及默认 `7500ms` 的 flush 周期每分钟持续制造无价值的小 part 和合并压力。
3. **后台线程与查询并发未按共享核数封顶**：突发大查询或满核后台 merge 抢占同宿主机 Broker / 消费 / 监控进程 CPU。

### 2.2 ClickHouse 升级（`26.8` -> `26.11.7.10-alpine`）与稳定性调优

完整备份、loopback 数据副本 dry-run 和回滚门禁见 [Vector -> ClickHouse -> Grafana 运行手册](./vector-clickhouse-gateway-runbook.md)。生产模板见 `docker-compose/clickhouse/`。

#### 关键配置与实测避坑点

1. **`config.xml` `<clickhouse replace="true">` 文件排序陷阱**：
   如果宿主机 `config.d/config.xml` 根元素携带 `replace="true"`，ClickHouse 会按文件名字母序合并配置。所有调优配置必须放在按字母序排在 `config.xml` 之后的文件中（如仓库中的 [`docker-compose/clickhouse/config/z-tuning.xml`](../docker-compose/clickhouse/config/z-tuning.xml)），否则调优参数会被全量静默覆盖。
2. **下调 `background_pool_size` 必须同步下调 `<merge_tree>` 池阈值（防 `Code: 36`）**：
   为了在 3.0 CPU 配额、共享 4 核宿主上遏制后台并发风暴，可将 `background_pool_size` 设为 `6`（`background_merges_mutations_concurrency_ratio=2`，合计合并槽位 `12`）。但 ClickHouse 默认的：
   - `number_of_free_entries_in_pool_to_execute_mutation`（默认 `20`）
   - `number_of_free_entries_in_pool_to_execute_optimize_entire_partition`（默认 `25`）
   会大于 `12` 个总槽位，导致启动时 `MergeTreeSettingsImpl::sanityCheck` 以错误码 `Code: 36` 直接崩溃退出。必须在 `z-tuning.xml` 的 `<merge_tree>` 中同步下调为：
   - `number_of_free_entries_in_pool_to_lower_max_size_of_merge = 4`
   - `number_of_free_entries_in_pool_to_execute_mutation = 6`
   - `number_of_free_entries_in_pool_to_execute_optimize_entire_partition = 8`
   - `max_bytes_to_merge_at_max_space_in_pool = 10737418240`
3. **内存、缓存与单查询上限**：
   在 `8 GiB` 容器限额（`memswap_limit: 8g`、`cpus: 3.0`）下：
   - 服务器级：`max_server_memory_usage_to_ram_ratio = 0.75`（对应约 `6.0 GiB`）、`mark_cache_size = 1 GiB`、`uncompressed_cache_size = 512 MiB`。
   - 默认 profile 级（见 [`docker-compose/clickhouse/users/z-profile-tuning.example.xml`](../docker-compose/clickhouse/users/z-profile-tuning.example.xml)）：`max_memory_usage = 3000000000`、`max_threads = 2`。注意如将该文件放入 `users.d/`，请去掉 `.example` 后缀并**单文件只读挂载**或将字段合并进现有 `users.xml`（保留既有账号密码哈希），切勿把包含 `*.example.xml` 的目录整目录挂载，因为 ClickHouse 会加载 `users.d/*.xml` 下的所有 XML 文件。
4. **砍掉无效 system log 写放大（[`observability.xml`](../docker-compose/clickhouse/config/observability.xml)）**：
   - `query_log` 与 `error_log` 保留 7 天 TTL；
   - 其余保留的 system log 缩短至 3 天 TTL；
   - 全部保留的 system log 统一将 `flush_interval_milliseconds` 从 `7500` 拉长到 `30000`；
   - 使用 `<trace_log remove="1"/>` 与 `<processors_profile_log remove="1"/>` 关闭高频剖析表落盘。
5. **端到端异步合批（`async_insert` + AutoMQ Vector Consumer Batch）**：
   - ClickHouse profile 启用 `async_insert=1`、`wait_for_async_insert=1`、`async_insert_busy_timeout_min_ms=1000`、`async_insert_busy_timeout_max_ms=5000`、`async_insert_max_data_size=10485760`；
   - AutoMQ Gateway 消费者 [`vector-gateway-consumer.yaml`](../docker-compose/automq/config/vector-gateway-consumer.yaml) 调整 `sinks.clickhouse.batch` 为 `max_bytes: 5242880`、`max_events: 10000`、`timeout_secs: 10`（保持 `request.timeout_secs: 180` 大于服务端等待超时，确保只在落盘成功后 ack）。
6. **TTL 与 `AggregatingMergeTree` 升级行数核对原则**：
   带有 30 天 TTL 淘汰或 `AggregatingMergeTree` 物化视图的表，在停写备份到新版本重新运行的窗口期内核减部分过期/合并行属正常行为。核验数据完整性的正确方法是同时检查 `system.part_log` 中的 `TTLDeleteMerge` / `RegularMerge` 记录以及 `SELECT count() FROM system.detached_parts` 为 `0`。

#### 实测收益（25 分钟持续观察对照）

- 10 分钟窗口 `NewPart` 次数：`2730 -> 467`（**-83%**）；
- 10 分钟窗口 `MergeParts` 次数：`1233 -> 166`（**-86.5%**，平均 merge 耗时约 `4.18s`）；
- 10 分钟窗口 `Insert` / `AsyncInsertFlush` 次数：`268 -> 44`（**-83.6%**，单批均行数显著提升）；
- 宿主负载稳定在 `0.73, 1.01, 1.32`（`Swap: 0B`，可用内存 `7.2 GiB / 15 GiB`），ClickHouse 自身常驻仅 `~658 MiB / 8 GiB`。

### 2.3 VictoriaMetrics 升级（`v1.147.0` -> `v1.157.0`）与 Compose 持久化

当 VictoriaMetrics 与夜莺等组件共宿在 4C 16 GiB 主机时，升级并持久化到生产 `docker-compose.yaml` 遵循以下准则：

1. **持久化核心参数（禁止依赖 `docker update` 漂移）**：
   - 资源上限：`mem_limit: 4g`、`memswap_limit: 4g`（无 swap）、`stop_grace_period: 2m`。
   - 关键启动参数：`--memory.allowedPercent=75`（约 `3 GiB` 内部内存预算）、`--search.maxConcurrentRequests=16`、`--search.maxQueueDuration=15s`、`--maxLabelsPerTimeseries=60`。
2. **Scratch 镜像原生健康检查**：
   VictoriaMetrics 官方二进制镜像没有 shell / `curl` / `wget`，应在 Compose 中使用官方内置自检命令：
   ```yaml
   healthcheck:
     test: ["CMD", "/victoria-metrics-prod", "-healthcheck"]
   ```
3. **目录名与 Compose Project 名不一致时的重建陷阱**：
   若维护目录软链为 `current` 等通用名而线上实际 project 为专属名称（如通过 `docker inspect` 读取 `com.docker.compose.project` 标签核对），重建单个服务时必须显式传入 `docker compose -p <project_name> up -d --no-deps victoriametrics`，否则会因为默认采用目录 basename 导致重建出错误项目前缀的新容器或网络冲突。
4. **历史遗留清理安全提示**：
   清理旧版本残留数据时，仅删除确认属于旧版本、`docker ps`/`Mounts` 均已不再挂载且完成切换验证的孤立目录，严禁使用宽泛通配符清理在线卷。

---

## 3. 场景二：专用 4C 16 GiB 日志主机高性能调优（VictoriaLogs + Consumers + Nginx）

### 3.1 误区澄清：为什么主机内存利用率看起来只有 ~20%？

在 ELK 已退役、仅运行 VictoriaLogs（`v1.55.0`）、AutoMQ 消费端（Vector）和 Nginx 反代的 `16 GiB` 专用主机上，运维人员常在 `free -h` 中看到 `used` 仅 `~2.5–3.2 GiB`（约 `20%`）：

1. **大量热数据已由 Linux OS Page Cache 缓存**：查看 `/proc/meminfo` 或 `free -h` 的 `buff/cache` 可发现 `Cached` 高达 `11–13 GiB`——这是 VictoriaLogs 通过 `mmap` 读取数百 GiB 压缩块与索引时内核自动维护的高速页缓存；`used` 不包含可回收 `Cached`，并不代表内存闲置浪费。
2. **Go 默认 `GOGC=100` 过早压低堆并引发频繁 STW/GC CPU 开销**：在数百 GiB 数据量、高并发检索与实时写入场景下，默认 `GOGC=100` 往往把 Go 进程堆常驻压死在 `~200–300 MiB`，导致每小时触发数千次 GC、消耗数十至上百秒本可用于查询或压缩合并的 CPU。

### 3.2 高性能参数方案（常驻目标 40%–55%，保留安全 Page Cache）

在专用 4C 16 GiB、**无 Swap** 且明确不与其他重型数据库混部的前提下，使用 [`docker-compose/victorialogs/env.example`](../docker-compose/victorialogs/env.example) 中的“专用主机高性能档位”并结合消费者批处理与 Nginx 优化：

1. **VictoriaLogs（`docker-compose/victorialogs/`）**：
   - 资源限制：`cpus: 3.0`、`mem_limit: 12g`、`memswap_limit: 12g`。
   - Go GC 与内部缓存对齐：`GOGC=off` + `GOMEMLIMIT=5GiB`，配 `--memory.allowedPercent=40`（约 `4.8 GiB` 应用内部缓存预算，留足其余物理内存给内核 Page Cache）。
   - 查询并发与块缓存：
     - `--search.maxConcurrentRequests=8`
     - `--defaultParallelReaders=4`（匹配 4 核主机高速检索并行度）
     - `--inmemoryDataFlushInterval=15s`（减少小内存段频刷）
     - `--blockcache.missesBeforeCaching=1`（首次读取即写入应用块缓存，放大热查询命中）
     - `--internStringCacheExpireDuration=30m`
   - **Compose v1 兼容开关**：若宿主机仍运行旧版 `docker-compose 1.29.2`，重建时必须带 `--compatibility`（`docker-compose --compatibility -f docker-compose.yaml up -d`），否则容器内 `mem_limit`/`memswap_limit`/`cpus` 约束会被旧解析器忽略或错位。重建后必须 `docker inspect victorialogs` 核对 `HostConfig.Memory == HostConfig.MemorySwap` 与 `NanoCpus == 3000000000`。
2. **AutoMQ Vector 消费者批处理与队列调优（专用主机 vs 仓库共享模板）**：
   - **合批减少 HTTP/JSON 开销**：将 `sinks.victorialogs.batch` 设为 `max_bytes: 4194304`、`max_events: 5000`、`timeout_secs: 3`（同步已落地 [`vector-vvg-consumer.yaml`](../docker-compose/automq/config/vector-vvg-consumer.yaml)）。
   - **内存充裕专机的队列扩展（与共享模板区分）**：在专用高配机且已确认单事件体积远小于 1 MiB 峰值窗口时，可将消费容器 `queued.max.messages.kbytes` 由保守值 `4096` 适度上调至 `65536`、`buffer.max_events` 由 `64` 上调至 `20000`，以吸收突增波峰；但**仓库通用模板与自动化门禁仍维持 `4096` / `64 / 16` 安全边界**（见 [Vector 内存与恢复手册](./vector-memory-and-recovery-runbook.md) 及 `scripts/tests/test_automq_reliability.py`），切勿在共享紧缺宿主上盲目放大高危大事件队列。
   - 任何修改 Vector 配置后，启动前必须通过 `docker run --rm ... timberio/vector:0.64.0-alpine validate --no-environment` 验证。
3. **Nginx 全局 HTTP 代理调优（`conf.d/00-performance.conf`）**：
   在全局 `conf.d/00-performance.conf` 开启通用压缩、文件句柄缓存和代理缓冲默认值：
   ```nginx
   gzip on;
   gzip_comp_level 5;
   gzip_min_length 1k;
   gzip_vary on;
   gzip_proxied any;
   gzip_types text/plain text/css application/json application/javascript text/xml application/xml application/xml+rss text/javascript image/svg+xml;

   open_file_cache max=4096 inactive=60s;
   open_file_cache_valid 30s;
   open_file_cache_min_uses 2;
   open_file_cache_errors on;

   proxy_buffer_size 16k;
   proxy_buffers 16 32k;
   ```
   > **关键避坑**：全局 `conf.d` 中**不要设置** `proxy_busy_buffers_size`，也不要重复声明已在站点 `.conf` 内定义的 `ssl_session_cache`。若个别站点覆写了更大的 `proxy_buffers`（如 `4 256k`），全局继承的较小 `proxy_busy_buffers_size` 会与局部 `proxy_buffers` 冲突，直接导致 `nginx -t` 报错退出。每次落盘新片段必须执行先测试、失败自动删除回退再 reload。

### 3.3 实测验证结果

优化落地并在完整观察窗口复测：

- 宿主机 `load average: 0.29, 0.22, 0.22`，`Swap: 0B`，OS `Cached` 稳定保持在 `~12.4 GiB`（约 `12430296 kB`）以保障热块读取；
- VictoriaLogs Go 堆从原先长期锁死的 `~236 MiB` 平滑预热增长至 `~870 MiB`（向 `5 GiB` `GOMEMLIMIT` 弹性利用，使常驻与缓冲协同落在健康区间），`go_gc_cpu_seconds_total` 与 `go_gc_pauses_seconds_bucket` 保持 `0`；
- 5 分钟窗口实时 LogsQL 统计查询验证通过，慢查询计数器 `vl_slow_queries_total=0`，全组消费与 Nginx 容器稳定运行无重启。

---

## 4. 仓库校验清单

修改或复用本手册涉及的配置时，统一在提交 PR 前执行以下检查：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/tests -v
python3 scripts/render-automq-example-manifests.py --check
node scripts/render-automq-nightingale-dashboard.mjs --check
bash scripts/validate-configs.sh --static
bash scripts/validate-configs.sh --runtime
git diff --check
```

相关深入文档：

- [共享宿主机负载管理手册](./shared-host-load-runbook.md)
- [ELK 退役与专用主机容量手册](./elk-retirement-and-victorialogs-capacity-runbook.md)
- [Vector 内存与恢复手册](./vector-memory-and-recovery-runbook.md)
- [Vector -> ClickHouse -> Grafana 运行手册](./vector-clickhouse-gateway-runbook.md)
