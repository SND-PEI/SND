# Recursos observados do Proxmox

`client.py` fornece `ProxmoxSettings`, `StorageResources`, `NodeResources` e a função assíncrona
`get_node_resources(settings)`. Usa httpx e Pydantic, já usados no projeto.
O módulo é independente do agente e pode ser chamado pelo Resource Manager
ou por um futuro plugin. Não cria/reserva VMs nem calcula capacidade agendável.

## Configuração e pedido manual

Instalar as dependências da raiz: `python -m pip install -r requirements.txt`.
Acrescentar ao `.env` local, sem apagar outras variáveis:

```dotenv
PROXMOX_HOST=https://flux-node1.av.it.pt:8006
PROXMOX_NODE=flux-node5
PROXMOX_POOL=pei-smart-networks
PROXMOX_STORAGE=performance
PROXMOX_TEMPLATE_ID=136
PROXMOX_AUTH_METHOD=token
PROXMOX_TOKEN_NAME=utilizador@realm!planner
PROXMOX_TOKEN_VALUE='preencher-localmente'
PROXMOX_VERIFY_TLS=true
PROXMOX_TIMEOUT=30
```

O template MVP confirmado é 136 (`snd-template-v2`).
Configuração partilhada com o Deployer em `shared/config/proxmox.py` e
[docs/proxmox.md](../../docs/proxmox.md). Não existe configuração `PVE_*` separada.
Para password, usar `PROXMOX_AUTH_METHOD=password`, `PROXMOX_USERNAME` e
`PROXMOX_PASSWORD`. Para certificados privados, configurar `PROXMOX_CA_FILE`.
Autenticação por token envia `PVEAPIToken` e faz apenas os dois GETs; password
obtém um ticket e usa `PVEAuthCookie`. Nenhum segredo é devolvido.


A verificação TLS fica ativa por defeito; usar a CA da infraestrutura quando necessário.
O realm deve corresponder à conta da universidade. A conta precisa de permissão
de consulta do nó e do storage. `PROXMOX_STORAGE` é obrigatório. Não partilhar credenciais, tickets ou ativar logs HTTP debug.

Com a VPN ligada, executar na raiz:

```bash
python -m infrastructure.proxmox
```

Este comando lê `.env` com python-dotenv, sem substituir variáveis exportadas,
e faz duas consultas reais; no modo password obtém primeiro um ticket. O serviço Python
não lê ficheiros implicitamente: `configured_settings()` usa o ambiente.

```python
from infrastructure.proxmox.client import configured_settings
from infrastructure.proxmox import ProxmoxSettings, get_node_resources

# Dentro de uma função async, com variáveis já carregadas pela aplicação:
resources = await get_node_resources(configured_settings())
```

## Funcionamento

1. Token: enviar `Authorization: PVEAPIToken=<token_name>=<token_value>`.
   Password: POST `/api2/json/access/ticket` e usar `data.ticket` como `PVEAuthCookie`.
2. GET `/api2/json/nodes/{node}/status`.
3. GET `/api2/json/nodes/{node}/storage`, filtrando por `PROXMOX_STORAGE`.

O POST serve exclusivamente para autenticação; só há GET para infraestrutura.
CSRFPreventionToken não é usado, pois não existem operações de escrita. Respostas
TFA não são suportadas. Redirects não são seguidos. Erros HTTP, timeout, ligação
ou respostas inválidas geram ProxmoxError sem incluir credenciais/corpo da resposta.

## Significado dos dados

- `cpu_logical_count`: processadores lógicos (`cpuinfo.cpus`), não número de
  cores físicos nem vCPUs disponíveis para reservar.
- `cpu_usage_percent`: utilização global (`cpu` entre 0 e 1 multiplicado por 100).
- `memory_*_mib`: bytes divididos por 1024² (MiB, não MB decimais).
- `memory_available_mib`: valor available reportado pela API. Se ausente, null;
  não é inventado a partir de total-used. Free e available têm significados distintos.
- `storage`: nome, tipo, flags active/enabled/shared e capacidade total, usada
  e disponível em GiB (`total_gib`, `used_gib`, `available_gib`). GiB = bytes/1024³.
  Este é o storage dos discos das VMs, não o filesystem raiz (`rootfs`) do nó.
  O espaço de um storage partilhado não é exclusivo deste nó nem do SND.
  Um storage inativo pode ter métricas null; não se inventa capacidade zero.
- `uptime_seconds`: uptime reportado, ou null se não vier.
- `observed_at`: momento UTC da observação. Não se inventa um estado online/offline:
  um erro de ligação pode ser VPN, permissões ou indisponibilidade da API.

As duas consultas são sequenciais e não constituem uma fotografia atómica.
`observed_at` indica o fim da recolha. Se uma consulta falhar, não há resultado
parcial: é lançado ProxmoxError. Um storage ausente pode significar falta de
visibilidade/permissão e não deve ser interpretado como zero espaço.

A RAM disponível observada não desconta reservas do SND nem constitui garantia
para novos deployments. Essa avaliação pertence ao Resource Manager.

## Testes sem infraestrutura

```bash
python -m pytest tests/plugins/test_proxmox_plugin.py -q
```

Usam httpx.MockTransport e credenciais fictícias; não leem o .env nem fazem rede.
