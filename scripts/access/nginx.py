"""Generate one isolated NGINX project from its live host collector and VVG sink."""

import re
from .pipeline import ROOT, producer, consumer
from .rollups import ddl
from .nginx_dashboard import render, project_id


def build(name, service, live, raw, cutoff):
    if not re.fullmatch("[a-z][a-z0-9-]{1,50}", service):
        raise ValueError("Use a stable project and service slug")
    project = project_id(name)
    table = project + "_access"
    topic, group = f"access.prod.nginx-{name}.v1", f"clickhouse.prod.nginx-{name}.v1"
    wd = ROOT / "docker-compose/vector/access-analytics"
    parser = (wd.parent / "nginx-access/parse.vrl").read_text(encoding="utf8")
    a = producer(live, raw, nginx_service=service)
    # NGINX access_log must already be a single owned JSON source, distinct from error_log.
    markers = [
        v
        for k, v in live["transforms"].items()
        if k.startswith("identify_") and f'.service = "{service}"' in v.get("source", "")
    ]
    if len(markers) != 1 or len(markers[0]["inputs"]) != 1:
        raise ValueError("Identify exactly one existing access file owner")
    if not {'.log_type = "access"', '.log_format = "nginx"'}.issubset(markers[0]["source"].splitlines()):
        raise ValueError("Expected a dedicated NGINX access log")
    source = live["sources"][markers[0]["inputs"][0]]
    if source["type"] != "file" or source.get("ignore_checkpoints") or not source.get("include"):
        raise ValueError("Invalid access log source")
    # Retain all pre-existing masking and log normalization rules for the raw route.
    a["transforms"]["access_parse"]["source"] = parser
    a["sinks"]["access_queue"].update(topic=topic)
    a["sinks"]["access_queue"]["sasl"]["username"] = project + "-producer"
    b = consumer()
    b["sources"]["structured"].update(topics=[topic], group_id=group)
    b["sources"]["structured"]["sasl"]["username"] = project + "-consumer"
    b["sinks"]["clickhouse"]["table"] = table
    schema = (
        (ROOT / "docker-compose/clickhouse/initdb-access.sql.example")
        .read_text(encoding="utf8")
        .replace("store_gateway_access", table)
        .replace("upstreamtime Float32", "upstreamtime Nullable(Float32)")
        .replace("length UInt32", "length UInt64")
    )
    script = "USE ${DATABASE};\n" + ";\n".join(ddl(project, table, cutoff)) + ";\n"
    dash = render(project, table, name)
    return a, b, schema, script, dash


def ingress_parsers(spec, catalog):
    """Render isolated VRL sources. The caller owns source paths and project sinks."""
    import json
    from .nginx_dashboard import catalog_rows

    allowed = set(catalog_rows(catalog))
    if not isinstance(spec, list) or not spec:
        raise ValueError("No ingress mappings")
    by_project = {}
    seen = set()
    for item in spec:
        if not isinstance(item, dict) or set(item) != {"upstream", "project", "site", "domain"}:
            raise ValueError("Unexpected ingress mapping fields")
        upstream = item["upstream"]
        name, site, domain = (item[k] for k in ("project", "site", "domain"))
        if (
            (name, site, domain) not in allowed
            or not re.fullmatch("[a-z0-9][a-z0-9.-]{0,252}", upstream)
            or upstream in seen
        ):
            raise ValueError("Unknown or ambiguous ingress mapping")
        seen.add(upstream)
        by_project.setdefault(name, {})[upstream] = dict(site=site, domain=domain)
    assets = ROOT / "docker-compose/vector/nginx-access"
    adapter = (assets / "ingress.vrl").read_text(encoding="utf8")
    parser = (assets / "parse.vrl").read_text(encoding="utf8")
    return {
        f"ingress-{name}.vrl": adapter.replace("__ROUTES__", json.dumps(routes, sort_keys=True))
        + "\n"
        + parser
        for name, routes in sorted(by_project.items())
    }
