# Diagnosis: testes manuais

## Estado de validação

Testes automatizados usam respostas LLM/embeddings e SSH controlados. Não existe
aceitação end-to-end com Skynet e VMs reais. A indisponibilidade do Skynet não
bloqueia desenvolvimento. Não mudar de fornecedor nem usar fallback automático.

## Preparação

Na raiz: source backend/.venv/bin/activate. Configurar SND_SSH_KEY para SSH;
SKYNET_API_KEY e PLANNER_MODEL para o modelo; DIAGNOSIS_MODEL é um override.
RAG exige DIAGNOSIS_RAG_ENABLED=true, IT_EMBEDDING_MODEL, IT_EMBEDDING_URL e
IT_EMBEDDING_API_KEY (ou SKYNET_API_KEY), e índice RAG_INDEX_PATH preparado.
Fila/API exigem DATABASE_URL migrada. Não guardar credenciais em Git.

## Escolher o deployment

Usar DiagnosisRequest real em /private/request.json: deployment_id, job_id,
spec_id, spec_version, NetworkSpec exata e failure.vms do resultado do deployment.
Não reutilizar IPs de fixtures. Pela API, escolher o UUID do deployment owned;
POST /deployments/{id}/diagnoses exige inventário previamente registado pelo
provisionador. O cliente HTTP não pode fornecer IPs/VMIDs ou comandos.

## Comandos

```bash
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json --checks-only --ue-peers
python -m worker.diagnosis --request /private/request.json --checks-only --tests /private/tests.json
python -m worker.diagnosis --request /private/request.json
PYTHONPATH=.:backend python -m worker.diagnosis.queue --once
```

--tests é uma lista JSON de {tool,arguments}, limitada a ping__run e iperf__run.
Para testar individualmente todos os plugins, carregar o pedido e criar
DiagnosisSession(request, allow_active_probes=True); executar
await session.registry.load(), depois await session.registry.execute(name,args).

| Ferramenta | Argumentos |
| --- | --- |
| checks__get_checks | {} |
| logs__read_logs | {"source":"amf","limit":20} |
| ping__run | {} para anel, ou dnn/source_imsi/destination_imsi reais |
| iperf__run | dnn/source_imsi/destination_imsi reais, protocol tcp ou udp, duration 3, bitrate 1000000 |
| rag__search | {"query":"UE sem sessão PDU","top_k":3} |

## RAG e inspeção dos prompts

```bash
python -m worker.rag.index
python -m pytest -q tests/test_rag.py tests/test_rag_plugin.py
python -m pytest -q tests/diagnosis/test_rag_agent_flow.py tests/diagnosis/test_agent.py
```

Indexação/pesquisa com embeddings configurados contactam o serviço real; não as
executar para alegar validação enquanto estiver indisponível. Depois de alterar
documentos, reconstruir o índice explicitamente. Inspecionar sections: id, source,
content e score. Similaridade não é confiança causal. Os testes simulados verificam
initial_knowledge no contexto e referências existentes no resultado. O prompt
estático está em worker/diagnosis/agent.py (_prompt); o contexto dinâmico é criado
em run. Não existe opção CLI de trace: para inspeção manual usar cliente injetado
CompletionClient que capture mensagens localmente, com redaction e sem publicar
segredos. O resultado distingue knowledge_sources de evidence.

## Cenários e resultados esperados

Operador prepara/restaura falhas num laboratório dedicado; Diagnosis não as injeta
nem propõe reparações. Rede operacional: checks positivos e cobertura explícita;
iperf mede sem certificar qualidade. Serviço parado: falha medida, causa pode
continuar desconhecida. UE sem sessão: testes afetados indisponíveis/parciais, sem
RTT/débito inventados. ICMP bloqueado: falha de ping não prova falha de toda a rede.
iperf ausente: unavailable, não débito zero. SSH indisponível: erro de observação,
não prova de falha 5G. RAG vazio/indisponível: nenhuma fonte inventada; diagnóstico
baseado nas evidências. LLM inválido/indisponível: resultado limitado/inconclusivo.

Validar cancelamento: POST /diagnoses/{id}/cancel, consultar GET /diagnoses/{id};
resultado cancelado não deve ser sobrescrito. Progresso/resultados também estão em
GET /deployments/{id}/diagnoses e GET /jobs/{job_id}. Confirmar ownership com outro
utilizador. Recuperação e testes de concorrência exigem base PostgreSQL descartável.

## Aceitação real posterior

```bash
python -m worker.diagnosis.validate_live --request /private/request.json --model --case healthy --output .diagnosis-lab/healthy.json
```

Repetir em uma e três VMs e nos cenários de docs/diagnosis-live-validation.md.
Rever frases curtas, factos/hipóteses, referências existentes, unidades, cobertura,
ausência de resultados inventados e ausência de propostas de reparação. Relatórios
reais e revisão humana são necessários para fechar a aceitação; testes com mocks
não a substituem.
