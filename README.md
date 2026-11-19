# SND

## Configuração da Infraestrutura Proxmox — MVP

As configurações fixas da infraestrutura para o MVP são:

- **Node:** `flux-node5`
- **Template:** Ubuntu 24.04 sem GUI
- **Resource Pool:** `pei-smart-networks`
- **Storage principal:** `performance`

Todas as VMs utilizarão o mesmo template base. O Planner será responsável por
planear os recursos necessários, a quantidade de VMs e a distribuição dos
serviços pelas VMs, respeitando estas configurações.
## Correr a API

Com Python 3.11 ou superior, executar na raiz do projeto:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

Swagger: http://127.0.0.1:8000/docs

## Correr com Docker

Para iniciar PostgreSQL, backend FastAPI e frontend localmente, consultar
[docs/docker.md](docs/docker.md). Inclui configuração do ambiente, healthchecks,
verificação da ligação à BD, persistência e comandos de migração Alembic quando
as migrações do PR #46 estiverem disponíveis.
