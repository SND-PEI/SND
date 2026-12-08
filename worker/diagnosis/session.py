"""A fresh deployment-bound registry shared by the model loop and operator CLI."""
import asyncio
import os
from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from .health import observed_health
from .plugins import create_registry, InMemoryPluginRepository, RegistryError


# Local installed-plugin metadata only. Handlers always use production SSH tools.
def default_repository():
    records = [
        PluginMetadata(plugin_id=name, name=name, description=description, version='1.0.0', enabled=True)
        for name, description in [('checks', 'Deployment VM checks'), ('logs', 'Deployment component logs'),
                                  ('ping', 'Measured same-DNN UE ICMP'), ('iperf', 'Bounded same-DNN UE TCP/UDP')]]
    if os.getenv('DIAGNOSIS_RAG_ENABLED', '').lower() == 'true':
        records.append(PluginMetadata(plugin_id='rag', name='Knowledge', description='Technical references', version='1.0.0', enabled=True))
    return InMemoryPluginRepository(records)


class DiagnosisSession:
    def __init__(self, request, repository=None, *, allow_active_probes=False, on_evidence=None):
        self.on_evidence = on_evidence
        self.request = DiagnosisRequest.model_validate_json(request.model_dump_json())
        self.registry = create_registry(default_repository() if repository is None else repository,
                                        self.request, allow_active_probes=allow_active_probes)
        self.missing_initial = set()
        self.pending_probes = set()
        self.descriptors = {}
        self.initial_knowledge = None
        self.knowledge_sources = {}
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
        for name in ['checks__get_checks'] + (['ping__run'] if self.request.include_peer_checks else []):
            if name in self.descriptors:
                await self.execute(name, {})
            else:
                self.missing_initial.add(name)

    async def retrieve_initial_knowledge(self):
        if 'rag__search' not in self.descriptors:
            return None
        symptoms=[]
        for item in self.evidence:
            if item.tool == 'get_checks' and isinstance(item.output, dict):
                for check in item.output.get('checks', []):
                    if isinstance(check, dict) and check.get('passed') is False:
                        name=check.get('name')
                        if isinstance(name, str):
                            symptoms.append(name[:80])
        if not symptoms:
            return None
        query='SND diagnostic observations: ' + ', '.join(dict.fromkeys(symptoms))
        try:
            self.initial_knowledge=await self.execute('rag__search', {'query':query[:512], 'top_k':3})
        except RegistryError:
            self.initial_knowledge={'error':'knowledge_search_unavailable'}
        return self.initial_knowledge

    async def execute(self, name, arguments):
        async with self._execution_lock:
            return await self._execute(name, arguments)

    async def _execute(self, name, arguments):
        active = self.descriptors.get(name, {}).get('effect') == 'active_probe'
        if active:
            self.pending_probes.add(name)
        try:
            result = await self.registry.execute(name, arguments)
        except asyncio.CancelledError:
            # A cancelled SSH thread can still finish; never certify an in-flight probe.
            raise
        except RegistryError:
            # Execution did not produce evidence for this selected active probe.
            # Keep it unresolved until an authorized retry completes.
            raise
        except Exception:
            if active:
                self.pending_probes.discard(name)
            raise
        if name == 'rag__search' and isinstance(result, dict):
            from shared.models.diagnosis import KnowledgeReference
            for section in result.get('sections', []):
                try:
                    source=KnowledgeReference(id=section['id'],source=section['source'],content=section['content'])
                    self.knowledge_sources.setdefault(source.id,source)
                except (ValueError, KeyError, TypeError):
                    continue
        if active:
            self.pending_probes.discard(name)
        if self.on_evidence is not None:
            await self.on_evidence(self.evidence)
        return {**result, 'observed_health': self.health,
                'scope': 'executed checks and selected probes only; no performance acceptance thresholds'}
