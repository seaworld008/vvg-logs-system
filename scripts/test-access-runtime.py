#!/usr/bin/env python3
"""Replay public fixtures using disconnected, pinned Vector and ClickHouse containers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/tests"))
from test_access_pipeline import fixtures, handoff, CUT
import access_direct_replay
from access import pipeline, nginx, dashboard, rollups, nginx_dashboard

VECTOR = "timberio/vector:0.64.0-alpine"
CH = "clickhouse/clickhouse-server:26.11.22.26-alpine"


def docker(*args, data=None):
    return subprocess.run(
        ["docker", *args], input=data, text=True, stdout=subprocess.PIPE, check=True, timeout=100
    ).stdout


def vector(cfg, rows):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.yaml"
        path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf8")
        path.chmod(0o644)
        output = docker(
            "run",
            "--rm",
            "-i",
            "--pull",
            "never",
            "--network",
            "none",
            "-v",
            f"{path}:/test.yaml:ro",
            VECTOR,
            "--config",
            "/test.yaml",
            data="".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows),
        )
        return [json.loads(line) for line in output.splitlines()]


def replay():
    gateway = {
        "requestUrl": "/orders/42?token=unsafe123",
        "duration": "1001 ms",
        "httpStatus": "ok",
        "endTime": "2026-01-01 00:00:02.001",
        "requestMethod": "GET",
        "traceId": "trace-demo",
        "requestHeaders": json.dumps(
            {"Cookie": "unsafe123", "Authorization": "Bearer unsafe456", "Host": "demo.example.org"}
        ),
        "requestBody": {"note": "diagnostic", "token": "unsafe789"},
        "responseBody": {"code": 200},
        "responseHeaders": json.dumps({"Set-Cookie": "unsafe999"}),
    }
    for name in ("store", "nginx"):
        live, raw = fixtures(name)
        if name == "store":
            p = pipeline.producer(live, raw)
            service = "gateway"
            message = "[统一网关日志：" + json.dumps(gateway, ensure_ascii=False, indent=2) + "]"
        else:
            p = nginx.build("demo", "nginx-web", live, raw, CUT)[0]
            service = "nginx-web"
            message = json.dumps(
                dict(
                    time="2026-01-01T00:00:01+08:00",
                    uri="/orders/42?token=unsafe123",
                    method="GET",
                    host="demo.example.org",
                    request_id="example",
                    remote_addr="192.0.2.1",
                    status=200,
                    request_time=1.001,
                    request_length=22,
                    body_bytes_sent=40,
                    upstream_response_time="0.3, 0.7",
                )
            )
        transforms = {
            k: v
            for k, v in p["transforms"].items()
            if k.startswith("access_") or k in ("normalize", "drop_formatting_noise")
        }
        transforms["normalize"]["inputs"] = ["fixture"]
        cfg = dict(
            sources={"fixture": dict(type="stdin", decoding={"codec": "json"})},
            transforms=transforms,
            sinks={
                "output": dict(
                    type="console",
                    inputs=["access_parse", "access_raw", "access_reject", "access_route._unmatched"],
                    encoding={"codec": "json"},
                )
            },
        )
        record = dict(
            message=message,
            project="storefront",
            service=service,
            container=service,
            pod="sample",
            source_id="source",
            language="java" if name == "store" else "text",
            log_format="java" if name == "store" else "nginx",
        )
        output = vector(cfg, [record, dict(record, message="[统一网关日志：{broken", service=service)])
        assert "unsafe" not in json.dumps(output), "credential in output"
        events = [r for r in output if "access_time" in r]
        assert len(events) == 1 and events[0]["path"] == "/orders/42", output
        assert all(
            k not in events[0] for k in ("message", "_msg", "query", "requestHeaders", "responseBody")
        )
        assert sum(r.get("reason") == "invalid_access" for r in output) == 1
        if name == "store":
            assert any("diagnostic" in r.get("_msg", "") and "[REDACTED]" in r["_msg"] for r in output)
        else:
            assert events[0]["upstreamtime"] == 0.7
            row = json.loads(message)
            row.pop("request_id")
            row.pop("method")
            row.pop("uri")
            row.update(status=400, upstream_response_time="-", server_protocol="HTTP/2.0")
            rows = [
                row,
                dict(row, status=200, uri="/"),
                dict(
                    row,
                    status=200,
                    request_method="POST",
                    uri="/login?token=unsafe123",
                    upstream_response_time="0.2, 0.4 : 0.8",
                ),
                dict(row, request_time=-1),
            ]
            output = vector(cfg, [dict(record, message=json.dumps(r)) for r in rows])
            assert "unsafe" not in json.dumps(output)
            events = sorted((e for e in output if "access_time" in e), key=lambda e: e["status"])
            assert [e["request_method"] for e in events] == ["POST", "UNKNOWN"]
            assert events[0]["upstreamtime"] == 0.8 and events[0]["path"] == "/login"
            assert events[1]["trace_id"] == "" and events[1]["path"] == "/_unknown"
            assert events[1]["upstreamtime"] is None and events[1]["protocol"] == "HTTP/2.0"
            assert sum(r.get("reason") == "invalid_access" for r in output) == 2
    ingress_replay()
    gw, transition, _ = handoff()
    before, at = "2025-12-31T23:59:59Z", "2026-01-01T00:00:00Z"
    old = transition["transforms"]
    transforms = {k: old[k] for k in ("ownership", "early_gateway", "early_mask")}
    transforms["enhance_multiline"] = dict(
        type="remap", inputs=["fixture"], source='.timestamp = parse_timestamp!(.ts, "%+")'
    )
    cfg = dict(
        sources={"fixture": dict(type="stdin", decoding={"codec": "json"})},
        transforms=transforms,
        sinks={
            "output": dict(
                type="console", inputs=["ownership", "early_mask"], encoding={"codec": "json"}
            )
        },
    )
    meta = dict(pod_namespace="prod", container_name="api", pod_name="gw-1")
    rows = [dict(kubernetes=meta, ts=t, message="Cookie: unsafe") for t in (before, at)]
    rows.append(dict(kubernetes=dict(meta, pod_name="other"), ts=at, message="application"))
    early = vector(cfg, rows)
    assert len(early) == 2 and "unsafe" not in json.dumps(early)
    assert any(r.get("message") == "application" for r in early)
    assert any(r["ts"] == before and "[REDACTED]" in r["_msg"] for r in early)

    ts = gw["transforms"]
    subset = {k: ts[k] for k in ["capture_automq_source_file", "raw_window", "raw_gateway"]}
    subset["capture_automq_source_file"]["inputs"] = ["fixture"]
    cfg = dict(
        sources={"fixture": dict(type="stdin", decoding={"codec": "json"})},
        transforms=subset,
        sinks={"output": dict(type="console", inputs=["raw_gateway"], encoding={"codec": "json"})},
    )
    r = vector(
        cfg,
        [
            {
                "file": "/var/log/containers/gw-1_prod_api-abc.log",
                "message": f"{t} stdout F 2026-01-01 08:00:00 INFO Cookie: unsafe",
                "ts": t,
            }
            for t in (before, at)
        ],
    )
    assert len(r) == 1 and r[0]["ts"] == at and "[REDACTED]" in r[0]["_msg"]
    print("Vector access fixtures OK")


def ingress_replay():
    assets = ROOT / "docker-compose/vector/nginx-access"
    catalog = yaml.safe_load((assets / "catalog.example.yaml").read_text())
    routes = yaml.safe_load((assets / "ingress.example.yaml").read_text())
    code = nginx.ingress_parsers(routes, catalog)["ingress-academy.vrl"]
    cfg = dict(
        sources={"fixture": dict(type="stdin", decoding={"codec": "json"})},
        transforms={"edge": pipeline.remap(["fixture"], code)},
        sinks={"out": dict(type="console", inputs=["edge"], encoding={"codec": "json"})},
    )
    msg = (
        "2026-01-01T00:00:00Z stdout F 192.0.2.1 - - [01/Jan/2026:08:00:00 +0800] "
        '"POST /api?token=unsafe HTTP/2.0" 200 80 "-" "unsafe-agent" 120 1.001 '
        "[prod-school-80] [] 192.0.2.2:80 80 0.721 200 abc123"
    )
    records = [
        msg,
        msg.replace("school", "other"),
        msg.replace("stdout F", "stdout P"),
        msg.replace("stdout", "stderr"),
    ]
    result = vector(cfg, [dict(message=m) for m in records])
    assert len(result) == 1 and "unsafe" not in json.dumps(result)
    e = result[0]
    assert (e["domain"], e["server_ip"], e["path"], e["trace_id"]) == (
        "school.example.org",
        "nginx-school",
        "/api",
        "abc123",
    )
    assert e["upstreamtime"] == 0.721 and e["request_method"] == "POST"


def nginx_queries(sql, j, board=False):
    panels = {p["id"]: p for p in dashboard.walk(j)}

    def bind(q, span=900, project="'*'", site="'*'", status="All", domain="'*'"):
        values = dict(
            project=project,
            site=site,
            domain=domain,
            status=f"'{status}'",
            uri="'/api'",
            cip="'192.0.2.1'",
            cal_interval="'60'",
        )
        for name, value in values.items():
            q = q.replace("${" + name + ":singlequote}", value)
        return q.replace("$__fromTime", f"toDateTime(toUnixTimestamp(now())-{span})").replace(
            "$__toTime", "now()"
        )

    queries = [v["query"] for v in j["templating"]["list"] if v["type"] == "query"]
    queries.extend(t["rawSql"] for p in panels.values() for t in p.get("targets", []))
    sql("USE demo;SET max_threads=2;" + ";\n".join(bind(q) + " FORMAT Null" for q in queries))
    if board:
        q = panels[310]["targets"][0]["rawSql"]
        checks = []
        expected_rows = []
        for span in (900, 86400, 7 * 86400, 180 * 86400):
            for kw, expected, slow in [
                ({}, 4, 1),
                ({"project": "'portal'"}, 3, 1),
                ({"site": "'nginx-school'"}, 1, 0),
                ({"status": "5XX"}, 1, 0),
                ({"domain": "'unlisted.example.org'"}, 0, 0),
                ({"project": "'academy','portal'", "domain": "'web.example.org'"}, 3, 1),
            ]:
                checks.append(bind(q, span, **kw))
                ratio = {0: r"\N", 1: "0", 3: "100", 4: "75"}[expected]
                expected_rows.append([str(expected), str(int(expected > 0)), ratio, str(slow)])
        for pid in [180, 315, 317, 137]:
            query = bind(panels[pid]["targets"][0]["rawSql"])
            checks.append(f"SELECT count() FROM ({query})")
            expected_rows.append([{180: "4", 315: "2", 317: "1", 137: "0"}[pid]])
        actual = sql("USE demo;SET max_threads=2;" + ";\n".join(checks))
        assert [line.split("\t") for line in actual.splitlines()] == expected_rows, actual
    print("NGINX", len(queries), "queries OK", flush=True)


def combined(sql):
    spec = yaml.safe_load(
        (ROOT / "docker-compose/vector/nginx-access/catalog.example.yaml").read_text()
    )
    for name, service, domain, times in [
        ("portal", "nginx-web", "web.example.org", [0.999, 1.0, 1.001]),
        ("academy", "nginx-school", "school.example.org", [0.1]),
    ]:
        _, _, schema, views, j = nginx.build(name, "nginx-web", *fixtures("nginx"), CUT)
        sql((schema + "\n" + views).replace("${DATABASE}", "demo"))
        table = "demo.nginx_" + name + "_access"
        sql(
            f"""INSERT INTO {table} (timestamp,createdtime,server_ip,domain,status,responsetime,client_ip,path,top_path) SELECT now()-60,now(),'{service}','{domain}',{503 if name=='academy' else 200},arrayJoin({times}),'192.0.2.1','/api','/api';
        INSERT INTO {table} (timestamp,createdtime,server_ip,domain,status) VALUES (now()-60,now(),'{service}','unlisted.example.org',500),(now()-60,now(),'other','{domain}',500)"""
        )
        if name == "portal":
            nginx_queries(sql, j)
    views, j = nginx_dashboard.board(spec, "demo")
    sql(views)
    nginx_queries(sql, j, True)


def database():
    cid = docker(
        "run",
        "--rm",
        "-d",
        "--pull",
        "never",
        "--network",
        "none",
        "--cpus",
        "2",
        "--memory",
        "1500m",
        "--memory-swap",
        "1500m",
        "-e",
        "CLICKHOUSE_SKIP_USER_SETUP=1",
        CH,
    ).strip()

    def sql(s):
        return docker("exec", "-i", cid, "clickhouse-client", "--multiquery", data=s + "\n")

    try:
        for _ in range(40):
            time.sleep(1)
            if (
                subprocess.run(
                    ["docker", "exec", cid, "clickhouse-client", "-q", "SELECT 1"], capture_output=True
                ).returncode
                == 0
            ):
                break
        sql("CREATE DATABASE demo;CREATE USER vvg_rollup_owner HOST NONE;CREATE USER writer;")
        schema = (ROOT / "docker-compose/clickhouse/initdb-access.sql.example").read_text()
        for project, table in [
            ("store", "store_gateway_access"),
            ("saas", "gateway_access"),
            ("nginx_demo", "nginx_demo_access"),
        ]:
            ddl = (
                schema.replace("store_gateway_access", table)
                if project != "saas"
                else (ROOT / "docker-compose/clickhouse/initdb/001-gateway-schema.sql")
                .read_text()
                .replace("gateway_logs", "demo")
            )
            setup = (
                ddl
                + "\nUSE demo;\n"
                + ";\n".join(rollups.ddl(project, table, CUT))
                + f";GRANT INSERT ON demo.{table} TO writer;"
            )
            sql(setup.replace("${DATABASE}", "demo"))
            docker(
                "exec",
                "-i",
                cid,
                "clickhouse-client",
                "--user",
                "writer",
                data=f"INSERT INTO demo.{table} (timestamp,createdtime,server_ip,domain,status,responsetime,business_code) SELECT now()-INTERVAL 2 DAY,now(),'gateway','example.org',200,arrayJoin([0.999,1.0,1.001]),{200 if project=='store' else 0}\n",
            )
            tests = ["USE demo", "SET max_threads=2"]
            for tier in rollups.LEVELS:
                tests.append(
                    f"SELECT throwIf(sum(requests)!=3 OR sum(slow)!=1 OR sum(accepted)!=3) FROM {rollups.rollup_table(project,tier)}"
                )
            j = (
                nginx.build("demo", "nginx-web", *fixtures("nginx"), CUT)[-1]
                if project == "nginx_demo"
                else dashboard.build(
                    json.loads(dashboard.BASE.read_text(encoding="utf8")), project == "store", table
                )
            )
            for p in dashboard.walk(j):
                if p["id"] < 300 and p["id"] not in (94, 112):
                    continue
                q = (
                    p["targets"][0]["rawSql"]
                    .replace("${gateway:singlequote}", "'gateway'")
                    .replace("${domain:singlequote}", "'*'")
                    .replace("${status:singlequote}", "'All'")
                )
                for span in (900, 86400 * 180):
                    tests.append(
                        q.replace("$__fromTime", f"toDateTime(toUnixTimestamp(now())-{span})").replace(
                            "$__toTime", "now()"
                        )
                        + " FORMAT Null"
                    )
            sql(";\n".join(tests))
            print(project, "SQL, grants, 999/1000/1001 ms and three tiers OK")
        combined(sql)
        nginx_queries(sql, access_direct_replay.run(docker, vector, sql))
    finally:
        docker("stop", "-t", "25", cid)


if __name__ == "__main__":
    replay()
    database()
