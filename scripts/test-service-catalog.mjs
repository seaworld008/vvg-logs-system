import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import vm from "node:vm";
import { enableCatalog } from "./lib/vvg-service-catalog.mjs";

const temp = mkdtempSync(join(tmpdir(), "vvg-catalog-"));
const read = p => JSON.parse(readFileSync(p, "utf8"));
try {
  const baseline = read(new URL("../docker-compose/grafana/dashboards/vvg-log-search.json", import.meta.url));
  execFileSync(process.execPath, ["scripts/render-vvg-message-filter.mjs", "--catalog-dir", temp]);
  const dash = read(join(temp, "vvg-log-search.json"));
  const panel = read(join(temp, "vvg-message-filter-panel.json"));
  assert.equal(dash.uid, baseline.uid);
  assert.equal(dash.version, 24);
  assert.deepEqual(dash.panels[0], panel);
  assert.deepEqual(dash.panels.slice(1), baseline.panels.slice(1));
  assert.deepEqual(dash.time, baseline.time);
  const before = JSON.stringify(dash);
  enableCatalog(dash);
  assert.equal(JSON.stringify(dash), before);
  const vars = dash.templating.list;
  assert.equal(vars.filter(v => v.name === "catalog_epoch").length, 1);
  for (const v of baseline.templating.list) {
    const current = vars.find(x => x.name === v.name);
    if (v.type !== "query") {
      assert.deepEqual(current, v);
      continue;
    }
    assert.equal(current.datasource.uid, "vvg-service-catalog");
    assert.equal(current.refresh, 2);
    assert.equal(current.allValue, "*");
    assert.equal(current.query.field, v.query.field);
    assert.equal(current.query.query, v.query.query + " #vvg-${catalog_epoch:raw}");
  }
  const js = panel.options.afterRender;
  new vm.Script("(function(context) {\n" + js + "\n})");
  const start = js.indexOf("const onCatalogRefresh");
  const end = js.indexOf("disposeTrendLegendSync();", start);
  assert(start > 0 && end > start);
  const actions = [];
  let listener;
  const document = {
    addEventListener: (_, f) => {listener = f;},
    removeEventListener: (_, f) => {if (listener === f) listener = null;},
  };
  const grafana = {timeRange: {raw: {from:"now-15m", to:"now"}}, locationService: {partial: p => actions.push(p)}};
  const dispose = vm.runInNewContext("(function(){\n" + js.slice(start, end) + "\n};})()", { document, context:{grafana} });
  const click = {target:{closest:()=>true}};
  listener(click);
  assert.equal(actions.length,0);
  grafana.timeRange.raw = {from:100, to:200};
  listener({target:{closest:()=>false}});
  listener(click);
  assert.equal(actions.length,1);
  assert.deepEqual(Object.keys(actions[0]), ["var-catalog_epoch"]);
  dispose();
  assert.equal(listener,null);
  console.log("PASS: catalog selection, fixed refresh, unchanged panels and native filters");
} finally {
  rmSync(temp, {recursive:true, force:true});
}
