export const currentUser = {
  name: 'Alex Morgan',
  initials: 'AM',
  role: 'User account',
}

export const deploymentSteps = [
  'Validating the network plan',
  'Booking resources',
  'Creating virtual machines on Proxmox',
  'Installing the Open5GS core',
  'Starting the gNB (UERANSIM)',
  'Registering 2 UEs',
  'Running connectivity checks',
]

export const mockDeploymentResult = [
  ['Status', 'Running (Simulated)'],
  ['Core Network', 'Open5GS'],
  ['RAN Simulator', 'UERANSIM'],
  ['gNBs', '1'],
  ['UEs', '2'],
  ['Connectivity', 'Successful (Simulated)'],
]

export const proposalFields = [
  {
    key: 'networkType',
    label: 'Network type',
    section: 0,
    help: 'How the network is built. Standalone (SA) is a full 5G network that does not depend on 4G.',
  },
  {
    key: 'core',
    label: 'Core network',
    section: 0,
    help: 'The software that runs the central part of the network: it lets devices in and routes their data.',
  },
  {
    key: 'ran',
    label: 'RAN simulator',
    section: 0,
    help: 'The tool that simulates the radio side of the network: the antennas and the devices.',
  },
  {
    key: 'gnbs',
    label: 'gNBs',
    section: 0,
    type: 'number',
    help: 'gNB is a 5G antenna (base station). How many simulated antennas to create. 1 or more.',
  },
  {
    key: 'ues',
    label: 'User equipment (UEs)',
    section: 0,
    type: 'number',
    help: 'Simulated phones or devices that connect to the network. 1 or more.',
  },
  {
    key: 'mcc',
    label: 'MCC',
    section: 1,
    help: 'Mobile Country Code: the country of the network. 3 digits; 001 is used for test networks.',
  },
  {
    key: 'mnc',
    label: 'MNC',
    section: 1,
    help: 'Mobile Network Code: identifies the operator inside the country. 2 or 3 digits.',
  },
  {
    key: 'tac',
    label: 'TAC',
    section: 1,
    type: 'number',
    help: 'Tracking Area Code: groups antennas into an area so the network can find devices. 1 or more.',
  },
  {
    key: 'dnn',
    label: 'DNN',
    section: 1,
    help: 'Data Network Name: the network devices reach through 5G, for example "internet".',
  },
  {
    key: 'sst',
    label: 'Slice SST',
    section: 1,
    type: 'number',
    help: 'Slice type: 1 = fast mobile data, 2 = low latency, 3 = many IoT devices.',
  },
  {
    key: 'subnet',
    label: 'UE subnet',
    section: 1,
    help: 'The range of IP addresses given to the devices, for example 10.45.0.0/16.',
  },
]

const sectionTitles = ['Network overview', 'Proposed network parameters']

export function makeProposal(values, summary) {
  return {
    title: 'Proposed 5G Network Configuration',
    summary:
      summary ??
      "I've prepared a proposed plan for your 5G network. Please review the configuration below.",
    values,
    sections: sectionTitles.map((title, i) => ({
      title,
      rows: proposalFields
        .filter((f) => f.section === i)
        .map((f) => [f.label, String(values[f.key]), f.help]),
    })),
  }
}

export const mockProposal = makeProposal({
  networkType: '5G Standalone (SA)',
  core: 'Open5GS',
  ran: 'UERANSIM',
  gnbs: 1,
  ues: 2,
  mcc: '001',
  mnc: '01',
  tac: 1,
  dnn: 'internet',
  sst: 1,
  subnet: '10.45.0.0/16',
})

const refinedSummary = "I've updated the plan with your changes. Please review the new configuration."

export const mockRefinedProposals = [
  makeProposal(
    { ...mockProposal.values, gnbs: 2, ues: 5, tac: 7, subnet: '10.46.0.0/16' },
    refinedSummary,
  ),
  makeProposal(
    { ...mockProposal.values, core: 'free5GC', ues: 3, dnn: 'ims', sst: 2 },
    refinedSummary,
  ),
  makeProposal(
    { ...mockProposal.values, gnbs: 3, ues: 10, mcc: '999', mnc: '70', subnet: '10.60.0.0/16' },
    refinedSummary,
  ),
]

export const mockNetwork = {
  summary: ['5G Standalone (SA)', 'Open5GS', '1 gNB', '2 UEs', 'Deployed (Simulated)'],
  description: '5G SA network with Open5GS, 1 gNB, and 2 UEs.',
  specs: [
    ['Core', 'Open5GS'],
    ['RAN', 'UERANSIM'],
    ['gNBs', '1'],
    ['UEs', '2'],
  ],
}
