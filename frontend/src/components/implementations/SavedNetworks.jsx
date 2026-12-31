import { useState } from 'react'
import { useNavigate, useOutletContext } from 'react-router-dom'
import Icon from '../Icon.jsx'
import Modal, { ConfirmDialog } from '../Modal.jsx'
import NetworkDiagram from '../NetworkDiagram.jsx'
import ProposalView from '../ProposalView.jsx'
import DeploymentView from '../deployment/DeploymentView.jsx'
import { createDeployment } from '../../api/deployments.js'
import { approveNetworkSpec, getNetworkSpecVersion } from '../../api/networkSpecs.js'
import { deleteSavedNetwork } from '../../api/savedNetworks.js'
import { networkSpecToProposal } from '../../utils/proposal.js'

// The API refuses a second deployment of the same plan while one of these exists.
const ACTIVE = { pending: 'Deploying', deploying: 'Deploying', running: 'Running' }

function SavedNetworks({ formatDate }) {
  const navigate = useNavigate()
  const { saved, refreshSavedNetworks, networks, refreshDeployments } = useOutletContext()
  // { type: 'plan' | 'deploy' | 'deployment' | 'delete', network, ... }
  const [dialog, setDialog] = useState(null)
  // One action at a time: a late answer must not replace the dialog or the list of a newer one.
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function getActiveStatus(network) {
    const active = networks.find(
      (item) => item.spec_id === network.spec_id && item.version === network.version && ACTIVE[item.status]
    )
    return active && ACTIVE[active.status]
  }

  async function run(network, action, failure) {
    setBusy(true)
    setError('')

    try {
      await action()
    } catch (error) {
      setDialog(null)
      setError(`${failure} "${network.name}" (HTTP ${error.status ?? 'unknown'}).`)
    } finally {
      setBusy(false)
    }
  }

  function openPlan(network) {
    return run(network, async () => {
      const response = await getNetworkSpecVersion(network.spec_id, network.version)
      setDialog({ type: 'plan', network, spec: response.spec, proposal: networkSpecToProposal(response) })
    }, 'Could not open')
  }

  // The same revision again, without the Planner: the result is the same network.
  function deploy(network) {
    setDialog(null)
    return run(network, async () => {
      await approveNetworkSpec(network.spec_id, network.version)
      const { deployment_id: deploymentId } = await createDeployment(network.spec_id, network.version)
      setDialog({ type: 'deployment', network, deploymentId })
      await refreshDeployments()
    }, 'Could not deploy')
  }

  function remove(network) {
    setDialog(null)
    return run(network, async () => {
      await deleteSavedNetwork(network.id)
      await refreshSavedNetworks()
    }, 'Could not delete')
  }

  function changeInChat(network) {
    navigate(`/chat/${network.conversation_id}`, {
      state: { draft: `Starting from revision ${network.version}: ` },
    })
  }

  function renderDeployButton(network) {
    const active = getActiveStatus(network)

    return (
      <button
        type="button"
        className="pill-btn pill-btn--deploy"
        onClick={() => setDialog({ type: 'deploy', network })}
        disabled={Boolean(active) || busy}
      >
        {active ?? 'Deploy'}
      </button>
    )
  }

  return (
    <section>
      <div className="impl-toolbar">
        <h2>
          Saved networks <span className="impl-count">{saved.items.length}</span>
        </h2>
      </div>
      {error && <p role="alert">{error}</p>}
      {saved.error && <p role="alert">{saved.error}</p>}

      {saved.loading ? (
        <p role="status">Loading saved networks...</p>
      ) : saved.items.length === 0 ? (
        !saved.error && <p className="impl-subtitle">None yet. Use Save on a plan in the chat to keep it here.</p>
      ) : (
        <ul className="impl-grid">
          {saved.items.map((network) => (
            <li key={network.id} className="impl-card">
              <div className="impl-card-top">
                <span className="impl-icon">
                  <Icon name="bookmark" />
                </span>
                <span className="impl-status">Revision {network.version}</span>
                <button
                  type="button"
                  className="icon-btn impl-delete"
                  onClick={() => setDialog({ type: 'delete', network })}
                  disabled={busy}
                  aria-label={`Delete ${network.name}`}
                >
                  <Icon name="trash" size={16} />
                </button>
              </div>

              <h3>{network.name}</h3>
              <p className="impl-description">“{network.user_request}”</p>

              <div className="impl-actions">
                <button
                  type="button"
                  className="pill-btn pill-btn--soft"
                  onClick={() => openPlan(network)}
                  disabled={busy}
                >
                  Open
                </button>
                {renderDeployButton(network)}
              </div>
              <div className="impl-card-footer">
                <span>Saved {formatDate(network.savedAt)}</span>
              </div>
            </li>
          ))}
        </ul>
      )}

      {dialog?.type === 'plan' && (
        <Modal title={dialog.network.name} onClose={() => setDialog(null)} size="xl">
          <NetworkDiagram spec={dialog.spec} />
          <ProposalView proposal={dialog.proposal} />
          <div className="modal-footer">
            {dialog.network.conversation_id && (
              <button type="button" className="pill-btn pill-btn--soft" onClick={() => changeInChat(dialog.network)}>
                Change in the chat
              </button>
            )}
            {renderDeployButton(dialog.network)}
          </div>
        </Modal>
      )}
      {dialog?.type === 'deploy' && (
        <ConfirmDialog
          title="Deploy this network?"
          message={`This creates new virtual machines with the saved plan of "${dialog.network.name}", exactly as it is.`}
          confirmLabel="Deploy network"
          onCancel={() => setDialog(null)}
          onConfirm={() => deploy(dialog.network)}
        />
      )}
      {dialog?.type === 'deployment' && (
        <Modal title={dialog.network.name} onClose={() => setDialog(null)} size="lg">
          <DeploymentView deploymentId={dialog.deploymentId} />
        </Modal>
      )}
      {dialog?.type === 'delete' && (
        <ConfirmDialog
          title="Delete saved network?"
          message={`"${dialog.network.name}" leaves this list. Its conversation and its deployments stay.`}
          confirmLabel="Delete"
          danger
          onCancel={() => setDialog(null)}
          onConfirm={() => remove(dialog.network)}
        />
      )}
    </section>
  )
}

export default SavedNetworks
