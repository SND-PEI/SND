import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import Icon from '../Icon.jsx'
import NetworkModal from '../NetworkModal.jsx'
import ProposalView, { KeyValueTable } from '../ProposalView.jsx'
import logo from '../../assets/logo.png'
import { useForm } from '../../utils/useForm.js'
import { validateProposal } from '../../utils/validation.js'
import {
  deploymentSteps,
  mockNetwork,
  mockProposal,
  proposalFields,
} from '../../data/mock.js'
import './chat.css'
import { useJobStatus } from '../../hooks/useJobStatus.js'
import { getMessages } from '../../api/conversations.js'
import { getNetworkSpecVersion, createConfigGeneration } from '../../api/networkSpecs.js'
import { downloadConfigGeneration } from '../../api/configurations.js'
import { approveNetworkSpec } from '../../api/networkSpecs.js'
import { createDeployment } from '../../api/deployments.js'

const steps = ['Describe', 'Review & confirm', 'Save your network']
const DEPLOY_STEP_MS = 900
const USE_BACKEND = import.meta.env.VITE_CHAT_BACKEND === 'true'
const actions = [
  { decision: 'deploy', label: 'Deploy', variant: 'deploy' },
  { decision: 'configs', label: 'Configs only', variant: 'soft' },
  { decision: 'refine', label: 'Refine', variant: 'soft' },
  { decision: 'cancel', label: 'Cancel', variant: 'outline' },
]

const decisionMessages = {
  deploy: 'You chose to deploy this configuration.',
  configs: 'Configuration files requested. In the full system, SND would generate them without deploying.',
  refine: "Sure. Tell me below what you'd like to change.",
  refined: 'Changes applied.',
  cancel: 'Proposal cancelled.',
}

function networkSpecToProposal(response) {
  const spec = response.spec

  const totalUEs = spec.ue_groups.reduce((total, group) => total + group.count, 0)

  return {
    title: spec.name,
    summary: `Proposed 5G network configuration (revision ${spec.revision}).`,
    sections: [
      {
        title: 'Network overview',
        rows: [
          ['Core Network', spec.core.profile],
          ['RAN Simulator', [...new Set(spec.gnbs.map((g) => g.implementation))].join(', ')],
          ['gNBs', String(spec.gnbs.length)],
          ['User equipment (UEs)', String(totalUEs)],
          ['Virtual machines', String(spec.virtual_machines.length)],
        ],
      },
      {
        title: 'Proposed network parameters',
        rows: [
          ['MCC', spec.plmn.mcc],
          ['MNC', spec.plmn.mnc],
          ['TAC', String(spec.tac)],
          ...spec.slices.map((slice) => [
            `Slice: ${slice.name}`,
            `SST ${slice.sst}${slice.sd ? `, SD ${slice.sd}` : ''}`
          ]),
          ...spec.dnns.map((dnn) => [
            `DNN: ${dnn.name}`,
            `${dnn.subnet} (NAT ${dnn.nat ? 'enabled' : 'disabled'})`,
          ]),
        ],
      },
      {
        title: 'Virtual machine resources',
        rows: spec.virtual_machines.map((vm) => [
          vm.name,
          `${vm.vcpu_count} vCPU, ${vm.memory_mib / 1024} GiB RAM, ${vm.disk_mib / 1024} GiB disk`
        ])
      }
    ]
  }
}

function ChatPage() {
  const { id } = useParams()
  const { conversations, pending, send, sendToBackend, addBackendMessages, decide, refine, deploy, markSaved, networks, user } =
    useOutletContext()
  const navigate = useNavigate()

  const bottomRef = useRef(null)
  const pendingBackendId = useRef(null)
  const fetchedMessagesForJobRef = useRef(null)
  const downloadedConfigJobsRef = useRef(new Set())

  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const [activeJob, setActiveJob] = useState(null)
  const [networkSpecs, setNetworkSpecs] = useState({})
  const [configRequest, setConfigRequest] = useState(null)
  const [deployRequest, setDeployRequest] = useState(null)
  const [cancelledProposalIds, setCancelledProposalIds] = useState([])
  const [refiningProposalId, setRefiningProposalId] = useState(null)

  const activeJobId = activeJob && activeJob.conversationId === id ? activeJob.jobId : null

  const {
    status: jobStatus,
    loading: jobLoading,
    error: jobError,
  } = useJobStatus(activeJobId)

  const {
    job: configJob,
    status: configJobStatus,
    loading: configJobLoading,
    error: configJobError,
  } = useJobStatus(configRequest?.jobId ?? null)

  useEffect(() => {
    const jobId = configRequest?.jobId

    if (!jobId || configJobStatus !== 'succeeded') return

    if (downloadedConfigJobsRef.current.has(jobId)) return
    downloadedConfigJobsRef.current.add(jobId)

    const generationId = configJob?.generation_id

    async function startDownload() {
      if (!generationId) {
        setConfigRequest((current) =>
          current?.jobId === jobId
            ? { ...current, downloadError: 'Generation ID not found' }
            : current
        )
        return
      }

      setConfigRequest((current) =>
        current?.jobId === jobId
          ? { ...current, downloadState: 'downloading', downloadingError: null }
          : current
      )

      try {
        const blob = await downloadConfigGeneration(generationId)
        const url = URL.createObjectURL(blob)

        const link = document.createElement('a')
        link.href = url
        link.download = `snd-${generationId}.zip`

        document.body.appendChild(link)
        link.click()
        link.remove()

        setTimeout(() => URL.revokeObjectURL(url), 1000)

        setConfigRequest((current) =>
          current?.jobId === jobId
            ? { ...current, downloadState: 'started' }
            : current
        )
      } catch (error) {
        setConfigRequest((current) =>
          current?.jobId === jobId
            ? { ...current, downloadState: 'error', downloadError: `Download failed (HTTP ${error.status ?? 'unknown'})` }
            : current
        )
      }
    }
    
    startDownload()
  }, [configRequest?.jobId, configJobStatus, configJob?.generation_id])

  useEffect(() => {
    if (!USE_BACKEND || !activeJobId || !id || jobStatus !== 'succeeded') return

    if (fetchedMessagesForJobRef.current === activeJobId) return

    fetchedMessagesForJobRef.current = activeJobId

    async function fetchMessages() {
      try {
        const result = await getMessages(id)

        addBackendMessages(id, result)

        for (const message of result) {
          if (
            message.sender === 'assistant' && message.spec_id && message.spec_version != null
          ) {
            const networkSpec = await getNetworkSpecVersion(
              message.spec_id,
              message.spec_version,
            )

            setNetworkSpecs((current) => ({
              ...current,
              [message.id]: networkSpec
            }))
          }
        }
      } catch (error) {
        console.error('Failed to fetch messages:', error)
      }
    }

    fetchMessages()
  }, [activeJobId, jobStatus, id, addBackendMessages])

  useEffect(() => {
    pendingBackendId.current = null
  }, [id])

  const conversation = conversations.find((c) => c.id === id)
  const messages = conversation?.messages ?? []
  const replying = pending.includes(id)
  const lastProposalId = messages.findLast((m) => m.proposal)?.id

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, replying])

  if (id && !conversation) return <Navigate to="/chat" replace />

  function saveDeployment(message, { name, description }) {
    const network = { ...mockNetwork, ...message.deployment.network }
    const index = messages.indexOf(message)
    const proposal = messages.slice(0, index).findLast((m) => m.proposal)?.proposal
    const networkId = networks.add({
      name: name.trim(),
      description: description.trim(),
      summary: network.summary,
      specs: network.specs,
      proposal: proposal ?? mockProposal,
      status: 'deployed',
      conversationId: id,
    })
    markSaved(id, message.id, networkId)
  }

  async function handleDeploy(message) {
    const confirmed = window.confirm(
      'Approve this network specification and request deployment?'
    )

    if (!confirmed) return

    setDeployRequest({ 
      messageId: message.id, 
      loading: true, 
      error: null,
      deploymentId: null,
      jobId: null,
    })

    try {
      await approveNetworkSpec(message.specId, message.specVersion)

      const result = await createDeployment(message.specId, message.specVersion)

      setDeployRequest({ 
        messageId: message.id, 
        loading: false, 
        error: null,
        deploymentId: result.deployment_id,
        jobId: result.job_id,
      })
    } catch (error) {
      setDeployRequest({ 
        messageId: message.id, 
        loading: false, 
        error: `Failed to request deployment (HTTP ${error.status ?? 'unknown'}).`,
        deploymentId: null,
        jobId: null,
      })
    }
  }

  async function handleConfigsOnly(message) {
    setConfigRequest({ messageId: message.id, loading: true, error: null, jobId: null })

    try {
      const result = await createConfigGeneration(message.specId, message.specVersion)
      setConfigRequest({ messageId: message.id, loading: false, error: null, jobId: result.job_id })
    } catch (error) {
      setConfigRequest({ messageId: message.id, loading: false, error: `Failed to request configurations (HTTP ${error.status ?? 'unknown'}).`, jobId: null })
    }

  }

  async function handleSend(text) {
    if (!USE_BACKEND) {
      const conversationId = send(id ?? null, text)
      if (!id) navigate(`/chat/${conversationId}`)

      setRefiningProposalId(null)
      return true
    }

    if (id && conversation?.source !== 'backend') {
      setSendError('This is a simulated conversation. Start a New Chat to use the backend.')
      return false
    }

    setSending(true)
    setSendError('')
    setActiveJob(null)

    try {
      const conversationId = id ?? pendingBackendId.current
      const result = await sendToBackend(conversationId, text)

      pendingBackendId.current = result.conversationId

      setActiveJob({
        conversationId: result.conversationId,
        jobId: result.jobId,
      })

      if (!id) navigate(`/chat/${result.conversationId}`)

      return true
    } catch (error) {
      if (error.conversationId) {
        pendingBackendId.current = error.conversationId
      }
      setSendError(
        error.status === 401 
          ? 'Authentication required to use backend'
          : error.status === 501
            ? 'This backend operation is not implemented yet (HTTP 501).'
            : 'Failed to send message. Please try again.')
      return false
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="chat-page" key={id ?? 'new'}>
      <div className="chat-subheader">
        <span>
          SND: Self Network Deployer <span className="tag">Preview</span>
        </span>
        <span className="chat-privacy">
          <Icon name="lock" size={12} />
          Your ideas, your workspace
        </span>
      </div>

      {!conversation ? (
        <section className="chat-hero">
          <img className="logo-badge" src={logo} alt="" width="56" height="56" />
          <p className="eyebrow">From an idea to a network plan</p>
          <h1>What kind of 5G network would you like to create?</h1>
          <p className="hero-text">
            Describe your network requirements in natural language, and I'll help you prepare a
            configuration plan.
          </p>
          <ol className="steps">
            {steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <Composer onSend={handleSend} disabled={sending} />
          {sendError && <p role="alert">{sendError}</p>}
          {!USE_BACKEND && <Footnote />}
        </section>
      ) : (
        <>
          <div className="chat-scroll">
            <h1 className="sr-only">{conversation.title}</h1>
            <div className="messages" role="log" aria-label="Conversation">
              {messages.map((m) =>
                m.role === 'user' ? (
                  <div key={m.id} className="message message--user">
                    <div className="user-bubble">{m.text}</div>
                    <span className="avatar avatar--sm">
                      {user?.email?.[0]?.toUpperCase() ?? '?'}
                    </span>
                  </div>
                ) : (
                  <AssistantMessage key={m.id} simulated={conversation?.source !== 'backend'}>
                    {m.role === 'assistant' && typeof m.text === 'string' ? (
                      networkSpecs[m.id] ? (
                        <article className="proposal">
                          <ProposalView
                            proposal={networkSpecToProposal(networkSpecs[m.id])}
                            level={2}
                          />
                          <hr />
                          {cancelledProposalIds.includes(m.id) ? (
                            <p className="decision">Proposal cancelled.</p>
                          ) : (
                            <>
                              <div className="proposal-actions">
                                <button
                                  type="button"
                                  className="pill-btn pill-btn--deploy"
                                  onClick={() => handleDeploy(m)}
                                  disabled={
                                    deployRequest?.messageId === m.id &&
                                    (deployRequest.loading || Boolean(deployRequest.jobId))
                                  }
                                >
                                  {deployRequest?.messageId === m.id && deployRequest.loading
                                    ? 'Requesting...'
                                    : 'Deploy'}
                                </button>

                                <button
                                  type="button"
                                  className="pill-btn pill-btn--soft"
                                  onClick={() => handleConfigsOnly(m)}
                                  disabled={configRequest?.messageId === m.id && configRequest.loading}
                                >
                                  {configRequest?.messageId === m.id && configRequest.loading
                                    ? 'Requesting...'
                                    : 'Configs only'}
                                </button>

                                <button
                                  type="button"
                                  className="pill-btn pill-btn--soft"
                                  onClick={() =>
                                    setRefiningProposalId((current) =>
                                      current === m.id ? null : m.id
                                    )
                                  }
                                >
                                  Refine
                                </button>

                                <button
                                  type="button"
                                  className="pill-btn pill-btn--outline"
                                  onClick={() =>
                                    setCancelledProposalIds((current) => [...current, m.id])
                                  }
                                  disabled={
                                    deployRequest?.messageId === m.id &&
                                    (deployRequest.loading || Boolean(deployRequest.jobId))
                                  }
                                >
                                  Cancel
                                </button>
                              </div>
                              {refiningProposalId === m.id && (
                                <p className="decision">
                                  Describe the changes you'd like to make in the chat below.
                                </p>
                              )}
                            </>
                          )}
                          {deployRequest?.messageId === m.id && (
                            <p role="status">
                              {deployRequest.error
                                ? deployRequest.error
                                : deployRequest.loading
                                  ? 'Approving configuration and requesting deployment...'
                                  : deployRequest.jobId
                                    ? 'Deployment requested successfully.'
                                    : ''}
                            </p>
                          )}
                          {configRequest?.messageId === m.id && (
                            <p role="status">
                              {configRequest.error || configRequest.downloadError
                                ? configRequest.error || configRequest.downloadError
                                : configRequest.loading
                                  ? 'Requesting configuration files...'
                                  : configJobError
                                    ? `Job error: ${configJobError.message}`
                                    : configJobLoading
                                      ? 'Checking generation status...'
                                      : configJobStatus === 'pending'
                                        ? 'Configuration generation queued...'
                                        : configJobStatus === 'running'
                                          ? 'Generating configuration files...'
                                          : configJobStatus === 'failed'
                                            ? 'Configuration generation failed.'
                                            : configRequest.downloadState === 'downloading'
                                              ? 'Downloading configuration files...'
                                              : configRequest.downloadState === 'started'
                                                ? 'Configuration ZIP download started.'
                                                : configJobStatus === 'succeeded'
                                                  ? 'Preparing configuration download...'
                                                  : configRequest.jobId
                                                    ? 'Configuration generation requested.'
                                                    : ''}
                            </p>
                          )}
                        </article>
                      ) : (
                        <p>{m.text}</p>
                      )
                    ) : m.deployment ? (
                      <Deployment
                        deployment={m.deployment}
                        savedNetwork={networks.networks.find(
                          (n) => n.id === m.deployment.savedNetworkId,
                        )}
                        onSave={(values) => saveDeployment(m, values)}
                      />
                    ) : (
                      <Proposal
                        proposal={m.proposal}
                        current={m.id === lastProposalId}
                        decision={m.decision}
                        onDecide={(decision) =>
                          decision === 'deploy' ? deploy(id, m.id) : decide(id, m.id, decision)
                        }
                        onRefine={(values) => refine(id, m.id, values)}
                      />
                    )}
                  </AssistantMessage>
                ),
              )}
              {replying && (
                <AssistantMessage>
                  <span className="typing" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                  <span className="sr-only">Assistant is typing…</span>
                </AssistantMessage>
              )}
              <div ref={bottomRef} />
            </div>
          </div>
          <div className="chat-dock">
            <Composer onSend={handleSend} disabled={replying || sending} />
            {sendError && <p role="alert">{sendError}</p>}
            {USE_BACKEND && activeJobId && (
              <p role="status">
                {jobError
                  ? `Job error: ${jobError.message}`
                  : jobLoading
                    ? 'Checking job status...'
                    : jobStatus === 'pending'
                      ? 'Request queued...'
                      : jobStatus === 'running'
                        ? 'Agent processing request...'
                        : jobStatus === 'succeeded'
                          ? 'Processing completed.'
                          : jobStatus === 'failed'
                            ? 'Processing failed.'
                            : 'Unknown job status.'}
              </p>
            )}
            {!USE_BACKEND && <Footnote />}
          </div>
        </>
      )}
    </div>
  )
}

function AssistantMessage({ children, simulated = true }) {
  return (
    <div className="message message--assistant">
      <div className="assistant-header">
        <img className="logo-badge" src={logo} alt="" width="22" height="22" />
        <strong>SND: Self Network Deployer</strong>
        {simulated && <span className="muted-small">Simulated response</span>}
      </div>
      <div className="assistant-body">{children}</div>
    </div>
  )
}

function Proposal({ proposal, current, decision, onDecide, onRefine }) {
  return (
    <article className="proposal">
      <span className="tag tag--pill" aria-hidden="true">
        {current ? 'Current proposal' : 'Previous proposal'}
      </span>
      <ProposalView
        proposal={proposal}
        level={2}
        status={current ? 'Current proposal' : 'Previous proposal'}
      />
      <hr />

      {decision === 'refine' && current ? (
        <RefineForm initialValues={proposal.values ?? mockProposal.values} onSubmit={onRefine} />
      ) : decision ? (
        <p className="decision">{decisionMessages[decision]}</p>
      ) : (
        current && (
          <div className="proposal-actions">
            {actions.map((a) => (
              <button
                key={a.decision}
                type="button"
                className={`pill-btn pill-btn--${a.variant}`}
                onClick={() => onDecide(a.decision)}
              >
                {a.label}
              </button>
            ))}
          </div>
        )
      )}

      <p className="muted-small">
        Demonstration only. No infrastructure or real configurations are created.
      </p>
    </article>
  )
}

function RefineForm({ initialValues, onSubmit }) {
  const { values, fieldProps, handleSubmit, setValue } = useForm(initialValues, validateProposal)

  function step(key, delta) {
    setValue(key, Math.max(1, (Number(values[key]) || 0) + delta))
  }

  return (
    <form className="refine" onSubmit={handleSubmit(onSubmit)} noValidate>
      <p className="refine-question">
        What would you like to change in this network configuration?
      </p>
      <p className="muted-small">
        Edit the fields directly, or send an instruction using the chat below. Changes are for
        demonstration only.
      </p>
      <div className="refine-grid">
        {proposalFields.map((f) => {
          const { error, ...inputProps } = fieldProps(f.key)
          const describedBy = `${f.key}-help${error ? ` ${f.key}-error` : ''}`
          const input = (
            <input
              {...inputProps}
              className="refine-input"
              type={f.type === 'number' ? 'number' : 'text'}
              min={f.type === 'number' ? 1 : undefined}
              aria-required="true"
              aria-invalid={Boolean(error)}
              aria-describedby={describedBy}
            />
          )

          return (
            <div key={f.key} className="refine-field">
              <label htmlFor={f.key}>{f.label}</label>
              {f.type === 'number' ? (
                <span className="refine-number">
                  {input}
                  <span className="refine-stepper">
                    <button
                      type="button"
                      aria-label={`Increase ${f.label}`}
                      onClick={() => step(f.key, 1)}
                    >
                      <Icon name="chevronUp" size={12} />
                    </button>
                    <button
                      type="button"
                      aria-label={`Decrease ${f.label}`}
                      onClick={() => step(f.key, -1)}
                    >
                      <Icon name="chevronDown" size={12} />
                    </button>
                  </span>
                </span>
              ) : (
                input
              )}
              <p id={`${f.key}-help`} className="refine-help">
                {f.help}
              </p>
              {error && (
                <p id={`${f.key}-error`} className="refine-error">
                  {error}
                </p>
              )}
            </div>
          )
        })}
      </div>
      <button type="submit" className="refine-submit">
        Apply Changes
      </button>
    </form>
  )
}

function Deployment({ deployment, savedNetwork, onSave }) {
  const [now, setNow] = useState(() => Date.now())
  const [saving, setSaving] = useState(false)
  const [justSaved, setJustSaved] = useState(false)
  const network = deployment.network ?? mockNetwork
  const ref = useRef(null)
  const savedLinkRef = useRef(null)
  const totalMs = deploymentSteps.length * DEPLOY_STEP_MS
  const done = now - deployment.startedAt >= totalMs
  const activeStep = Math.floor((now - deployment.startedAt) / DEPLOY_STEP_MS)

  useEffect(() => {
    if (done) {
      ref.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
      return
    }
    const interval = setInterval(() => setNow(Date.now()), 150)
    return () => clearInterval(interval)
  }, [done])

  useEffect(() => {
    if (justSaved && savedNetwork) savedLinkRef.current?.focus()
  }, [justSaved, savedNetwork])

  const status = !done
    ? deploymentSteps[activeStep]
    : justSaved && savedNetwork
      ? `Saved as “${savedNetwork.name}”.`
      : 'Network deployed successfully.'


  return (
    <>
      <p className="sr-only" role="status">
        {status}
      </p>
      <div aria-live="off">
        {done ? (
          <div className="deployment" ref={ref}>
            <p className="deploy-success">
              <Icon name="check" size={20} />
              Network deployed successfully!
            </p>
            <KeyValueTable rows={deployment.result} />
            {savedNetwork ? (
              <p className="saved-note">
                <Icon name="check" size={16} />
                Saved as “{savedNetwork.name}”.
                <Link to="/implementations" ref={savedLinkRef}>
                  View in Implementations
                </Link>
              </p>
            ) : (
              <button type="button" className="btn-save" onClick={() => setSaving(true)}>
                <Icon name="layers" size={20} />
                Save Network
              </button>
            )}
            {saving && (
              <NetworkModal
                title="Save Network"
                submitLabel="Save Network"
                initialValues={{ name: '', description: network.description }}
                summary={network.summary}
                onSubmit={(values) => {
                  onSave(values)
                  setSaving(false)
                  setJustSaved(true)
                }}
                onClose={() => setSaving(false)}
              />
            )}
          </div>
        ) : (
          <ol className="deploy-steps" aria-hidden="true">
            {deploymentSteps.map((step, i) => {
              const state = i < activeStep ? 'done' : i === activeStep ? 'active' : 'pending'
              return (
                <li key={step} className={`deploy-step deploy-step--${state}`}>
                  <span className="deploy-step-icon">
                    {state === 'done' && <Icon name="check" size={14} />}
                  </span>
                  {step}                </li>
              )
            })}
          </ol>
        )}
      </div>
    </>
  )
}

function Composer({ onSend, disabled }) {
  const [text, setText] = useState('')
  const textareaRef = useRef(null)
  const canSend = text.trim() && !disabled

  async function submit(e) {
    e.preventDefault()
    if (!canSend) return
    const success = await onSend(text.trim())
    if (success == false) return
    setText('')
    if (textareaRef.current) {
      textareaRef.current.style.height = ''
    }
  }

  function handleChange(e) {
    setText(e.target.value)
    e.target.style.height = 'auto'
    e.target.style.height = `${e.target.scrollHeight}px`
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
  }

  return (
    <form className="composer" onSubmit={submit}>
      <textarea
        ref={textareaRef}
        value={text}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        placeholder="Describe your 5G network..."
        aria-label="Message"
        rows={1}
        autoFocus
      />
      <div className="composer-footer">
        <span className="composer-hint">
          <Icon name="sparkle" size={14} />
          5G configuration assistant
        </span>
        <button type="submit" className="send-btn" disabled={!canSend} aria-label="Send message">
          <Icon name="arrowUp" size={18} />
        </button>
      </div>
    </form>
  )
}

function Footnote() {
  return (
    <p className="chat-footnote">
      A little conversation. A clearer configuration. All responses and network plans are
      simulated.
    </p>
  )
}

export default ChatPage
