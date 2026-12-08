# SND Diagnosis: interpretation of collected observations

## Scope and implementation sources

This document describes the SND implementation, not a vendor troubleshooting
manual. Sources: infrastructure/ansible/roles/check/files/snd_check.py,
worker/diagnosis/ping.py, worker/diagnosis/iperf.py and
worker/diagnosis/health.py. Vendor-specific causal guidance requires separately
reviewed, version-compatible documentation. Do not treat this text as live data.

## Checks and logs

Checks inspect services and deployed network/session expectations. A failed
check establishes an observed symptom, not a unique root cause. An unavailable
SSH connection establishes an observation failure, not proof that the 5G core
is broken. Logs are bounded current-invocation observations; an empty log is
not a successful functional test. A previous deployment result is historical
context, not a fresh probe.

## UE sessions, DNN and directed coverage

Ping targets come from expected UE identities and live namespace/PDU addresses.
The current peer plugins authorize pairs within the same DNN. Successful tests
in one DNN do not establish another DNN's health, slice isolation or cross-DNN
reachability. Source-to-destination success does not establish reverse success.
An initial ring is a sample, not all-pairs coverage. A single UE has no peer pair;
not_applicable must not be reported as a successful UE-to-UE ping.

## Ping metrics

Transmitted/received counters and percent loss come from the completed ICMP
summary. RTT min/average/max are milliseconds when reported. No replies from a
valid completed probe is measured reachability failure. Missing sessions, missing
binary, malformed output or an interrupted probe are unavailable observations;
do not manufacture packet loss or RTT. Partial replies demonstrate some
reachability, with the actual loss preserved; they do not prove acceptable quality.

## iperf measurements

The plugin runs one directed same-DNN pair, one stream, bounded TCP/UDP duration
and target bitrate. Sent/received throughput uses bps. TCP retransmissions, when
available, are counts. UDP jitter uses milliseconds and receiver loss includes
packet counts and percent. Jitter is not ping RTT. A pass records completion of
the measurement, not a performance certification. No acceptance threshold is
configured. Failed startup/connection or unavailable sessions must not become
zero throughput measurements. Temporary owned-process cleanup is a separate
execution property, not evidence that the measured network is healthy.

## Hypotheses, references and limitations

Documentary similarity scores are not causal confidence. Routing, forwarding,
firewall, UPF or session-related explanations remain hypotheses unless actual
observations distinguish them. Keep unavailable, partial and not-run states
visible. Never invent tests, claim all VM resources were inspected, or turn
knowledge retrieval into repair commands/recommendations. Diagnosis is informative.
