"""Regression examples for version discovery, incomplete rollouts and learning."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ops
import ops_versions as versions


class Operations(unittest.TestCase):
    def test_vendor_tags_and_numeric_sort(self):
        tags = ["nightly", "1.7.6-rc1", "vdev-v1.9.1", "1.7.5", "v1.7.12"]
        self.assertEqual(versions.select("automq", {}, tags), ("1.7.12", "1.7.12"))
        self.assertEqual(
            versions.select("mysql", {"series": "8.4"}, ["8.4.13", "8.4.13.1", "8.4.9"]),
            ("8.4.13.1", "8.4.13.1"),
        )

    def test_branch_and_new_major_version(self):
        tags = ["v26.11.9.9-stable", "v26.11.22.26-stable", "v27.1.1.1-stable", "v28.2.1.1-rc"]
        self.assertEqual(
            versions.select("clickhouse", {"series": "26.11"}, tags), ("26.11.22.26", "27.1.1.1")
        )
        with self.assertRaises(ValueError):
            versions.select("clickhouse", {"series": "26.8"}, tags)

    def test_draft_preview_and_unavailable(self):
        with patch.object(
            versions,
            "fetch",
            return_value=[
                dict(draft=True, prerelease=False, tag_name="v3.0.0"),
                dict(draft=False, prerelease=True, tag_name="v2.0.0"),
                dict(draft=False, prerelease=False, tag_name="v1.0.0"),
            ],
        ):
            self.assertEqual(versions.candidates("demo", {"github": "example/demo"}), ["v1.0.0"])
        with patch.object(versions, "fetch", side_effect=TimeoutError):
            result = versions.scan({"demo": dict(github="example/demo", pin="1.0.0")})
            self.assertEqual(result[0]["status"], "unknown")

    def test_inventory_requires_evidence(self):
        catalog, _, _ = ops.catalog()
        data = ops.read(ops.ROOT / "ops/review.example.yaml")
        self.assertTrue(all(not gaps for _, gaps in ops.review(data, catalog)))
        unit = data["observed"].pop("log-a")
        data["observed"]["extra"] = unit
        data["observed"]["monitor-a"].update(version="0.0.1", continuity="true")
        self.assertEqual(
            dict(ops.review(data, catalog)),
            {"log-a": ["missing"], "extra": ["unexpected"], "monitor-a": ["version", "continuity"]},
        )

    def test_duplicate_key_and_index_drift(self):
        with self.assertRaises(ValueError):
            ops.yaml.load("unit: a\nunit: b", Loader=ops.StrictLoader)
        catalog, _, lessons = ops.catalog()
        self.assertEqual(ops.index(catalog, lessons), ops.INDEX.read_text(encoding="utf8"))
        self.assertIn("413", ops.index(catalog, lessons))

    def test_record_is_idempotent_and_protects_existing_entries(self):
        components, tasks, lessons = ops.catalog()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "ops").mkdir()
            (root / "guide.md").touch()
            target = root / "ops/lessons.yaml"
            target.write_text("initial: {}\n")
            incoming = root / "new.yaml"
            entry = dict(next(iter(lessons.values())), guide="guide.md")
            incoming.write_text(ops.yaml.safe_dump({"new-case": entry}), encoding="utf8")
            with patch.object(ops, "ROOT", root), patch.object(
                ops, "INDEX", root / "index.md"
            ), patch.object(ops, "catalog", return_value=(components, tasks, lessons)):
                ops.record(incoming)
                first = target.read_bytes()
                ops.INDEX.unlink()
                ops.record(incoming)
                self.assertEqual(first, target.read_bytes())
                self.assertIn("new-case", ops.INDEX.read_text(encoding="utf8"))
                entry["action"] = "different"
                incoming.write_text(ops.yaml.safe_dump({"new-case": entry}), encoding="utf8")
                with self.assertRaises(ValueError):
                    ops.record(incoming)
                self.assertEqual(first, target.read_bytes())
                self.assertFalse(target.with_suffix(".lock").exists())

    def test_versions_are_manually_triggered(self):
        workflow = ops.ROOT / ".github/workflows/review-versions.yml"
        doc = ops.yaml.load(workflow.read_text(encoding="utf8"), Loader=ops.yaml.BaseLoader)
        self.assertEqual(list(doc["on"]), ["workflow_dispatch"])
        self.assertEqual(doc["permissions"], {"contents": "read"})

    def test_erp_grafana_hover_and_grid(self):
        import json

        case = ops.ROOT / "docs/cases/kingdee-erp"
        dashboard = json.loads((case / "grafana.json").read_text(encoding="utf8"))
        self.assertEqual(dashboard["graphTooltip"], 1)  # Shared crosshair
        occupied = set()
        cards = []
        for panel in dashboard["panels"]:
            with self.subTest(title=panel["title"]):
                pos = panel["gridPos"]
                x, y, w, h = (pos[k] for k in ("x", "y", "w", "h"))
                self.assertGreaterEqual(min(x, y), 0)
                self.assertGreater(min(w, h), 0)
                self.assertLessEqual(x + w, 24)
                cells = {(col, row) for col in range(x, x + w) for row in range(y, y + h)}
                self.assertTrue(occupied.isdisjoint(cells), "overlapping dashboard panels")
                occupied.update(cells)
                if panel["type"] == "stat":
                    # Only the instantaneous form P95 has no historical curve.
                    self.assertEqual(panel["options"]["graphMode"], "none")
                    self.assertTrue(panel["targets"][0]["instant"])
                    self.assertEqual(panel["fieldConfig"]["defaults"]["mappings"][0]["options"]["-1"]["text"], "—")
                    cards.append(panel["id"])
        self.assertEqual(cards, [7])

    def test_erp_case_native_panels_and_scoped_queries(self):
        import json

        case = ops.ROOT / "docs/cases/kingdee-erp"
        grafana = json.loads((case / "grafana.json").read_text(encoding="utf8"))
        raw = (case / "nightingale.json").read_text(encoding="utf8")
        board = json.loads(raw)
        config = board["configs"]
        self.assertNotIn("iframe", raw)
        self.assertNotIn("__token", raw)
        self.assertNotIn("https://", raw)
        self.assertEqual(board["name"], grafana["title"])
        self.assertEqual(grafana["time"], {"from": "now-10m", "to": "now"})
        self.assertEqual(config["graphTooltip"], "sharedCrosshair")
        rows = [p for p in config["panels"] if p["type"] == "row"]
        self.assertEqual([r["collapsed"] for r in rows], [False] + [True] * 5)
        self.assertEqual([len(r["panels"]) for r in rows[1:]], [56, 20, 21, 27, 11])
        panels = config["panels"] + [p for row in rows for p in row.get("panels", [])]
        self.assertEqual(len(panels), 153)
        by_id = {p["id"]: p for p in panels}
        self.assertEqual(set(by_id), {str(p["id"]) for p in grafana["panels"]})
        charts = [p for p in panels if p["type"] == "timeseries"]
        self.assertEqual(len(charts), 132)
        self.assertTrue(all(p["options"]["tooltip"]["mode"] == "all" for p in charts))
        self.assertEqual(by_id["401"]["options"]["legend"]["columns"], ["last"])
        table = by_id["40"]
        self.assertTrue(table["custom"]["cellOptions"]["wrapText"])
        details = next(o for o in table["overrides"] if o["matcher"]["value"] == "对象资料")
        self.assertNotIn("width", details["properties"])
        self.assertEqual(len(details["properties"]["valueMappings"]), 4)

        descriptions = set()
        compact = 0
        queries = 0
        for panel in grafana["panels"]:
            native = by_id[str(panel["id"])]
            if panel["type"] == "row":
                self.assertEqual(native["type"], "row")
                continue
            with self.subTest(title=panel["title"]):
                text = panel["description"].strip()
                self.assertGreaterEqual(len(text), 30)
                self.assertNotRegex(text, "社区模板|按当前采集版本适配|Grafana Labs")
                self.assertTrue(native["description"].startswith(text.split("悬停")[0]))
                descriptions.add(text)
                self.assertEqual(native["datasourceValue"], 0)
                targets = panel.get("targets", [])
                if native["type"] == "timeseries":
                    self.assertEqual(panel["type"], "timeseries")
                    self.assertEqual(panel["options"]["tooltip"]["mode"], "multi")
                    self.assertFalse(panel["fieldConfig"]["defaults"]["custom"]["hideFrom"]["tooltip"])
                    if native["options"]["legend"].get("columns") == ["last"]:
                        compact += 1
                        legend = panel["options"]["legend"]
                        self.assertTrue(legend["showLegend"])
                        self.assertEqual(legend["calcs"], ["lastNotNull"])
                        self.assertGreaterEqual(panel["gridPos"]["h"], 5)
                        self.assertEqual(len(targets), 1)
                        self.assertTrue(targets[0]["range"])
                        self.assertFalse(targets[0]["instant"])
                self.assertEqual(len(native.get("targets", [])), len(targets))
                for target, query in zip(targets, native.get("targets", [])):
                    queries += 1
                    self.assertEqual(target["datasource"]["uid"], "erp-demo-metrics")
                    self.assertEqual(query["datasource"]["id"], 0)
                    self.assertEqual(query["refId"], target["refId"])
                    self.assertIn(target["expr"], query["expr"])
                    if panel["type"] == "table" and target["refId"] == "H":
                        self.assertNotIn("{", query["expr"])  # Constant object lookup
                        continue
                    scope = 'customer="demo-erp",ident="DEMO-ERP-01",job="'
                    for expr in (target["expr"], query["expr"]):
                        self.assertIn(scope, expr)
                        self.assertEqual(expr.count("{"), expr.count(scope))
        self.assertEqual(compact, 39)
        self.assertEqual(queries, 262)
        self.assertEqual(len(descriptions), 147)
        for key, phrase in {"101": "物理内存总字节数", "69": "10 分钟", "47": "第 6 至第 1 分钟",
                            "40": "执行次数增量", "401": "空闲连接", "174": "180 秒"}.items():
            self.assertIn(phrase, by_id[key]["description"])
