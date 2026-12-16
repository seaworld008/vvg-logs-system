"""Read-only Linux check for a collector reading beyond the end of a log."""
import argparse
import json
import os
from pathlib import Path
import stat
import time


def sample(proc, roots):
    """Collect by descriptor and identity, never by path alone."""
    result = {}
    for descriptor in (proc / 'fd').iterdir():
        if not descriptor.name.isdigit():
            continue
        try:
            path = os.readlink(descriptor)
            if not path.startswith('/') or not any(path.startswith(root + '/') for root in roots):
                continue
            before = descriptor.stat()
            if not stat.S_ISREG(before.st_mode):
                continue
            info = (proc / 'fdinfo' / descriptor.name).read_text()
            pos = next(int(line.split()[1]) for line in info.splitlines() if line.startswith('pos:'))
            after = descriptor.stat()
            if not os.path.samestat(before, after) or os.readlink(descriptor) != path:
                continue
            key = (descriptor.name, after.st_dev, after.st_ino, path)
            result[key] = (pos, after.st_size)
        except FileNotFoundError:
            # A rotation may close a descriptor between any two reads.
            continue
    return result


def compare(first, second):
    rows = []
    for key in sorted(first.keys() & second.keys()):
        (p0, s0), (p1, s1) = first[key], second[key]
        issue = None
        if p0 > s0 and p1 > s1:
            issue = 'position_beyond_eof'
        elif p0 == p1 and p1 < s1 and s1 > s0:
            issue = 'growing_without_progress'
        if issue:
            rows.append(dict(file=key[3], device=key[1], inode=key[2], position=p1,
                             size=s1, issue=issue))
    return rows


def descriptor_budget(proc):
    """Count all FDs, including sockets and state files outside the log roots."""
    used = sum(1 for entry in (proc / 'fd').iterdir() if entry.name.isdigit())
    line = next(line for line in (proc / 'limits').read_text().splitlines()
                if line.startswith('Max open files'))
    soft = line.split()[3]
    return used, None if soft == 'unlimited' else int(soft)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int, help='Host PID of the collector')
    parser.add_argument('roots', nargs='+', help='Absolute log directories as seen by the collector')
    parser.add_argument('--seconds', type=int, default=15)
    args = parser.parse_args()
    if args.pid <= 0 or args.seconds < 1:
        parser.error('Expected a positive PID and sampling interval')
    roots = [os.path.normpath(p) for p in args.roots]
    if any(not p.startswith('/') or not p.strip('/') for p in roots):
        parser.error('Specify explicit absolute log directories')
    proc = Path('/proc') / str(args.pid)
    start = (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]
    first = sample(proc, roots)
    time.sleep(args.seconds)
    second = sample(proc, roots)
    if start != (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]:
        parser.error('Collector changed during sampling')
    matched = first.keys() & second.keys()
    rows = compare(first, second)
    used, soft = descriptor_budget(proc)
    if soft is not None and used * 10 >= soft * 9:
        rows.append(dict(issue='fd_pressure', used=used, soft_limit=soft))
    print(json.dumps(dict(stable_descriptors=len(matched), fd_used=used,
                          fd_soft_limit=soft, issues=rows)))
    return 2 if not matched else int(bool(rows))


if __name__ == '__main__':
    raise SystemExit(run())
