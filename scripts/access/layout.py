"""Native Grafana panels shared by Gateway and NGINX dashboards."""

from .overview import adaptive, panel
from .rollups import SLOW_MS

BLUE, TEAL, GREEN, GOLD, RED, VIOLET = "#5794F2", "#30C5C8", "#73BF69", "#FFB357", "#F66A76", "#B596F4"


def override(p, name, **values):
    props = [dict(id=k.replace("__", "."), value=v) for k, v in values.items()]
    p["fieldConfig"]["overrides"].append(dict(matcher=dict(id="byName", options=name), properties=props))


def color(value):
    return dict(mode="fixed", fixedColor=value)


def style_gateway_curves(dashboard):
    """Apply native interpolation after grouping panels, including collapsed rows."""
    for p in dashboard["panels"]:
        if p["type"] == "row":
            style_gateway_curves(p)
            continue
        if p["type"] != "timeseries":
            continue
        pid = p["id"]
        fields = p["fieldConfig"]
        defaults = fields["defaults"]
        custom = defaults["custom"]
        if custom.get("drawStyle") == "bars":
            # Only the total QPS overlay is continuous. Hourly UV stays discrete.
            if pid in (124, 131, 174, 189):
                for rule in fields["overrides"]:
                    props = rule["properties"]
                    if any(v["id"] == "custom.drawStyle" and v["value"] == "line" for v in props):
                        for key, value in [
                            ("custom.lineInterpolation", "smooth"),
                            ("custom.lineWidth", 2),
                        ]:
                            props[:] = [v for v in props if v["id"] != key]
                            props.append(dict(id=key, value=value))
            continue
        if custom.get("drawStyle") != "line":
            continue
        custom.update(lineInterpolation="smooth", spanNulls=False)
        if pid in (94, 112):
            # Sparse routes must still show isolated samples, without joining gaps.
            defaults["min"] = 0
            custom.update(lineWidth=2, pointSize=3, showPoints="auto")
        if pid in (140, 173, 190):
            for rule in fields["overrides"]:
                if rule["matcher"] == dict(id="byName", options="平均"):
                    for prop in rule["properties"]:
                        if prop["id"] == "custom.showPoints":
                            prop["value"] = "auto"
                    custom["pointSize"] = 3
        if pid == 178:
            custom.update(showPoints="auto", pointSize=3)
        # Keep abrupt incident signals visually distinct from average trends.
        peaks = {312: "异常或拒绝", 322: "P99 耗时", 140: "P99", 173: "P99", 190: "P99"}
        if pid in peaks:
            for rule in fields["overrides"]:
                if rule["matcher"] == dict(id="byName", options=peaks[pid]):
                    props = rule["properties"]
                    props[:] = [v for v in props if v["id"] != "custom.lineInterpolation"]
                    props.append(dict(id="custom.lineInterpolation", value="linear"))
                    break


def cards(p, metrics, background=False):
    p["options"].update(
        orientation="auto",
        justifyMode="center",
        wideLayout=False,
        colorMode="background" if background else "value",
        text=dict(titleSize=14, valueSize=28 if background else 22),
    )
    p["fieldConfig"]["defaults"].update(unit="locale", noValue="—")
    p["fieldConfig"]["overrides"] = []
    for label, shade, unit in metrics:
        override(p, label, color=color(shade), unit=unit, decimals=2 if unit == "percent" else 0)


def lines(p, series, unit):
    p["options"].update(
        legend=dict(showLegend=True, displayMode="table", placement="bottom", calcs=["mean", "max"]),
        tooltip=dict(mode="multi", sort="desc"),
    )
    defaults = p["fieldConfig"]["defaults"]
    defaults.update(unit=unit, min=0)
    if unit == "ms":
        defaults.pop("decimals", None)
    defaults["custom"].update(
        gradientMode="opacity",
        fillOpacity=22,
        lineWidth=2,
        lineInterpolation="linear",
        showPoints="auto",
        pointSize=4,
        spanNulls=False,
    )
    for label, shade in series:
        override(p, label, color=color(shade))


def table_style(p):
    p["fieldConfig"]["defaults"].update(
        noValue="—", custom=dict(align="left", minWidth=58, cellOptions=dict(type="auto"))
    )
    p["options"].update(cellHeight="sm", showHeader=True, enablePagination=True)
    for label, width in [
        ("HTTP", 62),
        ("业务码", 96),
        ("分类", 140),
        ("影响 IP", 82),
        ("总数", 78),
        ("成功判定", 88),
        ("缺码", 64),
        ("5xx", 62),
        ("独立 IP", 86),
        ("平均 QPS", 96),
        ("P95 ms", 94),
    ]:
        override(p, label, custom__width=width, custom__align="right" if label != "分类" else "left")
    for name, shade in [("调用", BLUE), ("慢请求", GOLD), ("次数", RED), ("请求", TEAL)]:
        override(
            p,
            name,
            custom__width=136,
            custom__cellOptions=dict(type="gauge", mode="gradient", valueDisplayMode="text"),
            color=color(shade),
            min=0,
            unit="locale",
            fieldMinMax=True,
        )
    for name, shade in [("成功判定", GREEN), ("缺码", GOLD), ("5xx", RED)]:
        override(p, name, custom__cellOptions=dict(type="color-text"), color=color(shade), unit="locale")
    override(p, "接口", custom__wrapText=True, custom__inspect=True)
    override(
        p,
        "P95 ms",
        color=dict(mode="thresholds"),
        custom__cellOptions=dict(type="color-text"),
        thresholds=dict(
            mode="absolute",
            steps=[
                dict(value=None, color=GREEN),
                dict(value=SLOW_MS + 1, color=GOLD),
                dict(value=SLOW_MS * 2 + 1, color=RED),
            ],
        ),
    )


def empty_rank(sql, fallback, sort):
    # Add a message only if the bounded ranking is empty. Read the source once.
    return f"""SELECT * EXCEPT(marker) FROM (
        SELECT *,0 AS marker FROM ({sql}) UNION ALL SELECT {fallback},1
        ) QUALIFY marker=0 OR count() OVER ()=1 ORDER BY "{sort}" DESC"""


def redesign(front, project, table, filters):
    wd = project == "store"
    p = {item["id"]: item for item in front}
    base = adaptive(project, table, filters)
    series = adaptive(project, table, filters, trend=True)
    note = (
        "商城示例按 HTTP 和业务码 200 判定，活动网关可回退读取 status。"
        if wd
        else "SaaS 示例按 HTTP 和业务码 0 判定。历史日志中缺失的业务码也可能记为 0。"
    )
    nginx = project.startswith("nginx_")
    if nginx:
        note = "按 HTTP 状态统计。1xx 至 3xx 为正常响应，4xx 为拒绝，5xx 或无效状态为技术异常。2xx 占比以全部所选请求为分母，含重定向和协议升级。"
    count_label = "访问请求" if nginx else "网关调用"
    ratio_label = "HTTP 2xx 占比" if nginx else "业务成功率"
    success = (
        "round(100*sumIf(requests,status BETWEEN 200 AND 299)/nullIf(sum(requests),0),2)"
        if nginx
        else "round(100*sum(accepted)/nullIf(sum(requests),0),2)"
    )
    p[310] = panel(
        310,
        "访问概览",
        base
        + f"""SELECT sum(requests) AS "{count_label}",uniqMerge(ips) AS "独立 IP",
        {success} AS "{ratio_label}",sum(slow) AS "慢请求 > {SLOW_MS} ms" FROM volume""",
        "stat",
        0,
        0,
        14,
        4,
        ("独立 IP 按可见来源地址近似去重。" if nginx else "跨网关按调用次数汇总，独立 IP 为近似去重。")
        + note,
    )
    cards(
        p[310],
        [
            (count_label, "#275BA3", "locale"),
            ("独立 IP", "#086D7A", "locale"),
            (ratio_label, "#23724F", "percent"),
            (f"慢请求 > {SLOW_MS} ms", "#9E5528", "locale"),
        ],
        True,
    )
    latency = '''round(sum(elapsed)*1000/nullIf(sum(requests),0)) AS "平均耗时",
        if(sum(requests)>0,round(quantilesTDigestMerge(0.95,0.99)(latency)[1]*1000),NULL) AS "P95 耗时",
        if(sum(requests)>0,round(quantilesTDigestMerge(0.95,0.99)(latency)[2]*1000),NULL) AS "P99 耗时"'''
    p[311] = panel(
        311,
        "响应耗时",
        base + "SELECT " + latency + " FROM volume",
        "stat",
        14,
        0,
        10,
        4,
        "P95 和 P99 为近似分位数，越低越好。",
    )
    cards(
        p[311],
        [
            ("平均耗时", "#315E8A", "suffix: ms"),
            ("P95 耗时", "#61499B", "suffix: ms"),
            ("P99 耗时", "#934561", "suffix: ms"),
        ],
        True,
    )
    time = "greatest(lo, multiIf(span<=21600,slot,span<=172800,toStartOfFiveMinutes(slot),span<=2678400,toStartOfHour(slot),toStartOfDay(slot,'Asia/Shanghai'))) AS time"
    suffix = " FROM volume GROUP BY time ORDER BY time"
    desc = (
        "最近 15 分钟每 15 秒一个点。长时间范围自动切换至分钟、小时或日桶。首尾只统计所选时间内的请求。"
    )
    p[312] = panel(
        312,
        "调用量与异常趋势",
        series
        + f'''SELECT {time},sum(requests) AS "调用量",sum(slow) AS "慢请求",sum(rejected+technical) AS "异常或拒绝"'''
        + suffix,
        "timeseries",
        0,
        4,
        9,
        9,
        desc + " 左轴为全部调用，右轴为慢请求及异常。",
    )
    lines(p[312], [("调用量", BLUE), ("慢请求", GOLD), ("异常或拒绝", RED)], "short")
    for name in ("慢请求", "异常或拒绝"):
        override(p[312], name, custom__axisPlacement="right", custom__fillOpacity=4)
    p[322] = panel(
        322,
        "响应耗时趋势",
        series + "SELECT " + time + "," + latency + suffix,
        "timeseries",
        9,
        4,
        8,
        9,
        desc,
    )
    lines(p[322], [("平均耗时", TEAL), ("P95 耗时", VIOLET), ("P99 耗时", RED)], "ms")
    categories = (
        '''sum(accepted) AS "成功",sum(rejected) AS "业务拒绝或 4xx",sum(technical) AS "技术异常"'''
    )
    labels = [("成功", GREEN), ("业务拒绝或 4xx", GOLD), ("技术异常", RED)]
    if nginx:
        categories = categories.replace("业务拒绝或 4xx", "HTTP 4xx").replace("成功", "HTTP 1xx–3xx")
        labels[0] = ("HTTP 1xx–3xx", GREEN)
        labels[1] = ("HTTP 4xx", GOLD)
    if wd:
        # Technical failures already belong to the technical slice.
        fallback = "sumIf(voice_fallback,status>=100 AND status<500)"
        categories = (
            categories.replace("sum(rejected)", "sum(rejected)-" + fallback)
            + f',sum(unknown) AS "业务码缺失",{fallback} AS "语音回退或空参数"'
        )
        labels += [("业务码缺失", VIOLET), ("语音回退或空参数", BLUE)]
    p[321] = panel(
        321,
        "请求结果分布",
        base + "SELECT " + categories + " FROM volume",
        "piechart",
        17,
        4,
        7,
        9,
        note,
    )
    p[321]["options"] = dict(
        pieType="donut",
        displayLabels=[],
        reduceOptions=dict(calcs=["lastNotNull"], fields="", values=False),
        legend=dict(
            showLegend=True, placement="bottom", displayMode="table", values=["value", "percent"]
        ),
        tooltip=dict(mode="multi", sort="desc"),
    )
    p[321]["fieldConfig"]["defaults"]["unit"] = "locale"
    for name, shade in labels:
        override(p[321], name, color=color(shade))
    p[313]["targets"][0]["rawSql"] = empty_rank(
        p[313]["targets"][0]["rawSql"], "'当前筛选下无慢请求',0,NULL,NULL,NULL", "慢请求"
    )
    error = p[314]["targets"][0]
    sql = error["rawSql"]
    for old, new in [
        ("rejected", "业务拒绝或 4xx"),
        ("technical", "技术异常"),
        ("unknown", "业务码缺失"),
    ]:
        sql = sql.replace("'" + old + "'", "'" + new + "'")
    if nginx:
        sql = f"""SELECT if(status>=400 AND status<500,'HTTP 4xx','技术异常') AS "分类",status AS HTTP,
            path AS "接口",count() AS "次数" FROM {table}
            PREWHERE timestamp>=greatest($__fromTime,$__toTime-86400) AND timestamp<$__toTime AND {filters}
            AND (status<100 OR status>=400) GROUP BY status,path ORDER BY "次数" DESC LIMIT 30"""
    message = "当前筛选下无 HTTP 异常" if nginx else "当前筛选下无异常或缺码请求"
    fallback_row = f"'无异常',NULL,'{message}',0" if nginx else f"'无异常',NULL,NULL,'{message}',0"
    error["rawSql"] = empty_rank(sql, fallback_row, "次数")
    for key in range(313, 319):
        table_style(p[key])
        p[key]["title"] = p[key]["title"].replace("所选末 24 小时内", "最多 24 小时")
    if not nginx:
        p[318]["description"] = "无历史记录时，同期请求数为 0，不能据此推断业务下降。"
    cards(
        p[319],
        [
            ("近15分钟调用", BLUE, "locale"),
            ("入库距今秒", TEAL, "locale"),
            ("定位覆盖 %", GREEN, "locale"),
            ("独立 Trace", VIOLET, "locale"),
        ],
    )
    cards(
        p[320],
        [
            ("请求量", BLUE, "locale"),
            ("入口调用", TEAL, "locale"),
            ("内部调用", VIOLET, "locale"),
            ("峰值 QPS", GOLD, "locale"),
            ("HTTP 2xx %", GREEN, "locale"),
        ],
    )
    layout = [
        (310, 0, 0, 14, 4),
        (311, 14, 0, 10, 4),
        (312, 0, 4, 9, 9),
        (322, 9, 4, 8, 9),
        (321, 17, 4, 7, 9),
        (313, 0, 13, 12, 10),
        (314, 12, 13, 12, 10),
        (315, 0, 23, 12, 8),
        (318, 12, 23, 12, 8),
        (316, 0, 31, 12, 9),
        (317, 12, 31, 12, 9),
        (319, 0, 40, 11, 5),
        (320, 11, 40, 13, 5),
    ]
    for key, x, y, w, h in layout:
        p[key]["gridPos"] = dict(x=x, y=y, w=w, h=h)
    return [p[item[0]] for item in layout]
