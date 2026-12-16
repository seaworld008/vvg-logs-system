"""Long windows combine full aggregate buckets and the two exact raw boundaries."""

from .rollups import select, outcomes, COUNTERS, rollup_table, SLOW_CONDITION, SLOW_MS

DS = dict(type="grafana-clickhouse-datasource", uid="gateway-clickhouse")
SPAN = "dateDiff('second',$__fromTime,$__toTime)"


def adaptive(project, table, filters, trend=False):
    parts = []
    ranges = [
        ("5m", 300, "span>21600 AND span<=172800"),
        ("1h", 3600, "span>172800 AND span<=2678400"),
        ("1d", 86400, "span>2678400"),
    ]
    names = "status," + ",".join(COUNTERS) + ",elapsed,ips,latency"
    for tier, size, guard in ranges:
        parts.append(
            f"""SELECT bucket AS slot,{names} FROM {rollup_table(project,tier)}
          PREWHERE {guard} AND bucket>=lo AND bucket+{size}<=hi AND {filters}"""
        )
    # Exact raw time range for short windows. Only incomplete boundary buckets for long ones.
    cond = f"""timestamp>=lo AND timestamp<hi AND ({filters}) AND (span<=21600 OR timestamp<left_end OR timestamp>=right_start)"""
    raw = select(project, table, "5m", condition=cond)
    if trend:
        # Preserve the exact aggregate boundaries on long ranges. Give short
        # ranges enough points even when the dashboard opens at 15 minutes.
        step = "multiIf(span<=300,5,span<=1800,15,span<=7200,60,span<=21600,120,span<=172800,300,3600)"
        raw = raw.replace(
            "toStartOfFiveMinutes(timestamp)", f"toStartOfInterval(timestamp,toIntervalSecond({step}))"
        )
    parts.append(f"SELECT slot,{names} FROM ({raw})")
    return (
        f"""WITH $__fromTime AS lo,$__toTime AS hi,{SPAN} AS span,
       multiIf(span<=172800,300,span<=2678400,3600,86400) AS seconds_per_slot,
       if(span>2678400,toStartOfDay(lo-1,'Asia/Shanghai'),toStartOfInterval(lo-1,toIntervalSecond(seconds_per_slot),'Asia/Shanghai'))+seconds_per_slot AS left_end,
       if(span>2678400,toStartOfDay(hi,'Asia/Shanghai'),toStartOfInterval(hi,toIntervalSecond(seconds_per_slot),'Asia/Shanghai')) AS right_start,
       volume AS ("""
        + " UNION ALL ".join(parts)
        + ") "
    )


def panel(pid, title, sql, kind, x, y, w, h, desc=""):
    defaults = {"decimals": 0, "color": {"mode": "palette-classic"}}
    opts = {}
    if kind == "stat":
        defaults["color"] = dict(mode="fixed", fixedColor="blue")
        opts = dict(
            graphMode="none",
            textMode="value_and_name",
            colorMode="value",
            orientation="auto",
            justifyMode="center",
            reduceOptions=dict(calcs=["lastNotNull"], values=False),
            wideLayout=False,
        )
    if kind == "timeseries":
        defaults["custom"] = dict(drawStyle="line", lineWidth=2, fillOpacity=10, showPoints="never")
        opts = dict(
            legend=dict(showLegend=True, displayMode="list", placement="bottom"),
            tooltip=dict(mode="multi"),
        )
    if kind == "table":
        opts = dict(showHeader=True, cellHeight="sm", footer=dict(enablePagination=True, show=False))
        defaults.pop("decimals")
    t = dict(
        refId="A",
        editorType="sql",
        datasource=DS,
        rawSql=sql,
        queryType="timeseries" if kind == "timeseries" else "table",
        format=0 if kind == "timeseries" else 1,
    )
    return dict(
        id=pid,
        title=title,
        type=kind,
        gridPos=dict(x=x, y=y, w=w, h=h),
        datasource=DS,
        description=desc,
        targets=[t],
        fieldConfig=dict(defaults=defaults, overrides=[]),
        options=opts,
    )


def overview(project, table, filters):
    wd = project == "store"
    prefix = adaptive(project, table, filters)
    result, _ = outcomes(project)
    desc = "按网关调用计数，内部调用也计入。IP 及分位数为近似统计。成功按 HTTP 与项目业务码共同判断。未提供业务码单列。"
    head = (
        prefix
        + f"""SELECT sum(requests) AS "网关调用",uniqMerge(ips) AS "独立 IP",round(sum(elapsed)*1000/nullIf(sum(requests),0)) AS "平均 ms",
        round(quantilesTDigestMerge(0.95,0.99)(latency)[1]*1000) AS "P95 ms",round(quantilesTDigestMerge(0.95,0.99)(latency)[2]*1000) AS "P99 ms",
        sum(slow) AS "超 {SLOW_MS} ms" FROM volume"""
    )
    health = (
        prefix
        + """SELECT sum(accepted) AS "成功判定",sum(rejected) AS "异常或拒绝",sum(technical) AS "技术异常",sum(unknown) AS "业务码缺失",round(100*sum(accepted)/nullIf(sum(requests),0),2) AS "成功占比 %",sum(voice_fallback) AS "语音回退或空参数" FROM volume"""
    )
    if not wd:
        health = health.replace(',sum(voice_fallback) AS "语音回退或空参数"', "")
    trend = (
        prefix
        + """SELECT if(span>2678400,toStartOfDay(slot,'Asia/Shanghai'),toStartOfInterval(slot,toIntervalSecond(if(span<=172800,300,3600)),'Asia/Shanghai')) AS time,sum(requests) AS "调用",sum(slow) AS "慢请求",sum(rejected+technical) AS "异常或拒绝" FROM volume GROUP BY time ORDER BY time"""
    )
    boundary = "timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime AND " + filters
    slow = f"""SELECT path AS "接口",countIf({SLOW_CONDITION}) AS "慢请求",count() AS "总数",round(quantileTDigest(0.95)(responsetime)*1000) AS "P95 ms",uniq(client_ip) AS "影响 IP" FROM {table} PREWHERE {boundary} GROUP BY path HAVING countIf({SLOW_CONDITION})>0 ORDER BY 2 DESC LIMIT 30""".replace(
        "ORDER BY 2 DESC", 'ORDER BY "慢请求" DESC'
    )
    reason = (
        "multiIf(endsWith(path,'/example/voice') AND business_code=501,'语音回退或空参数',endsWith(path,'/example/register') AND business_code=-1,'重复注册待核',"
        + result
        + ")"
        if wd
        else result
    )
    errors = f"""SELECT {reason} AS "分类",status AS HTTP, business_code AS "业务码",path AS "接口",count() AS "次数" FROM {table} PREWHERE {boundary} WHERE {result}!='accepted' GROUP BY 1,2,3,4 ORDER BY "次数" DESC LIMIT 30""".replace(
        "GROUP BY 1,2,3,4", 'GROUP BY "分类",status,business_code,path'
    )
    return [
        panel(310, "访问与时延", head, "stat", 0, 0, 24, 4, desc),
        panel(311, "结果分布", health, "stat", 0, 4, 24, 4, desc),
        panel(312, "调用趋势 · 5 分钟 / 小时 / 日", trend, "timeseries", 0, 8, 12, 8),
        panel(313, "慢接口影响排行 · 所选末 24 小时内", slow, "table", 12, 8, 12, 8),
        panel(314, "异常与缺失字段 · 所选末 24 小时内", errors, "table", 0, 16, 12, 8),
    ]


def slow_path_panel(p, table, bound):
    """Compute both numerator and denominator within the same filtered minute."""
    share = p["id"] == 112
    label = "占比" if share else "数"
    p["title"] = f"TOP_Path · 每分钟慢请求{label}（> {SLOW_MS} ms）"
    p["description"] = f"按一级路径统计响应耗时严格大于 {SLOW_MS} ms 的请求。最多展示所选末 24 小时。"
    measure = "slow_requests"
    if share:
        measure = "slow_requests/nullIf(total_slow,0)"
        p["description"] += " 分母是该分钟所有所选路径的慢请求总数。若分母为零，占比留空。"
    sql = f"""SELECT time,top_path,{measure} AS value FROM (
        SELECT time,top_path,slow_requests,
               sum(slow_requests) OVER (PARTITION BY time) AS total_slow,
               max(slow_requests) OVER (PARTITION BY top_path) AS path_peak,
               max(slow_requests) OVER () AS peak
        FROM (SELECT toStartOfMinute(timestamp) AS time,top_path,
                     countIf({SLOW_CONDITION}) AS slow_requests
              FROM {table} PREWHERE {bound}
              GROUP BY time,top_path))
        WHERE path_peak>0 OR peak=0 ORDER BY time,top_path"""
    target = p["targets"][0]
    target.update(rawSql=sql, hide=False)
    p["targets"] = [target]
    p["transformations"] = [dict(id="renameByRegex", options=dict(regex="/^value /", renamePattern=""))]


def integrate(dashboard, project, table, gate, domain, status):
    filters = f"{gate} AND {domain} AND {status}"
    wd = project == "store"
    front = overview(project, table, filters)
    front[1]["fieldConfig"]["overrides"] = [
        dict(matcher=dict(id="byName", options="成功占比 %"), properties=[dict(id="decimals", value=2)])
    ]
    bound = "timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime AND " + filters
    dimension = "server_ip" if wd else "toString(tenant_id)"
    result, _ = outcomes(project)

    def ranking(key, alias):
        return f"""SELECT {key} AS "{alias}",count() AS "调用",countIf({result}='accepted') AS "成功判定",countIf({result}='unknown') AS "缺码",countIf(status>=500) AS "5xx",round(quantileTDigest(0.95)(responsetime)*1000) AS "P95 ms" FROM {table} PREWHERE {bound} GROUP BY {key} ORDER BY "调用" DESC LIMIT 30"""

    front.append(
        panel(
            315,
            "网关对比 · 所选末 24 小时内" if wd else "租户对比 · 所选末 24 小时内",
            ranking(dimension, "网关" if wd else "租户"),
            "table",
            12,
            16,
            12,
            8,
        )
    )
    business = """multiIf(endsWith(path,'/example/voice'),'语音验证码',positionCaseInsensitive(path,'login')>0,'登录',positionCaseInsensitive(path,'live')>0,'直播',positionCaseInsensitive(path,'study')>0,'学习',positionCaseInsensitive(path,'lesson')>0,'课程',positionCaseInsensitive(path,'pay')>0,'支付',positionCaseInsensitive(path,'apply')>0,'报名',positionCaseInsensitive(path,'face')>0,'人脸认证','其他')"""
    front.append(
        panel(
            316,
            "业务接口分组 · 所选末 24 小时内",
            ranking(business, "环节"),
            "table",
            0,
            24,
            12,
            8,
            "按路径关键词归类，仅代表接口调用结果。不能替代支付、报名或登录完成事件。",
        )
    )
    front.append(
        panel(317, "客户端版本 · 所选末 24 小时内", ranking("version", "版本"), "table", 12, 24, 12, 8)
    )
    periods = []
    for days, name in [(0, "当前"), (1, "昨日同期"), (7, "上周同期")]:
        periods.append(
            f"""SELECT '{name}' AS "区间",count() AS "请求",round(count()/greatest(1,least(86400,{SPAN})),2) AS "平均 QPS",uniq(client_ip) AS "独立 IP",countIf(status>=500) AS "5xx",countIf({SLOW_CONDITION}) AS "慢请求" FROM {table} PREWHERE timestamp>=greatest($__fromTime,$__toTime-86400)-{days*86400} AND timestamp<$__toTime-{days*86400} AND {filters}"""
        )
    front.append(
        panel(
            318,
            "同期对比 · 所选末 24 小时内",
            " UNION ALL ".join(periods),
            "table",
            0,
            32,
            12,
            6,
            "历史未接入的时段无可比数据。",
        )
    )
    signal = f"""SELECT count() AS "近15分钟调用",dateDiff('second',maxOrNull(createdtime),now()) AS "入库距今秒",round(100*countIf(client_latitude!=0)/nullIf(count(),0)) AS "定位覆盖 %",uniqIf(trace_id,trace_id NOT IN ('','-')) AS "独立 Trace" FROM {table} PREWHERE timestamp>=now()-900 AND {filters}"""
    front.append(panel(319, "实时链路 · 固定最近 15 分钟", signal, "stat", 12, 32, 12, 6))
    traffic = f"""SELECT sum(n) AS \"请求量\",sum(ext) AS \"入口调用\",sum(n-ext) AS \"内部调用\",max(n) AS \"峰值 QPS\",round(100*sum(http_ok)/nullIf(sum(n),0),2) AS \"HTTP 2xx %\" FROM (SELECT toDateTime(timestamp) AS sec,count() n,countIf(server_ip!='internal-gateway') ext,countIf(status>=200 AND status<300) http_ok FROM {table} PREWHERE {bound} GROUP BY sec)"""
    if not wd:
        traffic = traffic.replace('sum(ext) AS "入口调用",sum(n-ext) AS "内部调用",', "")
    front.append(panel(320, "吞吐与 HTTP 成功率 · 所选末 24 小时内", traffic, "stat", 0, 38, 24, 4))
    front[-1]["fieldConfig"]["overrides"] = [
        dict(matcher=dict(id="byName", options="HTTP 2xx %"), properties=[dict(id="decimals", value=2)])
    ]
    if project in ("store", "saas"):
        from .layout import redesign

        front = redesign(front, project, table, filters)
    # Long queries only enumerate raw IP/path candidates over the last selected day.
    for v in dashboard["templating"]["list"]:
        if v["name"] in ("uri", "cip"):
            v["query"] = v["definition"] = v["query"].replace(
                "$__timeFilter(timestamp)",
                "timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime",
            )
        elif v["name"] in ("gateway", "domain") and v["type"] == "query":
            v["query"] = v["definition"] = (
                v["query"]
                .replace(f"FROM {table} ", f"FROM {rollup_table(project,'5m')} ")
                .replace(
                    "$__timeFilter(timestamp)",
                    "bucket>=toStartOfFiveMinutes($__fromTime) AND bucket<=$__toTime",
                )
            )
    scope = "%5Estorefront%24" if project == "store" else "%5E%24"
    trace = "/d/vvg-log-search/log-search?from=${__from}&to=${__to}&var-cluster=" + scope + "&var-namespace=$__all&var-service=$__all&var-level=$__all&var-pod=$__all&var-message=${__value.raw:percentencode}"
    groups = []
    for p in dashboard["panels"]:
        if p["id"] in range(301, 306):
            continue
        if p["type"] == "row":
            groups.append(p)
            p.update(collapsed=True, panels=p.get("panels", []))
        else:
            groups[-1]["panels"].append(p)
    height = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in front)
    for i, row in enumerate(groups):
        row["gridPos"]["y"] = height + i
        if row["id"] not in (179, 188, 172):
            row["title"] += " · 明细分析（所选末 24 小时内）"
        for p in row["panels"]:
            p["gridPos"]["y"] += height + 1
            p.pop("timeShift", None)
            p.pop("timeFrom", None)
            p["title"] = (
                p["title"]
                .replace("HTTP200平均", "HTTP ${status:text} 平均")
                .replace("HTTP200 P90", "HTTP ${status:text} P90")
                .replace("(最近25h)", "")
                .replace("最近1分钟", "")
                .replace("最近5分钟", "")
            )
            if p["id"] in (94, 112):
                slow_path_panel(p, table, bound)
                continue
            if p["id"] in (177, 180, 192):
                p["fieldConfig"].setdefault("overrides", []).append(
                    dict(
                        matcher=dict(id="byRegexp", options="^(trace_id|Trace ID)$"),
                        properties=[
                            dict(
                                id="links",
                                value=[dict(title="检索 VVG 原文", url=trace, targetBlank=True)],
                            )
                        ],
                    )
                )
            for t in p.get("targets", []):
                if "rawSql" not in t:
                    continue
                s = t["rawSql"].replace("quantileExact(", "quantileTDigest(")
                if p["id"] not in (177, 180, 192):
                    s = s.replace("toDate(timestamp) = today()", "$__timeFilter(timestamp)").replace(
                        "今日", "区间"
                    )
                    s = s.replace(
                        "$__timeFilter(timestamp)",
                        "timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime",
                    )
                    if p["id"] not in (143, 114, 139, 187, 149) and "${status:singlequote}" not in s:
                        s = s.replace(gate, gate + " AND " + status)
                    if "${domain:singlequote}" not in s:
                        s = s.replace(gate, gate + " AND " + domain)
                t["rawSql"] = s
    dashboard["panels"] = front + groups
    dashboard["description"] = (
        "访问统计按网关调用计算，跨网关可能包含相同 Trace。汇总按时间范围自动选择明细、5 分钟、小时、日。下方专题按需展开。"
    )
    return dashboard
