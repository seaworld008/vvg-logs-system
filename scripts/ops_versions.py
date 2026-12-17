"""Read public release metadata. No access to deployments or local credentials."""

import json
import re
import time
import urllib.request
from functools import lru_cache


def parts(version):
    if not re.fullmatch(r"\d+(?:\.\d+){2,3}", version):
        raise ValueError("expected a numeric version")
    return tuple(map(int, version.split(".")))


@lru_cache(maxsize=None)
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "vvg-release-review"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return json.load(response)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def source(key, spec):
    if "plugin" in spec:
        return "https://grafana.com/grafana/plugins/" + spec["plugin"] + "/"
    if key == "mysql":
        return "https://dev.mysql.com/doc/relnotes/mysql/8.4/en/"
    return "https://github.com/" + spec["github"] + "/releases"


def candidates(key, spec):
    if "plugin" in spec:
        response = fetch("https://grafana.com/api/plugins/" + spec["plugin"] + "/versions")
        return [
            item["version"]
            for item in response["items"]
            if not item.get("isPreRelease") and not item.get("isDeprecated")
        ]
    base = "https://api.github.com/repos/" + spec["github"]
    if key == "mysql":
        refs = fetch(base + "/git/matching-refs/tags/mysql-" + spec["series"] + ".")
        return [x["ref"].removeprefix("refs/tags/mysql-") for x in refs]
    releases = fetch(base + "/releases?per_page=100")
    return [r["tag_name"] for r in releases if not r["draft"] and not r["prerelease"]]


def select(key, spec, tags):
    """Only explicit release formats. Some upstream RC builds are marked stable."""
    pattern = r"v?(\d+\.\d+\.\d+)"
    if key == "clickhouse":
        pattern = r"v(\d+\.\d+\.\d+\.\d+)-(?:stable|lts)"
    elif key == "mysql":
        pattern = r"(\d+\.\d+\.\d+(?:\.\d+)?)"
    versions = [m[1] for tag in tags if (m := re.fullmatch(pattern, tag))]
    allowed = [v for v in versions if "series" not in spec or v.startswith(spec["series"] + ".")]
    if not allowed:
        raise ValueError("empty release track")
    return max(allowed, key=parts), max(versions, key=parts)


def scan(catalog):
    rows = []
    for key, spec in catalog.items():
        row = dict(component=key, baseline=spec["pin"], source=source(key, spec))
        try:
            current, overall = select(key, spec, candidates(key, spec))
            cmp = parts(current)
            base = parts(spec["pin"])
            status = "review" if cmp > base else "verify" if cmp < base else "current"
            if current != overall and status == "current":
                status = "other-series"
            row.update(candidate=current, newest_seen=overall, status=status)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            row.update(status="unknown", error=type(exc).__name__)
        rows.append(row)
    return rows


def render(rows):
    lines = [
        "# 组件版本巡检",
        "",
        "基线来自仓库。候选需要复核发布说明、镜像可用性、适用架构和数据格式。",
        "",
        "| 组件 | 已验证 | 同轨候选 | 检索到的最高版本 | 处理 |",
        "|---|---|---|---|---|",
    ]
    labels = {
        "review": "评估升级",
        "verify": "基线领先，复核来源",
        "current": "版本一致",
        "unknown": "查询失败",
        "other-series": "另有跨系列版本",
    }
    for row in rows:
        lines.append(
            f"| [{row['component']}]({row['source']}) | {row['baseline']} | "
            f"{row.get('candidate', '—')} | {row.get('newest_seen', '—')} | "
            f"{labels[row['status']]} |"
        )
    return "\n".join(lines) + "\n"
