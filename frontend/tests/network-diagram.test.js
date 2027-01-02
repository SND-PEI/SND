import test from 'node:test'
import assert from 'node:assert/strict'
import { getCheckResults, getLit, networkDiagram } from '../src/utils/networkDiagram.js'

// Two gNBs, the second one of another operator; the factory slice has its own AMF, SMF and UPF.
function makeSpec(core = {}) {
  return {
    plmn: { mcc: '001', mnc: '01' },
    tac: 1,
    virtual_machines: [{ id: 'vm-1', name: 'VM' }],
    core,
    slices: [{ id: 'office', name: 'Office', sst: 1 }, { id: 'factory', name: 'Factory', sst: 2, amf: 'plant' }],
    dnns: [
      { name: 'internet', subnet: '192.168.100.0/24', nat: true, slice_id: 'office' },
      { name: 'control', subnet: '192.168.101.0/24', nat: false, slice_id: 'factory', smf: 'plant', upf: 'plant' },
    ],
    gnbs: [
      { id: 'main', slice_ids: ['office', 'factory'] },
      { id: 'partner', slice_ids: ['office'], plmn: { mcc: '999', mnc: '700' } },
    ],
    ue_groups: [
      { id: 'visitors', count: 2, dnn_names: ['internet'], gnb_id: 'partner' },
      { id: 'phones', count: 3, dnn_names: ['internet'], gnb_id: 'main' },
      { id: 'robots', count: 1, dnn_names: ['control'], gnb_id: 'main' },
    ],
  }
}

const boxesIn = (diagram, ids) => diagram.boxes.map((box) => box.id).filter((id) => ids.has(id)).sort()

test('the IMSIs of a group are the ones the deployed network gives its UEs', () => {
  const { boxes } = networkDiagram(makeSpec())
  const imsisOf = (id) => boxes.find((box) => box.id === `ue:${id}`).rows.find(([name]) => name.startsWith('IMSI'))[1]

  assert.equal(imsisOf('visitors'), '999700000000001 to 999700000000002')
  assert.equal(imsisOf('phones'), '001010000000003 to 001010000000005')
  assert.equal(imsisOf('robots'), '001010000000006')
})

test('a selected UE group lights up only its own path', () => {
  const diagram = networkDiagram(makeSpec())

  assert.deepEqual(boxesIn(diagram, getLit(diagram, 'ue:phones')), ['dnn:internet', 'gnb:main', 'internet', 'ue:phones', 'upf:'])
  assert.deepEqual(boxesIn(diagram, getLit(diagram, 'ue:robots')), ['dnn:control', 'gnb:main', 'ue:robots', 'upf:plant'])
})

test('a refused UE group has no traffic after its gNB', () => {
  const diagram = networkDiagram(makeSpec({ refused_operators: [{ mcc: '999', mnc: '700' }] }))

  assert.deepEqual(boxesIn(diagram, getLit(diagram, 'ue:visitors')), ['gnb:partner', 'ue:visitors'])
  assert.deepEqual(boxesIn(diagram, getLit(diagram, 'ue:phones')), ['dnn:internet', 'gnb:main', 'internet', 'ue:phones', 'upf:'])
})

test('the control lines join only the programs that talk to each other', () => {
  const linesOf = (kind) => networkDiagram(makeSpec()).lines.filter((line) => line.kind === kind).map((line) => `${line.source} ${line.target}`).sort()

  assert.deepEqual(linesOf('n2'), ['gnb:main amf:', 'gnb:main amf:plant', 'gnb:partner amf:'])
  assert.deepEqual(linesOf('n4'), ['smf: upf:', 'smf:plant upf:plant'])
})

test('a failed check marks only the boxes that its target names', () => {
  const results = getCheckResults(makeSpec(), [
    { name: 'nf_running', target: 'amf', passed: true },
    { name: 'nf_running', target: 'amf:plant', passed: true },
    { name: 'nf_running', target: 'upf:plant', passed: false },
    { name: 'nf_running', target: 'ausf', passed: true },
    { name: 'tls', target: 'amf-plant', passed: false },
    { name: 'gnb_connected', target: 'main', passed: true },
    { name: 'ue_registered', target: '001010000000006', passed: true },
    { name: 'isolated', target: '001010000000006/control', passed: false },
    { name: 'ping', target: '001010000000005/internet', passed: true },
    { name: 'dnn_rule', target: 'internet->control', passed: true },
  ])
  const found = Object.fromEntries([...results].map(([id, { total, failed }]) => [id, `${failed.length} of ${total}`]))

  assert.deepEqual(found, {
    'amf:': '0 of 1',
    'amf:plant': '1 of 2',
    'upf:plant': '1 of 1',
    functions: '0 of 1',
    'gnb:main': '0 of 1',
    'ue:robots': '1 of 2',
    'dnn:control': '1 of 2',
    'ue:phones': '0 of 1',
    'dnn:internet': '0 of 2',
  })
})
