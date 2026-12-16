# PHP 主机日志部署前检查与分段验收

适用于主机 Vector → AutoMQ → VictoriaLogs。先盘点实际写入者，再对候选配置做只读检查。日志量突然下降时，先查同一实例、同一文件的写入位置，不要因为进程健康或另一个副本仍在写就排除漏采。

## 1. 先找出应该采哪些文件

从 PHP、队列进程、定时任务和共享卷反查真实目录。跨至少一周枚举普通请求、支付、微信、回调、CLI、短信、消息队列和低频定时任务，补看跨月、重启及高峰轮转。记录文件的相对路径、扩展名、写入者、最后写入、轮转名称和保留时长。共享 NFS 文件只指定一个采集者。单独核对未启用站点、备份、预发布目录和非日志文件。不要直接挂整个 runtime。

手工检查样本只在目标机进行。确定首行是否固定分隔符、第二行是否有时间、数组是否缩进、XML 是否单独输出、单引号是否是 CLI 续行、每段最大行长及写入间隔。对部署候选与线上实际 Compose 挂载、配置、state、资源上限和镜像做差异比较。保留专用 Nginx 解析和已有额外来源。

## 2. 选择分段规则和指纹

[示例清单](../docker-compose/vector/host-automq/php.inventory.example.yaml)演示同一服务下的独立文件来源。源 ID 决定 checkpoint，业务标签和 Kafka 分区键仍经父来源的 identify 设置。旧清单不声明新字段时延续原行为。

| 样本特征 | 推荐配置 | 必查问题 |
| --- | --- | --- |
| 同一分隔线后才出现请求头 | 独立组，timestamp，lines 为 2 | 比较前两行是否仍重复。只写一行的文件不能用两行指纹 |
| 日期 CLI、队列 | 独立组，timestamp，首行唯一时 lines 为 1 | 引号、SQL 和异常行保留在时间头下。若不同命令共用首行，进一步分组或保留旧指纹 |
| 以时间开头的微信支付请求 | 独立 timestamp 组 | 请求内 XML、顶格数组和 JSON 都属于同一请求 |
| 独立微信支付数组及 XML、学习卡和队列回调 | 父来源 php_profile 为 mixed | 独立顶格数组及 XML 各算一段，不能用段数代替订单数。缩进嵌套数组保持原段 |
| Web 扫描独占一行的 Array 和日期 SQL | 独立清单来源，php_profile 为 scan | 下一行左括号及缩进字段不能拆散 |
| 没有稳定边界的单行 JSON、导出或自定义格式 | 按格式另设来源并实测 | 不把不同请求强行合并。先验证正文在消费端 _msg 中可检索 |

php_groups 每项写唯一 id、include、profile 和 lines，均为 checksum 来源。父来源自动排除子组路径。子组之间要互斥，示例区分数字日期、带数字前缀的轮转名和带业务后缀的 CLI。每个子组的 glob 必须位于明确挂载下。与旧 checksum_include 同时使用时需先将已有子来源按原 ID 纳入分组，核对原指纹和位点。禁止使用初次迁移 --initial-tail。自定义 header 与分段模板不能混用。

timestamp 只在完整日期时间头开启新段。mixed 还识别顶格数组、XML、带内容的引号开头和带级别与模块前缀的数组。scan 只增加独占一行的 Array。整行分隔线结束段落，纯分隔符和空行按原规则过滤。默认空闲 3 秒结束，不能重建跨更长间隔的输出。未解析出可靠业务时间的事件保留采集时间，核对时单列 time_source。单物理行上限 16 MiB，编码正文超过 1,500,000 字节会触发既有截断保护，必须监控 truncated。

## 3. 在目标机检查候选配置

先复制示例到私有目录并改为真实清单。以下命令从仓库根目录执行，使用 Linux、Python 3 和项目固定的 PyYAML 依赖。候选输出必须与运行目录分开。日志路径与挂载内路径保持一致。

~~~bash
umask 077
candidate=$(mktemp -d)
python3 scripts/render-host-log-collector.py /private/inventory.yaml "$candidate"
python3 scripts/preflight-php-logs.py "$candidate/vector.yaml" \
  --root /data/example/runtime/log --state-dir /data/vector/state
~~~

首次部署没有旧状态时省略 --state-dir。多个确认的 PHP 日志根目录重复传 --root。工具按目录独立发现 .log、.jsonl、.ndjson，检查样本的匹配次数。仅对 checksum 来源读取最多两行，每行最多 64 KiB。不打印正文或指纹。报告含本机路径，只在私有位置保存。退出码 0 表示本次检查未发现问题，1 表示存在风险，2 表示检查未完成。

| 报告 | 处理 |
| --- | --- |
| uncovered、overlap、no_covered_files | 查挂载和 glob，补根目录直属及深层文件，核实谁负责每个文件 |
| separator_only、same_prefix | 查同组首行或前两行，按业务拆分，无法区分时不切换 |
| short_or_oversized_prefix | 查是否缺少换行、行数不够或超过探测预算。检查样本后再决定 |
| position_beyond_eof | 核对设备号、inode、轮转代次和旧位置，确认哪些字节已经入库 |
| symlink、non_regular、rotated_during_scan | 确认真实路径及文件性质，轮转稳定后复查 |

检查只涵盖指定根目录、给定扩展名和当时存在的文件。使用常见的星号、问号、字符类及独立路径段 **，不替代 Vector 的实际 glob 匹配。没有匹配样本的子组需要人工构造测试。相同前缀检查比较原始字节，不生成 Vector checkpoint。位点检查只识别同名来源目录中的 dev_inode 记录，旧记录也可能已失效。还要对运行配置执行一次检查，特别是准备删除或更名的来源。使用[轮转恢复手册](host-log-rotation-recovery.md)检查活跃句柄，跨机器重复采集需单独核对。

## 4. 隔离回放、迁移、性能验收

1. 用同版本镜像、隔离状态、只读样本及本地输出测试请求、引号续行、嵌套数组、独立 XML 和超长堆栈。用同一 inode 写入首行相同、第二行不同的更短请求，确认从第一段读起。再重启，确认没有重读。仓库合成回归命令如下。

~~~bash
python3 -m unittest discover -s scripts/tests -p 'test_host*.py' -v
python3 scripts/test-host-log-runtime.py
~~~

2. 配置生成器不迁移位点。先备份配置和校验和，逐台优雅停止采集器，保存最终 checkpoint 与缓冲。用目标镜像在隔离状态计算指纹，逐个核对文件、首行、设备、inode 和已确认字节。文件集合变化要重新计算。不能唯一映射时恢复现场原配置与匹配状态，不得清空 state 或全部跳到 EOF。只对证实未入库的片段按[补采手册](host-log-history-backfill-runbook.md)回放。
3. glob_minimum_cooldown_ms 控制新文件发现频率。历史文件多时反复取指纹可能带来大量物理读。先按来源测 CPU、物理读取、内存和积压，再调发现间隔与 max_read_bytes。示例参数只用于起步。发现间隔加调度及追赶时间必须小于源文件最短可读时长，还要满足告警时效。不要以提前删除文件、减少单行上限或丢弃事件来降低负载。
4. 在固定时区和左闭右开窗口内按实例、原路径、轮转代次和时间来源对照。日期日志按头计，支付数组和 XML 分别计，核对 XML 起止标签、空正文、引号碎片、同段多个时间头、偏移重复和截断。若源与后端计数不同，先区分格式过滤、旧规则拆段、重试和真实遗漏。启动后至少观察 15 分钟，覆盖下一次轮转，检查写入时效、缓冲、分区进度、错误、OOM 和重启。

~~~logsql
_time:15m project:="example" service:="php_portal" | stats by(instance,file,time_source) count() rows, count_uniq(_time,source_offset) positions, count() if(truncated:="true") cuts, max(_time) last
~~~

时间与偏移只辅助识别重复，不能证明所有历史正文完整。出现异常时保留原文件和已入库记录，单独核对后再决定补采范围。
