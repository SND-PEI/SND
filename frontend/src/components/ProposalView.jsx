import './ProposalView.css'

function ProposalView({ proposal, accent = false, level = 3, status }) {
  const Title = `h${level}`
  const SectionTitle = `h${level + 1}`

  return (
    <div className={`proposal-view${accent ? ' proposal-view--accent' : ''}`}>
      <Title className="proposal-title">
        {status && <span className="sr-only">{status}: </span>}
        {proposal.title}
      </Title>
      <p>{proposal.summary}</p>
      {proposal.sections.map((section) => (
        <section key={section.title}>
          <SectionTitle className="proposal-section-title">{section.title}</SectionTitle>
          <KeyValueTable rows={section.rows} />
        </section>
      ))}
    </div>
  )
}

export function KeyValueTable({ rows }) {
  return (
    <dl className="kv-table">
      {rows.map(([key, value, help]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value}</dd>
          {help && <dd className="kv-help">{help}</dd>}
        </div>
      ))}
    </dl>
  )
}

export default ProposalView
