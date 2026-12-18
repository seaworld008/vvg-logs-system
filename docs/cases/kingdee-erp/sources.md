# 社区面板来源对照

[返回案例](README.md)

编号用于追溯设计来源。实际取数、时间窗口和单位以本仓库面板查询为准。

| 本例面板 | Grafana Labs 社区模板 | 原面板 |
| --- | --- | --- |
| 12 · 用户连接数 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 64 · USER CONNECTIONS |
| 15 · 等待内存授权 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 55 · Memory Grant Pending |
| 16 · 页预期寿命 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 56 · PLE |
| 17 · 死锁 · 近 5 分钟 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 29 · SQL DEADLOCKS / sec |
| 134 · 实例活动 · 批请求与编译 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 70 · SQL Server Activity |
| 135 · 数据库活动 · 事务与写入 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 71 · Databases Activity |
| 59 · 登录与连接重置 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 35 · LOGINS-LOGOUTS |
| 136 · 每百次批请求的编译和页拆分 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 75 · Ratios |
| 28 · 最长事务时间 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 38 · LONGEST TRANSACT RUN |
| 34 · 锁请求速率 · 前 5 类 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 74 · Lock Requests |
| 32 · 锁等待总时长 · 近 5 分钟 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 94 · Lock Wait Time |
| 137 · 锁超时次数 · 近 5 分钟 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 96 · Lock Timeouts |
| 138 · 缓冲池页活动 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 72 · Buffer Cache - Disk |
| 139 · 活动临时表 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 37 · ACTIVE TEMP TABLES |
| 140 · tempdb 可用空间 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 39 · tempDB FREE SPACE |
| 141 · SQL 目标内存 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 52 · SQL Target Memory |
| 142 · 连接内存 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 65 · SQL Connection Memory |
| 143 · 缓冲池命中率 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 50 · Buffer Cache Hit Ratio |
| 144 · 空闲页停滞 / 秒 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 51 · Free List Stalls/sec |
| 145 · 内存分配 · 缓存与锁 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 73 · Memory Manager |
| 146 · 事务日志容量 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 78 · Database \| Log Size |
| 66 · 事务日志使用率 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 92 · Database \| Log Used |
| 67 · 事务日志刷盘速率 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 91 · Log \| Bytes |
| 147 · 日志池活动 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 90 · Log \| Pool Activities |
| 148 · 批量复制 · 行 / 秒 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 77 · Database \| Bulk Copy Rows/s |
| 84 · 运行中的应用池 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 4 · Running |
| 85 · 工作进程 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 8 · Current Worker Processes |
| 150 · 应用池状态 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 27 · Current application pool state |
| 95 · 应用池回收 · 近 5 分钟 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 62 · Total Application Pool Recycles |
| 96 · 工作进程异常 · 近 5 分钟 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 63 · Total Worker Process Failures |
| 151 · 站点错误 · 近 5 分钟 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 42 · Not Found Errors total |
| 152 · 连接尝试与登录尝试 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 23 · Total Connection Attempts All Instances |
| 153 · 文件缓存 · 查询与命中 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 47 · File cache hits total |
| 154 · IIS 缓存占用 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 52 · File cache memory bytes |
| 155 · URI 缓存活动 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 61 · uri cache |
| 156 · 应用池运行时间 | [#26088](https://grafana.com/grafana/dashboards/26088/) | 28 · Current Application Pool Uptime |
| 157 · 开机时长 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 33 · Start-up time |
| 99 · 逻辑处理器 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 35 · Number of CPU cores |
| 100 · CPU 使用率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 19 · CPU Utilization |
| 101 · 物理内存 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 37 · Total Memory |
| 103 · 最高磁盘使用率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 23 · Utilization by sector |
| 104 · 处理器使用率 · 分核心 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 25 · CPU Utilization |
| 158 · CPU 时间分布 | [#14694](https://grafana.com/grafana/dashboards/14694/) | 4 · CPU Load |
| 105 · 物理内存与系统提交量 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 14 · Memory Details |
| 159 · 内存使用率与提交率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 21 · Memory Utilization |
| 161 · 系统进程数 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 27 · Number of processes |
| 162 · 系统线程数 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 12 · system_threads |
| 163 · 异常调度速率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 13 · System exception dispatches |
| 107 · 磁盘使用率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 23 · Utilization by sector |
| 108 · 各卷可用空间 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 15 · Remaining Disk Space |
| 164 · 磁盘吞吐量 · 按卷 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 8 · Disk Read/Write |
| 165 · 磁盘 IOPS · 按卷 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 9 · Disk IO |
| 167 · 网卡吞吐量 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 11 · Network Details |
| 168 · 网卡带宽使用率 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 29 · Network Utilization |
| 169 · 网络丢弃与错误 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 10 · Network discarded/error packets |
| 172 · 受监控服务状态分布 | [#24390](https://grafana.com/grafana/dashboards/24390/) | 7 · Service Status |
| 176 · SQL Server 子采集器 · 运行轨迹 | [#25883](https://grafana.com/grafana/dashboards/25883/) | 28 · MSSQL COLLECTOR HEALTH |
