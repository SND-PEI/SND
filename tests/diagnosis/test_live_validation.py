import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

import pytest
from shared.models.diagnosis import DiagnosisRequest
from worker.config_generator.render import render, EXPECTED
from worker.deployment import agent_tools
from worker.diagnosis import validate_live as live

A,B='001010000000001','001010000000002'


@pytest.fixture
def request_data():
    spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text())
    spec['ue_groups'][0]['count']=2
    return DiagnosisRequest(deployment_id=uuid4(),job_id=uuid4(),spec_id=uuid4(),spec_version=1,
        spec=spec,failure=dict(status='not_working',vms=[dict(role='all',vmid=130,ip='10.0.0.5')]))


@pytest.fixture(autouse=True)
def no_external_io(monkeypatch):
    monkeypatch.setattr(agent_tools,'_ssh',lambda *a:pytest.fail('unexpected SSH'))
    monkeypatch.setattr(live,'ssh_key',lambda:None)
    monkeypatch.delenv('SKYNET_API_KEY',raising=False)


def metadata(request):
    return dict(schema_version='1.0',checker_sha256=hashlib.sha256(live.CHECKER.read_bytes()).hexdigest(),
        expected_sha256=hashlib.sha256(render(request.spec)[EXPECTED].encode()).hexdigest(),
        versions=dict(iperf3='iperf 3.9'),iperf_processes=[],iperf_lock_busy=False)


@pytest.fixture
def transport(monkeypatch,request_data):
    commands=[]
    def ssh(host,command,**kwargs):
        commands.append(command)
        if '--runtime-info' in command:return 0,json.dumps(metadata(request_data))
        if 'snd-logs' in command:return 0,'[]'
        if '--iperf-json' in command:
            protocol='udp' if '--protocol udp' in command else 'tcp'
            metrics=[dict(name='sent_bitrate',value=1000000,unit='bps'),dict(name='received_bitrate',value=900000,unit='bps')]
            if protocol=='udp':metrics += [dict(name=n,value=v,unit=u) for n,v,u in (
                ('jitter',.5,'ms'),('packets',10,'count'),('lost_packets',1,'count'),('loss',10,'percent'))]
            return 0,json.dumps(dict(schema_version='1.0',dnn='internet',source_imsi=A,destination_imsi=B,
                source_ip='192.168.100.21',destination_ip='192.168.100.42',protocol=protocol,duration=3,bitrate=1000000,
                status='pass',detail='completed',measurements=metrics))
        return 0,json.dumps(dict(ok=True,checks=[dict(name='service',passed=True),dict(name='ue_peer_coverage',target='internet',passed=True)],error_lines=[]))
    monkeypatch.setattr(agent_tools,'_ssh',ssh)
    return commands


def test_local_preflight_requires_actual_request_and_optional_model_configuration(request_data):
    assert live.local_preflight()['status']=='blocked'
    assert live.local_preflight(request_data)['status']=='ready'
    assert live.local_preflight(request_data,with_model=True)['status']=='blocked'


def test_missing_model_config_blocks_before_remote_calls(request_data):
    report=asyncio.run(live.validate(request_data,with_model=True))
    assert report['status']=='blocked' and report['evidence']==[]
    assert report['acceptance']=='pending_live_execution_and_manual_review'


def test_single_ue_cannot_be_a_live_peer_acceptance(request_data):
    request_data.spec.ue_groups[0].count=1
    report=asyncio.run(live.validate(request_data))
    assert report['status']=='blocked'
    assert 'invalid_pair_or_fewer_than_two_same_dnn_ues' in report['preflight']['reasons']


@pytest.mark.parametrize('change,reason',[(dict(checker_sha256='0'*64),'checker_version_mismatch'),
    (dict(expected_sha256='0'*64),'deployed_spec_mismatch'),(dict(iperf_lock_busy=True),'iperf_state_unavailable_or_busy')])
def test_runtime_gate_rejects_wrong_deployment_or_busy_runtime(request_data,change,reason):
    records=[dict(role='all',vmid=130,observation=metadata(request_data)|change)]
    assert any(reason in error for error in live.runtime_gate(request_data,records))


def test_gate_failure_does_not_run_baseline_or_traffic(request_data,monkeypatch):
    commands=[]
    monkeypatch.setattr(agent_tools,'_ssh',lambda host,cmd:(commands.append(cmd) or (0,'{}')))
    report=asyncio.run(live.validate(request_data))
    assert report['status']=='blocked' and commands==['sudo snd-check --runtime-info']


def test_real_registry_adapter_flow_never_self_certifies_lab_acceptance(request_data,transport):
    report=asyncio.run(live.validate(request_data))
    assert report['status']=='observed' and report['expectation']=='met'
    assert report['acceptance']=='pending_manual_review'
    assert report['cleanup']['status']=='no_new_processes_observed'
    assert [e['tool'] for e in report['evidence']]==['deployment_result','get_checks','read_logs','iperf','iperf']
    assert len(transport)==6 and transport[0]==transport[-1]=='sudo snd-check --runtime-info'
    assert report['observed_health']=='healthy'
    assert sum(command=='sudo snd-check --timeout 5' for command in transport)==1
    assert not any('--ping-json' in command or '--ue-peers-only' in command for command in transport)


def test_cleanup_detects_reused_pid_and_does_not_kill_processes(request_data):
    old=metadata(request_data)|dict(iperf_processes=[dict(pid=123,start_ticks=1,net_namespace='net:[1]')])
    new=metadata(request_data)|dict(iperf_processes=[dict(pid=123,start_ticks=2,net_namespace='net:[1]')])
    before=[dict(role='all',vmid=130,observation=old)];after=[dict(role='all',vmid=130,observation=new)]
    assert live.cleanup_observation(before,after)['status']=='review_required'
    assert live.cleanup_observation(before,before)['status']=='no_new_processes_observed'


def test_report_is_private_scrubbed_and_not_overwritten(tmp_path):
    path=tmp_path/'private'/'report.json'
    live.save_report(path,dict(password='secret-value',status='blocked'))
    assert path.stat().st_mode & 0o777==0o600
    assert 'secret-value' not in path.read_text()
    with pytest.raises(FileExistsError):live.save_report(path,dict(status='other'))
    assert json.loads(path.read_text())['status']=='blocked'


def test_cli_offline_preflight_produces_not_run_report(tmp_path,capsys):
    path=tmp_path/'preflight.json'
    assert live.main(['--preflight','--output',str(path),'--env-file',str(tmp_path/'absent')])==2
    assert json.loads(path.read_text())['status']=='not_run'
    assert 'Manual review is still required' in capsys.readouterr().out


def test_runtime_adapter_is_fixed_command_and_bounded(monkeypatch):
    sent=[]
    monkeypatch.setattr(agent_tools,'_ssh',lambda host,cmd:(sent.append((host,cmd)) or (0,'{}')))
    assert agent_tools.get_diagnosis_runtime(dict(ip='10.0.0.5'))=={}
    assert sent==[('10.0.0.5','sudo snd-check --runtime-info')]
    monkeypatch.setattr(agent_tools,'_ssh',lambda *a:(0,'x'*20000))
    assert 'error' in agent_tools.get_diagnosis_runtime(dict(ip='10.0.0.5'))


def test_remote_runtime_info_reports_hashes_without_environment(monkeypatch):
    spec=importlib.util.spec_from_file_location('runtime_snd_check',live.CHECKER)
    checker=importlib.util.module_from_spec(spec);spec.loader.exec_module(checker)
    monkeypatch.setattr(checker,'run',lambda *a:(0,'version 1\nadditional details'))
    result=checker.runtime_info()
    assert result['checker_sha256']==hashlib.sha256(live.CHECKER.read_bytes()).hexdigest()
    assert result['versions']['iperf3']=='version 1'
    assert 'environment' not in result and 'command_line' not in result


def test_deliberately_unavailable_iperf_has_no_fabricated_measurements(request_data,transport,monkeypatch):
    monkeypatch.setattr(agent_tools,'get_diagnosis_runtime',lambda vm:metadata(request_data)|dict(versions=dict(iperf3=None)))
    monkeypatch.setattr(agent_tools,'run_ue_iperf',lambda *a,**k:{'error':'binary absent'})
    report=asyncio.run(live.validate(request_data,case='iperf_unavailable'))
    assert report['status']=='observed' and report['expectation']=='met'
    assert report['observed_health']=='unknown' and report['acceptance']=='pending_manual_review'
    assert all(e['result']['measurements']==[] for e in report['evidence'] if e['tool']=='iperf')


def test_interruption_waits_for_watchdog_and_records_cleanup(request_data,transport,monkeypatch):
    def interrupted(*a,**k):raise asyncio.CancelledError()
    waited=[]
    async def settle(seconds):waited.append(seconds)
    monkeypatch.setattr(agent_tools,'run_ue_iperf',interrupted)
    monkeypatch.setattr(live.asyncio,'sleep',settle)
    report=asyncio.run(live.validate(request_data,case='interrupted'))
    assert report['status']=='interrupted' and report['observed_health']=='unknown'
    assert waited==[agent_tools.SSH_TIMEOUT+2]
    assert report['cleanup']['status']=='no_new_processes_observed'
    assert report['acceptance']=='pending_manual_review'


def test_existing_report_rejected_before_any_live_io(tmp_path,request_data,transport):
    request=tmp_path/'request.json';request.write_text(request_data.model_dump_json())
    output=tmp_path/'old.json';output.write_text('previous evidence')
    assert live.main(['--request',str(request),'--output',str(output)])==2
    assert transport==[] and output.read_text()=='previous evidence'



def test_ready_preflight_is_not_a_live_pass(tmp_path,request_data):
    request=tmp_path/'request.json';request.write_text(request_data.model_dump_json())
    output=tmp_path/'ready.json'
    assert live.main(['--preflight','--request',str(request),'--output',str(output)])==0
    report=json.loads(output.read_text())
    assert report['status']=='not_run' and report['preflight']['status']=='ready'
    assert report['acceptance']=='pending_live_execution_and_manual_review'


@pytest.mark.parametrize('case', ['icmp_blocked', 'missing_session'])
def test_peer_fault_expectations_use_normal_check_evidence(request_data,transport,monkeypatch,case):
    peer = (dict(name='ue_peer_ping',target=f'{A}/internet->{B}/internet',passed=False,detail='100% loss')
            if case=='icmp_blocked' else
            dict(name='ue_peer_coverage',target='internet',passed=False,detail='sampled session unavailable'))
    monkeypatch.setattr(agent_tools,'get_checks',lambda vms:dict(ok=False,
        checks=[dict(name='service',passed=True),peer],error_lines=[]))
    if case=='missing_session':
        monkeypatch.setattr(agent_tools,'run_ue_iperf',lambda *a,**k:{'error':'session absent'})
    report=asyncio.run(live.validate(request_data,case=case))
    assert report['status']=='observed' and report['expectation']=='met'
    assert report['acceptance']=='pending_manual_review'
    assert report['observed_health']==('unhealthy' if case=='icmp_blocked' else 'unknown')
    assert [e['tool'] for e in report['evidence']]==['deployment_result','get_checks','read_logs','iperf','iperf']
    assert not any('--ping-json' in command or '--ue-peers-only' in command for command in transport)


def test_text_summarizes_actual_checks_and_iperf(request_data, transport):
    report = asyncio.run(live.validate(request_data))
    text = live.report_text(report)
    assert '2 passed, 0 failed' in text
    assert 'iPerf TCP: passed' in text and 'iPerf UDP: passed' in text
    assert '0.90 Mbps received' in text and '10% UDP loss' in text
    assert 'QoS compliance' in text and 'Independent agent' not in text


@pytest.mark.parametrize('state', ['blocked', 'incomplete', 'interrupted'])
def test_text_does_not_claim_success_for_incomplete_runs(state):
    text = live.report_text(dict(status=state, evidence=[]))
    assert state in text and 'undetermined' in text
    assert 'checks passed' not in text


def test_text_distinguishes_failures_from_unavailable_probes():
    text = live.report_text(dict(status='observed', observed_health='unhealthy', evidence=[
        dict(tool='get_checks', output=dict(checks=[dict(name='ue_registered', passed=False)]), result=dict(status='fail')),
        dict(tool='iperf', output=dict(protocol='tcp'), result=dict(status='unavailable', measurements=[]))]))
    assert 'ue_registered: failed' in text and 'iPerf TCP: unavailable' in text
    assert 'Mbps' not in text


def test_healthy_assessment_explains_observed_network_without_model():
    from worker.diagnosis.presentation import network_assessment
    report = dict(status='observed', observed_health='healthy', evidence=[
        dict(tool='get_checks', output=dict(checks=[dict(name='ue_registered', passed=True),
                                                   dict(name='pdu_session', passed=True)])),
        *[dict(tool='iperf', output=dict(protocol=p), result=dict(status='pass')) for p in ('tcp', 'udp')]])
    text = network_assessment(report)
    assert 'operacional' in text and '2 passaram e 0 falharam' in text
    assert 'registo dos UEs' in text and 'sessões PDU' in text
    assert 'TCP e UDP' in text and 'não certifica QoS' in text
    assert 'serviços do core' not in text
