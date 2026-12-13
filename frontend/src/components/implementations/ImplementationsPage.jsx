import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../Icon.jsx'
import Modal, { ConfirmDialog } from '../Modal.jsx'
import { listDeployments, getDeployment, getDeploymentChecks, stopDeployment } from '../../api/deployments.js'
import { getJobSteps } from '../../api/jobs.js'
import './implementations.css'

function formatDate(timestamp) {
  return new Date(timestamp).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
}

function ImplementationsPage() {
  const navigate = useNavigate()
  const [dialog, setDialog] = useState(null)
  const [deployments, setDeployments] = useState([])
  const [deploymentsLoading, setDeploymentsLoading] = useState(true)
  const [deploymentsError, setDeploymentsError] = useState('')
  const [stoppingId, setStoppingId] = useState(null)
  const [stopError, setStopError] = useState('')

  const count = deployments.length

  const detailsDeploymentId =
    dialog?.type === 'deployment-details'
      ? dialog.deployment.id
      : null

  const detailsJobId =
    dialog?.type === 'deployment-details'
      ? dialog.deployment.job_id
      : null

  useEffect(() => {
    let active = true
    let timerId

    async function loadDeployments() {
      try {
        const result = await listDeployments()

        if (!active) return

        setDeployments(result)
        setDeploymentsError('')

        setDialog((current) => {
          if (current?.type !== 'deployment-details') {
            return current
          }

          const updatedDeployment = result.find(
            (deployment) => deployment.id === current.deployment.id
          )

          if (!updatedDeployment) return current

          return {
            ...current,
            deployment: updatedDeployment,
          }
        })

      } catch (error) {
        if (!active) return

        setDeploymentsError(
          `Failed to load deployments (HTTP ${error.status ?? 'unknown'}).`
        )
      } finally {
        if (active) {
          setDeploymentsLoading(false)
          timerId = setTimeout(loadDeployments, 5000)
        }
      }
    }

    loadDeployments()

    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [])

  useEffect(() => {
    if (!detailsDeploymentId) return

    let active = true
    let timerId

    async function refreshChecksAndSteps() {
      const [checksResult, stepsResult] = await Promise.allSettled([
        getDeploymentChecks(detailsDeploymentId),
        detailsJobId ? getJobSteps(detailsJobId) : Promise.resolve([]),
      ])

      if (!active) return

      setDialog((current) => {
        if (
          current?.type !== 'deployment-details' ||
          current.deployment.id !== detailsDeploymentId ||
          current.deployment.job_id !== detailsJobId
        ) {
          return current
        }

        return {
          ...current,
          checks:
            checksResult.status === 'fulfilled'
              ? checksResult.value
              : current.checks,
          checksLoading: false,
          checksError:
            checksResult.status === 'fulfilled'
              ? null
              : 'Failed to refresh network checks.',
          steps:
            stepsResult.status === 'fulfilled'
              ? stepsResult.value
              : current.steps,
          stepsLoading: false,
          stepsError:
            stepsResult.status === 'fulfilled'
              ? null
              : 'Failed to refresh deployment steps.',
        }
      })

      timerId = setTimeout(refreshChecksAndSteps, 5000)
    }

    timerId = setTimeout(refreshChecksAndSteps, 5000)

    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [detailsDeploymentId, detailsJobId])

  function createNetwork() {
    navigate('/chat')
  }

  async function openDeploymentDetails(deployment) {
    setDialog({
      type: 'deployment-details',
      deployment,
      loading: true,
      error: null,
      checks: [],
      checksLoading: true,
      checksError: null,
      steps: [],
      stepsLoading: true,
      stepsError: null
    })

    try {
      const updatedDeployment = await getDeployment(deployment.id)

      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
            ...current,
            deployment: updatedDeployment,
            loading: false,
          }
          : current
      )
    } catch (error) {
      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
            ...current,
            loading: false,
            error: `Failed to refresh deployment (HTTP ${error.status ?? 'unknown'}).`
          }
          : current
      )
    }

    try {
      const checks = await getDeploymentChecks(deployment.id)

      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
              ...current,
              checks,
              checksLoading: false,
            }
          : current
      )
    } catch (error) {
      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
              ...current,
              checksLoading: false,
              checksError: `Failed to load checks (HTTP ${error.status ?? 'unknown'}).`,
            }
          : current
      )
    }
    if (!deployment.job_id) {
      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? { ...current, stepsLoading: false }
          : current
      )
      return
    }

    try {
      const steps = await getJobSteps(deployment.job_id)

      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
              ...current,
              steps,
              stepsLoading: false,
            }
          : current
      )
    } catch (error) {
      setDialog((current) =>
        current?.type === 'deployment-details' &&
        current.deployment.id === deployment.id
          ? {
              ...current,
              stepsLoading: false,
              stepsError: `Failed to load job steps (HTTP ${error.status ?? 'unknown'}).`,
            }
          : current
      )
    }
  }

  async function handleStopDeployment(deployment) {
    setStoppingId(deployment.id)
    setStopError('')
    setDialog(null)

    try {
      const result = await stopDeployment(deployment.id)

      setDeployments((current) =>
        current.map((item) =>
          item.id === deployment.id
            ? {
                ...item,
                status: 'stopping',
                job_id: result.job_id,
              }
            : item
        )
      )
    } catch (error) {
      setStopError(
        `Failed to request stop (HTTP ${error.status ?? 'unknown'}).`
      )
    } finally {
      setStoppingId(null)
    }
  }

  return (
    <div className="implementations">
      <div className="impl-header">
        <div>
          <p className="impl-eyebrow">Your network library</p>
          <h1>Implementations</h1>
          <p className="impl-subtitle">View and manage your saved 5G networks.</p>
        </div>
        <button type="button" className="impl-create" onClick={createNetwork}>
          <Icon name="plus" />
          New network request
        </button>
      </div>

      <div className="impl-toolbar">
        <h2>
          Your networks <span className="impl-count">{count}</span>
        </h2>
        <span className="impl-storage">Stored in SND backend</span>
      </div>
      {stopError && (
        <p role="alert">{stopError}</p>
      )}

      {deploymentsLoading ? (
        <p role="status">Loading deployments...</p>
      ) : deploymentsError ? (
        <p role="alert">{deploymentsError}</p>
      ) : count === 0 ? (
        <section className="impl-empty">
          <span className="impl-icon impl-icon--lg">
            <Icon name="layers" size={26} />
          </span>
          <h3>No deployments yet.</h3>
          <p>
            Start a conversation with the AI assistant to create
            and deploy your first 5G network.
          </p>
          <button
            type="button"
            className="impl-create"
            onClick={createNetwork}
          >
            <Icon name="plus" />
            New network request
          </button>
        </section>
      ) : (
        <ul className="impl-grid">
          {deployments.map((deployment) => (
            <li key={deployment.id} className="impl-card">
              <div className="impl-card-top">
                <span className="impl-icon">
                  <Icon name="network" />
                </span>

                <span className={`impl-status impl-status--${deployment.status}`}>
                  {deployment.status}
                </span>
              </div>

              <h3>{deployment.spec_name ?? 'Network'} · v{deployment.version}</h3>

              <p className="impl-description">
                Deployment {deployment.id.slice(0, 8)}
              </p>

              <dl className="impl-specs">
                <div>
                  <dt>Version</dt>
                  <dd>{deployment.version}</dd>
                </div>
                <div>
                  <dt>Virtual machines</dt>
                  <dd>{deployment.nodes.length}</dd>
                </div>
                <div>
                  <dt>Status</dt>
                  <dd>{deployment.status}</dd>
                </div>
              </dl>
              {['running', 'failed'].includes(deployment.status) && (
                <div className="impl-actions">
                  <button
                    type="button"
                    className="impl-btn"
                    onClick={() =>
                      setDialog({ type: 'stop-confirm', deployment })
                    }
                    disabled={stoppingId === deployment.id}
                  >
                    {stoppingId === deployment.id ? 'Requesting stop...' : 'Stop'}
                  </button>
                </div>
              )}
              <div className="impl-card-footer">
                <span>
                  {deployment.startedAt
                    ? `Started ${formatDate(deployment.startedAt)}`
                    : 'Not started yet'}
                </span>

                <button
                  type="button"
                  className="impl-details"
                  onClick={() => openDeploymentDetails(deployment)}
                >
                  View Details
                  <Icon name="chevronRight" size={14} />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <p className="impl-footnote">
        <Icon name="lock" size={12} />
        Deployment information is retrieved from the SND backend.
      </p>
      {dialog?.type === 'stop-confirm' && (
        <ConfirmDialog
          title="Stop deployment?"
          message="Stopping this deployment will delete its virtual machines and release its resources. A stopped network cannot be restarted; a new deployment will be required."
          confirmLabel="Stop deployment"
          danger
          onCancel={() => setDialog(null)}
          onConfirm={() => handleStopDeployment(dialog.deployment)}
        />
      )}
      {dialog?.type === 'deployment-details' && (
        <Modal
          title={`${dialog.deployment.spec_name ?? 'Network'} · v${dialog.deployment.version}`}
          onClose={() => setDialog(null)}
          size="lg"
        >
          {dialog.loading && (
            <p role="status">Loading latest deployment details...</p>
          )}

          {dialog.error && (
            <p role="alert">
              {dialog.error} Displaying last known data.
            </p>
          )}
          <p>
            <strong>Status:</strong> {dialog.deployment.status}
          </p>

          <p>
            <strong>Network:</strong> {dialog.deployment.spec_name ?? 'Unknown'}
          </p>

          <p>
            <strong>Version:</strong> {dialog.deployment.version}
          </p>

          <h3>Deployment progress</h3>
          {dialog.stepsLoading ? (
            <p role="status">Loading deployment steps...</p>
          ) : dialog.stepsError ? (
            <p role="alert">{dialog.stepsError}</p>
          ) : dialog.steps.length === 0 ? (
            <p>No deployment steps available yet.</p>
          ) : (
            <ol>
              {dialog.steps.map((step, index) => (
                <li key={`${step.name}-${index}`}>
                  <strong>{step.name}</strong>

                  <p>Status: {step.status}</p>

                  {step.error && (
                    <p role="alert">Error: {step.error}</p>
                  )}

                  {step.error_lines?.length > 0 && (
                    <ul>
                      {step.error_lines.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          )}

          <h3>Virtual machines</h3>

          {dialog.deployment.nodes.length === 0 ? (
            <p>No virtual machines created yet.</p>
          ) : (
            <ul>
              {dialog.deployment.nodes.map((node) => (
                <li key={`${node.type}-${node.name}-${node.vmid ?? 'none'}`}>
                  <strong>{node.name}</strong>
                  <p>Type: {node.type}</p>
                  <p>VM ID: {node.vmid ?? 'Not assigned'}</p>
                  <p>IP address: {node.address ?? 'Not assigned'}</p>
                  <p>State: {node.state}</p>
                </li>
              ))}
            </ul>
          )}

          <h3>Network checks</h3>

          {dialog.checksLoading ? (
            <p role="status">Loading network checks...</p>
          ) : dialog.checksError ? (
            <p role="alert">{dialog.checksError}</p>
          ) : dialog.checks.length === 0 ? (
            <p>No network checks available yet.</p>
          ) : (
            <ul>
              {dialog.checks.map((check, index) => (
                <li key={`${check.name}-${check.target ?? index}`}>
                  <strong>{check.name}</strong>
                  <p>Result: {check.passed ? 'Passed' : 'Failed'}</p>
                  {check.target && <p>Target: {check.target}</p>}
                  <p>{check.detail}</p>
                </li>
              ))}
            </ul>
          )}
        </Modal>
      )}
    </div>
  )
}

export default ImplementationsPage
