"""Bounded, deployment-authorized single-pair iperf3 contracts."""
import json
from typing import Annotated, Literal
from ipaddress import IPv4Address
from pydantic import Field
from shared.models.network_spec import ContractModel, Identifier
from shared.models.diagnosis import DiagnosticTestResult, Measurement, TestCoverage, Text
from .ping import Imsi, PingQuery, authorized_pairs


class IperfQuery(ContractModel):
    dnn: Identifier
    source_imsi: Imsi
    destination_imsi: Imsi
    protocol: Literal['tcp', 'udp'] = 'tcp'
    duration: Annotated[int, Field(strict=True, ge=1, le=5)] = 3
    bitrate: Annotated[int, Field(strict=True, ge=1000, le=10000000)] = 1000000


class IperfReport(ContractModel):
    schema_version: Literal['1.0']
    dnn: Identifier
    source_imsi: Imsi
    destination_imsi: Imsi
    source_ip: IPv4Address | None
    destination_ip: IPv4Address | None
    protocol: Literal['tcp', 'udp']
    duration: Annotated[int, Field(strict=True, ge=1, le=5)]
    bitrate: Annotated[int, Field(strict=True, ge=1000, le=10000000)]
    status: Literal['pass', 'unavailable']
    detail: Text
    measurements: list[Measurement] = Field(default_factory=list, max_length=7)


def authorize(request, query):
    return authorized_pairs(request, PingQuery(dnn=query.dnn, source_imsi=query.source_imsi,
                                               destination_imsi=query.destination_imsi))


def validate_report(request, query, raw):
    authorize(request, query)
    report = IperfReport.model_validate_json(json.dumps(raw, allow_nan=False), strict=True)
    if any(getattr(report, k) != v for k, v in query.model_dump().items()):
        raise ValueError('iperf result does not match query')
    subnet = next(d.subnet for d in request.spec.dnns if d.name == query.dnn)
    if any(ip is not None and ip not in subnet for ip in (report.source_ip, report.destination_ip)):
        raise ValueError('address outside deployment DNN')
    metrics = {m.name: m for m in report.measurements}
    if len(metrics) != len(report.measurements):
        raise ValueError('duplicate metric')
    if report.status == 'unavailable':
        if metrics:
            raise ValueError('unavailable test cannot claim measurements')
    else:
        if report.source_ip is None or report.destination_ip is None or report.source_ip == report.destination_ip:
            raise ValueError('measurement needs distinct live addresses')
        units = {'sent_bitrate': 'bps', 'received_bitrate': 'bps', 'retransmits': 'count'} if query.protocol == 'tcp' else {
            'sent_bitrate': 'bps', 'received_bitrate': 'bps', 'jitter': 'ms', 'lost_packets': 'count',
            'packets': 'count', 'loss': 'percent'}
        required = set(units) - {'retransmits'}
        if not required <= metrics.keys() or not metrics.keys() <= units.keys() or any(m.unit != units[k] for k, m in metrics.items()):
            raise ValueError('invalid iperf measurements')
        for name in ('retransmits', 'lost_packets', 'packets'):
            if name in metrics and metrics[name].value != int(metrics[name].value):
                raise ValueError('invalid packet counter')
        if query.protocol == 'udp':
            packets, lost = metrics['packets'].value, metrics['lost_packets'].value
            if packets <= 0 or lost > packets or abs(metrics['loss'].value - 100*lost/packets) > .11:
                raise ValueError('inconsistent UDP loss')
    return report.model_dump(mode='json'), DiagnosticTestResult(
        status=report.status, targets=[f'{query.source_imsi}->{query.destination_imsi}/{query.dnn}'],
        detail=('Bounded iperf measurement; no performance acceptance threshold configured'
                if report.status == 'pass' else 'No complete iperf measurement is available'),
        measurements=report.measurements,
        coverage=TestCoverage(strategy='single', requested=1, executed=int(report.status == 'pass')))
