"""Ciclo limitado modelo → ferramentas do Registry → modelo."""
import json
from pathlib import Path
from collections.abc import Sequence
from typing import cast

from shared.models.planner_history import HistoryMessage

from pydantic import ValidationError

from .client import PlannerError, SkynetClient
from .debug import save_invalid_response
from .plugins import PluginRegistry, RegistryError
from .prompts import SYSTEM_PROMPT, planning_prompt
from .results import (PlannerResult, PlanProposal, ObservedPlanProposal, RESULT_ADAPTER, RESULT_RESPONSE_FORMAT,
                      ResultFormatError, parse_result)
from infrastructure.proxmox.client import NodeResources


def _reject_constant(value: str):
    raise ValueError("Non-finite JSON number.")


def _validation_diagnostic(feedback: list[dict]) -> str:
    """Diagnóstico sem valores, texto gerado ou mensagens de exceções externas."""
    allowed = {'proposal', 'clarification', 'blocked', 'observed_resources', 'software_versions'}

    def collect(schema):
        if isinstance(schema, dict):
            allowed.update(schema.get('properties', {}))
            for value in schema.values():
                collect(value)
        elif isinstance(schema, list):
            for value in schema:
                collect(value)

    collect(RESULT_ADAPTER.json_schema())
    details = []
    for item in feedback[:10]:
        if 'format_error' in item:
            details.append(item['format_error'])
        elif 'missing_tools' in item:
            names = [name for name in item['missing_tools']
                     if name in {'proxmox__get_resources', 'rag__search'}]
            details.append('required tools without successful result: ' + ', '.join(names))
        elif 'type' in item:
            location = '.'.join(str(part) if isinstance(part, int) or part in allowed
                                else '<field>' for part in item.get('loc', []))
            details.append(f"{location or 'result'}: {item['type']}")
        else:
            details.append('invalid JSON (or duplicate keys/non-finite numbers)')
    return '; '.join(details)


class PlannerAgent:
    def __init__(self, client: SkynetClient, registry: PluginRegistry, *,
                 max_rounds: int = 8, max_tool_calls: int = 12, max_corrections: int = 3,
                 debug_dir: Path | None = None):
        if max_rounds < 1 or max_tool_calls < 1 or max_corrections < 0:
            raise ValueError("Round/tool limits must be positive; corrections must be non-negative.")
        self.debug_dir = debug_dir
        self.client = client
        self.registry = registry
        self.max_rounds = max_rounds
        self.max_tool_calls = max_tool_calls
        self.max_corrections = max_corrections

    async def run(self, request: str, *, history: Sequence[HistoryMessage] = ()) -> str:
        return cast(str, await self._run(request, history=history, planning=False))

    async def plan(self, request: str, *, history: Sequence[HistoryMessage] = ()) -> PlannerResult:
        return cast(PlannerResult, await self._run(request, history=history, planning=True))

    async def _run(self, request: str, *, history: Sequence[HistoryMessage],
                   planning: bool) -> str | PlannerResult:
        if not request.strip():
            raise PlannerError("The request cannot be empty.")
        # Contexto explícito, nunca uma lista global partilhada entre utilizadores.
        previous = [HistoryMessage.model_validate(item) for item in history][-40:]
        while previous and previous[0].role != "user":
            previous.pop(0)
        if sum(len(item.content) for item in previous) + len(request) > 64000:
            raise PlannerError("Conversation context is too large; start a new conversation.")
        # O chamador carrega o Registry.
        tools = [{"type": "function", "function": {
            "name": item["name"], "description": item["description"],
            "parameters": item["input_schema"],
        }} for item in self.registry.list_tools()]
        messages = [{"role": "system", "content": planning_prompt() if planning else SYSTEM_PROMPT},
                    *[item.model_dump() for item in previous],
                    {"role": "user", "content": request}]
        used_ids: set[str] = set()
        executed = 0
        corrections = 0
        successful_tools: set[str] = set()
        observed_resources: NodeResources | None = None
        available_tools = {tool['function']['name'] for tool in tools}
        # After an invalid final answer, the correction is asked without tools and with the result schema
        # enforced by the server (Skynet refuses both at once); the tools already ran in this conversation.
        constrained = False
        for _ in range(self.max_rounds):
            if constrained:
                answer = await self.client.complete(messages, [], response_format=RESULT_RESPONSE_FORMAT)
            else:
                answer = await self.client.complete(messages, tools)
            constrained = False
            calls = answer.tool_calls or []
            if not calls:
                if not planning:
                    return answer.content or ""
                missing_tools = False
                try:
                    parsed = parse_result(answer.content or "")
                except ValidationError as error:
                    feedback = [{"loc": list(item["loc"]), "type": item["type"],
                                 "message": item["msg"][:500]}
                                for item in error.errors(include_input=False, include_context=False)][:50]
                except ResultFormatError as error:
                    feedback = [{"format_error": str(error)}]
                except ValueError:
                    feedback = [{"message": "Return one valid JSON object matching the schema; no Markdown, duplicate keys or non-finite numbers."}]
                else:
                    required = {"proxmox__get_resources"}
                    if "rag__search" in available_tools:
                        required.add("rag__search")
                    missing = required - successful_tools
                    if isinstance(parsed, PlanProposal) and missing:
                        feedback = [{"message": "A proposal requires successful tool results in this run.",
                                     "missing_tools": sorted(missing)}]
                        missing_tools = True
                    else:
                        if isinstance(parsed, PlanProposal):
                            if observed_resources is None:
                                raise PlannerError("No validated resource observation available.")
                            return ObservedPlanProposal(
                                **parsed.model_dump(), observed_resources=observed_resources)
                        return parsed
                debug_note = ""
                if self.debug_dir is not None:
                    try:
                        path = save_invalid_response(answer.content or "", self.debug_dir)
                        debug_note = f" Debug response: {path}"
                    except OSError:
                        debug_note = " Debug response could not be saved."
                if corrections >= self.max_corrections:
                    raise PlannerError("Planner could not produce a valid result within the correction limit. "
                                       "Last validation: " + _validation_diagnostic(feedback) + debug_note)
                corrections += 1
                # A missing tool result needs the tools again; a format or schema error does not.
                constrained = not missing_tools
                messages.append(answer.model_dump(exclude_none=True))
                messages.append({"role": "user", "content": json.dumps({
                    "validation_errors": feedback,
                    "instruction": "Correct the result using the schema and original requirements. For proposal return ONLY status, summary, assumptions, network_spec. Remove observed_resources and software_versions: Python adds them. Preserve explicit requirements and propose omitted parameters. Use the required tools or report blocked if unavailable; never invent successful observations.",
                }, ensure_ascii=False)})
                continue
            ids = [call.id for call in calls]
            if len(set(ids)) != len(ids) or used_ids.intersection(ids):
                raise PlannerError("Skynet returned duplicate tool call IDs.")
            if executed + len(calls) > self.max_tool_calls:
                raise PlannerError("Planner tool-call limit reached.")
            used_ids.update(ids)
            # Não transporta reasoning_content nem outros campos privados do fornecedor.
            messages.append(answer.model_dump(exclude_none=True))
            for call in calls:
                executed += 1
                if planning and call.function.name == "proxmox__get_resources":
                    # Uma nova tentativa falhada não pode reutilizar a medição anterior.
                    observed_resources = None
                    successful_tools.discard(call.function.name)
                try:
                    arguments = json.loads(call.function.arguments, parse_constant=_reject_constant)
                    if not isinstance(arguments, dict):
                        raise ValueError("Expected object.")
                except ValueError:
                    result = {"ok": False, "error": "Arguments must be a valid JSON object."}
                else:
                    try:
                        data = await self.registry.execute(call.function.name, arguments)
                        if planning and call.function.name == "proxmox__get_resources":
                            observed_resources = NodeResources.model_validate(data)
                        result = {"ok": True, "data": data}
                        successful_tools.add(call.function.name)
                    except ValidationError as error:
                        result = {"ok": False, "error": "Invalid tool arguments or result schema.", "fields": [
                            {"loc": list(item["loc"]), "type": item["type"]}
                            for item in error.errors(include_input=False, include_context=False)
                        ]}
                    except RegistryError:
                        result = {"ok": False, "error": "Tool unavailable or execution failed."}
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": json.dumps(result, allow_nan=False)})
        raise PlannerError("Planner conversation limit reached before a final answer.")
