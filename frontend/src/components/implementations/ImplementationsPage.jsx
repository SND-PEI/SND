import { useEffect, useState } from 'react'
import { useNavigate, useOutletContext } from 'react-router-dom'
import Icon from '../Icon.jsx'
import Modal, { ConfirmDialog } from '../Modal.jsx'
import { stopDeployment } from '../../api/deployments.js'
import { getNetworkSpecVersion } from '../../api/networkSpecs.js'
import SavedNetworks from './SavedNetworks.jsx'
import NetworkDiagram from '../NetworkDiagram.jsx'
import DeploymentView from '../deployment/DeploymentView.jsx'
import './implementations.css'

function formatDate(timestamp) {
  return new Date(timestamp).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
}

function DeploymentDiagram({ specId, version }) {
  const [spec, setSpec] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true

    getNetworkSpecVersion(specId, version)
      .then((response) => active && setSpec(response.spec))
      .catch((error) => active && setError(`Could not load the diagram (HTTP ${error.status ?? 'unknown'}).`))

    return () => {
      active = false
    }
  }, [specId, version])

  if (error) return <p role="alert">{error}</p>
  return spec ? <NetworkDiagram spec={spec} /> : <p role="status">Loading diagram…</p>
}

function ImplementationsPage() {
  const navigate = useNavigate()
  const [dialog, setDialog] = useState(null)
  const { networks, deploymentsLoading, deploymentsError, refreshDeployments } = useOutletContext()
  const [stoppingId, setStoppingId] = useState(null)
  const [stopError, setStopError] = useState('')

  const count = networks.length

  function createNetwork() {
    navigate('/chat')
  }

  async function handleStopDeployment(deployment) {
    setStoppingId(deployment.id)
    setStopError('')
    setDialog(null)

    try {
      await stopDeployment(deployment.id)
      await refreshDeployments()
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
          <p className="impl-subtitle">Your saved networks and the ones you deployed.</p>
        </div>
        <button type="button" className="impl-create" onClick={createNetwork}>
          <Icon name="plus" />
          New network request
        </button>
      </div>

      <SavedNetworks formatDate={formatDate} />

      <div className="impl-toolbar">
        <h2>
          Deployments <span className="impl-count">{count}</span>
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
          size="xl"
        >
          <DeploymentDiagram specId={dialog.deployment.spec_id} version={dialog.deployment.version} />
          <DeploymentView deploymentId={dialog.deployment.id} />
        </Modal>
      )}
    </div>
  )
}

export default ImplementationsPage
