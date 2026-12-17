#!/usr/bin/env python3
"""Agent entry point. Only the versions command uses the network."""
import argparse
import os
import tempfile
import json
from pathlib import Path
import re
import sys

import yaml

from ops_versions import parts, render, scan, source

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs/operations/lessons.md"
FIELDS = {"symptom": "现象", "evidence": "取证", "action": "处理", "verify": "验收", "rollback": "回退"}


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate key")
        return result


def read(path):
    return yaml.load(path.read_text(encoding="utf8"), Loader=StrictLoader)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def path_for(name):
    path = (ROOT / name).resolve()
    require(path.is_relative_to(ROOT) and path.is_file(), f"missing repository path {name}")
    return path


def catalog():
    components, tasks, lessons = [
        read(ROOT / "ops" / (name + ".yaml")) for name in ("components", "tasks", "lessons")
    ]
    for table in (components, tasks, lessons):
        require(isinstance(table, dict) and table, "empty catalog")
        for key in table:
            require(re.fullmatch("[a-z][a-z0-9-]+", key), f"invalid id {key}")
    for key, item in components.items():
        parts(item["pin"])
        require(("github" in item) != ("plugin" in item), f"{key} needs one source")
        require(
            (
                re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", item["github"])
                if "github" in item
                else re.fullmatch("[a-z0-9-]+", item["plugin"])
            ),
            key,
        )
        if "series" in item:
            require(item["pin"].startswith(item["series"] + "."), f"{key} track mismatch")
        path_for(item["guide"])
        for filename in item.get("files", []):
            body = path_for(filename).read_text(encoding="utf8")
            version = re.escape(item["pin"])
            require(
                re.search(r"(?<![\d.])" + version + r"(?![\d.])", body),
                f"{key}: {filename} disagrees with {item['pin']}",
            )
    for key, item in tasks.items():
        require(item["guides"] and item["check"] and item["accept"] and item["title"], key)
        for guide in item["guides"]:
            if ROOT / guide != INDEX:
                path_for(guide)
    validate_lessons(components, lessons)
    return components, tasks, lessons


def validate_lessons(components, lessons):
    require(isinstance(lessons, dict) and lessons, "expected lesson mapping")
    for key, lesson in lessons.items():
        require(re.fullmatch("[a-z][a-z0-9-]+", key), "invalid lesson id")
        require(set(lesson) == set(FIELDS) | {"component", "guide"}, f"{key} unexpected fields")
        require(lesson["component"] in components, f"{key} unknown component")
        path_for(lesson["guide"])
        for field in FIELDS:
            value = lesson.get(field)
            require(
                isinstance(value, str) and value.strip() and "\n" not in value,
                f"{key}: missing or multiline {field}",
            )


def index(components, lessons):
    out = [
        "# 组件与故障索引",
        "",
        "由 `ops/components.yaml` 和 `ops/lessons.yaml` 生成。"
        "编辑源文件后执行 `python3 scripts/ops.py render`。",
        "",
        "## 已验证版本",
        "",
        "| 组件 | 基线 | 候选范围 | 手册 |",
        "|---|---|---|---|",
    ]
    for key, spec in components.items():
        track = spec.get("series", "正式发布")
        out.append(
            f"| [{key}]({source(key, spec)}) | {spec['pin']} | {track} | "
            f"[操作](../../{spec['guide']}) |"
        )
    out += ["", "## 按症状查找", ""]
    for key, lesson in lessons.items():
        out.append(f"- [{lesson['symptom']}](#{key})")
    for key, lesson in lessons.items():
        out += ["", f"### {key}", ""]
        out.extend(f"- **{label}**　{lesson[field]}" for field, label in FIELDS.items())
        out += ["", f"[{lesson['component']} 手册](../../{lesson['guide']})"]
    return "\n".join(out) + "\n"


def review(data, components):
    """Compare expected units and observations by alias, never by row count."""
    expected = data["expected"]
    observed = data["observed"]
    require(isinstance(expected, dict) and expected and isinstance(observed, dict), "invalid inventory")
    rows = []
    for alias in sorted(set(expected) | set(observed)):
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,60}", alias), "use anonymized unit aliases")
        if alias not in expected:
            rows.append((alias, ["unexpected"]))
            continue
        component = expected[alias]
        require(component in components, f"unknown component for {alias}")
        if alias not in observed:
            rows.append((alias, ["missing"]))
            continue
        record = observed[alias]
        gaps = []
        if record.get("component") != component:
            gaps.append("ownership")
        if record.get("version") != components[component]["pin"]:
            gaps.append("version")
        for field in ("ready", "functional", "continuity", "rollback"):
            if record.get(field) is not True:
                gaps.append(field)
        rows.append((alias, gaps))
    return rows


def replace_text(path, text):
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", newline="\n", dir=path.parent, delete=False
    ) as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def record(file):
    """Add one reviewed lesson. A repeat can also repair an interrupted index write."""
    target = ROOT / "ops/lessons.yaml"
    incoming = read(file)
    lock = target.with_suffix(".lock")
    lock.touch(exist_ok=False)
    try:
        components, _, lessons = catalog()
        validate_lessons(components, incoming)
        require(len(incoming) == 1, "provide exactly one reviewed lesson")
        key = next(iter(incoming))
        if key in lessons:
            require(lessons[key] == incoming[key], "id already used, edit existing lesson explicitly")
        else:
            addition = yaml.safe_dump(incoming, allow_unicode=True, sort_keys=False, width=4096)
            replace_text(target, target.read_text(encoding="utf8").rstrip() + "\n" + addition)
            lessons.update(incoming)
        replace_text(INDEX, index(components, lessons))
    finally:
        lock.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for name in ("list", "check", "render"):
        sub.add_parser(name)
    sub.add_parser("plan").add_argument("task")
    sub.add_parser("lessons").add_argument("term", nargs="?", default="")
    sub.add_parser("record").add_argument("file", type=Path)
    sub.add_parser("review").add_argument("file", type=Path)
    sub.add_parser("versions").add_argument("--json", action="store_true")
    args = cli.parse_args()
    components, tasks, lessons = catalog()
    if args.command == "list":
        for key, task in tasks.items():
            print(f"{key:14} {task['title']}")
    elif args.command == "plan":
        require(args.task in tasks, "unknown task, run list")
        task = tasks[args.task]
        print(task["title"], *task["guides"], task["check"], task["accept"], sep="\n")
    elif args.command == "versions":
        rows = scan(components)
        print(json.dumps(rows, indent=2) if args.json else render(rows))
        return 2 if any(row["status"] == "unknown" for row in rows) else 0
    elif args.command == "lessons":
        matches = [
            key
            for key, entry in lessons.items()
            if args.term.casefold() in (key + " " + " ".join(entry.values())).casefold()
        ]
        require(matches, "no matching lesson")
        for key in matches:
            print(key, *lessons[key].values(), sep="\n")
    elif args.command == "review":
        rows = review(read(args.file), components)
        for alias, gaps in rows:
            print(alias, ", ".join(gaps) if gaps else "OK")
        return int(any(gaps for _, gaps in rows))
    elif args.command == "record":
        record(args.file)
    elif args.command == "render":
        replace_text(INDEX, index(components, lessons))
    elif args.command == "check":
        require(
            INDEX.read_text(encoding="utf8") == index(components, lessons),
            "outdated index, run python3 scripts/ops.py render",
        )
        print(f"PASS {len(tasks)} tasks, {len(components)} components, {len(lessons)} lessons")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as error:
        sys.exit(str(error))
    except (KeyError, TypeError, AttributeError, yaml.YAMLError, OSError):
        sys.exit("Invalid or missing operations data. Check YAML fields and paths locally.")
