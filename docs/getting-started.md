# 从测试标记到可检索的第一条日志

[首页](../README.md) · [主机多项目](../docker-compose/vector/host-automq/README.md) · [Kubernetes 四路线](log-pipeline-selection.md) · [可用性设计](cluster-ha.md)

## 本地最小验证

使用 Linux、Docker Engine、Compose v2 和 Python 3。首次执行仓库首页的 `scripts/smoke-direct.py`，确认随机日志能取回相同正文。这个临时测试只需要 Docker 和 Python 标准库。长期部署另外准备持久盘、受控网络、日志目录和凭据。公网服务器不要直接发布 9428、8686、8123、9000 或消息队列端口。

## 在一台隔离主机部署完整链路

以下命令都从仓库根目录执行。修改环境文件后再启动。已有环境保留原来的配置、数据和位点，不重复初始化。

```bash
umask 077
for unit in victorialogs grafana vector; do
  dir="docker-compose/$unit"
  test -f "$dir/.env" || cp "$dir/env.example" "$dir/.env"
done
```

| 文件 | 最少需要修改什么 |
|---|---|
| `docker-compose/victorialogs/.env` | 本机实验可令 `VICTORIALOGS_PORT=127.0.0.1:9428`。确认 `VICTORIALOGS_DATA_DIR`、CPU、内存和保留期，按磁盘预算设置 |
| `docker-compose/grafana/.env` | `GRAFANA_PORT=127.0.0.1:3000`，管理员随机密码，`VICTORIALOGS_URL=http://victorialogs:9428`，插件与数据目录分开 |
| `docker-compose/vector/.env` | `VICTORIALOGS_HOST=victorialogs`、`VICTORIALOGS_PORT=9428`，设置机器标识、只读 Java/NGINX 根目录和独占 `VECTOR_DATA_DIR` |

三个服务需在同一个 Docker 网络。每个服务用自己的 `.env`。不要把浏览器访问地址当作容器之间的地址。分机部署走内网 DNS 和权限网关。

```bash
# 按实际目录创建存储路径。下面只展示默认目录，新 Grafana 数据目录由运行用户持有。
sudo mkdir -p /data/victorialogs/victoria-logs-data /data/vector-docker/vector_data
sudo install -d -o 472 -g 472 /data/grafana/grafana-data
(cd docker-compose/grafana && sudo bash ../../scripts/install-grafana-plugins.sh .env)

for unit in victorialogs grafana vector; do
  (cd "docker-compose/$unit" && docker compose --env-file .env config -q) || exit 1
done
for unit in victorialogs grafana vector; do
  (cd "docker-compose/$unit" && docker compose --env-file .env up -d) || exit 1
done
curl -fsS http://127.0.0.1:9428/health
curl -fsS http://127.0.0.1:3000/api/health
```

## 上线前的六个检查

1. 检查三台容器是否接入预期网络。核对固定镜像、读写权限、插件签名、磁盘和内存上限。服务之间不能使用容器自己的 loopback。
2. 在已授权的测试文件写入唯一标记，按时间、服务和标记查回 `_msg`，确认多行堆栈完整。测试前先核对 `include`、`exclude` 与首次读取位置。
3. 用受控样本检查 Cookie、令牌、URL 和异常分支。测试使用假值，禁止把线上原文和凭据复制到 issue。
4. 测试文件重命名、创建同名新文件、重启后继续追踪。检查新旧标记是否遗漏或重复。Java 头规则、PHP 和 NGINX 日志不能混用同一分段规则。
5. 在 Grafana 检查最近 15 分钟、500 行明细、级别趋势、字段过滤、组合条件与 Reset。服务缺失时分别检查原始日志和目录刷新。
6. 在隔离环境模拟后端短时不可达。记录堆积、剩余盘、恢复速率和最后一条日志时间。切换失败只恢复对应服务配置，保留 checkpoint 和缓冲目录。

## 下一步

- [Kubernetes 集群](../k8s-deployment/README.md)先确认 CRI 类型和所有节点上的日志路径。
- [主机多项目](../docker-compose/vector/host-automq/README.md)按项目选择 Topic，先做清单和文件覆盖检查。
- [访问分析](access-analytics.md)在需要查询结构化字段和长时间汇总时再创建 ClickHouse 表。
- [运行监控](../docker-compose/automq/monitoring/README.md)面向告警和恢复验证，可与日志展示分开部署。
