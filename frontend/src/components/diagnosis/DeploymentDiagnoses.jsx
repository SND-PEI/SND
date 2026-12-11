import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useSession } from '../../utils/useSession.js'
import { diagnosisRequest } from './api.js'

export default function DeploymentDiagnoses() {
  const { token } = useSession()
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    diagnosisRequest('/deployments', token, { signal: controller.signal })
      .then(data => {
        if (!Array.isArray(data)) throw new Error('Invalid deployment response.')
        if (!controller.signal.aborted) setRows(data)
      })
      .catch(reason => {
        if (!controller.signal.aborted) setError(reason.message)
      })
    return () => controller.abort()
  }, [token])

  return (
    <section aria-label="Deployed networks">
      <h2>Deployed networks</h2>
      {!token && <p><Link to="/login">Sign in</Link> to view your real deployments.</p>}
      {error && <p role="alert">{error}</p>}
      {token && !rows && !error && <p role="status">Loading deployments…</p>}
      {rows?.length === 0 && <p>No deployments yet.</p>}
      <ul>
        {rows?.map(row => (
          <li key={row.id}>
            <span>Deployment {row.id} · Revision {row.version} · {row.status} </span>
            <Link to={`/diagnosis?deployment=${encodeURIComponent(row.id)}`}>View diagnosis</Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
