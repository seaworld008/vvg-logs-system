#!/usr/bin/env python3
"""Send one synthetic event through Vector and query VictoriaLogs over loopback."""
import json
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from urllib import parse, request

VECTOR = "timberio/vector:0.64.0-alpine"
VL = "victoriametrics/victoria-logs:v1.56.0"


def docker(*args, data=None):
    return subprocess.run(
        ["docker", *args], input=data, text=True, capture_output=True, check=True, timeout=80
    ).stdout.strip()


def run():
    run_id = "vvgdemo" + secrets.token_hex(6)
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "vector.json"
        cfg.write_text(
            json.dumps(
                {
                    "sources": {"demo": {"type": "stdin"}},
                    "sinks": {
                        "vl": {
                            "type": "loki",
                            "inputs": ["demo"],
                            "endpoint": "http://logs:9428",
                            "path": "/insert/loki/api/v1/push",
                            "labels": {"job": "vvg-quickstart"},
                            "encoding": {"codec": "text"},
                            "compression": "none",
                            "healthcheck": {"enabled": False},
                            "acknowledgements": {"enabled": True},
                        }
                    },
                }
            )
        )
        cfg.chmod(0o644)
        network = docker("network", "create", run_id)
        try:
            cid = docker(
                "run",
                "-d",
                "--rm",
                "--pull",
                "never",
                "--network",
                run_id,
                "--network-alias",
                "logs",
                "-p",
                "127.0.0.1::9428",
                VL,
                "-retentionPeriod=1d",
            )
            try:
                url = "http://" + docker("port", cid, "9428/tcp")
                time.sleep(2)
                docker(
                    "run",
                    "--rm",
                    "-i",
                    "--pull",
                    "never",
                    "--network",
                    run_id,
                    "-v",
                    f"{cfg}:/test.json:ro",
                    VECTOR,
                    "--config",
                    "/test.json",
                    data=run_id + "\n",
                )
                q = parse.urlencode({"query": '{job="vvg-quickstart"} "' + run_id + '"', "limit": 2})
                for _ in range(30):
                    with request.urlopen(url + "/select/logsql/query?" + q, timeout=4) as response:
                        if [json.loads(line)["_msg"] for line in response if line.strip()] == [run_id]:
                            print("PASS: Vector -> VictoriaLogs -> LogsQL (one matching event)")
                            return
                    time.sleep(1)
                raise RuntimeError("Expected one searchable marker")
            finally:
                docker("stop", "-t", "20", cid)
        finally:
            docker("network", "rm", network)


if __name__ == "__main__":
    try:
        run()
    except subprocess.CalledProcessError as e:
        raise SystemExit(e.stderr)
