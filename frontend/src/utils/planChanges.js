// What changed between two versions of a plan, field by field, for the proposal card.
// A field without a label or a formatter still shows, with its raw name and value.

const LISTS = [
  ['ue_groups', 'id', ''],
  ['dnns', 'name', 'DNN '],
  ['slices', 'id', 'Slice '],
  ['gnbs', 'id', 'gNB '],
  ['virtual_machines', 'id', 'VM '],
]

// Ids are not for the user, and the VM of each part follows from the number of VMs.
const HIDDEN = new Set(['schema_version', 'revision', 'id', 'vm_id'])

const LABELS = {
  name: 'Name',
  plmn: 'Operator',
  tac: 'TAC',
  dnn_links: 'DNNs that may talk',
  count: 'UEs',
  dnn_names: 'DNNs',
  gnb_id: 'gNB',
  downlink_mbps: 'Download limit',
  uplink_mbps: 'Upload limit',
  fixed_ips: 'Fixed IPs from',
  own_key: 'Own SIM key',
  imei: 'IMEI',
  imsis: 'IMSIs',
  hide_imsi: 'IMSI hidden',
  networks_behind: 'Networks behind',
  subnet: 'Subnet',
  nat: 'Internet',
  slice_id: 'Slice',
  ip_range: 'Automatic IPs',
  delay_ms: 'Delay',
  loss_percent: 'Loss',
  amf: 'AMF',
  smf: 'SMF',
  upf: 'UPF',
  sst: 'SST',
  sd: 'SD',
  slice_ids: 'Slices',
  vcpu_count: 'vCPU',
  memory_mib: 'RAM',
  disk_mib: 'Disk',
  ciphering: 'Encryption',
  integrity: 'Integrity',
  network_name: 'Network name',
  t3512_seconds: 'T3512 timer',
  tls: 'TLS between core functions',
  refused_operators: 'Refused operators',
}

const plmnText = (plmn) => `${plmn.mcc}/${plmn.mnc}`
const unit = (name) => (value) => (value == null ? 'none' : `${value}${name}`)
const gib = (value) => `${value / 1024} GiB`
const orText = (text) => (value) => value ?? text
// The order inside a list means nothing, so it is not a change.
const listText = (items = [], text = String) => items.map(text).sort().join(', ') || 'none'
const onDnn = (address) => (item) => `${item[address]} on ${item.dnn_name}`

const FORMATS = {
  plmn: plmnText,
  dnn_links: (links) => {
    if (!links) return 'all'
    return listText(links, (link) => [link.dnn_a, link.dnn_b].sort().join(' ↔ '))
  },
  dnn_names: (names) => listText(names),
  downlink_mbps: unit(' Mbit/s'),
  uplink_mbps: unit(' Mbit/s'),
  fixed_ips: (ips) => listText(ips, onDnn('first_ip')),
  imei: orText('default'),
  networks_behind: (networks) => listText(networks, onDnn('subnet')),
  ip_range: (range) => (range ? `${range.first_ip} to ${range.last_ip}` : 'whole subnet'),
  delay_ms: unit(' ms'),
  loss_percent: unit('%'),
  amf: orText('the main one'),
  smf: orText('the main one'),
  upf: orText('the main one'),
  sd: (sd) => sd?.toUpperCase() ?? 'none',
  memory_mib: gib,
  disk_mib: gib,
  ciphering: (value) => (!value || value === 'NEA0' ? 'NEA0 (none)' : value),
  integrity: orText('NIA2'),
  network_name: orText('Open5GS'),
  t3512_seconds: (value) => `${value ?? 540} s`,
  refused_operators: (plmns) => listText(plmns, plmnText),
}

function valueText(field, value) {
  if (FORMATS[field]) return String(FORMATS[field](value))
  if (value == null || value === false) return 'no'
  if (value === true) return 'yes'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

// As derive.py numbers them: in the order of the groups, so a change in one group can move the next ones.
function withImsis(spec) {
  let next = 1
  return spec.ue_groups.map((group) => {
    const { mcc, mnc } = spec.gnbs.find((gnb) => gnb.id === group.gnb_id)?.plmn ?? spec.plmn
    const imsi = (number) => `${mcc}${mnc}${String(number).padStart(15 - mcc.length - mnc.length, '0')}`
    const first = next
    next += group.count
    return { ...group, imsis: group.count > 1 ? `${imsi(first)} to ${imsi(next - 1)}` : imsi(first) }
  })
}

// Slice names instead of ids, and the value a gNB or UE group really uses when it has none of its own.
function readable(spec, sliceNames) {
  const groups = spec.ue_groups.map((group) => ({ ...group, gnb_id: group.gnb_id ?? spec.gnbs[0].id }))
  return {
    ...spec,
    dnns: spec.dnns.map((dnn) => ({ ...dnn, slice_id: sliceNames.get(dnn.slice_id) })),
    gnbs: spec.gnbs.map((gnb) => ({
      ...gnb,
      slice_ids: listText(gnb.slice_ids, (id) => sliceNames.get(id)),
      plmn: gnb.plmn ?? spec.plmn,
      tac: gnb.tac ?? spec.tac,
    })),
    ue_groups: withImsis({ ...spec, ue_groups: groups }),
  }
}

function compareFields(owner, before, after) {
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter((field) => !HIDDEN.has(field))
    .map((field) => {
      const label = LABELS[field] ?? field.replaceAll('_', ' ')
      return {
        name: owner ? `${owner} · ${label}` : label,
        before: valueText(field, before[field]),
        after: valueText(field, after[field]),
      }
    })
    .filter((change) => change.before !== change.after)
}

function compareLists(before, after, key, prefix) {
  const title = (item) => `${prefix}${item.name ?? item.id}`
  // Alone, a UE group's name could be anything; its fields already say "UEs", "DNNs"...
  const whole = (item) => (prefix ? title(item) : `UE group ${item.id}`)
  const old = new Map(before.map((item) => [item[key], item]))
  const kept = new Set(after.map((item) => item[key]))

  return [
    ...after.flatMap((item) =>
      old.has(item[key])
        ? compareFields(title(item), old.get(item[key]), item)
        : [{ name: whole(item), after: 'added' }]
    ),
    ...before.filter((item) => !kept.has(item[key])).map((item) => ({ name: whole(item), after: 'removed' })),
  ]
}

/** [{ name, before, after }]; an item that was added or removed has no `before`. */
export function planChanges(previous, current) {
  // The new names for both, so a renamed slice counts once and not again in each of its DNNs.
  const sliceNames = new Map([...previous.slices, ...current.slices].map((slice) => [slice.id, slice.name]))
  const names = [...sliceNames.values()]
  sliceNames.forEach((name, id) => names.filter((other) => other === name).length > 1 && sliceNames.set(id, `${name} (${id})`))
  const { core: coreBefore, ...before } = readable(previous, sliceNames)
  const { core: coreAfter, ...after } = readable(current, sliceNames)
  const lists = LISTS.flatMap(([field, key, prefix]) => {
    const changes = compareLists(before[field], after[field], key, prefix)
    delete before[field]
    delete after[field]
    return changes
  })

  return [...lists, ...compareFields('', before, after), ...compareFields('Core', coreBefore, coreAfter)]
}
