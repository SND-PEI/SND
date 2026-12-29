"""A Planner agent with a fake model and fake tools."""
import asyncio
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
from pydantic import BaseModel, ConfigDict

from shared.models.plugin import PluginMetadata
from worker.planner.agent import PlannerAgent
from worker.planner.client import SkynetClient, SkynetSettings
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, PluginTool


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


def completion(*, calls=None, content=None, reason=None):
    return {"choices": [{"finish_reason": reason or ("tool_calls" if calls else "stop"),
                         "message": {"role": "assistant", "content": content,
                                     "reasoning_content": "internal text",
                                     **({"tool_calls": calls} if calls else {})}}]}


def call(id="call-1", name="proxmox__get_resources", arguments="{}"):
    return {"id": id, "type": "function", "function": {"name": name, "arguments": arguments}}


def build_agent(responses, **limits):
    requests = []
    read = AsyncMock(return_value={"cpu_logical_count": 32})
    write = AsyncMock()

    class Plugin:
        plugin_id = "proxmox"
        version = "1.0.0"

        def get_tools(self):
            return [PluginTool("get_resources", "Resources", Arguments, read, True),
                    PluginTool("delete_vm", "Write", Arguments, write, False)]

    def handler(request):
        assert request.headers['authorization'] == 'Bearer fake-test-key'
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(requests)-1])

    registry = PluginRegistry(InMemoryPluginRepository([PluginMetadata(
        plugin_id='proxmox', name='Proxmox', description='Resources', version='1.0.0', enabled=True
    )]), {'proxmox': lambda metadata: Plugin()})
    asyncio.run(registry.load())
    client = SkynetClient(SkynetSettings(api_key='fake-test-key'), transport=httpx.MockTransport(handler))
    return PlannerAgent(client, registry, **limits), requests, read, write


OBSERVATION = {
    "node": "flux-node5", "observed_at": "2026-11-21T20:00:15Z",
    "cpu_logical_count": 32, "cpu_usage_percent": 2.0,
    "memory_total_mib": 354562.0, "memory_used_mib": 24910.0,
    "memory_free_mib": None, "memory_available_mib": 329652.0,
    "uptime_seconds": 123,
    "storage": {"name": "performance", "type": "lvm", "active": True,
                "enabled": True, "shared": True, "total_gib": 8192.0,
                "used_gib": 6394.0, "available_gib": 1798.0},
}


def build_planner(responses, **limits):
    agent, requests, read, write = build_agent(responses, **limits)
    read.return_value = deepcopy(OBSERVATION)
    return agent, requests, read, write


SCENARIOS = Path(__file__).resolve().parents[2] / 'shared/examples/scenarios'


def proposal(name='s1.json'):
    return {'status': 'proposal', 'summary': 'Proposta para revisão do utilizador.',
            'assumptions': ['Dimensionamento proposto, sem reserva de recursos.'],
            'network_spec': json.loads((SCENARIOS / name).read_text())}


def final(data):
    return completion(content=json.dumps(data))
