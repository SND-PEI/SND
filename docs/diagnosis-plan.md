# Plano Diagnosis — atualizado em 7 de dezembro de 2026

## Objetivo

Avaliar se as VMs e a rede instanciada passam as verificações definidas e,
quando existirem falhas, investigar a causa e propor uma correção para revisão.
O diagnóstico deve poder ser pedido mesmo após um deployment bem-sucedido.
Saúde observada e identificação da causa são resultados diferentes: pode haver
um check falhado sem ser possível concluir a causa.

## O que já existe no deployment

O Ansible instala e executa `snd-check` em cada VM, com as roles dessa VM.
O resultado é agregado pelo Worker. Não se limita à validação de IPs.

- Estado dos serviços Open5GS e subscritores MongoDB esperados.
- Ligação gNB–AMF, registo de cada UE e sessão PDU com endereço no pool da DNN.
- Slice por UE a partir do log da AMF.
- Forwarding IPv4, regras NAT e ping da VM do core para a Internet, quando há DNNs com NAT.
- Ping de cada namespace UE para 8.8.8.8 nas DNNs com NAT.
- Gateway alcançável e Internet bloqueada nas DNNs sem NAT.

A verificação de layout/endereço das VMs também existe, mas é distinta dos
pings funcionais. O destino 8.8.8.8 é atualmente fixo no checker herdado;
parametrizar destinos externos e expectativas de acesso deve fazer parte da
política de testes, sem atribuir uma falha externa automaticamente ao core 5G.
Não existe iperf neste fluxo. Estes checks também não comprovam consumo de
recursos, capacidade, todos os pares UE–UE ou todas as políticas de isolamento.

## Três PRs existentes: revisão do âmbito

Os PRs #90, #91 e #92 continuam abertos. Estão implementados, não integrados.
Atualizam-se os mesmos PRs, preservando a sequência de dependências:

| Etapa | Branch / PR | Entrega atualizada |
| --- | --- | --- |
| 1 | `feature/diagnosis-contracts` / #90 | `purpose=health_check`, aceitação de observação anterior `ok`, saúde `healthy/unhealthy/unknown`, resultado saudável sem causa/correção e evidência UE–UE. |
| 2 | `feature/diagnosis-evidence` / #91 | SSH real, checks por VM, logs e ICMP UE–UE com descoberta dos namespaces/IPs reais, limites e cobertura explícita. |
| 3 | `feature/diagnosis-agent` / #92 | Recolha inicial obrigatória, saúde calculada pelo código, análise Skynet, ferramentas de leitura e CLI real, com ou sem modelo. |

A conectividade UE–UE inicialmente esperada é dentro da mesma DNN. Os pares
são escolhidos dinamicamente num anel dirigido; com dois UEs testam-se ambas
as direções. Não é uma malha de todos os pares. Uma DNN com um UE declara
não aplicabilidade do ping entre pares; não inventa um teste bem-sucedido.
Falta de sessões, IP duplicado, ICMP falhado e cobertura incompleta são visíveis.
Os limites não transformam os UEs não testados em UEs confirmados.

Checks funcionais de produção não são respostas de teste: executam comandos
reais nas VMs. Os mocks ficam exclusivamente na suite automatizada, para
validar código/repetir falhas sem criar VMs ou consumir o modelo. A validação
em laboratório continua a ser uma etapa obrigatória e separada.

## Próximas branches e gates

4. `feature/diagnosis-live-validation`: validar o caminho real de CLI/SSH/Skynet
   em uma e três VMs, com pelo menos dois UEs na mesma DNN. Guardar resultados
   e versões usados, sem credenciais. Confirmar caso saudável, serviço parado,
   UE sem sessão, comunicação UE–UE bloqueada e recuperação. Acrescentar estado
   Proxmox da VM e métricas/limiares de recursos acordados se forem necessários
   para o âmbito de saúde das VMs; SSH e serviços não medem capacidade.
   Definir política configurável de conectividade/isolamento e destinos externos
   antes de avaliar comunicação entre DNNs/slices. Não declarar esta etapa
   concluída com base apenas nos testes simulados.
5. `feature/diagnosis-persistence`: guardar saúde, outcome, resumo, causa,
   evidências, cobertura e revisão exata; migrações e consultas com ownership.
6. `feature/diagnosis-workflow`: jobs de diagnóstico manual de deployments
   existentes e diagnóstico após deployment, incluindo sucesso. Endpoint
   autenticado por deployment, deduplicação, progresso e retoma; integrar a API
   de deployments ainda incompleta. Reutilizar o mesmo Worker/CLI, sem lógica
   paralela ou resultados simulados. Recorrência só quando for pedida.
7. `feature/diagnosis-proposal-review`: consulta e decisão transacional de
   propostas, ownership, revisão alvo atual e job de correção aprovado.
8. `feature/diagnosis-fix-execution`: Executor aplica apenas alterações aprovadas,
   repete os mesmos checks e probes UE–UE e regista antes/depois, sem ciclos
   ilimitados nem destruir VMs automaticamente.
9. `feature/diagnosis-ui`: saúde por VM/rede, checks/pares/cobertura, causa provável,
   evidências, limitações, propostas e resultado da correção.
10. `feature/diagnosis-performance` (posterior, âmbito a definir): iperf3,
    throughput/jitter/perda com limites e expectativas explícitas. Ping não
    substitui medições de desempenho. RAG pode enriquecer a investigação em
    branch própria sem substituir observações da rede.

Após integrar os três PRs atuais, as novas branches partem de `dev` atualizada.
Enquanto estiverem pendentes, a pilha deve manter as dependências explícitas.
