import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../Icon.jsx'
import Modal, { ConfirmDialog } from '../Modal.jsx'
import { listDeployments, stopDeployment } from '../../api/deployments.js'
import DeploymentView from '../deployment/DeploymentView.jsx'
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

  // A deployment that ended without ever making a VM is not a network: not listed.
  const networks = deployments.filter((d) => !(['failed', 'stopped'].includes(d.status) && d.nodes.length === 0))
  const count = networks.length

  useEffect(() => {
    let active = true
    let timerId

    async function loadDeployments() {
      try {
        const result = await listDeployments()

        if (!active) return

        setDeployments(result)
        setDeploymentsError('')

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

  function createNetwork() {
    navigate('/chat')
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
          {networks.map((deployment) => (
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
              {['running', 'failed'].includes(deployment.status) && deployment.nodes.length > 0 && (
                <div className="impl-actions">
                  <button
                    type="button"
                    className="pill-btn pill-btn--danger"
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
                  onClick={() => setDialog({ type: 'deployment-details', deployment })}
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
          <DeploymentView deploymentId={dialog.deployment.id} />
        </Modal>
      )}
    </div>
  )
}

export default ImplementationsPage
