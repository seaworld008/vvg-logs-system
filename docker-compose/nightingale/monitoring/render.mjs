// 夜莺原生面板。仅复用 AutoMQ 大屏的外观和数据源变量，不继承查询或环境标识。
import { readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const source = new URL("../../automq/monitoring/nightingale/automq-cluster.json", import.meta.url);
const output = new URL("remote-write.json", import.meta.url);
const base = JSON.parse(readFileSync(source, "utf8")).configs;
const chart = base.panels.find(p => p.id === "automq-network");
const row = base.panels.find(p => p.type === "row");
const datasource = base.var.find(v => v.name === "datasource");
assert.equal(base.version, "3.4.0");
assert.equal(chart.datasourceValue, "${datasource}");
assert.equal(datasource.definition, "prometheus");

const panels = [];
let y = 0;
let x = 0;
function section(id, name) {
  assert.equal(x, 0);
  panels.push({ ...row, id, name, collapsed: false, layout: { ...row.layout, y: y++, i: id } });
}
function plot(id, name, description, unit, ...series) {
  const targets = series.map(([expr, legend], i) => ({
    refId: String.fromCharCode(65 + i), expr, legend, instant: false,
  }));
  panels.push({
    ...chart, id, name, description, layout: { h: 9, w: 12, x, y, i: id }, targets,
    options: { ...chart.options, standardOptions: { unit } },
  });
  x = (x + 12) % 24;
  if (!x) y += 9;
}

const vm = '{job=~"vmagent|.*-vmagent"}';
const prom = '{job="prometheus"}';
const jobs = '{job=~"vmagent|.*-vmagent|prometheus|nightingale|victoriametrics|victorialogs|automq|automq-vector-.*|vector-.*"}';
const target = "{{cluster}} {{job}} / {{instance}}";
const dest = target + " / {{url}}";
const remote = target + " / {{remote_name}}";
const pending = "vmagent_remotewrite_pending_data_bytes" + vm;
const sent = "vmagent_remotewrite_bytes_sent_total" + vm;
const rejected = 'vmagent_remotewrite_requests_total{job=~"vmagent|.*-vmagent",status_code="413"}';
const storage = name => "prometheus_remote_storage_" + name + prom;
const rate = metric => "rate(" + metric + "[5m])";
const increase = metric => "increase(" + metric + "[5m])";

section("scrape", "采集覆盖与性能");
plot("up", "目标可用性", "1 为抓取成功，0 为失败。断线或空白时查看右侧缺失目标。", "none",
  ["up" + jobs, target]);
plot("missing", "近期消失的目标", "一小时内出现过，最近五分钟没有样本。仅显示异常，不能用来证明全部目标已接入。", "none",
  ["present_over_time(up" + jobs + "[1h]) unless present_over_time(up" + jobs + "[5m])", target]);
plot("duration", "抓取耗时（秒）", "按实例核对抓取超时预算，检查慢目标是否伴随样本量突增。", "s",
  ["scrape_duration_seconds" + jobs, target]);
plot("samples", "每次抓取的样本数", "观察采集量回落或激增，结合 up 和过滤策略判断。", "none",
  ["scrape_samples_scraped" + jobs, target]);

const writers = '{job=~"vmagent|.*-vmagent|prometheus"}';
plot("cpu", "写入器 CPU（核）", "每秒累计 CPU 时间，按进程观察重试和追赶期间的计算压力。", "none",
  [rate("process_cpu_seconds_total" + writers), target]);
plot("memory", "写入器常驻内存", "与积压和分片数对照，排查内存持续增长。", "bytesIEC",
  ["process_resident_memory_bytes" + writers, target]);

section("vmagent", "vmagent 远写与持久队列");
plot("vm-pending", "待发送字节", "按目的端检查积压峰值与回落，持续十分钟超过 64 MiB 时告警。", "bytesIEC",
  [pending, dest]);
plot("vm-delta", "积压净变化（5 分钟）", "正值为堆积，负值为排空或队列重建。还应排除丢弃和重启。", "bytesIEC",
  ["delta(" + pending + "[5m])", dest]);
plot("vm-sent", "发送吞吐与此前基线", "对照十分钟前的同长度窗口。吞吐下降时先看积压是否增长。", "bytesSecIEC",
  [rate(sent), "当前 " + dest], ["rate(" + sent + "[5m] offset 10m)", "此前 " + dest]);
plot("vm-413", "HTTP 413（5 分钟增量）", "首次拒绝可能直接从 1 开始，告警另含首次观测判断。没有该序列时图表为空。", "none",
  [increase(rejected), dest]);
plot("vm-drop", "持久队列丢弃（5 分钟）", "单队列新增丢弃字节。即使积压回落也要核实数据缺口。", "bytesIEC",
  [increase("vm_persistentqueue_bytes_dropped_total" + vm), target + " / {{name}} / {{path}}"]);
plot("vm-retries", "远写重试与错误（5 分钟）", "区分重试压力与错误，结合 413 和发送吞吐定位。", "none",
  [increase("vmagent_remotewrite_retries_count_total" + vm), "重试 " + dest],
  [increase("vmagent_remotewrite_errors_total" + vm), "错误 " + dest]);

section("prometheus", "Prometheus 远写");
plot("prom-pending", "积压样本", "按远写配置查看等待发送的样本数，不能直接与字节比较。", "none",
  [storage("samples_pending"), remote]);
plot("prom-lag", "输入与队列时间差（秒）", "同一实例的输入高水位减去各队列发送高水位。过滤或时间戳异常也会影响结果。", "s",
  [storage("queue_highest_timestamp_seconds") + " - (" + storage("queue_highest_sent_timestamp_seconds") +
    " > 0) or (" + storage("highest_timestamp_in_seconds") + " - ignoring(remote_name,url) group_right() (" +
    storage("queue_highest_sent_timestamp_seconds") + " > 0))", remote]);
plot("prom-rate", "远写样本速率（每秒）", "对照失败和重试，发送计数不能证明后端已经持久化。", "none",
  [rate(storage("samples_total")), remote]);
plot("prom-errors", "失败、丢弃与重试（5 分钟）", "持续失败应核对接收端。丢弃需按原因排除预期过滤。", "none",
  [increase(storage("samples_failed_total")), "失败 " + remote],
  [increase(storage("samples_dropped_total")), "丢弃 " + remote + " {{reason}}"],
  [increase(storage("samples_retried_total")), "重试 " + remote]);
plot("prom-bytes", "发送字节速率", "按目的端比较带宽与样本速率变化。", "bytesSecIEC",
  [rate(storage("bytes_total")), remote]);
plot("prom-shards", "发送分片与上限", "期望分片持续超过上限且积压扩大时，先检查接收端容量和限流。", "none",
  [storage("shards"), "当前 " + remote], [storage("shards_desired"), "期望 " + remote],
  [storage("shards_max"), "上限 " + remote]);

const dashboard = {
  name: "夜莺 · 采集与远写健康", tags: "nightingale vmagent prometheus",
  note: "先核对采集覆盖，再按实例和目的端查看积压、发送与丢弃。空白不代表正常。",
  ident: "vvg-remote-write", uuid: 710000000000001,
  configs: { version: base.version, links: [], var: [datasource], panels },
};
assert.equal(x, 0);
assert.equal(new Set(panels.map(p => p.id)).size, panels.length);
for (const panel of panels) {
  assert.equal(panel.id, panel.layout.i);
  assert.equal(panel.links?.length ?? 0, 0);
  if (panel.type === "row") continue;
  assert.equal(panel.type, "timeseries");
  assert.equal(panel.datasourceCate, "prometheus");
  assert.equal(panel.datasourceValue, "${datasource}");
  assert.ok(panel.targets.length && panel.targets.every(t => t.legend.includes("{{instance}}")));
}
const rendered = JSON.stringify(dashboard, null, 2) + "\n";
assert.doesNotMatch(rendered, /https?:\/\/|(?:\d{1,3}\.){3}\d{1,3}|Bearer\s/i);
const mode = process.argv[2];
if (!mode) {
  writeFileSync(output, rendered);
} else if (mode === "--check") {
  if (readFileSync(output, "utf8").replaceAll("\r\n", "\n") !== rendered) {
    throw new Error("大屏与生成器不一致，请重新运行 render.mjs");
  }
  console.log("PASS 夜莺大屏 " + panels.filter(p => p.type !== "row").length + " 个图表");
} else if (mode === "--queries") {
  // 临时包装成 recording rules 交给 promtool 解析，不发布到任何服务。
  const rules = panels.flatMap(p => p.targets.map(t => ({
    record: "panel_" + p.id.replaceAll("-", "_") + "_" + t.refId, expr: t.expr,
  })));
  console.log(JSON.stringify({ groups: [{ name: "panels", rules }] }));
} else {
  throw new Error("用法：node render.mjs [--check|--queries]");
}
