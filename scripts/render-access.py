#!/usr/bin/env python3
"""Render reviewable, private access bundles. Never connect to a backend."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import yaml
from access import dashboard, nginx, ownership, pipeline, rollups

ROOT = pipeline.ROOT


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf8"))


def bundle(a):
    if a.profile == "ownership":
        if not all([a.gateway, a.general, a.pod, a.namespace, a.container, a.tenant]):
            raise ValueError("Set --gateway --general --pod --namespace --container --tenant")
        configs = ownership.consolidate(
            read(a.gateway), read(a.general), a.pod, a.namespace, a.container, a.tenant, a.cutoff
        )
        return dict(zip(["gateway.yaml", "general-transition.yaml", "general-final.yaml"], configs))
    if not re.fullmatch("[a-z][a-z0-9_]{0,62}", a.database):
        raise ValueError("Invalid database")
    datetime.strptime(a.cutoff, "%Y-%m-%d %H:%M:%S")
    files = {}
    if a.profile in ("store", "nginx"):
        if not a.live or not a.raw:
            raise ValueError("Require --live and --raw")
        live = read(a.live)
        raw = read(a.raw)["sinks"]["victorialogs"]
        if a.profile == "nginx":
            if not a.service or not a.name:
                raise ValueError("Set --service and --name")
            p, c, schema, views, j = nginx.build(a.name, a.service, live, raw, a.cutoff)
        else:
            p, c = pipeline.producer(live, raw), pipeline.consumer()
            schema = (ROOT / "docker-compose/clickhouse/initdb-access.sql.example").read_text(
                encoding="utf8"
            )
        files.update(
            {
                "producer.yaml": p,
                "consumer.yaml": c,
                "schema.sql": schema.replace("${DATABASE}", a.database),
            }
        )
    if a.profile != "nginx":
        store = a.profile == "store"
        table = "store_gateway_access" if store else "gateway_access"
        j = dashboard.build(json.loads(dashboard.BASE.read_text(encoding="utf8")), store, table)
        views = "USE ${DATABASE};\n" + ";\n".join(rollups.ddl(a.profile, table, a.cutoff)) + ";\n"
    files["rollups.sql"] = views.replace("${DATABASE}", a.database)
    files["dashboard.json"] = json.dumps(j, ensure_ascii=False, indent=2) + "\n"
    return files


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("profile", choices=["store", "saas", "nginx", "ownership"])
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--database", default="gateway_logs")
    cli.add_argument(
        "--cutoff",
        required=True,
        help="Shanghai YYYY-MM-DD HH:MM:SS for SQL, UTC YYYY-MM-DDTHH:MM:SSZ for ownership",
    )
    for key in ["live", "raw", "gateway", "general"]:
        cli.add_argument("--" + key, type=Path)
    for key in ["name", "service", "pod", "namespace", "container", "tenant"]:
        cli.add_argument("--" + key)
    a = cli.parse_args()
    os.umask(0o077)
    try:
        artifacts = bundle(a)
    except (KeyError, ValueError, TypeError, IndexError, yaml.YAMLError) as e:
        cli.error(
            f"Cannot render {a.profile}: check input schema, stable source IDs and cutoff ({type(e).__name__})"
        )
    a.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    hashes = []
    for name, content in artifacts.items():
        if isinstance(content, dict):
            content = yaml.safe_dump(content, allow_unicode=True, sort_keys=False, width=1024)
        payload = content.encode()
        (a.output / name).write_bytes(payload)
        hashes.append(hashlib.sha256(payload).hexdigest() + "  " + name)
    (a.output / "SHA256SUMS").write_text("\n".join(hashes) + "\n", encoding="ascii", newline="\n")
    print(f"{a.profile}: {len(hashes)} files rendered, no changes applied")


if __name__ == "__main__":
    main()
