# Grafana x VictoriaLogs 生产日志检索大屏配置与导入指南

本文档说明如何复用、导入、验证和维护仓库中的 `VVG 生产日志检索大屏`。目标是让研发、运维和后续 AI agent 在不了解本次现场上下文的情况下，也能安全地完成部署与修改。

## 1. 适用范围

- Grafana `13.3.2`。
- VictoriaLogs Grafana 数据源插件 `0.35.0`（需 VictoriaLogs `v1.54.0+`；当前配合 `v1.55.0`）。
- Business Text 面板插件 `6.3.0`。
- 数据源类型 `victoriametrics-logs-datasource`。
- 默认数据源 UID `victorialogs-ds`。
- Kubernetes/CCE 容器日志，日志字段满足本文的数据契约。

Dashboard 源文件：

```text
docker-compose/grafana/dashboards/vvg-log-search.json
```

## 2. 设计目标

该大屏不是容量监控或业务 KPI 大屏，而是面向研发现场排障的日志检索工作台：

1. 新打开时直接查询最近 15 分钟、`jwxt-prod` 命名空间。
2. 不需要编辑 LogsQL，即可选择命名空间、微服务、Pod 和级别，并提供一键「排除 Debug / 仅看 Error/Warn / 全部级别」快捷按钮；点击趋势图底部图例级别也会与顶部 `级别` 变量双向联动。
3. 可以在顶部输入关键词快速词匹配，也可以在下方多条件面板动态组合「包含（模糊）/ 精确词（快）/ 不包含（模糊）/ 排除词（快）」，输入框支持按 `Enter` 直接应用。
4. 多条件编辑期间不查询，只有按 `Enter` 或点击“应用过滤”才统一刷新；常用工具栏压缩至单行（`h: 4`）为日志正文留出最大首屏阅读高度。
5. 日志概览和趋势合并为一行，左侧趋势图、右侧双统计，可整体折叠；新增默认折叠的 `报错服务 Top 10` 排行行，展开才查询，平时零负载。
6. 顶部提供 `在 Explore 中深度分析` 快捷链接；数据源配置 `derivedFields` 自动提取日志正文中的 SkyWalking `[TID:...]` 并一键跳转 Explore 串联全链路。
7. 自动刷新默认关闭，且可选刷新间隔最低从 `30s` 起步（移除 `5s` / `10s` 高压档位）。
8. 所有级别颜色固定与 Grafana Explore 一致，不随序列顺序变化。
9. JSON 与 Render 脚本是配置源，支持 Git 审计、回滚和自动校验。

## 3. 日志数据契约

### 3.1 必需字段

| 字段 | 用途 | 建议类型 | 是否建议设为流字段 |
| --- | --- | --- | --- |
| `namespace` | Kubernetes 命名空间筛选 | string | 是 |
| `container` | 微服务名称筛选 | string | 是 |
| `pod` | Pod 实例筛选 | string | 是 |
| `level` | 日志级别筛选和趋势分组 | string | 是 |
| `message` | 原始日志内容和模糊搜索 | string | 否 |

当前生产环境还包含 `job` 流字段，但大屏不依赖它。

### 3.2 可选字段

| 字段 | 用途 | 约束 |
| --- | --- | --- |
| `cluster` | 多集群选择 | 必须是稳定的逻辑集群标识，不能使用节点名、Pod IP 或 ELB VIP 代替 |

既有 CCE 日志没有 `cluster` 字段，新 Compose 项目日志写入稳定的 `cluster` 标签。
大屏“集群或项目”用固定、可审计的名称与正则映射兼容旧数据：`生产 CCE` 对应 `^$`，
`网大APP` 对应 `^wangda-app$`，`老教务系统php` 对应 `^legacy-php$`。
所有变量查询和四个面板均先执行 `cluster:~$cluster`，通过 datasource 的正常变量
引用转义，不使用 raw 项目插值。服务、Pod/主机、级别随项目联动；原 CCE 默认 namespace
仍为 `jwxt-prod`。项目中 `namespace` 表示 `java/php/text` 类型，选择 All 可跨类型检索。
旧链接若携带 `var-cluster=生产 CCE`，需改选一次“生产 CCE”或使用不带旧变量的链接。

### 3.3 检查实际流字段

在 VictoriaLogs 主机执行只读查询：

```bash
curl -fsS http://127.0.0.1:9428/select/logsql/stream_field_names \
  -d 'query=*' \
  -d 'start=24h' \
  -d 'end=now'

curl -fsS http://127.0.0.1:9428/select/logsql/stream_field_values \
  -d 'query=*' \
  -d 'start=24h' \
  -d 'end=now' \
  -d 'field=namespace'
```

不要仅根据字段名称猜测集群、节点、VIP 或 Pod 的含义。

## 4. 大屏结构

### 4.1 顶部变量

| 显示名称 | 变量名 | 类型 | 默认值 | 数据来源 |
| --- | --- | --- | --- | --- |
| 集群或项目 | `cluster` | Custom | `生产 CCE` | 固定名称到流标签正则的映射 |
| 命名空间/类型 | `namespace` | Query/Multi | `jwxt-prod` | `{cluster=~"$cluster"}` 内 `namespace` 字段值 |
| 服务 | `service` | Query/Multi | All | `{cluster=~"$cluster", namespace in($namespace)}` 内 `container` 字段值 |
| Pod/主机 | `pod` | Query/Multi | All | `{cluster=~"$cluster", namespace in($namespace), container in($service)}` 内 `pod` 字段值 |
| 级别 | `level` | Custom/Multi | All | 静态级别列表（`critical, error, warn, info, debug, trace, unknown`），`allValue: "*"` |
| message | `message` | Text box | `*` | 顶部快捷词/短语搜索并高亮（英文/ID/异常名快 2~50 倍） |
| Filters | `Filters` | Ad hoc | 空条件 | `victorialogs-ds` 字段，顶部常驻 |
| message 多条件表达式 | `message_filter_expr` | 隐藏 Text box | `*` | Business Text 生成 |
| message 表单状态 | `message_filter_state` | 隐藏 Text box | 空状态 | URL-safe JSON |

`namespace -> service -> pod` 三个 Query 变量全部采用逐级缩窄的 Stream Filter（`in($var)` + `allValue: "*"`）；`level` 改为静态多选变量以减少一次后端 `field_values` 扫描，并确保即便近 15 分钟没有 `error` 也能先选定 `error` 再拉长时间窗。

`message_filter_expr` 和 `message_filter_state` 不显示在变量栏。前者只保存经过引用和校验的 LogsQL，后者保存 AND/OR、条件行和高级表达式；两者随 URL 同步，因此刷新页面或复制完整链接后可恢复已应用状态。

所有多选筛选变量都显式设置 `allValue: "*"`（避免把 All 展开成长串，也避免把无通配正则的 `*` 包进双引号）。正确插值后的 Stream Filter 如下：

```logsql
{cluster=~"(^$)", namespace in("jwxt-prod"), container in(*), pod in(*), level in(*)}
```

顶部固定保留 Grafana 原生 `Filters`（ad hoc）变量，绑定 `victorialogs-ds`，默认没有
筛选条件。它与日志详情中“Filter for value / Filter out value”使用同一个原生控件，
可筛选 `file` 等日志字段；不需要先点击日志详情加号才出现，清空条件后仍然显示。
字段条件由数据源插件自动应用于使用该数据源的面板，不拼接额外 raw 表达式。
Filters 随 URL 恢复；它与 message 多条件面板独立，使用自身的清空操作移除字段条件。

原生 Filters 的等值条件增加显示高亮：`message/_msg` 在日志正文中高亮，`file` 等
普通字段在展开的日志详情对应字段值中高亮。不会把文件路径强塞进正文或改写返回
JSON，也不增加后端查询。排除与正则条件只执行原有筛选，不作字面高亮。

显示实现位于 `scripts/lib/native-filter-highlight.mjs`，由 Dashboard 生成器注入现有
Business Text 面板，使用浏览器 CSS Highlight API，不修改日志 DOM 文本。只扫描
日志明细面板，支持跨语法着色节点的文字；每次最多扫描 100 万字符、创建 2000 个
范围，最多处理 32 个等值条件和每值 4096 字符。超出预算的文本仍正常显示与筛选。
不支持该浏览器 API 时保留正常查询。虚拟列表/详情变化后更新范围，清空条件、切页
和面板卸载时清理高亮及监听器。Grafana 升级时必须重新验证原生字段行结构。

![字段值高亮局部，仅保留通用路径前缀](images/vvg-native-filter-highlight.jpg)

![顶部原生 Filters 控件，业务日志已裁去](images/vvg-native-filters-bar.png)

### 4.2 可折叠区域

- `日志概览与趋势`：左侧包含按级别堆叠趋势图，右侧上下包含匹配日志数和错误/严重日志数。
- `报错服务 Top 10（点击展开，默认不查询）`：默认折叠，内含水平柱状图 `barGauge`，按 `{level in("error","critical")}` 聚合最近报错最多的 10 个 `container`。
- `日志明细`：作为独立行边界，保护日志面板不被前面两个折叠行一起隐藏。

Grafana 的展开行会包含它后面的面板，直到遇到下一个 `row` 面板。因此必须保留三个独立的 `row` 面板作为紧凑折叠边界。

### 4.3 紧凑布局

- 多条件过滤面板压缩为 `h: 4` 单行工具栏（`.vvg-filter-rows:empty` 时不占垂直空间），把原本 `y: 17` 的日志明细前移且缩短首屏浪费约 `100px+`。
- 左侧趋势图宽度为 `19/24`，高度为 8；右侧两个统计面板宽度为 `5/24`，高度各 4。
- 趋势图复用 Explore `Logs volume` 的连续时间桶和底部图例；最多约 100 个桶，`barWidthFactor: 0.6` 让柱体占每个桶位宽度的 60%，在保持趋势连续性的同时留出清晰间隔。
- 数字字号固定为 28，统计面板关闭小型背景趋势图。
- 日志明细保留 20 个网格单位高度；可选自动刷新仅保留 `30s`、`1m`、`5m`、`15m`。

### 4.4 Explore 级别颜色

| 级别 | 颜色 |
| --- | --- |
| `critical` | `#705DA0` |
| `error` | `#E24D42` |
| `warning` / `warn` | `#EAB839` |
| `info` | `#7EB26D` |
| `debug` | `#1F78C1` |
| `trace` | `#6ED0E0` |
| `unknown` | `#8E8E8E` |

生产日志的字段值是 `warn`，Dashboard 通过 field override 将图例显示为 `warning`。

### 4.5 SkyWalking TraceID 全链路关联与字段裁剪

- 数据源 [victorialogs.yaml](../docker-compose/grafana/datasources/victorialogs.yaml) 通过 `derivedFields` 使用正则 `\[TID:([0-9a-zA-Z.-]{8,})\]` 提取日志正文中的 SkyWalking `TID`（YAML provisioning 中使用 `$${__value.raw}` 转义保留字面 `${__value.raw}`），跳转 Grafana Explore 执行 `{cluster=~".*"} _msg:"${__value.raw}"` 一键关联跨微服务全链路日志，自动跳过 `[TID:N/A]`，且前端提取零后端查询开销。
- 明细查询通过 `| delete kubernetes.node_labels.*, kubernetes.pod_annotations.*, kubernetes.container_image_id` 剥离 CCE 节点调度标签与注解等 30+ 冗余字段，使 50 行样例返回 JSON 从约 `196 KB` 降至 `110 KB`（减少约 `43.9%`），降低插件与浏览器内存占用。

## 5. LogsQL 查询

所有面板复用同一个前置 Stream Filter，先在流索引层裁剪块和流，再执行正文或级别过滤：

```logsql
{cluster=~"$cluster", namespace in($namespace), container in($service), pod in($pod), level in($level)}
_msg:$message ${message_filter_expr:raw}
```

### 5.1 匹配日志数

```logsql
{cluster=~"$cluster", namespace in($namespace), container in($service), pod in($pod), level in($level)}
_msg:$message
${message_filter_expr:raw}
| stats count() as matching_logs
```

### 5.2 错误/严重日志数与报错服务 Top 10

```logsql
{cluster=~"$cluster", namespace in($namespace), container in($service), pod in($pod), level in($level)}
{level in("error","critical")}
_msg:$message
${message_filter_expr:raw}
| stats count() as error_logs
```

折叠行中的 `报错服务 Top 10` 同样先执行上述两段 Stream Filter，再按服务聚合：

```logsql
{cluster=~"$cluster", namespace in($namespace), container in($service), pod in($pod), level in($level)}
{level in("error","critical")}
_msg:$message
${message_filter_expr:raw}
| stats by (container) count() as error_logs | sort by (error_logs) desc | limit 10
```

实测表明保持独立的 `{level in("error","critical")}` 流筛选统计比合并 `count() if (...)` 在 7 天范围快约 3.9 倍。

### 5.3 按级别趋势

趋势面板使用 VictoriaLogs datasource 的 `hits` / `logsVolume` 查询类型，并按 `level` 字段分组；这是 Grafana Explore `Logs volume` 使用的同一条数据路径。面板把最大数据点固定为 100，由 `$__interval` 随时间范围自动计算桶宽，并保留空桶为零，因此 15 分钟、3 小时或更长的可选范围都能显示清晰且连续的柱形。

```logsql
{cluster=~"$cluster", namespace in($namespace), container in($service), pod in($pod), level in($level)}
_msg:$message
${message_filter_expr:raw}
```

不要把该面板改回 `statsRange | stats by (level) count()`。该形式只返回有命中的稀疏时间点；在 3 小时范围和宽面板中曾自动降到 5 秒步长，单柱小于一个屏幕像素，虽然图例总数正确但图形区域近似空白。

### 5.4 message 为什么使用 word filter

`message` 是 Grafana Text box 变量，通过官方推荐的 `_msg:$message` word filter 使用。默认值 `*` 表示不限制日志正文；插件会对变量值进行引用和转义，并把搜索词写入 Grafana 的 `searchWords` 元数据，使 Logs 面板高亮匹配内容。

不要使用 `message:~$message`，也不要直接写 `| $message`。前者不能稳定生成高亮元数据并会让 `*` 变成非法正则；后者会把未加引号的中文直接放进 LogsQL。需要高级正则时，在 Explore 中编写明确的 LogsQL，例如 `_msg:~"request-[0-9]+"`。

### 5.5 多条件 message 过滤器

点击“添加条件”后，每行选择 `包含（模糊）`、`精确词（快）`、`不包含（模糊）` 或 `排除词（快）` 并输入内容；全局选择“全部满足（AND）”或“任一满足（OR）”，或直接使用工具栏中的 `排除 Debug` / `仅看 Error/Warn` / `全部级别` 快捷按钮。添加、删除和编辑只改变浏览器本地表单，不执行查询；在条件输入框按 `Enter`（高级框按 `Ctrl+Enter`）或点击“应用过滤”才生成表达式并更新 URL。对于 `now-15m` 到 `now` 等标准滑动窗口，应用前会把当前时间范围原地推进到最新时刻，再由筛选变量变化统一触发一轮查询，因此无需再点击顶部 Refresh；绝对时间范围保持原样，便于回看历史。零条件生成 `*`，普通条件软上限为 20。

普通值会移除 NUL 和换行，转义反斜杠及双引号，并始终放入双引号。示例：

```logsql
_msg:*"湖南非税"* _msg:"NullPointerException" -_msg:*"调试日志"* -_msg:"heartbeat"
(_msg:"error" OR -_msg:*"调试日志"*)
```

- `包含（模糊）/ 不包含（模糊）` 使用官方 [substring filter](https://docs.victoriametrics.com/victorialogs/logsql/#substring-filter)，区分大小写，按字面文字匹配，不把 `.*`、括号或输入中的 `*` 当作正则或查询通配符。例如“海康”或“康门”均可命中“海康门闸入参”。适合中文或局部片段检索。
- `精确词（快）/ 排除词（快）` 生成全词过滤 `_msg:"..."` / `-_msg:"..."`，对英文方法名、TraceID、异常类名等按词边界切分的关键词可命中词级索引/布隆过滤器；在 24 小时全服务高频词样本中实测耗时约减半，对低频词可快 10~50 倍。
- `word_include` 与 `include` 均由页面 CSS Highlight API 高亮匹配正文；`exclude`、`word_exclude` 不着色。
- **趋势图图例与全局 `level` 联动（v23+）**：在捕获阶段接管 `日志趋势（按级别）` 底部图例文字点击（不影响左侧色块改色），统一写入 `var-level` 变量（并将展示名 `warning` 映射为字段值 `warn`），避免 Grafana 原生仅前端隐藏其他曲线却不联动变量导致“切不回全部日志”的问题。单选某个级别后**再次点击同一图例**即可恢复全部级别；`Ctrl/Cmd+点击` 可增删多选级别；非常规预设选中时，工具栏自动显示 `当前: <level> ×`，与顶部 `级别` 下拉框、`全部级别` 预设按钮均可一键清除并恢复全部级别。

当前插件没有为 substring filter 提供完整的原生高亮词，因此多条件中的已应用“包含”
复用页面既有 CSS Highlight API。只有 URL 表单状态经同一个构造函数生成的表达式与
实际查询一致时才着色，草稿编辑和排除条件不着色；高亮不修改正文或触发额外查询。
沿用 100 万字符、2000 范围、4096 字符单值的页面预算，刷新、虚拟滚动与清空时更新。

实际子串高亮局部（仅保留两字，不含业务正文）：

![海康子串高亮](images/vvg-substring-highlight.jpg)

顶部原生 `message` 输入框保留词/短语查询，默认 `*`。CCE、主机 Java 和 PHP 的多条件均查询 `_msg`；不改采集字段、正文映射或临时 `message` 别名。旧 URL 可以恢复表单，再点 Apply 会生成新语义；不在加载或编辑时自动触发查询。子串匹配应先通过项目、服务和时间缩小范围，保留默认 15 分钟、500 行与现有超时。

高级 LogsQL 区域默认折叠，只允许 filter，不允许 `| stats`、`| sort` 等管道。它属于受信任运维入口；语法错误应快速返回，使用“重置”可恢复零条件。

## 6. 导入前检查

1. Grafana 健康检查通过：

   ```bash
   curl -fsS http://127.0.0.1:3000/api/health
   ```

2. VictoriaLogs 健康检查通过：

   ```bash
   curl -fsS http://VICTORIALOGS_HOST:9428/health
   ```

3. Grafana 已安装精确版本的插件：

   ```bash
   grafana cli plugins ls
   ```

4. 数据源 UID 是 `victorialogs-ds`。如果目标环境使用其他 UID，必须先在 JSON 副本中替换全部 `victorialogs-ds`。
5. 实际字段名与第 3 节一致。
6. 目标 Grafana 账号具有 Dashboard 导入或 Provisioning 权限。

## 7. 导入方式一：文件 Provisioning（推荐）

文件 Provisioning 适合生产环境和 GitOps，是本仓库的默认方式。

### 7.1 Provider 配置

```yaml
apiVersion: 1

providers:
  - name: VVG-Dashboards
    orgId: 1
    folder: VVG Logs
    type: file
    disableDeletion: false
    editable: true
    updateIntervalSeconds: 10
    allowUiUpdates: true
    options:
      path: /etc/grafana/provisioning/dashboards
```

注意：provider YAML 和 dashboard JSON 可以位于同一个挂载目录，但 Grafana 只会把 JSON 作为 Dashboard 读取。

### 7.2 Compose 挂载

```yaml
volumes:
  - ./dashboards:/etc/grafana/provisioning/dashboards:ro
```

### 7.3 首次部署

```bash
python3 -m json.tool dashboards/vvg-log-search.json >/dev/null
install -m 0644 dashboards/vvg-log-search.json \
  /data/grafana/dashboards/vvg-log-search.json
```

等待 `updateIntervalSeconds` 后打开：

```text
/d/vvg-log-search/vvg-production-log-search
```

正常情况下不需要重启 Grafana。

### 7.4 生产更新

先上传临时文件，验证后再原子替换：

```bash
STAMP=$(date +%Y%m%d-%H%M%S)
install -d -m 0700 /data/grafana/backups
cp -a /data/grafana/dashboards/vvg-log-search.json \
  "/data/grafana/backups/vvg-log-search-${STAMP}.json"

python3 -m json.tool \
  /data/grafana/dashboards/.vvg-log-search.json.upload >/dev/null
chmod 0644 /data/grafana/dashboards/.vvg-log-search.json.upload
mv -f /data/grafana/dashboards/.vvg-log-search.json.upload \
  /data/grafana/dashboards/vvg-log-search.json
```

不要直接在生产目标文件上进行半写入式编辑。

### 7.5 配置源约束

即使 provider 允许 UI 更新，也应以 Git 中的 JSON 为最终配置源。UI 修改验证有效后，必须同步回 JSON，否则下一次 Provisioning 更新会造成漂移。

## 8. 导入方式二：Grafana UI

适合测试环境或一次性验证：

1. 进入 **Dashboards -> New -> Import**。
2. 上传 `vvg-log-search.json`。
3. 选择目标 Folder。
4. 确认数据源 UID 已存在。
5. 点击 Import。
6. 使用第 10 节进行验收。

如果数据源 UID 不同，可在导入副本中替换：

```powershell
$source = Get-Content -Raw .\vvg-log-search.json
$source.Replace('"uid": "victorialogs-ds"', '"uid": "YOUR_DATASOURCE_UID"') |
  Set-Content -Encoding utf8 .\vvg-log-search.import.json
```

不要把修改后的环境专用 UID 直接提交回本仓库，除非仓库的数据源基线也同步变更。

## 9. 导入方式三：Grafana HTTP API

适合受控自动化。使用最小权限 Service Account Token，不要在命令历史、文档或 Git 中写入 Token。

```bash
export GRAFANA_URL='https://grafana.example.com'
export GRAFANA_TOKEN='REDACTED'

jq -n \
  --slurpfile dashboard docker-compose/grafana/dashboards/vvg-log-search.json \
  '{dashboard: $dashboard[0], folderUid: "", overwrite: true}' \
  | curl -fsS \
      -H "Authorization: Bearer ${GRAFANA_TOKEN}" \
      -H 'Content-Type: application/json' \
      --data-binary @- \
      "${GRAFANA_URL}/api/dashboards/db"
```

生产环境优先使用文件 Provisioning；API 导入不能代替仓库提交和评审。

## 10. 导入后验收

### 10.1 干净页面默认值

必须使用新的浏览器标签页或不带旧变量参数的 URL 验证：

- 时间：Last 15 minutes。
- 命名空间：`jwxt-prod`。
- 微服务、Pod、级别：All。
- message：`*`。
- message 多条件：零条件、AND、高级表达式 `*`。
- 自动刷新：Off。

旧书签、旧标签页和 URL 中的 `var-*`、`from`、`to` 参数会覆盖 Dashboard 默认值。

### 10.2 功能验证

1. 所有四个查询返回数据，无 `No data` 或 LogsQL 解析错误。
2. 输入一个已知 message 片段，匹配数量下降且日志明细全部命中。
3. 添加、删除和编辑多条件时，四个日志查询不应启动；点击“应用过滤”后才统一刷新。相对时间范围下连续两次应用时，请求中的 `from`/`to` 必须向前推进，且每次仍只有四个面板各查询一次。
4. 验证包含/不包含、AND/OR、2/5/10/20 条、中文、空格、引号、反斜杠和刷新恢复。
5. 21 条被前端拒绝，高级表达式含管道时显示错误且不更新查询。
6. 选择一个微服务，统计、趋势和明细同时收窄。
7. 选择一个 Pod，Pod 列表只来自已选命名空间和微服务。
8. 折叠 `日志概览与趋势`，两个统计和趋势图一起隐藏，但 `日志明细` 保持可见。
9. 展开概览与趋势，级别颜色与第 4.4 节一致。
10. Grafana 容器保持 `running/healthy`，`RestartCount=0`。

当前单轮刷新兼容矩阵：Grafana 12.4.4 / 13.2.0 / 13.3.2，Business Text 6.3.0。各已验证环境在标准最近 15 分钟范围中连续 Apply 均为每次 4 个请求，URL 保持 `from=now-15m&to=now`。版本升级后此项必须作为阻断性回归测试，而不是只检查页面能否打开。

### 10.3 直接验证 LogsQL

```bash
curl -fsS http://VICTORIALOGS_HOST:9428/select/logsql/query \
  --data-urlencode 'query=namespace:in("jwxt-prod") container:in(*) pod:in(*) level:in(*) _msg:*' \
  -d 'start=15m' \
  -d 'end=now' \
  -d 'limit=1'

curl -fsS http://VICTORIALOGS_HOST:9428/select/logsql/stats_query \
  --data-urlencode 'query=namespace:in("jwxt-prod") container:in(*) pod:in(*) level:in(*) _msg:* | stats count() as matching_logs' \
  -d 'start=15m' \
  -d 'end=now'

curl -fsS http://VICTORIALOGS_HOST:9428/select/logsql/stats_query_range \
  --data-urlencode 'query=namespace:in("jwxt-prod") container:in(*) pod:in(*) level:in(*) _msg:* | stats by (level) count() as logs' \
  -d 'start=15m' \
  -d 'end=now' \
  -d 'step=1m'
```

## 11. 多集群扩展

### 11.1 先补采集字段

在 Vector 发往 VictoriaLogs 时写入稳定的 `cluster` 字段，并把它加入 `_stream_fields`。示例概念配置：

```yaml
transforms:
  add_cluster:
    type: remap
    inputs: [kubernetes_logs]
    source: |
      .cluster = "prod-cce-north-1"
```

写入端应包含：

```text
_stream_fields=cluster,namespace,container,pod,level
```

### 11.2 再改 Dashboard

1. 把 `cluster` 从 Custom 变量改为 VictoriaLogs Query 变量。
2. 查询字段设为 `cluster`，允许多选和 All。
3. `namespace` 变量查询增加 `cluster:=$cluster`。
4. 所有面板基础条件最前面增加 `cluster:=$cluster`。
5. 使用两个真实集群验证变量联动和日志隔离。

只有一个真实集群时，不要为了出现下拉框而伪造多个值。

## 12. 性能基线

- 默认时间窗保持 15 分钟。
- 自动刷新保持关闭，由用户按需开启。
- 单次日志明细限制 500 行；需要更多上下文时先选择微服务或 Pod 缩小范围。
- Multi 变量的 All 必须使用自定义值 `*`，禁止枚举全部服务和 Pod。
- 优先按流字段缩小范围，再执行 message word filter；高级正则放到 Explore。
- 多条件只在“应用过滤”时刷新；不要把 `elementValueChanged` 改成自动更新 Dashboard 变量。
- 标准滑动窗口不要在 `locationService.partial()` 后无条件调用 `context.grafana.refresh()`：这会产生两轮查询。当前实现先原地推进 Business Text 提供的 `timeRange`，再在原表达式与等价括号表达式之间切换，保证被查询引用的 `message_filter_expr` 每次都发生变化，因此只发起一轮最新时间查询。VictoriaLogs 已验证 `filter` 与 `(filter)`、`*` 与 `(*)` 语义等价。带日期取整等非标准相对范围无法安全平移，才使用 `context.grafana.refresh()` 兜底；绝对时间范围不会被改写。
- 普通 message 条件最多 20 条，超出时先缩小 namespace、service 或 Pod 范围。
- 不要把默认范围改为 1 小时或 24 小时。
- 不要因为 UI 转圈就直接扩大 VictoriaLogs 并发；先区分浏览器取消、插件错误、反向代理和后端执行时间。

## 13. 安全要求

1. 日志中的 Token、Cookie、手机号、身份证、地址等信息必须在 Vector 或应用输出阶段脱敏。
2. Dashboard 隐藏字段不等于删除敏感数据，不能作为脱敏方案。
3. Grafana Viewer 权限仍然可以读取日志内容，应按最小权限管理用户和 Folder。
4. 不要把 Grafana Token、管理员密码、VictoriaLogs 凭据或服务器登录信息写入 JSON、文档、PR 或 AI 对话。
5. 下载或分享日志前应再次检查敏感信息。

## 14. 常见故障

### 14.1 所有面板显示 No data

依次检查：

1. 面板状态提示中的完整 LogsQL 错误。
2. `message` 是否为 `*`，而不是旧版 `.*` 或空值。
3. 数据源 UID 是否存在。
4. URL 是否带有旧的 `var-message=*`。
5. 变量是否展开成过长或互相冲突的 `in(...)` 条件。
6. URL 中的 `var-message_filter_expr` 是否为合法 LogsQL；不确定时点击多条件面板“重置”。

如果 All 被展开成几十个服务或 Pod，确认对应变量的 `allValue` 仍为 `*`。

### 14.2 折叠概览与趋势后日志也消失

确认 `日志概览与趋势` 和日志面板之间存在 `日志明细` row 面板。Grafana 使用下一个 row 作为折叠边界。

### 14.3 颜色与 Explore 不一致

确认趋势面板仍有按字段名的 fixed color overrides，不要改回 `palette-classic` 自动分配。

### 14.4 Provisioning 文件更新但页面未变化

1. 等待 provider 扫描周期。
2. 检查远端文件校验和和权限。
3. 使用新标签页打开不带旧变量参数的 URL。
4. 检查 Grafana 日志中的 provisioning 错误。
5. 必要时递增 Dashboard `version`。

### 14.5 Live 实时模式不可用

普通 Dashboard 查询不依赖 Grafana Live。如果 `/api/live/ws` 返回 400，检查反向代理是否正确转发 WebSocket 的 `Upgrade` 和 `Connection` 头。不要把这个问题误判为 VictoriaLogs 查询失败。

## 15. 回滚

### 15.1 Provisioning 回滚

```bash
cp -a /data/grafana/backups/vvg-log-search-YYYYMMDD-HHMMSS.json \
  /data/grafana/dashboards/.vvg-log-search.json.rollback
python3 -m json.tool \
  /data/grafana/dashboards/.vvg-log-search.json.rollback >/dev/null
chmod 0644 /data/grafana/dashboards/.vvg-log-search.json.rollback
mv -f /data/grafana/dashboards/.vvg-log-search.json.rollback \
  /data/grafana/dashboards/vvg-log-search.json
```

等待 provider 自动加载并重复第 10 节验收。

Business Text 版本或面板代码导致页面不可用时，必须同时恢复旧 Dashboard JSON 和旧插件 release 路径；只回滚 JSON 会留下无用插件，只回滚插件目录会使新面板显示插件缺失。恢复后核对镜像 ID、两个插件版本、Dashboard version 和隐藏变量均回到备份状态。

### 15.2 Git 回滚

通过新的 PR 回滚对应提交。不要强推 `main`，不要只在生产服务器改文件而不修复仓库源文件。

## 16. 后续 AI agent 执行约束

AI agent 修改本大屏时必须遵循以下顺序：

1. 读取本指南、Dashboard JSON、数据源 provisioning 和静态校验脚本。
2. 先只读检查真实字段、流字段、插件版本、数据源 UID 和生产拓扑。
3. 不从节点名、VIP、Pod 名推断集群身份。
4. 只修改 Dashboard、相关说明和校验，不顺带升级 Grafana、插件、VictoriaLogs 或 Vector。
5. 在本地解析 JSON，并运行 `bash scripts/validate-configs.sh --static`。
6. 对所有 LogsQL 类型分别验证：raw、stats、stats range。
7. 生产更新前创建有界备份，使用临时文件和原子替换。
8. 使用干净浏览器页面验证默认值、筛选、message 搜索、折叠和颜色。
9. 验证 Grafana 健康状态和重启次数。
10. 把最终 JSON、文档和校验放在同一个 PR 中，等待 CI 通过后再合并。

禁止事项：

- 禁止把生产凭据写入仓库或 PR。
- 禁止使用 `latest`、未固定插件版本或运行时在线安装插件。
- 禁止删除既有 Dashboard 或覆盖其他 Folder。
- 禁止跳过备份直接编辑生产文件。
- 禁止用 UI 临时修改代替 Git 中的 JSON。
- 禁止在未经证据验证时扩大查询并发或默认时间窗。

## 17. 仓库验证

提交前执行：

```bash
bash scripts/validate-configs.sh --static
node scripts/validate-vvg-message-filter.mjs
git diff --check
```

校验覆盖：

- JSON 语法。
- Dashboard 稳定 UID。
- 最近 15 分钟默认范围。
- `jwxt-prod` 默认命名空间。
- namespace/container/message 查询能力。
- message 的 `*` 默认值和 word filter 查询。
- Business Text `6.3.0`、两个隐藏变量和共享 Stream Filter 表达式。
- 表达式生成器的包含（模糊）/精确词/不包含（模糊）/排除词、AND/OR、Enter/Ctrl+Enter 提交、快捷级别、趋势图图例联动（含 `Ctrl+点击` 多选、`warning -> warn` 映射与 `当前: <level> ×` 标签）、转义、20 条边界和高级管道拒绝。
- 多选变量的 `allValue: "*"` 与静态 `level` 自定义列表。
- 三个紧凑折叠行边界（含默认折叠的报错服务 Top 10）。
- 紧凑单行过滤工具栏、Explore 链接、TID `derivedFields` 与明细字段裁剪。
- 紧凑统计面板与安全自动刷新档位（最低 `30s`）。
- Explore 固定颜色。

完整运行时验证见 [Grafana/VictoriaLogs 查询性能与升级运行手册](grafana-victorialogs-query-performance-runbook.md)。
