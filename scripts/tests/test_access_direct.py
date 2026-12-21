"""Protect the API Gateway / NGINX boundary, including generated SQL and Grafana."""

from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from access import dashboard, direct, nginx_dashboard

SPEC = yaml.safe_load(direct.asset("direct.example.yaml"))
CUT = "2026-01-01 00:00:00"


def render(spec=SPEC, pod="edge-a"):
    return direct.bundle(spec, pod, "demo", CUT, 19626)


class DirectAccess(unittest.TestCase):
    def test_explicit_files_and_two_independent_buffers(self):
        bundle = render()
        cfg = bundle["vector.yaml"]
        self.assertEqual(set(cfg["sources"]), {"web", "internal_metrics"})
        self.assertEqual(set(cfg["secret"]), {"clickhouse_auth"})
        files = cfg["sources"]["web"]["include"]
        self.assertEqual(len(files), 4)
        for row in SPEC["sites"]:
            path = "/var/log/nginx/vvg-" + row["domain"] + "-access.log"
            self.assertIn(path, files)
            self.assertIn(path + "-????????", files)
            self.assertIn(path, bundle[row["domain"] + ".inc"])
        self.assertEqual(cfg["sources"]["web"]["fingerprint"], {"strategy": "checksum", "lines": 1})
        self.assertEqual(
            set(cfg["sinks"]["victorialogs"]["labels"]),
            {"cluster", "namespace", "container", "pod", "level"},
        )
        for name in ("clickhouse", "victorialogs"):
            sink = cfg["sinks"][name]
            self.assertTrue(sink["acknowledgements"]["enabled"])
            self.assertEqual(sink["buffer"], dict(type="disk", max_size=2**31, when_full="block"))
            self.assertNotIn("retry_attempts", sink["request"])
        ch = cfg["sinks"]["clickhouse"]
        self.assertGreater(
            ch["request"]["timeout_secs"],
            ch["query_settings"]["async_insert_settings"]["wait_for_processing_timeout"],
        )
        self.assertEqual(ch["table"], "nginx_portal_access")
        self.assertIn("demo.nginx_portal_access", bundle["schema.sql"])
        self.assertNotRegex(
            bundle["schema.sql"] + bundle["rollups.sql"],
            r"gateway_access|tenant_id|business_code|user_id|app_id",
        )
        self.assertEqual(bundle["rollups.sql"].count("CREATE MATERIALIZED VIEW"), 3)

    def test_single_site_owner_and_safe_config(self):
        for field, value in [
            ("project", "other"),
            ("site", "other"),
            ("domain", "a.example.org;"),
            ("domain", "*.example.org"),
            ("domain", "a..org"),
            ("domain", "-a.org"),
            ("domain", "api.example.org"),
            ("domain", "127.0.0.1:80"),
        ]:
            spec = deepcopy(SPEC)
            spec["sites"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                render(spec)
        for url in [
            "http://user:password@db:8123",
            "https://example.org:123/a",
            "http://db:99999",
            "${URL}",
        ]:
            with self.assertRaises(ValueError):
                render(dict(SPEC, clickhouse_url=url))
        with self.assertRaises(ValueError):
            render(pod="bad/host")
        self.assertEqual(render(), render(dict(SPEC, sites=SPEC["sites"][::-1])))

    def test_separate_semantics(self):
        direct_board = json.loads(render()["dashboard.json"])
        self.assertIn("api.example.org", direct_board["templating"]["list"][0]["query"])
        self.assertTrue(
            all(
                "WHERE 0" not in t["rawSql"]
                for p in dashboard.walk(direct_board)
                for t in p.get("targets", [])
            )
        )
        self.assertIn("var-namespace=web", json.dumps(direct_board))
        for board in [
            direct_board,
            nginx_dashboard.render("nginx_demo", "nginx_demo_access", "demo"),
            nginx_dashboard.board(SPEC["sites"], "demo")[1],
        ]:
            body = json.dumps(board, ensure_ascii=False)
            self.assertNotRegex(
                body,
                r"业务成功率|网关调用|业务状态码|业务码|各网关|tenant_id|business_code|/example/voice|gateway_access",
            )
            self.assertIn("HTTP 2xx 占比", body)
            self.assertIn("https://db-ip.com", body)
            self.assertEqual(len(list(dashboard.walk(board))), 86)
            self.assertNotIn("vvg-clickhouse-gateway", body)
        for store, table in [(True, "store_gateway_access"), (False, "gateway_access")]:
            board = dashboard.build(json.loads(dashboard.BASE.read_text(encoding="utf8")), store, table)
            body = json.dumps(board, ensure_ascii=False)
            self.assertIn("业务成功率", body)
            self.assertIn("business_code", body)
            self.assertNotIn("nginx_portal_access", body)

    def test_format_contract(self):
        raw = direct.asset("direct-format.conf").split("log_format vvg_direct escape=json")[1]
        fields = re.findall(r'"([a-z_]+)":', raw)
        self.assertEqual(
            set(fields),
            set(
                "schema_version time msec request_id host scheme server_port method uri status protocol remote_addr request_time request_length body_bytes_sent upstream_response_time upstream_status upstream_connect_time upstream_header_time cache_status tls_version connection_requests os browser".split()
            ),
        )
        self.assertEqual(len(fields), 24)
        self.assertNotRegex(raw, r"\$(http_|request_uri|args|request_body|request\b)")
