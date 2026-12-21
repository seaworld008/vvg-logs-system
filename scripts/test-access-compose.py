#!/usr/bin/env python3
"""Exercise Compose interpolation and the local preflight with isolated fixtures."""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import yaml
from access import deployment, direct, nginx

sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
from test_access_pipeline import CUT, fixtures, HOST

spec = importlib.util.spec_from_file_location(
    "check", Path(__file__).with_name("check-access-deployment.py")
)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test(root):
    # Do not fetch a production database or create containers in this check.
    data = b"offline fixture"
    check.SHA256 = hashlib.sha256(data).hexdigest()
    image = "registry.example.org/vector:0.64.0-alpine@sha256:" + "a" * 64
    web = root / "direct"
    for folder in ("logs", "config", "state", "secrets/clickhouse"):
        (web / folder).mkdir(parents=True)
    files = direct.bundle(
        yaml.safe_load(direct.asset("direct.example.yaml")), "edge-a", "demo", CUT, 19626
    )
    for field in ("username", "password"):
        (web / "secrets/clickhouse" / field).write_text("fixture")
    (web / "config" / check.MMDB).write_bytes(data)
    (web / "compose.yaml").write_text(files["compose.yaml"])
    (web / ".env").write_text(
        files["env.example"].replace("NGINX_LOG_DIR=", f"NGINX_LOG_DIR={web}/logs")
    )
    vector = files["vector.yaml"]
    (web / "config/vector.yaml").write_text(yaml.safe_dump(vector))
    assert check.check([web], direct=True) == 0
    vector["sources"]["web"]["include"].append("/var/log/nginx/*")
    (web / "config/vector.yaml").write_text(yaml.safe_dump(vector))
    assert check.check([web], direct=True) == 1
    dirs = []
    for i, name in enumerate(["portal", "academy"]):
        d = root / name
        dirs.append(d)
        files = deployment.startup("demo", name, 19626 + i)
        for folder in ("config", "state", "secrets/kafka", "secrets/clickhouse"):
            (d / folder).mkdir(parents=True)
        for key in ("kafka/access", "clickhouse/username", "clickhouse/password"):
            (d / "secrets" / key).write_text("fixture")
        (d / "config" / check.MMDB).write_bytes(data)
        consumer = nginx.build(name, "nginx-web", *fixtures("nginx"), CUT)[1]
        (d / "config/vector.yaml").write_text(yaml.safe_dump(consumer))
        (d / "compose.yaml").write_text(files["consumer.compose.yaml"])
        env = dict(line.split("=", 1) for line in files["consumer.env.example"].splitlines())
        env.update(VECTOR_IMAGE=image, CLICKHOUSE_URL="http://db.example.org:8123")
        (d / ".env").write_text("".join(f"{key}={value}\n" for key, value in env.items()))
        item = check.inspect_consumer(d)
        assert item["project"] == item["container"] == f"vector-nginx-{name}"
        assert item["table"] == ("demo", f"nginx_{name}_access")
        assert item["port"] == 19626 + i
        assert yaml.safe_load(files["scrape.yaml"])[0]["static_configs"][0]["targets"] == [
            item["container"] + ":9599"
        ]
    assert check.check(dirs) == 0
    for key in ("kafka/access", "clickhouse/username", "clickhouse/password"):
        secret = d / "secrets" / key
        for suffix in (b"\n", b"\r\n", b"\r"):
            secret.write_bytes(b"fixture" + suffix)
            try:
                check.inspect_consumer(d)
            except check.InvalidDeployment as exc:
                assert "CR or LF" in str(exc) and "fixture" not in str(exc)
            else:
                raise AssertionError("Vector secret with a line ending passed preflight")
        secret.write_bytes(b"fixture")
    assert check.check(dirs) == 0
    (d / ".env").write_text((d / ".env").read_text().replace("19627", "19626"))
    assert check.check(dirs) == 1
    (d / "config" / check.MMDB).write_bytes(b"invalid")
    assert check.check([d]) == 1
    (d / "secrets/kafka/access").chmod(0o644)
    assert check.check([d]) == 1
    inventory = deployment.ASSETS.parent / "nginx-access/nginx.inventory.example.yaml"
    base = HOST["render"](yaml.safe_load(inventory.read_text()))[1]
    (root / "compose.yaml").write_text(yaml.safe_dump(base))
    (root / "producer.override.yaml").write_text(files["producer.override.yaml"])
    command = [
        "docker",
        "compose",
        "-f",
        "compose.yaml",
        "-f",
        "producer.override.yaml",
        "config",
        "--format",
        "json",
    ]
    opts = dict(cwd=root, capture_output=True, env=dict(os.environ, VECTOR_IMAGE=image))
    assert subprocess.run(command, **opts).returncode != 0
    opts["env"].update(VICTORIALOGS_URL="http://logs.example.org:9428", VICTORIALOGS_TENANT_ID="99:99")
    s = json.loads(subprocess.run(command, check=True, **opts).stdout)["services"]["vector"]
    assert s["pull_policy"] == "never" and s["environment"]["VICTORIALOGS_TENANT_ID"] == "99:99"
    assert {v["target"] for v in s["volumes"]} == {
        v.split(":")[1] for v in base["services"]["vector"]["volumes"]
    }
    print("Access Compose and negative cases OK")


if __name__ == "__main__":
    os.umask(0o077)
    with TemporaryDirectory() as temp:
        test(Path(temp))
