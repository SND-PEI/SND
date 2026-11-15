# JSON Schemas

`network_spec.schema.json` descreve a estrutura dos dados aceites pelo
`NetworkSpec`: campos obrigatórios, tipos, limites e modelos auxiliares.
É um JSON Schema Draft 2020-12, não um plano de rede nem um programa que
executa validação por si só.

## Gerar ou atualizar

Na raiz do repositório, com as dependências Python instaladas:

```bash
source .venv/bin/activate
python -m shared.generate_schemas
```

O script `shared/generate_schemas.py` importa o modelo Pydantic e grava o
schema nesta pasta. Volta a executar o comando quando alterares os modelos.
Não edites o JSON Schema manualmente; inclui o ficheiro regenerado no mesmo
commit que altera o contrato. A geração não precisa de acesso à rede.

Os testes verificam que o ficheiro guardado corresponde ao modelo atual:

```bash
python -m pytest -q
```

## Utilização e limites

Ferramentas fora de Python podem usar este ficheiro com um validador
compatível com Draft 2020-12. O exemplo de dados está em
`shared/examples/network_spec.json`.

O schema não inclui as verificações Python de IDs únicos dentro de cada
lista, referências a VMs/slices/DNNs, sobreposição de subnets ou a exclusão
do TAC reservado `0xFFFFFE`. Essas regras continuam
a exigir a validação do `NetworkSpec`. Também não reproduz necessariamente
as conversões de tipos ou o comportamento estrito do Pydantic.

Gerar este ficheiro não o liga automaticamente ao Frontend ou ao Planner;
essa integração deve ser feita pelo componente que o vai consumir.

O contrato atual é a versão `2.0`. A migração dos campos `network_functions`
e `ues` está descrita em [models/README.md](../models/README.md).
