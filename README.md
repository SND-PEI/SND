# SND

## Desenvolver e testar os contratos Python

Requer Python 3.11 ou superior. Na raiz do repositório:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

O ambiente virtual `.venv/` isola as dependências e não é incluído no Git.
As dependências atuais são Pydantic v2 e Pytest. Para sair do ambiente,
executa `deactivate`.

Os modelos estão documentados em [shared/models/README.md](shared/models/README.md).
O exemplo [network_spec.json](shared/examples/network_spec.json) contém um
plano válido segundo o contrato atual, com três VMs, um gNB e um grupo de dez UEs, um PLMN, um TAC e um DNN.
É um exemplo de dados para validação, não uma rede pronta a executar:
seleciona o perfil de core completo `open5gs-5g-sa` e recursos ilustrativos.

Para validar o exemplo manualmente, a partir da raiz e com o ambiente ativo:

```bash
python - <<'PY'
from pathlib import Path
from shared.models.network_spec import NetworkSpec

json_text = Path("shared/examples/network_spec.json").read_text(encoding="utf-8")
spec = NetworkSpec.model_validate_json(json_text)
print(f"Plano válido: {spec.name}")
print(f"VMs: {len(spec.virtual_machines)}; UEs: {sum(group.count for group in spec.ue_groups)}")
PY
```

Os testes em [tests/test_network_spec.py](tests/test_network_spec.py) verificam
o exemplo, a serialização JSON, IDs repetidos, referências inexistentes,
limites das listas, campos obrigatórios, tipos e valores inválidos.
O `pytest.ini` configura a descoberta de testes e a importação dos módulos
a partir da raiz do repositório.

## Gerar o JSON Schema

Depois de alterar os modelos, executa na raiz com o ambiente virtual ativo:

```bash
python -m shared.generate_schemas
python -m pytest -q
```

O resultado fica em `shared/schemas/network_spec.schema.json`. Este ficheiro
é gerado automaticamente e deve acompanhar as alterações dos modelos no Git.
Os testes detetam se ficou desatualizado. Consulta os detalhes e limitações em
[shared/schemas/README.md](shared/schemas/README.md).
