"""Power Automate helpers for the Rep Brief's ordinary cloud flows (the morning card and RepBriefAsk).

These flows sit in the owner's "My flows" in the pilot environment and run on the owner's own connections
("Embedded"). The Copilot Studio agent flow is a different kind of flow; deploy_agent.py handles it.
"""
from __future__ import annotations

import urllib.parse

from deploy_agent import http, token

FLOW_SCOPE = "https://service.flow.microsoft.com//.default"
HUB_SCOPE = "https://apihub.azure.com/.default"
FLOW_API = "https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/environments"
SCHEMA = "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#"
API_PREFIX = "/providers/Microsoft.PowerApps/apis/"


def flow_url(cfg: dict, flow_id: str = "", path: str = "", query: str = "") -> str:
    url = f"{FLOW_API}/{cfg['environment']['id']}/flows"
    if flow_id:
        url += f"/{flow_id}"
    return f"{url}{path}?api-version=2016-11-01" + (f"&{query}" if query else "")


def definition(triggers: dict, actions: dict, description: str) -> dict:
    return {"$schema": SCHEMA, "contentVersion": "1.0.0.0",
            "parameters": {"$authentication": {"defaultValue": {}, "type": "SecureObject"},
                           "$connections": {"defaultValue": {}, "type": "Object"}},
            "triggers": triggers, "actions": actions, "outputs": {}, "description": description}


def connector_action(api: str, operation: str, parameters: dict, run_after: dict | None = None) -> dict:
    return {"type": "OpenApiConnection", "runAfter": run_after or {},
            "inputs": {"host": {"apiId": API_PREFIX + api, "connectionName": api, "operationId": operation},
                       "parameters": parameters, "authentication": "@parameters('$authentication')"}}


def text_input(title: str, description: str) -> dict:
    return {"title": title, "type": "string", "description": description, "x-ms-content-hint": "TEXT",
            "x-ms-dynamically-added": True}


def embedded_references(connections: dict[str, str]) -> dict:
    """{api: connection name} -> the flow's connection references, all on the owner's own connections."""
    return {api: {"connectionName": name, "source": "Embedded", "id": API_PREFIX + api, "tier": "NotSpecified"}
            for api, name in connections.items()}


def save_flow(cfg: dict, flow_id: str, display_name: str, flow_definition: dict, references: dict) -> tuple[str, dict]:
    """Create the flow (switched on) when flow_id is blank, otherwise replace its definition. Returns (id, properties)."""
    bearer = token(cfg, FLOW_SCOPE)
    properties = {"displayName": display_name, "definition": flow_definition, "connectionReferences": references}
    if flow_id:
        code, body, _ = http("PATCH", flow_url(cfg, flow_id), bearer, {"properties": properties})
    else:
        code, body, _ = http("POST", flow_url(cfg), bearer, {"properties": {**properties, "state": "Started"}})
    if code >= 400:
        raise SystemExit(f"{display_name}: {code} {str(body)[:800]}")
    return body["name"], body["properties"]


def get_flow(cfg: dict, flow_id: str) -> dict:
    code, body, _ = http("GET", flow_url(cfg, flow_id), token(cfg, FLOW_SCOPE))
    if code >= 400:
        raise SystemExit(f"flow {flow_id}: {code} {str(body)[:300]}")
    return body


def latest_runs(cfg: dict, flow_id: str, top: int = 5) -> list[dict]:
    code, body, _ = http("GET", flow_url(cfg, flow_id, "/runs", f"$top={top}"), token(cfg, FLOW_SCOPE))
    if code >= 400:
        raise SystemExit(f"runs: {code} {str(body)[:300]}")
    return body.get("value", [])


def run_actions(cfg: dict, flow_id: str, run_name: str) -> list[dict]:
    code, body, _ = http("GET", flow_url(cfg, flow_id, f"/runs/{run_name}/actions"), token(cfg, FLOW_SCOPE))
    if code >= 400:
        raise SystemExit(f"run actions: {code} {str(body)[:300]}")
    return body.get("value", [])


def run_manual(cfg: dict, flow_id: str, inputs: dict) -> tuple[int, object]:
    """Start a flow that has a manual (button) trigger with these inputs, as the Run flow panel does: through the
    flow's own trigger address. The management API's trigger run ignores inputs, and Microsoft blocks the callback
    URL for these triggers. Blank inputs are left out, as the panel does."""
    uri = get_flow(cfg, flow_id)["properties"].get("flowTriggerUri")
    if not uri:
        return 0, "the flow has no trigger address (is it a manual flow?)"
    code, body, _ = http("POST", uri, token(cfg, HUB_SCOPE), {k: v for k, v in inputs.items() if v})
    return code, body


def run_link(cfg: dict, flow_id: str, run_name: str = "") -> str:
    base = f"https://make.powerautomate.com/environments/{cfg['environment']['id']}/flows/{flow_id}"
    return f"{base}/runs/{urllib.parse.quote(run_name)}" if run_name else f"{base}/details"
