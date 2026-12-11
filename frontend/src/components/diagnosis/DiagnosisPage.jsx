import { useEffect, useRef, useState } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { useSession } from '../../utils/useSession.js'
import { diagnosisRequest } from './api.js'
import { evidenceSummary } from './summary.js'
import './diagnosis.css'

const active = row => ['pending', 'running'].includes(row.status)
const labels = {
  pending: 'Queued', running: 'Running', succeeded: 'Completed', failed: 'Execution failed',
  healthy: 'Checks passed', unhealthy: 'Failures observed', unknown: 'Undetermined',
  pass: 'Completed', fail: 'Failed', unavailable: 'Unavailable', partial: 'Partial coverage',
  not_run: 'Not run', not_applicable: 'Not applicable',
}

function DiagnosisDetails({ row }) {
  return (
    <article className="diagnosis-result">
      <header>
        <h2>Diagnosis</h2>
        <p>{row.error_code === 'cancelled' ? 'Cancelled' : labels[row.status] || row.status} · Revision {row.spec_version}</p>
        <small>{row.id}</small>
      </header>
      <p>{row.result?.summary || 'The final result is not available yet.'}</p>
      {row.result && <p><strong>Observed health:</strong> {labels[row.result.health]}</p>}
      {row.result?.cause && (
        <p>
          <strong>Probable cause:</strong> {row.result.cause}
          <small>Evidence: {row.result.cause_evidence_ids.join(', ')}</small>
        </p>
      )}
      {row.error_code && <p role="status">Execution ended: {row.error_code}</p>}
      <p>Documentary search authorized: {row.with_rag ? 'Yes' : 'No'}</p>
      <p className="diagnosis-summary">{evidenceSummary(row.evidence)}</p>
      <details>
        <summary>View test details</summary>
        <h3>Evidence and tests</h3>
        {!row.evidence.length && <p>No evidence collected yet.</p>}
        {row.evidence.map(item => (
          <section key={item.id} className="diagnosis-evidence">
            <h4>{item.id} · {item.tool}{item.vm_role ? ` · ${item.vm_role}` : ''}</h4>
            <p>{labels[item.result?.status] || 'No normalized result'} — {item.result?.detail}</p>
            {item.result?.targets?.length > 0 && <p>Targets: {item.result.targets.join(', ')}</p>}
            {item.result?.coverage && (
              <p>Coverage: {item.result.coverage.executed}/{item.result.coverage.requested} · {item.result.coverage.strategy}</p>
            )}
            {item.result?.measurements?.length > 0 && (
              <dl>
                {item.result.measurements.map(metric => (
                  <div key={metric.name}><dt>{metric.name}</dt><dd>{metric.value} {metric.unit}</dd></div>
                ))}
              </dl>
            )}
            <details>
              <summary>Recorded observation and per-pair metrics</summary>
              <pre>{JSON.stringify(item.output, null, 2)}</pre>
            </details>
          </section>
        ))}
      </details>
      <details><summary>Open complete JSON</summary><pre>{JSON.stringify(row, null, 2)}</pre></details>
      <h3>Documentary references</h3>
      {!row.result?.knowledge_sources?.length && <p>No documentary sources in this result.</p>}
      {row.result?.knowledge_sources?.map(source => (
        <details key={source.id}>
          <summary>
            {source.id} · {source.source}{row.result.knowledge_reference_ids?.includes(source.id) ? ' · Cited' : ''}
          </summary>
          <p>{source.content}</p>
        </details>
      ))}
      <p className="diagnosis-note">
        Health covers only the executed checks and tests. Documentary sources are not network
        observations. No performance acceptance thresholds are configured.
      </p>
    </article>
  )
}

export default function DiagnosisPage() {
  const { token } = useSession()
  const [params] = useSearchParams()
  const [deployment, setDeployment] = useState(() => params.get('deployment') || '')
  const [deployments, setDeployments] = useState([])
  const [rows, setRows] = useState([])
  const [selected, setSelected] = useState(null)
  const [withRag, setWithRag] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const mutation = useRef(null)

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    diagnosisRequest('/deployments', token, { signal: controller.signal })
      .then(data => {
        if (!Array.isArray(data)) throw new Error('Invalid deployment response.')
        if (!controller.signal.aborted) setDeployments(data)
      })
      .catch(reason => {
        if (!controller.signal.aborted) setError(reason.message)
      })
    return () => controller.abort()
  }, [token])

  useEffect(() => {
    if (!token || !deployment) return
    const controller = new AbortController()
    let timer
    async function refresh() {
      setBusy(true)
      try {
        const data = await diagnosisRequest(`/deployments/${deployment}/diagnoses`, token, { signal: controller.signal })
        if (!Array.isArray(data)) throw new Error('Invalid diagnosis response.')
        if (controller.signal.aborted) return
        setRows(data)
        setError('')
        if (data.some(active)) timer = setTimeout(refresh, 2000)
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason.message || 'Connection failed.')
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }
    refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [token, deployment, revision])

  useEffect(() => () => mutation.current?.abort(), [token, deployment])

  async function mutate(path, body) {
    const controller = new AbortController()
    mutation.current = controller
    setBusy(true)
    setError('')
    try {
      const row = await diagnosisRequest(path, token, { method: 'POST', body, signal: controller.signal })
      if (controller.signal.aborted) return
      setSelected(row.id)
      setRevision(value => value + 1)
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason.message || 'Connection failed.')
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  if (!token) return <Navigate to="/login" state={{ from: '/diagnosis' }} replace />
  const current = rows.find(row => row.id === selected) || rows[0]
  const eligible = deployments.some(row => row.id === deployment && ['running', 'failed'].includes(row.status))
  return (
    <div className="diagnosis-page">
      <header>
        <p className="diagnosis-eyebrow">Network and VMs</p>
        <h1>Diagnosis</h1>
        <p>Inspect real deployment observations and follow requested tests.</p>
      </header>
      <div className="diagnosis-connect">
        <label htmlFor="diagnosis-deployment">Deployment</label>
        <select id="diagnosis-deployment" value={deployment} disabled={busy} onChange={event => {
          setDeployment(event.target.value)
          setRows([])
          setSelected(null)
          setError('')
        }}>
          <option value="">Choose a deployed network</option>
          {deployments.map(row => (
            <option key={row.id} value={row.id}>Revision {row.version} · {row.status} · {row.id}</option>
          ))}
        </select>
      </div>
      {error && <p role="alert" className="diagnosis-error">{error}</p>}
      {deployment && (
        <section aria-label="Diagnosis actions" className="diagnosis-actions">
          <label>
            <input type="checkbox" checked={withRag} disabled={busy} onChange={event => setWithRag(event.target.checked)} />
            Authorize documentary search (optional)
          </label>
          <button disabled={busy || !eligible || rows.some(active)} onClick={() =>
            mutate(`/deployments/${deployment}/diagnoses`, { with_rag: withRag })}>Start diagnosis</button>
          <button disabled={busy} onClick={() => setRevision(value => value + 1)}>Refresh</button>
          {current && active(current) && (
            <button disabled={busy} onClick={() => mutate(`/diagnoses/${current.id}/cancel`)}>Cancel diagnosis</button>
          )}
        </section>
      )}
      <p role="status" aria-live="polite">
        {busy ? 'Contacting the API…' : deployment ? `${rows.length} diagnosis result(s) loaded.` : 'Select a deployment to begin.'}
      </p>
      {deployment && !busy && !rows.length && !error && <p>No diagnoses for this deployment yet.</p>}
      {!!rows.length && (
        <div className="diagnosis-grid">
          <nav aria-label="Diagnosis history">
            <h2>History</h2>
            <ul>
              {rows.map(row => (
                <li key={row.id}>
                  <button aria-pressed={current?.id === row.id} onClick={() => setSelected(row.id)}>
                    {labels[row.status] || row.status}<small>{new Date(row.created_at).toLocaleString('en-GB')}</small>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          {current && <DiagnosisDetails row={current} />}
        </div>
      )}
    </div>
  )
}
