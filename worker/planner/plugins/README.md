# Plugin Registry do Planner

O Registry carrega os plugins ativos usando o contrato partilhado
`shared.interfaces.plugin_repository.PluginRepository` e o modelo
`shared.models.plugin.PluginMetadata`. Não cria tabelas nem duplica os modelos da BD.

## Ligação à base de dados

A aplicação fornece uma sessão SQLAlchemy e as implementações locais autorizadas:

```python
from app.repositories.plugin_repository import SQLAlchemyPluginRepository
from worker.planner.plugins import create_registry

# session: AsyncSession fornecida pela aplicação.
registry = create_registry(SQLAlchemyPluginRepository(session))
await registry.load()
tools = registry.list_tools()
result = await registry.execute("proxmox__get_resources", {})
```

Executar com a raiz e `backend/` no PYTHONPATH. As factories recebem um
`PluginMetadata`, incluindo `config`, e devolvem um objeto com `plugin_id`,
`version` e `get_tools()`. O ID e a versão devem corresponder ao registo.
A factory deve validar a configuração específica do plugin. Credenciais ficam
em variáveis de ambiente/configuração protegida, não nos descritores do Planner.

A BD guarda metadados e configuração; o código Python e as definições das tools
continuam no projeto. Um registo não instala código. Apenas as factories
explicitamente fornecidas podem ser usadas; não há imports indicados pela BD.

## Execução

- `await load()` consulta `list_enabled()` sem escrever na BD.
- `list_tools()` devolve nome, descrição, JSON Schema de entrada e `read_only`.
- `await execute(name, arguments)` valida argumentos e executa a ferramenta.
- Handlers `async def` são aguardados. Handlers síncronos correm numa thread;
  não devem partilhar uma AsyncSession nem outros objetos presos a um event loop.
- Resultados devem ser compatíveis com JSON. Para modelos Pydantic, o handler
  deve devolver `model_dump(mode="json")`.
- Só tools com `read_only=True` são expostas. Esta declaração não é uma sandbox:
  os handlers devem ser revistos e usar credenciais com permissões de leitura.
- Falhas de carregamento invalidam o catálogo anterior; falhas de execução e
  persistência não expõem as mensagens internas dos fornecedores.

O catálogo é uma fotografia do último carregamento. Após ativar/desativar um
plugin na administração, chamar `await load()` antes de iniciar um novo ciclo
do Planner. Não existe atualização automática ou revogação de chamadas já em curso.
Carregar fora da execução concorrente das tools; a sessão pertence à aplicação.

`InMemoryPluginRepository` implementa o mesmo contrato assíncrono para testes,
incluindo `get_plugin`, `list_enabled` e `set_enabled`. O Registry só usa leitura.

## Testes e próximos passos

```bash
PYTHONPATH=backend:. python -m pytest tests/test_plugin_registry.py backend/tests/test_plugin_registry_repository.py backend/tests/test_plugin_repository.py -q
```

Os testes usam metadados em memória e sessões SQLAlchemy simuladas, sem Proxmox
ou PostgreSQL reais. O plugin Proxmox já envolve o cliente existente. Falta
registar os seus metadados na BD e ligar o Registry ao ciclo do Planner.


## Plugin Proxmox

`create_registry(repository)` associa explicitamente `proxmox` a `ProxmoxPlugin`.
O plugin disponibiliza apenas `proxmox__get_resources`, com argumentos `{}`.
O Planner não pode escolher outro servidor, node, storage ou credenciais.
O carregamento valida a configuração, mas não contacta o Proxmox; cada execução
faz a autenticação por ticket e as duas consultas de leitura do cliente existente.

Metadados esperados na tabela `plugins` (não são inseridos automaticamente):

```json
{
  "plugin_id": "proxmox",
  "name": "Proxmox Resource Manager",
  "description": "Observed node and VM storage resources",
  "version": "1.0.0",
  "enabled": true,
  "config": {"node": "flux-node5", "storage": "performance"}
}
```

A administração ou um seed controlado deve criar esse registo usando o modelo
ORM existente. O Registry não escreve na BD nem ativa plugins por iniciativa própria.

A configuração aceita apenas `node` e `storage`, opcionais; quando presentes,
substituem os valores do ambiente. As restantes opções vêm de `ProxmoxSettings.from_env()`:
`PVE_URL`, `PVE_NODE`, `PVE_USER`, `PVE_PASSWORD`, `PVE_STORAGE` (default performance),
`PVE_VERIFY_TLS` (default true) e `PVE_TIMEOUT_SECONDS` (default 10).
`PVE_NODE` continua necessário para carregar as settings do ambiente.
O processo deve receber estas variáveis; o plugin não carrega `.env` automaticamente.

Para testar o percurso Registry → plugin → cliente HTTP sem acesso real:

```bash
python -m pytest tests/test_proxmox_plugin.py tests/test_proxmox.py -q
```


## Plugin RAG

`create_registry` também autoriza `rag` → `RagPlugin`, versão `1.0.0`.
A tool `rag__search(query, top_k=6)` consulta um índice já preparado, sem escrever.
A factory recebe config vazio; modelo, endpoint e caminho do índice vêm do ambiente.
Ver [README RAG](../../rag/README.md). Não ativar na BD antes de preparar o índice.
