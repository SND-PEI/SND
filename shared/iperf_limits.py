"""Operator-owned infrastructure budgets; never performance acceptance criteria.

Install this stdlib-only module beside snd-check on the VM. The optional JSON
file is managed by the operator, never supplied through model tool arguments.
"""
import json
import os

DEFAULTS = dict(max_aggregate_bitrate=100_000_000, max_duration=30,
                max_streams=4, max_bytes=375_000_000)


def limits():
    path = os.environ.get('SND_IPERF_LIMITS', '/etc/snd/iperf-limits.json')
    try:
        with open(path) as source:
            configured = json.load(source)
    except FileNotFoundError:
        if 'SND_IPERF_LIMITS' in os.environ:
            raise ValueError('configured iperf limits file is missing')
        configured = {}
    if not isinstance(configured, dict) or configured.keys() - DEFAULTS.keys():
        raise ValueError('unknown iperf limits')
    result = DEFAULTS | configured
    if any(type(value) is not int or value <= 0 for value in result.values()):
        raise ValueError('iperf limits must be positive integers')
    return result


def validate_load(duration, bitrate, streams):
    budget = limits()
    if (type(duration) is not int or not 1 <= duration <= budget['max_duration']
            or type(streams) is not int or not 1 <= streams <= budget['max_streams']
            or type(bitrate) is not int or bitrate < 1000
            or bitrate * streams > budget['max_aggregate_bitrate']
            or bitrate * streams * duration > budget['max_bytes'] * 8):
        raise ValueError('iperf load exceeds operational limits')
