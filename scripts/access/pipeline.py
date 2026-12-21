"""One file owner, masked direct search and an allowlisted analytics topic."""

from copy import deepcopy
from pathlib import Path
import json
import yaml
from .dashboard import GATES
from vector_compat import normalize_config, normalize_sink

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docker-compose/vector/access-analytics"
MASK = (ASSETS / "credentials.vrl").read_text(encoding="utf8")


def remap(inputs, source):
    return dict(type="remap", inputs=inputs, source=source, drop_on_error=True, drop_on_abort=True)


def geo_fields():
    return (ASSETS / "geo-fields.vrl").read_text(encoding="utf8")


def consumer():
    c = yaml.safe_load((ASSETS / "consumer.template.yaml").read_text(encoding="utf8"))
    c["transforms"]["geo"]["source"] = geo_fields() + (ASSETS / "geo.vrl").read_text(encoding="utf8")
    return c


def producer(live, raw, nginx_service=None):
    cfg = deepcopy(live)
    normalize_config(cfg)
    vl = deepcopy(raw)
    normalize_sink(vl)
    ts, sinks = cfg["transforms"], cfg["sinks"]
    if any(k.startswith("access_") for k in (*ts, *sinks)) or sinks["automq"]["inputs"] != [
        "drop_formatting_noise"
    ]:
        raise ValueError("Expected the unmodified host-automq collector")
    if vl.get("type") != "loki" or vl.get("acknowledgements", {}).get("enabled") is not True:
        raise ValueError("A VictoriaLogs Loki sink with acknowledgements is required")
    services = [nginx_service] if nginx_service else GATES
    selected = []
    for name in ts["normalize"]["inputs"]:
        code = ts[name]["source"]
        if any(f'.service = "{svc}"' in code for svc in services):
            if '.environment = "prod"' not in code or (
                not nginx_service and '.project = "storefront"' not in code
            ):
                raise ValueError("Verify project and environment before routing this service")
            if any(live["sources"][k].get("ignore_checkpoints") for k in ts[name]["inputs"]):
                raise ValueError("Checkpoint bypass is not supported")
            selected.append(name)
    if not selected:
        raise ValueError("No matching access source")
    # All records of selected services bypass the application topic, including
    # unknown envelopes and malformed access events. Only the parser emits to Kafka.
    cond = f"includes({json.dumps(services)}, .service)"
    ts["access_route"] = dict(type="route", inputs=["drop_formatting_noise"], route={"access": cond})
    sinks["automq"]["inputs"] = ["access_route._unmatched"]
    normal = ts["normalize"]["source"]
    start, end = normal.index("# Redact before"), normal.index(".original_message_bytes")
    ts["normalize"]["source"] = (
        normal[:start] + f"if !({cond}) {{\n" + normal[start:end] + "}\n" + normal[end:]
    )
    ts["access_raw"] = remap(
        ["access_route.access"],
        "msg = string!(del(.message))\n"
        + MASK
        + """._msg = msg
    del(._automq_partition_key)
    del(._automq_event_timestamp)
    """,
    )
    vl.update(
        inputs=["access_raw"],
        buffer=dict(type="disk", max_size=2147483648, when_full="block"),
        batch=dict(max_bytes=1048576, max_events=500, timeout_secs=1),
        request=dict(concurrency=2, timeout_secs=60),
    )
    sinks["access_vl"] = vl
    ts["access_events"] = dict(
        type="filter",
        inputs=["access_route.access"],
        condition="true" if nginx_service else 'contains(string(.message) ?? "", "[统一网关日志：")',
    )
    ts["access_parse"] = dict(
        remap(["access_events"], (ASSETS / "parse.vrl").read_text(encoding="utf8")),
        reroute_dropped=True,
    )
    ts["access_reject"] = remap(["access_parse.dropped"], '. = {"reason":"invalid_access"}')
    sinks["access_rejected"] = dict(type="blackhole", inputs=["access_reject"])
    kafka = deepcopy(sinks["automq"])
    kafka.update(
        topic="access.prod.storefront.v1",
        inputs=["access_parse"],
        buffer=dict(type="disk", max_size=1073741824, when_full="block"),
    )
    kafka["sasl"].update(username="store-access-producer", password="SECRET[kafka_auth.access]")
    kafka["librdkafka_options"]["queue.buffering.max.kbytes"] = "65536"
    sinks["access_queue"] = kafka
    return cfg
