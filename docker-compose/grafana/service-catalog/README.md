# VVG 服务下拉目录

该组件只为 Grafana 的 namespace、service、pod 变量返回字段值。日志面板和原生 Filters 仍使用原来的 VictoriaLogs 数据源。项目、命名空间及服务逐级筛选。目录包括保留期内的历史实例，短时间窗口内没有日志也能选择，日志明细继续遵循时间选择器。

## 部署

1. 每个环境独立部署，禁止跨租户共用。仅用于当前单租户、可访问相同日志范围的用户。先检查 cluster、namespace、container、pod 是否为流字段，确定项目白名单。新项目需要同步更新 VL_SCOPE。按数据源实际保留期设置 VL_RETENTION_DAYS，未设置时为 180。禁止跨环境复制缓存。快照绑定上游、作用域和保留期，变更任一项需重新等待全量就绪。当前程序仅支持项目选择器为锚定的单一标识，旧集群使用空 cluster 值。
2. 在此目录运行 `go test main.go main_test.go`，在构建机使用 `CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o catalog main.go`。复制到宿主机的独立目录，保持文件可执行。同目录准备 compose.yaml 和 cache 目录，cache 属于 472:472，权限 0700。
3. 私有 .env 指定 GRAFANA_IMAGE（本机已有 Grafana 精确版本及 digest）、GRAFANA_NETWORK、VL_URL 和 VL_SCOPE（例如单引号包裹的 `{cluster=~"^(|example)$"}`）。目录服务使用独立容器入口，只运行编译后的程序。执行 `docker compose -p vvg-catalog config -q` 和 `docker compose -p vvg-catalog up -d --pull never --no-deps catalog`。仅加入受控 Grafana 内网，不发布端口。
4. 核验内网 /health、快照时间和行数。按 datasource.example.json 创建独立变量数据源。验证三个字段的真实请求，使用相同项目和命名空间对比 VictoriaLogs stream_field_values。不要将此数据源用作日志查询或 Explore。
5. 备份 Grafana API 导出、文件定义及校验和。在仓库根目录运行 `node scripts/render-vvg-message-filter.mjs --catalog-dir /private/output`。核对输出的独立模板和大屏，保留环境标题、项目映射、版本和原查询。单独发布大屏 JSON。默认无参数生成器仍为不依赖目录的兼容版，不能直接覆盖已开启该功能的实例。

## 验收和回退

- 已打开旧版的用户需浏览器重新加载一次。随后页面 Refresh、浏览器刷新和切换时间窗口均应重查三级变量。固定起止时间时使用隐藏的 catalog_epoch 更新请求缓存键。Grafana 升级后复核工具栏选择器及请求数量。
- 仅目录服务访问固定上游的 /select/logsql/streams。默认每六小时全量重建保留期内的目录，每次请求按需合并近一天新增项，相邻两秒共享结果。后台重建上限 19 秒，增量上限 1.5 秒。超时保留旧目录，增量失败退避 15 秒。达到 25000 流上限时拒绝替换快照，应检查日志调整范围。关注缓存文件更新时间、容器运行情况和日志，后端暂时不可用时不能保证新增服务即时出现。
- 容器重启读取磁盘快照。初次部署与持久缓存不可用时须先完成冷启动。有真实流量的实例需要验证新旧用户窗口、绝对时间、低频服务、多选和 Pod 联动，检查每次刷新只有三次变量请求和一轮业务面板查询。
- 回退先恢复变更前的 Dashboard 和文件定义，再确认不再有目录请求，最后停用独立数据源和目录容器。保留原数据源、插件和 Grafana 数据卷。


## 补采和不同保留期

- 大范围默认使用增量刷新。历史补采的事件时间可能早于近一天。完成补采后，执行下列命令通知目录立即重建，检查 /health 返回的 snapshot 已推进，再用 Grafana 刷新。信号只发送给当前 Compose 目录中的 catalog。
- 全范围 /select/logsql/streams 实测耗时稳定低于增量超时且负载允许时，可设置 VL_REFRESH_FULL=true。此时每次缓存过期后的请求重建完整列表，能看到历史补采并移除过期服务。先以单并发测时，再检查并发刷新、故障回退和条目完整性。保留期长或数据量大时保持默认增量，避免每次手动刷新都触发大范围查询。
- 任一环境均需验证字段值实际列表。目录仅表示范围内出现过对应流，尚无日志的已部署实例不会自动出现。VVG 直写环境不依赖 AutoMQ。

~~~bash
docker compose -p vvg-catalog kill -s HUP catalog
docker compose -p vvg-catalog logs --tail 5 catalog
~~~

## 本地验证

在仓库根目录执行下列命令。默认生成器保留独立运行能力，--catalog-dir 输出到单独目录，不能把面板模板当作完整大屏导入。

~~~bash
go test -race docker-compose/grafana/service-catalog/main.go docker-compose/grafana/service-catalog/main_test.go
node scripts/test-service-catalog.mjs
~~~
