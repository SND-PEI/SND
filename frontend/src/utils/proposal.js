// A plan (NetworkSpec) as the title, summary and sections that ProposalView shows.

function plural(count, name) {
  return `${count} ${name}${count === 1 ? '' : 's'}`
}

export function plmnText(plmn) {
  return `${plmn.mcc}/${plmn.mnc}`
}

// The tags show only what the plan chose; defaults are left out.
export function getDnnTags(dnn, exceptFixed = '') {
  return [
    dnn.ip_range && `Automatic IPs: ${dnn.ip_range.first_ip} to ${dnn.ip_range.last_ip}${exceptFixed}`,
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

export function getGroupTags(group) {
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

export function networkSpecToProposal(response, changes) {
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
