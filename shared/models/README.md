# Modelos partilhados

Esta pasta contém os modelos Pydantic que definem os contratos de dados
partilhados entre os componentes do SND. Os modelos descrevem os campos,
tipos e restrições dos dados trocados, por exemplo, entre o Planner, o
Backend e o Worker. Não são entidades ORM nem tabelas da base de dados.

Este README documenta os ficheiros existentes. Decisões de arquitetura que
envolvam vários componentes devem ser documentadas em `docs/`.

## Ficheiros

| Ficheiro | Responsabilidade |
| --- | --- |
| `network_spec.py` | Define o plano de rede (`NetworkSpec`) e os modelos auxiliares das VMs, funções de rede, slices, gNBs e UEs. |
| `.gitkeep` | Ficheiro vazio usado para manter a pasta no Git antes de existir código. Não participa na execução. |

## `network_spec.py`

O ficheiro usa a API do Pydantic v2 e contém os seguintes tipos e modelos:

| Tipo ou modelo | Responsabilidade |
| --- | --- |
| `Identifier` | Texto com pelo menos um carácter, usado para identificadores e referências. Não garante unicidade nem que a referência existe. |
| `PositiveInteger` | Inteiro estritamente positivo, sem aceitar a conversão de texto ou valores booleanos para inteiro. |
| `ContractModel` | Base comum dos modelos. Usa `extra="forbid"` para rejeitar campos desconhecidos, incluindo nos objetos auxiliares. |
| `VirtualMachineSpec` | Descreve uma VM planeada: identificador, nome, número de vCPUs, memória em MB e disco em GB. Não representa uma VM já criada. |
| `NetworkFunctionSpec` | Descreve uma função de rede, com identificador, nome, implementação `open5gs` e referência à VM onde deverá correr. O nome da função é atualmente texto livre. |
| `SliceSpec` | Descreve um slice: identificador, nome, `sst` inteiro entre 0 e 255 e `sd` opcional com seis caracteres hexadecimais. |
| `GnbSpec` | Descreve um gNB com implementação `ueransim`, referência a uma VM e uma lista não vazia de referências a slices. |
| `UeSpec` | Descreve um UE com implementação `ueransim`, referência a uma VM e referência a um slice. |
| `NetworkSpec` | Agrega o nome do plano, as versões e as listas de VMs, funções de rede, slices, gNBs e UEs. Exige entre 1 e 3 VMs e pelo menos um elemento em cada uma das restantes listas. |

### Versões

- `schema_version` identifica a versão do formato do contrato. Atualmente só
  aceita `"1.0"`, que também é o valor por omissão.
- `revision` identifica a revisão do plano concreto. É um inteiro positivo
  com valor por omissão `1`.

O modelo não incrementa a revisão automaticamente nem guarda o histórico
das revisões.

### Como ocorre a validação

Definir ou importar as classes não valida automaticamente os dados recebidos.
O componente que recebe os dados deve instanciar o modelo ou chamar um dos
métodos de validação:

```python
# NetworkSpec é a classe definida em network_spec.py.

# Para um dicionário Python:
spec = NetworkSpec.model_validate(data)

# Para texto JSON:
spec = NetworkSpec.model_validate_json(json_text)

# Depois da validação, os dados são acessíveis como atributos:
print(spec.name)
print(spec.virtual_machines[0].memory_mb)
```

Se os dados forem inválidos, o Pydantic lança um `ValidationError`, que deve
ser tratado pelo componente que chamou a validação. Campos com valores por
omissão podem ser omitidos. O modelo não usa validação estrita global;
as restrições `strict=True` estão aplicadas aos inteiros definidos no ficheiro.

### Limites da validação atual

Os modelos verificam a estrutura, os tipos e as restrições declaradas.
Depois da validação dos campos, o método
`validate_identifiers_and_references` de `NetworkSpec` verifica:

- Se os identificadores são únicos dentro de cada lista.
- Se cada `vm_id`, `slice_id` ou elemento de `slice_ids` aponta para um
  elemento existente no plano.

O método usa `@model_validator(mode="after")` e comunica o primeiro problema
encontrado através de um `ValidationError`. O mesmo identificador pode ser
usado em listas diferentes. Estas verificações acontecem ao validar o plano
completo, não ao validar um modelo auxiliar isoladamente.

Ainda não se verifica:

- Se a combinação de funções de rede é suficiente para uma rede funcional.
- Se os recursos das VMs são adequados ou estão disponíveis.
- Se a configuração é tecnicamente compatível e pode ser executada.

Estas verificações adicionais devem ser coordenadas com o Plan Validator,
previsto em `worker/validators/`. O contrato atual é uma base inicial e ainda
não contém toda a informação necessária para gerar e executar uma
configuração completa. Também não inclui o estado de aprovação do plano.

## Relação com JSON Schema

Um JSON com os dados de uma rede é uma instância do contrato. O JSON Schema
é o documento que descreve a estrutura aceite para essas instâncias.

O schema pode ser obtido a partir do modelo Pydantic:

```python
schema = NetworkSpec.model_json_schema()
```

As regras de unicidade por ID e de referências entre objetos são executadas
pelo validador Python e não são exportadas automaticamente para o JSON Schema.

Este método devolve um dicionário Python e inclui as definições dos modelos
auxiliares. O script `shared/generate_schemas.py` grava o resultado em
`shared/schemas/network_spec.schema.json`. Na raiz do repositório, com o
ambiente virtual ativo, executa `python -m shared.generate_schemas`.
Não edites o schema manualmente. Consulta as instruções em
[shared/schemas/README.md](../schemas/README.md).
