"""Generate one isolated NGINX project from its live host collector and VVG sink."""

import re
from .pipeline import ROOT, producer, consumer
from .rollups import ddl, outcomes
from .overview import integrate, DS, panel


def build(name, service, live, raw, cutoff):
    if not re.fullmatch("[a-z][a-z0-9-]{1,22}", name) or not re.fullmatch(
        "[a-z][a-z0-9-]{1,50}", service
    ):
        raise ValueError("Use a stable project and service slug")
    project = "nginx_" + name.replace("-", "_")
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
    dash = dict(
        uid="vvg-" + project.replace("_", "-"),
        title=name + " · NGINX 访问分析",
        editable=False,
        refresh="",
        time={"from": "now-15m", "to": "now"},
        schemaVersion=41,
        links=[
            dict(
                type="link", url="https://db-ip.com", title="IP Geolocation by DB-IP", targetBlank=True
            )
        ],
        panels=[],
        templating={"list": []},
    )
    domain = "(${domain:singlequote} = '*' OR domain = ${domain:singlequote})"
    query = f"SELECT '*' AS domain UNION ALL SELECT domain FROM (SELECT domain FROM {table} PREWHERE $__timeFilter(timestamp) GROUP BY domain ORDER BY count() DESC LIMIT 100)"
    dash["templating"]["list"].append(
        dict(
            type="query",
            name="domain",
            label="域名",
            datasource=DS,
            query=query,
            definition=query,
            refresh=2,
            multi=False,
            includeAll=False,
            allowCustomValue=False,
            current=dict(text="*", value="*"),
            options=[],
        )
    )
    dash = integrate(dash, project, table, "1=1", domain, "1=1")
    dash["description"] = (
        "按 NGINX 请求计数。HTTP 1xx 至 3xx 计入正常响应，4xx 归为请求拒绝，5xx 和无效状态归为技术异常。"
    )
    for p in dash["panels"]:
        sql = p["targets"][0]["rawSql"]
        if p["id"] in (310, 311):
            p["description"] = dash["description"]
        if p["id"] == 311:
            sql = sql.replace(',sum(unknown) AS "业务码缺失"', "")
        if p["id"] == 314:
            p["title"] = "异常请求 · 所选末 24 小时内"
            sql = sql.replace(', business_code AS "业务码"', "").replace(
                "status,business_code,path", "status,path"
            )
        if p["id"] == 315:
            p["title"] = "域名对比 · 所选末 24 小时内"
            sql = sql.replace("toString(tenant_id)", "domain").replace("租户", "域名")
        if p["id"] == 316:
            p["title"] = "一级路径 · 所选末 24 小时内"
            p["description"] = "按去除查询参数后的首个路径段汇总。"
            sql = re.sub(r"multiIf\(endsWith\(path,.*?'其他'\)", "top_path", sql).replace(
                "环节", "一级路径"
            )
        if p["id"] == 317:
            p["title"] = "HTTP 协议 · 所选末 24 小时内"
            sql = sql.replace("version", "protocol").replace("版本", "协议")
        result, _ = outcomes(project)
        missing = ",countIf(" + result + "='unknown') AS \"缺码\""
        p["targets"][0]["rawSql"] = sql.replace(missing, "")
    detail = f"""SELECT timestamp,domain,request_method,path,status,responsetime,upstreamtime,trace_id
        FROM {table} PREWHERE timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime AND {domain}
        ORDER BY timestamp DESC LIMIT 500"""
    dash["panels"].append(panel(321, "访问明细 · 所选末 24 小时内", detail, "table", 0, 42, 24, 10))
    return a, b, schema, script, dash
