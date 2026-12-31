import Icon from './Icon.jsx'
import './ProposalView.css'

function ProposalView({ proposal, accent = false, level = 3, status, action }) {
  const Title = `h${level}`
  const SectionTitle = `h${level + 1}`

  return (
    <div className={`proposal-view${accent ? ' proposal-view--accent' : ''}`}>
      <div className="proposal-header">
        <Title className="proposal-title">
          {status && <span className="sr-only">{status}: </span>}
          {proposal.title}
        </Title>
        {action}
      </div>
      <p>{proposal.summary}</p>
      {proposal.changes !== undefined && (
        <section className="proposal-changes">
          <SectionTitle className="proposal-section-title">What changed</SectionTitle>
          {proposal.changes === null && <p>Could not load the previous plan to compare. Reload the page.</p>}
          {proposal.changes?.length === 0 && <p>Nothing: this plan is equal to the previous one.</p>}
          <ul>
            {proposal.changes?.map(({ name, before, after }, index) => (
              <li key={index}>
                <span>{name}</span>
                <span>{before && `${before} → `}<strong>{after}</strong></span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {proposal.sections.map((section) =>
        section.alwaysOpen ? (
          <section key={section.title}>
            <SectionTitle className="proposal-section-title">{section.title}</SectionTitle>
            <ProposalRows rows={section.rows} />
          </section>
        ) : (
          <details key={section.title} className="proposal-details">
            <summary>
              <Icon name="chevronRight" size={16} />
              <span className="proposal-details-title">{section.title}</span>
              <span className="proposal-details-note">{section.note}</span>
            </summary>
            <ProposalRows rows={section.rows} />
          </details>
        )
      )}
    </div>
  )
}

export function ProposalRows({ rows }) {
  return (
    <dl className="proposal-rows">
      {rows.map(({ name, text, tags = [], warning, heading }) => (
        <div key={name} className={heading ? 'proposal-row--heading' : undefined}>
          <dt>{name}</dt>
          <dd>{text}</dd>
          {(warning || tags.length > 0) && (
            <dd className="proposal-tags">
              {warning && <span className="proposal-tag proposal-tag--warning">{warning}</span>}
              {tags.map((tag) => <span key={tag} className="proposal-tag">{tag}</span>)}
            </dd>
          )}
        </div>
      ))}
    </dl>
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
