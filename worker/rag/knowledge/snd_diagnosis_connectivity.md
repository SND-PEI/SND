# SND ICMP, peer coverage and contradictory observations

## UE-to-UE coverage is a directed sample

`check_peers` preselects a ring sample per DNN under a 64-probe bound, allocates
work across DNNs and uses discovery/probe deadlines. Inspect per-DNN requested
and executed coverage and the reported directions. An unselected UE is not a
missing sampled session; a single UE offers no peer pair. The observation does
not cover all pairs, reverse directions, inter-DNN isolation or all slices.
Missing/ambiguous live sessions make optional tests unavailable rather than
substituting another address. Tests exercise >64-UE sample limits offline;
the Flux report of peer ring 4/4 does not validate larger deployments.
Implementation: `snd_check.check_peers`, `tests/check/test_snd_measured_ping.py`.

## ICMP loss and RTT interpretation

`ping` sends ICMP Echo Requests and measures received replies. Packet loss refers
to the probe's requests without replies, not TCP retransmissions. RTT includes
forward and return travel and endpoint handling; it does not identify the
one-way delay. SND parses transmitted/received counts, percent loss and min/avg/max
RTT in milliseconds; the fourth iputils mdev field is not exported as SND RTT.
[ping manual](https://man7.org/linux/man-pages/man8/ping.8.html).

Illustrative example: three requests, two replies and 33.333% loss establish
partial reachability in that small sample, not a population-wide loss rate or
an SLA verdict. No replies from a completed valid probe differs from a missing
binary, a cancelled process or absent session. RTT is unavailable without replies;
zero RTT must not be manufactured. One ICMP failure can reflect filtering,
reachability or endpoint availability; compare sessions and other protocols.

## Contradictory results and health scope

A healthy result means the fresh required checks passed within their reported
scope. A successful UDP measurement cannot erase an unavailable TCP attempt.
Successful peer ICMP does not establish Internet reachability; successful NAT-DNN
traffic does not establish isolation on another DNN. A service can remain active
while data-plane traffic fails, and a past success log can remain after a fault.
Use time, VM role, UE/DNN and protocol/direction to align observations.

Illustrative example: TCP passes while peer ICMP fails. Report the measured TCP
path and the ICMP symptom separately; do not conclude that the complete network
is healthy or that the ICMP policy caused TCP failure. Incomplete evidence can
leave the cause inconclusive even when deterministic health is unhealthy.
Source: `worker/diagnosis/health.py`, `test_registry_agent_integration.py`.
