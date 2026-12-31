import { useCallback, useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import Icon from '../Icon.jsx'
import ProposalView from '../ProposalView.jsx'
import logo from '../../assets/logo.png'
import './chat.css'
import { useJobStatus } from '../../hooks/useJobStatus.js'
import { getConversation, getMessages } from '../../api/conversations.js'
import { getNetworkSpecVersion, createConfigGeneration } from '../../api/networkSpecs.js'
import { downloadConfigGeneration } from '../../api/configurations.js'
import { retryJob } from '../../api/jobs.js'
import { approveNetworkSpec } from '../../api/networkSpecs.js'
import { createDeployment, listDeployments } from '../../api/deployments.js'
import { ConfirmDialog } from '../Modal.jsx'
import DeploymentView from '../deployment/DeploymentView.jsx'
import { planChanges } from '../../utils/planChanges.js'

const steps = ['Describe', 'Review & confirm', 'Save your network']

function plural(count, name) {
  return `${count} ${name}${count === 1 ? '' : 's'}`
}

function plmnText(plmn) {
  return `${plmn.mcc}/${plmn.mnc}`
}

// The tags show only what the plan chose; defaults are left out.
function getDnnTags(dnn) {
  return [
    dnn.ip_range && `Automatic IPs: ${dnn.ip_range.first_ip} to ${dnn.ip_range.last_ip}`,
    dnn.delay_ms && `${dnn.delay_ms} ms delay`,
    dnn.loss_percent && `${dnn.loss_percent}% loss`,
    dnn.smf && `SMF: ${dnn.smf}`,
    dnn.upf && `UPF: ${dnn.upf}`,
  ].filter(Boolean)
}

function getLimitTags({ downlink_mbps: down, uplink_mbps: up }) {
  if (down && down === up) return [`${down} Mbit/s per connection`]

  return [
    down && `${down} Mbit/s download per connection`,
    up && `${up} Mbit/s upload per connection`,
  ].filter(Boolean)
}

function getGroupTags(group) {
  const where = (name) => (group.dnn_names.length > 1 ? ` on ${name}` : '')

  return [
    ...getLimitTags(group),
    ...(group.fixed_ips ?? []).map((fixed) => `${group.count > 1 ? 'Fixed IPs from' : 'Fixed IP'} ${fixed.first_ip}${where(fixed.dnn_name)}`),
    group.own_key && 'Own SIM key',
    group.imei && `IMEI: ${group.imei}`,
    group.hide_imsi && 'IMSI hidden',
    ...(group.networks_behind ?? []).map((network) => `Network behind: ${network.subnet}${where(network.dnn_name)}`),
  ].filter(Boolean)
}

function getDnnRule(links) {
  if (!links) return null
  if (links.length === 0) return 'all DNNs blocked from each other'

  return `only ${links.map((link) => `${link.dnn_a} ↔ ${link.dnn_b}`).join(', ')} may talk`
}

function getInternetNote(dnns) {
  const count = dnns.filter((dnn) => dnn.nat).length

  if (count === 0) return 'no internet'
  return count === dnns.length ? 'with internet' : `internet on ${count} of ${dnns.length} DNNs`
}

function getCoreSection(spec) {
  const { core } = spec
  const refused = (core.refused_operators ?? []).map(plmnText).join(', ')
  const encryption = core.ciphering === 'NEA0' ? 'NEA0 (none)' : core.ciphering
  const notes = [
    core.tls && 'TLS',
    core.ciphering && (core.ciphering === 'NEA0' ? 'no encryption' : `encryption ${core.ciphering}`),
    core.integrity && `integrity ${core.integrity}`,
    core.network_name && `name "${core.network_name}"`,
    core.t3512_seconds && `T3512 ${core.t3512_seconds} s`,
    refused && `refuses ${refused}`,
  ].filter(Boolean)

  return {
    title: 'Core',
    note: notes.join(' · ') || 'default settings',
    rows: [
      ['Core network', core.profile],
      ['RAN simulator', [...new Set(spec.gnbs.map((gnb) => gnb.implementation))].join(', ')],
      ['Operator', plmnText(spec.plmn)],
      encryption && ['Encryption', encryption],
      core.integrity && ['Integrity', core.integrity],
      core.tls && ['TLS between core functions', 'enabled (except the SMF-UPF link)'],
      core.network_name && ['Network name', core.network_name],
      core.t3512_seconds && ['T3512 timer', `${core.t3512_seconds} s`],
      refused && ['Refused operators', refused],
    ].filter(Boolean).map(([name, text]) => ({ name, text })),
  }
}

// From the specs the chat already loaded; null = the previous version could not be loaded.
function getChanges(response, networkSpecs) {
  const { spec } = response
  if (spec.revision === 1) return undefined

  const previous = Object.values(networkSpecs).find(
    (item) => item?.id === response.id && item.spec.revision === spec.revision - 1
  )
  return previous ? planChanges(previous.spec, spec) : null
}

function networkSpecToProposal(response, changes) {
  const spec = response.spec
  const slicesById = new Map(spec.slices.map((slice) => [slice.id, slice]))
  const gnbPlmn = (gnb) => plmnText(gnb.plmn ?? spec.plmn)
  const gnbTac = (gnb) => gnb.tac ?? spec.tac
  const refused = new Set((spec.core.refused_operators ?? []).map(plmnText))
  const totalUEs = spec.ue_groups.reduce((total, group) => total + group.count, 0)
  const operators = [...new Set(spec.gnbs.map(gnbPlmn))]
  const tacs = [...new Set(spec.gnbs.map(gnbTac))]
  const vmText = (vm) => `${vm.vcpu_count} vCPU, ${vm.memory_mib / 1024} GiB RAM, ${vm.disk_mib / 1024} GiB disk`

  return {
    title: spec.name,
    changes,
    summary: [
      `Revision ${spec.revision}`,
      plural(spec.gnbs.length, 'gNB'),
      plural(totalUEs, 'UE'),
      plural(spec.dnns.length, 'DNN'),
      plural(spec.slices.length, 'slice'),
      plural(spec.virtual_machines.length, 'VM'),
    ].join(' · '),
    sections: [
      {
        title: 'UEs',
        alwaysOpen: true,
        rows: spec.ue_groups.map((group) => {
          const gnb = spec.gnbs.find((item) => item.id === group.gnb_id) ?? spec.gnbs[0]

          return {
            name: `${group.count} × ${group.id}`,
            text: `${group.dnn_names.join(', ')}${spec.gnbs.length > 1 ? ` · ${gnb.id}` : ''}`,
            tags: getGroupTags(group),
            warning: refused.has(gnbPlmn(gnb)) && 'Refused by the core',
          }
        }),
      },
      {
        title: 'DNNs and slices',
        note: [
          getInternetNote(spec.dnns),
          getDnnRule(spec.dnn_links),
          spec.dnns.some((dnn) => dnn.delay_ms || dnn.loss_percent) && 'simulated delay or loss',
          (spec.slices.some((slice) => slice.amf) || spec.dnns.some((dnn) => dnn.smf || dnn.upf)) && 'own core functions',
        ].filter(Boolean).join(' · '),
        rows: spec.slices.flatMap((slice) => [
          {
            heading: true,
            name: `Slice ${slice.name}`,
            text: `SST ${slice.sst}${slice.sd ? `, SD ${slice.sd}` : ''}`,
            tags: slice.amf ? [`AMF: ${slice.amf}`] : [],
          },
          ...spec.dnns.filter((dnn) => dnn.slice_id === slice.id).map((dnn) => ({
            name: dnn.name,
            text: `${dnn.subnet} · ${dnn.nat ? 'with internet' : 'no internet'}`,
            tags: getDnnTags(dnn),
          })),
        ]),
      },
      {
        title: 'gNBs',
        note: [
          operators.length > 1 ? `${operators.length} operators` : `operator ${operators[0]}`,
          tacs.length > 1 ? `${tacs.length} areas` : `TAC ${tacs[0]}`,
        ].join(' · '),
        rows: spec.gnbs.map((gnb) => ({
          name: gnb.id,
          text: `Operator ${gnbPlmn(gnb)} · TAC ${gnbTac(gnb)}`,
          tags: spec.slices.length > 1 ? gnb.slice_ids.map((id) => `Slice ${slicesById.get(id)?.name ?? id}`) : [],
        })),
      },
      getCoreSection(spec),
      {
        title: plural(spec.virtual_machines.length, 'VM'),
        note: spec.virtual_machines.length === 1 ? vmText(spec.virtual_machines[0]) : '',
        rows: spec.virtual_machines.map((vm) => ({ name: vm.name, text: vmText(vm) })),
      },
    ],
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

// Proposals and deployments meet on spec id + version.
function specKey(specId, version) {
  return `${specId}:${version}`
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

function ChatPage() {
  const { id } = useParams()
  const {
    conversations,
    conversationsLoading,
    sendToBackend,
    addBackendMessages,
    networkSpecs,
    addNetworkSpecs,
    setConversationTitle,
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
  // Latest deployment per spec version, from the API: the card shows it after a reload, in any browser.
  const [deployments, setDeployments] = useState({})
  // Configs generated in this visit: message id -> generation id, and the ZIP download state.
  const [configsReady, setConfigsReady] = useState({})
  const [downloads, setDownloads] = useState({})
  const [deployConfirmation, setDeployConfirmation] = useState(null)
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

  // again: a new deployment of a proposal whose last deployment failed.
  function beginProposalOperation(message, kind, again = false) {
    const messageId = message.id
    const operations = proposalOperationsRef.current
    const deployed = Boolean(deployments[specKey(message.specId, message.specVersion)])

    if (operations[messageId] || configsReady[messageId] || (deployed && !again)) {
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
    if (!id) return

    let active = true

    listDeployments()
      .then((result) => {
        if (!active) return
        // The list is newest first: keep the first deployment of each spec version.
        const latest = {}
        for (const deployment of result) {
          const key = specKey(deployment.spec_id, deployment.version)
          latest[key] ??= deployment.id
        }
        setDeployments(latest)
      })
      .catch((error) => console.error('Failed to load deployments: ', error))

    return () => {
      active = false
    }
  }, [id])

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
  } = useJobStatus(activeJobId, activeJob?.attempt ?? 0)

  const {
    job: configJob,
    status: configJobStatus,
    error: configJobError,
  } = useJobStatus(configRequest?.jobId ?? null)

  useEffect(() => {
    const jobId = configRequest?.jobId
    const messageId = configRequest?.messageId

    if (!jobId || !messageId) return

    const operation = proposalOperationsRef.current[messageId]

    if (!operation || operation.kind !== 'configs' || operation.jobId !== jobId) return

    if (configJobStatus === 'failed') {
      finishProposalOperation(messageId, operation)
      return
    }

    if (configJobStatus !== 'succeeded' || downloadedConfigJobsRef.current.has(jobId)) return

    downloadedConfigJobsRef.current.add(jobId)
    finishProposalOperation(messageId, operation)

    const generationId = configJob?.generation_id

    if (!generationId) {
      setConfigRequest((current) =>
        current?.jobId === jobId ? { ...current, error: 'Generation ID not found.' } : current
      )
      return
    }

    setConfigsReady((current) => ({ ...current, [messageId]: generationId }))
    setConfigRequest(null)
    downloadZip(messageId, generationId)
  }, [configRequest?.jobId, configRequest?.messageId, configJobStatus, configJob?.generation_id, finishProposalOperation])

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

        // A first proposal renames the conversation; the sidebar shows it without a reload.
        getConversation(id)
          .then(({ title }) => active && setConversationTitle(id, title))
          .catch((error) => console.error('Failed to refresh the conversation title: ', error))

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
    setConversationTitle,
    planningResultRetry,
  ])

  useEffect(() => {
    pendingBackendId.current = null
  }, [id])

  const conversation = conversations.find((c) => c.id === id)
  const messages = conversation?.messages ?? []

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

  async function handleDeploy(message, again = false) {
    const operation = beginProposalOperation(message, 'deploy', again)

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

      setDeployments((current) => ({
        ...current,
        [specKey(message.specId, message.specVersion)]: result.deployment_id,
      }))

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
    const operation = beginProposalOperation(message, 'configs')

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

  async function downloadZip(messageId, generationId) {
    setDownloads((current) => ({ ...current, [messageId]: { state: 'downloading', error: null } }))

    try {
      await saveConfigurationZip(generationId)
      setDownloads((current) => ({ ...current, [messageId]: { state: 'started', error: null } }))
    } catch (error) {
      setDownloads((current) => ({
        ...current,
        [messageId]: { state: 'error', error: `Download failed (HTTP ${error.status ?? 'unknown'}).` },
      }))
    }
  }

  // Retry puts the same planning job back in the queue: the message is not sent twice.
  async function handleRetry() {
    setSendError('')

    try {
      await retryJob(activeJobId)
      setActiveJob((current) => ({ ...current, attempt: (current.attempt ?? 0) + 1 }))
    } catch (error) {
      setSendError(`Retry failed (HTTP ${error.status ?? 'unknown'}).`)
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
                            proposal={networkSpecToProposal(networkSpecs[m.id], getChanges(networkSpecs[m.id], networkSpecs))}
                            level={2}
                          />
                          <hr />
                          {deployments[specKey(m.specId, m.specVersion)] ? (
                            <DeploymentView
                              diagnostic
                              deploymentId={deployments[specKey(m.specId, m.specVersion)]}
                              onDeployAgain={() => setDeployConfirmation({ message: m, again: true })}
                            />
                          ) : configsReady[m.id] ? (
                            <div className="proposal-result">
                              <p className="deploy-success" role="status">
                                <Icon name="check" size={16} />
                                Configurations ready.
                              </p>
                              <p>snd-{configsReady[m.id]}.zip</p>
                              <button
                                type="button"
                                className="pill-btn pill-btn--soft"
                                onClick={() => downloadZip(m.id, configsReady[m.id])}
                                disabled={downloads[m.id]?.state === 'downloading'}
                              >
                                {downloads[m.id]?.state === 'downloading' ? 'Downloading...' : 'Download ZIP'}
                              </button>
                              {downloads[m.id]?.error && <p role="alert">{downloads[m.id].error}</p>}
                            </div>
                          ) : (
                            <div className="proposal-actions">
                              <button
                                type="button"
                                className="pill-btn pill-btn--deploy"
                                onClick={() => setDeployConfirmation({ message: m, again: false })}
                                disabled={Boolean(proposalBusy[m.id])}
                              >
                                {deployRequest?.messageId === m.id && deployRequest.loading
                                  ? 'Requesting...'
                                  : 'Deploy'}
                              </button>

                              <button
                                type="button"
                                className="pill-btn pill-btn--soft"
                                onClick={() => handleConfigsOnly(m)}
                                disabled={Boolean(proposalBusy[m.id])}
                              >
                                {configRequest?.messageId === m.id && configRequest.loading
                                  ? 'Requesting...'
                                  : 'Configs only'}
                              </button>
                            </div>
                          )}
                          {deployRequest?.messageId === m.id && deployRequest.error && (
                            <p role="alert">{deployRequest.error}</p>
                          )}
                          {deployRequest?.messageId === m.id && deployRequest.loading && (
                            <p role="status">Approving configuration and requesting deployment...</p>
                          )}
                          {!configsReady[m.id] && configRequest?.messageId === m.id && (
                            <p role="status">
                              {configRequest.error
                                ? configRequest.error
                                : configRequest.loading
                                  ? 'Requesting configuration files...'
                                  : configJobError
                                    ? `Job error: ${configJobError.message}`
                                    : configJobStatus === 'failed'
                                      ? 'Configuration generation failed.'
                                      : 'Generating configuration files...'}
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

                    <button
                      type="button"
                      className="pill-btn pill-btn--soft"
                      onClick={handleRetry}
                      disabled={plannerBusy}
                    >
                      Retry
                    </button>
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
                  const { message, again } = deployConfirmation
                  setDeployConfirmation(null)
                  handleDeploy(message, again)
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
