# 服务缺失与采集覆盖排查

[仓库技能](../.agents/skills/vvg-service-coverage/SKILL.md)提供检查顺序。先区分服务发现与数据投递，再判断需要修复的位置。

| 现象 | 优先证据 | 处置 |
| --- | --- | --- |
| 同事的服务选项不一致 | 实际项目、命名空间、浏览器页面加载时间、Grafana 变量请求 | 使用[变量目录](../docker-compose/grafana/service-catalog/README.md)，检查短时间窗、缓存和结果上限 |
| 采集容器仍在运行，多个来源一起停止 | 文件描述符占用、位点写入和 HTTP 错误 | 同时检查软硬上限、源文件总量、未关闭的历史句柄及网络连接 |
| 新部署停止写入旧日志目录 | 应用进程打开的文件、应用与 Vector 两边的实际挂载 | 增加新目录的只读挂载和明确的采集路径，保存旧进度，检查新旧目录有没有指向同一文件 |
| 日志目录已启用，但看不到某个低频实例 | 源文件最后写入、标准输出、保留期、业务过滤规则 | 区分没有产生日志、已过保留期、过滤、投递失败和下拉缺失 |
| 恢复后旧日期逐步增加 | 按文件的时间、位置、确认发送、缓冲事件量和后端记录数 | 不要反复重启。先复核最新与最旧积压，再按闭合窗口检查缺少或重复 |

## 文件描述符和重建

在目标机验证实际进程。以下只读取状态。结果含路径，保留在现场。

~~~bash
pid=$(docker inspect -f '{{.State.Pid}}' "$COLLECTOR")
grep 'Max open files' "/proc/$pid/limits"
ls -1 "/proc/$pid/fd" | wc -l
python3 scripts/audit-host-file-offsets.py "$pid" "$LOG_ROOT" --seconds 15
~~~

工具在占用达到软上限的 90% 时报告 fd_pressure。没有稳定的可比句柄时返回 2，需要继续核实路径。文件数量、轮转期间新旧文件、缓冲和网络连接都占用描述符。触顶会阻断新文件发现、checkpoint 保存和 HTTP 重试，容器仍可能显示运行中。仅提高当前进程软限制只能临时恢复；变更前确认硬上限、主机余量及归属。主机模板提供 nofile 65536 的软硬基线，按规模评估，避免调低现有更高限制。持久化后只重建获批的采集端，在新 PID 上重复核验。保留原镜像、位点和缓冲，单文件 bind mount 原子替换后必须验证实际容器内配置。

## 验收参考

使用同一环境与时间范围。生产与测试的项目名、保留期和部署路由可以不同。示例使用虚构项目。

~~~logsql
_time:24h {cluster="example"} | stats by(namespace,container,pod) count() rows, max(_time) last
~~~

~~~logsql
_time:1h {cluster="example"} | stats by(instance,container,file,time_source) count() rows, count_uniq(_time,source_offset) positions, count() if(truncated:="true") cuts
~~~

Kubernetes 逐个运行中的业务容器核对近期输出，记录实际过滤条件，服务重启后注意 Pod 名和前一容器日志。主机按实际文件与部署清单对照，特别检查应用更新后有写入但采集端未挂载的目录。

直写环境确认 Vector 的发送、拒收、错误增量和磁盘缓冲，确认 VictoriaLogs 可搜到原时间和非空正文。使用 Kafka 时另核实确认发送、消费位点和分区积压。活动缓冲段保留在磁盘上时，目录字节数不一定归零。以未读字节、在途事件、时间延迟和同窗入库为准。

对没有业务时间的片段按文件和原始偏移复核；按采集时间计算唯一值可能掩盖重发。跨文件和轮转代次不能只凭偏移去重。低频服务缺少新样本时注明未验证范围，不向支付等业务接口主动制造测试交易。
