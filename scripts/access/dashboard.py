"""Derive production Gateway dashboards from a KubeDoor export, without saved filter values."""

import copy
import re
from pathlib import Path

DS = {"type": "grafana-clickhouse-datasource", "uid": "gateway-clickhouse"}
GATES = ["gateway", "mini-gateway", "internal-gateway", "activity-gateway"]
BASE = (
    Path(__file__).resolve().parents[2]
    / "docker-compose/grafana/routes/gateway-clickhouse/dashboards/gateway-observability.json"
)


STATUS = "(${status:singlequote}='All' OR toString(status)=${status:singlequote} OR concat(toString(intDiv(status,100)), 'XX')=${status:singlequote})"


def walk(obj):
    for panel in obj.get("panels", []):
        yield panel
        yield from walk(panel)


def custom(name, label, pairs, multi=False):
    options = [dict(text=k, value=v, selected=not multi and i == 0) for i, (k, v) in enumerate(pairs)]
    return dict(
        name=name,
        label=label,
        type="custom",
        options=options,
        hide=0,
        query=", ".join(k if k == v else f"{k} : {v}" for k, v in pairs),
        multi=multi,
        includeAll=multi,
        allowCustomValue=False,
        current=dict(text=["All"], value=["$__all"]) if multi else options[0].copy(),
    )


def build(source, store, table, *, nginx_project=None, catalog=None):
    if not re.fullmatch(r"[A-Za-z_]\w*", table):
        raise ValueError("Invalid fixed table")
    j = copy.deepcopy(source)
    if len(j["panels"]) != 65:
        raise ValueError("Expected full KubeDoor export")
    title = "商城示例" if store else "SaaS 示例"
    j.update(
        id=None,
        uid="vvg-access-analytics" if store else "vvg-clickhouse-gateway",
        title=title + " · 网关访问分析",
        version=1,
        editable=False,
        refresh="",
        time={"from": "now-15m", "to": "now"},
        tags=["VVG", "Gateway", title],
        description="按网关汇总访问量、去重 IP、响应耗时和异常。流量为日志字段估算值。",
    )
    links = [x for x in j["links"] if x.get("title") != "IP Geolocation by DB-IP"]
    j["links"] = links + [
        dict(type="link", url="https://db-ip.com", title="IP Geolocation by DB-IP", targetBlank=True)
    ]
    gate = "server_ip IN (${gateway:singlequote})"
    domain = "(${domain:singlequote} = '*' OR domain = ${domain:singlequote})"
    status = STATUS
    interval = "greatest(1,toUInt32OrZero(${cal_interval:singlequote}))"
    if nginx_project:
        from .nginx_dashboard import selectors

        gate, domain, nginx_vars = selectors(catalog)
    window = f"FROM {table} PREWHERE $__timeFilter(timestamp) AND {gate}"
    scope = f"{window} AND {domain} AND {status}"
    variables = [custom("gateway", "网关", [(g, g) for g in GATES], True)] if store else []
    if not store:
        query = f"SELECT DISTINCT server_ip FROM {table} PREWHERE $__timeFilter(timestamp) ORDER BY server_ip"
        variables.append(
            dict(
                type="query",
                name="gateway",
                label="网关",
                datasource=DS,
                query=query,
                definition=query,
                refresh=2,
                multi=True,
                includeAll=True,
                skipUrlSync=True,
                allowCustomValue=False,
                current=dict(text=["All"], value=["$__all"]),
                options=[],
            )
        )
    for name, label, col in [
        ("domain", "域名", "domain"),
        ("uri", "接口分析 · 路径", "path"),
        ("cip", "用户分析 · IP", "client_ip"),
    ]:
        query = f'SELECT {col} {window if name == "domain" else scope} GROUP BY {col} ORDER BY count() DESC LIMIT 100'
        var = dict(
            type="query",
            name=name,
            label=label,
            datasource=DS,
            query=query,
            definition=query,
            sort=0,
            refresh=2,
            skipUrlSync=name in ("cip", "uri"),
            multi=False,
            includeAll=False,
            allowCustomValue=False,
            current={},
            options=[],
        )
        if name == "domain":
            var.update(
                query="SELECT '*' AS domain UNION ALL SELECT domain FROM (" + query + ")",
                current=dict(text="*", value="*"),
            )
            var["definition"] = var["query"]
        variables.append(var)
        if name == "domain":
            variables.append(
                custom(
                    "status",
                    "HTTP 状态",
                    [(x, x) for x in ("All", "1XX", "200", "2XX", "3XX", "4XX", "5XX")],
                )
            )
    variables.append(
        custom(
            "cal_interval",
            "统计间隔",
            [
                ("1m", "60"),
                ("1s", "1"),
                ("10s", "10"),
                ("15s", "15"),
                ("30s", "30"),
                ("5m", "300"),
                ("10m", "600"),
                ("30m", "1800"),
                ("1h", "3600"),
            ],
        )
    )
    if nginx_project:
        variables = nginx_vars + [
            x
            for x in variables
            if x["name"] not in ("gateway", "domain") or (not catalog and x["name"] == "domain")
        ]
    j["templating"]["list"] = variables
    for p in walk(j):
        pid = p["id"]
        if p.get("datasource", {}).get("type") == DS["type"]:
            p["datasource"] = DS
        p["title"] = (
            p.get("title", "")
            .replace("NGINX", "网关")
            .replace("HTTP${status}", "HTTP ${status:text} ")
            .replace("（本页所有图表均关联该接口）", "")
        )
        if p["type"] == "geomap":
            p["options"]["basemap"]["config"]["url"] = p["options"]["basemap"]["config"]["url"].replace(
                "http://", "https://"
            )
        if store and pid == 163:
            p["title"] = "业务码分布（前 20）"
        if store and pid == 149:
            p["title"] = "每 10 分钟 HTTP 异常请求数"
        for tr in p.get("transformations", []):
            if tr["id"] == "organize" and pid in [177, 180, 192]:
                opts = tr["options"]
                opts["renameByName"].update(
                    server_ip="网关",
                    trace_id="Trace ID",
                    request_length="请求估算",
                    response_length="返回估算",
                )
                opts["indexByName"].update(server_ip=1, trace_id=21)
        for index, t in enumerate(p.get("targets", [])):
            if t.get("datasource", {}).get("type") == "__expr__":
                continue
            t["datasource"] = DS
            sql = (
                t["rawSql"]
                .replace("${project}", table)
                .replace("${server_ip}", gate)
                .replace("${domain}", domain)
                .replace("${status}", status)
            )
            sql = (
                sql.replace("'${uri}'", "${uri:singlequote}")
                .replace("'${cip}'", "${cip:singlequote}")
                .replace("${cal_interval}", interval)
            )
            sql = sql.replace("INTERVAL " + interval + " SECOND", "toIntervalSecond(" + interval + ")")
            if pid in [137, 164]:
                sql = re.sub(
                    r"(?i)GROUP BY",
                    "AND isNotNull(client_latitude) AND isNotNull(client_longitude) AND (client_latitude != 0 OR client_longitude != 0) GROUP BY",
                    sql,
                )
            if pid in [177, 180, 192]:
                sql = re.sub(r"\bquery\b", "trace_id", sql)
                if store:
                    sql = re.sub(
                        r"\b(?:user_id|user_type|app_id|tenant_id|platform_id|upstreamtime|request_method)\s*,",
                        "",
                        sql,
                    )
            if store and pid == 163:
                sql = f"SELECT ifNull(toString(business_code),'未提供') AS code, count() AS PV {scope} GROUP BY code ORDER BY PV DESC LIMIT 20"
            if store and pid == 149:
                code = 400 + index * 100
                sql = f'SELECT toStartOfInterval(timestamp, INTERVAL 10 MINUTE) AS time, count() AS "{code//100}XX" {window} AND {domain} AND status >= {code} AND status < {code+100} GROUP BY time ORDER BY time'
            if gate not in sql:
                raise ValueError(f"Missing gateway predicate in {pid}")
            t["rawSql"] = sql.strip()
    from .overview import integrate
    from .layout import style_gateway_curves

    project = nginx_project or ("store" if store else "saas")
    result = integrate(j, project, table, gate, domain, status)
    if nginx_project:
        from .nginx_dashboard import adapt

        adapt(result, table, gate, domain, status, catalog)
    style_gateway_curves(result)
    return result
