import { useEffect, useRef, useState } from 'react'
import { diagnosisRequest } from './api.js'
import { compactDiagnosis } from './summary.js'
import Modal from '../Modal.jsx'
import Markdown from 'react-markdown'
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
  const reportBlob = useRef(null)
  const reportRequest = useRef(null)
  const [report, setReport] = useState({ loading: false, error: '', url: '', text: '', open: false })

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

  useEffect(() => () => {
    mutation.current?.abort()
    reportRequest.current?.abort()
    if (reportBlob.current) URL.revokeObjectURL(reportBlob.current)
  }, [])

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
  const compact = row?.result ? compactDiagnosis(row.result) : null

  function closeReport() {
    reportRequest.current?.abort()
    reportRequest.current = null
    setReport(current => ({ ...current, loading: false, open: false }))
  }

  async function openReport() {
    if (reportRequest.current) return
    const controller = new AbortController()
    reportRequest.current = controller
    setReport(current => ({ ...current, loading: true, error: '', open: true }))
    try {
      const blob = await diagnosisRequest(`/diagnoses/${row.id}/report`, { responseType: 'blob', signal: controller.signal })
      if (blob.type.split(';')[0] !== 'text/markdown') throw new Error('Invalid Markdown report.')
      const text = await blob.text()
      if (controller.signal.aborted) return
      if (reportBlob.current) URL.revokeObjectURL(reportBlob.current)
      const url = URL.createObjectURL(blob)
      reportBlob.current = url
      setReport({ loading: false, error: '', url, text, open: true })
    } catch (error) {
      if (!controller.signal.aborted) setReport({ loading: false, error: error.message, url: '', text: '', open: true })
    } finally {
      if (reportRequest.current === controller) reportRequest.current = null
    }
  }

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
        {compact && (
          <div className="diagnosis-brief">
            <p className={`diagnosis-health diagnosis-health--${compact.health}`}>
              <span className="diagnosis-health-dot" aria-hidden="true" />
              Network: <strong>{compact.health}</strong>
            </p>
            <p>{compact.health === 'unhealthy' && row.result.cause && <strong>Probable cause: </strong>}{compact.detail}</p>
          </div>
        )}
        {row && !active(row) && (
          <button type="button" className="diagnosis-report-button" onClick={openReport} disabled={report.loading}>
            <span aria-hidden="true">↗</span> {report.loading ? 'Preparing report…' : 'View report'}
            <span className="diagnosis-format-tag">MD</span>
          </button>
        )}
        {report.open && (
          <Modal title="Diagnosis report" onClose={closeReport} size="lg">
            {report.loading ? <p role="status">Loading report…</p> : report.error ? (
              <div role="alert"><p>{report.error}</p>
                <button type="button" className="btn-secondary" onClick={openReport}>Retry report</button>
              </div>
            ) : (
              <>
                <div className="diagnosis-report-actions">
                  <a className="btn-secondary" href={report.url} download={`snd-diagnosis-${row.id}.md`}>Download .md</a>
                </div>
                <article className="diagnosis-report-content">
                  <Markdown skipHtml components={{
                    a: ({ children }) => <span>{children}</span>,
                    img: () => null,
                    pre: ({ children }) => <details><summary>Technical details</summary><pre>{children}</pre></details>,
                  }}>{report.text}</Markdown>
                </article>
              </>
            )}
          </Modal>
        )}

      </div>
    </section>
  )
}
