#!/usr/bin/env python3
"""Exercise two isolated VictoriaLogs clusters with synthetic events only."""
import json
import secrets
import subprocess
import time
from pathlib import Path
from urllib import request, parse, error

LAB = Path(__file__).resolve().parents[1] / "docker-compose/victorialogs/cluster-lab"
RUN = "vvgtest" + secrets.token_hex(6)


def compose(*args, capture=False):
    return subprocess.run(
        ["docker", "compose", "--project-name", RUN, "--file", str(LAB / "compose.yaml"), *args],
        cwd=LAB,
        check=True,
        stdout=subprocess.PIPE if capture else None,
        text=True,
        timeout=180,
    ).stdout


def url(name):
    endpoint = compose("port", name, "8427" if name == "read" else "9428", capture=True).strip()
    if not endpoint.startswith("127.0.0.1:"):
        raise RuntimeError("Expected a private, dynamic port")
    return "http://" + endpoint


def emit(label):
    data = json.dumps({"_msg": RUN + label, "job": "ha-demo"}).encode() + b"\n"
    q = request.Request(
        url("fanout") + "/insert/jsonline?_stream_fields=job",
        data,
        {"Content-Type": "application/stream+json"},
    )
    with request.urlopen(q, timeout=6) as response:
        assert 200 <= response.status < 300


def verify(name, *labels):
    endpoint = (
        url(name) + "/select/logsql/query?" + parse.urlencode({"query": '{job="ha-demo"}', "limit": 30})
    )
    expected = sorted(RUN + x for x in labels)
    deadline = time.monotonic() + 70
    last = "waiting"
    while time.monotonic() < deadline:
        try:
            with request.urlopen(endpoint, timeout=5) as r:
                rows = sorted(json.loads(line)["_msg"] for line in r if line.strip())
                if rows == expected:
                    print(name, labels, "OK", flush=True)
                    return
                last = f"{len(rows)} records"
        except (error.URLError, TimeoutError, ConnectionError) as exc:
            last = str(exc)
        time.sleep(1)
    raise RuntimeError(f"{name} expected {labels}, last response {last}")


def main():
    try:
        compose("up", "-d", "--pull", "never")
        time.sleep(4)
        emit("before")
        for name in ("select-a", "select-b", "read"):
            verify(name, "before")
        # A storage failure must not turn a partial answer into a successful full query.
        compose("stop", "a1")
        try:
            request.urlopen(url("select-a") + "/select/logsql/query?query=*", timeout=12)
        except error.HTTPError as exc:
            if exc.code != 502:
                raise
            print("strict query returned 502 as expected", flush=True)
        else:
            raise RuntimeError("Incomplete cluster accepted a strict query")
        verify("read", "before")
        compose("stop", "select-a", "insert-a")
        emit("during")
        verify("read", "before", "during")
        compose("start", "a1", "insert-a")
        # Keep public A reads out of rotation until the backlog is drained.
        verify("canary-a", "before", "during")
        compose("start", "select-a")
        verify("select-a", "before", "during")
        emit("after")
        for name in ("select-a", "select-b", "read"):
            verify(name, "before", "during", "after")
    except Exception:
        compose("logs", "--tail", "6")
        raise
    finally:
        compose("down", "--volumes", "--timeout", "30")


if __name__ == "__main__":
    main()
