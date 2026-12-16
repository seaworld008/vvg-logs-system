# VictoriaLogs 双集群故障演练

[生产拓扑与迁移手册](../../../docs/cluster-ha.md) · [容量预算](../../../docs/capacity-planning.md)

在一台隔离的 Linux Docker 主机模拟两个故障域。每侧有两个独立存储卷、一个写入节点和一个查询节点。另有一台独立 A 侧只读探针、一个双写代理和一个查询代理。实验不提供生产入口冗余、证书或多机房隔离。仅使用合成事件，端口随机分配到 IPv4 loopback，切勿把匿名读配置复制到生产。

## 一条命令演练

从仓库根目录执行。需要 Docker Compose v2、Python 3 和空闲内存。首次只拉取 Compose 锁定的三个镜像。

```bash
docker compose -f docker-compose/victorialogs/cluster-lab/compose.yaml pull
python3 scripts/test-victorialogs-ha.py
```

脚本用随机 Compose 项目名创建临时卷。正常退出或断言失败时只清理本次实验的容器和卷。不要把现有数据盘挂进实验。被强制中断时，通过 `docker compose ls` 识别此次 `vvgtest…` 项目，确认归属后再清理。

| 注入动作 | 必须成立的断言 |
|---|---|
| 写入唯一 before 事件 | A、B 和代理各查到一次 |
| 停掉 A 的一个存储 | 直接严格查询 A 返回 502，代理仍读出完整记录 |
| 停掉 A 的读写入口，继续写 during | B 上能查到 before 和 during |
| 恢复 A 的存储和写入节点 | 独立 canary 先读到两条，再启动正式查询节点 |
| 写入 after | 两侧和读代理各得到相同三条记录，无缺口、无重复 |

失败时查看脚本最后的容器日志和阶段名。该测试覆盖短时中断及排空，未模拟整区网络分区、磁盘永久损坏、队列溢出或生产峰值。`compose.yaml` 的副本数和资源上限仅供实验。
