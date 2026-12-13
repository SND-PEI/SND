import { useEffect, useRef, useState } from 'react'
import { diagnosisRequest } from './api.js'
import { evidenceSummary } from './summary.js'
import './chat-diagnosis.css'

const active = row => row && ['pending', 'running'].includes(row.status)
const failures = {
  cancelled: 'Diagnostic cancelled.',
  timeout: 'The diagnostic timed out. You can request it again.',
  execution_failed: 'The diagnostic could not finish. You can request it again.',
}

export default function ChatDiagnosis({ deploymentId, available }) {
  const [state, setState] = useState({ row: null, loading: true, error: '' })
  const [submitting, setSubmitting] = useState(false)
  const [requestError, setRequestError] = useState('')
  const [revision, setRevision] = useState(0)
  const mutation = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function refresh() {
      try {
        const rows = await diagnosisRequest(`/deployments/${deploymentId}/diagnoses`, { signal: controller.signal })
        if (!Array.isArray(rows)) throw new Error('Invalid diagnostic response.')
        if (controller.signal.aborted) return
        const row = rows.find(active) || rows[0] || null
        setState({ row, loading: false, error: '' })
        if (active(row)) setRequestError('')
        if (active(row)) timer = setTimeout(refresh, 2000)
      } catch (error) {
        if (controller.signal.aborted) return
        setState(current => ({ ...current, loading: false, error: error.message }))
        if (![401, 403, 404].includes(error.status)) timer = setTimeout(refresh, 4000)
      }
    }
    refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [deploymentId, available, revision])

  useEffect(() => () => mutation.current?.abort(), [])

  async function start() {
    if (!available || state.loading || state.error || active(state.row) || mutation.current) return
    const controller = new AbortController()
    mutation.current = controller
    setSubmitting(true)
    setRequestError('')
    try {
      const row = await diagnosisRequest(`/deployments/${deploymentId}/diagnoses`, {
        method: 'POST', body: { with_rag: false }, signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setState({ row, loading: false, error: '' })
    } catch (error) {
      if (!controller.signal.aborted) {
        setRequestError(error.message)
      }
    } finally {
      if (!controller.signal.aborted) {
        mutation.current = null
        setSubmitting(false)
        // Also reconcile an ambiguous POST failure or an already-active attempt (409).
        setRevision(value => value + 1)
      }
    }
  }

  const { row, loading, error } = state
  if (!available && !row) return null
  const summary = row?.result?.summary
  // Raw check counts only as a fallback when a finished diagnosis has no summary; never while it is running.
  const observations = row && !summary && !active(row) ? evidenceSummary(row.evidence) : ''

  return (
    <section className="chat-diagnosis" aria-label="Deployment diagnostic">
      {available && (
        <button type="button" className="pill-btn pill-btn--soft" onClick={start}
          disabled={loading || submitting || Boolean(error) || Boolean(active(row))}>
          {submitting ? 'Requesting diagnostic…' : active(row) ? 'Diagnostic running…' : 'Diagnostic'}
        </button>
      )}
      {error && (
        <div role="alert">
          <p>{error}</p>
          <button type="button" className="pill-btn pill-btn--soft" onClick={() => {
            setState(current => ({ ...current, loading: true, error: '' }))
            setRevision(value => value + 1)
          }}>Retry status check</button>
        </div>
      )}
      {requestError && <p role="alert">{requestError}</p>}
      <div aria-live="polite" aria-busy={Boolean(active(row)) || submitting}>
        {active(row) && <p role="status">{row.status === 'pending' ? 'Diagnostic queued…' : 'Diagnosing the deployment…'}</p>}
        {row?.status === 'failed' && <p>{failures[row.error_code] || failures.execution_failed}</p>}
        {summary && (
          <div className="chat-diagnosis-text">
            <p><strong>Diagnosis</strong></p>
            {summary.split(/\n\s*\n/).map((paragraph, index) => <p key={index}>{paragraph}</p>)}
            {row.result.cause && <p><strong>Probable cause:</strong> {row.result.cause}</p>}
          </div>
        )}
        {observations && <p className="chat-diagnosis-text">{observations}</p>}
      </div>
    </section>
  )
}
