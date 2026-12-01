"""Create Power Platform connections for the Rep Brief flows, ready for the owner to approve.

    py tools\\tenant_connections.py create shared_teams teams
    py tools\\tenant_connections.py status

A connection is created unauthenticated and a consent link is printed. The owner opens the link, ticks "I have
verified this request" and clicks "Allow access"; the connection then shows Connected. The connection name is saved in
config/tenant.json under "connections" with the given key. Uses the scorecard app's cached sign-in silently.
"""
from __future__ import annotations

import argparse
import time
import urllib.parse
import uuid

from deploy_agent import http, load_config, save_config, token

POWERAPPS = "https://api.powerapps.com/providers/Microsoft.PowerApps/apis"


def connectivity_host(environment_id: str) -> str:
    bare = environment_id.replace("-", "").lower()
    return f"{bare[:-2]}.{bare[-2:]}.environment.api.powerplatform.com"


def connection_url(environment_id: str, api: str, name: str) -> str:
    query = urllib.parse.quote(f"environment eq '{environment_id}'")
    return f"{POWERAPPS}/{api}/connections/{name}?api-version=2016-11-01&$filter={query}"


def create(cfg: dict, api: str, key: str) -> tuple[str, str]:
    environment_id = cfg["environment"]["id"]
    name = uuid.uuid4().hex
    bearer = token(cfg, "https://service.powerapps.com//.default")
    code, body, _ = http("PUT", f"{POWERAPPS}/{api}/connections/{name}?api-version=2016-11-01", bearer, {"properties": {
        "environment": {"id": f"/providers/Microsoft.PowerApps/environments/{environment_id}", "name": environment_id},
        "displayName": cfg.get("owner", "Rep Brief")}})
    if code >= 400:
        raise SystemExit(f"create {api}: {code} {str(body)[:300]}")
    query = urllib.parse.quote(f"environment eq '{environment_id}'")
    code, link, _ = http("POST", f"https://{connectivity_host(environment_id)}/connectivity/connectors/{api}/connections/{name}"
                         f"/getConsentLink?api-version=1&$filter={query}", token(cfg, "https://api.powerplatform.com//.default"),
                         {"redirectUrl": "https://global.consent.azure-apim.net/redirect", "principalType": "NotSpecified"})
    if code >= 400 or not isinstance(link, dict) or not link.get("consentLink"):
        raise SystemExit(f"consent link {api}: {code} {str(link)[:300]}")
    cfg.setdefault("connections", {})[key] = {"api": api, "name": name}
    save_config(cfg)
    return name, link["consentLink"]


def connection_status(cfg: dict, api: str, name: str) -> str:
    code, body, _ = http("GET", connection_url(cfg["environment"]["id"], api, name),
                         token(cfg, "https://service.powerapps.com//.default"))
    if code >= 400:
        return f"missing ({code})"
    return ((body.get("properties", {}).get("statuses") or [{}])[0]).get("status", "unknown")


def wait_connected(cfg: dict, api: str, name: str, seconds: int = 60) -> bool:
    started = time.time()
    while time.time() - started < seconds:
        if connection_status(cfg, api, name) == "Connected":
            return True
        time.sleep(5)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("create")
    make.add_argument("api")
    make.add_argument("key")
    sub.add_parser("status")
    args = parser.parse_args()
    cfg = load_config()
    if args.command == "create":
        name, link = create(cfg, args.api, args.key)
        print(f"{args.key}: {name}")
        print(link)
    else:
        connections = dict(cfg.get("connections", {}))
        connections.setdefault("excel", {"api": "shared_excelonlinebusiness", "name": cfg["excel"]["connection"]})
        for key, item in connections.items():
            print(f"{key:<10} {item['api']:<30} {connection_status(cfg, item['api'], item['name'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
