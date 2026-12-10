"""Text presentation of recorded observations; never runs or reinterprets probes."""

STATUS = {'pass': 'passed', 'fail': 'failed', 'partial': 'partially completed',
          'unavailable': 'unavailable', 'not_run': 'not executed', 'not_applicable': 'not applicable'}


def report_text(report):
    lines = []
    state = report.get('status')
    if state != 'observed':
        lines.append(f'Validation {state}: a complete network assessment is not available.')
    evidence = report.get('evidence', [])
    for item in evidence:
        if item['tool'] not in ('get_checks', 'iperf'):
            continue
        result = item.get('result') or {}
        output = item.get('output') or {}
        label = 'Network checks' if item['tool'] == 'get_checks' else 'iPerf'
        if item['tool'] == 'get_checks' and isinstance(output, dict):
            checks = output.get('checks', [])
            passed = sum(c.get('passed') is True for c in checks)
            failed = [c.get('name', 'unnamed') for c in checks if c.get('passed') is False]
            label += f' ({passed} passed, {len(failed)} failed)'
            names = list(dict.fromkeys(c.get('name', 'unnamed') for c in checks))
            if names:
                label += ' [' + ', '.join(names) + ']'
            if failed:
                label += ': ' + ', '.join(dict.fromkeys(failed))
        elif isinstance(output, dict):
            label += ' ' + str(output.get('protocol', '')).upper()
        line = f'{label}: {STATUS.get(result.get("status"), "not determined")}.'
        metrics = result.get('measurements', [])
        measured = [f'{m["value"] / 1e6:.2f} Mbps received' if m['name'] == 'received_bitrate'
                    else f'{m["value"]:g}% UDP loss' for m in metrics
                    if m['name'] in ('received_bitrate', 'loss')]
        if measured:
            line += ' ' + ', '.join(measured) + '.'
        lines.append(line)
    health = report.get('observed_health', 'unknown')
    lines.append({'healthy': 'The network checks passed within the observed scope.',
                  'unhealthy': 'Network failures were observed; review the failed checks.',
                  'unknown': 'The network state remains undetermined or incompletely observed.'}[health])
    if report.get('model_result'):
        lines.append('Independent agent assessment: ' + report['model_result']['summary'])
    if report.get('cleanup', {}).get('status') == 'review_required':
        lines.append('Post-test cleanup observations require manual review.')
    lines.append('These observations do not establish QoS compliance. Manual review is still required.')
    return '\n'.join(lines)
