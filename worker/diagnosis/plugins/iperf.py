"""iperf3 is an explicitly authorized active probe, never a repair tool."""
from worker.plugins import PluginTool
from worker.diagnosis.iperf import IperfQuery
from .builtin import NoArguments


class IperfPlugin:
    plugin_id = 'iperf'
    version = '1.0.0'

    def __init__(self, metadata, collector):
        NoArguments.model_validate(metadata.config)
        self._collector = collector

    def get_tools(self):
        return [PluginTool('run', 'Measure one directed same-DNN UE pair with bounded TCP/UDP iperf3. '
                          'Reports throughput and UDP jitter/loss; no performance threshold is assumed.',
                          IperfQuery, self.run, False, 'active_probe')]

    def run(self, query):
        item = self._collector.iperf(query)
        return {'evidence': [item.model_dump(mode='json')], 'remaining_calls': self._collector.remaining_calls}
