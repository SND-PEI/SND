# SND

## Configuração da Infraestrutura Proxmox — MVP

Os valores atuais da infraestrutura para o MVP são:

- **Node:** `flux-node5`
- **Template:** Ubuntu 24.04 sem GUI
- **Resource Pool:** `pei-smart-networks`
- **Storage principal:** `performance`

Todas as VMs utilizarão o mesmo template base. O Planner será responsável por
planear os recursos necessários, a quantidade de VMs e a distribuição dos
serviços pelas VMs, respeitando estas configurações.

Os parâmetros de infraestrutura e autenticação são configuráveis por ambiente.
Consultar [a configuração partilhada do Proxmox](docs/proxmox.md) e o
[ficheiro de exemplo](.env.example). O cliente Proxmox e a execução automática
de deployments serão integrados em alterações posteriores.

## Correr a API

Com Python 3.11 ou superior, executar na raiz do projeto:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

Swagger: http://127.0.0.1:8000/docs

## Comandos do Planner

Executar na raiz do projeto, com o ambiente virtual ativo e o `.env` configurado
conforme o [README do Planner](worker/planner/README.md).
Os comandos de execução usam as APIs reais; `--demo-proxmox` usa um catálogo de
plugins em memória, sem precisar da BD, mas não simula o Proxmox.

Consultar recursos e receber uma explicação em texto:

```bash
python -m worker.planner --demo-proxmox "Consulta os recursos atuais de CPU, RAM e armazenamento."
```

Abrir uma conversa com histórico apenas durante a sessão (`/sair` termina):

```bash
python -m worker.planner --demo-proxmox --chat
```

Adicionar pesquisa na documentação RAG à conversa (requer índice preparado):

```bash
python -m worker.planner --demo-proxmox --with-rag --chat
```

Gerar propostas em JSON com NetworkSpec validado, consultando Proxmox e RAG.
Também pode devolver pedidos de esclarecimento ou um motivo de bloqueio:

```bash
python -m worker.planner --demo-proxmox --with-rag --plan --chat
```

Executar o mesmo modo e guardar respostas inválidas em `.planner-debug/`
para diagnosticar erros de JSON ou validação:

```bash
python -m worker.planner --demo-proxmox --with-rag --plan --chat --debug
```

Gerar uma proposta com um único pedido, sem abrir uma conversa:

```bash
python -m worker.planner --demo-proxmox --with-rag --plan "Quero uma rede 5G de laboratório com 10 UEs. Escolhe os restantes parâmetros."
```

Usar os plugins ativos na BD e guardar o histórico para um utilizador existente
(requer `DATABASE_URL`, migrações e plugins configurados):

```bash
PYTHONPATH=backend:. python -m worker.planner --plan --user-id UUID_DO_UTILIZADOR --chat
```

Retomar uma conversa guardada, usando o ID apresentado na execução anterior:

```bash
PYTHONPATH=backend:. python -m worker.planner --plan --user-id UUID_DO_UTILIZADOR --conversation-id UUID_DA_CONVERSA --chat
```

Ver todas as opções disponíveis:

```bash
python -m worker.planner --help
```

Executar os testes do agente, propostas e histórico com respostas simuladas,
sem contactar as APIs reais:

```bash
python -m pytest tests/test_planner_agent.py tests/test_planner_plans.py tests/test_planner_history.py -q
```
