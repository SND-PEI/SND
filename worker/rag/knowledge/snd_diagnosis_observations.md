# SND Diagnosis observation inventory and version scope

## Supported versions and observation tools

SND provisions Open5GS `2.8.0*` and UERANSIM `v3.3.0` in the core/ueransim_install
Ansible roles. iPerf3 is installed from apt without a fixed version; record its
actual version for each deployment. Parser fixtures cover legacy 3.9-style and
3.16-style outputs; those fixtures do not identify a deployed binary version.
The model sees `checks__get_checks`, `logs__read_logs` and optionally `iperf__run`;
`rag__search` is separately authorized. There is no separate ping plugin: ICMP
observations come from normal checks. No CPU, RAM, RF/SINR or link-capacity probe
is exposed. UERANSIM is a simulator, not evidence of physical-radio performance.

Implementation: `snd_check.py` (`check`, `check_peers`, `iperf_measurements`),
`worker/diagnosis/evidence.py`, `health.py`, `iperf.py`, and `shared/models/diagnosis.py`.
Version scope: [UERANSIM feature set](https://github.com/aligungr/UERANSIM/wiki/Feature-Set).

## Check inventory and targets

| Check | Observation and target |
| --- | --- |
| nf_running | systemd active state of each expected core NF. |
| subscribers | MongoDB IMSI set compared with expected subscribers; query failure is explicit. |
| forwarding | Core IPv4 forwarding switch, only when NAT DNNs need it. |
| nat | Expected DNN subnet found in the SND nftables masquerade rules. |
| vm_internet | Core host ICMP reachability to 8.8.8.8. |
| gnb_connected | Successful NG Setup marker in the current gNB journal. |
| ue_registered | Successful initial-registration marker for the UE/group in its journal. |
| pdu_session | Live UE/DNN tunnel address exists and belongs to the expected pool, or is the UE's fixed address. |
| ping | NAT-enabled UE/DNN ICMP reachability to 8.8.8.8. |
| isolated | No-NAT UE reaches its DNN gateway while a completed Internet probe fails. |
| slice | AMF session-log SST/SD of each UE/DNN connection matches the slice of that DNN. |
| amf, smf, upf | Only with several of that kind: the UE/DNN connection is in the log of the one the plan gives it, and of no other. Read `amf:<name>`, `smf:<name>` or `upf:<name>` for the extra ones; without a name it is the main one. |
| speed_limit | Measured TCP speed of one connection of a limited UE group stays under its limit (30% margin). Not measured on DNNs with simulated delay / loss, nor on DNNs without NAT when there are 3 VMs. |
| delay_loss | Simulated delay/loss on the DNN's tun interface equals the requested one. A slow or lossy ping on that DNN is then expected, not a fault. |
| imei | IMEISV the core stored for the UE equals the requested one (first 14 digits of the IMEI plus 00). |
| imsi_hidden | The UE registered and the AMF log never shows its IMSI in clear (SUCI scheme 0). |
| network_behind | ICMP from the UE's address in the network behind it: to 8.8.8.8 with NAT, else to the DNN gateway. If only this one fails, suspect the framed route in the subscriber (the UPF logs `Spoofing`). |
| nas_security | Encryption and integrity algorithms of the UE's last Security Mode Command equal the requested ones. |
| tls | The network function answers on its SBI address over TLS with a certificate of the network's own CA. |
| t3512 | T3512 value the UE received (first UE of each group) equals the requested one. Absent once the timer has run out: UERANSIM UEs are never idle, so it does not restart. |
| ue_refused | The UE of a refused operator tried to register and was rejected with PLMN_NOT_ALLOWED. This rejection is the requested behaviour, not a fault; these UEs have no other checks. |
| dnn_rule | ICMP between one UE of each DNN, both ways, when the plan has `dnn_links`: allowed pairs must answer and the others must not. A blocked pair that does not answer is the requested behaviour, not a fault. DNNs without connected UEs are not tested. |
| ue_peer_session, ue_address_unique | Selected peer session exists, address is in pool and unambiguous. |
| ue_peer_coverage | Requested/executed sampled peer directions per DNN. |
| ue_peer_ping | ICMP result for a selected directed same-DNN peer. |

These booleans are observations, not independent diagnoses. For example,
`nf_running=true` does not test the NF's protocol interactions; historical log
markers can outlive a peer's present connectivity. Compare fresh traffic tests.

## Evidence fields, units and incomplete observations

`DiagnosisEvidence` carries `id`, `tool`, optional `vm_role`/`source`, bounded raw
`output`, and normalized `result` where applicable. Normalized status is `pass`,
`fail`, `unavailable`, `not_applicable`, `not_run` or `partial`; it includes `targets`,
`detail`, optional `coverage` and `measurements`. A failed observation is not the
same as a tool that never executed. Missing results have no fabricated metrics.
`deployment_result` is historical input; `get_checks` is a fresh collection.

ICMP helper fields are `transmitted`, `received` (count), `loss` (percent), and
`rtt_min`, `rtt_avg`, `rtt_max` (ms) when responses exist. In the current checker,
ordinary ping details retain loss/average RTT text; peer checks can include
structured measurements. Do not promise every ICMP measurement as a separate
normalized evidence metric. iPerf exposes `sent_bitrate`, `received_bitrate` (bps),
optional TCP `retransmits` (count), UDP `jitter` (ms), `packets`, `lost_packets`
(count) and `loss` (percent). Coverage uses `strategy`, `requested`, `executed`.
Large evidence may carry `report_summary` and omitted-detail counts: an absent
detail is not an unexecuted check. Logs may be truncated with omission counts.
