"""Render a persisted, owner-authorized diagnosis without executing tools."""
import io
import json
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

_fonts = Path(reportlab.__file__).parent / 'fonts'
pdfmetrics.registerFont(TTFont('SND', str(_fonts / 'Vera.ttf')))
pdfmetrics.registerFont(TTFont('SND-Bold', str(_fonts / 'VeraBd.ttf')))


def build_diagnosis_pdf(record):
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, rightMargin=44, leftMargin=44,
                                topMargin=44, bottomMargin=44, title='SND Diagnosis report', author='SND')
    body = ParagraphStyle('body', fontName='SND', fontSize=9, leading=14, spaceAfter=8,
                          textColor=colors.HexColor('#272039'), splitLongWords=True)
    heading = ParagraphStyle('heading', parent=body, fontName='SND-Bold', fontSize=14,
                             leading=20, spaceBefore=14, textColor=colors.HexColor('#6940ac'))
    story = []

    def text(value, style=body):
        # Never interpret model text, logs or source content as report markup.
        for line in str(value).splitlines() or ['']:
            story.append(Paragraph(escape(line) or '&#160;', style))

    def structured(value):
        text(json.dumps(value, ensure_ascii=False, indent=2))

    text('SND · Diagnosis report', heading)
    text(f'Diagnosis: {record.id}')
    text(f'Deployment: {record.deployment_id} · Revision {record.spec_version}')
    text(f'Created: {record.created_at.isoformat()} · Execution: {record.status.value}')
    result = record.result
    if record.error_code:
        text(f'Execution ended: {record.error_code}')
    text('Evidence and measurements', heading)
    if not record.evidence:
        text('No evidence collected.')
    for item in record.evidence:
        text(f'{item.id} · {item.tool}', heading)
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
        text('Documentary references', heading)
        for source in result.knowledge_sources:
            text(f'{source.id} · {source.source}', heading)
            text(source.content)
    text('Complete stored record', heading)
    structured(record.model_dump(mode='json'))
    text('Analysis and interpretation', heading)
    if result:
        text(result.summary)
        if result.cause:
            text('Probable causes', heading)
            text(result.cause)
        if result.cause_evidence_ids:
            text('Supporting evidence: ' + ', '.join(result.cause_evidence_ids))
    else:
        text('The diagnosis did not produce a final analysis. Only the collected observations are available.')
    text('Report summary', heading)
    text(f'Execution: {record.status.value}. Network: {result.health if result else "undetermined"}.')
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
    story.append(Spacer(1, 10))
    text('Health describes the executed observations. Unmeasured performance is outside their scope.')

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('SND', 8)
        canvas.setFillColor(colors.HexColor('#665c7c'))
        canvas.drawString(44, 25, 'SND · Diagnosis')
        canvas.drawRightString(A4[0] - 44, 25, f'Page {doc.page}')
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
