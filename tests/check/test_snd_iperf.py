import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location('iperf_snd_check',Path('infrastructure/ansible/roles/check/files/snd_check.py'))
checker=importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
A,B='001010000000001','001010000000002'
ARGS=dict(dnn='internet',source_imsi=A,destination_imsi=B)
EXPECTED=dict(ues=[dict(imsi=i,dnns=[dict(name='internet',subnet='192.168.100.0/24')]) for i in (A,B)])


def raw(protocol='tcp',legacy=False):
    sender=dict(seconds=3,bits_per_second=1000000,retransmits=2,sender=True)
    receiver=dict(seconds=3,bits_per_second=950000,jitter_ms=.5,packets=100,lost_packets=5,lost_percent=5,sender=False)
    if legacy:
        return dict(start=dict(test_start=dict(protocol='UDP')),end=dict(sum=sender),server_output_json=dict(end=dict(sum=receiver)))
    return dict(start=dict(test_start=dict(protocol=protocol.upper())),end=dict(sum_sent=sender,sum_received=receiver))


@pytest.mark.parametrize('protocol,legacy',[('tcp',False),('udp',False),('udp',True)])
def test_parse_sender_and_receiver_separately(protocol,legacy):
    metrics=checker.iperf_measurements(raw(protocol,legacy),protocol)
    values={m['name']:m['value'] for m in metrics}
    assert values['sent_bitrate']==1000000 and values['received_bitrate']==950000
    if protocol=='udp': assert values['jitter']==.5 and values['loss']==5
    else: assert values['retransmits']==2


@pytest.mark.parametrize('field,value',[('bits_per_second',float('nan')),('seconds',0),('bits_per_second',-1),('packets',0),('lost_percent',99),('packets',100.5)])
def test_invalid_measurement_is_not_zero_throughput(field,value):
    data=raw('udp');data['end']['sum_received'][field]=value
    with pytest.raises(ValueError): checker.iperf_measurements(data,'udp')


def runtime(monkeypatch,tmp_path,*,failure=None,protocol='tcp',legacy=False):
    real_open=open
    monkeypatch.setattr(checker,'open',lambda path,*a,**kw:real_open(tmp_path/'lock' if path=='/run/snd-iperf.lock' else path,*a,**kw),raising=False)
    monkeypatch.setattr(checker,'namespace_for',lambda imsi,dnn:'ns-'+imsi)
    monkeypatch.setattr(checker,'tun_ip',lambda ns:'192.168.100.'+('21' if ns.endswith('1') else '42'))
    processes=[];killed=[];commands=[]
    class Process:
        def __init__(self,command,**kw):
            commands.append(command);self.pid=80000+len(processes);self.returncode=None;self.server='-s' in command
            self.output=kw.get('stdout');processes.append(self)
            if failure=='start':raise OSError('missing binary')
            if not self.server:
                payload = raw(protocol,legacy)
                if failure == 'invalid': payload['end'] = {}
                self.output.write('x'*20000 if failure == 'output_limit' else json.dumps(payload))
                self.output.flush()
        def poll(self):return 1 if failure=='server' else self.returncode
        def wait(self,timeout=None):
            if timeout is not None and failure=='timeout':raise subprocess.TimeoutExpired('iperf',timeout)
            if timeout is not None and failure=='interrupted':raise TimeoutError('cancelled')
            self.returncode=1 if failure=='client' else 0
            return self.returncode
    monkeypatch.setattr(checker.subprocess,'Popen',Process)
    monkeypatch.setattr(checker,'run',lambda *cmd:(0,'iperf3 pid=12345,fd=3'))
    monkeypatch.setattr(checker.os,'getpgid',lambda pid:processes[0].pid if failure!='collision' else 77)
    monkeypatch.setattr(checker.os,'killpg',lambda pid,sig:killed.append(pid))
    if failure=='collision':
        ticks=iter(range(100));monkeypatch.setattr(checker.time,'monotonic',lambda:next(ticks))
    return commands,processes,killed


@pytest.mark.parametrize('protocol,legacy',[('tcp',False),('udp',False),('udp',True)])
def test_runtime_dynamic_pair_limits_and_cleanup(monkeypatch,tmp_path,protocol,legacy):
    commands,processes,killed=runtime(monkeypatch,tmp_path,protocol=protocol,legacy=legacy)
    report=checker.iperf_ues(EXPECTED,**ARGS,protocol=protocol)
    assert report['status']=='pass' and len(commands)==2
    server,client=commands
    assert server[:5]==['timeout','--kill-after=1','23','ip','netns']
    assert 'ns-'+B in server and 'ns-'+A in client
    assert client[client.index('-c')+1]=='192.168.100.42'
    assert client[client.index('-B')+1]=='192.168.100.21'
    assert client[client.index('-b')+1]=='1000000' and client[client.index('-P')+1]=='1'
    assert ('-u' in client)==(protocol=='udp')
    assert killed==[p.pid for p in reversed(processes)]


@pytest.mark.parametrize('failure',['server','collision','client','timeout','interrupted','start','invalid','output_limit'])
def test_failures_clean_only_owned_processes_without_metrics(monkeypatch,tmp_path,failure):
    _,processes,killed=runtime(monkeypatch,tmp_path,failure=failure)
    report=checker.iperf_ues(EXPECTED,**ARGS)
    assert report['status']=='unavailable' and report['measurements']==[]
    expected=[] if failure=='start' else [p.pid for p in reversed(processes)]
    assert killed==expected


@pytest.mark.parametrize('address',[None,'1.2.3.4','192.168.100.21'])
def test_missing_out_of_pool_or_duplicate_session_does_not_start_traffic(monkeypatch,tmp_path,address):
    commands,_,_=runtime(monkeypatch,tmp_path)
    monkeypatch.setattr(checker,'tun_ip',lambda ns:address)
    assert checker.iperf_ues(EXPECTED,**ARGS)['status']=='unavailable'
    assert commands==[]


@pytest.mark.parametrize('changes',[dict(duration=31),dict(duration=True),dict(bitrate=0),dict(bitrate=100000001),dict(destination_imsi=A),dict(dnn='foreign')])
def test_invalid_selection_rejected_before_processes(monkeypatch,tmp_path,changes):
    commands,_,_=runtime(monkeypatch,tmp_path)
    with pytest.raises(ValueError):checker.iperf_ues(EXPECTED,**(ARGS|changes))
    assert commands==[]


def test_busy_vm_lock_refuses_second_session(monkeypatch,tmp_path):
    import fcntl
    commands,_,_=runtime(monkeypatch,tmp_path)
    with open(tmp_path/'lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        result=checker.iperf_ues(EXPECTED,**ARGS)
    assert result['status']=='unavailable' and 'another' in result['detail']
    assert commands==[]


def test_owned_watchdog_groups_cleanup_with_real_processes(monkeypatch, tmp_path):
    """Exercise real process creation/group signals without network or root privileges."""
    import os
    import sys
    real_popen = subprocess.Popen
    real_getpgid = os.getpgid
    real_killpg = os.killpg
    commands, _, _ = runtime(monkeypatch, tmp_path)
    children = []
    def start(command, **kwargs):
        if '-s' in command:
            child = real_popen([sys.executable, '-c', 'import time; time.sleep(20)'], **kwargs)
        else:
            child = real_popen([sys.executable, '-c', 'import sys; sys.stdout.write('+repr(json.dumps(raw()))+')'], **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(checker.subprocess, 'Popen', start)
    monkeypatch.setattr(checker.os, 'getpgid', real_getpgid)
    monkeypatch.setattr(checker.os, 'killpg', real_killpg)
    monkeypatch.setattr(checker, 'run', lambda *args: (0, 'iperf3 3.9' if '--version' in args else f'iperf3 pid={children[0].pid},fd=3'))
    try:
        report = checker.iperf_ues(EXPECTED, **ARGS)
        assert report['status'] == 'pass'
        assert len(children) == 2 and all(p.poll() is not None for p in children)
        assert children[0].returncode == -9
    finally:
        for child in children:
            if child.poll() is None: child.kill()
            child.wait()


@pytest.mark.parametrize('payload', [[], None, {'error': 'connection refused'}])
def test_invalid_json_shape_is_unavailable(payload):
    with pytest.raises(ValueError): checker.iperf_measurements(payload, 'tcp')


@pytest.mark.parametrize('protocol', ['tcp', 'udp'])
@pytest.mark.parametrize('direction', ['forward', 'reverse'])
def test_variable_load_and_direction(monkeypatch, tmp_path, protocol, direction):
    commands, processes, killed = runtime(monkeypatch, tmp_path, protocol=protocol)
    result = checker.iperf_ues(EXPECTED, **ARGS, protocol=protocol, duration=12,
                               bitrate=20_000_000, streams=3, direction=direction)
    assert result['status'] == 'pass'
    assert result['streams'] == 3 and result['direction'] == direction
    client = commands[1]
    assert client[client.index('-t') + 1] == '12'
    assert client[client.index('-b') + 1] == '20000000'
    assert client[client.index('-P') + 1] == '3'
    assert ('-R' in client) == (direction == 'reverse')
    assert int(commands[0][2]) > int(client[2]) > 12
    assert killed == [p.pid for p in reversed(processes)]


def test_reverse_legacy_udp_uses_actual_receiver():
    payload = raw('udp', legacy=True)
    payload['end']['sum'], payload['server_output_json']['end']['sum'] = (
        payload['server_output_json']['end']['sum'], payload['end']['sum'])
    metrics = checker.iperf_measurements(payload, 'udp', 'reverse')
    assert {m['name']: m['value'] for m in metrics}['received_bitrate'] == 950000


@pytest.mark.parametrize('error,expected_status', [
    ('unable to connect to server: Connection timed out', 'fail'),
    ('unable to connect to server: Connection refused', 'fail'),
    ('unable to connect to server: No route to host', 'fail'),
    ('unable to connect to server: Network is unreachable', 'fail'),
    ('unable to create a new stream: Bad file descriptor', 'unavailable'),
    ('server is busy running a test. try again later', 'unavailable'),
])
def test_transport_failure_requires_owned_tool_and_active_sessions(monkeypatch, tmp_path, error, expected_status):
    commands, processes, killed = runtime(monkeypatch, tmp_path, failure='client')
    monkeypatch.setattr(checker.json, 'load', lambda f: {'error': error})
    result = checker.iperf_ues(EXPECTED, **ARGS)
    assert result['status'] == expected_status and result['measurements'] == []
    assert killed == [p.pid for p in reversed(processes)]


@pytest.mark.parametrize('missing', ['binary', 'session', 'listener'])
def test_transport_error_without_prerequisites_is_unavailable(monkeypatch, tmp_path, missing):
    commands, processes, killed = runtime(monkeypatch, tmp_path, failure='client')
    monkeypatch.setattr(checker.json, 'load', lambda f: {'error': 'unable to connect to server: Connection refused'})
    def run(*cmd):
        if '--version' in cmd and missing == 'binary':
            return 127, 'missing binary'
        if len(processes) == 2 and missing == 'listener':
            return 0, ''
        return 0, 'iperf3 pid=12345,fd=3'
    monkeypatch.setattr(checker, 'run', run)
    original_ip = checker.tun_ip
    monkeypatch.setattr(checker, 'tun_ip', lambda ns: None if missing == 'session' and len(processes) == 2 else original_ip(ns))
    result = checker.iperf_ues(EXPECTED, **ARGS)
    assert result['status'] == 'unavailable' and result['measurements'] == []
    if missing == 'binary': assert commands == []
    assert killed == [p.pid for p in reversed(processes)]


@pytest.mark.parametrize('changes', [dict(bitrate=30_000_000, streams=4), dict(streams=True),
    dict(direction='both'), dict(duration=30, bitrate=100_000_000, streams=2)])
def test_aggregate_limits_reject_before_launch(monkeypatch, tmp_path, changes):
    commands, _, _ = runtime(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        checker.iperf_ues(EXPECTED, **(ARGS | changes))
    assert commands == []


def test_operator_volume_budget(monkeypatch, tmp_path):
    limits = tmp_path / 'limits.json'
    limits.write_text(json.dumps(dict(max_aggregate_bitrate=200_000_000, max_duration=60,
                                     max_streams=8, max_bytes=1_000_000)))
    monkeypatch.setenv('SND_IPERF_LIMITS', str(limits))
    commands, _, _ = runtime(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        checker.iperf_ues(EXPECTED, **ARGS, duration=10, bitrate=1_000_000, streams=1)
    assert commands == []


@pytest.mark.parametrize('case', json.loads(Path('tests/check/fixtures/iperf/upstream_3_16_errors.json').read_text()))
def test_upstream_316_connection_errors(monkeypatch, tmp_path, case):
    _, processes, killed = runtime(monkeypatch, tmp_path, failure='client')
    monkeypatch.setattr(checker.json, 'load', lambda f: {'error': case['error']})
    result = checker.iperf_ues(EXPECTED, **ARGS)
    assert result['status'] == case['status']
    assert result['measurements'] == []
    assert killed == [p.pid for p in reversed(processes)]


@pytest.mark.parametrize('changed', ['namespace', 'address', 'ownership'])
def test_316_failure_requires_unchanged_owned_prerequisites(monkeypatch, tmp_path, changed):
    _, processes, _ = runtime(monkeypatch, tmp_path, failure='client')
    message = json.loads(Path('tests/check/fixtures/iperf/upstream_3_16_errors.json').read_text())[0]['error']
    monkeypatch.setattr(checker.json, 'load', lambda f: {'error': message})
    if changed == 'namespace':
        monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn: 'changed' if len(processes) == 2 else 'ns-' + imsi)
    elif changed == 'address':
        original = checker.tun_ip
        monkeypatch.setattr(checker, 'tun_ip', lambda ns: '192.168.100.99' if len(processes) == 2 else original(ns))
    else:
        monkeypatch.setattr(checker.os, 'getpgid', lambda pid: 77 if len(processes) == 2 else processes[0].pid)
    result = checker.iperf_ues(EXPECTED, **ARGS)
    assert result['status'] == 'unavailable' and result['measurements'] == []


@pytest.mark.parametrize('returncode', [0, 2, 124, 137, -15])
def test_exit_or_watchdog_error_cannot_prove_communication_failure(monkeypatch, tmp_path, returncode):
    _, processes, _ = runtime(monkeypatch, tmp_path, failure='client')
    message = json.loads(Path('tests/check/fixtures/iperf/upstream_3_16_errors.json').read_text())[0]['error']
    def load(f):
        processes[-1].returncode = returncode
        return {'error': message}
    monkeypatch.setattr(checker.json, 'load', load)
    result = checker.iperf_ues(EXPECTED, **ARGS)
    assert result['status'] == 'unavailable' and result['measurements'] == []
