import { getDnnTags, getGroupTags, plmnText } from './proposal.js'

// A plan (NetworkSpec) as the boxes and lines of its network. The traffic of the UEs goes left to right:
// UE groups -> gNBs -> UPFs -> DNNs -> internet. The AMFs and SMFs, which only control it, are above the UPFs.
const SIZE = { ue: [230, 70], gnb: [160, 96], nf: [124, 70], upf: [140, 90], dnn: [280, 90], internet: [100, 56] }
const GAP = { ueGnb: 90, gnbCore: 120, coreDnn: 80, dnnInternet: 80, row: 18, nf: 12 }
const CORE = { padding: 22, stripTop: 44, stripHeight: 38, nfTop: 126, minWidth: 540 }
const PORT = 13
const LANE = 14

const OTHER_FUNCTIONS = [
  ['NRF', 'Where every function registers and finds the others'],
  ['SCP', 'Carries the messages between the functions'],
  ['NSSF', 'Picks the slice'],
  ['AUSF', 'Checks the SIM keys'],
  ['BSF', 'Finds the PCF of a connection'],
  ['UDM', 'Manages the subscribers'],
  ['PCF', 'Policies of the connections'],
  ['UDR', 'Reads the subscribers from the database'],
]

const unique = (items) => [...new Set(items)]
const sum = (items) => items.reduce((total, item) => total + item, 0)
const nfId = (kind, name) => `${kind}:${name ?? ''}`

function addToIp(ip, amount) {
  const number = ip.split('.').reduce((total, byte) => total * 256 + Number(byte), 0) + amount
  return [24, 16, 8, 0].map((bits) => Math.floor(number / 2 ** bits) % 256).join('.')
}

const range = (first, last) => (first === last ? first : `${first} to ${last}`)

// Same numbers as derive() in worker/config_generator: 1, 2, 3, ... across the groups, in the order of the plan.
function getImsis(spec, gnbOf) {
  let number = 1

  return new Map(spec.ue_groups.map((group) => {
    const { mcc, mnc } = gnbOf(group).plmn ?? spec.plmn
    const imsi = (n) => `${mcc}${mnc}${String(n).padStart(15 - mcc.length - mnc.length, '0')}`
    const first = number
    number += group.count
    return [group.id, [imsi(first), imsi(number - 1)]]
  }))
}

function getReachable(spec, name) {
  const others = spec.dnn_links
    ? spec.dnn_links.flatMap(({ dnn_a: a, dnn_b: b }) => (a === name ? [b] : b === name ? [a] : []))
    : spec.dnns.map((dnn) => dnn.name).filter((other) => other !== name)
  return others.join(', ') || 'none'
}

// The core never gives a fixed IP to another UE, also when it is inside the automatic range.
function getExceptFixed(spec, dnn) {
  const hasFixed = spec.ue_groups.some((group) => group.fixed_ips?.some((ips) => ips.dnn_name === dnn.name))
  return hasFixed ? ', except the fixed ones' : ''
}

function getAddresses(spec, group, dnn) {
  const fixed = group.fixed_ips?.find((item) => item.dnn_name === dnn.name)
  if (fixed) return range(fixed.first_ip, addToIp(fixed.first_ip, group.count - 1))
  return `automatic, ${dnn.ip_range ? range(dnn.ip_range.first_ip, dnn.ip_range.last_ip) : dnn.subnet}${getExceptFixed(spec, dnn)}`
}

function getGnb(spec, group) {
  return spec.gnbs.find((gnb) => gnb.id === group.gnb_id) ?? spec.gnbs[0]
}

export function networkDiagram(spec) {
  const slices = new Map(spec.slices.map((slice, index) => [slice.id, { ...slice, color: (index % 8) + 1 }]))
  const gnbOf = (group) => getGnb(spec, group)
  const plmnOf = (gnb) => plmnText(gnb.plmn ?? spec.plmn)
  const refusedOperators = new Set((spec.core.refused_operators ?? []).map(plmnText))
  const isRefused = (group) => refusedOperators.has(plmnOf(gnbOf(group)))
  const sliceText = ({ name, sst, sd }) => `${name} · SST ${sst}${sd ? `, SD ${sd}` : ''}`
  const names = (items) => unique(items).join(', ') || 'none'
  // An extra program can also be called "main".
  const isMainTaken = [...spec.slices, ...spec.dnns].some((item) => [item.amf, item.smf, item.upf].includes('main'))
  const nfName = (name) => name ?? (isMainTaken ? 'main (default)' : 'main')
  const nfNames = (items) => names(items.map(nfName))
  const imsis = getImsis(spec, gnbOf)
  const vmNames = new Map(spec.virtual_machines.map((vm) => [vm.id, vm.name]))
  const vmRow = (item) => (vmNames.size > 1 ? [['VM', vmNames.get(item.vm_id)]] : [])

  // Same order in neighbour columns, so that fewer lines cross.
  const groups = spec.gnbs.flatMap((gnb) => spec.ue_groups.filter((group) => gnbOf(group) === gnb))
  const upfs = unique(spec.dnns.map((dnn) => dnn.upf ?? null))
  const dnns = upfs.flatMap((upf) => spec.dnns.filter((dnn) => (dnn.upf ?? null) === upf))
  const amfs = unique(spec.slices.map((slice) => slice.amf ?? null))
  const smfs = unique(spec.dnns.map((dnn) => dnn.smf ?? null))

  const lines = []
  // One line for each `id`; `flows` are the connections (UE group + DNN) it carries.
  function addLine(id, kind, source, target, options = {}, flow) {
    let line = lines.find((item) => item.id === id)
    if (!line) lines.push(line = { id, kind, source, target, flows: [], ...options })
    if (flow) line.flows.push(flow)
  }

  for (const gnb of spec.gnbs) {
    for (const amf of amfs) {
      if (gnb.slice_ids.some((id) => (slices.get(id).amf ?? null) === amf)) {
        addLine(`n2:${gnb.id}:${amf ?? ''}`, 'n2', `gnb:${gnb.id}`, nfId('amf', amf), { lane: amfs.indexOf(amf) })
      }
    }
  }
  for (const smf of smfs) {
    for (const dnn of dnns.filter((item) => (item.smf ?? null) === smf)) {
      addLine(`n4:${smf ?? ''}:${dnn.upf ?? ''}`, 'n4', nfId('smf', smf), nfId('upf', dnn.upf), { lane: smfs.indexOf(smf), lanes: smfs.length })
    }
  }
  for (const group of groups) {
    const gnb = gnbOf(group)
    // The core turns them away when they register: they never get a connection.
    if (isRefused(group)) {
      addLine(`refused:${group.id}`, 'refused', `ue:${group.id}`, `gnb:${gnb.id}`, {}, `${group.id}>`)
      continue
    }
    for (const dnn of dnns.filter((item) => group.dnn_names.includes(item.name))) {
      const flow = `${group.id}>${dnn.name}`
      const { color } = slices.get(dnn.slice_id)
      addLine(`radio:${flow}`, 'radio', `ue:${group.id}`, `gnb:${gnb.id}`, { color }, flow)
      addLine(`n3:${gnb.id}:${dnn.upf ?? ''}:${dnn.slice_id}`, 'n3', `gnb:${gnb.id}`, nfId('upf', dnn.upf), { color }, flow)
    }
  }
  for (const dnn of dnns) {
    const { color } = slices.get(dnn.slice_id)
    // The last flow keeps the line of a DNN that no UE uses.
    const flows = [...groups.filter((group) => !isRefused(group) && group.dnn_names.includes(dnn.name)).map((group) => `${group.id}>${dnn.name}`), `>${dnn.name}`]
    for (const flow of flows) {
      addLine(`n6:${dnn.name}`, 'n6', nfId('upf', dnn.upf), `dnn:${dnn.name}`, { color }, flow)
      if (dnn.nat) addLine(`nat:${dnn.name}`, 'nat', `dnn:${dnn.name}`, 'internet', { color }, flow)
    }
  }
  for (const id of [...amfs.map((name) => nfId('amf', name)), ...smfs.map((name) => nfId('smf', name))]) {
    addLine(`sbi:${id}`, 'sbi', id, 'functions')
  }

  const from = (id) => lines.filter((line) => line.source === id && line.kind !== 'sbi')
  const to = (id) => lines.filter((line) => line.target === id)
  // Tall enough for the lines of its fuller side; the N4 ones enter the UPF on the right.
  const height = (kind, id) => {
    const n4 = to(id).filter((line) => line.kind === 'n4').length
    return Math.max(SIZE[kind][1], (Math.max(from(id).length + n4, to(id).length - n4) + 1) * PORT)
  }

  // A box and the ones it feeds share a block, as tall as the taller of the two.
  function getBlocks(owners, itemsOf, itemKind) {
    let top = 0
    const blocks = owners.map(({ id, kind }) => {
      const items = itemsOf(id)
      const own = height(kind, id)
      const itemHeight = SIZE[itemKind][1]
      const itemsHeight = items.length * (itemHeight + GAP.row) - GAP.row
      const total = Math.max(own, itemsHeight)
      const block = {
        id,
        height: own,
        y: top + (total - own) / 2,
        items: items.map((item, index) => ({ item, y: top + (total - itemsHeight) / 2 + index * (itemHeight + GAP.row) })),
      }
      top += total + GAP.row
      return block
    })
    return { blocks, height: top - GAP.row }
  }

  const left = getBlocks(spec.gnbs.map((gnb) => ({ id: `gnb:${gnb.id}`, kind: 'gnb' })), (id) => groups.filter((group) => `gnb:${gnbOf(group).id}` === id), 'ue')
  const right = getBlocks(upfs.map((upf) => ({ id: nfId('upf', upf), kind: 'upf' })), (id) => dnns.filter((dnn) => nfId('upf', dnn.upf) === id), 'dnn')

  const xGnb = SIZE.ue[0] + GAP.ueGnb
  const xCore = xGnb + SIZE.gnb[0] + GAP.gnbCore + amfs.length * LANE
  const nfCount = amfs.length + smfs.length
  const coreWidth = Math.max(CORE.minWidth, nfCount * (SIZE.nf[0] + GAP.nf) - GAP.nf + 2 * CORE.padding)
  const xUpf = xCore + coreWidth - CORE.padding - (smfs.length + 1) * LANE - SIZE.upf[0]
  const xDnn = xCore + coreWidth + GAP.coreDnn
  const nfBottom = CORE.nfTop + SIZE.nf[1]
  const yTraffic = nfBottom + (Math.max(amfs.length, smfs.length) + 1) * LANE + 30
  const trafficHeight = Math.max(left.height, right.height)
  const yLeft = yTraffic + (trafficHeight - left.height) / 2
  const yRight = yTraffic + (trafficHeight - right.height) / 2

  const boxes = []
  function addBox(id, kind, label, x, y, size, data) {
    boxes.push({ id, kind, label, x, y, width: size[0], height: size[1], ...data })
  }

  for (const { id, y, height: gnbHeight, items } of left.blocks) {
    const gnb = spec.gnbs.find((item) => `gnb:${item.id}` === id)
    const tac = gnb.tac ?? spec.tac
    addBox(id, 'gnb', 'gNB', xGnb, yLeft + y, [SIZE.gnb[0], gnbHeight], {
      title: gnb.id,
      notes: [`PLMN ${plmnOf(gnb)}`, `TAC ${tac}`],
      rows: [
        ['Operator (PLMN)', plmnOf(gnb)],
        ['Area (TAC)', String(tac)],
        ['Slices', names(gnb.slice_ids.map((sliceId) => slices.get(sliceId).name))],
        ['AMFs', nfNames(gnb.slice_ids.map((sliceId) => slices.get(sliceId).amf))],
        ['UE groups', names(items.map(({ item }) => item.id))],
        ...vmRow(gnb),
      ],
      warning: refusedOperators.has(plmnOf(gnb)) && 'Operator refused by the core',
    })
    for (const { item: group, y: groupY } of items) {
      const used = dnns.filter((dnn) => group.dnn_names.includes(dnn.name))
      addBox(`ue:${group.id}`, 'ue', 'UE group', 0, yLeft + groupY, SIZE.ue, {
        title: group.id,
        notes: [`${group.count} UE${group.count === 1 ? '' : 's'}`],
        refused: isRefused(group),
        rows: [
          ['UEs', String(group.count)],
          [group.count === 1 ? 'IMSI' : 'IMSIs', range(...imsis.get(group.id))],
          ...(isRefused(group) ? [['DNNs', names(group.dnn_names)]] : used.map((dnn) => [`IP on ${dnn.name}`, getAddresses(spec, group, dnn)])),
          ['Slices', names(used.map((dnn) => slices.get(dnn.slice_id).name))],
          ['gNB', gnb.id],
          ...vmRow(group),
        ],
        tags: getGroupTags(group),
        warning: isRefused(group) && 'Refused by the core',
      })
    }
  }

  amfs.forEach((name, index) => {
    const served = spec.slices.filter((slice) => (slice.amf ?? null) === name)
    addBox(nfId('amf', name), 'amf', 'AMF', xCore + CORE.padding + index * (SIZE.nf[0] + GAP.nf), CORE.nfTop, SIZE.nf, {
      title: nfName(name),
      notes: [],
      rows: [
        ['Job', 'Registers the UEs'],
        ['Slices', names(served.map((slice) => slice.name))],
        ['gNBs', names(spec.gnbs.filter((gnb) => served.some((slice) => gnb.slice_ids.includes(slice.id))).map((gnb) => gnb.id))],
      ],
    })
  })
  smfs.forEach((name, index) => {
    const served = dnns.filter((dnn) => (dnn.smf ?? null) === name)
    addBox(nfId('smf', name), 'smf', 'SMF', xCore + coreWidth - CORE.padding - SIZE.nf[0] - (smfs.length - 1 - index) * (SIZE.nf[0] + GAP.nf), CORE.nfTop, SIZE.nf, {
      title: nfName(name),
      notes: [],
      rows: [
        ['Job', 'Opens the connections and gives the IPs'],
        ['DNNs', names(served.map((dnn) => dnn.name))],
        ['UPFs', nfNames(served.map((dnn) => dnn.upf))],
      ],
    })
  })
  addBox('functions', 'functions', 'Core', xCore + CORE.padding, CORE.stripTop, [coreWidth - 2 * CORE.padding, CORE.stripHeight], {
    title: 'Other functions',
    notes: OTHER_FUNCTIONS.map(([name]) => name),
    rows: OTHER_FUNCTIONS,
  })

  for (const { id, y, height: upfHeight, items } of right.blocks) {
    const served = items.map(({ item }) => item)
    addBox(id, 'upf', 'UPF', xUpf, yRight + y, [SIZE.upf[0], upfHeight], {
      title: nfName(served[0].upf),
      notes: [],
      rows: [
        ['Job', 'Carries the traffic of the UEs'],
        ['DNNs', names(served.map((dnn) => dnn.name))],
        ['SMFs', nfNames(served.map((dnn) => dnn.smf))],
      ],
    })
    for (const { item: dnn, y: dnnY } of items) {
      const slice = slices.get(dnn.slice_id)
      addBox(`dnn:${dnn.name}`, 'dnn', 'DNN', xDnn, yRight + dnnY, SIZE.dnn, {
        title: dnn.name,
        color: slice.color,
        notes: [sliceText(slice), `${dnn.subnet}${dnn.nat ? '' : ' · no internet'}`],
        rows: [
          ['Subnet', dnn.subnet],
          ['Slice', sliceText(slice)],
          ['Internet', dnn.nat ? 'yes, through NAT' : 'no'],
          ...(dnns.length > 1 ? [['May talk to', getReachable(spec, dnn.name)]] : []),
          ['UE groups', names(groups.filter((group) => group.dnn_names.includes(dnn.name)).map((group) => group.id))],
        ],
        tags: getDnnTags(dnn, getExceptFixed(spec, dnn)),
      })
    }
  }

  const online = boxes.filter((box) => box.kind === 'dnn' && lines.some((line) => line.id === `nat:${box.title}`))
  if (online.length) {
    const y = sum(online.map((box) => box.y + box.height / 2)) / online.length - SIZE.internet[1] / 2
    addBox('internet', 'internet', '', xDnn + SIZE.dnn[0] + GAP.dnnInternet, y, SIZE.internet, {
      title: 'Internet', notes: [], rows: [['DNNs', names(online.map((box) => box.title))]],
    })
  }

  addPorts(boxes, lines)
  const core = { x: xCore, y: 0, width: coreWidth, height: yTraffic + trafficHeight + CORE.padding }

  return { boxes, lines, core, slices: [...slices.values()].map((slice) => ({ color: slice.color, text: sliceText(slice) })) }
}

// Where each line touches its two boxes: [side, distance from the top or the left].
function addPorts(boxes, lines) {
  const byId = new Map(boxes.map((box) => [box.id, box]))
  const order = new Map(boxes.map((box) => [box.id, box.y]))
  const isControl = (line) => line.kind === 'n2' || line.kind === 'n4'

  for (const box of boxes) {
    const sides = { left: [], right: [], bottom: [] }
    for (const line of lines) {
      if (line.kind === 'sbi') continue
      const up = box.kind === 'amf' || box.kind === 'smf'
      if (line.source === box.id) sides[up ? 'bottom' : 'right'].push([line, 'sourcePort', order.get(line.target)])
      if (line.target === box.id) sides[up ? 'bottom' : line.kind === 'n4' ? 'right' : 'left'].push([line, 'targetPort', order.get(line.source)])
    }
    for (const [side, ends] of Object.entries(sides)) {
      // All the lines of an AMF or an SMF share one point.
      if (side === 'bottom') {
        ends.forEach(([line, end]) => { line[end] = [side, box.width / 2] })
        continue
      }
      ends.sort((a, b) => isControl(b[0]) - isControl(a[0]) || a[2] - b[2])
      const step = Math.min(PORT, (box.height - PORT) / ends.length)
      ends.forEach(([line, end], index) => {
        line[end] = [side, box.height / 2 + (index - (ends.length - 1) / 2) * step]
      })
    }
  }

  const strip = byId.get('functions')
  for (const line of lines.filter((item) => item.kind === 'sbi')) {
    const box = byId.get(line.source)
    line.sourcePort = ['top', box.width / 2]
    line.targetPort = ['bottom', box.x + box.width / 2 - strip.x]
  }
}

// The boxes that a check of a deployment (snd-check) is about: the ones its target names.
function getCheckedBoxes({ name, target }, spec, groupOf) {
  if (name === 'nf_running' || name === 'tls') {
    const [, kind, extra] = target.match(/^(amf|smf|upf)(?:[:-](.+))?$/) ?? []
    return [kind ? nfId(kind, extra) : 'functions']
  }
  if (name === 'gnb_connected') return [`gnb:${target}`]
  if (name === 'subscribers') return ['functions']
  if (name === 'vm_internet') return ['internet']
  // The UPFs are the ones that need it.
  if (name === 'forwarding') return spec.dnns.map((dnn) => nfId('upf', dnn.upf))

  // An IMSI, a DNN, IMSI/DNN, or two of them: a->b.
  return (target ?? '').split('->').flatMap((end) => {
    const [first, second] = end.split('/')
    const group = groupOf(first)
    return [group && `ue:${group}`, ...(group ? [second] : [first]).filter(Boolean).map((dnn) => `dnn:${dnn}`)].filter(Boolean)
  })
}

// Box id -> { total, failed: the checks that failed }. The boxes that no check names are not there.
export function getCheckResults(spec, checks) {
  const imsis = [...getImsis(spec, (group) => getGnb(spec, group))]
  const groupOf = (imsi) => imsis.find(([, [first, last]]) => imsi.length === 15 && imsi >= first && imsi <= last)?.[0]
  const results = new Map()

  for (const check of checks) {
    for (const id of unique(getCheckedBoxes(check, spec, groupOf))) {
      if (!results.has(id)) results.set(id, { total: 0, failed: [] })
      const result = results.get(id)
      result.total += 1
      if (!check.passed) result.failed.push(check)
    }
  }
  return results
}

// What stays lit when a box is selected: the traffic that goes through it, and the control lines that touch it.
export function getLit({ lines }, selected) {
  const flows = new Set(lines.filter((line) => line.source === selected || line.target === selected).flatMap((line) => line.flows))
  const lit = lines.filter((line) => line.flows.some((flow) => flows.has(flow)) || line.source === selected || line.target === selected)

  return new Set([selected, ...lit.flatMap((line) => [line.id, line.source, line.target])])
}
