#!/usr/bin/env python3
"""Check local access consumers together, without contacting a broker or printing secrets."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import urlsplit

import yaml

MMDB = "dbip-city-lite-2026-09.mmdb"
SHA256 = "05a10861259c7966cb54d7181ef8c360de8c8829d182098c0e62a9b7d54cd50d"


class InvalidDeployment(Exception):
    pass


def require(ok, message):
    if not ok:
        raise InvalidDeployment(message)


def inspect_consumer(root, direct=False):
    root = root.resolve(strict=True)
    for key in (
        ".env",
        *([] if direct else ["secrets/kafka/access"]),
        "secrets/clickhouse/username",
        "secrets/clickhouse/password",
    ):
        f = root / key
        require(
            f.is_file()
            and not f.is_symlink()
            and stat.S_IMODE(f.stat().st_mode) == 0o600
            and f.stat().st_size > 0,
            f"check {key} (nonempty file, mode 0600)",
        )
        data = f.read_bytes()
        require(data.strip(), f"check {key} (empty file)")
        if key != ".env":
            require(b"\r" not in data and b"\n" not in data, f"check {key} (CR or LF in Vector secret)")
    result = subprocess.run(
        ["docker", "compose", "--env-file", ".env", "-f", "compose.yaml", "config", "--format", "json"],
        capture_output=True,
        cwd=root,
        timeout=30,
    )
    require(not result.returncode, "Compose failed, check required variables and YAML locally")
    doc = json.loads(result.stdout)
    s = doc["services"]["vector" if direct else "consumer"]
    require(
        s.get("read_only")
        and s.get("pull_policy") == "never"
        and re.fullmatch(r"[^\s@]+:0\.64\.0-alpine@sha256:[a-f0-9]{64}", s["image"]),
        "check pinned offline Vector image and read-only root",
    )
    env = s["environment"]
    if not direct:
        url = urlsplit(env["CLICKHOUSE_URL"])
        require(
            url.scheme in ("http", "https")
            and url.hostname
            and url.username is None
            and not url.query
            and not url.fragment,
            "invalid ClickHouse endpoint or embedded credentials",
        )
        require(re.fullmatch("[a-z][a-z0-9_]{0,62}", env["CLICKHOUSE_DATABASE"]), "invalid database")
    require(len(s["ports"]) == 1, "unexpected exposed ports")
    port = s["ports"][0]
    require(
        port.get("host_ip") == "127.0.0.1"
        and port["target"] == 9599
        and 1024 <= int(port["published"]) <= 65535,
        "check loopback metrics port",
    )
    mounts = {v["target"]: v for v in s["volumes"]}
    for dest, src in (
        ("/etc/vector", "config"),
        *([] if direct else [("/run/secrets/kafka", "secrets/kafka")]),
        ("/run/secrets/clickhouse", "secrets/clickhouse"),
        ("/var/lib/vector", "state"),
    ):
        m = mounts[dest]
        require(
            m["type"] == "bind"
            and (root / src).is_dir()
            and Path(m["source"]).samefile(root / src)
            and m.get("read_only", False) == (src != "state"),
            f"check mount {dest}",
        )
    cfg = yaml.safe_load((root / "config/vector.yaml").read_text(encoding="utf8"))
    sink = cfg["sinks"]["clickhouse"]
    if direct:
        require(set(doc["services"]) == {"vector"}, "expected an isolated collector")
        source = cfg["sources"]["web"]
        log = mounts["/var/log/nginx"]
        paths = source["include"]
        require(
            log["type"] == "bind"
            and log["read_only"]
            and Path(log["source"]).is_dir()
            and Path(log["source"]).resolve() != Path("/"),
            "check read-only log directory",
        )
        require(
            set(cfg["sources"]) == {"web", "internal_metrics"}
            and source["type"] == "file"
            and not source.get("ignore_checkpoints")
            and paths
            and all(
                re.fullmatch(r"/var/log/nginx/vvg-[a-z0-9.-]+-access\.log(?:-\?{8})?", p) for p in paths
            ),
            "check per-domain JSON file ownership",
        )
        for key in ("victorialogs", "clickhouse"):
            output = cfg["sinks"][key]
            url = urlsplit(output["endpoint"])
            require(
                url.scheme in ("http", "https")
                and url.hostname
                and not url.username
                and not url.path
                and not url.query
                and not url.fragment
                and url.port,
                "check direct endpoints",
            )
            require(
                output["buffer"]["type"] == "disk"
                and output["buffer"]["when_full"] == "block"
                and output["acknowledgements"]["enabled"] is True,
                "check direct buffers",
            )
        require(re.fullmatch(r"nginx_[a-z0-9_]+_access", sink["table"]), "check NGINX table")
    else:
        source = cfg["sources"]["structured"]
        require(
            len(source["topics"]) == 1 and sink["database"] == "${CLICKHOUSE_DATABASE}",
            "check access topic and database binding",
        )
    require(
        cfg["enrichment_tables"]["geoip_table"]["path"] == "/etc/vector/" + MMDB,
        "unexpected GeoIP path",
    )
    digest = hashlib.sha256()
    with (root / "config" / MMDB).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    require(digest.hexdigest() == SHA256, "check GeoIP SHA-256")
    if direct:
        return dict(
            project=doc["name"],
            port=int(port["published"]),
            state=(root / "state").resolve(),
            table=(sink["database"], sink["table"]),
            **{"file:" + path: Path(log["source"]).resolve() for path in paths},
        )
    return dict(
        project=doc["name"],
        container=s["container_name"],
        port=int(port["published"]),
        state=(root / "state").resolve(),
        topic=source["topics"][0],
        group=source["group_id"],
        table=(env["CLICKHOUSE_DATABASE"], sink["table"]),
    )


def check(roots, direct=False):
    kind = "direct collector" if direct else "consumer"
    seen = {}
    for n, root in enumerate(roots, 1):
        try:
            for field, value in inspect_consumer(root, direct).items():
                key = (field, value)
                require(key not in seen, f"duplicate {field} with {kind} #{seen.get(key)}")
                seen[key] = n
        except InvalidDeployment as exc:
            print(f"{kind} #{n}: {exc}", file=sys.stderr)
            return 1
    print(
        f"PASS: {len(roots)} local {kind} configurations. Check connectivity and ingestion separately."
    )
    return 0


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--nginx-direct", action="store_true", help="Check new direct collectors")
    cli.add_argument("directories", nargs="+", type=Path)
    try:
        args = cli.parse_args()
        sys.exit(check(args.directories, args.nginx_direct))
    except (OSError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired, yaml.YAMLError):
        sys.exit("Check Compose, config/vector.yaml, state, secrets and pinned GeoIP files locally")
