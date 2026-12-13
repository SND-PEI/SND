# SND iPerf TCP/UDP measurements and unavailable probes

## Sender, receiver, direction and requested load

SND authorizes one same-DNN UE pair and discovers live addresses before launching
bounded owned processes. `protocol`, `duration`, `bitrate`, `streams` and `direction`
identify the experiment; bitrate is bps per stream and aggregate requested load is
bitrate times streams. Reverse direction changes the traffic sender. Record these
parameters before comparing runs. Sender and receiver bitrate need not be identical.
[ESnet iPerf invocation reference](https://software.es.net/iperf/invoking.html).

Illustrative example: requested 1,000,000 bps, one stream, receiver 990,000 bps.
This describes throughput under that offered load, not a measured 5G capacity ceiling.
A completed measurement is `pass` even with low throughput or high UDP loss;
SND has no configured universal QoS threshold. VM scheduling and endpoint capacity
can constrain observed throughput and are not independently measured by this tool.

## TCP retransmissions and received bitrate

`sent_bitrate` and `received_bitrate` use bps; divide by 1,000,000 for decimal Mbit/s.
`retransmits`, when reported, is a sender-side count, not a packet-loss percentage.
TCP recovers missing data and controls transmission; RTT, retransmission and window
behavior can influence delivered rate. A nonzero count alone cannot localize a
fault, and zero retransmissions cannot prove absence of all network problems.
[RFC 9293](https://www.rfc-editor.org/rfc/rfc9293.html).

Illustrative interpretation: repeated retransmissions and lower received bitrate
under the same duration/load justify correlation with ICMP and other observations.
They do not identify radio loss, UPF defects or a unique bottleneck. Compare the
same direction and stream count, retaining actual measurement duration.

## UDP loss, jitter and legacy JSON formats

SND uses receiver-side `packets`, `lost_packets`, `loss` (percent) and `jitter` (ms).
Jitter describes delay variation, not ping RTT or the mean one-way delay. A loss-free
short run at low offered load establishes only that experiment's observed outcome.
IP delay variation has multiple metric definitions; do not equate every statistic
called jitter with a standardized SLA metric.
[RFC 3393](https://www.rfc-editor.org/rfc/rfc3393).

`iperf_measurements` accepts modern aggregate sender/receiver JSON and legacy
UDP `end.sum` with server output, selecting the actual receiver for forward/reverse
runs. Missing receiver statistics, non-finite values or inconsistent counters are
unavailable observations, not zero throughput. This accommodates the repository's
3.9/3.16 fixtures, without promising all iPerf versions.
[ESnet 3.9 API source](https://github.com/esnet/iperf/blob/3.9/src/iperf_api.c).

Illustrative example: 100 accounted packets, two lost, 2% receiver loss,
0.5 ms jitter. Preserve the counters, units and offered bitrate; the example is
not a real SND result. Do not infer the percent from sender/receiver throughput.

## iPerf unavailable, failed communication and cleanup

Missing binary/session/limits module, ambiguous address, a foreign listener or
busy VM lock can prevent execution. These are `unavailable`; they must not invent
measurements or overwrite earlier observations. A recognized connection error can
be a communication `fail` only when owned listener/session prerequisites remain
valid. Timeout, interruption and SSH loss do not certify packet loss or cleanup.
SND bounds owned processes using watchdogs and cleans only its process groups.
Implementation and fixtures: `snd_check.iperf_ues`, `iperf_connection_error`,
`tests/check/test_snd_iperf.py`, `tests/check/fixtures/iperf/README.md`.

For ambiguous failures, align tool detail/exit information, live session identity,
protocol and process ownership. The model has no socket-capture or CPU probe to
supply missing observations. Inconclusive is a valid result until more evidence
exists; do not convert this explanation into repair commands.
