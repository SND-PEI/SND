import { useEffect, useState } from 'react'
import Icon from '../Icon.jsx'
import { ConfirmDialog } from '../Modal.jsx'
import NetworkDiagram from '../NetworkDiagram.jsx'
import { KeyValueTable } from '../ProposalView.jsx'
import { getDeployment, getDeploymentChecks, stopDeployment } from '../../api/deployments.js'
import { getJobSteps } from '../../api/jobs.js'
import ChatDiagnosis from '../diagnosis/ChatDiagnosis.jsx'
import { canDiagnoseDeployment } from '../diagnosis/summary.js'
import './deployment.css'

const POLL_MS = 3000
// Statuses that still change by themselves; the view stops polling on the others.
const MOVING = ['pending', 'deploying', 'stopping']

// The worker's phases, in order, with the text the user sees.
const DEPLOY_PHASES = [
  ['validate', 'Checking the plan'],
  ['vms', 'Creating the virtual machine'],
  ['core', 'Starting the 5G core'],
  ['gnb', 'Starting the gNB'],
  ['ues', 'Starting the UEs'],
  ['checks', 'Testing the network'],
]
const STOP_PHASES = [['stop', 'Deleting the virtual machines']]

const STEP_STATE = { succeeded: 'done', running: 'active', failed: 'failed' }

function formatTime(timestamp) {
  return new Date(timestamp).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// One known list of phases; phases the worker has not reached yet show as pending.
function Steps({ phases, steps }) {
  const byName = new Map(steps.map((step) => [step.name, step]))

  return (
    <ol className="deploy-steps">
      {phases.map(([name, label]) => {
        const step = byName.get(name)
        const state = STEP_STATE[step?.status] ?? 'pending'

        return (
          <li key={name} className={`deploy-step deploy-step--${state}`}>
            <span className="deploy-step-icon">
              {state === 'done' && <Icon name="check" size={14} />}
              {state === 'failed' && <Icon name="close" size={14} />}
            </span>
            <span>
              {label}
              {/* On the VM steps the error is only "Create VM"/"Find VM"; on the Ansible ones it names the failed task. */}
              {step?.error && !['validate', 'vms'].includes(name) && (
                <span className="deploy-step-error">Failed at: {step.error}</span>
              )}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

function Checks({ checks }) {
  const [showAll, setShowAll] = useState(false)
  const failed = checks.filter((check) => !check.passed)
  const shown = showAll ? checks : failed

  return (
    <div className="deploy-checks">
      <p className={failed.length ? 'deploy-checks-summary--bad' : 'deploy-checks-summary--ok'}>
        {checks.length - failed.length}/{checks.length} checks passed
      </p>

      {shown.length > 0 && (
        <ul>
          {shown.map((check, index) => (
            <li key={`${check.name}-${check.target ?? index}`}>
              <Icon name={check.passed ? 'check' : 'close'} size={14} />
              <strong>{check.name}</strong>
              {check.target && <span className="deploy-check-target">{check.target}</span>}
              <span className="deploy-check-detail">{check.detail}</span>
            </li>
          ))}
        </ul>
      )}

      <button type="button" className="deploy-link-btn" onClick={() => setShowAll((v) => !v)}>
        {showAll ? 'Hide passed checks' : 'Show all checks'}
      </button>
    </div>
  )
}

// Progress and result of one deployment: used in the chat card and in the Implementations details.
// onDeployAgain: shown after a failure (chat only).
// spec: its plan, to show the diagram with the result of the checks (Implementations only).
function DeploymentView({ deploymentId, spec, onDeployAgain, diagnostic = false }) {
  const [data, setData] = useState({ id: null, deployment: null, steps: [], checks: [], error: null })
  const [confirmStop, setConfirmStop] = useState(false)
  const [stopError, setStopError] = useState('')
  const [poll, setPoll] = useState(0)

  useEffect(() => {
    let active = true
    let timerId

    async function refresh() {
      try {
        const deployment = await getDeployment(deploymentId)
        const [steps, checks] = await Promise.all([
          deployment.job_id ? getJobSteps(deployment.job_id) : [],
          deployment.status === 'stopped' ? [] : getDeploymentChecks(deploymentId),
        ])
        if (!active) return
        setData({ id: deploymentId, deployment, steps, checks, error: null })
        if (MOVING.includes(deployment.status)) timerId = setTimeout(refresh, POLL_MS)
      } catch (error) {
        if (!active) return
        setData((current) => ({ ...current, error: `Could not load the deployment (HTTP ${error.status ?? 'unknown'}).` }))
        timerId = setTimeout(refresh, POLL_MS * 2)
      }
    }

    refresh()
    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [deploymentId, poll])

  if (data.id !== deploymentId) {
    return data.error ? <p role="alert">{data.error}</p> : <p role="status">Loading deployment…</p>
  }

  const { deployment, steps, checks } = data
  const { status, nodes } = deployment
  const vmRows = nodes.map((node) => [
    node.name,
    [node.vmid && `VM ${node.vmid}`, node.address, node.state].filter(Boolean).join(' · '),
  ])

  async function handleStop() {
    setConfirmStop(false)
    setStopError('')
    try {
      await stopDeployment(deploymentId)
      setPoll((n) => n + 1) // follow the stop until the VMs are gone
    } catch (error) {
      setStopError(`Could not stop the deployment (HTTP ${error.status ?? 'unknown'}).`)
    }
  }

  return (
    <div className="deployment-view">
      {spec && <NetworkDiagram spec={spec} checks={checks} />}
      {status === 'stopped' ? (
        <>
          <p className="deploy-title" role="status">
            Network stopped{deployment.stoppedAt && ` on ${formatTime(deployment.stoppedAt)}`}
          </p>
          {vmRows.length > 0 && <KeyValueTable rows={vmRows} />}
        </>
      ) : (
        <>
          <p className={`deploy-title deploy-title--${status}`} role="status">
            {status === 'running' && <><Icon name="check" size={16} /> Network running</>}
            {status === 'failed' && <><Icon name="close" size={16} /> Deployment failed</>}
            {status === 'pending' && 'Waiting for the worker…'}
            {status === 'deploying' && 'Deploying the network…'}
            {status === 'stopping' && 'Stopping the network…'}
          </p>

          <Steps phases={status === 'stopping' ? STOP_PHASES : DEPLOY_PHASES} steps={steps} />

          {deployment.error_lines.length > 0 && (
            <ul className="deploy-error-lines">
              {deployment.error_lines.map((line, i) => <li key={i}>{line}</li>)}
            </ul>
          )}

          {vmRows.length > 0 && <KeyValueTable rows={vmRows} />}
          {checks.length > 0 && <Checks checks={checks} />}

          {['running', 'failed'].includes(status) && (nodes.length > 0 || onDeployAgain) && (
            <div className="proposal-actions">
              {/* Stop only when there is a VM to delete. */}
              {nodes.length > 0 && (
                <button type="button" className="pill-btn pill-btn--danger" onClick={() => setConfirmStop(true)}>
                  Stop
                </button>
              )}
              {status === 'failed' && onDeployAgain && (
                <button type="button" className="pill-btn pill-btn--deploy" onClick={onDeployAgain}>
                  Deploy again
                </button>
              )}
            </div>
          )}
          {stopError && <p role="alert">{stopError}</p>}
        </>
      )}

      {diagnostic && (
        <ChatDiagnosis key={deploymentId} deploymentId={deploymentId} available={canDiagnoseDeployment(deployment)} />
      )}

      {confirmStop && (
        <ConfirmDialog
          title="Stop deployment?"
          message="This deletes the network's virtual machines. A stopped network cannot be restarted; deploy again to get a new one."
          confirmLabel="Stop deployment"
          danger
          onCancel={() => setConfirmStop(false)}
          onConfirm={handleStop}
        />
      )}
    </div>
  )
}

export default DeploymentView
