"""One serialized plugin session per authorized deployment/diagnosis attempt."""
import asyncio

from shared.interfaces.plugin_repository import PluginRepository
from shared.models.diagnosis import DiagnosisRequest, DiagnosisEvidence
from worker.plugins import PluginRegistry, RegistryError
from worker.diagnosis.evidence import EvidenceCollector
from .builtin import ChecksPlugin, LogsPlugin
from .iperf import IperfPlugin
from .rag import DiagnosisRagPlugin


class DiagnosisPluginRegistry(PluginRegistry):
    def __init__(self, repository: PluginRepository, request: DiagnosisRequest, *, allow_active_probes: bool = False, allow_rag: bool = False):
        if type(allow_active_probes) is not bool:
            raise ValueError('allow_active_probes must be an explicit boolean')
        self._collector = EvidenceCollector(request)
        self._lock = asyncio.Lock()
        self._closed = False
        effects = frozenset({'observation', 'active_probe'} if allow_active_probes else {'observation'})
        super().__init__(repository, {
            'checks': lambda metadata: ChecksPlugin(metadata, self._collector),
            'logs': lambda metadata: LogsPlugin(metadata, self._collector),
            'rag': lambda metadata: DiagnosisRagPlugin(metadata, authorized=allow_rag),
            'iperf': lambda metadata: IperfPlugin(metadata, self._collector),
        }, agent='diagnosis', allowed_effects=effects)

    @property
    def evidence(self) -> list[DiagnosisEvidence]:
        return self._collector.evidence

    @property
    def remaining_calls(self) -> int:
        return self._collector.remaining_calls

    async def load(self) -> None:
        async with self._lock:
            if self._closed:
                raise RegistryError('Cancelled diagnosis session cannot be reused.')
            await super().load()

    async def execute(self, name: str, arguments: dict, *, on_started=None) -> object:
        # Serializing also protects the shared collector budget when tools are
        # requested concurrently, and prevents reload from racing with execution.
        async with self._lock:
            try:
                return await super().execute(name, arguments, on_started=on_started)
            except asyncio.CancelledError:
                # asyncio cannot stop an in-flight SSH worker thread. Retire this
                # session so a new call cannot race against that collector.
                self._closed = True
                raise

    def _require_loaded(self) -> None:
        if self._closed:
            raise RegistryError('Cancelled diagnosis session cannot be reused.')
        super()._require_loaded()


def create_registry(repository: PluginRepository, request: DiagnosisRequest, *,
                    allow_active_probes: bool = False, allow_rag: bool = False) -> DiagnosisPluginRegistry:
    """No I/O on construction; loading validates metadata, execution uses real tools.

    The operator/backend must first authorize request targets. Database metadata
    selects only local installed implementations; config cannot replace hosts.
    """
    return DiagnosisPluginRegistry(repository, request, allow_active_probes=allow_active_probes, allow_rag=allow_rag)
