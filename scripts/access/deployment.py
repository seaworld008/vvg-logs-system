"""Emit startup files alongside the two Vector configurations, without secrets."""

import yaml
from .pipeline import ASSETS


def startup(database, name, port):
    if not 1024 <= port <= 65535:
        raise ValueError("Invalid metrics port")
    container = f"vector-nginx-{name}" if name else "vector-access-analytics"
    project = name or "storefront"
    env = (ASSETS / "env.example").read_text(encoding="utf8")
    env = env.replace("vector-access-analytics", container).replace("gateway_logs", database)
    env = env.replace("ACCESS_METRICS_PORT=19625", f"ACCESS_METRICS_PORT={port}")
    scrape = yaml.safe_load((ASSETS / "scrape.yaml").read_text(encoding="utf8"))
    scrape[0]["job_name"] = container
    config = scrape[0]["static_configs"][0]
    config["targets"] = [container + ":9599"]
    config["labels"].update(project=project, pipeline="nginx" if name else "gateway")
    return {
        "consumer.compose.yaml": (ASSETS / "compose.yaml").read_text(encoding="utf8"),
        "consumer.env.example": env,
        "producer.override.yaml": (ASSETS / "producer.override.yaml").read_text(encoding="utf8"),
        "scrape.yaml": yaml.safe_dump(scrape, sort_keys=False),
    }
