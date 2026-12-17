import json
import runpy
import sys
import unittest
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from access import pipeline, nginx, ownership, rollups

HOST = runpy.run_path(str(ROOT / "scripts/render-host-log-collector.py"))
CUT = "2026-01-01 00:00:00"


def fixtures(profile):
    assets = pipeline.ASSETS if profile == "store" else pipeline.ASSETS.parent / "nginx-access"
    spec = yaml.safe_load((assets / f"{profile}.inventory.example.yaml").read_text(encoding="utf8"))
    live, _ = HOST["render"](spec)
    raw = HOST["render_consumer"](spec["project"])["sinks"]["victorialogs"]
    return live, raw


def kube(route):
    text = (ROOT / f"k8s-deployment/vector/{route}/automq-containerd-production.yaml").read_text(
        encoding="utf8"
    )
    doc = next(x for x in yaml.safe_load_all(text) if x and x["kind"] == "ConfigMap")
    return yaml.safe_load(doc["data"]["vector.yaml"])


def handoff():
    gw, app = kube("gateway"), kube("vvg")
    gw["sources"]["gateway_logs"]["include"] = ["/var/log/containers/gw-*_prod_api-*.log"]
    return ownership.consolidate(gw, app, "gw", "prod", "api", "example", "2026-01-01T00:00:00Z")


class AccessPipeline(unittest.TestCase):
    def test_inherited_sink_shorthand_keeps_delivery_policy(self):
        live, raw = fixtures("store")
        raw.update(healthcheck=False, acknowledgements=True)
        live["sinks"]["automq"]["acknowledgements"] = True
        sinks = pipeline.producer(live, raw)["sinks"]
        self.assertEqual(sinks["access_vl"]["healthcheck"], {"enabled": False})
        for key in ("automq", "access_queue", "access_vl"):
            self.assertEqual(sinks[key]["acknowledgements"], {"enabled": True})
        self.assertIs(raw["healthcheck"], False)
        raw["acknowledgements"] = False
        with self.assertRaises(ValueError):
            pipeline.producer(live, raw)

    def test_host(self):
        live, raw = fixtures("store")
        p = pipeline.producer(live, raw)
        c = pipeline.consumer()
        self.assertEqual(p["sources"], live["sources"])
        self.assertEqual(p["sinks"]["automq"]["inputs"], ["access_route._unmatched"])
        self.assertEqual(p["sinks"]["access_queue"]["topic"], c["sources"]["structured"]["topics"][0])
        self.assertEqual(set(c["sources"]), {"structured", "internal_metrics"})
        self.assertIn(pipeline.MASK, p["transforms"]["access_raw"]["source"])
        for k in ["access_queue", "access_vl"]:
            sink = p["sinks"][k]
            self.assertTrue(sink["acknowledgements"]["enabled"])
            self.assertEqual(sink["buffer"]["type"], "disk")
            self.assertEqual(sink["buffer"]["when_full"], "block")
        sink = c["sinks"]["clickhouse"]
        self.assertEqual(sink["buffer"], dict(type="memory", max_events=16, when_full="block"))
        self.assertEqual(sink["request"]["concurrency"], 2)
        self.assertGreater(
            sink["request"]["timeout_secs"],
            sink["query_settings"]["async_insert_settings"]["wait_for_processing_timeout"],
        )
        self.assertNotIn("retry_attempts", sink["request"])
        with self.assertRaises(ValueError):
            pipeline.producer(p, raw)
        with self.assertRaises(ValueError):
            pipeline.producer(live, {})

    def test_nginx(self):
        live, raw = fixtures("nginx")
        a, b, schema, sql, j = nginx.build("demo", "nginx-web", live, raw, CUT)
        self.assertEqual(len(j["panels"]), 21)
        self.assertEqual(a["sources"], live["sources"])
        self.assertIn("nginx_demo_access", schema)
        self.assertIn("s1000_1d", sql)
        self.assertEqual([a["sinks"]["access_queue"]["topic"]], b["sources"]["structured"]["topics"])
        self.assertNotIn("store_gateway_access", json.dumps(j))
        with self.assertRaises(ValueError):
            nginx.build("demo", "unknown", live, raw, CUT)
        with self.assertRaises(ValueError):
            nginx.build("demo", "nginx-web-error", live, raw, CUT)
        with self.assertRaises(ValueError):
            rollups.ddl("demo", "bad.sql", CUT)

    def test_kubernetes_handoff(self):
        gw, transition, final = handoff()
        self.assertIn(">= t", gw["transforms"]["raw_window"]["condition"])
        self.assertIn("< t", transition["transforms"]["early_gateway"]["condition"])
        self.assertNotIn("timestamp", transition["transforms"]["ownership"]["condition"])
        self.assertEqual(transition["sinks"]["early_victorialogs"]["inputs"], ["early_mask"])
        self.assertIn(pipeline.MASK, transition["transforms"]["early_mask"]["source"])
        path = "/var/log/pods/prod_gw-*_*/api/*.log*"
        self.assertIn(path, final["sources"]["k8s_logs"]["exclude_paths_glob_patterns"])
        self.assertNotIn(path, transition["sources"]["k8s_logs"]["exclude_paths_glob_patterns"])
        self.assertIn("gateway_victorialogs", gw["sinks"])
        self.assertNotIn("error_message", gw["transforms"]["sanitize_parse_failures"]["source"])
        self.assertIn("first_json", gw["transforms"]["parse_gateway_event"]["source"])
        with self.assertRaises(ValueError):
            ownership.consolidate(gw, final, "gw", "prod", "api", "example", "2026-01-01T00:00:00Z")
