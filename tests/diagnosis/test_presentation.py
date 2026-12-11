import pytest

from worker.diagnosis.presentation import network_assessment, report_text


def test_text_summarizes_actual_checks_and_iperf():
    report = dict(status='observed', observed_health='healthy', evidence=[
        dict(tool='get_checks', output=dict(checks=[dict(name='nf_running', passed=True),
                                                   dict(name='ue_peer_coverage', passed=True)]),
             result=dict(status='pass')),
        dict(tool='iperf', output=dict(protocol='tcp'), result=dict(status='pass', measurements=[
            dict(name='received_bitrate', value=900000, unit='bps')])),
        dict(tool='iperf', output=dict(protocol='udp'), result=dict(status='pass', measurements=[
            dict(name='received_bitrate', value=900000, unit='bps'),
            dict(name='loss', value=10, unit='percent')]))])
    text = report_text(report)
    assert '2 passed, 0 failed' in text
    assert 'iPerf TCP: passed' in text and 'iPerf UDP: passed' in text
    assert '0.90 Mbps received' in text and '10% UDP loss' in text
    assert 'QoS compliance' in text and 'Independent agent' not in text


@pytest.mark.parametrize('state', ['blocked', 'incomplete', 'interrupted'])
def test_text_does_not_claim_success_for_incomplete_runs(state):
    text = report_text(dict(status=state, evidence=[]))
    assert state in text and 'undetermined' in text
    assert 'checks passed' not in text


def test_text_distinguishes_failures_from_unavailable_probes():
    text = report_text(dict(status='observed', observed_health='unhealthy', evidence=[
        dict(tool='get_checks', output=dict(checks=[dict(name='ue_registered', passed=False)]), result=dict(status='fail')),
        dict(tool='iperf', output=dict(protocol='tcp'), result=dict(status='unavailable', measurements=[]))]))
    assert 'ue_registered: failed' in text and 'iPerf TCP: unavailable' in text
    assert 'Mbps' not in text


def test_healthy_assessment_explains_observed_network_without_model():
    report = dict(status='observed', observed_health='healthy', evidence=[
        dict(tool='get_checks', output=dict(checks=[dict(name='ue_registered', passed=True),
                                                   dict(name='pdu_session', passed=True)])),
        *[dict(tool='iperf', output=dict(protocol=p), result=dict(status='pass')) for p in ('tcp', 'udp')]])
    text = network_assessment(report)
    assert 'operational' in text and '2 passed and 0 failed' in text
    assert 'UE registration' in text and 'PDU sessions' in text
    assert 'TCP and UDP' in text and 'does not certify QoS' in text
    assert 'core services' not in text
