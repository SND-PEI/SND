"""A fresh deployment-bound registry shared by the model loop and operator CLI."""
import asyncio
import json
from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from .health import observed_health
from .plugins import create_registry, InMemoryPluginRepository


# Local installed-plugin metadata only. Handlers always use production SSH tools.
def default_repository(*, allow_rag=False):
    return InMemoryPluginRepository([
        PluginMetadata(plugin_id=name, agent='diagnosis', name=name, description=description, version='1.0.0', enabled=True)
        for name, description in [('checks', 'Deployment VM checks'), ('logs', 'Deployment component logs'),
                                  ('iperf', 'Bounded same-DNN UE TCP/UDP')] +
                                 ([('rag', 'Technical references')] if allow_rag else [])])


class DiagnosisSession:
    def __init__(self, request, repository=None, *, allow_active_probes=False, on_evidence=None, allow_rag=False):
        self.on_evidence = on_evidence
        self.request = DiagnosisRequest.model_validate_json(request.model_dump_json())
        self.registry = create_registry(default_repository(allow_rag=allow_rag) if repository is None else repository,
                                        self.request, allow_active_probes=allow_active_probes, allow_rag=allow_rag)
        self.knowledge_sources = {}
        self.knowledge_unavailable = False
        self.missing_initial = set()
        self.pending_probes = set()
        self.descriptors = {}
        self._execution_lock = asyncio.Lock()

    @property
    def evidence(self):
        return self.registry.evidence

    @property
    def health(self):
        value = observed_health(self.request, self.evidence)
        return 'unknown' if value == 'healthy' and (self.missing_initial or self.pending_probes) else value

    @property
    def tools(self):
        return [{'type': 'function', 'function': {'name': item['name'], 'description': item['description'],
                'parameters': item['input_schema']}} for item in self.descriptors.values()]

    async def start(self):
        await self.registry.load()
        self.descriptors = {item['name']: item for item in self.registry.list_tools()}
        for name in ['checks__get_checks']:
            if name in self.descriptors:
                await self.execute(name, {})
            else:
                self.missing_initial.add(name)

    async def execute(self, name, arguments):
        async with self._execution_lock:
            return await self._execute(name, arguments)

    async def _execute(self, name, arguments):
        active = self.descriptors.get(name, {}).get('effect') == 'active_probe'
        key = None

        def started(validated):
            nonlocal key
            if active:
                # Include defaults, direction, protocol and targets in the retry scope.
                key = (name, json.dumps(validated, sort_keys=True, separators=(',', ':')))
                self.pending_probes.add(key)

        # Registry calls started only after schema validation and local preflight.
        # Rejections leave previous observations AND previous pending attempts intact.
        # Cancellation/handler/serialization failures keep admitted probes pending.
        result = await self.registry.execute(name, arguments, on_started=started)
        if key is not None:
            # A returned payload alone is not evidence that the probe completed.
            ids = {e['id'] for e in result.get('evidence', []) if isinstance(e, dict) and 'id' in e}
            completed = any(e.id in ids and e.result and e.result.status in ('pass', 'fail')
                            for e in self.evidence)
            if completed:
                self.pending_probes.discard(key)

        if name == 'rag__search' and isinstance(result, dict):
            from shared.models.diagnosis import KnowledgeReference
            self.knowledge_unavailable |= 'error' in result
            for section in result.get('sections', []):
                try:
                    source = KnowledgeReference(id=section['id'], source=section['source'], content=section['content'])
                    self.knowledge_sources.setdefault(source.id, source)
                except (ValueError, KeyError, TypeError):
                    continue
        if self.on_evidence is not None:
            await self.on_evidence(self.evidence)
        return {**result, 'observed_health': self.health,
                'scope': 'executed checks and selected probes only; no performance acceptance thresholds'}
