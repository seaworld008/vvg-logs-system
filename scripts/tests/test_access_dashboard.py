import copy
import json

import unittest
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from access import dashboard as renderer

SOURCE = json.loads(renderer.BASE.read_text(encoding="utf8"))


class GatewayDashboards(unittest.TestCase):
    def test_gateway_scope_and_limits(self):
        for wd, table in ((True, "store_gateway_access"), (False, "gateway_access")):
            result = renderer.build(SOURCE, wd, table)
            var = result["templating"]["list"][0]
            self.assertTrue(var["multi"] and var["includeAll"])
            self.assertEqual(var["current"]["value"], ["$__all"])
            self.assertEqual(result["time"]["from"], "now-15m")
            self.assertEqual(result["refresh"], "")
            panels = list(renderer.walk(result))
            self.assertEqual(len(panels), 86)
            for panel in panels:
                for target in panel.get("targets", []):
                    if target["datasource"]["type"] == "__expr__":
                        continue
                    sql = target["rawSql"]
                    self.assertIn("server_ip IN (${gateway:singlequote})", sql)
                    self.assertIn(table, sql)
                    self.assertNotIn("${project}", sql)
                    self.assertEqual(target["datasource"]["uid"], "gateway-clickhouse")
                    if panel["id"] == 180:
                        self.assertIn("LIMIT 500", sql)
                        self.assertNotRegex(sql, r"\bquery\b")

    def test_native_overview_layout(self):
        for wd, table in ((True, "store_gateway_access"), (False, "gateway_access")):
            dashboard = renderer.build(SOURCE, wd, table)
            front = {p["id"]: p for p in dashboard["panels"] if p["type"] != "row"}
            self.assertEqual(len(front), 13)
            occupied = set()
            for p in front.values():
                pos = p["gridPos"]
                self.assertLessEqual(pos["x"] + pos["w"], 24)
                cells = {
                    (x, y)
                    for x in range(pos["x"], pos["x"] + pos["w"])
                    for y in range(pos["y"], pos["y"] + pos["h"])
                }
                self.assertFalse(occupied & cells)
                occupied.update(cells)
                if p["type"] == "stat":
                    self.assertEqual(p["options"]["orientation"], "auto")
                    self.assertEqual(p["options"]["justifyMode"], "center")
            for pid in (310, 311):
                self.assertEqual(front[pid]["options"]["colorMode"], "background")
                self.assertEqual(front[pid]["gridPos"]["y"], 0)
            for pid in (312, 322):
                sql = front[pid]["targets"][0]["rawSql"]
                self.assertIn("span<=1800,15", sql)
                self.assertIn("GROUP BY time ORDER BY time", sql)
            self.assertEqual(front[321]["options"]["pieType"], "donut")
            self.assertEqual("语音回退或空参数" in front[321]["targets"][0]["rawSql"], wd)
            for pid in (313, 314):
                self.assertIn("当前筛选下无", front[pid]["targets"][0]["rawSql"])
                self.assertIn("fieldMinMax", json.dumps(front[pid]["fieldConfig"]))

    def test_gateway_curve_policy(self):
        from access.layout import style_gateway_curves

        for wd, table in ((True, "store_gateway_access"), (False, "gateway_access")):
            result = renderer.build(SOURCE, wd, table)
            charts = {
                p["id"]: p["fieldConfig"] for p in renderer.walk(result) if p["type"] == "timeseries"
            }
            self.assertEqual(len(charts), 34)
            for pid, fields in charts.items():
                custom = fields["defaults"]["custom"]
                if custom["drawStyle"] == "line":
                    self.assertEqual(custom["lineInterpolation"], "smooth")
                    self.assertFalse(custom["spanNulls"])
                else:
                    self.assertEqual(custom["drawStyle"], "bars")
                    self.assertEqual(custom["lineInterpolation"], "linear")
                overrides = {
                    rule["matcher"]["options"]: v["value"]
                    for rule in fields["overrides"]
                    for v in rule["properties"]
                    if v["id"] == "custom.lineInterpolation"
                }
                if pid in (124, 131, 174, 189):
                    self.assertEqual(overrides, {"整体": "smooth"})
                elif pid in (312, 322, 140, 173, 190):
                    label = {312: "异常或拒绝", 322: "P99 耗时"}.get(pid, "P99")
                    self.assertEqual(overrides, {label: "linear"})
                else:
                    self.assertFalse(overrides)
            for pid in (94, 112):
                self.assertEqual(charts[pid]["defaults"]["custom"]["lineWidth"], 2)
                self.assertEqual(charts[pid]["defaults"]["min"], 0)
            self.assertEqual(charts[112]["defaults"]["max"], 1)
            self.assertEqual(charts[112]["defaults"]["unit"], "percentunit")
            again = copy.deepcopy(result)
            style_gateway_curves(again)
            self.assertEqual(again, result)

    def test_slow_request_threshold(self):
        from access.rollups import ddl, SLOW_CONDITION

        self.assertEqual(SLOW_CONDITION, "responsetime > 1")
        for wd, project, table in (
            (True, "store", "store_gateway_access"),
            (False, "saas", "gateway_access"),
        ):
            result = renderer.build(SOURCE, wd, table)
            items = {p["id"]: p for p in renderer.walk(result)}
            sql = lambda pid: items[pid]["targets"][0]["rawSql"]
            self.assertIn("慢请求 > 1000 ms", sql(310))
            self.assertIn(
                "countIf(responsetime > 1) AS slow",
                "\n".join(ddl(project, table, "2026-01-01 00:00:00")),
            )
            for level in ("5m", "1h", "1d"):
                self.assertIn(f"vvg_{project}_s1000_{level}", sql(310))
            for pid in (94, 112, 310, 312, 313, 318):
                self.assertIn("countIf(responsetime > 1)", sql(pid))
                self.assertNotRegex(sql(pid), r"responsetime\s*>\s*0\.5")
            for pid in (94, 112):
                self.assertIn("> 1000 ms", items[pid]["title"])
                self.assertEqual(len(items[pid]["targets"]), 1)
                self.assertIn("timestamp>=greatest($__fromTime,$__toTime-86400)", sql(pid))
            self.assertIn("nullIf(total_slow,0)", sql(112))
            self.assertIn("responsetime <= 0.5", sql(144))
