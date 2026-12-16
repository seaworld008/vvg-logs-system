#!/usr/bin/env python3
"""Read-only Linux PHP log preflight against a rendered host Vector configuration."""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from collections import Counter

import yaml

SAMPLE = 65536


def matches(path, pattern):
    """Match slash-delimited globs. A whole ** component may consume zero directories."""
    parts = Path(path).parts
    positions = {0}
    for token in Path(pattern).parts:
        if not positions:
            return False
        if token == '**':
            positions = set(range(min(positions), len(parts)+1))
        else:
            positions = {i+1 for i in positions if i < len(parts) and fnmatch.fnmatchcase(parts[i], token)}
    return len(parts) in positions


def inode_positions(state, sources):
    result = {}
    if state is None:
        return result
    if not state.is_dir():
        raise ValueError('Missing state directory')
    for sid in sources:
        path = state / sid / 'checkpoints.json'
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding='utf-8'))
        if doc['version'] != '1':
            raise ValueError('Unsupported checkpoint version')
        for row in doc['checkpoints']:
            key = row['fingerprint'].get('dev_inode')
            if key:
                result.setdefault(tuple(key), []).append((sid, row['position']))
    return result


def audit(config, roots, state=None):
    sources = {k:v for k,v in config['sources'].items() if v['type']=='file'}
    if not sources or any(not re.fullmatch('[a-z][a-z0-9_]*', s) for s in sources):
        raise ValueError('Expected rendered host sources')
    positions = inode_positions(state, sources)
    findings, counts, signatures, visited = [], Counter(), {}, set()

    def flag(code, path, **details):
        findings.append(dict(issue=code, path=str(path), **details))

    def walk_error(error):
        raise error

    for root in roots:
        if not root.is_absolute() or root == Path('/') or not root.is_dir() or root.resolve() != root:
            raise ValueError('Use absolute, real log roots')
        for folder, dirs, names in os.walk(root, onerror=walk_error):
            for name in dirs:
                if (Path(folder) / name).is_symlink():
                    flag('symlink', Path(folder) / name)
            for name in names:
                path = Path(folder) / name
                if path in visited:
                    continue
                visited.add(path)
                if path.is_symlink():
                    flag('symlink', path)
                    continue
                if path.suffix not in ('.log', '.jsonl', '.ndjson'):
                    continue
                st = path.stat()
                if not stat.S_ISREG(st.st_mode):
                    flag('non_regular', path)
                    continue
                owners = [k for k,v in sources.items()
                          if any(matches(path, p) for p in v['include'])
                          and not any(matches(path, p) for p in v.get('exclude', []))]
                if len(owners) != 1:
                    flag('overlap' if owners else 'uncovered', path, sources=owners)
                    continue
                sid = owners[0]
                counts[sid] += 1
                for old, pos in positions.get((st.st_dev, st.st_ino), []):
                    if pos > st.st_size:
                        flag('position_beyond_eof', path, source=old, size=st.st_size, position=pos)
                if not st.st_size:
                    continue
                src = sources[sid]
                fp = src.get('fingerprint', {})
                if fp.get('strategy') != 'checksum':
                    continue
                lines = fp.get('lines', 1)
                if lines not in (1, 2) or fp.get('ignored_header_bytes', 0):
                    raise ValueError('Expected a rendered one/two-line fingerprint')
                with path.open('rb') as stream:
                    if not os.path.samestat(st, os.fstat(stream.fileno())):
                        flag('rotated_during_scan', path)
                        continue
                    prefix = b''.join(stream.readline(SAMPLE) for _ in range(lines))
                if not os.path.samestat(st, path.stat()):
                    flag('rotated_during_scan', path)
                if prefix.count(b'\n') != lines:
                    flag('short_or_oversized_prefix', path, source=sid)
                    continue
                if lines == 1 and re.fullmatch(rb'[-=]{5,}', prefix.strip()):
                    flag('separator_only', path, source=sid)
                key = (sid, hashlib.sha256(prefix).digest())
                if key in signatures:
                    flag('same_prefix', path, source=sid, other=str(signatures[key]))
                signatures[key] = path
    if not counts:
        flag('no_covered_files', roots[0])
    return dict(files_by_source=dict(counts), issues=findings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--root', type=Path, action='append', required=True)
    parser.add_argument('--state-dir', type=Path)
    args = parser.parse_args()
    try:
        config = yaml.safe_load(args.config.read_text(encoding='utf-8'))
        report = audit(config, args.root, args.state_dir)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, yaml.YAMLError) as exc:
        parser.error('Cannot complete preflight. Check config, roots and state (' + type(exc).__name__ + ')')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report['issues']))


if __name__ == '__main__':
    raise SystemExit(main())
