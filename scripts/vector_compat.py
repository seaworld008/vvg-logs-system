"""Normalize inherited Vector settings on a private copy before rendering."""


def normalize_sink(sink):
    for key in ("healthcheck", "acknowledgements"):
        if isinstance(sink.get(key), bool):
            sink[key] = {"enabled": sink[key]}


def normalize_config(config):
    if isinstance(config.get("acknowledgements"), bool):
        config["acknowledgements"] = {"enabled": config["acknowledgements"]}
    for source in config.get("sources", {}).values():
        # Vector 0.64 uses downstream sink policy. Splunk HEC has its own setting.
        if source.get("type") in {"file", "kubernetes_logs", "kafka"}:
            source.pop("acknowledgements", None)
    for sink in config.get("sinks", {}).values():
        normalize_sink(sink)
