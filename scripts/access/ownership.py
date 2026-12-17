"""Build gateway single-owner configuration from both *live* Vector configurations."""

from copy import deepcopy
import re
from datetime import datetime
from .pipeline import MASK, remap
from vector_compat import normalize_config


def consolidate(gw, general, pod, namespace, container, tenant, cut):
    if not all(re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", s) for s in (pod, namespace, container)):
        raise ValueError("Expected Kubernetes DNS labels")
    datetime.strptime(cut, "%Y-%m-%dT%H:%M:%SZ")
    if "ownership" in general["transforms"] or "raw_gateway" in gw["transforms"]:
        raise ValueError("Refusing to repeat the ownership handoff")
    gateway, logs = deepcopy(gw), deepcopy(general)
    normalize_config(gateway)
    normalize_config(logs)
    src = gateway["sources"]["gateway_logs"]
    expected = f"/var/log/containers/{pod}-*_{namespace}_{container}-*.log"
    if src["include"] != [expected] or src["ignore_checkpoints"]:
        raise ValueError("unexpected source")
    pattern = r"^\S+ (?:stdout|stderr) [FP] (?:\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d|(?:TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\b)"
    src["multiline"].update(start_pattern=pattern, condition_pattern=pattern, timeout_ms=3000)
    ts = gateway["transforms"]
    ts["capture_automq_source_file"][
        "source"
    ] += r"""
msg = string!(.message)
first = parse_regex!(msg, r'^(?P<ts>\S+) (?P<stream>stdout|stderr) [FP] ')
.timestamp = parse_timestamp!(first.ts, "%+")
.stream = first.stream
msg = replace(msg, r'(?m)^\S+ (?:stdout|stderr) P (.*)$', decode_base64!("JDE=") + "__VVG_PARTIAL__")
msg = replace(msg, r'(?m)^\d{4}-\d\d-\d\dT\S+ (?:stdout|stderr) F ', "")
.message = replace(msg, "__VVG_PARTIAL__\n", "")
"""
    ts["capture_automq_source_file"].update(drop_on_error=True, drop_on_abort=True, reroute_dropped=True)
    ts["sanitize_parse_failures"]["inputs"].append("capture_automq_source_file.dropped")
    ts["raw_window"] = dict(
        type="filter",
        inputs=["capture_automq_source_file"],
        condition=f"timestamp!(.timestamp) >= t'{cut}'",
    )
    level = r"""lvl = parse_regex(msg, r'^\S+\s+\S+\s+(?P<level>TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\b') ?? {}
.level = downcase(string(lvl.level) ?? "unknown")
"""
    raw = (
        r"""file = string!(.file)
info = parse_regex!(file, r'/containers/(?P<pod>[^/]+)_NAMESPACE_CONTAINER-(?P<id>[a-f0-9]+)\.log$')
.kubernetes = {"pod_namespace":"NAMESPACE","pod_name":info.pod,"container_name":"CONTAINER","container_id":info.id}
msg = string!(.message)
""".replace(
            "NAMESPACE", namespace
        ).replace(
            "CONTAINER", container
        )
        + MASK
        + r"""
._msg = msg
del(.message)
""" + level
    )
    ts["raw_gateway"] = dict(
        type="remap", inputs=["raw_window"], source=raw, drop_on_error=True, reroute_dropped=True
    )
    ts["sanitize_parse_failures"]["inputs"].append("raw_gateway.dropped")
    ts["sanitize_parse_failures"][
        "source"
    ] = '. = {"reason":"parse_failed", "component":.metadata.dropped.component_id, "at":now()}\n'
    # Application-side clipping may leave broken JSON inside the response body.
    # Preserve the original text in VL. Recover only complete envelope fields for analytics.
    parse = ts["parse_gateway_event"]["source"]
    if "gateway = parse_json!(json_text)" not in parse:
        raise ValueError("Unexpected live gateway parser")
    ts["parse_gateway_event"]["source"] = parse.replace(
        "gateway = parse_json!(json_text)",
        r"""gateway, decode_error = parse_json(json_text)
if decode_error != null {
  # A concurrent write can append another request's tail after a complete envelope.
  # Parse only the first top-level closing brace. Never mix two response headers.
  first_json = parse_regex(json_text, r'(?ms)^(?P<one>\{.*?^\})\]') ?? {}
  if is_string(first_json.one) {
    json_text = string!(first_json.one)
    gateway, decode_error = parse_json(json_text)
  }
}
if decode_error != null {
  assert!(length(parse_regex_all!(json_text, r'(?m)^  "responseHeaders"\s*:')) == 1)
  gateway = {}
  for_each(parse_regex_all!(json_text, r'(?m)^  "(?P<key>userId|userType|routeId|schema|requestUrl|requestMethod|requestHeaders|userIp|responseHeaders|httpStatus|endTime|duration)"\s*:\s*(?P<val>[^\r\n]+?)\s*,?\r?$')) -> |_, field| {
    val = parse_json(string!(field.val)) ?? null
    gateway = set!(gateway, [string!(field.key)], val)
  }
  assert!(is_string(gateway.endTime) && is_string(gateway.duration) && is_string(gateway.requestUrl) && is_string(gateway.httpStatus))
  resp = parse_regex!(json_text, r'(?ms)^  "responseBody"\s*:\s*(?P<text>.*?)^  "responseHeaders"\s*:')
  bc = parse_regex!(string!(resp.text), r'(?m)^    "code"\s*:\s*"?(?P<num>-?\d{1,10})\b')
  gateway.responseBody = {"code":to_int!(bc.num)}
  rh = parse_json!(string!(gateway.responseHeaders))
  assert!(is_string(rh."trace-id"))
  rq = parse_json(string(gateway.requestHeaders) ?? "{}") ?? {}
  assert!(!is_string(rq."trace-id") || rq."trace-id" == rh."trace-id")
}
""",
    )
    # Restrict URL credentials before the structured branch is serialized.
    ts["parse_gateway_event"][
        "source"
    ] += """
.query = ""
.referer = "-"
.http_user_agent = .client_browser_family
.xff = "-"
"""
    sink = deepcopy(logs["sinks"]["victorialogs_oversized"])
    sink.update(
        inputs=["raw_gateway"],
        tenant_id=tenant,
        buffer=dict(type="disk", max_size=3221225472, when_full="block"),
        request=dict(concurrency=2, timeout_secs=60),
    )
    gateway["sinks"]["gateway_victorialogs"] = sink
    ts2 = logs["transforms"]
    guard = f'.kubernetes.pod_namespace == "{namespace}" && .kubernetes.container_name == "{container}" && starts_with(string(.kubernetes.pod_name) ?? "", "{pod}-")'
    ts2["ownership"] = dict(
        type="filter",
        inputs=["enhance_multiline"],
        condition=f"!({guard})",
    )
    # Until the dedicated reader takes over, the old reader still owns early
    # records. Never let these messages reach the application's Kafka sink.
    ts2["early_gateway"] = dict(
        type="filter", inputs=["enhance_multiline"],
        condition=f"({guard}) && timestamp!(.timestamp) < t'{cut}'",
    )
    ts2["early_mask"] = remap(
        ["early_gateway"],
        'msg = string!(del(.message))\n' + MASK + "._msg = msg\n" + level,
    )
    logs["sinks"]["early_victorialogs"] = deepcopy(logs["sinks"]["victorialogs_oversized"])
    logs["sinks"]["early_victorialogs"].update(
        inputs=["early_mask"], tenant_id=tenant, request=dict(concurrency=1, timeout_secs=60),
    )
    if ts2["add_msg_field"]["inputs"] != ["enhance_multiline"]:
        raise ValueError("Unexpected source routing")
    ts2["add_msg_field"]["inputs"] = ["ownership"]
    final = deepcopy(logs)
    final["sources"]["k8s_logs"]["exclude_paths_glob_patterns"].append(
        f"/var/log/pods/{namespace}_{pod}-*_*/{container}/*.log*"
    )
    return gateway, logs, final
