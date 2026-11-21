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
[ficheiro de exemplo](.env.example). O cliente partilhado já permite autenticação
e consulta do estado de VMs; o guia inclui um teste de ligação opcional. A criação
de VMs e a ligação aos endpoints de deployment serão integradas posteriormente.

## Correr a API

Com Python 3.11 ou superior, executar na raiz do projeto:

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

Swagger: http://127.0.0.1:8000/docs
