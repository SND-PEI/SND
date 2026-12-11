"""Text presentation of recorded observations; never runs or reinterprets probes."""

STATUS = {'pass': 'passed', 'fail': 'failed', 'partial': 'partially completed',
          'unavailable': 'unavailable', 'not_run': 'not executed', 'not_applicable': 'not applicable'}


def network_assessment(report):
    """Brief assessment bounded by the observations, including healthy runs."""
    if report.get('status') != 'observed':
        return 'The network assessment is incomplete; its operation cannot be confirmed.'
    health = report.get('observed_health', 'unknown')
    opening = {'healthy': 'The network is operational within the scope of the executed checks.',
               'unhealthy': 'Failures were detected in the network tests.',
               'unknown': 'The available observations cannot confirm the network state.'}[health]
    evidence = report.get('evidence', [])
    checks = [check for item in evidence if item['tool'] == 'get_checks'
              and isinstance(item.get('output'), dict)
              for check in item['output'].get('checks', [])]
    categories = {'nf_running': 'core services', 'gnb_connected': 'gNB connectivity',
                  'ue_registered': 'UE registration', 'pdu_session': 'PDU sessions',
                  'nat': 'NAT', 'vm_internet': 'VM Internet access',
                  'ue_peer_ping': 'UE peer connectivity'}
    confirmed = [label for name, label in categories.items()
                 if any(c.get('name') == name for c in checks)
                 and all(c.get('passed') is True for c in checks if c.get('name') == name)]
    sentences = [opening]
    if checks:
        sentences.append(f'Of {len(checks)} recorded checks, '
                         f'{sum(c.get("passed") is True for c in checks)} passed and '
                         f'{sum(c.get("passed") is False for c in checks)} failed.')
    if confirmed:
        sentences.append('The results confirm: ' + ', '.join(confirmed) + '.')
    probes = [item for item in evidence if item['tool'] == 'iperf']
    protocols = {item['output'].get('protocol') for item in probes
                 if isinstance(item.get('output'), dict) and (item.get('result') or {}).get('status') == 'pass'}
    if {'tcp', 'udp'} <= protocols:
        sentences.append('iPerf tests confirmed TCP and UDP traffic between the selected UEs.')
    if any((item.get('result') or {}).get('status') != 'pass' for item in probes):
        sentences.append('Some iPerf tests have no confirmed success; the details distinguish failures from unavailable tests.')
    sentences.append('This assessment covers only the recorded observations and does not certify QoS or the absence of other problems.')
    return ' '.join(sentences)


def report_text(report):
    lines = [network_assessment(report)]
    state = report.get('status')
    if state != 'observed':
        lines.append(f'Observation {state}: a complete network assessment is not available.')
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
    lines.append('These observations do not establish QoS compliance.')
    return '\n'.join(lines)
