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

    def test_erp_case_is_scoped_and_linked(self):
        import json
        from urllib.parse import urlsplit

        case = ops.ROOT / "docs/cases/kingdee-erp"
        grafana = json.loads((case / "grafana.json").read_text(encoding="utf8"))
        board = json.loads((case / "nightingale.json").read_text(encoding="utf8"))
        self.assertEqual(board["configs"]["mode"], "iframe")
        link = urlsplit(board["configs"]["iframe_url"])
        self.assertEqual(link.netloc, "grafana.example.org")
        self.assertEqual(link.path.split("/")[2], grafana["uid"])
        self.assertEqual(board["name"], grafana["title"])
        self.assertEqual(grafana["time"], {"from": "now-10m", "to": "now"})
        self.assertEqual(sum(p["type"] == "row" for p in grafana["panels"]), 6)
        for panel in grafana["panels"]:
            for target in panel.get("targets", []):
                self.assertEqual(target["datasource"]["uid"], "erp-demo-metrics")
                expr = target["expr"]
                if panel["type"] == "table" and target["refId"] == "H":
                    continue  # constant lookup for the four tooltip labels
                scope = 'customer="demo-erp",ident="DEMO-ERP-01",job="'
                self.assertIn(scope, expr)
                self.assertEqual(expr.count("{"), expr.count(scope))
