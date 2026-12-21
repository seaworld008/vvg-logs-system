"""Standalone access collector for a new host. Do not mutate an existing collector."""

import json
import re
from . import dashboard, nginx_dashboard, pipeline, rollups

ASSETS = pipeline.ASSETS.parent / "nginx-access"


def endpoint(url):
    # A deployment inventory may contain origins only, never credentials or Vector interpolation.
    match = re.fullmatch(r"https?://[a-zA-Z0-9][a-zA-Z0-9.-]*:([0-9]{1,5})", url)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("Provide an HTTP(S) origin with an explicit port")
    return url


def inventory(spec, pod):
    if not pod or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", pod):
        raise ValueError("Set a stable --pod host label")
    if set(spec) != {"sites", "clickhouse_url", "victorialogs_url"}:
        raise ValueError("Unexpected deployment fields")
    rows = nginx_dashboard.catalog_rows(spec["sites"])
    name, service, _ = rows[0]
    domains = []
    for project, site, domain in rows:
        if (project, site) != (name, service):
            raise ValueError("Use one project and one service per collector")
        if len(domain) > 230 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in domain.split(".")
        ):
            raise ValueError("Use a literal lower-case DNS name")
        domains.append(domain)
    return name, service, domains


def asset(name):
    return (ASSETS / name).read_text(encoding="utf8")


def collector(spec, name, service, pod, domains, db, table):
    c = pipeline.consumer()
    files = ["/var/log/nginx/vvg-" + domain + "-access.log" for domain in domains]
    src = dict(
        type="file",
        include=files + [f + "-????????" for f in files],
        exclude=["**/*.gz"],
        read_from="beginning",
        offset_key="source_offset",
        fingerprint=dict(strategy="checksum", lines=1),
        max_line_bytes=2097152,
        rotate_wait_secs=600,
        glob_minimum_cooldown_ms=1000,
    )
    parse = f'filename = string!(.file)\nposition = to_int!(.source_offset)\n.service = "{service}"\n'
    parse += (
        asset("parse.vrl")
        + "\n"
        + asset("direct-fields.vrl").replace("__DOMAINS__", json.dumps(domains))
    )
    search = asset("direct-search.vrl").replace("__PROJECT__", name).replace("__POD__", pod)
    geo = (
        pipeline.geo_fields()
        + """
.createdtime = format_timestamp!(now(), "%+")
.timestamp = string!(del(.access_time))
"""
    )
    transforms = {}
    for key, source, vrl in [
        ("parse", "web", parse),
        ("search", "parse", search),
        ("geo", "parse", geo),
    ]:
        transforms[key] = dict(pipeline.remap([source], vrl), reroute_dropped=True)

    def disk():
        return dict(type="disk", max_size=2147483648, when_full="block")

    ch = c["sinks"]["clickhouse"]
    ch.update(endpoint=endpoint(spec["clickhouse_url"]), database=db, table=table, buffer=disk())
    labels = {k: "{{ " + k + " }}" for k in ("cluster", "namespace", "container", "pod", "level")}
    vl = dict(
        type="loki",
        inputs=["search"],
        endpoint=endpoint(spec["victorialogs_url"]),
        path="/insert/loki/api/v1/push",
        labels=labels,
        encoding={"codec": "json"},
        batch=dict(max_bytes=1048576, max_events=1000, timeout_secs=3),
        request=dict(concurrency=2, timeout_secs=30),
        acknowledgements={"enabled": True},
        compression="gzip",
        buffer=disk(),
        healthcheck={"enabled": False},
    )
    return dict(
        data_dir=c["data_dir"],
        timezone=c["timezone"],
        secret={"clickhouse_auth": c["secret"]["clickhouse_auth"]},
        enrichment_tables=c["enrichment_tables"],
        sources=dict(web=src, internal_metrics=c["sources"]["internal_metrics"]),
        transforms=transforms,
        sinks=dict(
            clickhouse=ch,
            victorialogs=vl,
            metrics=c["sinks"]["metrics"],
            rejected=dict(type="blackhole", inputs=[k + ".dropped" for k in transforms]),
        ),
    )


def bundle(spec, pod, db, cutoff, port):
    name, service, domains = inventory(spec, pod)
    project = nginx_dashboard.project_id(name)
    table = project + "_access"
    schema = (pipeline.ROOT / "docker-compose/clickhouse/initdb-nginx-direct.sql.example").read_text(
        encoding="utf8"
    )
    schema = schema.replace("${TABLE}", table)
    views = "USE ${DATABASE};\n" + ";\n".join(rollups.ddl(project, table, cutoff)) + ";\n"
    board = nginx_dashboard.render(project, table, name)
    board["links"] = [link for link in board["links"] if link.get("url") == "https://db-ip.com"]
    configure_board(board, table, name, service, domains)
    env = (pipeline.ASSETS / "env.example").read_text(encoding="utf8")
    image = next(line for line in env.splitlines() if line.startswith("VECTOR_IMAGE="))
    files = {
        "http.conf": asset("direct-format.conf"),
        "vector.yaml": collector(spec, name, service, pod, domains, db, table),
        "compose.yaml": asset("direct-compose.yaml"),
        "env.example": f"COMPOSE_PROJECT_NAME=vvg-{name}\n{image}\nACCESS_METRICS_PORT={port}\n"
        "NGINX_LOG_DIR=\n",
        "schema.sql": f"USE {db};\n" + schema.replace("${DATABASE}", db),
        "rollups.sql": views.replace("${DATABASE}", db),
        "dashboard.json": json.dumps(board, ensure_ascii=False, indent=2) + "\n",
        "verify.sql": verify_sql(db, project, table),
    }
    for domain in domains:
        files[domain + ".inc"] = (
            f"access_log /var/log/nginx/vvg-{domain}-access.log vvg_direct buffer=64k flush=1s;\n"
        )
    return files


def verify_sql(db, project, table):
    levels = [rollups.rollup_table(project, level) for level in rollups.LEVELS]
    return (
        f"""USE {db};
SELECT domain, count() AS requests, uniqExact(trace_id) AS ids,
       countIf(position(path, '?') > 0) AS with_query, max(timestamp) AS newest
FROM {table} WHERE timestamp >= now() - INTERVAL 15 MINUTE GROUP BY domain;
SELECT 'detail' AS tier, count() AS n, countIf(responsetime > 1) AS slow
FROM {table} WHERE timestamp >= yesterday() AND timestamp < today()
"""
        + "".join(
            f"UNION ALL SELECT '{level}', sum(requests), sum(slow) FROM {level} "
            "WHERE bucket >= yesterday() AND bucket < today()\n"
            for level in levels
        )
        + ";\n"
    )


def configure_board(board, table, name, service, domains):
    """Keep the shared layout, including quiet sites and only measurable dimensions."""
    domain = next(v for v in board["templating"]["list"] if v["name"] == "domain")
    choices = ", ".join(repr(d) for d in ["*", *domains])
    domain["query"] = domain["definition"] = f"SELECT arrayJoin([{choices}]) AS domain"
    panels = {p["id"]: p for p in dashboard.walk(board)}
    _, domain_filter, _ = nginx_dashboard.selectors(None)
    scope = f"FROM {table} PREWHERE {nginx_dashboard.DAY} AND {domain_filter} AND {dashboard.STATUS}"
    extra = {
        157: ("操作系统", "client_os_family"),
        154: ("浏览器", "client_browser_family"),
        159: ("协议", "protocol"),
        158: ("状态码", "toString(status)"),
        160: ("一级路径", "top_path"),
        196: ("指定 IP 的请求方法", "request_method"),
        194: ("指定 IP 的域名", "domain"),
    }

    def replace(pid, title, sql):
        panel = panels[pid]
        panel.update(title=title, description="按所选域名及状态统计，最多取所选末 24 小时。")
        panel["targets"][0]["rawSql"] = sql
        panel["fieldConfig"]["overrides"] = []
        panel.pop("transformations", None)

    for pid, (label, field) in extra.items():
        condition = " AND client_ip = ${cip:singlequote}" if pid in (194, 196) else ""
        replace(
            pid,
            label + "分布",
            f'SELECT {field} AS "{label}",count() AS "请求量" {scope}{condition} '
            f"GROUP BY {field} ORDER BY 2 DESC LIMIT 30",
        )

    replace(
        133,
        "慢请求占比（超过 1 秒）",
        f"SELECT toStartOfMinute(timestamp) AS time,countIf(responsetime>1)/count() AS value {scope} GROUP BY time ORDER BY time",
    )
    replace(
        149,
        "每 10 分钟 HTTP 错误",
        f"""SELECT toStartOfInterval(timestamp,INTERVAL 10 MINUTE) AS time,
            countIf(status BETWEEN 400 AND 499) AS "4xx",countIf(status>=500) AS "5xx" {scope} GROUP BY time ORDER BY time""",
    )
    replace(
        167,
        "上游响应 P90 前 30 个路径（至少 10 次）",
        f"""SELECT path AS "路径",round(quantileTDigest(0.90)(upstreamtime)*1000) AS "P90 ms",
            count() AS "样本" {scope} AND upstreamtime IS NOT NULL GROUP BY path HAVING count()>=10 ORDER BY 2 DESC LIMIT 30""",
    )

    for pid in nginx_dashboard.DETAILS:
        panel = panels[pid]
        for item in panel["fieldConfig"]["overrides"]:
            for prop in item["properties"]:
                if prop["id"] == "links":
                    for link in prop["value"]:
                        if "/d/vvg-log-search/" in link["url"]:
                            link["title"] = "检索结构化访问日志"
                            link["url"] = (
                                "/d/vvg-log-search/log-search?from=${__from}&to=${__to}"
                                f"&var-cluster=%5E{name}%24&var-namespace=web&var-service={service}"
                                "&var-pod=$__all&var-level=$__all&var-message=${__value.raw:percentencode}"
                            )
        panel["description"] = "按请求标识联查 VictoriaLogs。需先在检索大屏登记项目。"
    detail = panels[180]["targets"][0]
    detail["rawSql"] = detail["rawSql"].replace(
        "nullIf(trace_id",
        "scheme, protocol, tls_version, upstream_status, cache_status, client_os_family, client_browser_family, nullIf(trace_id",
    )
