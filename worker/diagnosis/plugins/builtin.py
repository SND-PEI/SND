"""Local adapters of the existing real SSH collectors; no metadata-supplied code."""
from shared.models.network_spec import ContractModel
from shared.models.plugin import PluginMetadata
from worker.plugins import PluginTool
from worker.diagnosis.evidence import EvidenceCollector, LogQuery, CORE_SOURCES


class NoArguments(ContractModel):
    pass


class ChecksPlugin:
    plugin_id = 'checks'
    version = '1.0.0'

    def __init__(self, metadata: PluginMetadata, collector: EvidenceCollector):
        NoArguments.model_validate(metadata.config)
        self._collector = collector

    def get_tools(self) -> list[PluginTool]:
        return [PluginTool(
            name='get_checks',
            description='Refresh deployment-owned VM checks, including active ICMP; return actual evidence.',
            input_model=NoArguments, handler=self.get_checks, read_only=True, effect='observation',
        )]

    def get_checks(self, arguments: NoArguments) -> dict:
        return {'evidence': [item.model_dump(mode='json') for item in self._collector.checks()],
                'remaining_calls': self._collector.remaining_calls}


class LogsPlugin:
    plugin_id = 'logs'
    version = '1.0.0'

    def __init__(self, metadata: PluginMetadata, collector: EvidenceCollector):
        NoArguments.model_validate(metadata.config)
        self._collector = collector

    def get_tools(self) -> list[PluginTool]:
        return [PluginTool(
            name='read_logs', description=(
                'Read bounded logs since deploy or a number of minutes. Valid sources: '
                + ', '.join(sorted(CORE_SOURCES | {'gnb'} | {
                    f'ue:{group.id}' for group in self._collector._request.spec.ue_groups}))),
            input_model=LogQuery, handler=self.read_logs, read_only=True, effect='observation',
        )]

    def read_logs(self, arguments: LogQuery) -> dict:
        return {'evidence': [self._collector.logs(arguments).model_dump(mode='json')],
                'remaining_calls': self._collector.remaining_calls}
