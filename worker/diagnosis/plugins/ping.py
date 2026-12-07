"""Active ping adapter: model chooses bounded UE identities, never target IPs."""
from shared.models.plugin import PluginMetadata
from worker.plugins import PluginTool
from worker.diagnosis.evidence import EvidenceCollector
from worker.diagnosis.ping import PingQuery
from .builtin import NoArguments


class PingPlugin:
    plugin_id = 'ping'
    version = '1.0.0'

    def __init__(self, metadata: PluginMetadata, collector: EvidenceCollector):
        NoArguments.model_validate(metadata.config)
        self._collector = collector

    def get_tools(self) -> list[PluginTool]:
        return [PluginTool('run', 'Measure same-DNN UE ICMP reachability, loss and RTT. '
                          'Select a directed UE pair or a bounded ring sample; no cross-DNN probes.',
                          PingQuery, self.run, False, 'active_probe')]

    def run(self, query: PingQuery) -> dict:
        item = self._collector.ping(query)
        return {'evidence': [item.model_dump(mode='json')], 'remaining_calls': self._collector.remaining_calls}
