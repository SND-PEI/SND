"""Ping query and remote wire format; no target IP can be supplied by a model."""
from typing import Annotated, Literal, Self
from ipaddress import IPv4Address

from pydantic import Field, model_validator
from shared.models.network_spec import ContractModel, Identifier
from shared.models.diagnosis import Measurement, TestCoverage, Text

Imsi = Annotated[str, Field(pattern=r'^[0-9]{15}$')]


class PingQuery(ContractModel):
    dnn: Identifier | None = None
    source_imsi: Imsi | None = None
    destination_imsi: Imsi | None = None
    packets: Annotated[int, Field(strict=True, ge=1, le=5)] = 3
    max_pairs: Annotated[int, Field(strict=True, ge=1, le=16)] = 16

    @model_validator(mode='after')
    def selected_pair(self) -> Self:
        if bool(self.source_imsi) != bool(self.destination_imsi):
            raise ValueError('both UE identifiers are required for an explicit pair')
        if self.source_imsi and (self.source_imsi == self.destination_imsi or self.dnn is None):
            raise ValueError('a pair needs distinct UEs and an explicit DNN')
        return self


class PingProbe(ContractModel):
    dnn: Identifier
    source_imsi: Imsi
    destination_imsi: Imsi
    source_ip: IPv4Address | None
    destination_ip: IPv4Address | None
    status: Literal['pass', 'fail', 'unavailable']
    detail: Text
    measurements: list[Measurement] = Field(default_factory=list)

    @model_validator(mode='after')
    def measured_result(self) -> Self:
        if self.status == 'unavailable':
            if self.measurements:
                raise ValueError('unavailable probes cannot claim measurements')
            return self
        if self.source_ip is None or self.destination_ip is None or self.source_ip == self.destination_ip:
            raise ValueError('measured probes need distinct live addresses')
        metrics = {m.name: m for m in self.measurements}
        if len(metrics) != len(self.measurements):
            raise ValueError('duplicate metric')
        units = {'transmitted': 'count', 'received': 'count', 'loss': 'percent',
                 'rtt_min': 'ms', 'rtt_avg': 'ms', 'rtt_max': 'ms'}
        if not {'transmitted', 'received', 'loss'} <= metrics.keys() or not metrics.keys() <= units.keys():
            raise ValueError('missing or unknown ping metric')
        if any(m.unit != units[name] for name, m in metrics.items()):
            raise ValueError('wrong metric unit')
        tx, rx = metrics['transmitted'].value, metrics['received'].value
        if tx != int(tx) or rx != int(rx) or not 1 <= tx <= 5 or not 0 <= rx <= tx:
            raise ValueError('invalid packet counters')
        if abs(metrics['loss'].value - 100 * (tx-rx) / tx) > .11:
            raise ValueError('inconsistent packet loss')
        if (self.status == 'pass') != (rx > 0):
            raise ValueError('reachability status contradicts replies')
        rtt = {'rtt_min', 'rtt_avg', 'rtt_max'} & metrics.keys()
        if rtt and (rx == 0 or len(rtt) != 3 or not metrics['rtt_min'].value <= metrics['rtt_avg'].value <= metrics['rtt_max'].value):
            raise ValueError('invalid RTT metrics')
        return self


class PingGroup(ContractModel):
    dnn: Identifier
    coverage: TestCoverage
    missing_sessions: list[Imsi] = Field(default_factory=list)


class PingReport(ContractModel):
    schema_version: Literal['1.0']
    groups: list[PingGroup]
    probes: list[PingProbe] = Field(max_length=16)


def authorized_pairs(request, query: PingQuery) -> dict[str, list[tuple[str, str]]]:
    from worker.config_generator.derive import derive
    derived = derive(request.spec)
    groups = {d.name: [ue.imsi for ue in derived.ues if d.name in ue.dnns]
              for d in derived.dnns if any(d.name in ue.dnns for ue in derived.ues)}
    if query.dnn:
        if query.dnn not in groups:
            raise ValueError('DNN is not part of this deployment')
        groups = {query.dnn: groups[query.dnn]}
    result = {}
    for dnn, members in groups.items():
        if query.source_imsi:
            if query.source_imsi not in members or query.destination_imsi not in members:
                raise ValueError('UE pair is not part of this DNN')
            result[dnn] = [(query.source_imsi, query.destination_imsi)]
        else:
            result[dnn] = list(zip(members, members[1:] + members[:1])) if len(members) > 1 else []
    return result


def validate_report(request, query: PingQuery, raw: dict):
    import json
    from shared.models.diagnosis import DiagnosticTestResult
    from worker.config_generator.derive import derive
    planned = authorized_pairs(request, query)
    report = PingReport.model_validate_json(json.dumps(raw, allow_nan=False), strict=True)
    if len(report.groups) != len(planned) or {g.dnn for g in report.groups} != set(planned):
        raise ValueError('reported DNNs do not match request')
    derived = derive(request.spec)
    allowed = {d: {ue.imsi for ue in derived.ues if d in ue.dnns} for d in planned}
    used, address_owners, ue_addresses = set(), {}, {}
    executed = {d: 0 for d in planned}
    for probe in report.probes:
        key = (probe.dnn, probe.source_imsi, probe.destination_imsi)
        if probe.dnn not in planned or (probe.source_imsi, probe.destination_imsi) not in planned[probe.dnn] or key in used:
            raise ValueError('unexpected or duplicate pair')
        used.add(key)
        if any(m.name == 'transmitted' and m.value > query.packets for m in probe.measurements):
            raise ValueError('packet count exceeds query')
        subnet = next(d.subnet for d in request.spec.dnns if d.name == probe.dnn)
        for imsi, address in ((probe.source_imsi, probe.source_ip), (probe.destination_imsi, probe.destination_ip)):
            if address is not None:
                if address not in subnet:
                    raise ValueError('reported address outside DNN')
                owner_key, ue_key = (probe.dnn, address), (probe.dnn, imsi)
                if address_owners.get(owner_key, imsi) != imsi or ue_addresses.get(ue_key, address) != address:
                    raise ValueError('inconsistent or duplicate live addresses')
                address_owners[owner_key], ue_addresses[ue_key] = imsi, address
        if probe.status != 'unavailable':
            executed[probe.dnn] += 1
    if len(report.probes) > query.max_pairs:
        raise ValueError('pair count exceeds query')
    for group in report.groups:
        if (group.coverage.requested != len(planned[group.dnn]) or group.coverage.executed != executed[group.dnn]
                or group.coverage.strategy != ('single' if query.source_imsi else 'ring')
                or not set(group.missing_sessions) <= allowed[group.dnn]
                or len(set(group.missing_sessions)) != len(group.missing_sessions)
                or any(p.status != 'unavailable' and p.dnn == group.dnn and
                       {p.source_imsi, p.destination_imsi} & set(group.missing_sessions) for p in report.probes)):
            raise ValueError('invalid coverage or session identity')
    requested, measured = sum(len(p) for p in planned.values()), sum(executed.values())
    if any(p.status == 'fail' for p in report.probes):
        status = 'fail'
    elif requested == 0:
        status = 'unavailable' if any(g.missing_sessions for g in report.groups) else 'not_applicable'
    elif measured < requested:
        status = 'partial' if measured else 'unavailable'
    else:
        status = 'pass'
    result = DiagnosticTestResult(status=status, targets=[f'{p.source_imsi}->{p.destination_imsi}/{p.dnn}' for p in report.probes],
                                 detail='Same-DNN reachability sample; per-pair packet loss and RTT are in the evidence',
                                 coverage=TestCoverage(strategy='single' if query.source_imsi else 'ring',
                                                       requested=requested, executed=measured))
    return report.model_dump(mode='json'), result
