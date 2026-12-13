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
    if result:
        text(f'Network: {result.health}', heading)
        text(result.summary)
        if result.cause:
            text('Probable cause', heading)
            text(result.cause)
    elif record.error_code:
        text(f'Execution ended: {record.error_code}')
    text('Evidence and measurements', heading)
    if not record.evidence:
        text('No evidence collected.')
    for item in record.evidence:
        text(f'{item.id} · {item.tool}', heading)
        structured(item.model_dump(mode='json'))
    if result and result.knowledge_sources:
        text('Documentary references', heading)
        for source in result.knowledge_sources:
            text(f'{source.id} · {source.source}', heading)
            text(source.content)
    text('Complete stored record', heading)
    structured(record.model_dump(mode='json'))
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
