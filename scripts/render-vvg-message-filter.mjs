import { enableCatalog } from "./lib/vvg-service-catalog.mjs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { nativeFilterHighlightScript } from "./lib/native-filter-highlight.mjs";
import { trendLegendLevelSyncScript } from "./lib/trend-legend-level-sync.mjs";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const dashboardPath = resolve(root, "docker-compose/grafana/dashboards/vvg-log-search.json");
const panelPath = resolve(root, "docker-compose/grafana/panel-templates/vvg-message-filter-panel.json");
const emptyState = "eyJ2IjoxLCJsb2dpYyI6IkFORCIsImNvbmRpdGlvbnMiOltdLCJhZHZhbmNlZCI6IioifQ";

const content = `
<div class="vvg-message-filter">
  <div class="vvg-filter-top">
    <span class="vvg-filter-label">组合方式</span>
    <div class="vvg-logic" role="group" aria-label="message 条件组合方式">
      <button type="button" data-logic="AND" aria-pressed="true">全部满足（AND）</button>
      <button type="button" data-logic="OR" aria-pressed="false">任一满足（OR）</button>
    </div>
    <span class="vvg-filter-summary" aria-live="polite">0 个条件</span>
    <span class="vvg-filter-sep" aria-hidden="true"></span>
    <span class="vvg-filter-label">级别</span>
    <div class="vvg-level-presets" role="group" aria-label="日志级别快捷筛选">
      <button type="button" data-level-preset="no-debug" aria-pressed="false">排除 Debug</button>
      <button type="button" data-level-preset="error-warn" aria-pressed="false">仅看 Error/Warn</button>
      <button type="button" data-level-preset="all" aria-pressed="true">全部级别</button>
    </div>
    <button type="button" class="vvg-level-chip" data-action="clear-level" aria-label="清除级别筛选，恢复全部级别" hidden></button>
    <div class="vvg-filter-actions">
      <button type="button" class="vvg-button vvg-button-secondary" data-action="add">+ 添加条件</button>
      <button type="button" class="vvg-button vvg-button-secondary" data-action="reset">重置</button>
      <button type="button" class="vvg-button vvg-button-primary" data-action="apply">应用过滤</button>
    </div>
  </div>
  <div class="vvg-filter-rows" aria-label="message 过滤条件"></div>
  <details class="vvg-filter-advanced">
    <summary>高级 LogsQL（可选，Ctrl+Enter 应用）</summary>
    <textarea rows="2" aria-label="高级 LogsQL 过滤表达式" spellcheck="false">*</textarea>
  </details>
</div>
`.trim().replace(/\r\n/g, "\n");

const styles = `
.vvg-message-filter {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 6px;
  height: 100%;
  min-height: 0;
  overflow: auto;
  padding: 2px 4px 4px;
  color: inherit;
  font-size: 13px;
}
.vvg-message-filter * { box-sizing: border-box; }
.vvg-filter-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-height: 32px;
}
.vvg-filter-label { font-weight: 600; }
.vvg-filter-summary { color: rgba(204, 204, 220, 0.72); font-size: 12px; }
.vvg-filter-sep {
  width: 1px;
  height: 18px;
  background: rgba(204, 204, 220, 0.18);
}
.vvg-logic,
.vvg-level-presets {
  display: inline-flex;
  overflow: hidden;
  border: 1px solid rgba(204, 204, 220, 0.22);
  border-radius: 4px;
}
.vvg-logic button,
.vvg-level-presets button,
.vvg-button,
.vvg-condition-row button {
  min-height: 30px;
  border: 0;
  color: inherit;
  cursor: pointer;
  font: inherit;
}
.vvg-logic button,
.vvg-level-presets button {
  padding: 0 10px;
  background: transparent;
  border-right: 1px solid rgba(204, 204, 220, 0.22);
}
.vvg-logic button:last-child,
.vvg-level-presets button:last-child { border-right: 0; }
.vvg-logic button[aria-pressed="true"],
.vvg-level-presets button[aria-pressed="true"] { background: rgba(50, 116, 217, 0.28); }
.vvg-level-chip {
  min-height: 30px;
  padding: 0 10px;
  border: 1px solid rgba(87, 148, 242, 0.55);
  border-radius: 4px;
  background: rgba(50, 116, 217, 0.22);
  color: inherit;
  cursor: pointer;
  font: inherit;
  font-size: 12px;
}
.vvg-level-chip[hidden] { display: none; }
.vvg-filter-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 112px;
  min-height: 0;
  overflow-y: auto;
  padding-right: 3px;
}
.vvg-filter-rows:empty { display: none; }
.vvg-condition-row {
  display: grid;
  grid-template-columns: 72px minmax(136px, 160px) minmax(180px, 1fr);
  align-items: center;
  gap: 8px;
  width: 100%;
}
.vvg-condition-row select,
.vvg-condition-row input,
.vvg-filter-advanced textarea {
  width: 100%;
  min-width: 0;
  border: 1px solid rgba(204, 204, 220, 0.22);
  border-radius: 4px;
  background: rgba(17, 18, 23, 0.36);
  color: inherit;
  font: inherit;
  outline: none;
}
.vvg-condition-row select,
.vvg-condition-row input { height: 30px; padding: 0 9px; }
.vvg-condition-row select:focus,
.vvg-condition-row input:focus,
.vvg-filter-advanced textarea:focus { border-color: #5794f2; }
.vvg-condition-row button {
  border: 1px solid rgba(224, 47, 68, 0.48);
  border-radius: 4px;
  background: rgba(224, 47, 68, 0.14);
  color: #ff7383;
  padding: 0 10px;
}
.vvg-filter-advanced summary { cursor: pointer; font-weight: 600; line-height: 24px; font-size: 12px; }
.vvg-filter-advanced textarea { min-height: 52px; padding: 7px 9px; resize: vertical; }
.vvg-filter-actions { display: flex; align-items: center; gap: 6px; min-height: 30px; margin-left: auto; }
.vvg-button { border-radius: 4px; padding: 0 12px; }
.vvg-button-secondary {
  border: 1px solid rgba(204, 204, 220, 0.22);
  background: rgba(204, 204, 220, 0.08);
}
.vvg-button-primary { background: #3274d9; color: #fff; }
.vvg-button:hover,
.vvg-logic button:hover,
.vvg-level-presets button:hover,
.vvg-level-chip:hover,
.vvg-condition-row button:hover { filter: brightness(1.12); }
.vvg-message-filter button:focus-visible,
.vvg-message-filter input:focus-visible,
.vvg-message-filter select:focus-visible,
.vvg-message-filter textarea:focus-visible { outline: 2px solid #5794f2; outline-offset: 1px; }
@media (max-width: 900px) {
  .vvg-filter-actions { margin-left: 0; }
}
@media (max-width: 720px) {
  .vvg-condition-row { grid-template-columns: 72px minmax(0, 1fr); }
  .vvg-condition-row input { grid-column: 1 / -1; }
  .vvg-filter-actions { flex-wrap: wrap; }
}
`.trim().replace(/\r\n/g, "\n");

const afterRender = String.raw`
// VVG_BUILDER_START
function buildVvgMessageFilter(logic, conditions, advanced = "*") {
  if (!Array.isArray(conditions)) throw new Error("message 条件格式无效");
  if (conditions.length > 20) throw new Error("最多支持 20 个 message 条件");
  if (logic !== "AND" && logic !== "OR") throw new Error("组合方式必须是 AND 或 OR");

  const filters = conditions.map((condition) => {
    const op = condition.operator;
    if (op !== "include" && op !== "word_include" && op !== "exclude" && op !== "word_exclude") {
      throw new Error("条件方式必须是包含、精确词、不包含或排除词");
    }
    const value = String(condition.value ?? "")
      .replace(/\0/g, "")
      .replace(/\r?\n/g, " ")
      .trim();
    if (!value) throw new Error("message 条件内容不能为空");
    const escaped = value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
    const prefix = op === "exclude" || op === "word_exclude" ? "-" : "";
    const wrapped = op === "word_include" || op === "word_exclude"
      ? '"' + escaped + '"'
      : '*"' + escaped + '"*';
    return prefix + "_msg:" + wrapped;
  });

  const advancedFilter = String(advanced || "*").trim() || "*";
  if (/[|\r\n\0]/.test(advancedFilter)) {
    throw new Error("高级过滤只允许 LogsQL 过滤条件，不能包含管道、换行或 NUL");
  }
  const generated =
    filters.length === 0
      ? "*"
      : logic === "OR" && filters.length > 1
        ? "(" + filters.join(" OR ") + ")"
        : filters.join(" ");

  if (advancedFilter === "*") return generated;
  if (generated === "*") return advancedFilter;
  return "(" + generated + ") (" + advancedFilter + ")";
}
// VVG_BUILDER_END

const EMPTY_STATE = "${emptyState}";
const LEVEL_PRESETS = {
  "no-debug": ["critical", "error", "warn", "info", "unknown"],
  "error-warn": ["critical", "error", "warn"],
  all: "$__all",
};
${nativeFilterHighlightScript}
${trendLegendLevelSyncScript}
const host = context.element.matches && context.element.matches(".vvg-message-filter")
  ? context.element
  : context.element.querySelector(".vvg-message-filter");
if (!host) return;
const disposeNativeHighlights = installNativeFiltersHighlighter(context, host, buildVvgMessageFilter);

const rowsHost = host.querySelector(".vvg-filter-rows");
const summary = host.querySelector(".vvg-filter-summary");
const advancedInput = host.querySelector(".vvg-filter-advanced textarea");
const logicButtons = Array.from(host.querySelectorAll("[data-logic]"));
const levelPresetButtons = Array.from(host.querySelectorAll("[data-level-preset]"));
const levelChip = host.querySelector(".vvg-level-chip");

const decodeState = (encoded) => {
  const normalized = String(encoded || EMPTY_STATE).replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=");
  const bytes = Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
};
const encodeState = (value) => {
  const bytes = new TextEncoder().encode(JSON.stringify(value));
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
};
const normalizeOperator = (operator) =>
  ["include", "word_include", "exclude", "word_exclude"].includes(operator) ? operator : "include";
const cleanCondition = (condition) => ({
  operator: normalizeOperator(condition.operator),
  value: String(condition.value ?? "").replace(/\0/g, "").replace(/\r?\n/g, " ").trim(),
});
let state = { v: 1, logic: "AND", conditions: [], advanced: "*" };
try {
  const encoded = context.grafana.replaceVariables("$" + "{message_filter_state:raw}");
  const parsed = decodeState(encoded);
  if (parsed && parsed.v === 1 && Array.isArray(parsed.conditions)) {
    state = {
      v: 1,
      logic: parsed.logic === "OR" ? "OR" : "AND",
      conditions: parsed.conditions.slice(0, 20).map(cleanCondition),
      advanced: String(parsed.advanced || "*"),
    };
  }
} catch (_error) {
  state = decodeState(EMPTY_STATE);
}

const renderLevelPresets = (overrideSelection) => {
  const rawSelection =
    overrideSelection !== undefined
      ? overrideSelection
      : (context.grafana.locationService.getSearchObject?.() || {})["var-level"];
  const selected = parseSelectedLevels(rawSelection);
  const selectedSet = selected ? new Set(selected) : null;
  levelPresetButtons.forEach((button) => {
    const key = button.dataset.levelPreset;
    let active = false;
    if (LEVEL_PRESETS[key] === "$__all") {
      active = selectedSet === null;
    } else if (selectedSet && selectedSet.size === LEVEL_PRESETS[key].length) {
      active = LEVEL_PRESETS[key].every((lvl) => selectedSet.has(lvl));
    }
    button.setAttribute("aria-pressed", String(active));
  });
  if (levelChip) {
    const chipText = formatActiveLevelChip(selected, LEVEL_PRESETS);
    levelChip.textContent = chipText;
    levelChip.hidden = !chipText;
  }
};
const renderLogic = () => {
  logicButtons.forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.logic === state.logic));
  });
};
const renderRows = () => {
  rowsHost.replaceChildren();
  state.conditions.forEach((condition, index) => {
    const row = document.createElement("div");
    row.className = "vvg-condition-row";
    row.dataset.rowIndex = String(index);

    const operator = document.createElement("select");
    operator.setAttribute("aria-label", "第 " + (index + 1) + " 条条件方式");
    operator.dataset.field = "operator";
    [
      ["include", "包含（模糊）"],
      ["word_include", "精确词（快）"],
      ["exclude", "不包含（模糊）"],
      ["word_exclude", "排除词（快）"],
    ].forEach((entry) => {
      const option = document.createElement("option");
      option.value = entry[0];
      option.textContent = entry[1];
      operator.append(option);
    });
    operator.value = condition.operator;

    const input = document.createElement("input");
    input.type = "text";
    input.value = condition.value;
    input.placeholder = "输入关键词（按 Enter 直接应用；中文用模糊，ID/英文可用精确词）";
    input.setAttribute("aria-label", "第 " + (index + 1) + " 条 message 内容");
    input.dataset.field = "value";

    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "删除";
    remove.dataset.action = "delete";
    remove.setAttribute("aria-label", "删除第 " + (index + 1) + " 条条件");

    row.append(remove, operator, input);
    rowsHost.append(row);
  });
  summary.textContent = state.conditions.length + " 个条件";
};
const render = () => {
  renderLogic();
  renderLevelPresets();
  renderRows();
  advancedInput.value = state.advanced || "*";
};

const nextRefreshExpression = (expression) => {
  const search = context.grafana.locationService.getSearchObject?.() || {};
  const current = search["var-message_filter_expr"];
  return current === expression ? "(" + expression + ")" : expression;
};

const refreshSlidingRangeInPlace = () => {
  const range = context.grafana.timeRange;
  const rawFrom = range?.raw?.from;
  const rawTo = range?.raw?.to;
  const slidingFrom = /^now(?:[+-]\d+(?:ms|s|m|h|d|w|M|y))?$/;
  const currentTo = /^now(?:[+-]0s)?$/;
  if (
    typeof rawFrom !== "string" ||
    typeof rawTo !== "string" ||
    !slidingFrom.test(rawFrom) ||
    !currentTo.test(rawTo) ||
    typeof range.from?.add !== "function" ||
    typeof range.to?.add !== "function"
  ) {
    return false;
  }

  const delta = Date.now() - range.to.valueOf();
  if (delta > 0) {
    range.from.add(delta, "milliseconds");
    range.to.add(delta, "milliseconds");
  }
  return true;
};

const isRelativeRange = () => {
  const raw = context.grafana.timeRange?.raw || {};
  return [raw.from, raw.to].some((value) => typeof value === "string" && value.includes("now"));
};

const commitQueryParams = (params) => {
  const refreshedInPlace = refreshSlidingRangeInPlace();
  context.grafana.locationService.partial(params, true);
  if (!refreshedInPlace && isRelativeRange()) context.grafana.refresh();
};

const applyLevelSelection = (nextValue, notice) => {
  renderLevelPresets(nextValue);
  commitQueryParams({ "var-level": nextValue });
  if (notice) context.grafana.notifySuccess(["日志级别筛选", notice]);
};

const applyFilters = () => {
  try {
    const expression = buildVvgMessageFilter(state.logic, state.conditions, state.advanced);
    const normalized = {
      v: 1,
      logic: state.logic,
      conditions: state.conditions.map(cleanCondition),
      advanced: String(state.advanced || "*").trim() || "*",
    };
    commitQueryParams({
      "var-message_filter_expr": nextRefreshExpression(expression),
      "var-message_filter_state": encodeState(normalized),
    });
    context.grafana.notifySuccess(["message 条件过滤器", "过滤条件已应用"]);
  } catch (error) {
    context.grafana.notifyError(["message 条件过滤器", error.message]);
  }
};

const handleClick = (event) => {
  const target = event.target.closest("button");
  if (!target || !host.contains(target)) return;
  if (target.dataset.logic) {
    state.logic = target.dataset.logic === "OR" ? "OR" : "AND";
    renderLogic();
    return;
  }
  if (target.dataset.levelPreset) {
    const key = target.dataset.levelPreset;
    const preset = LEVEL_PRESETS[key];
    if (!preset) return;
    applyLevelSelection(preset, "已切换至「" + target.textContent + "」");
    return;
  }
  if (target.dataset.action === "clear-level") {
    applyLevelSelection("$__all", "已恢复全部级别");
    return;
  }
  if (target.dataset.action === "add") {
    if (state.conditions.length >= 20) {
      context.grafana.notifyError(["message 条件过滤器", "最多支持 20 个 message 条件"]);
      return;
    }
    state.conditions.push({ operator: "include", value: "" });
    renderRows();
    const inputs = rowsHost.querySelectorAll('input[data-field="value"]');
    if (inputs.length) inputs[inputs.length - 1].focus();
    return;
  }
  if (target.dataset.action === "delete") {
    const row = target.closest(".vvg-condition-row");
    state.conditions.splice(Number(row.dataset.rowIndex), 1);
    renderRows();
    return;
  }
  if (target.dataset.action === "reset") {
    state = { v: 1, logic: "AND", conditions: [], advanced: "*" };
    render();
    commitQueryParams({
      "var-message_filter_expr": nextRefreshExpression("*"),
      "var-message_filter_state": EMPTY_STATE,
    });
    context.grafana.notifySuccess(["message 条件过滤器", "过滤条件已重置"]);
    return;
  }
  if (target.dataset.action === "apply") {
    applyFilters();
  }
};
const handleInput = (event) => {
  if (event.target === advancedInput) {
    state.advanced = event.target.value;
    return;
  }
  const row = event.target.closest(".vvg-condition-row");
  if (!row || !event.target.dataset.field) return;
  const condition = state.conditions[Number(row.dataset.rowIndex)];
  if (event.target.dataset.field === "operator") condition.operator = event.target.value;
  if (event.target.dataset.field === "value") condition.value = event.target.value;
};
const handleKeydown = (event) => {
  if (event.key !== "Enter" || event.isComposing) return;
  if (event.target === advancedInput && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    applyFilters();
    return;
  }
  if (event.target.matches?.('.vvg-condition-row input[data-field="value"]')) {
    event.preventDefault();
    applyFilters();
  }
};

host.addEventListener("click", handleClick);
host.addEventListener("input", handleInput);
host.addEventListener("change", handleInput);
host.addEventListener("keydown", handleKeydown);
render();
const disposeTrendLegendSync = installTrendLegendLevelSync(context, host, {
  onSelectLevel: (nextValue, meta) => {
    const notice = nextValue === "$__all"
      ? "已恢复全部级别"
      : Array.isArray(nextValue)
        ? "已多选级别：" + nextValue.join(", ")
        : "已联动全页筛选级别：" + (meta?.clickedLevel || nextValue);
    applyLevelSelection(nextValue, notice);
  },
  onUrlSync: () => renderLevelPresets(),
});

return () => {
  disposeTrendLegendSync();
  disposeNativeHighlights();
  host.removeEventListener("click", handleClick);
  host.removeEventListener("input", handleInput);
  host.removeEventListener("change", handleInput);
  host.removeEventListener("keydown", handleKeydown);
};
`.trim().replace(/\r\n/g, "\n");

const panel = {
  datasource: { type: "datasource", uid: "grafana" },
  fieldConfig: { defaults: {}, overrides: [] },
  gridPos: { h: 4, w: 24, x: 0, y: 0 },
  id: 8,
  options: {
    afterRender,
    content,
    contentPartials: [],
    defaultContent: content,
    editor: { format: "auto", height: 240, language: "html" },
    editors: ["afterRender", "styles"],
    externalScripts: [],
    externalStyles: [],
    helpers: "",
    renderMode: "allRows",
    styles,
    wrap: false,
  },
  pluginVersion: "6.3.1",
  targets: [{ datasource: { type: "datasource", uid: "grafana" }, refId: "A" }],
  title: "message 多条件过滤（中文模糊 / 精确词 / 快捷级别）",
  type: "marcusolsson-dynamictext-panel",
};

const streamScope = 'cluster=~"$cluster"';
const streamFilter = `{${streamScope}, namespace in($namespace), container in($service), pod in($pod), level in($level)}`;

const grafanaVersion = "13.4.0";
const errorTopPanel = {
  datasource: { type: "victoriametrics-logs-datasource", uid: "victorialogs-ds" },
  fieldConfig: {
    defaults: {
      color: { mode: "thresholds" },
      mappings: [],
      thresholds: {
        mode: "absolute",
        steps: [
          { color: "#EAB839", value: null },
          { color: "#E24D42", value: 10 },
        ],
      },
      unit: "short",
    },
    overrides: [],
  },
  gridPos: { h: 6, w: 24, x: 0, y: 14 },
  id: 10,
  options: {
    displayMode: "gradient",
    minVizHeight: 16,
    minVizWidth: 8,
    namePlacement: "auto",
    orientation: "horizontal",
    reduceOptions: { calcs: ["lastNotNull"], fields: "", values: false },
    showUnfilled: true,
    sizing: "auto",
    valueMode: "color",
  },
  pluginVersion: grafanaVersion,
  targets: [
    {
      datasource: { type: "victoriametrics-logs-datasource", uid: "victorialogs-ds" },
      editorMode: "code",
      expr: `${streamFilter} {level in("error","critical")} _msg:$message \${message_filter_expr:raw} | stats by (container) count() as error_logs | sort by (error_logs) desc | limit 10`,
      legendFormat: "{{container}}",
      queryType: "stats",
      refId: "A",
    },
  ],
  title: "报错服务 Top 10（error / critical）",
  type: "bargauge",
};

const errorTopRow = {
  collapsed: true,
  gridPos: { h: 1, w: 24, x: 0, y: 13 },
  id: 9,
  panels: [errorTopPanel],
  title: "报错服务 Top 10（点击展开，默认不查询）",
  type: "row",
};

const dashboard = JSON.parse(await readFile(dashboardPath, "utf8"));
dashboard.panels = dashboard.panels.filter(({ id }) => ![panel.id, 6, 9, 10].includes(id));
dashboard.panels.unshift(panel);

const compactLayout = new Map([
  [8, { h: 4, w: 24, x: 0, y: 0 }],
  [5, { h: 1, w: 24, x: 0, y: 4 }],
  [1, { h: 4, w: 5, x: 19, y: 5 }],
  [2, { h: 4, w: 5, x: 19, y: 9 }],
  [3, { h: 8, w: 19, x: 0, y: 5 }],
  [7, { h: 1, w: 24, x: 0, y: 14 }],
  [4, { h: 20, w: 24, x: 0, y: 15 }],
]);
dashboard.panels = dashboard.panels.map((item) => ({
  ...item,
  ...([1, 2, 3, 4].includes(item.id) ? { pluginVersion: grafanaVersion } : {}),
  gridPos: compactLayout.get(item.id) ?? item.gridPos,
  title: item.id === 5 ? "日志概览与趋势" : item.title,
}));
const row7Index = dashboard.panels.findIndex(({ id }) => id === 7);
if (row7Index < 0) throw new Error("VVG log detail row (id=7) is missing");
dashboard.panels.splice(row7Index, 0, errorTopRow);

const variable = (name, value) => ({
  current: { selected: false, text: value, value },
  hide: 2,
  label: "",
  name,
  options: [],
  query: value,
  skipUrlSync: false,
  type: "textbox",
});
dashboard.templating.list = dashboard.templating.list.filter(
  ({ name }) => !["message_filter_expr", "message_filter_state", "Filters"].includes(name),
);
dashboard.templating.list.push({
  name: "Filters",
  label: "Filters",
  description: "等值条件在匹配位置高亮；message/_msg 高亮正文，file 等字段在展开详情中高亮。排除和正则条件只过滤，不着色。",
  type: "adhoc",
  datasource: { type: "victoriametrics-logs-datasource", uid: "victorialogs-ds" },
  filters: [],
  baseFilters: [],
  allowCustomValue: true,
  hide: 0,
  skipUrlSync: false,
});
dashboard.templating.list.push(variable("message_filter_expr", "*"));
dashboard.templating.list.push(variable("message_filter_state", emptyState));
const compactVariableLabels = new Map([
  ["cluster", "集群或项目"],
  ["service", "服务"],
  ["message", "message"],
]);
dashboard.templating.list = dashboard.templating.list.map((item) => ({
  ...item,
  label: compactVariableLabels.get(item.name) ?? item.label,
}));

// Empty cluster is the existing CCE stream contract; projects have explicit labels.
const scopes = JSON.parse(await readFile(resolve(root, "docker-compose/grafana/project-scopes.json"), "utf8"));
const scopeOptions = scopes.map((scope, index) => {
  if (!/^[a-z][a-z0-9-]{1,62}$/.test(scope.id) || typeof scope.name !== "string" || /[,:\n]/.test(scope.name)) {
    throw new Error("Invalid project scope registry entry");
  }
  return { text: scope.name, value: scope.kind === "legacy-cluster" ? "^$" : `^${scope.id}$`, selected: index === 0 };
});
const clusterVariable = dashboard.templating.list.find(({ name }) => name === "cluster");
Object.assign(clusterVariable, {
  description: "CCE 兼容无 cluster 字段的既有日志；项目使用独立 cluster 标签。",
  current: { selected: true, text: "生产 CCE", value: "^$" },
  options: scopeOptions,
  query: scopeOptions.map(({ text, value }) => `${text} : ${value}`).join(", "),
});
const staticLevels = ["critical", "error", "warn", "info", "debug", "trace", "unknown"];
const levelIndex = dashboard.templating.list.findIndex(({ name }) => name === "level");
if (levelIndex < 0) throw new Error("VVG level variable is missing");
dashboard.templating.list[levelIndex] = {
  allValue: "*",
  current: { selected: true, text: ["All"], value: ["$__all"] },
  description: "日志级别，可多选；静态列表避免触发后端扫描，先选 error 也能再拉长时间范围。",
  hide: 0,
  includeAll: true,
  label: "级别",
  multi: true,
  name: "level",
  options: [
    { selected: true, text: "All", value: "$__all" },
    ...staticLevels.map((lvl) => ({ selected: false, text: lvl, value: lvl })),
  ],
  query: staticLevels.join(", "),
  skipUrlSync: false,
  type: "custom",
};

const queryVariableFilters = new Map([
  ["namespace", `{${streamScope}}`],
  ["service", `{${streamScope}, namespace in($namespace)}`],
  ["pod", `{${streamScope}, namespace in($namespace), container in($service)}`],
]);
for (const item of dashboard.templating.list) {
  if (item.type !== "query") continue;
  const queryExpr = queryVariableFilters.get(item.name);
  if (!queryExpr) throw new Error(`Unexpected query variable: ${item.name}`);
  item.query.query = queryExpr;
}
dashboard.templating.list.find(({ name }) => name === "namespace").label = "命名空间/类型";
dashboard.templating.list.find(({ name }) => name === "pod").label = "Pod/主机";
dashboard.templating.list.find(({ name }) => name === "message").description =
  "快速词/短语匹配并高亮（英文、ID、异常名优先，比下方子串快 2~50 倍）；中文模糊搜索请用下方多条件；* 表示全部。";

const trendPanel = dashboard.panels.find(({ id }) => id === 3);
if (!trendPanel) throw new Error("VVG log volume panel is missing");
trendPanel.description =
  "按级别统计日志趋势；点击底部图例（如 debug / error / warning）会与顶部「级别」联动全页筛选，再次点击恢复全部，Ctrl+点击支持多选；拖动柱图可框选放大时间范围。";
trendPanel.maxDataPoints = 100;
trendPanel.options = {
  ...trendPanel.options,
  legend: {
    calcs: ["sum"],
    displayMode: "list",
    placement: "bottom",
    showLegend: true,
  },
};
trendPanel.fieldConfig.defaults.custom = {
  ...trendPanel.fieldConfig.defaults.custom,
  axisSoftMin: 0,
  barWidthFactor: 0.6,
  drawStyle: "bars",
  fillOpacity: 80,
  showPoints: "never",
  stacking: { group: "A", mode: "normal" },
};
trendPanel.transformations = [
  {
    id: "renameByRegex",
    options: {
      regex: '^\\{"level":"([^"]+)"\\}$',
      renamePattern: "$1",
    },
  },
];

const trendTarget = trendPanel.targets?.find(({ refId }) => refId === "A");
if (!trendTarget) throw new Error("VVG log volume query is missing");
Object.assign(trendTarget, {
  expr: `${streamFilter} _msg:$message \${message_filter_expr:raw}`,
  fields: ["level"],
  legendFormat: "{{level}}",
  queryType: "hits",
  step: "$__interval",
  supportingQueryType: "logsVolume",
});

const panelExpressions = new Map([
  [1, `${streamFilter} _msg:$message \${message_filter_expr:raw} | stats count() as matching_logs`],
  [2, `${streamFilter} {level in("error","critical")} _msg:$message \${message_filter_expr:raw} | stats count() as error_logs`],
  [3, `${streamFilter} _msg:$message \${message_filter_expr:raw}`],
  [4, `${streamFilter} _msg:$message \${message_filter_expr:raw} | delete kubernetes.node_labels.*, kubernetes.pod_annotations.*, kubernetes.container_image_id | copy _msg as message`],
]);
for (const item of dashboard.panels) {
  const expr = panelExpressions.get(item.id);
  if (!expr) continue;
  for (const target of item.targets ?? []) {
    if (!target.expr?.includes("_msg:$message")) continue;
    target.expr = expr;
  }
}
dashboard.timepicker = {
  ...dashboard.timepicker,
  refresh_intervals: ["30s", "1m", "5m", "15m"],
};
dashboard.links = [
  {
    asDropdown: false,
    icon: "external link",
    includeVars: false,
    keepTime: false,
    tags: [],
    targetBlank: true,
    title: "在 Explore 中深度分析",
    tooltip: "保留当前时间范围与集群，进入 Explore 使用 Drilldown / 增量直方图 / Show Context",
    type: "link",
    url: '/explore?schemaVersion=1&panes=%7B%22vvg%22%3A%7B%22datasource%22%3A%22victorialogs-ds%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22expr%22%3A%22%7Bcluster%3D~%5C%22${cluster:percentencode}%5C%22%7D%22%2C%22queryType%22%3A%22instant%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22${__from}%22%2C%22to%22%3A%22${__to}%22%7D%7D%7D',
  },
];
dashboard.version = 23;

const flag = process.argv.indexOf("--catalog-dir");
const output = flag === -1 ? null : process.argv[flag+1];
if (flag !== -1 && !output) throw Error("--catalog-dir requires an output directory");
if (output) enableCatalog(dashboard);
const targetPanel = output ? resolve(output,"vvg-message-filter-panel.json") : panelPath;
const targetDashboard = output ? resolve(output,"vvg-log-search.json") : dashboardPath;
await mkdir(dirname(targetPanel), { recursive: true });
await writeFile(targetPanel, JSON.stringify(panel,null,2) + "\n", "utf8");
await writeFile(targetDashboard, JSON.stringify(dashboard,null,2) + "\n", "utf8");
console.log("Rendered VVG version", dashboard.version);
