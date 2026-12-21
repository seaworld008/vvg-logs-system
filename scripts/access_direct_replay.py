"""Exercise both listeners of two synthetic sites and the shared structured event."""

import http.client
import json
from pathlib import Path
import ssl
import subprocess
import tempfile
import time
import yaml

from access import direct

NGINX = "nginx:1.28.1-alpine"


def sites(bundle, root, domains):
    for file, text in bundle.items():
        if file.endswith((".inc", ".conf")):
            (root / file).write_text(text)
    cert, key = root / "test.crt", root / "test.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    servers = []
    for domain in domains:
        for listener in ("80", "443 ssl"):
            servers.append(f"""server {{
                listen {listener};
                server_name {domain};
                access_log /var/log/nginx/legacy.log combined;
                include /fixture/{domain}.inc;
                return 200 "ok";
            }}""")
    (root / "nginx.conf").write_text(
        """
        events {}
        http {
            include /fixture/http.conf;
            ssl_certificate /fixture/test.crt;
            ssl_certificate_key /fixture/test.key;
        """
        + "\n".join(servers)
        + "\n}\n"
    )
    return ssl.create_default_context(cafile=str(cert))


def requests(docker, cid, domains, ctx):
    for port in (80, 443):
        local = int(docker("port", cid, str(port)).strip().split(":")[-1])
        for domain in domains:
            for attempt in range(30):
                conn = (
                    http.client.HTTPSConnection("127.0.0.1", local, context=ctx, timeout=4)
                    if port == 443
                    else http.client.HTTPConnection("127.0.0.1", local, timeout=4)
                )
                try:
                    conn.connect()
                    break
                except (ConnectionRefusedError, ConnectionResetError):
                    conn.close()
                    if attempt == 29:
                        raise
                    time.sleep(0.2)
            try:
                conn.request(
                    "POST",
                    "/check?token=never-export",
                    "never-export",
                    {
                        "Host": domain,
                        "Cookie": "never-export",
                        "Authorization": "never-export",
                        "User-Agent": "never-export Firefox/1.0",
                    },
                )
                with conn.getresponse() as response:
                    assert response.status == 200 and response.read() == b"ok"
            finally:
                conn.close()


def run(docker, vector, sql):
    spec = yaml.safe_load(direct.asset("direct.example.yaml"))
    for site in spec["sites"]:
        site["project"] = "edge"
    bundle = direct.bundle(spec, "edge-a", "demo", "2026-01-01 00:00:00", 19626)
    domains = [s["domain"] for s in spec["sites"]]
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        logs = root / "logs"
        logs.mkdir()
        ctx = sites(bundle, root, domains)
        cid = docker(
            "run",
            "--rm",
            "-d",
            "--pull",
            "never",
            "-p",
            "127.0.0.1::80",
            "-p",
            "127.0.0.1::443",
            "-v",
            f"{root}:/fixture:ro",
            "-v",
            f"{logs}:/var/log/nginx",
            "--entrypoint",
            "nginx",
            NGINX,
            "-c",
            "/fixture/nginx.conf",
            "-g",
            "daemon off;",
        ).strip()
        try:
            requests(docker, cid, domains, ctx)
        finally:
            docker("stop", "-t", "10", cid)
        assert len((logs / "legacy.log").read_text().splitlines()) == 4
        for domain in domains:
            name = f"vvg-{domain}-access.log"
            lines = (logs / name).read_text().splitlines()
            assert len(lines) == 2
            for offset, line in enumerate(lines):
                event = json.loads(line)
                assert len(event) == 24 and event["host"] == domain
                assert event["uri"] == "/check" and "never-export" not in line
                assert event["scheme"] == ("https" if offset else "http")
                assert bool(event["tls_version"]) == bool(offset)
                rows.append(dict(message=line, file="/var/log/nginx/" + name, source_offset=offset))

    cfg = bundle["vector.yaml"]
    transforms = {k: cfg["transforms"][k] for k in ("parse", "search", "geo")}
    # No external MMDB in CI. Exercise the real sink mapping after the lookup.
    transforms["geo"]["source"] = transforms["geo"]["source"].removeprefix(direct.pipeline.geo_fields())
    transforms["reject"] = dict(
        type="remap",
        inputs=cfg["sinks"]["rejected"]["inputs"],
        source='. = {"reason": "invalid_access"}',
    )
    fixture = dict(
        sources=dict(web=dict(type="stdin", decoding={"codec": "json"})),
        transforms=transforms,
        sinks=dict(
            out=dict(type="console", inputs=["geo", "search", "reject"], encoding={"codec": "json"})
        ),
    )
    bad = [dict(rows[0], file=rows[-1]["file"]), dict(rows[0], message="never-export")]
    output = vector(fixture, rows + bad)
    assert "never-export" not in json.dumps(output)
    assert output.count({"reason": "invalid_access"}) == len(bad), output
    detail = [r for r in output if "createdtime" in r]
    search = [r for r in output if "_msg" in r]
    assert len(detail) == len(search) == 4
    assert {r["trace_id"] for r in search} == {r["trace_id"] for r in detail}
    assert all(r["trace_id"] in r["_msg"] and r["level"] == "info" for r in search)
    assert all("message" not in r and "_msg" not in r for r in detail)
    sql(bundle["schema.sql"] + "\n" + bundle["rollups.sql"])
    sql(
        "SET date_time_input_format='best_effort'; INSERT INTO demo.nginx_edge_access FORMAT JSONEachRow\n"
        + "\n".join(json.dumps(r) for r in detail)
    )
    assert sql("SELECT count(), uniqExact(trace_id) FROM demo.nginx_edge_access").strip() == "4\t4"
    assert sql("SELECT sum(requests) FROM demo.vvg_nginx_edge_s1000_1d").strip() == "4"
    sql(bundle["verify.sql"])
    return json.loads(bundle["dashboard.json"])
