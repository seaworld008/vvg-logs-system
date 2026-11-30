// Links Panel 3 ("日志趋势（按级别）") legend clicks with Grafana's global `var-level` variable.
export function normalizeTrendLegendLevel(rawLabel) {
  const levels = ["critical", "error", "warn", "info", "debug", "trace", "unknown"];
  const aliases = { warning: "warn" };
  const token = String(rawLabel ?? "").trim().toLowerCase();
  const resolved = aliases[token] || token;
  return levels.includes(resolved) ? resolved : null;
}

export function parseSelectedLevels(rawVarLevel) {
  const levels = ["critical", "error", "warn", "info", "debug", "trace", "unknown"];
  if (rawVarLevel === undefined || rawVarLevel === null || rawVarLevel === "" || rawVarLevel === "$__all") {
    return null;
  }
  const list = Array.isArray(rawVarLevel) ? rawVarLevel : [rawVarLevel];
  if (list.length === 0 || list.includes("$__all")) return null;
  const seen = new Set();
  for (const item of list) {
    const normalized = normalizeTrendLegendLevel(item);
    if (normalized) seen.add(normalized);
  }
  const ordered = levels.filter((lvl) => seen.has(lvl));
  return ordered.length > 0 ? ordered : null;
}

export function computeNextLevelSelection(currentSelected, clickedLevel, multiSelect = false) {
  const levels = ["critical", "error", "warn", "info", "debug", "trace", "unknown"];
  const normalized = normalizeTrendLegendLevel(clickedLevel);
  if (!normalized) return null;
  const current = Array.isArray(currentSelected) ? currentSelected : null;
  if (!multiSelect) {
    if (current && current.length === 1 && current[0] === normalized) return "$__all";
    return normalized;
  }
  const base = new Set(current === null ? levels : current);
  if (base.has(normalized)) {
    base.delete(normalized);
  } else {
    base.add(normalized);
  }
  const next = levels.filter((lvl) => base.has(lvl));
  if (next.length === 0 || next.length >= levels.length) return "$__all";
  if (next.length === 1) return next[0];
  return next;
}

export function formatActiveLevelChip(selectedLevels, presets) {
  if (!Array.isArray(selectedLevels) || selectedLevels.length === 0) return "";
  const selectedSet = new Set(selectedLevels);
  for (const presetValue of Object.values(presets || {})) {
    if (
      Array.isArray(presetValue) &&
      presetValue.length === selectedSet.size &&
      presetValue.every((lvl) => selectedSet.has(lvl))
    ) {
      return "";
    }
  }
  return "当前: " + selectedLevels.join(", ") + " ×";
}

export function installTrendLegendLevelSync(context, host, callbacks) {
  const doc = host?.ownerDocument;
  const win = doc?.defaultView;
  if (!doc || !win) return () => {};

  const trendPanelSelector = '[data-testid="timeseries-panel-3"], [data-testid="data-testid Panel header 日志趋势（按级别）"]';
  const legendContainerSelector = '[data-testid="data-testid viz-layout-legend"]';
  let timer;
  let stopped = false;
  let lastSearch = win.location?.search || "";

  const resolveLegendButton = (target) => {
    const button = target?.closest?.("button");
    if (!button) return null;
    if (button.closest?.('[data-testid="series-icon"]') || /^Edit color\b/i.test(button.getAttribute?.("aria-label") || "")) {
      return null;
    }
    const legend = button.closest?.(legendContainerSelector);
    if (!legend) return null;
    const panel = legend.closest?.(trendPanelSelector);
    if (!panel) return null;

    const rawText = button.textContent || "";
    let level = normalizeTrendLegendLevel(rawText);
    if (!level) {
      const seriesRow = button.closest?.('[data-testid^="data-testid VizLegend series "]');
      const attr = seriesRow?.getAttribute?.("data-testid") || "";
      level = normalizeTrendLegendLevel(attr.replace(/^data-testid VizLegend series\s+/i, ""));
    }
    if (!level) return null;
    const displayLabel = String(rawText || level).trim() || level;
    return { button, level, displayLabel };
  };

  const annotateLegendButtons = () => {
    const panel = doc.querySelector(trendPanelSelector);
    const legend = panel?.querySelector?.(legendContainerSelector);
    if (!legend) return;
    const selected = parseSelectedLevels((context.grafana?.locationService?.getSearchObject?.() || {})["var-level"]);
    for (const btn of legend.querySelectorAll("button")) {
      const resolved = resolveLegendButton(btn);
      if (!resolved) continue;
      resolved.button.dataset.vvgLevelSync = "true";
      const isSoleSelected = Boolean(selected && selected.length === 1 && selected[0] === resolved.level);
      resolved.button.title = isSoleSelected
        ? "当前全页已仅筛选 " + resolved.displayLabel + "，再次点击恢复全部级别（也可通过顶部「级别」切换）"
        : "点击全页仅筛选 " + resolved.displayLabel + "（与顶部「级别」联动；Ctrl+点击可多选）";
    }
  };

  const sync = () => {
    if (stopped) return;
    lastSearch = win.location?.search || "";
    annotateLegendButtons();
    callbacks?.onUrlSync?.();
  };

  const scheduleSync = () => {
    if (stopped) return;
    if (timer !== undefined) win.clearTimeout(timer);
    timer = win.setTimeout(() => {
      timer = undefined;
      sync();
    }, 60);
  };

  const handleLegendClick = (event) => {
    if (stopped || (typeof event.button === "number" && event.button !== 0)) return;
    const resolved = resolveLegendButton(event.target);
    if (!resolved) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation?.();
    const currentSelected = parseSelectedLevels((context.grafana?.locationService?.getSearchObject?.() || {})["var-level"]);
    const multiSelect = Boolean(event.ctrlKey || event.metaKey || event.shiftKey);
    const nextValue = computeNextLevelSelection(currentSelected, resolved.level, multiSelect);
    if (nextValue !== null) {
      callbacks?.onSelectLevel?.(nextValue, {
        clickedLevel: resolved.level,
        displayLabel: resolved.displayLabel,
        multiSelect,
      });
    }
  };

  const handlePopstate = () => scheduleSync();

  doc.addEventListener("click", handleLegendClick, true);
  win.addEventListener("popstate", handlePopstate);
  const unlistenHistory = context.grafana?.locationService?.getHistory?.()?.listen?.(() => scheduleSync());

  let observer;
  if (win.MutationObserver) {
    const root = doc.querySelector("main") || doc.body;
    if (root) {
      observer = new win.MutationObserver((mutations) => {
        if (stopped || (host && host.isConnected === false)) return;
        const searchChanged = (win.location?.search || "") !== lastSearch;
        const legendTouched = mutations.some(({ target, addedNodes, removedNodes }) => {
          const el = target?.nodeType === 1 ? target : target?.parentElement;
          if (el?.closest?.(legendContainerSelector) || el?.closest?.(trendPanelSelector)) return true;
          return [...addedNodes, ...removedNodes].some(
            (node) =>
              node?.nodeType === 1 &&
              (node.matches?.(trendPanelSelector) ||
                node.matches?.(legendContainerSelector) ||
                node.querySelector?.(legendContainerSelector)),
          );
        });
        if (searchChanged || legendTouched) scheduleSync();
      });
      observer.observe(root, { childList: true, subtree: true });
    }
  }

  sync();

  return () => {
    stopped = true;
    if (timer !== undefined) win.clearTimeout(timer);
    if (observer) observer.disconnect();
    if (typeof unlistenHistory === "function") unlistenHistory();
    doc.removeEventListener("click", handleLegendClick, true);
    win.removeEventListener("popstate", handlePopstate);
  };
}

export const trendLegendLevelSyncScript = [
  normalizeTrendLegendLevel.toString(),
  parseSelectedLevels.toString(),
  computeNextLevelSelection.toString(),
  formatActiveLevelChip.toString(),
  installTrendLegendLevelSync.toString(),
].join("\n\n");
