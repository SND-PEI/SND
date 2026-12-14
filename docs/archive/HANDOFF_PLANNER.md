> **Archived (2026-12-01 work log).** Kept for history; branches, commits and pending items below are outdated. Current Planner documentation: [worker/planner/README.md](../../worker/planner/README.md).

# SND — contexto para continuar o Planner

Atualizado em 2026-11-21. Repositório: `/home/kiko/Desktop/SND`, GitHub `SND-PEI/SND`.
Utilizador prefere explicações simples em português, implementação incremental e revisão do código.
Não fazer commits/push/PR sem pedido explícito. Não revelar credenciais nem ler `.env` para output.

## Atualização: autonomia do Planner autorizada pelo utilizador

O utilizador quer poder pedir apenas "rede 5G com 10 UEs": o agente escolhe os restantes
parâmetros e explicita-os em assumptions. Valores explicitamente fornecidos são preservados;
correções explícitas recentes prevalecem no histórico. Não repetir perguntas respondidas.
Prompt alterado: dados omissos não implicam clarification; defaults de laboratório são
propostas (PLMN001/01, TAC1, um gNB, eMBB SST1 sem SD, internet/NAT, subnet candidata
192.168.100.0/24, um UE se nem a quantidade vier especificada). VMs dimensionadas pelo agente.
Clarification apenas para conflitos/invalidade/ambiguidade sem solução pelas regras;
ferramentas falhadas continuam blocked. Não inventar observações de recursos.
Alteração autorizada para código/testes locais; sem novas chamadas reais às APIs.
A política não constitui validação semântica determinística dos requisitos textuais.

## Atualização mais recente: geração de NetworkSpec

Substitui as referências antigas abaixo a agente apenas textual.
- results.py define PlanProposal/ClarificationRequest/PlanningBlocked (status discriminado).
- Proposal contém NetworkSpec real v2; sem duplicar/reduzir validadores do contrato.
- agent.plan(request, history=...) devolve resultado tipado; agent.run continua texto.
- CLI --plan ativa JSON estruturado, combinado com --chat/--with-rag/modo BD.
- JSON Schema enviado nas instruções; validação local, sem pressupor response_format no Skynet.
- Proposta exige consulta Proxmox bem-sucedida nesta execução e RAG se disponível.
- JSON/referências inválidos geram feedback ao modelo; máximo 2 correções, dentro
  dos limites 8 chamadas ao modelo / 12 tools. Esgotamento é erro, não plano parcial.
- Esclarecimento/blocked não exigem consulta prévia; não geram NetworkSpec inventado.
- PlannerConversation aceita planning=True, guarda JSON validado em Message.text.
  Não cria registos network_specs/network_spec_versions nem aprovação/deployment.
- Testes novos tests/test_planner_plans.py: 4 cenários, erros e correções, limites,
  consultas obrigatórias, histórico e CLI. Todas as chamadas externas simuladas.
- Pedido atual autorizou implementação/testes locais; NÃO foram feitas novas chamadas
  reais ao Skynet/Proxmox. Pedir aprovação antes de novos envios/alterações, conforme
  preferência explícita do utilizador. Sem commits/push automáticos.

## Atualização mais recente: RAG integrado (modelo ainda por fornecer)

Esta secção substitui as referências antigas abaixo a RAG não integrado.
- Copiados seletivamente worker/rag e tests/test_rag.py de origin/feature/rag-pgvector@5d8db52.
- Removido fallback automático: ItEmbedder falha se o serviço falhar; modelo explícito obrigatório.
- Plugin rag v1.0.0, tool rag__search(query, top_k), já na allowlist create_registry.
- runtime.py carrega índice local validado sem escritas; index.py constrói explicitamente.
- ItEmbedder/KnowledgeIndex/store/retrieve_for_agent do colega reutilizados.
- Modelo/endpoint/documentos fazem parte da identidade do índice; incompatibilidade exige rebuild.
- Credenciais: IT_EMBEDDING_API_KEY ou SKYNET_API_KEY; endpoint default /api/embeddings.
- Modelo IT_EMBEDDING_MODEL ainda por indicar pelo utilizador; nenhum pedido real foi feito.
- Depois: python -m worker.rag.index; python -m worker.planner --demo-proxmox --with-rag --chat.
- Modelo específico pode exigir prefixos de embedding; confirmar quando o utilizador escolher.
- Modo BD precisa registo rag ativo/config {}; ainda NÃO criado para não quebrar Registry sem índice.
- pgvector_store incluído mas não ativado. Sem migrações/alterações Docker/BD nesta etapa.
- TF-IDF conservado apenas para utilização explícita em testes, não fallback.
- Ver worker/rag/README.md; testes tests/test_rag.py e tests/test_rag_plugin.py.
- Trabalho continua na feature/planner sem commit/push.

## Atualização: histórico de conversas implementado

Esta secção substitui as referências abaixo a ausência de histórico/persistência.
- PlannerAgent.run agora aceita history, tipado como HistoryMessage (user/assistant).
- Novo serviço worker/planner/conversation.py coordena carregar → agente → guardar turno.
- Novo SQLAlchemyConversationRepository usa as tabelas Conversation/Message existentes,
  filtra por proprietário, bloqueia com FOR UPDATE NOWAIT, ordena mensagens explicitamente.
- Sem migrações nem alterações aos modelos ORM do Samuel.
- CLI: --chat para conversa interativa; --demo-proxmox --chat funciona sem BD e mantém
  apenas memória da sessão. --user-id UUID persiste; --conversation-id UUID retoma.
- ID de utilizador deve existir. Opção CLI administrativa; não substitui autenticação.
- Guardam-se perguntas/respostas concluídas, sem reasoning/tools. Contexto enviado limitado
  às últimas 40 mensagens e 64k caracteres. Tudo anterior fica na BD.
- Falha faz rollback do turno e de conversa recém-criada. A transação fica aberta durante
  chamada ao modelo, para serializar a conversa; CLI informa erro se estiver ocupada.
- Ainda sem integração dos endpoints/frontend; acesso à BD continua limitado à rede Docker.
- Testes adicionais: tests/test_planner_history.py e backend/tests/test_conversation_repository.py.
- Ver worker/planner/README.md para comandos e limites. Trabalho continua sem commit.

## Estado Git e trabalho local

Branch atual: `feature/planner`. Contém merge de `dev` no commit `210d92b`.
O remoto `origin/dev` avançou posteriormente para `14cc694`; apenas foi feito fetch,
não novo merge nesta fase. Verificar estado atual antes de mudar branches.
Há muito código ainda SEM COMMIT: cliente Proxmox, Registry, plugin, agente, testes,
documentação e alteração a requirements.txt para python-dotenv. Não descartar nem substituir.

O Registry original foi criado na branch `feature/plugin-registry`. Os ficheiros
foram trazidos seletivamente para `feature/planner` e adaptados à interface de BD
já integrada. A branch antiga não contém essas adaptações; não fazer merge cego
que substitua `shared/models/plugin.py` pelo antigo `PluginRecord`.

PR Docker #47: corrigido e enviado, commit `068d3eb`, branch `feature/docker`:
Python 3.12, alteração ao README raiz removida, dev integrada para usar dependências
SQLAlchemy/psycopg/Alembic do PR #46. PR #46 já integrado. Não foi feito novo push
ou commit do trabalho Planner.

## Infraestrutura e cliente Proxmox

- URL: https://flux-node1.av.it.pt:8006; node flux-node5; storage performance.
- Pool MVP pei-smart-networks; template Ubuntu 24.04 sem GUI.
- Autenticação conforme PROXMOX_AUTH_METHOD: `token` envia o header PVEAPIToken; `password`
  usa POST /api2/json/access/ticket e PVEAuthCookie. Nenhuma criação/alteração de VMs.
- GET /api2/json/nodes/flux-node5/status e GET /api2/json/nodes/flux-node5/storage,
  filtrando o storage configurado. Duas leituras por consulta (mais uma autenticação no modo password).
- `infrastructure/proxmox/client.py` (settings partilhadas em `shared/config/proxmox.py`): ProxmoxSettings, NodeResources,
  StorageResources, get_node_resources, erros sanitizados; httpx assíncrono.
- CPU: contagem lógica e percentagem observada; RAM MiB; storage GiB; timestamp UTC.
- Storage performance é partilhado. HD space do Summary do node é rootfs, não performance.
- Valores observados não incluem reservas do Resource Manager nem garantem scheduling.
- TLS verifica por defeito (PROXMOX_VERIFY_TLS, ou PROXMOX_CA_FILE para uma CA própria).
  Desativar a verificação é uma decisão local do laboratório; continua a ser HTTPS. Não aplicar isso ao Skynet.
- Configuração partilhada `PROXMOX_*` (ver `.env.example`): HOST, NODE, POOL, STORAGE, BRIDGE,
  TEMPLATE_ID, VERIFY_TLS, CA_FILE, TIMEOUT, AUTH_METHOD e USERNAME/PASSWORD ou
  TOKEN_NAME/TOKEN_VALUE. As antigas variáveis PVE_* já não são usadas.
  Nunca imprimir conteúdos/credenciais.

## Registry e persistência

Reutiliza sem alterar os modelos/interfaces do Samuel:
- shared.models.plugin.PluginMetadata (inclui config, enabled, version).
- shared.interfaces.plugin_repository.PluginRepository: async get_plugin,
  list_enabled e set_enabled.
- backend/app/repositories/plugin_repository.py: SQLAlchemyPluginRepository.

worker/planner/plugins/:
- contracts.py: Plugin, PluginTool, reexport da interface partilhada.
- registry.py: await load(), list_tools(), await execute(name, arguments).
- repository.py: implementação em memória do mesmo contrato assíncrono.
- proxmox.py: ProxmoxPlugin, plugin_id proxmox, version 1.0.0,
  tool proxmox__get_resources sem argumentos; devolve model_dump(mode='json').
- bootstrap.py: create_registry(repository), allowlist explícita proxmox → classe.

Factories recebem PluginMetadata. Apenas tools read_only=True são expostas,
argumentos Pydantic estritos, JSON validado, erros internos não expostos.
Async handlers são aguardados; sync handlers usam asyncio.to_thread.
O catálogo é snapshot: recarregar antes de novo ciclo após alterações administrativas.
read_only é um contrato de código revisto, não uma sandbox para código arbitrário.

Config Proxmox aceita node/storage opcionais; restantes settings/segredos vêm do ambiente.
Mesmo com override node da BD, PROXMOX_NODE continua necessário nas settings partilhadas.

## Plugin efetivamente registado e teste real com BD

Na BD PostgreSQL local Docker foi confirmado que plugins estava vazia. Inseriu-se
com ORM/PostgreSQL INSERT ON CONFLICT DO NOTHING e commit explícito:

```json
{"plugin_id":"proxmox","name":"Proxmox Resource Manager",
 "description":"Observed node and VM storage resources","version":"1.0.0",
 "enabled":true,"config":{"node":"flux-node5","storage":"performance"}}
```

Nenhuma credencial foi guardada no registo. As funções continuam no código.
Container DB snd-local-db-1; backend snd-local-backend-1; frontend snd-local-frontend-1.
DB sem porta publicada no host; redes snd-local_database (interna), snd-local_web.
Migração inicial 77f089a5af46 aplicada anteriormente. DATABASE_URL existe no backend
Docker, mas não estava definido no `.env` do host.

Teste REAL passou: SQLAlchemyPluginRepository → Registry → Qwen → tool → Proxmox → Qwen.
Output confirmou `Loaded from PostgreSQL: ['proxmox__get_resources']` e
`Tool executed successfully: proxmox__get_resources`.
Foi usado container temporário snd-local-backend com código local montado read-only,
ligado às duas redes. Credenciais passadas por stdin, nunca gravadas/impressas.
Script temporário local `/tmp/snd_verify_planner_db.py` contém apenas lógica, não segredos;
lê `.env` e obtém DATABASE_URL do backend. Não é parte da arquitetura definitiva.
Não se publicou 5432 nem se criou container permanente worker.

## Modelo universitário e agente

PDF fornecido: /home/kiko/Downloads/infra_llm.pdf.
API https://skynet.av.it.pt/api/chat/completions; Bearer API key.
GET /api/models lista modelos acessíveis. Chave criada em Settings → Account → API keys.
O nome qwen3.8-flash-next no PDF deu 400 Model not found.
Modelo adotado e testado: qwen3.8-27b. API compatível com formato chat completions;
NÃO usa OpenAI como serviço nem SDK. Não precisa de OpenAI API key.
Chamada manual comprovou finish_reason=tool_calls com proxmox__get_resources e arguments='{}'.
stream=false devolve resposta completa; modelo só pede ferramentas, nosso código executa.

worker/planner/:
- client.py: SkynetSettings.from_env, SkynetClient com httpx async, TLS ativo,
  timeout 180s/connect15, erros seguros, validação de respostas/truncamento.
- prompts.py: leitura apenas, regras MVP e observações não equivalem a reservas.
  Afinado para não deduzir estabilidade de uptime nem capacidade inferior sem dados.
- agent.py: PlannerAgent.run(request) retorna texto. Conversa nova por run.
  Schema das tools vem do Registry; pedidos executados sequencialmente; resultados
  enviados como role=tool/tool_call_id. Preserva assistant.tool_calls no histórico.
  Limites: 8 chamadas ao modelo, 12 pedidos de tools. Erros de argumentos/tool vão ao
  modelo; erros HTTP e respostas inválidas abortam. reasoning_content não é usado/exibido.
- __main__.py: carrega `.env` raiz override=False. Modo normal usa BD SQLAlchemy.
  --demo-proxmox usa catálogo em memória, MAS faz chamadas reais Skynet/Proxmox.
- README.md: funcionamento, comandos e limitações.

Ambiente local:
SKYNET_API_KEY, SKYNET_API_URL (default endpoint acima), PLANNER_MODEL=qwen3.8-27b,
SKYNET_TIMEOUT_SECONDS (default180), PROXMOX_* e DATABASE_URL para modo BD.
O utilizador já colocou chave Skynet no `.env`. Não pedir que cole chaves no chat.

Comando já executado com sucesso pelo utilizador:
```bash
source .venv/bin/activate
python -m worker.planner --demo-proxmox "Consulta os recursos atuais e explica os valores de CPU, RAM e armazenamento."
```
Modo normal: PYTHONPATH=backend:. python -m worker.planner "...", mas requer
DATABASE_URL acessível no ambiente de execução; hostname Docker db não resolve no host.
Organizar execução persistente do Planner na rede Docker é trabalho ainda por fazer.

A resposta em Markdown é texto livre do modelo, influenciado pelo pedido de explicação
e prompt; não é o JSON bruto do Proxmox. Pode acrescentar interpretações/arredondamentos
incorretos (no teste curto disse ~8000 GiB total; consultar dado bruto para valores exatos).
Não tratar o texto como contrato de dados. Sem geração/validação automática de NetworkSpec
nesta etapa. Sem persistência/continuidade de conversa ou integração frontend.

## Testes

Suite completa após criar agente: 403 passed, 10 skipped, 1 warning de TestClient.
Após ajuste final do prompt: 29 testes do agente passaram novamente.
Testes PostgreSQL existentes condicionais foram ignorados; teste real manual acima validou
BD → Registry → ferramentas. Todos os novos testes automatizados usam mocks.

Principais ficheiros: tests/test_proxmox.py, test_proxmox_plugin.py,
test_plugin_registry.py, test_planner_agent.py;
backend/tests/test_plugin_registry_repository.py (sessão SQLAlchemy simulada).
Comando: PYTHONPATH=backend:. .venv/bin/python -m pytest tests backend/tests -q.
Sandbox bloqueia por vezes asyncio.to_thread; execução fora da sandbox passou rapidamente.

## RAG — analisado, não integrado

Branches remotas lidas após fetch:
- feature/rag @53c6013: retrieve_for_agent(query, top_k=6, index).
- feature/rag-store @0f31420: cache em ficheiro e reindexação.
- feature/rag-pgvector @5d8db52: PgVectorIndex, embeddings IT, fallback TF-IDF.
Documentos: Open5GS, UERANSIM, regras NetworkSpec v2, troubleshooting.

Proposta futura: RagPlugin com rag__search(query, top_k), índice preparado previamente;
converter ScoredChunk/Chunk (dataclasses) em JSON com texto/fonte/score. Não recriar índice
por chamada; tools do Planner só pesquisam. Código RAG atual é síncrono.

Pendências pgvector: extensão não fornecida pela imagem postgres:17-alpine atual;
PgVectorIndex cria extensão/tabelas rag_chunks/rag_index_state e apaga/reinsere chunks.
Levar schema para migrações e indexação para tarefa administrativa, não tool do Planner.
Modelo Samuel KnowledgeDocument usa knowledge_documents e embedding JSONB: alinhar
relação com chunks antes de criar tabelas paralelas. Driver SQLAlchemy URL tem prefixo
postgresql+psycopg, que não é DSN direto psycopg.

DECISÃO DO UTILIZADOR: NÃO usar fallback TF-IDF; assumir modelo IT disponível,
devolver erro se falhar. Documentos e consultas devem usar MESMO modelo de embeddings.
Modelo embeddings é separado do Qwen gerador; confirmar escolha antes da integração.
Criar branch específica para integração RAG no Planner quando trabalho atual estiver salvo.

## Próximos passos a discutir

1. Rever e fazer commits do trabalho local apenas quando pedido.
2. Disponibilizar comando/serviço reprodutível para Planner com BD na rede Docker.
3. Implementar saída NetworkSpec estruturada, validação Pydantic e correção limitada;
   pedir esclarecimentos em vez de inventar valores obrigatórios.
4. Integrar RAG como tool sem fallback e com indexação fora do agente.
5. Continuar para conversa/persistência/API/frontend quando solicitado.
6. Deployer executa somente após aprovação no fluxo da aplicação; Planner só consulta.
