import { useEffect, useState } from 'react'
import { diagnosisRequest } from './api.js'
import './diagnosis.css'
import { evidenceSummary } from './summary.js'

const active = (row) => ['pending', 'running'].includes(row.status)
const labels = { pending: 'Na fila', running: 'Em execução', succeeded: 'Concluído', failed: 'Falha de execução', cancelled: 'Cancelado', healthy: 'Checks positivos', unhealthy: 'Falhas observadas', unknown: 'Não determinado', pass: 'Executado com sucesso', fail: 'Falha observada', unavailable: 'Indisponível', partial: 'Cobertura parcial', not_run: 'Não executado', not_applicable: 'Não aplicável' }

function DiagnosisDetails({ row }) {
  return <article className="diagnosis-result">
    <header><h2>Diagnóstico</h2><p>{labels[row.status] || row.status} · Revisão {row.spec_version}</p><small>{row.id}</small></header>
    <p>{row.result?.summary || 'O resultado final ainda não está disponível.'}</p>
    {row.result && <p><strong>Estado observado:</strong> {labels[row.result.health] || row.result.health}</p>}
    {row.result?.cause && <p><strong>Causa provável:</strong> {row.result.cause}<br /><small>Evidências: {row.result.cause_evidence_ids.join(', ')}</small></p>}
    {row.error_code && <p role="status">Execução terminada: {row.error_code}</p>}
    <p style={{ whiteSpace: 'pre-line' }}>{evidenceSummary(row.evidence)}</p>
    <details><summary>Ver detalhes dos testes</summary>
    <h3>Evidências e testes</h3>
    {!row.evidence.length && <p>Ainda não existem evidências recolhidas.</p>}
    {row.evidence.map(item => <section key={item.id} className="diagnosis-evidence">
      <h4>{item.id} · {item.tool}{item.vm_role ? ` · ${item.vm_role}` : ''}</h4>
      <p>{labels[item.result?.status] || 'Sem resultado normalizado'} — {item.result?.detail}</p>
      {item.result?.targets?.length > 0 && <p>Alvos: {item.result.targets.join(', ')}</p>}
      {item.result?.coverage && <p>Cobertura: {item.result.coverage.executed}/{item.result.coverage.requested} · {item.result.coverage.strategy}</p>}
      {item.result?.measurements?.length > 0 && <dl>{item.result.measurements.map(metric => <div key={metric.name}><dt>{metric.name}</dt><dd>{metric.value} {metric.unit}</dd></div>)}</dl>}
      <details><summary>Observação recolhida e métricas por par</summary><pre>{JSON.stringify(item.output, null, 2)}</pre></details>
    </section>)}
    </details>
    <details><summary>Abrir JSON completo</summary><pre>{JSON.stringify(row, null, 2)}</pre></details>
    <h3>Referências documentais</h3>
    {!row.result?.knowledge_sources?.length && <p>Não há fontes documentais neste resultado.</p>}
    {row.result?.knowledge_sources?.map(source => <details key={source.id}><summary>{source.id} · {source.source}{row.result.knowledge_reference_ids?.includes(source.id) ? ' · Citada' : ''}</summary><p>{source.content}</p></details>)}
    <p className="diagnosis-note">O estado cobre apenas os checks e os testes executados. Fontes documentais não são observações da rede. Não existem critérios de aceitação de desempenho configurados.</p>
  </article>
}

export default function DiagnosisPage() {
  const [deployment, setDeployment] = useState('')
  const [token, setToken] = useState('')
  const [connection, setConnection] = useState(null)
  const [rows, setRows] = useState([])
  const [selected, setSelected] = useState(null)
  const [peers, setPeers] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!connection) return
    const controller = new AbortController()
    let timer
    async function refresh() {
      setBusy(true)
      try {
        const data = await diagnosisRequest(`/deployments/${connection.deployment}/diagnoses`, connection.token, { signal: controller.signal })
        if (!Array.isArray(data)) throw new Error('Resposta inválida da API.')
        if (controller.signal.aborted) return
        setRows(data)
        setError('')
        if (data.some(active)) timer = setTimeout(refresh, 2000)
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason.message || 'Falha de ligação.')
      } finally { if (!controller.signal.aborted) setBusy(false) }
    }
    refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [connection, revision])

  function connect(event) {
    event.preventDefault()
    setRows([]); setSelected(null); setError('')
    setConnection({ deployment: deployment.trim(), token: token.trim() })
  }
  async function mutate(path, body) {
    setBusy(true); setError('')
    try {
      const row = await diagnosisRequest(path, connection.token, { method: 'POST', body })
      setSelected(row.id)
      setRevision(value => value + 1)
    } catch (reason) { setError(reason.message || 'Falha de ligação.') }
    finally { setBusy(false) }
  }
  const current = rows.find(row => row.id === selected) || rows[0]
  return <div className="diagnosis-page">
    <header><p className="diagnosis-eyebrow">Rede e VMs</p><h1>Diagnosis</h1><p>Consulte observações reais do deployment e acompanhe os testes pedidos.</p></header>
    <form className="diagnosis-connect" onSubmit={connect}>
      <label htmlFor="diagnosis-deployment">ID do deployment</label>
      <input id="diagnosis-deployment" required pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}" value={deployment} onChange={event => setDeployment(event.target.value)} placeholder="UUID do deployment" />
      <label htmlFor="diagnosis-token">Token de acesso da API</label>
      <input id="diagnosis-token" required type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} />
      <small>A sessão de demonstração não autentica na API. O token é mantido apenas em memória nesta página.</small>
      <button type="submit" disabled={busy}>Carregar diagnósticos</button>
    </form>
    {error && <p role="alert" className="diagnosis-error">{error}</p>}
    {connection && <section aria-label="Ações de diagnóstico" className="diagnosis-actions">
      <label><input type="checkbox" checked={peers} onChange={event => setPeers(event.target.checked)} /> Incluir ping inicial entre UEs</label>
      <button disabled={busy || rows.some(active)} onClick={() => mutate(`/deployments/${connection.deployment}/diagnoses`, { include_peer_checks: peers })}>Iniciar diagnóstico</button>
      <button disabled={busy} onClick={() => setRevision(value => value + 1)}>Atualizar</button>
      {current && active(current) && <button disabled={busy} onClick={() => mutate(`/diagnoses/${current.id}/cancel`)}>Cancelar diagnóstico</button>}
      <button disabled={busy} onClick={() => { setConnection(null); setToken(''); setRows([]); setSelected(null); setError('') }}>Desligar</button>
    </section>}
    <p role="status" aria-live="polite">{busy ? 'A comunicar com a API…' : connection ? `${rows.length} diagnóstico(s) carregado(s).` : 'Selecione um deployment para começar.'}</p>
    {connection && !busy && !rows.length && !error && <p>Ainda não existem diagnósticos para este deployment.</p>}
    {!!rows.length && <div className="diagnosis-grid"><nav aria-label="Histórico de diagnósticos"><h2>Histórico</h2><ul>{rows.map(row => <li key={row.id}><button aria-pressed={current?.id === row.id} onClick={() => setSelected(row.id)}>{labels[row.status] || row.status}<small>{new Date(row.created_at).toLocaleString('pt-PT')}</small></button></li>)}</ul></nav>{current && <DiagnosisDetails row={current} />}</div>}
  </div>
}
