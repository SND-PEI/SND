# Modelos partilhados

`network_spec.py` define os contratos Pydantic v2 trocados entre Planner,
Backend, Config Generator e Deployment. Não são entidades ORM.

## Modelos

| Modelo | Responsabilidade |
| --- | --- |
| `ContractModel` | Rejeita campos desconhecidos com `extra="forbid"`. |
| `PlmnSpec` | Operador: MCC com três algarismos e MNC com dois ou três, como strings para preservar zeros. |
| `VirtualMachineSpec` | ID, nome, vCPUs, memória em MB e disco em GB da VM planeada. Os tamanhos continuam explícitos no plano. |
| `CoreSpec` | Perfil de core completo `open5gs-5g-sa` e referência à VM que o aloja. |
| `SliceSpec` | ID, nome, SST entre 1 e 255 e SD opcional com seis caracteres hexadecimais, exceto `FFFFFF`. |
| `DnnSpec` | Nome único no plano (letras minúsculas, números e hífen), subnet IPv4 privada, booleano NAT obrigatório e referência a um slice. |
| `GnbSpec` | ID, implementação UERANSIM, VM e referências aos slices suportados. |
| `UeGroupSpec` | ID, implementação UERANSIM, quantidade positiva (`count`), VM e lista de nomes de DNNs. |
| `NetworkSpec` | Agrega PLMN, TAC, core, 1–3 VMs e listas não vazias de slices, DNNs, gNBs e grupos de UEs. |

`Identifier` exige texto não vazio; não implica unicidade por si só.
`PositiveInteger` exige inteiros positivos, rejeitando texto, floats e booleanos.

## Configuração global e perfil do core

O `plmn` e o `tac` globais aplicam-se a todos os gNBs que não indiquem os seus, mesmo
quando distribuídos por três VMs. O Config Generator deve reutilizar esses
valores nas configurações relevantes e usar o PLMN na geração dos IMSIs.

O TAC é um inteiro de 24 bits. Os valores reservados `0x000000` e `0xFFFFFE`
são rejeitados. Referência: secção 28.6 de
[3GPP TS 23.003 / ETSI](https://www.etsi.org/deliver/etsi_ts/123000_123099/123003/16.06.00_60/ts_123003v160600p.pdf).
O formato do PLMN é validado, não a atribuição oficial nem a autorização de uso.

`core.profile = "open5gs-5g-sa"` identifica o perfil completo de core 5G SA
escolhido para este contrato. Neste MVP, o core fica numa única VM; gNBs e
UEs podem partilhar essa VM ou usar as restantes. O Planner não escolhe nomes
ou subconjuntos de funções, evitando planos com apenas uma AMF ou com funções
arbitrárias. O Config Generator/Deployment deve implementar o perfil completo,
incluindo as funções e dependências necessárias, e rejeitar perfis não
implementados. O identificador do perfil não instala nem configura software.
A receita de deployment e as versões do software continuam a ser definidas
pela equipa de infraestrutura; não são inventadas pelo contrato.

## DNNs e grupos de UEs

Cada DNN tem um nome único em todo o plano e pertence a um slice. Cada grupo
de UEs referencia uma lista de nomes de DNNs. A associação ao slice é obtida
pelo DNN, evitando repetir uma segunda associação que possa contradizê-lo.
Um grupo pode usar DNNs de vários slices (até 8 por UE, com até 4 DNNs em cada); o gNB do
grupo (`gnb_id`, obrigatório quando há vários gNBs) tem de servir todos. Slices não usados por grupos não precisam de cobertura nesta regra.
`nat` é obrigatório e aceita apenas `true` ou `false`, não strings ou números.

Uma subnet deve ser uma rede válida em notação CIDR, sem bits de host
(por exemplo, `10.45.0.0/16`, não `10.45.0.1/16`). Subnets de DNNs não podem sobrepor-se, mesmo em slices diferentes.
Só são aceites redes IPv4 inteiramente contidas em `10.0.0.0/8`,
`172.16.0.0/12` ou `192.168.0.0/16`, com prefixo até `/30`. Assim, `/24`
é permitido e `/31` e `/32` são rejeitados. IPv6, loopback, link-local e
outros intervalos especiais não são aceites.

A combinação SST + SD deve ser única entre slices, mesmo com IDs distintos.
O SD é comparado sem distinguir maiúsculas/minúsculas; dois slices com o mesmo
SST e sem SD também são duplicados. Para ausência de SD, omitir o campo ou
usar `null`, nunca `FFFFFF` (em qualquer capitalização).

Um grupo com `count: 10` representa dez UEs que partilham a VM e os DNNs.
O número total de UEs é `sum(group.count for group in spec.ue_groups)`.
O Config Generator é responsável por gerar IMSIs únicos e credenciais de
cada UE e usá-los consistentemente nos ficheiros UERANSIM e nos subscritores
do core. Estas credenciais não são campos preenchidos pelo Planner.
Os valores `count` não são uma lista de subscritores já provisionados.

## Validação e erros

```python
from shared.models.network_spec import NetworkSpec

spec = NetworkSpec.model_validate(data)          # Dicionário Python
spec = NetworkSpec.model_validate_json(text)    # Texto JSON
```

Após os campos passarem a validação estrutural, o validador do plano verifica:

- IDs únicos dentro de cada lista e nomes de DNN únicos no plano.
- Referências do core, gNBs e grupos de UEs a VMs existentes.
- Referências de gNBs e DNNs a slices existentes.
- Referências de grupos a DNNs existentes.
- Referências repetidas nas listas de slices de gNBs ou DNNs de grupos.
- Sobreposição de subnets dos DNNs.
- Unicidade da combinação SST + SD.
- Até 8 slices por UE e 4 DNNs por slice, e cobertura desses slices pelo gNB do grupo.

Os problemas de consistência são acumulados e devolvidos num único
`ValidationError`, com uma localização por campo. Por exemplo:

```python
from pydantic import ValidationError

try:
    spec = NetworkSpec.model_validate(data)
except ValidationError as error:
    print(error.json())  # Lista JSON dos problemas para o Planner corrigir.
```

`error.errors()` devolve a lista Python; o contexto pode conter objetos
`ValueError`. Para enviar JSON, usa `error.json()` ou constrói um contrato de
erros com os campos pretendidos. Não se deve passar diretamente a lista a
`json.dumps` sem tratar esse contexto.

O validador usa `mode="after"`: se os campos tiverem erros estruturais,
o Pydantic comunica esses erros primeiro e o validador de consistência não
corre. Esta implementação não promete reunir, na mesma execução, erros de
referências de objetos que nem chegaram a ser construídos.

## Versões e migração

`schema_version` é `"3.0"`: esta revisão altera o formato de forma incompatível.
`revision` continua a representar a revisão de um plano, com valor inicial 1.
Nenhuma das duas é incrementada automaticamente.

Para migrar um plano v1:

1. Definir `schema_version: "3.0"`, `plmn` e `tac`.
2. Substituir `network_functions` por `core` com o perfil e a VM.
3. Definir os DNNs com subnet, NAT e slice.
4. Substituir `ues` por `ue_groups`, agrupando configurações iguais e
   associando os nomes de DNNs. UEs com configurações diferentes ficam em grupos diferentes.
5. Validar novamente o plano antes de o usar ou aprovar.

Os campos antigos são rejeitados; não há migração silenciosa.

## Limites e JSON Schema

O contrato ainda não comprova recursos disponíveis, compatibilidade dos
plugins, conectividade, endereços de interfaces ou uma rede executável.
O estado de aprovação continua fora deste contrato. A configuração real do
perfil, endereços e credenciais exige integração com Config Generator e Deployment.

O JSON Schema é gerado com `python -m shared.generate_schemas` a partir da
raiz. Não deve ser editado manualmente. Regras Python entre objetos e a
exclusão do TAC/SD reservado e os limites privados/prefixo das subnets não
são exportados automaticamente. Um consumidor
deve respeitar também as limitações descritas em
[shared/schemas/README.md](../schemas/README.md).

### Unidades dos tamanhos de VM — contrato v3

`memory_mib` e `disk_mib` são inteiros em MiB (1 MiB = 1 048 576 bytes).
As propriedades Python `memory_bytes` e `disk_bytes` não acrescentam campos ao JSON.
O Planner MVP propõe uma VM (ou três, core / gNB / UEs, quando pedido) do
template 136 (`snd-template-v2`), cada uma com 2 vCPUs, 4096 MiB de RAM e
41472 MiB de disco. Não redimensiona o clone.

A versão 3 substitui `memory_mb`/`disk_gb`; payloads v2 são rejeitados, não
reinterpretados. Para dados antigos, confirmar primeiro as unidades reais:
MB/GB decimais devem ser convertidos para MiB com uma política explícita de
arredondamento. Não basta mudar os nomes. JSONB existente não é migrado automaticamente.
