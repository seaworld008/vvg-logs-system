"""Build low-cardinality ClickHouse aggregation tables for one access project."""

import re

LEVELS = {"5m": "toStartOfFiveMinutes", "1h": "toStartOfHour", "1d": "toStartOfDay"}
KEYS = "server_ip,domain,status"
COUNTERS = ["requests", "slow", "accepted", "rejected", "unknown", "technical", "voice_fallback"]
SLOW_MS = 1000
SLOW_CONDITION = f"responsetime > {SLOW_MS / 1000:g}"


def rollup_table(project, level, prefix="vvg"):
    # The threshold is part of the stored counter's definition. Never mix versions.
    if level not in LEVELS or not all(
        re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]*", n) for n in (project, prefix)
    ):
        raise ValueError("Invalid rollup identifier")
    return f"{prefix}_{project}_s{SLOW_MS}_{level}"


def outcomes(project):
    technical = "(status<100 OR status>=500)"
    missing = "isNull(business_code)"
    ok = "business_code=200" if project == "store" else "business_code=0"
    fallback = "(path='/example/voice' AND business_code=501)" if project == "store" else "0"
    if project == "nginx" or project.startswith("nginx_"):
        ok, missing = "1", "0"
    return (
        f"multiIf({technical},'technical',status>=400,'rejected',{missing},'unknown',{ok},'accepted','rejected')",
        fallback,
    )


def select(project, table, level, parent=None, condition="1"):
    if not all(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", n) for n in (project, table)):
        raise ValueError("Invalid identifier")
    if parent:
        fields = [f"sum({k}) AS {k}" for k in COUNTERS] + [
            "sum(elapsed) AS elapsed",
            "uniqMergeState(ips) AS ips",
            "quantilesTDigestMergeState(0.95,0.99)(latency) AS latency",
        ]
        ts = "bucket"
    else:
        result, fallback = outcomes(project)
        fields = (
            ["count() AS requests", f"countIf({SLOW_CONDITION}) AS slow"]
            + [f"countIf({result}='{k}') AS {k}" for k in COUNTERS[2:6]]
            + [
                f"countIf({fallback}) AS voice_fallback",
                "sum(toFloat64(responsetime)) AS elapsed",
                "uniqState(toString(client_ip)) AS ips",
                "quantilesTDigestState(0.95,0.99)(toFloat32(responsetime)) AS latency",
            ]
        )
        ts = "timestamp"
    return (
        f"SELECT {LEVELS[level]}({ts}) AS slot,{KEYS},"
        + ",".join(fields)
        + f" FROM {table} WHERE {condition} GROUP BY slot,{KEYS}"
    )


def ddl(project, source, cutoff, prefix="vvg"):
    if not re.fullmatch("[a-z_]+", prefix) or not re.fullmatch(
        r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", cutoff
    ):
        raise ValueError("Invalid deployment parameters")
    if not all(re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]*", n) for n in (source, project)):
        raise ValueError("Invalid source or project")
    tables, views, parent = [], [], None
    code = "" if project.startswith("nginx_") else "business_code,"
    grants = [
        f"GRANT SELECT(timestamp,createdtime,server_ip,domain,status,path,{code}client_ip,responsetime) ON ${{DATABASE}}.{source} TO vvg_rollup_owner"
    ]
    for level in LEVELS:
        name = rollup_table(project, level, prefix)
        fields = ",".join(k + " SimpleAggregateFunction(sum, UInt64)" for k in COUNTERS)
        tables.append(
            f"""CREATE TABLE {name} (
 bucket DateTime('Asia/Shanghai'), server_ip LowCardinality(String), domain LowCardinality(String), status UInt16,
 {fields}, elapsed SimpleAggregateFunction(sum, Float64), ips AggregateFunction(uniq, String),
 latency AggregateFunction(quantilesTDigest(0.95,0.99), Float32)) ENGINE=AggregatingMergeTree
 PARTITION BY toYYYYMM(bucket) ORDER BY (bucket,{KEYS}) TTL bucket + INTERVAL 181 DAY DELETE"""
        )
        condition = "1" if parent else f"createdtime>=toDateTime('{cutoff}','Asia/Shanghai')"
        grants.append(f"GRANT SELECT, INSERT ON ${{DATABASE}}.{name} TO vvg_rollup_owner")
        sql = select(project, parent or source, level, parent, condition)
        views.append(
            f"CREATE MATERIALIZED VIEW {name}_mv TO {name} DEFINER = vvg_rollup_owner SQL SECURITY DEFINER AS SELECT slot AS bucket,* EXCEPT slot FROM ({sql})"
        )
        parent = name
    return tables + grants + views[::-1]
