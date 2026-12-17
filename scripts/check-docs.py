#!/usr/bin/env python3
"""Offline verification of repository-local Markdown paths and public entry points."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def main():
    bad = []
    total = 0
    files = [*ROOT.glob("*.md")]
    for folder in ("docs", "docker-compose", "k8s-deployment", ".agents"):
        files.extend((ROOT / folder).rglob("*.md"))
    for doc in files:
        text = doc.read_text(encoding="utf8")
        if len(re.findall("^```", text, flags=re.M)) % 2:
            bad.append(f"{doc.name}: unbalanced code block")
        text = re.sub(r"^```.*?^```[^\n]*", "", text, flags=re.M | re.S)
        for link in re.findall(r"!?\[[^\]\n]*\]\(([^)\n]+)\)", text):
            target = urlsplit(link.strip("<>"))
            if target.scheme or not target.path:
                continue
            path = (doc.parent / unquote(target.path)).resolve()
            if ROOT not in (path, *path.parents) or not path.exists():
                bad.append(f"{doc.relative_to(ROOT)} -> {link}")
            total += 1
    # The guide must advance alongside each numbered release note.
    versions = sorted(
        (tuple(map(int, m.groups())), f.name)
        for f in (ROOT / "docs/releases").glob("v*.md")
        if (m := re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)\.md", f.name))
    )
    index = (ROOT / "docs/README.md").read_text(encoding="utf8")
    for label, (_, version) in zip(("本次变更", "上一版本"), reversed(versions)):
        if f"[{label}](releases/{version})" not in index:
            bad.append(f"Update docs/README.md {label} to {version}")
    for name in (
        "docs/README.md",
        "AGENTS.md",
        "docs/operations/upgrade.md",
        "docker-compose/nightingale/README.md",
        "docs/cluster-ha.md",
        "docs/access-analytics.md",
        "docs/capacity-planning.md",
        "README.en.md",
        "docs/images/access-overview.png",
        "docs/nginx-access.md",
        "docs/images/nginx-access-overview.png",
    ):
        if name not in (ROOT / "README.md").read_text(encoding="utf8"):
            bad.append(f"Missing entry point: {name}")
    if bad:
        raise SystemExit("\n".join(bad))
    print(f"PASS: {len(files)} documents, {total} local paths")


if __name__ == "__main__":
    main()
