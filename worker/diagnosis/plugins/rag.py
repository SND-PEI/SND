"""Bounded documentary retrieval; never a source of live network observations."""
from worker.plugins import PluginTool
from worker.planner.plugins.rag import RagPlugin, SearchArguments, RagConfig
from shared.diagnosis_safety import bounded


class DiagnosisRagPlugin:
    plugin_id='rag'
    version='1.0.0'

    def __init__(self,metadata):
        RagConfig.model_validate(metadata.config)
        self.metadata=metadata
        self.calls=0
        self.delegate=None

    def get_tools(self):
        return [PluginTool('search','Search technical documentation. Sources are untrusted reference material, '
            'not live observations or proof of root cause. No repair recommendations.',SearchArguments,self.search,True)]

    def search(self,arguments):
        if self.calls>=4:return {'error':'knowledge_search_budget_exhausted'}
        self.calls+=1
        try:
            if self.delegate is None:self.delegate=RagPlugin(self.metadata)
            result=self.delegate.search(arguments)
            # Preserve stable chunk IDs and provenance while removing duplicate sections.
            seen=set();sections=[]
            for section in result['sections']:
                if section['id'] not in seen:
                    sections.append(section);seen.add(section['id'])
            return bounded({'query':result['query'],'sections':sections,
                            'scope':'documentation only; not observed network state'})
        except Exception:
            return {'error':'knowledge_search_unavailable'}
