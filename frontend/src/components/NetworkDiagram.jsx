import { useMemo, useState } from 'react'
import { BaseEdge, Controls, EdgeLabelRenderer, Handle, Position, ReactFlow, getBezierPath, useNodesState } from '@xyflow/react'
import '@xyflow/react/dist/base.css'
import { ProposalRows } from './ProposalView.jsx'
import { getLit, networkDiagram } from '../utils/networkDiagram.js'
import './NetworkDiagram.css'

const LABELS = { n2: 'N2 · SCTP', n3: 'N3 · GTP-U', n4: 'N4 · PFCP', n6: 'N6', nat: 'NAT', sbi: 'SBI' }

function Ports({ ports }) {
  return ports.map(({ id, type, side, offset }) => (
    <Handle
      key={id}
      id={id}
      type={type}
      position={side}
      isConnectable={false}
      style={side === Position.Left || side === Position.Right ? { top: offset } : { left: offset }}
    />
  ))
}

function BoxNode({ data: { box, ports } }) {
  return (
    <div className={`diagram-box diagram-box--${box.kind}${box.refused ? ' diagram-box--refused' : ''}`} data-slice={box.color}>
      <Ports ports={ports} />
      {box.kind !== 'functions' && (
        <strong title={box.title}>
          {box.label && box.kind !== 'ue' && box.kind !== 'dnn' && <span className="diagram-kind">{box.label}</span>}
          {box.title}
        </strong>
      )}
      {box.notes.map((note) => <span key={note} className="diagram-note" title={note}>{note}</span>)}
    </div>
  )
}

function CoreNode() {
  return <div className="diagram-core">5G core · Open5GS</div>
}

function getPath({ line, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition }) {
  if (line.kind === 'n2') {
    const x = sourceX + 24 + line.lane * 14
    const y = targetY + 24 + line.lane * 14
    // From the AMF, so that the dashes of the gNBs that share a lane fall on each other.
    return [`M${targetX} ${targetY} V${y} H${x} V${sourceY} H${sourceX}`, x, (sourceY + y) / 2]
  }
  if (line.kind === 'n4') {
    const x = targetX + 16 + line.lane * 14
    const y = sourceY + 24 + (line.lanes - 1 - line.lane) * 14
    return [`M${sourceX} ${sourceY} V${y} H${x} V${targetY} H${targetX}`, x, (y + targetY) / 2]
  }
  if (line.kind === 'sbi') {
    const y = (sourceY + targetY) / 2
    return [`M${sourceX} ${sourceY} V${y} H${targetX} V${targetY}`, sourceX, y]
  }
  return getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition })
}

function LineEdge({ data: { line, label }, ...edge }) {
  const [path, labelX, labelY] = getPath({ line, ...edge })

  return (
    <>
      <BaseEdge path={path} interactionWidth={0} />
      {label && (
        <EdgeLabelRenderer>
          <span className="diagram-label" style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}>
            {label}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const FIT = { padding: '3%' }
const nodeTypes = { box: BoxNode, core: CoreNode }
const edgeTypes = { line: LineEdge }

function toNodes({ boxes, lines, core }) {
  const ends = lines.flatMap(({ id, source, target, sourcePort, targetPort }) => [
    { box: source, id, type: 'source', side: sourcePort[0], offset: sourcePort[1] },
    { box: target, id, type: 'target', side: targetPort[0], offset: targetPort[1] },
  ])
  const inCore = [[core.x, core.y], [core.x + core.width, core.y + core.height]]

  return [
    {
      id: 'core', type: 'core', position: { x: core.x, y: core.y }, width: core.width, height: core.height,
      data: {}, zIndex: -1, draggable: false, selectable: false, focusable: false,
    },
    ...boxes.map((box) => ({
      id: box.id,
      type: 'box',
      position: { x: box.x, y: box.y },
      width: box.width,
      height: box.height,
      extent: ['amf', 'smf', 'upf', 'functions'].includes(box.kind) ? inCore : undefined,
      ariaLabel: `${box.label} ${box.title}`.trim(),
      data: { box, ports: ends.filter((end) => end.box === box.id) },
    })),
  ]
}

// One label for each kind of line: on its first one that is not faded.
function toEdges({ lines }, lit) {
  const first = new Map(lines.filter((line) => !lit || lit.has(line.id)).toReversed().map((line) => [line.kind, line.id]))

  return lines.map((line) => ({
    id: line.id,
    type: 'line',
    source: line.source,
    target: line.target,
    sourceHandle: line.id,
    targetHandle: line.id,
    className: `diagram-line diagram-line--${line.kind}`,
    domAttributes: { 'data-slice': line.color },
    data: { line, label: first.get(line.kind) === line.id && LABELS[line.kind] },
  }))
}

function Legend({ slices, boxes }) {
  return (
    <>
      <strong>Slices</strong>
      <ul className="diagram-legend">
        {slices.map(({ color, text }) => <li key={text}><i data-slice={color} />{text}</li>)}
      </ul>
      <strong>Lines</strong>
      <ul className="diagram-legend">
        <li><i />Traffic of the UEs, in the colour of its slice</li>
        <li><i className="diagram-legend-control" />Control</li>
        {boxes.some((box) => box.refused) && <li><i className="diagram-legend-refused" />Refused by the core</li>}
      </ul>
      <p>Click a box to see its details and light up its path.</p>
    </>
  )
}

function Details({ box }) {
  return (
    <>
      <strong>{[box.label, box.title].filter(Boolean).join(' ')}</strong>
      <ProposalRows
        rows={[
          ...box.rows.map(([name, text]) => ({ name, text })),
          ...(box.warning || box.tags?.length ? [{ name: 'Options', tags: box.tags, warning: box.warning }] : []),
        ]}
      />
    </>
  )
}

function NetworkDiagram({ spec }) {
  const diagram = useMemo(() => networkDiagram(spec), [spec])
  const [nodes, , onNodesChange] = useNodesState(toNodes(diagram))
  const [selectedId, setSelectedId] = useState(null)
  const selected = diagram.boxes.find((box) => box.id === selectedId)
  const lit = useMemo(() => (selectedId ? getLit(diagram, selectedId) : null), [diagram, selectedId])
  const edges = useMemo(() => toEdges(diagram, lit), [diagram, lit])
  const fade = (item) => (lit && item.id !== 'core' && !lit.has(item.id) ? { ...item, className: `${item.className ?? ''} diagram-faded` } : item)

  return (
    <figure className="diagram" aria-label="Network diagram">
      <div className="diagram-canvas">
        <ReactFlow
          nodes={nodes.map(fade)}
          edges={edges.map(fade)}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodesChange={onNodesChange}
          onSelectionChange={({ nodes: [node] }) => setSelectedId(node?.id ?? null)}
          nodesConnectable={false}
          edgesFocusable={false}
          elevateNodesOnSelect={false}
          deleteKeyCode={null}
          multiSelectionKeyCode={null}
          selectionKeyCode={null}
          minZoom={0.1}
          fitView
          fitViewOptions={FIT}
        >
          <Controls position="top-left" showInteractive={false} fitViewOptions={FIT} />
        </ReactFlow>
      </div>
      <figcaption aria-live="polite">
        {selected ? <Details box={selected} /> : <Legend {...diagram} />}
      </figcaption>
    </figure>
  )
}

export default NetworkDiagram
