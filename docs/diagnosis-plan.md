# Plano Diagnosis — âmbito revisto em 7 de dezembro de 2026

## Objetivo e limites do MVP

O agente usa ferramentas para fazer um diagnóstico simples da rede/VMs e dizer
ao utilizador o que foi observado e o que está mal. Checks e logs existentes e iperf3
fazem parte deste MVP através do registry; ping é recolhido apenas nos checks. O agente escolhe as ferramentas
adequadas e interpreta resultados reais, sem inventar medições.

Não propõe correções, planos NetworkSpec alternativos, comandos de reparação
ou ações de remediação. Não aplica alterações, reinicia serviços nem aprova
propostas. A saída apresenta estado observado, checks/testes executados,
problemas, evidências e incerteza sobre a causa. Resolver problemas fica fora
deste plano, sem branches de aprovação ou execução de correções.

Cada resultado distingue sucesso, falha, indisponibilidade, não aplicabilidade
e não execução. Falha de uma ferramenta não prova falha da rede. Sem critérios
de desempenho configurados, reportam-se medições sem inventar um limiar para
classificar a rede como lenta. Saúde é relativa aos testes realizados e à sua
cobertura, nunca uma garantia de todas as funcionalidades.

## Base já existente

O deployment já instala/executa snd-check por role e agrega os resultados:
serviços Open5GS, subscritores MongoDB, ligação gNB–AMF, registo UE, sessão PDU,
endereço no pool, slice, forwarding/NAT e pings reais para Internet/gateway.
Não se limita a verificar IPs. O destino externo 8.8.8.8 é atualmente fixo.

Nos três PRs Diagnosis já há contratos, recolha SSH/checks/logs, descoberta de
namespaces/IPs, ping UE–UE em anel por DNN, agente Skynet e CLI real. Já existem plugins Diagnosis de checks e logs no
registry comum; o plugin dedicado de ping foi adiado no MVP e iperf3 está implementado na etapa 6. A suite automatizada
usa mocks; o caminho de produção usa SSH/modelo reais. A aceitação em
laboratório continua pendente.

## Branches criadas e implementações por etapa

Os estados abaixo descrevem os ajustes implementados nos três PRs. O registry
e os plugins de checks/logs já estão implementados na etapa 4; iperf está implementado na etapa 6 e a integração do agente está implementada na etapa 7; o plugin de ping foi adiado. Os PRs
estavam abertos na última consulta remota.
Preservar a ordem #90 → #91 → #92 e atualizar os mesmos PRs quando aplicável.

| Etapa | Branch / PR | Já implementado | Limite / trabalho seguinte |
| --- | --- | --- | --- |
| 1 | `feature/diagnosis-contracts` / #90 | Entrada por deployment/revisão; health_check; saúde/outcome/evidências; resultados tipados com estados, medições, unidades e cobertura; saída sem propostas; cobertura explícita da amostra UE–UE. | Contratos preparados para ping/iperf; ainda não executam plugins. Modelos legados de correções fora do fluxo Diagnosis são preservados. |
| 2 | `feature/diagnosis-evidence` / #91 | SSH real, checks por VM, logs, ping UE–UE dinâmico, limites, redaction e erros explícitos; resultados normalizados distinguem falha medida, indisponibilidade, cobertura parcial e não aplicabilidade. | Executores prontos para adaptadores de plugins; não existe registry Diagnosis nem executor iperf. Não inventa medições a partir de códigos de saída. |
| 3 | `feature/diagnosis-agent` / #92 | Skynet/CLI reais; ciclo limitado e identidade/evidências validadas; apenas diagnóstico informativo; rejeição de propostas/comandos; ring UE–UE incluído nos checks normais, sem ferramenta redundante. | Ainda usa lista explícita de ferramentas. A descoberta pelo registry será concluída na etapa 7, com os plugins disponíveis de checks/logs/iperf. |
| 4 | `feature/diagnosis-plugin-registry` | Registry comum extraído do Planner; facade do Planner só de leitura; plugins de checks/logs ligados a um deployment; autorização explícita de probes, schemas estritos, orçamento partilhado e execução serializada. | Ping/iperf e ligação do agente à descoberta ficam nas etapas 5–7. Sem validação em laboratório nesta etapa. |
| 6 | `feature/diagnosis-iperf-plugin` | `iperf__run` TCP/UDP com par dirigido, taxas/duração limitadas, sessões reais, métricas validadas, lock por VM e processos temporários com watchdog/limpeza. | Integração do agente na etapa 7 e validação em VMs na etapa 8. |
| 7 | `feature/diagnosis-plugin-integration` | Agente/CLI usam DiagnosisSession e descoberta de checks/logs/iperf; health separado de outcome; rejeições não invalidam evidências. | Validação real em VMs/modelo continua pendente. |


## Próximas branches — ordem de implementação

### 4. feature/diagnosis-plugin-registry — implementada

- Reutilizar os contratos/descoberta do registry do Planner; extrair apenas a
  parte comum necessária, preservando o comportamento do Planner.
- Registar plugins Diagnosis de checks e logs com schemas e handlers locais.
  Preparar registo independente de ping e iperf3, ativação por configuração e
  metadados/versionamento; não carregar código arbitrário da base de dados.
- Ligar cada execução ao contexto autorizado do deployment. O modelo escolhe
  ferramentas e parâmetros limitados, não hosts, comandos SSH ou credenciais.
- Tratar probes ativos explicitamente: o registry atual do Planner filtra
  ferramentas read_only. iperf gera tráfego e inicia um processo temporário;
  não o marcar como read_only apenas para contornar esse filtro. Acrescentar
  uma política de probes controlados sem permitir ferramentas de remediação.
- Critério implementado e testado: descoberta/execução dos plugins autorizados,
  rejeição de ferramentas indisponíveis e parâmetros fora do deployment.
  Logs e checks são observações na política corrigida do PR #93; iPerf exige autorização explícita de probe ativo.
  A ligação do agente ao registry continua deliberadamente na etapa 7.

### 5. feature/diagnosis-ping-plugin — revisão do MVP (#94)

- Adiar o plugin dedicado e retirar `ping__run`/`--ping-json`.
- Recolher perda e RTT nos pings existentes de Internet/gateway e no anel
  UE–UE do snd-check normal; o agente recebe-os por `get_checks`.
- Manter conectividade como pass/fail, com perda/RTT médio no detail e cobertura relativa à amostra pré-selecionada.
- Remover caminhos peer redundantes; get_checks é a única fonte de conectividade.
- Agregar relatórios grandes com contagens e omissões explícitas, mantendo 16 KiB/100 itens.
  Erros de execução não são perda medida nem prova de isolamento.
- Não definir thresholds universais nem valores normais no RAG sem um caso
  concreto que considere a topologia e as condições da rede.
- Retomar probes dedicados quando QoS/hardware justificarem os pontos de
  medição; o protótipo fica referenciado no PR #94.
- Aceitação pendente: executar em clones S2/S3, incluindo falhas e timeouts.

### 6. feature/diagnosis-iperf-plugin — implementada

- Implementado `iperf__run`: par dirigido explícito na mesma DNN, TCP/UDP,
  duração, taxa por stream, streams e direção forward/reverse parametrizáveis.
  Limites operacionais configuráveis para taxa agregada, tempo e volume; concorrência 1/VM. Cada chamada
  consome o orçamento comum. Porta efémera escolhida pelo executor, lock por
  VM, descoberta de sessões e validação de métricas no worker.
- Provisionamento do binário no `install.yml` do template UE; servidor temporário one-off,
  watchdogs, verificação do processo que escuta e limpeza dos grupos próprios.
- Testes automatizados não substituem a aceitação real da etapa 8.

- Incluir iperf3 já no MVP. Provisionar o binário pelas receitas de infraestrutura,
  sem autorizar o agente a instalar pacotes ou alterar serviços.
- Selecionar cliente e servidor a partir de sessões reais e autorizadas; começar
  com dois UEs na mesma DNN, cada processo no namespace respetivo.
- Gerir servidor temporário, porta e sessão do teste, arrancar cliente, recolher
  JSON e terminar apenas os processos pertencentes ao teste, incluindo em erro
  ou timeout. Tratar colisões e testes simultâneos sem killall.
- Começar com TCP; incluir UDP limitado para jitter/perda. Limitar duração,
  taxa configurável (incluindo teto/ritmo TCP suportado), streams, concorrência
  e volume de saída. Não gerar carga ilimitada por decisão do modelo.
- Normalizar débito e unidades; retransmissões quando disponíveis; jitter e
  perda para UDP. Erro de comunicação reconhecido com sessões ativas e servidor
  próprio operacional é `fail`; pré-requisitos ausentes/erros de execução são
  `unavailable`. Nenhum destes estados inventa métricas zero. `pass` significa
  conclusão do teste, não adequação do desempenho.
- Comparar com critérios explícitos quando existirem; caso contrário apresentar
  os valores sem inventar que são bons ou maus. Não confundir RTT do ping com
  jitter UDP ou débito do iperf.
- Critério: tráfego real, resultados estruturados e limpeza verificável dos
  processos temporários, em sucesso, erro e cancelamento.

### 7. feature/diagnosis-plugin-integration — implementada

- Sessão por deployment e descoberta dinâmica de checks/logs/iperf; sem plugin ping duplicado.
- Health preservado em falhas do modelo, separado do outcome; interpretações válidas mantidas.
- Validação/preflight antes de registar testes pendentes, isolados pelos argumentos validados.
- Testes automatizados e CLI implementados; aceitação real continua na etapa 8.

- Ligar o agente e a CLI ao registry em vez da lista fixa de ferramentas.
- Transportar o prompt original através do backend/worker, associado ao deployment
  e revisão; não reconstruir requisitos a partir do bitrate de subscribers.
- Fornecer NetworkSpec, configuração/contexto do deployment, recursos disponíveis,
  resultados anteriores e acesso à Knowledge Base via RAG nas branches próprias.
  O contrato de chamada deste PR é `IperfQuery`; as evidências devolvem parâmetros,
  UEs/IPs, direção, métricas/unidades, estado e cobertura. Reutilizar estes contratos.
- Planear testes adaptativos com esse contexto, sem perfis hardcoded por tipo de
  rede. O plugin recolhe; o agente interpreta e decide se precisa de repetir.
  Sem referências suficientes, apresentar medições e reconhecer que não pode
  concluir se o desempenho é adequado. Não introduzir QoS ou thresholds fixos.
- Manter o agregador de saúde da integração coerente com `fail`/`unavailable` e
  cobertura por par/protocolo/direção, sem tratar `pass` como garantia de desempenho.
  Ajustar o orçamento global do agente aos timeouts operacionais configurados.
- Usar checks existentes do deployment como contexto e refrescá-los quando a
  avaliação pedir observações atuais; consultar logs/iperf conforme o
  problema, disponibilidade dos plugins e política de custo/cobertura.
- Expor parâmetros de ferramentas por schema, com budgets partilhados de
  chamadas/tempo/tráfego e contexto por execução; nunca shell livre.
- Devolver resumo simples, testes executados, problemas e evidências. Distinguir
  sintoma de causa provável e dizer quando não foi possível concluir.
- Manter cálculos/critério de saúde no código. Um teste não realizado não passa
  por omissão; o modelo não pode declarar verificação de toda a rede a partir
  de uma amostra ou inventar desempenho.
- Critério: escolhe e usa os plugins disponíveis com o modelo real, sem qualquer
  campo, ferramenta ou texto que proponha uma correção.

### 8. feature/diagnosis-live-validation

- Validar CLI → registry → SSH → VMs → Skynet em uma e três VMs, com pelo menos
  dois UEs na mesma DNN. Primeiro confirmar ferramentas sem modelo; depois a
  interpretação pelo modelo. Guardar versões/resultados sem credenciais.
- Exercitar checks/logs, ping e iperf TCP/UDP; caso saudável, serviço parado,
  UE sem sessão, ICMP bloqueado, iperf indisponível, teste interrompido e
  recuperação manual pelo operador. Confirmar limpeza dos processos iperf.
- Verificar que o agente descreve os problemas e não propõe reparações.
- Corrigir problemas encontrados antes de persistência/API. Acrescentar estado
  Proxmox/métricas de recursos apenas com âmbito e limiares definidos; SSH e
  serviços, por si só, não comprovam capacidade das VMs.
- Critério: evidência de execução real; testes simulados não fecham esta etapa.

### 9. feature/diagnosis-persistence

- Guardar diagnóstico, saúde, incerteza, checks, medições, unidades, pares,
  cobertura e erros de ferramentas, ligados ao deployment e revisão exata.
- Acrescentar migrações e consultas com ownership, sem dar SQL livre ao modelo.
- Guardar apenas evidência tratada; não criar propostas de correção.
- Critério: consulta fiel do que foi executado e medido, pelo proprietário.

### 10. feature/diagnosis-workflow

- Jobs de diagnóstico manual de deployments existentes e investigação de falhas
  após deployment. Sucesso do deployment não obriga a iperf ou análise LLM.
- Permitir pedir testes adicionais explicitamente; usar o mesmo registry/Worker
  da CLI. Acrescentar endpoints autenticados, progresso, cancelamento e
  prevenção de execuções duplicadas; definir recuperação de jobs interrompidos.
- Validar ownership e alvos antes de construir o contexto do agente. Diagnóstico
  periódico só quando for pedido; não acrescentar um ciclo de carga contínua.
- Critério: fluxo real por API, sem resultados simulados e sem job de reparação.

### 11. feature/diagnosis-ui

- Mostrar estado observado, resumo, problemas, evidências e incerteza.
- Apresentar checks, pares/direções, ping, débito, jitter/perda, unidades,
  critérios e testes não executados/indisponíveis/não aplicáveis.
- Permitir pedir diagnóstico/testes dentro das políticas e acompanhar o job.
- Sem botões de aprovar/aplicar correção nem planos alternativos.
- Critério: o utilizador compreende o que foi medido e o que está mal, sem
  interpretar falta de cobertura como uma verificação bem-sucedida.

## Dependências e conclusão

As novas branches partem de dev atualizada após integração das dependências.
Se for necessário continuar com PRs pendentes, declarar a pilha e não fazer
merge automático. Aprovação/execução de correções e uma branch separada futura
para introduzir iperf deixam de fazer parte do plano: iperf entra nas etapas
6–8. RAG não é dependência deste diagnóstico simples.

Concluir o MVP exige plugins reais, agente apenas informativo e aceitação em
laboratório. Testes automatizados com mocks continuam necessários para validar
falhas de forma reproduzível; não substituem nem simulam a execução de produção.

## Revisão PR #95 — aceitação pendente

Mantém-se iPerf3 no MVP por decisão de âmbito, para observar comunicação sob
carga na infraestrutura virtualizada. A rádio é simulada; métricas não representam
uma rede móvel física e os subscribers não garantem velocidade. Não testar QoS.
Os limites operacionais e as semânticas de estado estão no README do plugin.
A instalação saiu da check role para o template, eliminando a dependência dos
mirrors Ubuntu durante deployments por causa deste diagnóstico opcional.

Antes de merge: tráfego real em clones **S2 e S3**, TCP/UDP, cargas/durações/
streams diferentes e ambas as direções. Confirmar sessões ativas com falha de
comunicação, ferramentas/sessões ausentes, concorrência, timeouts, cancelamentos,
`ss` ownership e limpeza em sucesso/erro. Guardar versões/relatórios e estado de
processos/sockets antes/depois. Mocks não fecham esta validação. Nesta sessão,
Proxmox não estava configurado e o host do inventário local deu timeout SSH.
