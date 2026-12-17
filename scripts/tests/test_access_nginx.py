"""Protect layouts, unsupported dimensions and exact site/domain ownership."""

import json
from pathlib import Path
import sys
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from access import dashboard, nginx, nginx_dashboard as edge

ASSETS = ROOT / "docker-compose/vector/nginx-access"
CATALOG = yaml.safe_load((ASSETS / "catalog.example.yaml").read_text(encoding="utf8"))
ROUTES = yaml.safe_load((ASSETS / "ingress.example.yaml").read_text(encoding="utf8"))


class NginxBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sql, cls.board = edge.board(CATALOG, "demo")
        cls.panels = {p["id"]: p for p in dashboard.walk(cls.board)}

    def test_single_layout_source(self):
        def shape(j):
            return [
                (
                    p["id"],
                    p.get("type"),
                    p["gridPos"],
                    p.get("collapsed"),
                    p.get("options"),
                    p.get("transformations"),
                )
                for p in dashboard.walk(j)
            ]

        source = json.loads(dashboard.BASE.read_text(encoding="utf8"))
        saas = dashboard.build(source, False, "gateway_access")
        store = dashboard.build(source, True, "store_gateway_access")
        single = edge.render("nginx_demo", "nginx_demo_access", "demo")
        self.assertEqual(single["uid"], "vvg-nginx-demo")
        self.assertEqual(self.board["uid"], "vvg-access-nginx-board")
        self.assertEqual(
            [len(r["panels"]) for r in self.board["panels"] if r["type"] == "row"],
            [4, 17, 9, 7, 13, 8, 6, 1],
        )
        self.assertEqual(len(self.board["panels"]), 21)
        self.assertEqual(len(self.panels), 86)
        for j in (single, self.board):
            self.assertEqual(shape(j), shape(saas))
            self.assertEqual(shape(j), shape(store))
            self.assertEqual(j["time"], {"from": "now-15m", "to": "now"})
            self.assertEqual(j["refresh"], "")
            self.assertIn("https://db-ip.com", [l["url"] for l in j["links"]])
            for panel in dashboard.walk(j):
                for t in panel.get("targets", []):
                    self.assertEqual(t["datasource"]["uid"], "gateway-clickhouse")
                    q = t["rawSql"]
                    self.assertNotIn("${gateway", q)
                    self.assertNotIn(":raw}", q)
                    self.assertNotIn("gateway_access", q)
                    if panel["id"] in edge.MISSING:
                        self.assertTrue(q.endswith("WHERE 0"))
                        self.assertNotIn("FROM ", q)
                        continue
                    self.assertIn("${domain:singlequote}", q)
                    self.assertIn("${status:singlequote}", q)
                    if j is self.board:
                        self.assertIn("${project:singlequote}", q)
                        self.assertIn("${site:singlequote}", q)
                    if panel["id"] in edge.DETAILS:
                        self.assertIn(edge.DAY, q)
                        self.assertIn("limit 500" if panel["id"] == 180 else "limit 100", q.lower())
        self.assertEqual(len(edge.MISSING), 12)
        self.assertIn(
            'CAST(NULL AS Nullable(Float64)) AS "业务成功率"', self.panels[310]["targets"][0]["rawSql"]
        )
        for i in edge.GEO:
            self.assertIn("isNotNull(client_longitude)", self.panels[i]["targets"][0]["rawSql"])

    def test_catalog_and_routes(self):
        self.assertEqual(edge.board(list(reversed(CATALOG)), "demo"), (self.sql, self.board))
        self.assertEqual(self.sql.count("SQL SECURITY INVOKER"), 4)
        self.assertEqual(self.sql.count("UNION ALL"), 4)
        self.assertEqual(self.sql.count("WHERE (server_ip,domain) IN"), 8)
        self.assertNotRegex(self.sql, r"(?i)CREATE TABLE|DROP|GRANT|\bquery\b|http_user_agent|\bxff\b")
        variables = {x["name"]: x for x in self.board["templating"]["list"]}
        self.assertEqual(
            list(variables), ["project", "site", "domain", "status", "uri", "cip", "cal_interval"]
        )
        for k in ["project", "site", "domain"]:
            self.assertEqual(variables[k]["allValue"], "'*'")
            self.assertFalse(variables[k]["allowCustomValue"])
        self.assertIn("m.example.org", variables["domain"]["query"])
        for k in ("uri", "cip"):
            self.assertIn("LIMIT 100", variables[k]["query"])
            self.assertTrue(variables[k]["skipUrlSync"])
        for spec in [
            [],
            CATALOG * 2,
            [dict(CATALOG[0], domain="a' OR 1")],
            [dict(CATALOG[0], project="prod.x")],
            [dict(CATALOG[0], site="*")],
            [dict(CATALOG[0], table="other")],
        ]:
            with self.assertRaises(ValueError):
                edge.board(spec, "demo")
        with self.assertRaises(ValueError):
            edge.board(CATALOG, "other.db")
        for spec in [
            [],
            ROUTES * 2,
            [dict(ROUTES[0], project="portal")],
            [dict(ROUTES[0], upstream=".*")],
        ]:
            with self.assertRaises(ValueError):
                nginx.ingress_parsers(spec, CATALOG)
        routes = ROUTES + [dict(CATALOG[0], upstream="prod-portal-80")]
        parsers = nginx.ingress_parsers(routes, CATALOG)
        self.assertNotIn("prod-school-80", parsers["ingress-portal.vrl"])
        self.assertNotIn("prod-portal-80", parsers["ingress-academy.vrl"])
