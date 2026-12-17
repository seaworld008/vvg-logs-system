# 夜莺单机部署与维护

适用于 **全新、单机、独立卷** 的夜莺监控环境。默认入口为 `http://127.0.0.1:17000`。四个服务共用一台宿主机，维护期间会有短暂中断。已有实例从下文「维护与回滚」开始，禁止在旧库上运行初始化。

| Agent 任务 | 入口 | 通过条件 |
| --- | --- | --- |
| 静态检查 | [docker-compose.yml](docker-compose.yml) · [env.example](env.example) | `docker compose --env-file env.example config -q` 成功 |
| 新建 | [init.py](init.py) · [config.toml.in](config.toml.in) | 固定 SQL 摘要、独立随机口令、四服务健康 |
| 隔离验收 | [verify.py](verify.py) | 匿名读写均被拒，登录后读回本次合成样本 |
| 采集与远写监控 | [大屏和规则](monitoring/README.md) | 独立安装和验证，Compose 不自动导入 |
| 维护 | 下文「维护与回滚」 | 原有指标可查，新增样本可见，告警触发和恢复正常 |

## 版本和官方依据

| 组件 | 实验镜像 | 依据和差异 |
| --- | --- | --- |
| Nightingale 9.4.0 | `flashcatcloud/nightingale:9.4.0` | [发布说明](https://github.com/ccfos/nightingale/releases/tag/v9.4.0) · [配置](https://github.com/ccfos/nightingale/blob/v9.4.0/etc/config.toml) · [官方组合](https://github.com/ccfos/nightingale/tree/v9.4.0/docker/compose-bridge)。显式执行 `/app/n9e`，切换到 MySQL、独立 Redis 和外部时序库。 |
| MySQL 8.4.13.1 LTS | `mysql:8.4.13.1` | [官方镜像标签](https://github.com/docker-library/official-images/blob/master/library/mysql) · [8.4 系列发行说明](https://dev.mysql.com/doc/relnotes/mysql/8.4/en/news-8-4-13.html)。镜像标签为四段，服务端版本为 `8.4.13`，另核对镜像摘要。 |
| Redis 8.12.2 Alpine | `redis:8.12.2-alpine` | [发行说明](https://github.com/redis/redis/releases/tag/8.12.2) · [官方镜像标签](https://github.com/docker-library/official-images/blob/master/library/redis)。使用密码和 AOF。 |
| VictoriaMetrics v1.158.0 | `victoriametrics/victoria-metrics:v1.158.0` | [发行说明](https://github.com/VictoriaMetrics/VictoriaMetrics/releases/tag/v1.158.0) · [单机读写与认证](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)。示例保留 30 天，按磁盘和写入量复核。 |

**数据流**　采集端使用 `collector` 的 Basic Auth 向夜莺 `/prometheus/v1/write` 或 `/opentsdb/put` 发送指标。夜莺 Pushgw 将样本远写到 `http://victoriametrics:8428/api/v1/write`。独立的 Prometheus 类型数据源使用根地址 `http://victoriametrics:8428` 查询。写入配置和查询配置都需要认证。内置 TSDB 关闭，勿把 VictoriaLogs 的地址填入此处。

## 部署准备

使用 Linux、rootful Docker、Compose v2（含 `--wait`）、Python 3 和 Bash。在本目录执行命令。WSL 用 Linux 文件系统存放凭据，勿放在 Windows 挂载盘。先确认 Docker context 指向隔离主机。示例按 Linux amd64、未启用用户命名空间重映射的环境设计。

1. 在受控联网环境按表中精确标签取得镜像，核对来源、目标架构和平台 manifest 摘要。同步到受控私库，复核目标平台与镜像内容。分别把四个 `*_IMAGE` 改为私库的 `仓库/镜像:精确版本@sha256:目标摘要`，预先拉取到目标机。索引摘要、平台摘要与本地镜像 ID 分别记录，禁止互相替代。实验可用本地已缓存的表中镜像。
2. 每个环境使用独立的 Compose 项目名、回环端口和凭据目录。检查同名容器、卷及网络的归属。已有资源时停止新建流程。项目名决定命名卷前缀，日后维护保持不变。
3. 只在准备阶段获取 [v9.4.0 原始 SQL](https://github.com/ccfos/nightingale/blob/v9.4.0/docker/initsql/a-n9e.sql)，以原始字节传递给初始化脚本。离线部署可从受控介质重定向标准输入。正式启动使用 `pull_policy: never`，不下载镜像或初始化文件。夜莺自身会[查询上游版本](https://github.com/ccfos/nightingale/blob/v9.4.0/pkg/version/version.go)，受限环境在出口控制，查询失败不影响本地镜像选择。

```bash
set -euo pipefail
umask 077
test ! -e .env
cp env.example .env
# 按上述要求编辑 .env，下面的变量须与该文件一致，且由本机管理员控制。
export COMPOSE_PROJECT_NAME=vvg-n9e-lab
export N9E_SECRET_DIR=/etc/vvg-nightingale/secrets
export N9E_HTTP_PORT=17000
docker compose config -q
docker compose config --images
docker compose ps -a
docker volume ls --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME"
```

确认项目为空，四个镜像均已预载，端口空闲，凭据目录尚不存在。所有命令在同一 Bash 会话执行。后续维护将本次项目名作为 `COMPOSE_PROJECT_NAME` 保存在本机 `.env`，避免从其他目录误启空环境。下面的 `sudo` 用于本地文件属主和权限，已经是 root 时省略。

```bash
curl -fsSL https://raw.githubusercontent.com/ccfos/nightingale/v9.4.0/docker/initsql/a-n9e.sql \
  | sudo python3 init.py "$N9E_SECRET_DIR"
sudo stat -c '%a %u %n' "$N9E_SECRET_DIR"
sudo find "$N9E_SECRET_DIR" -type f -printf '%m %U %f\n'
docker compose up -d --pull never --wait --wait-timeout 180
docker compose ps
sudo python3 verify.py "$N9E_SECRET_DIR" "$N9E_HTTP_PORT"
```

### 首次初始化与凭据

- SQL 的 SHA-256 固定为 `d97e11a839b75fa6ace7648ab8679bb5fc005e0a60bf505fc1627ed7253bc52c`。校验失败先检查版本、下载内容和换行。脚本拒绝覆盖已有目录。禁止整目录导入上游 SQL，尤其不要执行另行创建高权限账号的 `c-init.sql`。
- [MySQL 官方入口](https://hub.docker.com/_/mysql)只在空数据目录创建 `n9e_v6` 和库级用户 `n9e`，数据库 root 仅限 localhost。脚本去掉重复建库语句，在落盘前替换管理员种子并追加数据源（ID 1、标识 `vvg-vm`、引擎 `default`）。[夜莺 InitRoot](https://github.com/ccfos/nightingale/blob/v9.4.0/models/user.go) 对小于 32 字符的初始密码加盐，所以生成 30 位随机十六进制初始密码。首次启动可能显示上游固定登录提示，以生成的 `admin` 文件为准。
- 目录须为 root 所有、`0700`，文件均为 `0600`。MySQL 和 Redis 在这组镜像中均使用 UID 999 读取各自文件。其余文件由 root 持有。文件型 [Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/) 和只读挂载依赖宿主机权限。换镜像或使用 UID 映射时先核验读取权限，禁止放宽为全局可读。
- `mysql-root`、`mysql-app`、`redis.conf`、`vm-password`、`collector` 分别用于数据库管理、应用连接、缓存、时序库和采集端。`config.toml`、`init.sql` 及数据库备份也含敏感内容。单独加密保管，禁止打印到 CI、提交、截图或粘贴到工单。验收后通过安全渠道取得 `admin`，登录夜莺 root 并立即改密，将初始密码文件撤出日常使用。改文件不会修改已有库中的口令。
- 如首次初始化中断，检查 MySQL 是否已生成数据目录、最后一张基础表 `source_token` 和数据源是否存在。保留失败卷排查。仅全新实验允许换用另一组空卷和新凭据从头初始化。不得将种子 SQL 重放到已有库。

## 隔离与验收

仅夜莺发布回环端口。MySQL、Redis、VictoriaMetrics 仅接入项目内部网络，均无宿主机端口。夜莺另接独立入口网络，禁用匿名查询、匿名告警详情、调试、内置指标端点和 Ibex。回环地址仍可被本机进程访问。远程运维使用受控隧道。若接入外部采集和通知，先配置 TLS、来源限制、路径白名单及出站策略，校正站点 URL，分开管理界面与写入入口。勿将整个服务直接转发到公网。VM 的单组 Basic Auth 同时用于读写，不提供读写分权。

`verify.py` 仅用于空环境初验，需初始管理员文件。它检查 `/ping`、未认证查询和写入的 401，再登录、发送随机值的 `vvg_n9e_probe`，通过夜莺数据源代理轮询近十分钟的最后一个值，最后退出登录。样本按保留期过期。健康检查通过仍须完成这一步。

```bash
docker compose exec -T nightingale /app/n9e -version
docker compose exec -T mysql mysqld --version
docker compose exec -T redis redis-server --version
docker compose exec -T victoriametrics /victoria-metrics-prod -version
docker compose exec -T redis redis-cli ping       # 预期 NOAUTH
docker compose exec -T redis sh -c \
  'wget -SO /dev/null http://victoriametrics:8428/api/v1/query 2>&1 | grep "401 Unauthorized"'
```

- 复建演练仅限隔离环境。在改密前执行 `docker compose down`（保留卷），再按原项目名启动。先查原样本，再运行初验。检查 MySQL 用户、数据源和 Redis 测试键仍在。清理时只移除经确认的临时项目及其专属卷和凭据，不执行全局清理。
- 已有环境通过页面检查数据源、历史指标、最新时间戳、规则评估和告警引擎心跳。使用隔离接收端验证一条合成告警及其恢复。避免测试副本对外通知。采集器、通知渠道、业务规则和持续缓冲需另行配置。
- Docker 守护进程冷启动时，容器可能并行恢复。夜莺启动命令先等 MySQL 握手数据并检查 Redis 和 VM 端口，最多重试 90 次，再交给应用连接。TCP 通只能说明端口开始监听，仍需核对依赖健康和重启次数。
- 无数据时先分段检查采集认证与接收计数、Pushgw 远写错误、VM 写入量与磁盘、数据源认证及查询时间窗。端口不通时同时核对 `docker compose ps` 和宿主机 `/ping`，仅连接内部网络时可能无法发布回环端口。

## 维护与回滚

1. **确认边界。** 只读核对项目标签、实际 Compose、镜像摘要、挂载、用户权限和空间。保存基线与版本清单。持久卷分别为 `mysql-data`（用户、规则、数据源等）、`redis-data`（AOF）和 `vm-data`（时序数据）。本例夜莺容器可替换。已有实例还需盘点自定义脚本、证书、集成及本地文件。
2. **准备恢复点。** 预载新旧镜像。备份部署配置、凭据和业务配置，创建一致性 MySQL 备份、Redis 持久化备份与 [VM 快照及独立备份](https://docs.victoriametrics.com/victoriametrics/vmbackup/)，记录时间和校验和。需要统一恢复点时暂停写入、排空队列并协调停写快照。禁止直接复制正在变化的数据目录。用第二份副本、独立项目和端口演练恢复与升级，阻断真实采集和通知。
3. **缩短中断。** 预先确认采集端本地队列可覆盖停写时长。缺少缓冲时明确可能丢点。一次仅改一个获批服务。仅更新夜莺时先确认依赖健康，再运行 `docker compose up -d --no-deps --pull never --force-recreate --wait nightingale`。单文件挂载原子替换后重建对应容器。后端维护先控制写入，逐个验证后再继续。不要为应用更新重建整套依赖。
4. **验收或回退。** 检查容器健康、重启、OOM、数据库迁移、读写、历史数据、队列追赶及告警恢复。失败即停止后续变更，隔离新写入。确认数据格式和 schema 未变化才可仅切回旧镜像和配置。发生迁移或兼容性不明时，用旧版本匹配的备份恢复到独立卷，配套恢复凭据，验证后切回并核对恢复点后的缺口。保留故障卷，禁止降级程序直接打开已升级的数据目录。
