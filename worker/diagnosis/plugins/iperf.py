"""iperf3 is an explicitly authorized active probe, never a repair tool."""
from worker.plugins import PluginTool
from worker.diagnosis.iperf import IperfQuery
from .builtin import NoArguments
from shared.iperf_limits import limits


class IperfPlugin:
    plugin_id = 'iperf'
    version = '1.0.0'

    def __init__(self, metadata, collector):
        NoArguments.model_validate(metadata.config)
        self._collector = collector

    def get_tools(self):
        return [PluginTool('run', 'Measure one directed same-DNN UE pair with bounded TCP/UDP iperf3. '
                          'Bitrate is bps PER STREAM; aggregate load is bitrate * streams. '
                          'Reverse sends from destination to source. Choose load/duration from deployment context, '
                          'explicit user goals and earlier results; no network-type profiles or QoS assumptions. '
                          'Reports sent/received bitrate, TCP retransmissions, UDP jitter/loss; pass means completed. '
                          f'Operator safety limits (not diagnostic thresholds): {limits()}; one concurrent test per VM.',
                          IperfQuery, self.run, False, 'active_probe', self.preflight)]

    def preflight(self, query):
        from worker.diagnosis.iperf import authorize
        authorize(self._collector._request, query)
        if not self._collector.remaining_calls:
            raise ValueError("evidence call budget exhausted")

    def run(self, query):
        item = self._collector.iperf(query)
        return {'evidence': [item.model_dump(mode='json')], 'remaining_calls': self._collector.remaining_calls}
