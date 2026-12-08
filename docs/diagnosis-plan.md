# Plano Diagnosis — âmbito revisto em 7 de dezembro de 2026

## Objetivo e limites do MVP

O agente usa ferramentas para fazer um diagnóstico simples da rede/VMs e dizer
ao utilizador o que foi observado e o que está mal. Checks, logs, ping e iperf3
fazem parte deste MVP através de plugins. O agente escolhe as ferramentas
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
registry comum; o plugin de ping já mede pares UE–UE. O plugin iperf3 está implementado na etapa 6, com TCP/UDP limitados e execução SSH. A suite automatizada
usa mocks; o caminho de produção usa SSH/modelo reais. A aceitação em
laboratório continua pendente.

## Branches criadas e implementações por etapa

Os estados abaixo descrevem os ajustes implementados nos três PRs. O registry
e os plugins de checks/logs já estão implementados na etapa 4; o plugin de ping está implementado na etapa 5. A integração agente/CLI está implementada na etapa 7 e a persistência na etapa 9; a aceitação real da etapa 8 continua pendente. Os PRs
estavam abertos na última consulta remota.
Preservar a ordem #90 → #91 → #92 e atualizar os mesmos PRs quando aplicável.

| Etapa | Branch / PR | Já implementado | Limite / trabalho seguinte |
| --- | --- | --- | --- |
| 1 | `feature/diagnosis-contracts` / #90 | Entrada por deployment/revisão; health_check; saúde/outcome/evidências; resultados tipados com estados, medições, unidades e cobertura; saída sem propostas; seleção explícita de probes UE–UE. | Contratos preparados para ping/iperf; ainda não executam plugins. Modelos legados de correções fora do fluxo Diagnosis são preservados. |
| 2 | `feature/diagnosis-evidence` / #91 | SSH real, checks por VM, logs, ping UE–UE dinâmico, limites, redaction e erros explícitos; resultados normalizados distinguem falha medida, indisponibilidade, cobertura parcial e não aplicabilidade. | Executores prontos para adaptadores de plugins; não existe registry Diagnosis nem executor iperf. Não inventa medições a partir de códigos de saída. |
| 3 | `feature/diagnosis-agent` / #92 | Skynet/CLI reais; ciclo limitado e identidade/evidências validadas; apenas diagnóstico informativo; rejeição de propostas/comandos; peer probes opcionais (`include_peer_checks`/`--ue-peers`), sem execução obrigatória de todos os testes. | Ainda usa lista explícita de ferramentas. A descoberta pelo registry será concluída na etapa 7, depois dos plugins de ping e iperf. |
| 4 | `feature/diagnosis-plugin-registry` | Registry comum extraído do Planner; facade do Planner só de leitura; plugins de checks/logs ligados a um deployment; autorização explícita de probes, schemas estritos, orçamento partilhado e execução serializada. | Ping/iperf e ligação do agente à descoberta ficam nas etapas 5–7. Sem validação em laboratório nesta etapa. |
| 5 | `feature/diagnosis-ping-plugin` | `ping__run` com par dirigido ou amostra em anel; identidades autorizadas e IPs descobertos; métricas por par, cobertura validada e limpeza de processos. | Não expõe destinos externos/cross-DNN. iperf e descoberta pelo agente continuam nas etapas 6–7; aceitação real continua pendente. |
| 6 | `feature/diagnosis-iperf-plugin` | `iperf__run` TCP/UDP com par dirigido, taxas/duração limitadas, sessões reais, métricas validadas, lock por VM e processos temporários com watchdog/limpeza. | Integração do agente na etapa 7 e validação em VMs na etapa 8. |
| 7 | `feature/diagnosis-plugin-integration` | Agente/CLI descobrem e executam checks/logs/ping/iperf no registry; política de probes, schemas, orçamento e sessão por deployment; saúde determinística e testes explícitos sem modelo. | Aceitação com VMs/modelo reais na etapa 8. |
| 8 | `feature/diagnosis-live-validation` | Executor de aceitação, metadados de runtime e guião/matriz preparados; preflight local realizado. | Bloqueada a execução real por falta do pedido do deployment e configuração Skynet; aceitação não concluída. |
| 9 | `feature/diagnosis-persistence` | Persistência transacional dos pedidos/estados, resultados e evidências; ownership, revisão exata, migração compatível e testes PostgreSQL. | Integração autenticada/worker na etapa 10; aceitação real da etapa 8 continua pendente. |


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
  Logs são observação; checks já incluem ICMP e exigem autorização de probe ativo.
  A ligação do agente ao registry continua deliberadamente na etapa 7.

### 5. feature/diagnosis-ping-plugin — implementada

- Expor o ping UE–UE existente como plugin através do registry.
- Descobrir alvos pelos UEs/sessões instanciados e executar no namespace correto.
- Começar por UEs da mesma DNN; usar pares pedidos/autorizados ou amostragem em
  anel, apresentando exatamente pares, direções e cobertura. Um UE não significa
  um ping entre pares bem-sucedido: declarar não aplicável.
- Reportar conectividade e, quando extraídos do ping, perda e RTT com unidades;
  limitar quantidade de pares/pacotes, concorrência e tempo.
- Não expor destinos externos nem comunicação entre DNNs/slices neste plugin.
  Uma futura parametrização externa exige política explícita do deployment; o
  destino legado do baseline não passa a ser argumento livre do modelo. Não alterar rotas/firewall para conseguir um resultado positivo.
- Critério: executa ICMP real, sem IPs de fixtures em produção, e distingue
  falha de tráfego, ausência de sessão e teste indisponível.

### 6. feature/diagnosis-iperf-plugin — implementada

- Implementado `iperf__run`: par dirigido explícito na mesma DNN, TCP/UDP,
  duração 1–5 s, taxa alvo 1 kbit/s–10 Mbit/s, um stream. Cada chamada
  consome o orçamento comum. Porta efémera escolhida pelo executor, lock por
  VM, descoberta de sessões e validação de métricas no worker.
- Provisionamento do binário no deployment UE; servidor temporário one-off,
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
  perda para UDP. Ligação recusada, sessão ausente ou iperf não instalado são
  resultados de disponibilidade/execução, não medições de débito zero.
- Comparar com critérios explícitos quando existirem; caso contrário apresentar
  os valores sem inventar que são bons ou maus. Não confundir RTT do ping com
  jitter UDP ou débito do iperf.
- Critério: tráfego real, resultados estruturados e limpeza verificável dos
  processos temporários, em sucesso, erro e cancelamento.

### 7. feature/diagnosis-plugin-integration — implementada

- Implementada a sessão comum de plugins no agente e CLI, sem lista fixa de
  ferramentas no ciclo do modelo. Catálogo local ou repository fornecido pelo
  chamador; a CLI aceita metadados e testes explícitos por ficheiros confiáveis.
- A biblioteca exige autorização explícita de probes; a CLI conserva os checks
  por omissão e permite `--no-active-probes`. Sem critérios de desempenho
  configurados, o iperf devolve medições sem veredicto de qualidade.
- A validação automatizada inclui cliente Skynet com transporte controlado,
  registry e adaptadores SSH de produção. Aceitação real pertence à etapa 8.

- Ligar o agente e a CLI ao registry em vez da lista fixa de ferramentas.
- Usar checks existentes do deployment como contexto e refrescá-los quando a
  avaliação pedir observações atuais; consultar logs/ping/iperf conforme o
  problema, disponibilidade dos plugins e política de custo/cobertura.
- Expor parâmetros de ferramentas por schema, com budgets partilhados de
  chamadas/tempo/tráfego e contexto por execução; nunca shell livre.
- Devolver resumo simples, testes executados, problemas e evidências. Distinguir
  sintoma de causa provável e dizer quando não foi possível concluir.
- Manter cálculos/critério de saúde no código. Um teste não realizado não passa
  por omissão; o modelo não pode declarar verificação de toda a rede a partir
  de uma amostra ou inventar desempenho.
- Critério de código: descobre e executa os plugins disponíveis através do cliente
  real do modelo, mantendo o contrato informativo. Verificação com Skynet/VMs
  efetivamente acessíveis e avaliação da interpretação ficam na etapa 8.

### 8. feature/diagnosis-live-validation — preparação implementada; aceitação real pendente

- Branch criada sobre a dependência da etapa 7. Executor operacional com
  preflight local, comparação do checker/spec instalado, testes pelos plugins,
  passagem independente pelo modelo, relatórios privados e observação de limpeza.
- Neste workspace faltam o DiagnosisRequest do deployment e configuração
  Skynet; não foram contactadas VMs nem o modelo. O preflight real ficou
  `not_run`/`blocked`. Isto não conclui a etapa de aceitação.
- Procedimento, cenários e matriz de evidências em
  [diagnosis-live-validation.md](diagnosis-live-validation.md).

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

### 9. feature/diagnosis-persistence — implementada

- Por indicação do utilizador, avançou-se com o desenvolvimento da persistência
  antes de concluir a aceitação real da etapa 8; essa validação continua pendente.
- Migração aditiva das tabelas existentes, estados da tentativa, evidências JSONB
  com medições/cobertura, isolamento por proprietário e revisão exata. Escritas
  serializadas, snapshots append-only e resultados terminais imutáveis.
- Repositório pronto para integração, sem ativar API/jobs ou propostas de correção.
  Ver [diagnosis-persistence.md](diagnosis-persistence.md).

- Guardar diagnóstico, saúde, incerteza, checks, medições, unidades, pares,
  cobertura e erros de ferramentas, ligados ao deployment e revisão exata.
- Acrescentar migrações e consultas com ownership, sem dar SQL livre ao modelo.
- Guardar apenas evidência tratada; não criar propostas de correção.
- Critério: consulta fiel do que foi executado e medido, pelo proprietário.

### 10. feature/diagnosis-workflow — implementação API/consumidor

- Consultas e criação/cancelamento autenticados, fila persistida e consumidor separado.
- Inventário de VMs fornecido pelo provisionador, nunca pelo cliente HTTP.
- Progresso por evidências, exclusão de pedidos ativos duplicados e recuperação
  de execuções interrompidas. Ver diagnosis-workflow.md.

### Âmbito da etapa 10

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

## Revisão aprovada — Skynet indisponível

A aceitação real da etapa 8 fica pendente e não bloqueia desenvolvimento, revisão
ou testes das restantes branches. Não substituir o fornecedor nem ativar fallback.
Mocks de SSH, embeddings e respostas LLM são exclusivos dos testes.

Ordem aprovada: fechar lacunas e testes do workflow no PR #99; criar
feature/diagnosis-rag-integration reutilizando o retrieval do Planner; criar
feature/diagnosis-knowledge-base para documentação específica; implementar UI
separadamente. Alterações existentes ficam nas branches/PRs correspondentes,
sem rebase nem force-push. Não declarar aceitação end-to-end sem VMs/Skynet reais.

## UI implementation

feature/diagnosis-ui adds /diagnosis backed by real authenticated endpoints,
manual deployment UUID selection, in-memory bearer token, progress/history,
cancellation, evidence/metrics and documentary references. No fake deployments
or diagnostic results. Build/lint/controlled API tests pass; browser review and
real laboratory acceptance remain pending. See diagnosis-ui.md.
