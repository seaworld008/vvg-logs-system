"""NGINX capabilities and an optional read-only catalog over existing project tables."""

import json
import re
from collections import defaultdict

from . import dashboard, rollups

# A single-project name must start with a letter, so it cannot collide with this namespace.
BOARD = "nginx__board"
DAY = "timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime"
COORDS = "isNotNull(client_latitude) AND isNotNull(client_longitude) AND (client_latitude!=0 OR client_longitude!=0)"
MISSING = {
    315: "租户 ID",
    317: "客户端版本",
    133: "后端主机",
    149: "User-Agent",
    160: "Referer",
    157: "操作系统",
    154: "浏览器",
    159: "设备型号",
    158: "设备品牌",
    196: "User-Agent",
    194: "User-Agent",
    167: "独立的网关处理时长",
}
DETAILS = (177, 180, 192)
GEO = (184, 156, 155, 181, 182, 183, 137, 164)


def project_id(name):
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9-]{1,22}", name):
        raise ValueError("Invalid NGINX project slug")
    return "nginx_" + name.replace("-", "_")


def catalog_rows(spec):
    if not isinstance(spec, list) or not 1 <= len(spec) <= 100:
        raise ValueError("Expected 1 to 100 catalog entries")
    rows = set()
    for entry in spec:
        if not isinstance(entry, dict) or set(entry) != {"project", "site", "domain"}:
            raise ValueError("Expected only project, site, domain")
        name, site, domain = (entry[k] for k in ("project", "site", "domain"))
        project_id(name)
        # Site is the service written to server_ip by the JSON parser. Values are
        # embedded as literals only after validation. No SQL or regular expressions.
        if not re.fullmatch("[a-z][a-z0-9-]{1,50}", site) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9.:-]{0,254}", domain
        ):
            raise ValueError("Invalid site or domain")
        rows.add((name, site, domain))
    if len(rows) != len(spec):
        raise ValueError("Repeated catalog entry")
    return sorted(rows)


def board(spec, database):
    """Union only approved site/domain pairs. No copy, writes, grants or materialized views."""
    if not re.fullmatch("[a-z][a-z0-9_]{0,62}", database):
        raise ValueError("Invalid database")
    rows = catalog_rows(spec)
    projects = defaultdict(list)
    for name, site, domain in rows:
        projects[name].append(f"('{site}','{domain}')")
    columns = "timestamp,createdtime,server_ip,domain,request_method,status,top_path,path,trace_id,client_ip,client_city,client_region,client_latitude,client_longitude,responsetime,upstreamtime,request_length,response_length"
    states = "bucket,server_ip,domain,status," + ",".join(rollups.COUNTERS) + ",elapsed,ips,latency"
    statements = []
    for level in [None, *rollups.LEVELS]:

        def table(key):
            return rollups.rollup_table(key, level) if level else key + "_access"

        parts = [
            f"SELECT '{name}' AS project,{states if level else columns} FROM {database}.{table(project_id(name))} WHERE (server_ip,domain) IN ({','.join(pairs)})"
            for name, pairs in projects.items()
        ]
        statements.append(
            f"CREATE VIEW {database}.{table(BOARD)} SQL SECURITY INVOKER AS\n"
            + "\nUNION ALL\n".join(parts)
        )
    return ";\n".join(statements) + ";\n", render(BOARD, BOARD + "_access", "多项目", rows)


def multi(name, column=None):
    tokens = "${" + name + ":singlequote}"
    return f"('*' IN ({tokens}) OR {column or name} IN ({tokens}))"


def selectors(rows):
    if not rows:
        return "1=1", "(${domain:singlequote} = '*' OR domain = ${domain:singlequote})", []
    projects = sorted({name for name, _, _ in rows})
    vs = [dashboard.custom("project", "项目", [(name, name) for name in projects], True)]
    vs[0]["allValue"] = "'*'"
    values = "values('project String,site String,domain String'," + ",".join(map(repr, rows)) + ")"
    for name, label in [("site", "站点"), ("domain", "域名")]:
        condition = multi("project") + (" AND " + multi("site") if name == "domain" else "")
        q = f"SELECT DISTINCT {name} FROM {values} WHERE {condition} ORDER BY {name} LIMIT 100"
        vs.append(
            dict(
                name=name,
                label=label,
                type="query",
                datasource=dashboard.DS,
                query=q,
                definition=q,
                refresh=1,
                multi=True,
                includeAll=True,
                allValue="'*'",
                allowCustomValue=False,
                options=[],
                current=dict(text=["All"], value=["$__all"]),
            )
        )
    return multi("project") + " AND " + multi("site", "server_ip"), multi("domain"), vs


def blank(panel):
    """Retain the panel and its units without reading the log table or inventing an event."""
    pid = panel["id"]
    if pid in (315, 317):
        key = "租户" if pid == 315 else "版本"
        fields = [f'CAST(NULL AS Nullable(String)) AS "{key}"'] + [
            f'CAST(NULL AS Nullable(UInt64)) AS "{name}"'
            for name in ("调用", "成功判定", "缺码", "5xx", "P95 ms")
        ]
    elif panel["type"] == "timeseries":
        fields = ["toDateTime(0) AS time", "toFloat64(0) AS value"]
    else:
        fields = ["CAST(NULL AS Nullable(String)) AS label", "CAST(NULL AS Nullable(UInt64)) AS value"]
    panel["description"] = "未采集" + MISSING[pid] + "，此面板暂留空。"
    panel["targets"] = [
        dict(panel["targets"][0], hide=False, rawSql="SELECT " + ",".join(fields) + " WHERE 0")
    ]


def detail_sql(sql):
    head, tail = sql.split("FROM ", 1)
    # Source schemas may contain defaults (e.g. tenant 0), not actual observations.
    head = re.sub(
        r"\b(business_code|user_id|user_type|app_id|tenant_id|platform_id|version|upstreamhost)\b",
        r"CAST(NULL AS Nullable(String)) AS \1",
        head,
    )
    return head.replace("trace_id", "nullIf(trace_id,'') AS trace_id") + "FROM " + tail


def adapt(j, table, gate, domain, status, catalog):
    for var in j["templating"]["list"]:
        if var["name"] in ("cip", "uri"):
            col = "client_ip" if var["name"] == "cip" else "path"
            var["query"] = var[
                "definition"
            ] = f"""SELECT {col} FROM {table} WHERE {DAY} AND {gate} AND {domain} AND {status}
                AND notEmpty({col}) AND position({col},char(39))=0 AND position({col},char(92))=0
                GROUP BY {col} ORDER BY count() DESC,{col} LIMIT 100"""
    notes = {
        318: "无同期记录时省略该期。比较前先核对各入口的采集起始时间。",
        319: "独立 Trace 仅统计实际记录的请求 ID。",
        195: "仅显示已定位的地域。设备信息暂缺。",
    }
    for panel in dashboard.walk(j):
        pid = panel["id"]
        if pid in MISSING:
            blank(panel)
            continue
        if pid in notes:
            panel["description"] = notes[pid]
        if pid in (131, 132, 174, 178, 189):
            panel["description"] = "尚无后端主机字段，仅保留整体曲线。"
            panel["targets"] = [t for t in panel["targets"] if "upstreamhost" not in t["rawSql"]]
        if pid == 195:
            panel["targets"] = panel["targets"][:1]
        if pid == 134:
            # A window function shares the filtered denominator without a second query.
            panel["targets"] = [
                dict(
                    panel["targets"][0],
                    hide=False,
                    rawSql=f"""SELECT toStartOfInterval(timestamp,toIntervalSecond(greatest(1,toUInt32OrZero(${{cal_interval:singlequote}})))) AS time,
                server_ip,count()/nullIf(sum(count()) OVER (PARTITION BY time),0) AS avgqps FROM {table}
                WHERE {DAY} AND {gate} AND {domain} AND {status} GROUP BY time,server_ip ORDER BY time""",
                )
            ]
        for target in panel.get("targets", []):
            sql = target["rawSql"].strip().rstrip(";").replace("$__timeFilter(timestamp)", DAY)
            if pid in DETAILS:
                sql = detail_sql(sql)
                panel["description"] = (
                    "网关列为采集服务名。Trace ID 为请求 ID，仅在原文包含该值时可以联查。"
                )
            if pid in GEO or pid == 195:
                if pid in (137, 164):
                    sql += " ORDER BY count() DESC LIMIT 500"
                else:
                    sql = re.sub(r"\bGROUP BY\b", f" AND {COORDS} GROUP BY", sql, count=1, flags=re.I)
            if pid == 319:
                sql = sql.replace("client_latitude!=0", COORDS).replace(
                    "uniqIf(trace_id", "uniqOrNullIf(trace_id"
                )
            if pid in (143, 114, 187, 139) and status not in sql:
                sql = sql.replace(gate, gate + " AND " + status)
            if pid == 187:
                sql = sql.replace("count >= 10", "count > 10")
            # PREWHERE is a MergeTree optimization. The combined board reads UNION views.
            if catalog:
                sql = re.sub(r"\bPREWHERE\b", "WHERE", sql, flags=re.I)
            target["rawSql"] = sql
    j["description"] = (
        "按 NGINX 入口请求统计，网关维度为采集服务。独立 IP 是可见来源地址的近似计数。未采集字段留空。"
    )


def render(project, table, title, catalog=None):
    source = json.loads(dashboard.BASE.read_text(encoding="utf8"))
    j = dashboard.build(source, False, table, nginx_project=project, catalog=catalog)
    j.update(
        uid="vvg-access-nginx-board" if catalog else "vvg-" + project.replace("_", "-"),
        title=title + " · NGINX 访问分析",
        tags=["VVG", "NGINX"],
    )
    return j
