#!/usr/bin/env python3
"""Offline verification of repository-local Markdown paths and public entry points."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def check_guides(text, filename, guides, analytics, components):
    """Keep the primary paths visible even when GitHub collapses details."""
    errors = []
    visible = re.sub(r"<details\b.*?</details>", "", text, flags=re.I | re.S)
    sections = re.split(r"^## (.+)$", visible, flags=re.M)
    by_heading = dict(zip(sections[1::2], sections[2::2]))
    for title in (guides, analytics, components):
        if title not in by_heading:
            errors.append(f"{filename}: missing visible section {title}")
    for path in ("docs/access-analytics.md", "docs/nginx-access.md", "docs/operations/monitoring.md"):
        if f"]({path})" not in by_heading.get(guides, ""):
            errors.append(f"{filename}: keep {path} in the expanded guide table")
    for image in ("access-overview.png", "nginx-access-overview.png"):
        if f"docs/images/{image}" not in by_heading.get(analytics, ""):
            errors.append(f"{filename}: missing visible analytics screenshot {image}")
    rows = [line for line in by_heading.get(components, "").splitlines() if line.startswith("|")][2:]
    if not rows or any(row.count("](https://") != 1 for row in rows):
        errors.append(f"{filename}: list one linked component per row")
    return errors


def check_website():
    """Check the static project site without fetching external pages."""
    errors = []
    site = ROOT / "docs"
    page = (site / "index.html").read_text(encoding="utf8")
    ids = re.findall(r'\bid="([^"]+)"', page)
    if len(ids) != len(set(ids)):
        errors.append("docs/index.html: duplicate id")
    for attr, link in re.findall(r'\b(href|src|data-image|data-doc)="([^"]+)"', page):
        target = urlsplit(link)
        if target.scheme:
            continue
        if target.path:
            path = ((ROOT if attr == "data-doc" else site) / unquote(target.path)).resolve()
            if ROOT not in path.parents or not path.is_file():
                errors.append(f"docs/index.html: missing {link}")
        elif target.fragment and target.fragment not in ids:
            errors.append(f"docs/index.html: missing section {link}")
    commands = re.search(r'<code id="commands">(.*?)</code>', page, re.S)
    for filename, guides, analytics, components in (
        ("README.md", "VVG 主系统文档", "Gateway 与 NGINX 日志分析", "官方组件能力"),
        ("README.en.md", "Operations guides", "Gateway and NGINX analytics", "Components"),
    ):
        text = (ROOT / filename).read_text(encoding="utf8")
        errors.extend(check_guides(text, filename, guides, analytics, components))
        if not commands or commands[1].strip() != text.split("```bash", 1)[-1].split("```", 1)[0].strip():
            errors.append(f"{filename}: quick start differs from website")
    return errors


def main():
    bad = check_website()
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
