// The VictoriaLogs variable provider caches absolute ranges by query and timestamps.
// Change only the catalog cache key on a manual fixed-range refresh.
const hook = "const onCatalogRefresh = (event) => {\n  if (!event.target?.closest?.('[data-testid=\"data-testid RefreshPicker run button\"]')) return;\n  const raw = context.grafana.timeRange?.raw || {};\n  if ([raw.from, raw.to].some(v => typeof v === \"string\" && v.includes(\"now\"))) return;\n  context.grafana.locationService.partial({ \"var-catalog_epoch\": String(Date.now()) }, true);\n};\ndocument.addEventListener(\"click\", onCatalogRefresh, true);\n";

export function enableCatalog(dashboard) {
  const vars = dashboard.templating.list;
  const descriptions = {
  "namespace": "当前项目在日志保留期内的命名空间，刷新时更新。",
  "service": "当前项目和命名空间在日志保留期内的服务，含近期无日志的服务。点击 Refresh 更新，明细仍按所选时间查询。",
  "pod": "当前服务在日志保留期内的 Pod 或主机，可能包含历史实例。"
};
  const epoch = {"current":{"selected":false,"text":"0","value":"0"},"hide":2,"name":"catalog_epoch","options":[],"query":"0","skipUrlSync":false,"type":"textbox"};
  if (!vars.some(v => v.name === epoch.name)) vars.splice(1, 0, epoch);
  for (const v of vars) {
    if (v.type !== "query") continue;
    if (!descriptions[v.name]) throw Error("Unexpected variable " + v.name);
    v.refresh = 2;
    v.datasource = {type: "victoriametrics-logs-datasource", uid: "vvg-service-catalog"};
    v.query.limit = 25000;
    v.description = descriptions[v.name];
    if (!v.query.query.includes("#vvg-")) v.query.query += " #vvg-${catalog_epoch:raw}";
  }
  const o = dashboard.panels.find(p => p.type === "marcusolsson-dynamictext-panel").options;
  const pos = o.afterRender.lastIndexOf("return () => {");
  if (pos < 0) throw Error("Missing panel cleanup");
  if (!o.afterRender.includes("onCatalogRefresh")) {
    o.afterRender = o.afterRender.slice(0,pos) + hook + o.afterRender.slice(pos).replace("return () => {",
      'return () => {\n  document.removeEventListener("click", onCatalogRefresh, true);');
  }
  dashboard.version = 24;
}
