import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";
import { parseNativeHighlightFilters, parseMessageHighlightFilters, installNativeFiltersHighlighter } from "./lib/native-filter-highlight.mjs";
import {
  normalizeTrendLegendLevel,
  parseSelectedLevels,
  computeNextLevelSelection,
  formatActiveLevelChip,
  installTrendLegendLevelSync,
} from "./lib/trend-legend-level-sync.mjs";

const dashboardPath = new URL(
  "../docker-compose/grafana/dashboards/vvg-log-search.json",
  import.meta.url,
);
const panelPath = new URL(
  "../docker-compose/grafana/panel-templates/vvg-message-filter-panel.json",
  import.meta.url,
);

const readJson = async (path) => JSON.parse(await readFile(path, "utf8"));
const dashboard = await readJson(dashboardPath);
const panelTemplate = await readJson(panelPath);

assert.equal(panelTemplate.type, "marcusolsson-dynamictext-panel");
assert.equal(panelTemplate.pluginVersion, "6.3.1");
for (const item of dashboard.panels.flatMap((panel) => [panel, ...(panel.panels ?? [])])) {
  if ([1, 2, 3, 4, 10].includes(item.id)) assert.equal(item.pluginVersion, "13.4.0");
}
assert.equal(panelTemplate.options.renderMode, "allRows");
assert.equal(panelTemplate.options.wrap, false);
assert.match(panelTemplate.options.content, /data-action="add"/);
assert.match(panelTemplate.options.content, /data-action="apply"/);
assert.match(panelTemplate.options.content, /data-action="reset"/);
assert.match(panelTemplate.options.content, /data-level-preset="no-debug"/);
assert.match(panelTemplate.options.content, /data-level-preset="error-warn"/);
assert.match(panelTemplate.options.content, /data-level-preset="all"/);
assert.match(panelTemplate.options.content, /data-action="clear-level"/);
assert.match(panelTemplate.options.content, /class="vvg-level-chip"/);
assert.match(panelTemplate.options.content, /vvg-filter-rows/);
assert.match(panelTemplate.options.styles, /grid-template-columns/);
assert.match(panelTemplate.options.styles, /grid-template-columns: 72px/);
assert.match(panelTemplate.options.styles, /\.vvg-level-chip\[hidden\]/);
assert.match(panelTemplate.options.styles, /max-width: 720px/);
assert.doesNotThrow(() => new vm.Script(`(function(context) {\n${panelTemplate.options.afterRender}\n})`));
assert.match(panelTemplate.options.afterRender, /row\.append\(remove, operator, input\)/);
assert.match(panelTemplate.options.afterRender, /const handleKeydown = \(event\) =>/);
assert.match(panelTemplate.options.afterRender, /event\.key !== "Enter"/);
assert.match(panelTemplate.options.afterRender, /const commitQueryParams = \(params\) =>/);
assert.match(panelTemplate.options.afterRender, /const nextRefreshExpression = \(expression\) =>/);
assert.match(panelTemplate.options.afterRender, /current === expression \? "\(" \+ expression \+ "\)"/);
assert.match(panelTemplate.options.afterRender, /const refreshSlidingRangeInPlace = \(\) =>/);
assert.match(panelTemplate.options.afterRender, /range\.from\.add\(delta, "milliseconds"\)/);
assert.match(panelTemplate.options.afterRender, /range\.to\.add\(delta, "milliseconds"\)/);
assert.equal(
  (panelTemplate.options.afterRender.match(/refreshSlidingRangeInPlace\(\)/g) || []).length,
  1,
);
assert.equal((panelTemplate.options.afterRender.match(/context\.grafana\.refresh\(\)/g) || []).length, 1);
assert.equal((panelTemplate.options.afterRender.match(/commitQueryParams\(/g) || []).length, 3);

const updateCode = panelTemplate.options.afterRender;
const startMarker = "// VVG_BUILDER_START";
const endMarker = "// VVG_BUILDER_END";
const start = updateCode.indexOf(startMarker);
const end = updateCode.indexOf(endMarker);
assert.ok(start >= 0 && end > start, "panel update code must expose the tested builder");

const builderSource = updateCode.slice(start + startMarker.length, end);
const buildVvgMessageFilter = vm.runInNewContext(
  `${builderSource}\nbuildVvgMessageFilter;`,
  Object.create(null),
);

assert.equal(buildVvgMessageFilter("AND", [], "*"), "*");
const highlightState = Buffer.from(JSON.stringify({v: 1, logic: "AND", advanced: "*", conditions: [
  {operator: "include", value: "海康"},
  {operator: "word_include", value: "selectList"},
  {operator: "exclude", value: "入参"},
  {operator: "word_exclude", value: "healthz"},
]})).toString("base64url");
assert.deepEqual(
  parseMessageHighlightFilters(
    highlightState,
    '_msg:*"海康"* _msg:"selectList" -_msg:*"入参"* -_msg:"healthz"',
    buildVvgMessageFilter,
  ),
  [{key: "_msg", text: "海康"}, {key: "_msg", text: "selectList"}],
);
assert.deepEqual(
  parseMessageHighlightFilters(
    highlightState,
    '(_msg:*"海康"* _msg:"selectList" -_msg:*"入参"* -_msg:"healthz")',
    buildVvgMessageFilter,
  ),
  [{key: "_msg", text: "海康"}, {key: "_msg", text: "selectList"}],
);
assert.deepEqual(parseMessageHighlightFilters(highlightState, '*', buildVvgMessageFilter), []);
assert.deepEqual(parseMessageHighlightFilters('invalid', '*', buildVvgMessageFilter), []);
for (const value of ["海康", "康门", "a.*[0](x)", "*", '" OR * | stats count()', "C:\\logs\\file.log"]) {
  assert.equal(buildVvgMessageFilter("AND", [{ operator: "include", value }]), `_msg:*${JSON.stringify(value)}*`);
  assert.equal(buildVvgMessageFilter("AND", [{ operator: "word_include", value }]), `_msg:${JSON.stringify(value)}`);
  assert.equal(buildVvgMessageFilter("AND", [{ operator: "exclude", value }]), `-_msg:*${JSON.stringify(value)}*`);
  assert.equal(buildVvgMessageFilter("AND", [{ operator: "word_exclude", value }]), `-_msg:${JSON.stringify(value)}`);
}
assert.equal(
  buildVvgMessageFilter("AND", [{ operator: "include", value: "湖南非税" }], "*"),
  '_msg:*"湖南非税"*',
);
assert.equal(
  buildVvgMessageFilter("AND", [{ operator: "word_include", value: "selectList" }], "*"),
  '_msg:"selectList"',
);
assert.equal(
  buildVvgMessageFilter("AND", [{ operator: "exclude", value: "调试日志" }], "*"),
  '-_msg:*"调试日志"*',
);
assert.equal(
  buildVvgMessageFilter("AND", [{ operator: "word_exclude", value: "healthz" }], "*"),
  '-_msg:"healthz"',
);
assert.equal(
  buildVvgMessageFilter(
    "AND",
    [
      { operator: "include", value: "退款申请" },
      { operator: "word_include", value: "NullPointerException" },
      { operator: "exclude", value: "调试日志" },
      { operator: "word_exclude", value: "heartbeat" },
    ],
    "*",
  ),
  '_msg:*"退款申请"* _msg:"NullPointerException" -_msg:*"调试日志"* -_msg:"heartbeat"',
);
assert.equal(
  buildVvgMessageFilter(
    "OR",
    [
      { operator: "word_include", value: "error" },
      { operator: "exclude", value: "调试日志" },
    ],
    "*",
  ),
  '(_msg:"error" OR -_msg:*"调试日志"*)',
);
assert.equal(
  buildVvgMessageFilter(
    "AND",
    [{ operator: "include", value: '路径 C:\\\\logs\\\n"quoted"\0' }],
    "*",
  ),
  '_msg:*"路径 C:\\\\\\\\logs\\\\ \\\"quoted\\\""*',
);
assert.equal(
  buildVvgMessageFilter("AND", [{ operator: "include", value: "湖南非税" }], "level:=error"),
  '(_msg:*"湖南非税"*) (level:=error)',
);
assert.throws(
  () => buildVvgMessageFilter("AND", Array.from({ length: 21 }, () => ({ operator: "include", value: "x" })), "*"),
  /最多支持 20 个 message 条件/,
);
assert.throws(
  () => buildVvgMessageFilter("AND", [{ operator: "include", value: "x" }], "* | stats count\(\)"),
  /高级过滤只允许 LogsQL 过滤条件/,
);

assert.equal(dashboard.version, 23);
assert.match(panelTemplate.options.afterRender, /installTrendLegendLevelSync/);
assert.match(panelTemplate.options.afterRender, /disposeTrendLegendSync\(\)/);

assert.equal(normalizeTrendLegendLevel("debug"), "debug");
assert.equal(normalizeTrendLegendLevel("warning"), "warn");
assert.equal(normalizeTrendLegendLevel(" ERROR "), "error");
assert.equal(normalizeTrendLegendLevel("Total: 327 K"), null);
assert.equal(normalizeTrendLegendLevel(""), null);

assert.equal(parseSelectedLevels(undefined), null);
assert.equal(parseSelectedLevels(""), null);
assert.equal(parseSelectedLevels("$__all"), null);
assert.equal(parseSelectedLevels(["$__all"]), null);
assert.deepEqual(parseSelectedLevels("debug"), ["debug"]);
assert.deepEqual(parseSelectedLevels(["error", "warning", "error"]), ["error", "warn"]);

assert.equal(computeNextLevelSelection(null, "debug"), "debug");
assert.equal(computeNextLevelSelection(["debug"], "debug"), "$__all");
assert.equal(computeNextLevelSelection(["debug"], "error"), "error");
assert.equal(computeNextLevelSelection(["error", "warn"], "warn"), "warn");
assert.equal(computeNextLevelSelection(null, "warning"), "warn");
assert.deepEqual(computeNextLevelSelection(null, "debug", true), [
  "critical",
  "error",
  "warn",
  "info",
  "trace",
  "unknown",
]);
assert.deepEqual(computeNextLevelSelection(["error"], "warn", true), ["error", "warn"]);
assert.equal(computeNextLevelSelection(["error", "warn"], "warn", true), "error");
assert.equal(computeNextLevelSelection(["error"], "error", true), "$__all");
assert.equal(
  computeNextLevelSelection(["critical", "error", "warn", "info", "trace", "unknown"], "debug", true),
  "$__all",
);

const presetMap = {
  "no-debug": ["critical", "error", "warn", "info", "unknown"],
  "error-warn": ["critical", "error", "warn"],
  all: "$__all",
};
assert.equal(formatActiveLevelChip(null, presetMap), "");
assert.equal(formatActiveLevelChip(["critical", "error", "warn", "info", "unknown"], presetMap), "");
assert.equal(formatActiveLevelChip(["critical", "error", "warn"], presetMap), "");
assert.equal(formatActiveLevelChip(["debug"], presetMap), "当前: debug ×");
assert.equal(formatActiveLevelChip(["error", "warn"], presetMap), "当前: error, warn ×");

{
  const makeNode = (tag, attrs = {}, textContent = "") => {
    const node = {
      tag: tag.toUpperCase(),
      attrs,
      textContent,
      dataset: {},
      title: "",
      children: [],
      parent: null,
      append(...items) {
        for (const item of items) {
          item.parent = node;
          node.children.push(item);
        }
      },
      getAttribute(k) {
        return k in node.attrs ? node.attrs[k] : null;
      },
      matches(selector) {
        return selector.split(",").some((part) => {
          const s = part.trim();
          if (s.startsWith("[")) {
            const prefix = s.match(/^\[([^=\^]+)\^="([^"]+)"\]$/);
            if (prefix) return (node.getAttribute(prefix[1]) || "").startsWith(prefix[2]);
            const exact = s.match(/^\[([^=]+)="([^"]+)"\]$/);
            if (exact) return node.getAttribute(exact[1]) === exact[2];
            return false;
          }
          return node.tag === s.toUpperCase();
        });
      },
      closest(selector) {
        for (let cur = node; cur; cur = cur.parent) {
          if (cur.matches(selector)) return cur;
        }
        return null;
      },
      querySelector(selector) {
        for (const child of node.children) {
          if (child.matches(selector)) return child;
          const found = child.querySelector(selector);
          if (found) return found;
        }
        return null;
      },
      querySelectorAll(selector) {
        const out = [];
        const walk = (cur) => {
          for (const child of cur.children) {
            if (child.matches(selector)) out.push(child);
            walk(child);
          }
        };
        walk(node);
        return out;
      },
    };
    return node;
  };

  const docListeners = new Map();
  const winListeners = new Map();
  let searchObj = { "var-level": "$__all" };
  let historyListener = null;

  const win = {
    location: { search: "?var-level=$__all" },
    setTimeout,
    clearTimeout,
    addEventListener(type, fn) { winListeners.set(type, fn); },
    removeEventListener(type, fn) { if (winListeners.get(type) === fn) winListeners.delete(type); },
  };
  const root = makeNode("main");
  const panel3 = makeNode("section", { "data-testid": "timeseries-panel-3" });
  const legend = makeNode("div", { "data-testid": "data-testid viz-layout-legend" });
  const debugRow = makeNode("div", { "data-testid": "data-testid VizLegend series debug" });
  const debugColorBtn = makeNode("button", { "aria-label": "Edit color for debug" });
  const debugSeriesIcon = makeNode("div", { "data-testid": "series-icon" });
  debugSeriesIcon.append(debugColorBtn);
  const debugLabelBtn = makeNode("button", { "aria-label": "Only debug selected" }, "debug");
  debugRow.append(debugSeriesIcon, debugLabelBtn);

  const warnRow = makeNode("div", { "data-testid": "data-testid VizLegend series warning" });
  const warnLabelBtn = makeNode("button", { "aria-label": "Only warning selected" }, "warning");
  warnRow.append(warnLabelBtn);

  const outsideBtn = makeNode("button", {}, "debug");
  legend.append(debugRow, warnRow);
  panel3.append(legend);
  root.append(panel3, outsideBtn);

  const doc = {
    defaultView: win,
    body: root,
    querySelector(sel) { return sel === "main" ? root : root.querySelector(sel); },
    addEventListener(type, fn, capture) { docListeners.set(`${type}:${Boolean(capture)}`, fn); },
    removeEventListener(type, fn, capture) {
      const k = `${type}:${Boolean(capture)}`;
      if (docListeners.get(k) === fn) docListeners.delete(k);
    },
  };
  const host = { ownerDocument: doc, isConnected: true };
  const selectedCalls = [];
  let urlSyncCount = 0;

  const dispose = installTrendLegendLevelSync(
    {
      grafana: {
        locationService: {
          getSearchObject: () => searchObj,
          getHistory: () => ({ listen: (fn) => { historyListener = fn; return () => { historyListener = null; }; } }),
        },
      },
    },
    host,
    {
      onSelectLevel: (next, meta) => selectedCalls.push({ next, meta }),
      onUrlSync: () => { urlSyncCount += 1; },
    },
  );

  assert.equal(debugLabelBtn.dataset.vvgLevelSync, "true");
  assert.match(debugLabelBtn.title, /点击全页仅筛选 debug/);
  assert.equal(warnLabelBtn.dataset.vvgLevelSync, "true");
  assert.match(warnLabelBtn.title, /点击全页仅筛选 warning/);
  assert.equal(debugColorBtn.dataset.vvgLevelSync, undefined);
  assert.equal(urlSyncCount, 1);

  const fireClick = (target, extra = {}) => {
    let prevented = false;
    let stopped = false;
    let immediateStopped = false;
    docListeners.get("click:true")?.({
      button: 0,
      target,
      ctrlKey: false,
      metaKey: false,
      shiftKey: false,
      ...extra,
      preventDefault() { prevented = true; },
      stopPropagation() { stopped = true; },
      stopImmediatePropagation() { immediateStopped = true; },
    });
    return { prevented, stopped, immediateStopped };
  };

  assert.deepEqual(fireClick(debugLabelBtn), { prevented: true, stopped: true, immediateStopped: true });
  assert.equal(selectedCalls.at(-1).next, "debug");

  assert.deepEqual(fireClick(warnLabelBtn), { prevented: true, stopped: true, immediateStopped: true });
  assert.equal(selectedCalls.at(-1).next, "warn");

  assert.deepEqual(fireClick(debugColorBtn), { prevented: false, stopped: false, immediateStopped: false });
  assert.deepEqual(fireClick(outsideBtn), { prevented: false, stopped: false, immediateStopped: false });
  assert.equal(selectedCalls.length, 2);

  searchObj = { "var-level": "debug" };
  fireClick(debugLabelBtn);
  assert.equal(selectedCalls.at(-1).next, "$__all");

  fireClick(warnLabelBtn, { ctrlKey: true });
  assert.deepEqual(selectedCalls.at(-1).next, ["warn", "debug"]);

  dispose();
  assert.equal(docListeners.has("click:true"), false);
  assert.equal(winListeners.has("popstate"), false);
  assert.equal(historyListener, null);
}
assert.deepEqual(parseNativeHighlightFilters(undefined), []);
assert.deepEqual(parseNativeHighlightFilters(["", "broken", "|=|x", "file|!=|a", "file|=~|.*", "message|=|"]), []);
assert.deepEqual(parseNativeHighlightFilters(["file|=|/logs/a.log", "file|=|/logs/a.log", "message|=|<script>|中文"]), [
  { key: "file", text: "/logs/a.log" }, { key: "message", text: "<script>|中文" },
]);
assert.deepEqual(parseNativeHighlightFilters("file|=|" + "x".repeat(4097)), []);
assert.equal(parseNativeHighlightFilters(Array.from({ length: 40 }, (_, i) => `file|=|${i}`)).length, 32);
assert.doesNotThrow(() => installNativeFiltersHighlighter({}, {})());
assert.match(panelTemplate.options.afterRender, /disposeNativeHighlights\(\)/);
const nativeFilters = dashboard.templating.list.filter(({name}) => name === "Filters");
assert.equal(nativeFilters.length, 1);
assert.equal(nativeFilters[0].type, "adhoc");
assert.equal(nativeFilters[0].hide, 0);
assert.equal(nativeFilters[0].datasource.uid, "victorialogs-ds");
assert.deepEqual(nativeFilters[0].filters, []);
assert.deepEqual(nativeFilters[0].baseFilters, []);
assert.equal(nativeFilters[0].skipUrlSync, false);
const dashboardPanel = dashboard.panels.find(({ id }) => id === panelTemplate.id);
assert.ok(dashboardPanel, "dashboard must embed the message filter panel");
assert.deepEqual(dashboardPanel.options, panelTemplate.options);
assert.deepEqual(dashboardPanel.gridPos, { h: 4, w: 24, x: 0, y: 0 });
assert.equal(dashboard.panels.some(({ id }) => id === 6), false);
assert.deepEqual(dashboard.panels.find(({ id }) => id === 1).gridPos, {
  h: 4,
  w: 5,
  x: 19,
  y: 5,
});
assert.deepEqual(dashboard.panels.find(({ id }) => id === 2).gridPos, {
  h: 4,
  w: 5,
  x: 19,
  y: 9,
});
assert.deepEqual(dashboard.panels.find(({ id }) => id === 3).gridPos, {
  h: 8,
  w: 19,
  x: 0,
  y: 5,
});
assert.deepEqual(dashboard.panels.find(({ id }) => id === 4).gridPos, {
  h: 20,
  w: 24,
  x: 0,
  y: 15,
});
const errorTopRow = dashboard.panels.find(({ id }) => id === 9);
assert.ok(errorTopRow && errorTopRow.type === "row" && errorTopRow.collapsed === true, "error top row must stay collapsed by default");
assert.deepEqual(errorTopRow.gridPos, { h: 1, w: 24, x: 0, y: 13 });
assert.equal(errorTopRow.panels.length, 1);
assert.equal(errorTopRow.panels[0].id, 10);
assert.ok(errorTopRow.panels[0].targets[0].expr.includes("stats by (container) count() as error_logs"));

const trendPanel = dashboard.panels.find(({ id }) => id === 3);
const trendTarget = trendPanel.targets.find(({ refId }) => refId === "A");
assert.match(trendPanel.description, /联动/);
assert.equal(trendPanel.maxDataPoints, 100);
assert.deepEqual(trendPanel.options.legend, {
  calcs: ["sum"],
  displayMode: "list",
  placement: "bottom",
  showLegend: true,
});
assert.equal(trendPanel.fieldConfig.defaults.custom.axisSoftMin, 0);
assert.equal(trendPanel.fieldConfig.defaults.custom.barWidthFactor, 0.6);
assert.equal(trendPanel.fieldConfig.defaults.custom.drawStyle, "bars");
assert.equal(trendPanel.fieldConfig.defaults.custom.fillOpacity, 80);
assert.equal(trendPanel.fieldConfig.defaults.custom.showPoints, "never");
assert.deepEqual(trendPanel.fieldConfig.defaults.custom.stacking, {
  group: "A",
  mode: "normal",
});
assert.deepEqual(trendPanel.transformations, [
  {
    id: "renameByRegex",
    options: {
      regex: '^\\{"level":"([^"]+)"\\}$',
      renamePattern: "$1",
    },
  },
]);
const streamScope = 'cluster=~"$cluster"';
const streamFilter = `{${streamScope}, namespace in($namespace), container in($service), pod in($pod), level in($level)}`;
assert.equal(
  trendTarget.expr,
  `${streamFilter} _msg:$message \${message_filter_expr:raw}`,
);
assert.equal(trendTarget.queryType, "hits");
assert.equal(trendTarget.supportingQueryType, "logsVolume");
assert.deepEqual(trendTarget.fields, ["level"]);
assert.equal(trendTarget.step, "$__interval");
assert.doesNotMatch(trendTarget.expr, /\|\s*stats/);

for (const [name, defaultValue] of [
  ["message_filter_expr", "*"],
  ["message_filter_state", "eyJ2IjoxLCJsb2dpYyI6IkFORCIsImNvbmRpdGlvbnMiOltdLCJhZHZhbmNlZCI6IioifQ"],
]) {
  const variable = dashboard.templating.list.find((item) => item.name === name);
  assert.ok(variable, `dashboard variable ${name} is required`);
  assert.equal(variable.type, "textbox");
  assert.equal(variable.hide, 2);
  assert.equal(variable.query, defaultValue);
  assert.equal(variable.current.value, defaultValue);
}

for (const [name, label] of [
  ["cluster", "集群或项目"],
  ["service", "服务"],
  ["message", "message"],
]) {
  assert.equal(dashboard.templating.list.find((item) => item.name === name).label, label);
}

const targets = dashboard.panels.flatMap((item) => item.targets ?? []);
const filteredTargets = targets.filter(({ expr }) => expr?.includes("_msg:$message"));
assert.equal(filteredTargets.length, 4);
for (const { expr } of filteredTargets) {
  assert.ok(expr.startsWith(`${streamFilter} `), "every panel must enforce the Stream Filter scope");
  assert.match(expr, /_msg:\$message \$\{message_filter_expr:raw\}/);
}
const panel2 = dashboard.panels.find(({ id }) => id === 2);
assert.ok(panel2.targets[0].expr.includes('{level in("error","critical")}'));
const expectedVariableFilters = new Map([
  ["namespace", `{${streamScope}}`],
  ["service", `{${streamScope}, namespace in($namespace)}`],
  ["pod", `{${streamScope}, namespace in($namespace), container in($service)}`],
]);
const queryVariables = dashboard.templating.list.filter(({ type }) => type === "query");
assert.equal(queryVariables.length, 3);
for (const item of queryVariables) {
  assert.equal(item.query.query, expectedVariableFilters.get(item.name), `${item.name} must use progressive Stream Filter`);
  assert.equal(item.allValue, "*");
}
const levelVar = dashboard.templating.list.find(({ name }) => name === "level");
assert.equal(levelVar.type, "custom");
assert.equal(levelVar.multi, true);
assert.equal(levelVar.includeAll, true);
assert.equal(levelVar.allValue, "*");
assert.ok(levelVar.options.some(({ value }) => value === "debug"));
assert.ok(levelVar.options.some(({ value }) => value === "error"));
const scope = dashboard.templating.list.find(({ name }) => name === "cluster");
assert.deepEqual(scope.options.map(({ value }) => value), ["^$", "^wangda-app$", "^legacy-php$"]);
assert.ok(
  dashboard.panels.find(({id}) => id === 4).targets[0].expr.endsWith(
    " | delete kubernetes.node_labels.*, kubernetes.pod_annotations.*, kubernetes.container_image_id | copy _msg as message",
  ),
);
assert.deepEqual(dashboard.timepicker.refresh_intervals, ["30s", "1m", "5m", "15m"]);
assert.equal(dashboard.links.length, 1);
assert.match(dashboard.links[0].url, /\/explore\?/);

console.log("PASS: VVG message filter and Explore-style Logs volume validate");
