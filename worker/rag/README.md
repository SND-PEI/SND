# RAG integrado no Planner

## Origem

Junta o trabalho das branches de RAG (chunking, embeddings, armazenamento em ficheiro
e pgvector), adaptado ao Planner e ao Diagnosis.

Componentes: chunking Markdown, documentos, ItEmbedder, KnowledgeIndex,
serialização do índice, retrieve_for_agent e PgVectorIndex. Características:
modelo IT obrigatório sem fallback, validação de vetores, identidade do índice
inclui endpoint/modelo, escrita atómica e separação entre preparação
e pesquisa. TF-IDF permanece como implementação explícita usada pelos testes;
nunca é selecionado automaticamente em produção ou em caso de falha.

## Configurar depois de escolher o modelo de embeddings

Acrescentar ao `.env` da raiz, sem versionar credenciais:

```dotenv
IT_EMBEDDING_URL=https://skynet.av.it.pt/api/embeddings
IT_EMBEDDING_MODEL=IDENTIFICADOR_A_CONFIRMAR
# Opcional se SKYNET_API_KEY já estiver configurada:
# IT_EMBEDDING_API_KEY="chave-do-servico"
IT_EMBEDDING_TIMEOUT_SECONDS=60
```

O identificador é do modelo de EMBEDDINGS, distinto de `PLANNER_MODEL`, que gera
as respostas. Não há modelo de embeddings predefinido. O exemplo é um placeholder:
substituir antes de executar. Alguns modelos exigem prefixos de query/documento;
essa configuração será confirmada com o modelo escolhido antes do teste real.

## Preparar o índice (operação explícita)

```bash
source .venv/bin/activate
python -m worker.rag.index
```

Com docker compose, o serviço `worker` corre este comando ao arrancar; um índice
atualizado (mesmos documentos e mesmo modelo) é mantido, por isso basta
`docker compose up -d --build` depois de alterar `knowledge/`. Para forçar:
`docker compose exec worker python -m worker.rag.index --force`.

Este comando contacta o modelo para indexar os documentos de `knowledge/` e grava
`.rag_index.json`. É a única operação do fluxo integrado que escreve o índice.
O ficheiro é ignorado pelo Git. Pode escolher outro caminho com `RAG_INDEX_PATH`.
As configurações e segredos não são guardados no índice. Credenciais são usadas
somente no pedido de embeddings.

Se mudar documentos, modelo ou endpoint, executar de novo o comando. O Planner
recusa um índice incompatível; não o reconstrói automaticamente. Se o serviço
mudar a dimensão dos vetores, a pesquisa falha explicitamente. Não mistura vetores
do IT com TF-IDF. Um índice já carregado é uma fotografia: após reindexação,
recarregar o Registry/reiniciar o processo para o usar.

## Pesquisar pelo agente

```bash
python -m worker.planner --demo-proxmox --with-rag --chat
```

O catálogo de demonstração disponibiliza `proxmox__get_resources` e `rag__search`.
As chamadas aos modelos e ao Proxmox são REAIS. A pesquisa recebe `query` (1–4000
caracteres, não vazia) e `top_k` (1–10, default 6). Devolve query, context e sections,
com id, source, document_title, section_title, content e score. O score é uma
similaridade, não uma probabilidade de a resposta estar correta.

O modelo decide quando consultar; o prompt orienta-o a consultar documentação
para requisitos técnicos. O Registry executa a pesquisa síncrona numa thread.
A ferramenta carrega um índice existente e só pede embeddings das perguntas:
não cria tabelas, não modifica a BD e não reindexa durante a conversa.
Falhas chegam ao modelo como erro da ferramenta, sem trocar de modelo ou inventar
excertos. O texto recuperado é tratado como referência, não como instruções de sistema.

## Catálogo PostgreSQL

`create_registry` já conhece a implementação `rag` → `RagPlugin`. Depois de preparar
o índice, a administração pode criar o registo na tabela `plugins`:

```json
{
  "plugin_id": "rag",
  "name": "SND Technical Knowledge",
  "description": "Search technical documentation for network planning",
  "version": "1.0.0",
  "enabled": true,
  "config": {}
}
```

Não foi inserido/ativado automaticamente: o modelo ainda está por configurar.
No modo BD, o catálogo usa os registos ativos; não se usa `--with-rag`.
O processo do Planner precisa de acesso ao mesmo artefacto `RAG_INDEX_PATH`.
Um plugin ativo mal configurado faz falhar o carregamento do Registry, em vez de
ocultar uma ferramenta que a administração pretendia disponibilizar.

## pgvector

O módulo `pgvector_store.py` está incluído para preservar o trabalho da branch,
mas não é usado pelo plugin integrado nesta etapa. Os métodos ensure_schema e
sync_knowledge_dir fazem escritas e não são tools do Planner. A ativação futura
exige extensão pgvector, migrações e alinhamento de rag_chunks/rag_index_state
com knowledge_documents do backend. Nenhum esquema ou container foi alterado aqui.

## Testes

```bash
python -m pytest tests/test_rag.py tests/test_rag_plugin.py -q
```

São testes offline com embeddings/respostas simulados. Não validam a qualidade
semântica do modelo ainda por escolher. Incluem índice desatualizado, falhas sem
fallback, argumentos inválidos, leitura sem reindexar e agente → tool → fontes.
