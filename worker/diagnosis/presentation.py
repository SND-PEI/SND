"""Text presentation of recorded observations; never runs or reinterprets probes."""

STATUS = {'pass': 'passed', 'fail': 'failed', 'partial': 'partially completed',
          'unavailable': 'unavailable', 'not_run': 'not executed', 'not_applicable': 'not applicable'}


def network_assessment(report):
    """Brief assessment bounded by the observations, including healthy runs."""
    if report.get('status') != 'observed':
        return 'A avaliação da rede está incompleta; não é possível confirmar o seu funcionamento.'
    health = report.get('observed_health', 'unknown')
    opening = {'healthy': 'A rede está operacional no âmbito dos checks realizados.',
               'unhealthy': 'Foram detetadas falhas nos testes da rede.',
               'unknown': 'As observações disponíveis não permitem confirmar o estado da rede.'}[health]
    evidence = report.get('evidence', [])
    checks = [check for item in evidence if item['tool'] == 'get_checks'
              and isinstance(item.get('output'), dict)
              for check in item['output'].get('checks', [])]
    categories = {'nf_running': 'serviços do core', 'gnb_connected': 'ligação do gNB',
                  'ue_registered': 'registo dos UEs', 'pdu_session': 'sessões PDU',
                  'nat': 'NAT', 'vm_internet': 'acesso da VM à Internet',
                  'ue_peer_ping': 'comunicação entre UEs'}
    confirmed = [label for name, label in categories.items()
                 if any(c.get('name') == name for c in checks)
                 and all(c.get('passed') is True for c in checks if c.get('name') == name)]
    sentences = [opening]
    if checks:
        sentences.append(f'Dos {len(checks)} checks registados, '
                         f'{sum(c.get("passed") is True for c in checks)} passaram e '
                         f'{sum(c.get("passed") is False for c in checks)} falharam.')
    if confirmed:
        sentences.append('Os resultados confirmam: ' + ', '.join(confirmed) + '.')
    probes = [item for item in evidence if item['tool'] == 'iperf']
    protocols = {item['output'].get('protocol') for item in probes
                 if isinstance(item.get('output'), dict) and (item.get('result') or {}).get('status') == 'pass'}
    if {'tcp', 'udp'} <= protocols:
        sentences.append('Os testes iPerf confirmaram passagem de tráfego TCP e UDP entre os UEs selecionados.')
    if any((item.get('result') or {}).get('status') != 'pass' for item in probes):
        sentences.append('Há testes iPerf sem sucesso confirmado; os detalhes distinguem falhas de indisponibilidades.')
    sentences.append('A conclusão limita-se ao que foi medido e não certifica QoS nem a ausência de outros problemas.')
    return ' '.join(sentences)


def report_text(report):
    lines = [network_assessment(report)]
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
