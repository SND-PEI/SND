# Planner — ciclo inicial de ferramentas

O Planner usa `qwen3.8-27b` no Skynet da universidade. O cliente usa `httpx`,
com HTTPS e validação de certificados, sem SDK OpenAI. Implementa consulta de recursos, pesquisa RAG opcional e, com `--plan`, geração
de NetworkSpec validado. Não executa deployments. O histórico pode ser mantido na sessão
ou persistido nas tabelas de conversas existentes.

## Ficheiros

- `client.py`: configuração do Skynet, chamadas HTTP e validação das respostas.
- `prompts.py`: instruções de leitura e limites das observações de recursos.
- `agent.py`: apresenta as tools, recebe `tool_calls`, executa pelo Registry e
  devolve mensagens `role=tool` com o `tool_call_id` original. Em modo plan, valida
  o resultado e pede correções limitadas.
- `results.py`: contrato de proposta, esclarecimento ou bloqueio, reutilizando NetworkSpec.
- `__main__.py`: execução manual, com BD ou registo explícito em memória.
- `plugins/`: implementações autorizadas e Registry partilhado com a persistência.

O agente não executa código gerado pelo modelo. Apenas o Registry pode despachar
funções conhecidas. Argumentos inválidos e falhas de ferramentas são devolvidos
como erros estruturados, sem os detalhes privados do fornecedor. Falhas HTTP,
respostas incompletas e limites excedidos terminam com um erro explícito.
Há no máximo 8 chamadas ao modelo e 12 pedidos de ferramentas por execução;
`PlannerAgent` permite configurar esses limites. Chamadas múltiplas são sequenciais.
A API Python devolve o texto final e aceita histórico explícito por pedido.
`reasoning_content` não é apresentado nem incluído na conversa enviada de volta.

## Configuração

Na raiz do projeto, acrescentar ao `.env` local (não versionado):

```dotenv
SKYNET_API_URL=https://skynet.av.it.pt/api/chat/completions
SKYNET_API_KEY="a-tua-chave"
PLANNER_MODEL=qwen3.8-27b
SKYNET_TIMEOUT_SECONDS=180
```

O CLI carrega `.env` sem substituir variáveis já exportadas no terminal.
Um `read SKYNET_API_KEY` sem `export` não disponibiliza a chave ao Python;
nesse caso, usar `export SKYNET_API_KEY` ou configurar o `.env`.
O timeout é por pedido e admite o carregamento inicial do modelo.
Configurar também as variáveis `PROXMOX_*` descritas em
[../../infrastructure/proxmox/README.md](../../infrastructure/proxmox/README.md).
A verificação TLS do Skynet está sempre ativa; a configuração do Proxmox é independente.

Executar a partir da raiz:

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m worker.planner --demo-proxmox "Consulta os recursos atuais e explica CPU, RAM e storage disponíveis."
```

**`--demo-proxmox` só substitui o catálogo da BD por um registo em memória.**
Este comando faz chamadas REAIS ao Skynet e ao Proxmox. Requer conectividade/VPN
para o Proxmox, quando aplicável, e credenciais válidas para os dois serviços.
Não cria nem modifica registos na BD ou VMs. O modelo pode optar por pedir
esclarecimentos em vez de executar uma ferramenta.

## Modo com PostgreSQL

Sem a opção de demonstração, o CLI usa `SQLAlchemyPluginRepository` e carrega
apenas os plugins ativos da BD. As migrações e o registo `proxmox` versão `1.0.0`
devem existir, conforme o [README dos plugins](plugins/README.md).

```bash
PYTHONPATH=backend:. python -m worker.planner "Consulta os recursos atuais."
```

É necessário `DATABASE_URL` com o driver `postgresql+psycopg`. O hostname `db`
só resolve na rede Docker: o processo deve ter acesso à BD no ambiente onde corre.
Este trabalho não altera Compose nem adiciona um container worker. Os exemplos
são para execução num ambiente que tenha os módulos e acesso à BD configurados.
A sessão usada para carregar os metadados é encerrada antes das chamadas ao modelo.

## Testes

```bash
python -m pytest tests/test_planner_agent.py tests/test_proxmox_plugin.py -q
```

Os testes usam respostas HTTP simuladas e não precisam de chaves, VPN ou BD.
Cobrem o protocolo de tool calling, múltiplas ferramentas, IDs, erros, argumentos
inválidos, limites e isolamento entre pedidos. Os testes do plugin Proxmox cobrem
a ligação ao cliente existente. Não foi feita uma chamada real automática.

## Próximas etapas

1. Testar manualmente o ciclo completo com o modelo real.
2. Validar a qualidade dos planos com o modelo real e integrar reservas do Resource Manager.
3. Configurar o modelo de embeddings e validar a pesquisa RAG real.
4. Ligar o Planner ao fluxo da aplicação; aprovação e deployment permanecem separados.


## Conversa com histórico

Para testar já no terminal, sem BD:

```bash
python -m worker.planner --demo-proxmox --chat
```

Escrever várias mensagens e `/sair` para terminar. Neste modo, o histórico existe
apenas durante o processo. As chamadas Skynet/Proxmox continuam reais.
Também pode usar `--chat` com catálogo da BD; sem `--user-id`, o histórico permanece
apenas na sessão. Nenhum utilizador ou conversa persistida é criado implicitamente.

Para criar uma conversa persistente, usar um utilizador já existente:

```bash
PYTHONPATH=backend:. python -m worker.planner --user-id UUID_DO_UTILIZADOR --chat
```

Após a primeira resposta, o CLI mostra `Conversation ID`. Para retomar depois:

```bash
PYTHONPATH=backend:. python -m worker.planner \
  --user-id UUID_DO_UTILIZADOR --conversation-id UUID_DA_CONVERSA --chat
```

Pode também enviar um único pedido com essas opções, sem `--chat`.
É necessário acesso à BD (DATABASE_URL); o hostname Docker `db` continua a ser
interno. Esta alteração não publica portas nem cria o container worker.

O `--user-id` é uma opção administrativa local, não uma forma de autenticação.
Quando a aplicação integrar o serviço, o ID deverá vir da identidade autenticada,
nunca de um campo arbitrário fornecido pelo utilizador na API.
Os endpoints de conversas e o frontend não foram alterados; continuam por integrar.

### Persistência e contexto

- `shared/models/planner_history.py`: mensagens user/assistant, sem roles system/tool.
- `shared/interfaces/conversation_repository.py`: contrato de carregamento e gravação.
- `backend/app/repositories/conversation_repository.py`: usa Conversation/Message existentes.
- `worker/planner/conversation.py`: carrega contexto, chama o agente e guarda o turno.
- `PlannerAgent.run(request, history=...)`: contexto explícito, sem memória global.

Guardam-se todas as perguntas e respostas de turnos concluídos, não reasoning,
tickets ou mensagens internas das ferramentas. A resposta final é texto do modelo;
não é um registo estruturado/auditoria dos valores observados pelo Proxmox.
Enviam-se ao modelo as últimas 40 mensagens user/assistant, começando numa pergunta.
As mais antigas continuam na BD, mas não são resumidas nem enviadas. Há um limite
adicional de 64 000 caracteres por contexto de entrada; acima dele o pedido falha
explicitamente, sem truncar o conteúdo de uma mensagem. Recursos atuais devem ser
consultados novamente, mesmo que existam valores no histórico.

A transação pertence ao chamador. O CLI usa session.begin(): guarda o par
pergunta/resposta atomicamente e faz rollback se o modelo ou a gravação falhar.
Uma conversa nova também é revertida nesse caso. Histórico anterior permanece intacto.
O repositório filtra por proprietário e bloqueia a linha da conversa com NOWAIT
até ao commit, evitando respostas concorrentes fora de ordem. Nesta versão simples,
a transação permanece aberta durante a chamada ao modelo; um segundo pedido à mesma
conversa deve ser repetido após o primeiro terminar. Uma futura fila de jobs poderá
retirar essa espera da transação. Outros escritores devem respeitar o mesmo contrato.
Não são precisas migrações novas.

Testes adicionais:

```bash
python -m pytest tests/test_planner_history.py backend/tests/test_conversation_repository.py -q
```


## Pesquisa RAG

A ferramenta `rag__search` está integrada. Preparar explicitamente o índice antes
com `python -m worker.rag.index`, após definir IT_EMBEDDING_MODEL e credenciais.
Para o modo de teste: `python -m worker.planner --demo-proxmox --with-rag --chat`.
No modo BD, ativar o registo `rag` versão `1.0.0` após preparar o índice.
Ver [configuração e origem do RAG](../rag/README.md). Não existe fallback TF-IDF.


## Gerar um NetworkSpec validado

Depois de preparar o índice RAG, executar:

```bash
python -m worker.planner --demo-proxmox --with-rag --plan --chat
```

No modo com BD, acrescentar `--plan` aos comandos com `--user-id` e
`--conversation-id`. Sem `--plan`, o comportamento de consulta em texto mantém-se.
Os comandos contactam os serviços reais; os testes automatizados não o fazem.

Em Python, `await agent.plan(request, history=history)` devolve um destes modelos:

| status | Campos | Significado |
| --- | --- | --- |
| proposal | summary, assumptions, network_spec | Contrato Pydantic válido; aguarda revisão/aprovação |
| clarification | questions | É preciso responder antes de completar o plano |
| blocked | reason | Uma dependência impede o planeamento |

O campo network_spec é o NetworkSpec v3, incluindo todos os validadores
cruzados. O JSON Schema enviado ao modelo é gerado diretamente desses modelos.
Não depende de suporte do servidor a `response_format`: o modelo recebe o contrato
nas instruções, e a aplicação valida efetivamente a resposta. JSON com Markdown,
campos adicionais, chaves repetidas, NaN ou valores incompatíveis é rejeitado.

Uma proposta só é aceite se `proxmox__get_resources` tiver tido sucesso nesta
execução e, se o catálogo disponibilizar RAG, `rag__search` também tiver tido sucesso.
Resultados em mensagens antigas não satisfazem essa condição. Uma pergunta de
esclarecimento ou um bloqueio não exige essas consultas. Nunca se assume que uma
mensagem do modelo afirmando ter consultado uma ferramenta prova a execução.

Após um resultado inválido, os caminhos/tipos/mensagens de validação voltam ao
modelo, sem `input` nem contexto interno da exceção. São permitidas três correções
após a primeira resposta inválida, dentro dos limites globais de oito chamadas ao
modelo e doze pedidos de ferramentas. Se os limites forem atingidos, devolve erro;
não expõe nem grava a proposta inválida como sucesso.

Perguntas são JSON estruturado; no `--chat`, a resposta seguinte do utilizador e
as perguntas anteriores entram no histórico. Com persistência, a resposta validada
é guardada como JSON no texto de Message. Na aplicação web, o job de planeamento
(`worker/jobs.py`) guarda cada proposta como a versão seguinte (`validated`) da network
spec da conversa, em `network_spec_versions`. `revision` continua a ser o campo do
contrato; a versão persistida é atribuída pela BD.

Validação do contrato não garante que os requisitos do utilizador foram todos
satisfeitos, que o dimensionamento é adequado ou que existem recursos reserváveis.
As observações das tools não são reservas: não há Resource Manager que reserve
recursos antes do deploy. A aprovação é feita pelo utilizador na aplicação, antes do
deploy pelo worker; não há aprovação automática.

```bash
python -m pytest tests/test_planner_plans.py -q
```

Cobertura com respostas simuladas: quatro cenários reais do repositório, correção
de erros de referências/JSON, esclarecimentos, tools obrigatórias, falhas e limites,
CLI com histórico estruturado e persistência apenas de respostas validadas.


### Autonomia no preenchimento do plano

O Planner preserva requisitos explícitos; alterações explícitas mais recentes prevalecem
sobre o histórico. Campos omitidos são propostos como pressupostos, não tratados como
perguntas obrigatórias. Para uma rede básica, o prompt dá referências de laboratório:
PLMN 001/01, TAC 1, um gNB, eMBB SST 1 sem SD, DNN internet com NAT e subnet candidata
192.168.100.0/24. Se a quantidade de UEs for omitida, propõe um UE. Valores explícitos
do utilizador prevalecem sobre essas referências. A distribuição usa uma VM por omissão, ou três VMs (core, gNB e UEs, cada um na sua)
quando o utilizador o pede; outras distribuições levam a um pedido de esclarecimento.

`assumptions` deve distinguir essas escolhas dos requisitos fornecidos. Contradições ou
requisitos explícitos incompatíveis exigem esclarecimento; o modelo não os deve alterar
silenciosamente. Não se inventam observações de recursos nem se garante disponibilidade
de subnets ou capacidade reservável.

Esta política é uma instrução ao modelo. Os testes simulados verificam o fluxo e a
validação dos resultados; não demonstram que o modelo real respeita sempre os requisitos
em linguagem natural. A verificação semântica continua a exigir revisão da proposta.

### Recursos observados na proposta

No modo `--plan`, o Python acrescenta `observed_resources` diretamente a partir do
resultado validado de `proxmox__get_resources` na execução atual. O modelo não pode
fornecer esse campo. A CLI apresenta-o no JSON e o histórico guarda-o juntamente
com a proposta. RAM usa campos em MiB, armazenamento em GiB; valores indisponíveis
mantêm-se `null`. São observações, não capacidade reservável.

O prompt pede ao modelo que reserve `summary` e `assumptions` para explicar as
escolhas do plano, sem repetir medições. Esta instrução não é um filtro semântico
do texto: a fonte dos números observados é sempre `observed_resources`.
O modo de consulta em texto
(sem `--plan`) mantém o comportamento anterior.

### Unidades e versões dos programas

O NetworkSpec v3 usa MiB inteiros para RAM e disco; as
observações do Proxmox usam MiB/GiB. Compare sempre na mesma unidade, usando bytes
como denominador comum. Não foi implementado provisionamento nem reserva.

A proposta contém também `software_versions`, acrescentado pelo Python:
`status: deployment_versions_pending`, com referências documentais Open5GS 2.8.0,
UERANSIM 3.3.0 e MongoDB 8.0 e `deployment_version: null` para cada uma.
Estas referências vêm do corpus local; não demonstram que esses documentos tenham
sido recuperados numa determinada consulta RAG, nem são uma lista de versões suportadas.
A versão do plugin Registry é a versão da sua interface/implementação e não a do
software a instalar. As versões exatas e artefactos de instalação devem ser definidos
num futuro perfil aprovado e consumido pelo Config Generator/Deployer.
O modelo não pode preencher `software_versions`; o prompt também o instrui a não
prometer versões de instalação no texto livre.

### Diagnóstico de respostas inválidas

O erro final distingue JSON vazio, blocos Markdown, chaves repetidas, números não
finitos e erros de sintaxe com linha/coluna. Não mostra o conteúdo no terminal.

Para guardar respostas finais inválidas durante as tentativas de correção:

```bash
python -m worker.planner --demo-proxmox --with-rag --plan --chat --debug
```

O comando continua a fazer chamadas reais ao enviar pedidos. `--debug` apenas
acrescenta ficheiros locais `.planner-debug/invalid-response-*.txt`, ignorados pelo
Git, com permissões 0600; não guarda prompts, histórico, reasoning, cabeçalhos ou
mensagens das ferramentas. O erro final indica o caminho do último ficheiro.
Sem `--debug`, não grava estes ficheiros. Cada resposta é limitada a 100000
caracteres e a truncagem é assinalada. Falhas de escrita não escondem a validação.

Segredos conhecidos do ambiente e padrões de autenticação são mascarados, mas o
texto gerado pode conter dados do projeto ou informação sensível desconhecida.
Reveja o ficheiro antes de o partilhar e elimine-o quando terminar o diagnóstico.
O diagnóstico não repara automaticamente JSON nem aceita planos inválidos.

## Alinhamento com deployment

O contrato exige um gNB, IDs/nomes DNN seguros, no máximo 1024 UEs por grupo e
no total, e capacidade por DNN de `num_addresses - 3`. A proposta do Planner
usa uma VM ou três VMs (core / gNB / UEs), as únicas distribuições aceites pelo deploy
(`worker/config_generator/render.py`, `vm_count`). Os quatro cenários s1–s4 são carregados e validados para
compor os exemplos do prompt; pedidos explícitos prevalecem sobre exemplos.

Pedidos HTTP ao modelo repetem apenas falhas transitórias (429, 500, 502, 503,
504 e erros de transporte), até três tentativas com espera exponencial limitada.
`SKYNET_HTTP_ATTEMPTS` permite 1–5 tentativas. 400/401/403 não são repetidos.
Retries podem consumir tempo e tokens adicionais se o servidor tiver processado
um pedido cuja resposta se perdeu; não voltam a executar ferramentas localmente.

Depois de atualizar documentos RAG, o índice antigo é rejeitado. Reconstruí-lo
com `python -m worker.rag.index` envia os documentos ao serviço de embeddings;
executar explicitamente apenas quando autorizado.

O único template utilizado pelo MVP é 136 (`snd-template-v2`), com 2 vCPUs,
4096 MiB RAM e 41472 MiB de disco (40.5 GiB). Estes valores são obrigatórios
nas propostas, também por validação local. Configurar `PROXMOX_TEMPLATE_ID=136`.
O contrato v3 usa `memory_mib`/`disk_mib`; clientes e propostas antigas precisam
ser adaptados explicitamente, sem reinterpretar números de MB/GB como MiB.

O debug remove tokens Proxmox, campos token/password e blocos PEM de chaves
privadas, além dos segredos conhecidos do ambiente com pelo menos oito caracteres.
Valores curtos de opções não são substituídos globalmente. A pasta usa 0700,
inclusive quando já existe, e os ficheiros usam 0600. Rever antes de partilhar:
a ocultação por padrões não identifica todos os possíveis dados privados.
