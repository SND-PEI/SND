import { useCallback, useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import Icon from '../Icon.jsx'
import ProposalView from '../ProposalView.jsx'
import logo from '../../assets/logo.png'
import './chat.css'
import { useJobStatus } from '../../hooks/useJobStatus.js'
import { getMessages } from '../../api/conversations.js'
import { getNetworkSpecVersion, createConfigGeneration } from '../../api/networkSpecs.js'
import { downloadConfigGeneration, getConfigGeneration } from '../../api/configurations.js'
import { approveNetworkSpec } from '../../api/networkSpecs.js'
import { createDeployment, listDeployments, getDeploymentChecks } from '../../api/deployments.js'
import { ConfirmDialog } from '../Modal.jsx'
import { getJobSteps } from '../../api/jobs.js'

const steps = ['Describe', 'Review & confirm', 'Save your network']

function networkSpecToProposal(response) {
  const spec = response.spec

  const slicesById = new Map(spec.slices.map((slice) => [slice.id, slice]))
  const dnnsByName = new Map(spec.dnns.map((dnn) => [dnn.name, dnn]))

  function getSliceLabel(sliceId) {
    const slice = slicesById.get(sliceId)

    if (!slice) return sliceId ?? 'Unknown'

    return `${slice.name} (SST ${slice.sst}${slice.sd ? `, SD ${slice.sd}`: ''})`
  }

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
            `Slice: ${getSliceLabel(dnn.slice_id)} | Subnet: ${dnn.subnet} | NAT: ${dnn.nat ? 'enabled' : 'disabled'}`,
          ]),
        ],
      },
      {
        title: 'UE groups',
        rows: spec.ue_groups.map((group) => {
          const firstDnn = dnnsByName.get(group.dnn_names[0])

          return [
            group.id,
            `${group.count} UEs | Slice: ${getSliceLabel(firstDnn?.slice_id)} | DNNs: ${group.dnn_names.join(', ')}`,
          ]
        }),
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

async function saveConfigurationZip(generationId) {
  const blob = await downloadConfigGeneration(generationId)
  const url = URL.createObjectURL(blob)

  const link = document.createElement('a')
  link.href = url
  link.download = `snd-${generationId}.zip`

  document.body.appendChild(link)
  link.click()
  link.remove()

  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function plannerJobStorageKey(userId, conversationId) {
  if (!userId || !conversationId) return null

  return `snd.planner-job:${userId}:${conversationId}`
}

function proposalStorageKey(userId, conversationId) {
  if (!userId || !conversationId) return null

  return `snd.proposals:${userId}:${conversationId}`
}

function readProposalRecords(userId, conversationId) {
  const key = proposalStorageKey(userId, conversationId)
  if (!key) return {}

  try {
    const records = JSON.parse(sessionStorage.getItem(key) ?? '{}')

    return records &&
      typeof records === 'object' &&
      !Array.isArray(records)
      ? records
      : {}
  } catch {
    return {}
  }
}

function saveProposalRecord(userId, conversationId, messageId, record) {
  const key = proposalStorageKey(userId, conversationId)
  if (!key) return

  const records = readProposalRecords(userId, conversationId)

  sessionStorage.setItem(
    key,
    JSON.stringify({
      ...records,
      [messageId]: record,
    })
  )
}

// Loads the specs of the assistant messages that have one and are not loaded yet.
// Failed loads come back as null, so the message shows an error instead of loading forever.
async function loadMissingSpecs(messages, loaded) {
  return Promise.all(
    messages
      .filter(
        (message) =>
          message.sender === 'assistant' &&
          message.spec_id &&
          message.spec_version != null &&
          !loaded[message.id]
      )
      .map(async (message) => {
        try {
          return [message.id, await getNetworkSpecVersion(message.spec_id, message.spec_version)]
        } catch (error) {
          console.error('Failed to load NetworkSpec: ', error)
          return [message.id, null]
        }
      })
  )
}

function DeploymentChecks({ deploymentId }) {
  const [result, setResult] = useState({
    deploymentId: null,
    items: [],
    error: null,
  })

  useEffect(() => {
    if (!deploymentId) return

    let active = true
    let timerId

    async function refreshChecks() {
      try {
        const items = await getDeploymentChecks(deploymentId)

        if (!active) return

        setResult({
          deploymentId,
          items,
          error: null,
        })
      } catch (error) {
        if (!active) return

        setResult((current) => ({
          deploymentId,
          items: current.deploymentId === deploymentId
            ? current.items
            : [],
          error: `Failed to load network checks (HTTP ${error.status ?? 'unknown'}).`,
        }))
      } finally {
        if (active) {
          timerId = setTimeout(refreshChecks, 5000)
        }
      }
    }

    refreshChecks()

    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [deploymentId])

  return (
    <div className="deployment-checks">
      <strong>Network checks</strong>

      {result.deploymentId !== deploymentId ? (
        <p>Loading network checks...</p>
      ) : result.error ? (
        <p role="alert">{result.error}</p>
      ) : result.items.length === 0 ? (
        <p>No network checks available yet.</p>
      ) : (
        <ul>
          {result.items.map((check, index) => (
            <li key={`${check.name}-${check.target ?? index}`}>
              <strong>{check.name}</strong>

              <p>Result: {check.passed ? 'Passed' : 'Failed'}</p>

              {check.target && (
                <p>Target: {check.target}</p>
              )}

              <p>{check.detail}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function DeploymentSteps({ jobId }) {
  const [result, setResult] = useState({
    jobId: null,
    items: [],
    error: null,
  })

  useEffect(() => {
    if (!jobId) return

    let active = true
    let timerId

    async function refreshSteps() {
      try {
        const items = await getJobSteps(jobId)

        if (!active) return

        setResult({
          jobId,
          items,
          error: null,
        })
      } catch (error) {
        if (!active) return

        setResult((current) => ({
          jobId,
          items: current.jobId === jobId ? current.items : [],
          error: `Failed to load deployment steps (HTTP ${error.status ?? 'unknown'}).`,
        }))
      } finally {
        if (active) {
          timerId = setTimeout(refreshSteps, 5000)
        }
      }
    }

    refreshSteps()

    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [jobId])

  return (
    <div className="deployment-steps">
      <strong>Deployment steps</strong>

      {result.jobId !== jobId ? (
        <p>Loading deployment steps...</p>
      ) : result.error ? (
        <p role="alert">{result.error}</p>
      ) : result.items.length === 0 ? (
        <p>No deployment steps available yet.</p>
      ) : (
        <ol>
          {result.items.map((step, index) => (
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
    </div>
  )
}

function DeploymentJobStatus({ jobId }) {
  const {
    status,
    loading,
    error,
  } = useJobStatus(jobId)

  return (
    <p role="status">
      {error
        ? `Failed to check deployment job: ${error.message}`
        : loading
          ? 'Checking deployment progress...'
          : status === 'pending'
            ? 'Deployment queued...'
            : status === 'running'
              ? 'Deploying network...'
              : status === 'succeeded'
                ? 'Deployment job completed.'
                : status === 'failed'
                  ? 'Deployment job failed. Check deployment details for errors.'
                  : 'Deployment job status unavailable.'}
    </p>
  )
}

function ChatPage() {
  const { id } = useParams()
  const {
    conversations,
    conversationsLoading,
    sendToBackend,
    addBackendMessages,
    networkSpecs,
    addNetworkSpecs,
    user,
  } = useOutletContext()
  const navigate = useNavigate()
  const userId = user?.id ?? user?.email

  const bottomRef = useRef(null)
  const pendingBackendId = useRef(null)
  const fetchedMessagesForJobRef = useRef(null)
  const downloadedConfigJobsRef = useRef(new Set())
  const proposalOperationsRef = useRef({})

  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const [activeJob, setActiveJob] = useState(null)
  // Latest specs for the loaders below, without re-running them when a spec arrives.
  const networkSpecsRef = useRef(networkSpecs)
  const [configRequest, setConfigRequest] = useState(null)
  const [deployRequest, setDeployRequest] = useState(null)
  const [proposalOutcomes, setProposalOutcomes] = useState({})
  const [deployConfirmation, setDeployConfirmation] = useState(null)
  const [deploymentInfo, setDeploymentInfo] = useState({})
  const [proposalBusy, setProposalBusy] = useState({})
  const [planningResultLoad, setPlanningResultLoad] = useState({
    key: null,
    loading: false,
    error: null,
  })

  const [planningResultRetry, setPlanningResultRetry] = useState(0)

  useEffect(() => {
    networkSpecsRef.current = networkSpecs
  }, [networkSpecs])

  function beginProposalOperation(messageId, kind) {
    const operations = proposalOperationsRef.current

    if (operations[messageId] || proposalOutcomes[messageId]) {
      return null
    }

    if (
      kind === 'configs' &&
      Object.values(operations).some((op) => op.kind === 'configs')
    ) {
      return null
    }

    const operation = {
      kind,
      conversationId: id,
      userId,
      jobId: null,
    }

    proposalOperationsRef.current = {
      ...operations,
      [messageId]: operation,
    }

    setProposalBusy((current) => ({
      ...current,
      [messageId]: kind,
    }))

    return operation
  }

  function isCurrentProposalOperation(messageId, operation) {
    return proposalOperationsRef.current[messageId] === operation
  }

  const finishProposalOperation = useCallback((messageId, operation) => {
    if (proposalOperationsRef.current[messageId] !== operation) return

    const updated = { ...proposalOperationsRef.current }
    delete updated[messageId]
    proposalOperationsRef.current = updated

    setProposalBusy((current) => {
      const next = { ...current }
      delete next[messageId]
      return next
    })
  }, [])

  useEffect(() => {
    if (!id || !userId) return

    let active = true

    Promise.resolve().then(() => {
      if (!active) return

      const records = readProposalRecords(userId, id)

      const cancelledOutcomes = Object.fromEntries(
        Object.entries(records)
          .filter(([, record]) => record?.outcome === 'cancelled')
          .map(([messageId]) => [messageId, 'cancelled'])
      )

      setProposalOutcomes(cancelledOutcomes)
    })

    return () => {
      active = false
    }
  }, [id, userId])

  useEffect(() => {
    if (!id || !userId) return

    let cancelled = false

    async function restoreConfigurations() {
      const records = readProposalRecords(userId, id)

      const savedConfigurations = Object.entries(records).filter(
        ([, record]) =>
          record?.outcome === 'configs_ready' &&
        typeof record.generationId === 'string'
      )

      for (const [messageId, record] of savedConfigurations) {
        try {
          const generation = await getConfigGeneration(record.generationId)

          if (cancelled) return

          if (
            generation.id !== record.generationId ||
            !generation.configurations?.length
          ) {
            continue
          }

          setProposalOutcomes((current) => ({
            ...current,
            [messageId]: 'configs_ready',
          }))

          setConfigRequest({
            messageId,
            generationId: record.generationId,
            jobId: null,
            loading: false,
            error: null,
            downloadState: 'started',
            downloadError: null,
          })
        } catch (error) {
          if (!cancelled) {
            console.error('Failed to restore configuration:', error)
          }
        }
      }
    }

    restoreConfigurations()

    return () => {
      cancelled = true
    }
  }, [id, userId])

  useEffect(() => {
    if (!id || !userId) return

    const records = readProposalRecords(userId, id)

    const savedDeployments = Object.entries(records).filter(
      ([, record]) =>
        record?.outcome === 'deployment_requested' &&
        typeof record.deploymentId === 'string'
    )

    if (savedDeployments.length === 0) return

    let cancelled = false

    async function restoreDeployments() {
      try {
        const deployments = await listDeployments()

        if (cancelled) return

        const deploymentsById = new Map(
          deployments.map((deployment) => [
            deployment.id,
            deployment,
          ])
        )

        const verifiedDeployments = savedDeployments
          .map(([messageId, record]) => ({
            messageId,
            record,
            deployment: deploymentsById.get(record.deploymentId),
          }))
          .filter(({ deployment }) => Boolean(deployment))

        if (verifiedDeployments.length === 0) return

        setProposalOutcomes((current) => ({
          ...current,
          ...Object.fromEntries(
            verifiedDeployments.map(({ messageId }) => [
              messageId,
              'deployment_requested',
            ])
          )
        }))

        setDeploymentInfo((current) => ({
          ...current,
          ...Object.fromEntries(
            verifiedDeployments.map(({ messageId, record, deployment }) => [
              messageId,
              {
                deploymentId: deployment.id,
                jobId: record.jobId ?? deployment.job_id,
                status: deployment.status,
              },
            ])
          ),
        }))

        const latest = verifiedDeployments.at(-1)

        if (latest.record.jobId) {
          setDeployRequest({
            messageId: latest.messageId,
            deploymentId: latest.deployment.id,
            jobId: latest.record.jobId,
            loading: false,
            error: null,
          })
        }

      } catch (error) {
        if (!cancelled) {
          console.error('Failed to restore deployments:', error)
        }
      }
    }

    restoreDeployments()

    return () => {
      cancelled = true
    }
  }, [id, userId])

  useEffect(() => {
    const key = plannerJobStorageKey(userId, id)

    if (!key) return

    const savedJobId = sessionStorage.getItem(key)

    if (!savedJobId) return

    let active = true

    Promise.resolve().then(() => {
      if (!active) return

      setActiveJob((current) =>
        current?.conversationId === id &&
        current.jobId === savedJobId
          ? current
          : { conversationId: id, jobId: savedJobId}
      )
    })

    return () => {
      active = false
    }
  }, [id, userId])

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
    const messageId = configRequest?.messageId

    if (!jobId || !messageId) return

    const operation = proposalOperationsRef.current[messageId]

    if (
      !operation ||
      operation.kind !== 'configs' ||
      operation.jobId !== jobId
    ) return

    if (configJobStatus === 'failed') {
      finishProposalOperation(messageId, operation)
      return
    }

    if (configJobStatus !== 'succeeded') return

    if (downloadedConfigJobsRef.current.has(jobId)) return

    const generationId = configJob?.generation_id

    if (!generationId) {
      setConfigRequest((current) =>
        current?.jobId === jobId
          ? { ...current, downloadError: 'Generation ID not found' }
          : current
      )

      finishProposalOperation(messageId, operation)
      return
    }

    downloadedConfigJobsRef.current.add(jobId)

    async function startDownload() {

      if (!isCurrentProposalOperation(messageId, operation)) return

      const savedRecord =
        operation.userId && operation.conversationId
          ? readProposalRecords(
              operation.userId,
              operation.conversationId
            )[messageId]
          : null

      if (savedRecord?.outcome === 'deployment_requested') {
        finishProposalOperation(messageId, operation)
        return
      }

      setConfigRequest((current) =>
        current?.jobId === jobId
          ? { ...current, generationId}
          : current
      )

      setProposalOutcomes((current) =>
        current[messageId] === 'deployment_requested'
          ? current
          : {
              ...current,
              [messageId]: 'configs_ready',
            }
      )

      if (messageId && operation.conversationId && operation.userId) {
        saveProposalRecord(
          operation.userId,
          operation.conversationId,
          messageId,
          {
            outcome: 'configs_ready',
            generationId,
          }
        )
      }

      setConfigRequest((current) =>
        current?.jobId === jobId
          ? { ...current, downloadState: 'downloading', downloadError: null }
          : current
      )

      try {
        await saveConfigurationZip(generationId)

        if (!isCurrentProposalOperation(messageId, operation)) return

        setConfigRequest((current) =>
          current?.jobId === jobId
            ? { ...current, downloadState: 'started' }
            : current
        )
      } catch (error) {
        if (!isCurrentProposalOperation(messageId, operation)) return

        setConfigRequest((current) =>
          current?.jobId === jobId
            ? { ...current, downloadState: 'error', downloadError: `Download failed (HTTP ${error.status ?? 'unknown'})` }
            : current
        )
      } finally {
         finishProposalOperation(messageId, operation)
      }
    }

    startDownload()
  }, [configRequest?.jobId, configRequest?.messageId, configJobStatus, configJob?.generation_id, id, userId, finishProposalOperation])

  useEffect(() => {
    if (!activeJobId || !id || jobStatus !== 'succeeded') return

    const key = `${id}:${activeJobId}`

    if (fetchedMessagesForJobRef.current === key) return

    let active = true

    async function fetchMessages() {
      try {
        const result = await getMessages(id)
        const specs = await loadMissingSpecs(result, networkSpecsRef.current)

        if (!active) return

        addNetworkSpecs(specs)
        addBackendMessages(id, result)

        // Only mark as completed after all requests succeed.
        fetchedMessagesForJobRef.current = key

        setPlanningResultLoad({
          key,
          loading: false,
          error: null,
        })
      } catch (error) {
        if (!active) return

        setPlanningResultLoad({
          key,
          loading: false,
          error: `Failed to load planning result (HTTP ${error.status ?? 'unknown'}).`,
        })
      }
    }

    setPlanningResultLoad({
      key,
      loading: true,
      error: null,
    })

    fetchMessages()

    return () => {
      active = false
    }
  }, [
    activeJobId,
    jobStatus,
    id,
    addBackendMessages,
    addNetworkSpecs,
    planningResultRetry,
  ])

  useEffect(() => {
    pendingBackendId.current = null
  }, [id])

  const conversation = conversations.find((c) => c.id === id)
  const messages = conversation?.messages ?? []
  const lastUserMessage = messages.findLast(
    (m) => m.role === 'user' && typeof m.text === 'string'
  )

  const plannerBusy =
    sending ||
    (Boolean(activeJobId) &&
      jobStatus !== 'succeeded' &&
      jobStatus !== 'failed')

  useEffect(() => {
    if (!id || !conversation?.id) return

    let active = true

    async function loadHistory() {
      try {
        const result = await getMessages(id)

        if (!active) return

        addBackendMessages(id, result)

        const specs = await loadMissingSpecs(result, networkSpecsRef.current)

        if (!active) return

        addNetworkSpecs(specs)
      } catch (error) {
        if (active) {
          console.error('Failed to load conversation history: ', error)
        }
      }
    }

    loadHistory()

    return () => {
      active = false
    }
  }, [id, conversation?.id, addBackendMessages, addNetworkSpecs])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, plannerBusy])

  if (id && !conversation) {
    if (conversationsLoading) {
      return <p role="status">Loading conversation...</p>
    }

    return <Navigate to ="/chat" replace />
  }

  async function handleDeploy(message) {
    const operation = beginProposalOperation(message.id, 'deploy')

    if (!operation) return

    setDeployRequest({
      messageId: message.id,
      loading: true,
      error: null,
      deploymentId: null,
      jobId: null,
    })

    try {
      await approveNetworkSpec(message.specId, message.specVersion)

      if (!isCurrentProposalOperation(message.id, operation)) return

      const result = await createDeployment(message.specId, message.specVersion)

      if (!isCurrentProposalOperation(message.id, operation)) return

      setDeployRequest({
        messageId: message.id,
        loading: false,
        error: null,
        deploymentId: result.deployment_id,
        jobId: result.job_id,
      })

      setProposalOutcomes((current) => ({
        ...current,
        [message.id]: 'deployment_requested',
      }))

      setDeploymentInfo((current) => ({
        ...current,
        [message.id]: {
          deploymentId: result.deployment_id,
          jobId: result.job_id,
          status: null,
        },
      }))

      if (userId && id && result.deployment_id) {
        saveProposalRecord(userId, id, message.id, {
          outcome: 'deployment_requested',
          deploymentId: result.deployment_id,
          jobId: result.job_id,
        })
      }

    } catch (error) {
      if (!isCurrentProposalOperation(message.id, operation)) return

      setDeployRequest({
        messageId: message.id,
        loading: false,
        error: `Failed to request deployment (HTTP ${error.status ?? 'unknown'}).`,
        deploymentId: null,
        jobId: null,
      })
    } finally {
      finishProposalOperation(message.id, operation)
    }
  }

  async function handleConfigsOnly(message) {
    const operation = beginProposalOperation(message.id, 'configs')

    if (!operation) return

    setConfigRequest({
      messageId: message.id,
      loading: true,
      error: null,
      jobId: null,
    })

    try {
      const result = await createConfigGeneration(
        message.specId,
        message.specVersion
      )

      if (!isCurrentProposalOperation(message.id, operation)) return

      operation.jobId = result.job_id

      setConfigRequest({
        messageId: message.id,
        loading: false,
        error: null,
        jobId: result.job_id,
      })
    } catch (error) {
      if (!isCurrentProposalOperation(message.id, operation)) return

      setConfigRequest({
        messageId: message.id,
        loading: false,
        error: `Failed to request configurations (HTTP ${error.status ?? 'unknown'}).`,
        jobId: null,
      })

      finishProposalOperation(message.id, operation)
    }
  }

  async function handleDownloadAgain(message) {
    if (
      configRequest?.messageId !== message.id ||
      !configRequest.generationId
    ) return

    const generationId = configRequest.generationId

    setConfigRequest((current) => ({
      ...current,
      downloadState: 'downloading',
      downloadError: null,
    }))

    try {
      await saveConfigurationZip(generationId)

      setConfigRequest((current) => ({
        ...current,
        downloadState: 'started',
      }))
    } catch (error) {
      setConfigRequest((current) => ({
        ...current,
        downloadState: 'error',
        downloadError: `Download failed (HTTP ${error.status ?? 'unknown'}).`,
      }))
    }
  }

  async function handleSend(text) {

    if (plannerBusy) return false

    setSending(true)
    setSendError('')
    setActiveJob(null)

    const previousKey = plannerJobStorageKey(userId, id)

    if (previousKey) {
      sessionStorage.removeItem(previousKey)
    }

    try {
      const conversationId = id ?? pendingBackendId.current
      const result = await sendToBackend(conversationId, text)

      pendingBackendId.current = result.conversationId

      setActiveJob({
        conversationId: result.conversationId,
        jobId: result.jobId,
      })

      const storageKey = plannerJobStorageKey(userId, result.conversationId)

      if(storageKey) {
        sessionStorage.setItem(storageKey, result.jobId)
      }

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
          <Composer onSend={handleSend} disabled={plannerBusy} />
          {sendError && <p role="alert">{sendError}</p>}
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
                  <AssistantMessage key={m.id}>
                    {m.role === 'assistant' && typeof m.text === 'string' ? (
                      networkSpecs[m.id] ? (
                        <article className="proposal">
                          <ProposalView
                            proposal={networkSpecToProposal(networkSpecs[m.id])}
                            level={2}
                          />
                          <hr />
                          {proposalOutcomes[m.id] === 'cancelled' ? (
                            <p className="decision" role="status">
                              Proposal cancelled.
                            </p>
                          ) : proposalOutcomes[m.id] === 'deployment_requested' ? (
                            <div className="proposal-result" role="status">
                              <p className="deploy-success">
                                <Icon name="check" size={16} />
                                Deployment request accepted.
                              </p>

                              {deploymentInfo[m.id]?.status && (
                                <p>
                                  Current deployment status: {deploymentInfo[m.id].status}
                                </p>
                              )}
                              {deploymentInfo[m.id]?.jobId && (
                                <DeploymentJobStatus jobId={deploymentInfo[m.id].jobId} />
                              )}
                              {deploymentInfo[m.id]?.jobId && (
                                <DeploymentSteps jobId={deploymentInfo[m.id].jobId} />
                              )}
                              {deploymentInfo[m.id]?.deploymentId && (
                                <DeploymentChecks
                                  deploymentId={deploymentInfo[m.id].deploymentId}
                                />
                              )}
                            </div>
                          ) : proposalOutcomes[m.id] === 'configs_ready' ? (
                            <div className="proposal-result">
                              <p className="deploy-success" role="status">
                                <Icon name="check" size={16} />
                                Configurations ready.
                              </p>

                              {configRequest?.messageId === m.id && configRequest.generationId && (
                                <>
                                  <p>snd-{configRequest.generationId}.zip</p>

                                  <button
                                    type="button"
                                    className="pill-btn pill-btn--soft"
                                    onClick={() => handleDownloadAgain(m)}
                                    disabled={configRequest.downloadState === 'downloading'}
                                  >
                                    {configRequest.downloadState === 'downloading'
                                      ? 'Downloading...'
                                      : 'Download ZIP'}
                                  </button>

                                  {configRequest.downloadError && (
                                    <p role="alert">{configRequest.downloadError}</p>
                                  )}
                                </>
                              )}
                            </div>
                          ) : (
                            <>
                              <div className="proposal-actions">
                                <button
                                  type="button"
                                  className="pill-btn pill-btn--deploy"
                                  onClick={() => setDeployConfirmation(m)}
                                  disabled={
                                    Boolean(proposalBusy[m.id]) ||
                                    (deployRequest?.messageId === m.id &&
                                      (deployRequest.loading || Boolean(deployRequest.jobId)))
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
                                  disabled={
                                    Boolean(proposalBusy[m.id]) ||
                                    (configRequest?.messageId === m.id && configRequest.loading)
                                  }
                                >
                                  {configRequest?.messageId === m.id && configRequest.loading
                                    ? 'Requesting...'
                                    : 'Configs only'}
                                </button>

                                <button
                                  type="button"
                                  className="pill-btn pill-btn--outline"
                                  onClick={() => {
                                    if (
                                      proposalOperationsRef.current[m.id] ||
                                      proposalOutcomes[m.id]
                                    ) return
     
                                    setProposalOutcomes((current) => ({
                                      ...current,
                                      [m.id]: 'cancelled',
                                    }))

                                    saveProposalRecord(userId, id, m.id, {
                                      outcome: 'cancelled',
                                    })
                                  }}
                                  disabled={
                                    Boolean(proposalBusy[m.id]) ||
                                    (deployRequest?.messageId === m.id &&
                                      (deployRequest.loading || Boolean(deployRequest.jobId))) ||
                                    (configRequest?.messageId === m.id &&
                                      (configRequest.loading ||
                                        (Boolean(configRequest.jobId) &&
                                        configJobStatus !== 'failed' &&
                                        !configJobError &&
                                        configRequest.downloadState !== 'error')
                                      )
                                    )
                                  }
                                >
                                  Cancel
                                </button>
                              </div>
                            </>
                          )}
                          {!proposalOutcomes[m.id] && deployRequest?.messageId === m.id && (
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
                          {!proposalOutcomes[m.id] && configRequest?.messageId === m.id && (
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
                      ) : m.specId ? (
                        <article className="proposal proposal--loading" role="status">
                          {networkSpecs[m.id] === null
                            ? 'Could not load this proposal.'
                            : 'Loading proposal…'}
                        </article>
                      ) : (
                        <p>{m.text}</p>
                      )
                    ) : null }
                  </AssistantMessage>
                ),
              )}
              {( plannerBusy) && (
                <AssistantMessage>
                  <span className="typing" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                  <span className="sr-only">Assistant is typing…</span>
                </AssistantMessage>
              )}
              {activeJobId && jobStatus === 'failed' && (
                <AssistantMessage>
                  <div role="alert">
                    <p>
                      <strong>Network planning failed</strong>
                    </p>
                    <p>
                      The agent couldn't process your request.
                      You can try again.
                    </p>

                    {lastUserMessage && (
                      <button
                        type="button"
                        className='pill-btn pill-btn--soft'
                        onClick={() => handleSend(lastUserMessage.text)}
                        disabled={plannerBusy}
                      >
                        Retry
                      </button>
                    )}
                  </div>
                </AssistantMessage>
              )}
              <div ref={bottomRef} />
            </div>
          </div>
          <div className="chat-dock">
            <Composer
              onSend={handleSend}
              disabled={ plannerBusy }
              placeholder={
                messages.some(
                  (m) => m.role === 'assistant' && (m.specId || networkSpecs[m.id])
                )
                  ? 'Describe what you want to change...'
                  : 'Describe your 5G network...'
              }
            />
            {sendError && <p role="alert">{sendError}</p>}
            {activeJobId && jobStatus !== 'failed' && (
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
            {activeJobId &&
              jobStatus === 'succeeded' &&
              planningResultLoad.key === `${id}:${activeJobId}` &&
              planningResultLoad.loading && (
                <p role="status">Loading planning result...</p>
              )}

            {activeJobId &&
              jobStatus === 'succeeded' &&
              planningResultLoad.key === `${id}:${activeJobId}` &&
              planningResultLoad.error && (
                <div>
                  <p role="alert">{planningResultLoad.error}</p>

                  <button
                    type="button"
                    className="pill-btn pill-btn--soft"
                    onClick={() => setPlanningResultRetry((current) => current + 1)}
                  >
                    Retry loading proposal
                  </button>
                </div>
              )}
            {deployConfirmation && (
              <ConfirmDialog
                title="Confirm deployment"
                message="Do you want to approve this network configuration and request deployment?"
                confirmLabel="Deploy network"
                onCancel={() => setDeployConfirmation(null)}
                onConfirm={() => {
                  const message = deployConfirmation
                  setDeployConfirmation(null)
                  handleDeploy(message)
                }}
              />
            )}
          </div>
        </>
      )}
    </div>
  )
}

function AssistantMessage({ children }) {
  return (
    <div className="message message--assistant">
      <div className="assistant-header">
        <img className="logo-badge" src={logo} alt="" width="22" height="22" />
        <strong>SND: Self Network Deployer</strong>
      </div>
      <div className="assistant-body">{children}</div>
    </div>
  )
}

function Composer({ onSend, disabled, placeholder = 'Describe your 5G network...' }) {
  const [text, setText] = useState('')
  const textareaRef = useRef(null)
  const canSend = text.trim() && !disabled

  async function submit(e) {
    e.preventDefault()
    if (!canSend) return
    const success = await onSend(text.trim())
    if (success === false) return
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
        disabled={disabled}
        placeholder={placeholder}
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

export default ChatPage
