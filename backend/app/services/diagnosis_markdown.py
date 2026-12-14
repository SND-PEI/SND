"""Export a persisted, owner-authorized diagnosis as portable Markdown."""
import json
import re


def build_diagnosis_markdown(record):
    lines = []

    def literal(value):
        # Stored observations are text, never Markdown/HTML instructions.
        value = re.sub(r'([\\`*_\[\]<>!])', r'\\\1', str(value))
        # Ordinary punctuation in timestamps, addresses and prose stays readable.
        value = re.sub(r'(?m)^([ \t]{0,3})(#{1,6}|[-+])(?=[ \t]|$)', r'\1\\\2', value)
        value = re.sub(r'(?m)^([ \t]{0,3}\d{1,9})([.)])(?=[ \t]|$)', r'\1\\\2', value)
        return re.sub(r'(?m)^([ \t]{0,3})-(?=(?:[ \t]*-){2,}[ \t]*$)', r'\1\\-', value)

    def text(value):
        lines.extend([literal(value), ''])

    def heading(value, level=2):
        lines.extend(['#' * level + ' ' + literal(value).replace('\n', ' '), ''])

    def structured(value):
        content = json.dumps(value, ensure_ascii=False, indent=2)
        fence = '`' * max(3, max((len(m.group()) + 1 for m in re.finditer(r'`+', content)), default=3))
        lines.extend([fence + 'json', content, fence, ''])

    heading('SND · Diagnosis report', 1)
    text(f'Diagnosis: {record.id}')
    text(f'Deployment: {record.deployment_id} · Revision {record.spec_version}')
    text(f'Created: {record.created_at.isoformat()} · Execution: {record.status.value}')
    result = record.result
    if record.error_code:
        text(f'Execution ended: {record.error_code}')
    heading('Evidence and measurements')
    if not record.evidence:
        text('No evidence collected.')
    for item in record.evidence:
        heading('Evidence ' + item.id, 3)
        text(f'Tool: {item.tool}')
        if item.result:
            text(f'Result: {item.result.status} · {item.result.detail}')
            for metric in item.result.measurements:
                text(f'{metric.name}: {metric.value} {metric.unit}')
        if isinstance(item.output, dict):
            for check in item.output.get('checks', []):
                if isinstance(check, dict):
                    state = 'Passed' if check.get('passed') is True else 'Failed' if check.get('passed') is False else 'Undetermined'
                    text(f"{check.get('name', 'Check')} · {check.get('target', '')}: {state}. {check.get('detail', '')}")
        structured(item.model_dump(mode='json'))
    if result and result.knowledge_sources:
        heading('Documentary references')
        for source in result.knowledge_sources:
            text(f'{source.id} · {source.source}')
            text(source.content)
    heading('Analysis and interpretation')
    if result:
        text(result.summary)
        if result.cause:
            heading('Probable causes', 3)
            text(result.cause)
        if result.cause_evidence_ids:
            text('Supporting evidence: ' + ', '.join(result.cause_evidence_ids))
    else:
        text('The diagnosis did not produce a final analysis. Only the collected observations are available.')
    heading('Report summary')
    health = result.health if result and result.health in ('healthy', 'unhealthy') else 'undetermined'
    text(f'Execution: {record.status.value}. Network: {health}.')
    checks = [check for item in record.evidence if isinstance(item.output, dict)
              for check in item.output.get('checks', []) if isinstance(check, dict)]
    if checks:
        text(f'Recorded checks: {len(checks)}; passed: {sum(c.get("passed") is True for c in checks)}; '
             f'failed: {sum(c.get("passed") is False for c in checks)}. These are recorded observations, not a coverage guarantee.')
    if result and result.health == 'healthy':
        text('The executed checks passed.')
    elif result and result.cause:
        for cause in result.probable_causes or [result.cause]:
            text(cause)
    else:
        text('A probable cause could not be established from the available evidence.')
    text('Health describes the executed observations. Unmeasured performance is outside their scope.')
    return '\n'.join(lines)
